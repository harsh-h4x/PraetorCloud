import os
import unittest
import tempfile
import secrets
import json
from pathlib import Path
from fastapi.testclient import TestClient
from controlplane import DB, create_app, digest_token

FIXTURE=Path(__file__).resolve().parents[1]/"fixtures"

class HostedConfigurationTests(unittest.TestCase):
    def test_entrypoint_and_hosted_tls_fail_closed(self):
        from unittest.mock import patch
        from main import app as entry
        from controlplane import app, configured_db
        self.assertIs(entry,app)
        for url in (None,"sqlite:///temporary.db","postgresql://example.invalid/db","postgresql://example.invalid/db?sslmode=require","postgresql://example.invalid/db?sslmode=verify-full&sslrootcert=system&sslmode=disable"):
            env={"VERCEL":"1"}
            if url is not None: env["DATABASE_URL"]=url
            with patch.dict(os.environ,env,clear=True):
                with self.assertRaises(RuntimeError): configured_db()
        with patch.dict(os.environ,{"PRAETOR_HOSTED":"1","DATABASE_URL":"postgresql://example.invalid/db?sslmode=verify-full&sslrootcert=system"},clear=True):
            self.assertTrue(configured_db().postgres)

class MigrationTests(unittest.TestCase):
    def test_upgrade_existing_v1_preserves_members(self):
        from controlplane import SCHEMA
        with tempfile.TemporaryDirectory() as directory:
            db=DB("sqlite:///"+str(Path(directory)/"v1.db"))
            with db.transaction(write=True) as c:
                for sql in SCHEMA:db.run(c,sql)
                db.run(c,"INSERT INTO schema_migrations VALUES (1)")
                db.run(c,"INSERT INTO organizations VALUES (?,?)",("existing","2026-01-01T00:00:00Z"))
                token=secrets.token_urlsafe(32)
                db.run(c,"INSERT INTO principals(id,org_id,label,role,token_hash,created_at) VALUES (?,?,?,?,?,?)",("existing-admin","existing","admin","admin",digest_token(token),"2026-01-01T00:00:00Z"))
            db.migrate()
            with TestClient(create_app(db)) as client:
                self.assertEqual(client.get("/health").json()["schema_version"],2)
                self.assertEqual(client.get("/api/v1/me",headers={"Authorization":"Bearer "+token}).json()["org_id"],"existing")
                self.assertEqual(client.get("/api/v1/service-health",headers={"Authorization":"Bearer "+token}).status_code,200)
class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=DB(os.environ.get("PRAETOR_TEST_DATABASE_URL") or "sqlite:///"+str(Path(self.tmp.name)/"reviews.db"))
        self.db.migrate()
        self.org="test-"+secrets.token_hex(5); self.other=self.org+"-other"
        self.admin=secrets.token_urlsafe(32); self.foreign=secrets.token_urlsafe(32)
        with self.db.transaction(write=True) as c:
            for org,token in ((self.org,self.admin),(self.other,self.foreign)):
                self.db.run(c,"INSERT INTO organizations VALUES (?,?)",(org,"2026-12-27T00:00:00Z"))
                self.db.run(c,"INSERT INTO principals(id,org_id,label,role,token_hash,created_at) VALUES (?,?,?,?,?,?)",
                            (org+"-admin",org,"admin","admin",digest_token(token),"2026-12-27T00:00:00Z"))
        self.client=TestClient(create_app(self.db)); self.client.__enter__()
    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.tmp.cleanup()
    def headers(self,token=None): return {"Authorization":"Bearer "+(token or self.admin)}
    def member(self,role):
        r=self.client.post("/api/v1/members",headers=self.headers(),json={"label":role,"role":role})
        self.assertEqual(r.status_code,201);return r.json()
    def review(self,token=None):
        plan={"resource_changes":[{"type":"aws_instance","change":{"actions":["create"]}}]}
        r=self.client.post("/api/v1/reviews",headers=self.headers(token),json={"kind":"plan","plan":plan,"rates":{"aws_instance":"120"},"budget":"100"})
        self.assertEqual(r.status_code,201);return r.json()
    def test_parallel_migration_and_bootstrap_no_regrant(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as workers:
            list(workers.map(lambda _:self.db.migrate(),range(2)))
        other=secrets.token_urlsafe(32)
        self.assertFalse(self.db.bootstrap("never-created",other))
        self.assertEqual(self.client.get("/api/v1/me",headers=self.headers(other)).status_code,401)
    def test_health_auth_and_spec(self):
        self.assertEqual(self.client.get("/health").json()["schema_version"],2)
        self.assertEqual(self.client.get("/api/v1/me").status_code,401)
        self.assertEqual(self.client.get("/api/v1/me",headers=self.headers("x"*43)).status_code,401)
        self.assertEqual(self.client.get("/api/v1/me",headers=self.headers()).json()["org_id"],self.org)
        spec=self.client.get("/openapi.json").json()
        self.assertIn("/api/v1/reviews",spec["paths"])
        self.assertIn("HTTPBearer",spec["components"]["securitySchemes"])
    def test_public_ui_and_asset_headers(self):
        page=self.client.get("/")
        self.assertEqual(page.status_code,200)
        self.assertIn("Connect to your workspace",page.text)
        self.assertNotIn(self.org,page.text)
        self.assertEqual(page.headers["Cache-Control"],"no-store")
        self.assertIn("script-src 'self'",page.headers["Content-Security-Policy"])
        self.assertNotIn("unsafe-inline",page.headers["Content-Security-Policy"])
        self.assertEqual(self.client.get("/workspace.js").status_code,200)
        self.assertEqual(self.client.get("/workspace.css").status_code,200)
        self.assertEqual(self.client.get("/api/v1/reviews").status_code,401)
    def test_independent_approval_and_export(self):
        reviewer=self.member("reviewer"); viewer=self.member("viewer"); r=self.review()
        path="/api/v1/reviews/"+r["id"]
        payload={"decision":"approve_review","note":"Confirmed review assumptions"}
        self.assertEqual(self.client.post(path+"/decision",headers=self.headers(),json=payload).status_code,409)
        self.assertEqual(self.client.post(path+"/decision",headers=self.headers(viewer["token"]),json=payload).status_code,403)
        res=self.client.post(path+"/decision",headers=self.headers(reviewer["token"]),json=payload)
        self.assertEqual(res.status_code,201)
        self.assertEqual(res.json()["decision"]["reviewer_id"],reviewer["id"])
        self.assertEqual(self.client.post(path+"/decision",headers=self.headers(reviewer["token"]),json=payload).status_code,409)
        export=self.client.get(path+"/export",headers=self.headers(viewer["token"])).json()
        self.assertEqual(export["review"]["decision"]["decision"],"approve_review")
        self.assertEqual(len(export["export_sha256"]),64)
    def test_isolation(self):
        r=self.review(); path="/api/v1/reviews/"+r["id"]; h=self.headers(self.foreign)
        self.assertEqual(self.client.get("/api/v1/reviews",headers=h).json(),[])
        self.assertEqual(self.client.get(path,headers=h).status_code,404)
        self.assertEqual(self.client.get(path+"/export",headers=h).status_code,404)
        self.assertEqual(self.client.post(path+"/decision",headers=h,json={"decision":"approve_review","note":"test"}).status_code,404)
        m=self.member("viewer")
        self.assertEqual(self.client.delete("/api/v1/members/"+m["id"],headers=h).status_code,404)
    def test_roles_revocation_and_payload(self):
        viewer=self.member("viewer"); h=self.headers(viewer["token"])
        self.assertEqual(self.client.get("/api/v1/members",headers=h).status_code,403)
        self.assertEqual(self.client.post("/api/v1/members",headers=h,json={"label":"x","role":"admin"}).status_code,403)
        self.assertEqual(self.client.post("/api/v1/reviews",headers=h,json={"kind":"plan","budget":100}).status_code,403)
        self.assertEqual(self.client.post("/api/v1/reviews",headers=self.headers(),json={"kind":"plan","budget":1,"plan":{"resource_changes":[],"sensitive":"not accepted"},"rates":{}}).status_code,422)
        self.assertEqual(self.client.delete("/api/v1/members/"+viewer["id"],headers=self.headers()).status_code,204)
        self.assertEqual(self.client.get("/api/v1/me",headers=h).status_code,401)
    def test_restart_and_posture(self):
        before=json.loads((FIXTURE/"inventory-before.json").read_text()); after=json.loads((FIXTURE/"inventory-after.json").read_text())
        r=self.client.post("/api/v1/reviews",headers=self.headers(),json={"kind":"posture","before":before,"after":after,"budget":"100"})
        self.assertEqual(r.status_code,201)
        data=r.json();self.assertEqual(data["report"]["cost_estimate"]["known_total_usd"],"140")
        with TestClient(create_app(self.db)) as second:
            saved=second.get("/api/v1/reviews/"+data["id"],headers=self.headers()).json()
            self.assertEqual(saved,data)
    def test_public_health_roles_persistence_cooldown_and_failures(self):
        from unittest.mock import patch
        import service_health
        self.assertEqual(self.client.get("/api/v1/service-health").status_code,401)
        viewer=self.member("viewer")
        self.assertEqual(self.client.post("/api/v1/service-health/azure/refresh",headers=self.headers(viewer["token"]),json={}).status_code,403)
        self.assertEqual(self.client.post("/api/v1/service-health/invalid/refresh",headers=self.headers(),json={}).status_code,422)
        self.assertEqual(self.client.post("/api/v1/service-health/azure/refresh",headers=self.headers(),json={"url":"https://example.invalid"}).status_code,422)
        # Shared cache in actual CI DB: reset only synthetic test DB rows.
        with self.db.transaction(write=True) as c:
            self.db.run(c,"DELETE FROM public_health_refresh")
            self.db.run(c,"DELETE FROM public_health_snapshots")
        summary={"reported_feed_items":0,"provider_updated_at":"2026-12-27T00:00:00Z","latest_item_published_at":None}
        with patch("service_health.fetch_summary",return_value=summary) as fetch:
            result=self.client.post("/api/v1/service-health/azure/refresh",headers=self.headers(),json={})
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json()["last_success"]["summary"],summary)
            self.assertEqual(self.client.post("/api/v1/service-health/azure/refresh",headers=self.headers(self.foreign),json={}).status_code,429)
            fetch.assert_called_once_with("azure")
        with self.db.transaction(write=True) as c:self.db.run(c,"UPDATE public_health_refresh SET next_refresh_at='1970-01-01T00:00:00Z' WHERE provider='azure'")
        with patch("service_health.fetch_summary",side_effect=service_health.FeedError("timeout")):
            second=self.client.post("/api/v1/service-health/azure/refresh",headers=self.headers(),json={})
            self.assertEqual(second.json()["latest_attempt"]["error"],"timeout")
            self.assertEqual(second.json()["last_success"]["summary"],summary)
        with TestClient(create_app(self.db)) as other:
            result=other.get("/api/v1/service-health",headers=self.headers(viewer["token"])).json()[0]
            self.assertEqual(result["latest_attempt"]["outcome"],"unavailable")
            self.assertEqual(result["last_success"]["summary"],summary)
            self.assertNotIn("actor",result)
    def test_retail_price_persistence_permissions_and_failure(self):
        from unittest.mock import patch
        from retail_prices import FeedError
        self.assertEqual(self.client.get("/api/v1/retail-prices").status_code,401)
        viewer=self.member("viewer"); endpoint="/api/v1/retail-prices/centralindia/refresh"
        self.assertEqual(self.client.post(endpoint,headers=self.headers(viewer["token"]),json={}).status_code,403)
        self.assertEqual(self.client.post("/api/v1/retail-prices/unknown/refresh",headers=self.headers(),json={}).status_code,422)
        self.assertEqual(self.client.post(endpoint,headers=self.headers(),json={"url":"https://example.invalid"}).status_code,422)
        with self.db.transaction(write=True) as c:
            self.db.run(c,"DELETE FROM public_health_refresh WHERE provider='retail-centralindia'")
            self.db.run(c,"DELETE FROM public_health_snapshots WHERE provider='retail-centralindia'")
        summary={"currency":"USD","retail_hourly_usd":"0.101","assumed_monthly_hours":730,"estimated_monthly_usd":"73.73"}
        with patch("retail_prices.fetch_summary",return_value=summary) as fetch:
            result=self.client.post(endpoint,headers=self.headers(),json={})
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json()["last_success"]["summary"],summary)
            self.assertEqual(self.client.post(endpoint,headers=self.headers(self.foreign),json={}).status_code,429)
            fetch.assert_called_once_with("centralindia")
        with self.db.transaction(write=True) as c:
            self.db.run(c,"UPDATE public_health_refresh SET next_refresh_at='1970-01-01T00:00:00Z' WHERE provider='retail-centralindia'")
        with patch("retail_prices.fetch_summary",side_effect=FeedError("timeout")):
            result=self.client.post(endpoint,headers=self.headers(),json={}).json()
            self.assertEqual(result["latest_attempt"]["outcome"],"unavailable")
            self.assertEqual(result["last_success"]["summary"],summary)
        with TestClient(create_app(self.db)) as other:
            results=other.get("/api/v1/retail-prices",headers=self.headers(viewer["token"])).json()
            self.assertEqual(len(results),3)
            india=next(r for r in results if r["preset"]=="centralindia")
            self.assertEqual(india["last_success"]["summary"],summary)
            self.assertEqual(india["latest_attempt"]["error"],"timeout")
        self.assertEqual(len(self.client.get("/api/v1/service-health",headers=self.headers()).json()),2)
    def test_duplicate_and_invalid_bodies(self):
        h={**self.headers(),"Content-Type":"application/json"}
        r=self.client.post("/api/v1/reviews",headers=h,content=b'{"kind":"plan","kind":"posture","budget":100}')
        self.assertEqual(r.status_code,400)
        r=self.client.post("/api/v1/reviews",headers=h,content=b"x"*(1048577))
        self.assertEqual(r.status_code,413)

if __name__=="__main__": unittest.main()
