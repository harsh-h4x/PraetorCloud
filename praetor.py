"""Offline deployment review. No cloud calls, state changes or infrastructure execution."""
import argparse, hashlib, html, json, math, sys
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs
MAX_BYTES=1_048_576
MAX_ITEMS=2000
def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",",":"), ensure_ascii=True, allow_nan=False).encode()
def digest(value): return hashlib.sha256(canonical(value)).hexdigest()
def unique_pairs(pairs):
    d={}
    for k,v in pairs:
        if k in d: raise ValueError("Duplicate JSON key")
        d[k]=v
    return d
def reject_constant(v): raise ValueError("Non-finite JSON number")
def parse(raw):
    if len(raw.encode()) > MAX_BYTES: raise ValueError("Input too large")
    v=json.loads(raw,object_pairs_hook=unique_pairs,parse_constant=reject_constant)
    try: canonical(v)
    except (ValueError, RecursionError): raise ValueError("Invalid JSON")
    return v
def money(v):
    if isinstance(v,bool): raise ValueError("A rate or budget must be a nonnegative monetary value")
    try: n=Decimal(str(v))
    except (InvalidOperation,ValueError): raise ValueError("Invalid monetary value")
    if not n.is_finite() or n<0 or n>Decimal("1000000000"): raise ValueError("Monetary value outside supported range")
    return n
def review(plan,rates,budget):
    """Estimate incremental monthly cost under supplied static per-resource rates."""
    budget=money(budget)
    if not isinstance(plan,dict) or not isinstance(plan.get("resource_changes"),list): raise ValueError("Expected Terraform show -json resource_changes")
    if not isinstance(rates,dict): raise ValueError("Expected rate table object")
    if len(plan["resource_changes"])>MAX_ITEMS or len(rates)>MAX_ITEMS: raise ValueError("Too many items")
    rate={k:money(v) for k,v in rates.items()}
    counts={k:0 for k in ("create","update","delete","replace","no-op","read","unknown")}
    details=[]; flags=[]; unknown=set(); net=Decimal(0); added=Decimal(0); removed=Decimal(0)
    for row in plan["resource_changes"]:
        if not isinstance(row,dict) or not isinstance(row.get("type"),str) or not isinstance(row.get("change"),dict): raise ValueError("Malformed resource change")
        typ=row["type"]
        if not typ or len(typ)>200: raise ValueError("Invalid resource type")
        a=row["change"].get("actions")
        if a==["create"]: op="create"
        elif a==["delete"]: op="delete"
        elif a in (["create","delete"],["delete","create"]): op="replace"
        elif a==["update"]: op="update"
        elif a==["no-op"]: op="no-op"
        elif a==["read"]: op="read"
        else: op="unknown"
        counts[op]+=1
        # Rates apply to an entire synthetic instance per month, independent of sizing.
        # Updates and replacements may change pricing; deliberately not inferred.
        if op in ("create","delete"):
            if typ not in rate: unknown.add(typ)
            elif op=="create": added+=rate[typ]
            else: removed+=rate[typ]
        details.append({"type":typ,"action":op})
    net=added-removed
    if counts["delete"] or counts["replace"]: flags.append("Destructive or replacement action requires explicit human review")
    if counts["update"] or counts["replace"]: flags.append("Update/replacement cost change is unestimated; verify both resource configurations")
    if counts["unknown"]: flags.append("Unrecognized plan actions; manual classification required")
    if unknown: flags.append("Missing rate assumptions for known create/delete actions")
    # Use gross known creation charges conservatively; do not offset using deletes.
    if added>budget: flags.append("Known monthly new-resource charges exceed change budget")
    incomplete=bool(unknown or counts["unknown"] or counts["replace"] or counts["update"])
    status="REVIEW REQUIRED" if flags else "WITHIN ASSUMPTIONS"
    details.sort(key=lambda x:(x["type"],x["action"]))
    report={"schema":1,"plan_sha256":digest(plan),"rates_sha256":digest(rates),"budget_monthly_usd":str(budget),"known_new_monthly_usd":str(added),"known_removed_monthly_usd":str(removed),"known_net_delta_usd":str(net),"complete_under_static_assumptions":not incomplete,"counts":counts,"unknown_rate_types":sorted(unknown),"flags":flags,"status":status,"resource_types":details}
    return {**report,"report_sha256":digest(report)}
def receipt(report,reviewer,decision,note):
    if not reviewer.strip() or len(reviewer)>100 or len(note)>1000 or decision not in ("defer","acknowledge"):
        raise ValueError("Supply reviewer, defer/acknowledge decision and concise note")
    r={"schema":1,"report_sha256":report["report_sha256"],"reviewer_label":reviewer,"decision":decision,"note":note,"disclaimer":"Self-attested local acknowledgement; not authorization, identity proof, or deployment approval."}
    return {**r,"receipt_sha256":digest(r)}
def escape(v): return html.escape(str(v),quote=True)
STYLE="""*{box-sizing:border-box}body{margin:0;font:15px system-ui;background:#eef3f3;color:#142c34}header{background:#16353b;color:white;padding:28px 5vw}h1{margin:0;font-size:34px}header p{max-width:720px;color:#cbdede;margin:8px 0}main{max-width:1180px;margin:auto;padding:24px}h2{font-size:19px;margin-top:0}section{background:white;border:1px solid #d6e2e3;border-radius:14px;padding:20px;margin-bottom:20px;box-shadow:0 3px 12px #142c3408}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}.metric{border-left:4px solid #138278;background:#f0f7f5;padding:16px;border-radius:7px}.metric strong{display:block;font-size:26px;margin-top:5px}label{display:block;font-weight:650;margin:10px 0}textarea,input,select{width:100%;font:inherit;padding:10px;border:1px solid #a8bdbc;border-radius:7px}textarea{font:12px monospace;min-height:165px}button{background:#006f66;color:white;border:0;border-radius:8px;padding:12px 20px;font-weight:650;cursor:pointer}.warning{background:#fff3dc;padding:12px;border-left:4px solid #9a6912}.clean{background:#e1f3ed;padding:12px;border-left:4px solid #138278}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:8px;border-bottom:1px solid #d6e2e3}code,pre{white-space:pre-wrap;overflow-wrap:anywhere}footer{color:#52676d}a{color:#006f66}"""
BASE=Path(__file__).resolve().parent
def render(form=None, report=None, review_receipt=None,error=None):
    form=form or {}
    plan=form.get("plan",(BASE/"fixtures/plan.json").read_text()); rates=form.get("rates",(BASE/"fixtures/rates.json").read_text())
    parts=['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>PraetorCloud | Deployment review</title><style>',STYLE,'</style></head><body><header><div>OFFLINE CLOUD ENGINEERING / REVIEW LAB</div><a style="color:white" href="/posture">Multi-cloud governance</a><h1>PraetorCloud</h1><p>Review planned infrastructure changes, model monthly impact using your assumptions, and capture decision evidence before deployment. No cloud connections or infrastructure changes.</p></header><main>']
    if error: parts.append('<section class="warning">'+escape(error)+'</section>')
    if report:
        parts.append('<section><h2>Readiness review</h2><div class="'+("warning" if report["flags"] else "clean")+'"><strong>'+escape(report["status"])+'</strong> — not a deployment approval</div><div class="grid">')
        for name,val in [("Monthly new charges","$"+report["known_new_monthly_usd"]),("Monthly change budget","$"+report["budget_monthly_usd"]),("Known net estimate","$"+report["known_net_delta_usd"]),("Actions requiring review",report["counts"]["delete"]+report["counts"]["replace"]+report["counts"]["unknown"])]:
            parts.append(f'<div class="metric">{escape(name)}<strong>{escape(val)}</strong></div>')
        parts.append('</div><h3>Action inventory</h3><table><tr><th>Action</th><th>Count</th></tr>')
        for k,v in report["counts"].items(): parts.append(f'<tr><td>{escape(k)}</td><td>{v}</td></tr>')
        parts.append('</table><h3>Review notes</h3>')
        if report["flags"]: parts.append('<ul>'+''.join('<li>'+escape(f)+'</li>' for f in report["flags"])+'</ul>')
        else: parts.append('<p>No flags under supplied assumptions. Independently verify actual pricing and policy before deployment.</p>')
        parts.append('<details><summary>Evidence report / hashes</summary><pre>'+escape(json.dumps(report,indent=2))+'</pre></details></section>')
    if review_receipt: parts.append('<section><h2>Self-attested review receipt</h2><pre>'+escape(json.dumps(review_receipt,indent=2))+'</pre></section>')
    parts.append('<section><h2>Review a local plan</h2><p>Preloaded fictitious data. For a real project, use a sanitized plan containing only resource type and change actions. Never paste secrets or complete unredacted plans. Static USD rates below are examples, not provider pricing.</p><form method="post"><div class="grid"><div><label for="plan">Plan JSON</label><textarea id="plan" name="plan" required>'+escape(plan)+'</textarea></div><div><label for="rates">Monthly USD / resource</label><textarea id="rates" name="rates" required>'+escape(rates)+'</textarea></div></div><label for="budget">Maximum known new monthly charges (USD)</label><input id="budget" name="budget" type="number" min="0" step="0.01" required value="'+escape(form.get("budget","100"))+'"><label for="reviewer">Reviewer label (optional)</label><input id="reviewer" name="reviewer" maxlength="100" placeholder="Demo operator" value="'+escape(form.get("reviewer",""))+'"><label for="decision">Self-attested acknowledgement</label><select name="decision" id="decision"><option value="defer">Defer</option><option value="acknowledge">Acknowledge report only</option></select><label for="note">Note (optional)</label><input id="note" name="note" maxlength="1000" value="'+escape(form.get("note",""))+'"><p><button>Generate review</button></p></form></section><footer>Local demo • No authentication, no persistence, no provider API, no actual deployment. Report hashes support comparison, not authenticity.</footer></main></body></html>')
    return ''.join(parts).encode()
class Handler(BaseHTTPRequestHandler):
    def send(self,status,body,kind="text/html; charset=utf-8"):
        self.send_response(status);self.send_header("Content-Type",kind);self.send_header("Content-Length",str(len(body)));self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'");self.end_headers();self.wfile.write(body)
    def do_GET(self):
        if self.path=="/posture":
            import posture
            return self.send(200,posture.render())
        if self.path=="/health": return self.send(200,b'{"status":"ok"}',"application/json")
        self.send(200,render()) if self.path=="/" else self.send(404,b"Not found","text/plain")
    def do_POST(self):
        if self.path not in ("/","/posture"): return self.send(404,b"Not found","text/plain")
        f={}
        try:
            if self.headers.get_content_type()!="application/x-www-form-urlencoded": raise ValueError("Unsupported form encoding")
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=2*MAX_BYTES: raise ValueError("Invalid request length")
            f={k:v[0] for k,v in parse_qs(self.rfile.read(n).decode(),keep_blank_values=True,max_num_fields=8).items()}
            if self.path=="/posture":
                import posture
                return self.send(200,posture.render(posture.assess(parse(f["before"]),parse(f["after"]),f["budget"]),f))
            r=review(parse(f["plan"]),parse(f["rates"]),f["budget"])
            rr=receipt(r,f.get("reviewer",""),f.get("decision","defer"),f.get("note","")) if f.get("reviewer","").strip() else None
            self.send(200,render(f,r,rr))
        except (ValueError,KeyError,TypeError,RecursionError,OverflowError):
            if self.path=="/posture":
                import posture
                return self.send(400,posture.render(error=True))
            self.send(400,render(error="Invalid inputs; check JSON, limits, budget and receipt values."))
    def log_message(self,*args): pass
def read(path):
    with open(path,"rb") as f: b=f.read(MAX_BYTES+1)
    if len(b)>MAX_BYTES: raise ValueError("Input too large")
    return parse(b.decode())
def main():
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest="cmd",required=True)
    s=sub.add_parser("serve");s.add_argument("--port",type=int,default=8080)
    c=sub.add_parser("review");c.add_argument("plan");c.add_argument("rates");c.add_argument("--budget",required=True)
    a=p.parse_args()
    if a.cmd=="serve":
        ThreadingHTTPServer(("127.0.0.1",a.port),Handler).serve_forever()
    else:
        try:
            r=review(read(a.plan),read(a.rates),a.budget);print(json.dumps(r,indent=2));return 1 if r["flags"] else 0
        except (OSError,ValueError,TypeError,RecursionError,OverflowError): print("Invalid inputs",file=sys.stderr);return 2
if __name__=="__main__": raise SystemExit(main())
