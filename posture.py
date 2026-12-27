"""Offline normalized multi-cloud inventory governance; no provider SDKs or mutations."""
from __future__ import annotations
import argparse, json, sys, re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from praetor import parse, read, money, digest, escape, MAX_ITEMS
PROVIDERS=("aws","azure","gcp")
KINDS=("compute","storage","database")
CONTROLS={"owner_assigned":("low","Assign a documented service owner."),"backup_configured":("medium","Review retention and recovery requirements with the owner."),"encryption_documented":("medium","Have the owner verify approved encryption settings."),"logging_documented":("medium","Have the owner confirm required operational logs and retention.")}
ID=re.compile(r"^[A-Za-z0-9_-]{1,64}$")
def check_time(s):
    if not isinstance(s,str) or not s.endswith("Z"): raise ValueError("Expected UTC time ending Z")
    try: dt=datetime.fromisoformat(s[:-1]+"+00:00")
    except ValueError: raise ValueError("Invalid observation time")
    if dt.tzinfo!=timezone.utc: raise ValueError("Expected UTC observation")
    return dt
def normalize(doc):
    if not isinstance(doc,dict) or set(doc)!={"schema_version","observed_at","resources"} or doc["schema_version"]!="1":
        raise ValueError("Expected normalized inventory schema 1")
    check_time(doc["observed_at"])
    if not isinstance(doc["resources"],list) or len(doc["resources"])>MAX_ITEMS: raise ValueError("Invalid resource inventory")
    items={}
    for row in doc["resources"]:
        if not isinstance(row,dict) or set(row)!={"local_id","provider","kind","controls","estimated_monthly_usd"}: raise ValueError("Unexpected resource fields")
        i=row["local_id"]; c=row["controls"]
        if not isinstance(i,str) or not ID.fullmatch(i) or i in items: raise ValueError("Invalid or duplicate opaque local ID")
        if row["provider"] not in PROVIDERS or row["kind"] not in KINDS: raise ValueError("Unsupported provider or resource kind")
        if not isinstance(c,dict) or set(c)!=set(CONTROLS) or any(v is not None and type(v) is not bool for v in c.values()): raise ValueError("Controls require true, false or null")
        cost=row["estimated_monthly_usd"]
        if cost is not None: cost=str(money(cost))
        items[i]={**row,"estimated_monthly_usd":cost}
    return items
def assess(previous,current,budget):
    a,b=normalize(previous),normalize(current)
    if check_time(previous["observed_at"])>check_time(current["observed_at"]): raise ValueError("Previous observation cannot be newer")
    cap=money(budget); totals={p:Decimal(0) for p in PROVIDERS}
    unknown_cost=0; findings=[]; events=[]; inventory_hash=digest(current)
    drift={"added":len(b.keys()-a.keys()),"removed":len(a.keys()-b.keys()),"changed":0}
    def emit(event_type,severity,summary,refs):
        event={"schema_version":"1","source":"praetor-cloud","observed_at":current["observed_at"],"event_type":event_type,"severity":severity,"summary":summary,"evidence_refs":refs}
        events.append({**event,"event_id":digest(event)})
    for key,r in sorted(b.items()):
        evidence="asset-"+digest(key)[:24]
        before=a.get(key)
        if before and before!=r:
            drift["changed"]+=1
            emit("configuration_drift","info","Normalized governance inventory changed.",[evidence])
        if before is None: emit("inventory_added","info","New inventory record.",[evidence])
        if r["estimated_monthly_usd"] is None: unknown_cost+=1
        else: totals[r["provider"]]+=money(r["estimated_monthly_usd"])
        for control,(severity,recommendation) in CONTROLS.items():
            value=r["controls"][control]
            if value is True: continue
            status="not_documented" if value is False else "unknown"
            f={"evidence_ref":evidence,"provider":r["provider"],"kind":r["kind"],"control":control,"status":status,"recommendation":recommendation,"severity":severity if value is False else "info"}
            findings.append(f)
            emit("governance_review",f["severity"],"Governance documentation requires review: "+control+" ("+status+").",[evidence])
    for key in sorted(a.keys()-b.keys()):
        emit("inventory_removed","info","Inventory record no longer supplied; verify with owner.",["asset-"+digest(key)[:24]])
    known=sum(totals.values(),Decimal(0))
    if known>cap: emit("budget_review","medium","Known supplied monthly estimates exceed budget.",["inventory-"+inventory_hash[:24]])
    if unknown_cost: emit("estimate_incomplete","info","One or more estimates are missing.",["inventory-"+inventory_hash[:24]])
    summary={"schema_version":"1","previous_sha256":digest(previous),"current_sha256":inventory_hash,"observed_at":current["observed_at"],"count":len(b),"drift":drift,"policy_review_count":len(findings),"cost_estimate":{"provider_usd":{p:str(v) for p,v in totals.items()},"known_total_usd":str(known),"budget_usd":str(cap),"missing_estimates":unknown_cost,"known_over_budget":known>cap},"findings":findings,"events":events,"review_required":bool(findings or known>cap or unknown_cost or any(drift.values()))}
    return {**summary,"report_sha256":digest(summary)}
BASE=Path(__file__).resolve().parent
def render(report=None, form=None, error=False):
    import json
    from praetor import STYLE
    f=form or {}; before=f.get("before",(BASE/"fixtures/inventory-before.json").read_text()); after=f.get("after",(BASE/"fixtures/inventory-after.json").read_text())
    out=['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>PraetorCloud | Multi-cloud governance</title><style>',STYLE,'</style></head><body><header><a style="color:white" href="/">Deployment review</a><h1>Multi-cloud governance</h1><p>Offline normalized AWS, Azure and GCP inventory review. Inputs must contain only opaque IDs and control documentation status.</p></header><main>']
    if error: out.append('<section class="warning">Invalid normalized inventory or budget. Check the documented schema.</section>')
    if report:
        c=report["cost_estimate"]; d=report["drift"]
        out.append('<section><h2>Review summary</h2><div class="grid">')
        for k,v in [("Known monthly estimate","$"+c["known_total_usd"]),("Missing estimates",c["missing_estimates"]),("Governance records",report["policy_review_count"]),("Inventory drift",sum(d.values()))]:
            out.append('<div class="metric">'+escape(k)+'<strong>'+escape(v)+'</strong></div>')
        out.append('</div><p><strong>'+("REVIEW REQUIRED" if report["review_required"] else "No review flags under supplied inputs")+'</strong> — not a compliance certification.</p><table><tr><th>Provider</th><th>Known USD/month</th></tr>')
        for p,v in c["provider_usd"].items():out.append(f'<tr><td>{escape(p)}</td><td>{escape(v)}</td></tr>')
        out.append('</table><h3>Reviewer recommendations</h3><table><tr><th>Provider / kind</th><th>Control</th><th>Status</th><th>Review suggestion</th></tr>')
        for r in report["findings"]:out.append('<tr>'+''.join('<td>'+escape(x)+'</td>' for x in (r["provider"]+" / "+r["kind"],r["control"],r["status"],r["recommendation"]))+'</tr>')
        out.append('</table><details><summary>Hashed report and interoperability events</summary><pre>'+escape(json.dumps(report,indent=2))+'</pre></details></section>')
    out.append('<section><h2>Normalized snapshots</h2><p>Preloaded synthetic data; no cloud endpoints, account IDs, names or credentials. Documented status means asserted in the supplied input, not independently verified.</p><form method="post"><div class="grid"><div><label for="before">Previous inventory</label><textarea id="before" name="before" required>'+escape(before)+'</textarea></div><div><label for="after">Current inventory</label><textarea id="after" name="after" required>'+escape(after)+'</textarea></div></div><label for="budget">Monthly budget USD</label><input id="budget" name="budget" type="number" min="0" step=".01" value="'+escape(f.get("budget","100"))+'" required><p><button>Assess supplied inventory</button></p></form></section><footer>No actual changes or rollback; reviewer recommendations only.</footer></main></body></html>')
    return ''.join(out).encode()
def main():
    p=argparse.ArgumentParser();p.add_argument("previous");p.add_argument("current");p.add_argument("--budget",required=True)
    args=p.parse_args()
    try: print(json.dumps(assess(read(args.previous),read(args.current),args.budget),indent=2));return 0
    except (ValueError,TypeError,OverflowError,RecursionError,OSError):print("Invalid inventory",file=sys.stderr);return 2
if __name__=="__main__":raise SystemExit(main())
