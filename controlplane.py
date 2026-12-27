"""Persistent, authenticated governance review service. Never executes infrastructure changes."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit, parse_qs

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.responses import JSONResponse, HTMLResponse, FileResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

import praetor
import posture

SCHEMA_VERSION = 1
LIMIT = praetor.MAX_BYTES
MAX_REVIEWS_PER_ORG = 2000
IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TOKEN = re.compile(r"^[A-Za-z0-9_-]{43,128}$")
ROLE = Literal["admin", "reviewer", "viewer"]
LOG = logging.getLogger("praetor.controlplane")

def utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def digest_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()

def event(name: str, **fields):
    # Never log request bodies, bearer credentials, review notes or plan data.
    LOG.info(json.dumps({"timestamp":utc(),"event":name,**fields}, separators=(",",":")))

SCHEMA = [
    "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)",
    """CREATE TABLE IF NOT EXISTS organizations (
    id TEXT PRIMARY KEY, created_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS principals (
    id TEXT PRIMARY KEY, org_id TEXT NOT NULL REFERENCES organizations(id),
    label TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','reviewer','viewer')),
    token_hash TEXT NOT NULL UNIQUE, active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    created_at TEXT NOT NULL, UNIQUE(org_id,id))""",
    """CREATE TABLE IF NOT EXISTS reviews (
    id TEXT PRIMARY KEY, org_id TEXT NOT NULL REFERENCES organizations(id),
    creator_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('plan','posture')),
    report_json TEXT NOT NULL, report_sha256 TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE(org_id,id), FOREIGN KEY(org_id,creator_id) REFERENCES principals(org_id,id))""",
    """CREATE TABLE IF NOT EXISTS decisions (
    review_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, reviewer_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('approve_review','request_changes')),
    note TEXT NOT NULL, created_at TEXT NOT NULL,
    FOREIGN KEY(org_id,review_id) REFERENCES reviews(org_id,id),
    FOREIGN KEY(org_id,reviewer_id) REFERENCES principals(org_id,id))""",
    "CREATE INDEX IF NOT EXISTS reviews_org_created ON reviews(org_id,created_at,id)",
]

class DB:
    def __init__(self, url: str):
        self.url = url
        if url.startswith("postgresql://") or url.startswith("postgres://"):
            self.postgres = True
        elif url.startswith("sqlite:///") and url != "sqlite:///:memory:":
            self.postgres = False
            self.path = Path(url[len("sqlite:///"):]).expanduser()
        else:
            raise ValueError("Use persistent sqlite:///path or postgresql:// URL")

    @contextmanager
    def transaction(self, write=False):
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row
            conn=psycopg.connect(self.url.replace("postgres://","postgresql://",1), row_factory=dict_row, connect_timeout=5)
        else:
            conn=sqlite3.connect(self.path,timeout=5)
            conn.row_factory=sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
        try:
            if write and not self.postgres: conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def run(self, conn, sql, args=()):
        return conn.execute(sql.replace("?", "%s") if self.postgres else sql,args)

    def migrate(self):
        with self.transaction(write=True) as c:
            if self.postgres:
                self.run(c,"SET LOCAL lock_timeout = '10s'")
                self.run(c,"SELECT pg_advisory_xact_lock(7218041)")
            for sql in SCHEMA: self.run(c,sql)
            self.run(c,"INSERT INTO schema_migrations(version) VALUES (?) ON CONFLICT(version) DO NOTHING",(SCHEMA_VERSION,))
            latest=self.run(c,"SELECT MAX(version) AS version FROM schema_migrations").fetchone()["version"]
            if latest!=SCHEMA_VERSION: raise RuntimeError("Unsupported database schema version")

    def bootstrap(self, org: str, token: str):
        if not IDENTIFIER.fullmatch(org) or not TOKEN.fullmatch(token):
            raise ValueError("Bootstrap requires opaque organization ID and random bearer token")
        with self.transaction(write=True) as c:
            if self.postgres:
                self.run(c,"SET LOCAL lock_timeout = '10s'")
                self.run(c,"SELECT pg_advisory_xact_lock(7218042)")
            if self.run(c,"SELECT 1 FROM organizations LIMIT 1").fetchone():
                return False
            self.run(c,"INSERT INTO organizations VALUES (?,?)",(org,utc()))
            self.run(c,"INSERT INTO principals(id,org_id,label,role,token_hash,created_at) VALUES (?,?,?,?,?,?)",
                     (secrets.token_hex(16),org,"initial-admin","admin",digest_token(token),utc()))
        event("bootstrap_complete")
        return True

def configured_db():
    url=os.environ.get("DATABASE_URL")
    if not url: raise RuntimeError("DATABASE_URL is required; choose explicit durable storage")
    if os.environ.get("PRAETOR_HOSTED")=="1" or os.environ.get("VERCEL")=="1":
        try:
            uri=urlsplit(url)
            opts=parse_qs(uri.query,keep_blank_values=True)
            if (uri.scheme not in ("postgresql","postgres") or not uri.hostname or
                opts.get("sslmode")!=["verify-full"] or opts.get("sslrootcert")!=["system"]):
                raise ValueError()
        except ValueError:
            raise RuntimeError("Hosted deployment requires PostgreSQL with verified TLS and system root certificates") from None
    return DB(url)

class Model(BaseModel):
    model_config=ConfigDict(extra="forbid", strict=True)
class MemberCreate(Model):
    label:str=Field(min_length=1,max_length=64,pattern=r"^[A-Za-z0-9_-]+$")
    role:ROLE
class ReviewCreate(Model):
    kind:Literal["plan","posture"]
    budget: str | float | int
    plan:dict[str,Any] | None=None
    rates:dict[str,Any] | None=None
    before:dict[str,Any] | None=None
    after:dict[str,Any] | None=None
class DecisionCreate(Model):
    decision:Literal["approve_review","request_changes"]
    note:str=Field(min_length=1,max_length=1000)

def create_app(db: DB | None=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.db=db or configured_db()
        try:
            await run_in_threadpool(app.state.db.migrate)
        except Exception:
            event("initialization_failed",stage="database_migration")
            raise RuntimeError("Database initialization failed; verify deployment configuration") from None
        org=os.getenv("PRAETOR_BOOTSTRAP_ORG")
        token=os.getenv("PRAETOR_BOOTSTRAP_TOKEN")
        if bool(org)!=bool(token): raise RuntimeError("Set both bootstrap values or neither")
        if org and token:
            try: await run_in_threadpool(app.state.db.bootstrap,org,token)
            except Exception:
                event("initialization_failed",stage="bootstrap")
                raise RuntimeError("Database bootstrap failed; verify deployment configuration") from None
        event("service_started",schema_version=SCHEMA_VERSION)
        yield

    app=FastAPI(title="PraetorCloud Review API",version="1.0.0",lifespan=lifespan,docs_url=None,redoc_url=None)
    auth=HTTPBearer(auto_error=False)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.method=="POST":
            try:
                if request.headers.get("transfer-encoding") or not 0<int(request.headers.get("content-length","0"))<=LIMIT:
                    raise ValueError()
            except ValueError:
                response=JSONResponse({"detail":"Body length outside supported range"},413)
            else:
                if request.headers.get("content-type","").split(";")[0].strip().lower()!="application/json":
                    response=JSONResponse({"detail":"Use application/json"},415)
                else:
                    # Enforce actual received size, not simply the header value.
                    data=await request.body()
                    if len(data)>LIMIT:
                        return JSONResponse({"detail":"Body exceeds limit"},413)
                    try: praetor.parse(data.decode("utf-8"))
                    except (ValueError,UnicodeError,RecursionError):
                        return JSONResponse({"detail":"Invalid JSON"},400)
                    response=await call_next(request)
        else:
            response=await call_next(request)
        response.headers["Cache-Control"]="no-store"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["Content-Security-Policy"]="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
        return response

    @app.exception_handler(Exception)
    async def fault(request, exc):
        event("request_failed",exception_type=type(exc).__name__)
        return JSONResponse({"detail":"Service request failed"},500)
    from fastapi.exceptions import RequestValidationError
    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail":"Request fields are invalid"},422)

    def database(request:Request): return request.app.state.db
    def principal(credentials: HTTPAuthorizationCredentials | None=Depends(auth), d:DB=Depends(database)):
        if credentials is None or not TOKEN.fullmatch(credentials.credentials):
            raise HTTPException(401,"Authentication required",headers={"WWW-Authenticate":"Bearer"})
        with d.transaction() as c:
            p=d.run(c,"SELECT id,org_id,label,role FROM principals WHERE token_hash=? AND active=1",(digest_token(credentials.credentials),)).fetchone()
        if p is None: raise HTTPException(401,"Authentication required",headers={"WWW-Authenticate":"Bearer"})
        return dict(p)
    def require(p,*roles):
        if p["role"] not in roles: raise HTTPException(403,"Insufficient role")
    def get_review(d,c,org,rid):
        row=d.run(c,"SELECT * FROM reviews WHERE org_id=? AND id=?",(org,rid)).fetchone()
        if row is None: raise HTTPException(404,"Review not found")
        approval=d.run(c,"SELECT reviewer_id,decision,note,created_at FROM decisions WHERE org_id=? AND review_id=?",(org,rid)).fetchone()
        return {**{k:v for k,v in dict(row).items() if k!="report_json"},"report":json.loads(row["report_json"]),"decision":dict(approval) if approval else None}

    web=Path(__file__).resolve().parent/"web"
    @app.get("/",response_class=HTMLResponse,include_in_schema=False)
    def index():
        return FileResponse(web/"index.html",media_type="text/html")
    @app.get("/workspace.css",include_in_schema=False)
    def styles():
        return FileResponse(web/"workspace.css",media_type="text/css")
    @app.get("/workspace.js",include_in_schema=False)
    def scripts():
        return FileResponse(web/"workspace.js",media_type="application/javascript")

    @app.get("/health")
    def health(d:DB=Depends(database)):
        try:
            with d.transaction() as c: v=d.run(c,"SELECT MAX(version) AS version FROM schema_migrations").fetchone()["version"]
            if v!=SCHEMA_VERSION: raise RuntimeError()
        except Exception: return JSONResponse({"status":"unavailable"},503)
        return {"status":"ok","schema_version":v}
    @app.get("/api/v1/me")
    def me(p=Depends(principal)): return p
    @app.get("/api/v1/members")
    def members(p=Depends(principal),d:DB=Depends(database)):
        require(p,"admin")
        with d.transaction() as c:
            return [dict(r) for r in d.run(c,"SELECT id,label,role,active,created_at FROM principals WHERE org_id=? ORDER BY created_at,id",(p["org_id"],)).fetchall()]
    @app.post("/api/v1/members",status_code=201)
    def add_member(data:MemberCreate,p=Depends(principal),d:DB=Depends(database)):
        require(p,"admin")
        token=secrets.token_urlsafe(32); mid=secrets.token_hex(16)
        with d.transaction(write=True) as c:
            d.run(c,"INSERT INTO principals(id,org_id,label,role,token_hash,created_at) VALUES (?,?,?,?,?,?)",(mid,p["org_id"],data.label,data.role,digest_token(token),utc()))
        event("member_created")
        return {"id":mid,"role":data.role,"token":token}
    @app.delete("/api/v1/members/{mid}",status_code=204)
    def revoke(mid:str,p=Depends(principal),d:DB=Depends(database)):
        require(p,"admin")
        if mid==p["id"]: raise HTTPException(409,"Cannot revoke current principal")
        with d.transaction(write=True) as c:
            result=d.run(c,"UPDATE principals SET active=0 WHERE org_id=? AND id=? AND active=1",(p["org_id"],mid))
            if not result.rowcount: raise HTTPException(404,"Member not found")
        event("member_revoked")
    @app.post("/api/v1/reviews",status_code=201)
    def create(data:ReviewCreate,p=Depends(principal),d:DB=Depends(database)):
        require(p,"admin","reviewer")
        try:
            if data.kind=="plan":
                if data.plan is None or data.rates is None or data.before is not None or data.after is not None: raise ValueError()
                # Only normalized plan actions accepted, not unredacted provider plans.
                if set(data.plan)!={"resource_changes"}: raise ValueError()
                for row in data.plan["resource_changes"]:
                    if set(row)!={"type","change"} or set(row["change"])!={"actions"} or not re.fullmatch(r"[A-Za-z0-9_]{1,100}",row["type"]): raise ValueError()
                if any(not re.fullmatch(r"[A-Za-z0-9_]{1,100}",k) for k in data.rates): raise ValueError()
                report=praetor.review(data.plan,data.rates,data.budget)
            else:
                if data.before is None or data.after is None or data.plan is not None or data.rates is not None: raise ValueError()
                report=posture.assess(data.before,data.after,data.budget)
        except (ValueError,KeyError,TypeError,RecursionError,OverflowError): raise HTTPException(422,"Invalid normalized inputs")
        rid=secrets.token_hex(16)
        with d.transaction(write=True) as c:
            # Lock tenant row for quota enforcement on PostgreSQL.
            d.run(c,"SELECT id FROM organizations WHERE id=?"+(" FOR UPDATE" if d.postgres else ""),(p["org_id"],)).fetchone()
            count=d.run(c,"SELECT COUNT(*) AS n FROM reviews WHERE org_id=?",(p["org_id"],)).fetchone()["n"]
            if count>=MAX_REVIEWS_PER_ORG: raise HTTPException(409,"Organization review quota reached")
            d.run(c,"INSERT INTO reviews VALUES (?,?,?,?,?,?,?)",(rid,p["org_id"],p["id"],data.kind,praetor.canonical(report).decode(),report["report_sha256"],utc()))
            result=get_review(d,c,p["org_id"],rid)
        event("review_created",kind=data.kind)
        return result
    @app.get("/api/v1/reviews")
    def list_reviews(limit:int=50,offset:int=0,p=Depends(principal),d:DB=Depends(database)):
        if not 1<=limit<=100 or not 0<=offset<=MAX_REVIEWS_PER_ORG: raise HTTPException(422,"Invalid pagination")
        with d.transaction() as c:
            rows=d.run(c,"""SELECT r.id,r.kind,r.created_at,r.creator_id,r.report_sha256,a.decision
            FROM reviews r LEFT JOIN decisions a ON a.org_id=r.org_id AND a.review_id=r.id
            WHERE r.org_id=? ORDER BY r.created_at DESC,r.id DESC LIMIT ? OFFSET ?""",(p["org_id"],limit,offset)).fetchall()
        return [dict(r) for r in rows]
    @app.get("/api/v1/reviews/{rid}")
    def detail(rid:str,p=Depends(principal),d:DB=Depends(database)):
        with d.transaction() as c: return get_review(d,c,p["org_id"],rid)
    @app.post("/api/v1/reviews/{rid}/decision",status_code=201)
    def decide(rid:str,data:DecisionCreate,p=Depends(principal),d:DB=Depends(database)):
        require(p,"admin","reviewer")
        if not data.note.strip(): raise HTTPException(422,"Decision note required")
        with d.transaction(write=True) as c:
            r=get_review(d,c,p["org_id"],rid)
            if r["creator_id"]==p["id"]: raise HTTPException(409,"Independent reviewer required")
            inserted=d.run(c,"INSERT INTO decisions VALUES (?,?,?,?,?,?) ON CONFLICT(review_id) DO NOTHING",
                           (rid,p["org_id"],p["id"],data.decision,data.note,utc()))
            if not inserted.rowcount: raise HTTPException(409,"Review already decided")
            result=get_review(d,c,p["org_id"],rid)
        event("review_decided",decision=data.decision)
        return result
    @app.get("/api/v1/reviews/{rid}/export")
    def export(rid:str,p=Depends(principal),d:DB=Depends(database)):
        with d.transaction() as c: r=get_review(d,c,p["org_id"],rid)
        package={"schema_version":"1","review":r,"scope":"Review evidence only; no deployment action or authorization"}
        return {**package,"export_sha256":praetor.digest(package)}
    return app

app=create_app()

def main():
    parser=argparse.ArgumentParser(description="PraetorCloud service administration")
    sub=parser.add_subparsers(dest="cmd",required=True)
    sub.add_parser("migrate")
    org=sub.add_parser("provision-org")
    org.add_argument("id")
    args=parser.parse_args()
    db=configured_db();db.migrate()
    if args.cmd=="provision-org":
        if not IDENTIFIER.fullmatch(args.id): parser.error("Invalid organization ID")
        token=secrets.token_urlsafe(32)
        with db.transaction(write=True) as c:
            if db.run(c,"SELECT 1 FROM organizations WHERE id=?",(args.id,)).fetchone(): parser.error("Organization exists")
            db.run(c,"INSERT INTO organizations VALUES (?,?)",(args.id,utc()))
            db.run(c,"INSERT INTO principals(id,org_id,label,role,token_hash,created_at) VALUES (?,?,?,?,?,?)",(secrets.token_hex(16),args.id,"initial-admin","admin",digest_token(token),utc()))
        print(token) # One-time output; keep out of logs and never commit.
if __name__=="__main__": main()
