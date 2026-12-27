"""Bounded, single-user latency benchmark for the local synthetic PraetorCloud API."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import http.client
import json
import math
import os
from pathlib import Path
import platform
import secrets
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
MAX_SAMPLES=100
WARMUP=5
PLAN={"kind":"plan","budget":"100","plan":{"resource_changes":[{"type":"aws_instance","change":{"actions":["create"]}},{"type":"aws_db_instance","change":{"actions":["delete"]}}]},"rates":{"aws_instance":"120","aws_db_instance":"35"}}

def summarize(times):
    if not times:raise ValueError("No latency samples")
    ordered=sorted(times)
    def pct(p):return ordered[math.ceil(p*len(ordered))-1]
    return {"samples":len(ordered),"mean_ms":round(statistics.mean(ordered),3),
            "median_ms":round(statistics.median(ordered),3),"p95_ms":round(pct(.95),3),
            "min_ms":round(ordered[0],3),"max_ms":round(ordered[-1],3)}

def benchmark(samples=50):
    if type(samples) is not int or not 1<=samples<=MAX_SAMPLES:
        raise ValueError("Samples must be 1..100 per operation")
    import fastapi,uvicorn
    started=datetime.now(timezone.utc).isoformat()
    with tempfile.TemporaryDirectory(prefix="praetor-local-bench-") as temp:
        token=secrets.token_urlsafe(32)
        env={k:v for k,v in os.environ.items() if k.upper() in ("PATH","SYSTEMROOT","WINDIR","TMP","TEMP","TMPDIR")}
        env.update(DATABASE_URL="sqlite:///"+str(Path(temp)/"benchmark.db"),PRAETOR_BOOTSTRAP_ORG="benchmark",PRAETOR_BOOTSTRAP_TOKEN=token,PRAETOR_HOSTED="0",PYTHONUTF8="1")
        with socket.socket() as s:
            s.bind(("127.0.0.1",0));port=s.getsockname()[1]
        process=subprocess.Popen([sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1","--port",str(port),"--workers","1","--no-access-log","--log-level","warning"],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        client=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
        def request(method,path,body=None,expected=200):
            payload=json.dumps(body,separators=(",",":")).encode() if body is not None else None
            headers={"Authorization":"Bearer "+token}
            if payload is not None:headers["Content-Type"]="application/json"
            start=time.perf_counter_ns()
            client.request(method,path,body=payload,headers=headers)
            response=client.getresponse();raw=response.read(2_000_001)
            elapsed=(time.perf_counter_ns()-start)/1_000_000
            if response.status!=expected or len(raw)>2_000_000:
                raise RuntimeError("Unexpected benchmark response status or size; aborting")
            return elapsed,json.loads(raw)
        try:
            for _ in range(100):
                try:
                    request("GET","/health")
                    break
                except (OSError,http.client.HTTPException):
                    client.close()
                if process.poll() is not None:raise RuntimeError("Local server exited")
                time.sleep(.1)
            else:raise RuntimeError("Local startup deadline exceeded")
            # Warm-up and create measurements occur first, then fixed-population read tests.
            # No third-party service-health refresh, cloud connection, or network target input.
            metrics={}
            for _ in range(WARMUP):request("POST","/api/v1/reviews",PLAN,201)
            ids=[];times=[]
            for _ in range(samples):
                t,r=request("POST","/api/v1/reviews",PLAN,201);times.append(t)
                if r["report"]["known_new_monthly_usd"]!="120":raise RuntimeError("Unexpected synthetic review result")
                ids.append(r["id"])
            metrics["create_plan_review"]=summarize(times)
            routes={"list_20_reviews":"/api/v1/reviews?limit=20&offset=0","get_review":"/api/v1/reviews/"+ids[0],"export_review":"/api/v1/reviews/"+ids[0]+"/export","service_health_cached_view":"/api/v1/service-health"}
            for name,path in routes.items():
                for _ in range(WARMUP):request("GET",path)
                times=[]
                for _ in range(samples):
                    t,_=request("GET",path);times.append(t)
                metrics[name]=summarize(times)
            size=Path(temp,"benchmark.db").stat().st_size
            return {"schema_version":1,"started_at_utc":started,"finished_at_utc":datetime.now(timezone.utc).isoformat(),
                    "environment":{"python":platform.python_version(),"os":platform.system(),"kernel":platform.release(),"architecture":platform.machine(),"reported_logical_cpu_count":os.cpu_count(),"fastapi":fastapi.__version__,"uvicorn":uvicorn.__version__,"sqlite":sqlite3.sqlite_version},
                    "configuration":{"transport":"HTTP/1.1 loopback keep-alive","server":"Uvicorn main:app, one worker","db":"temporary SQLite file","concurrency":1,"warmup_per_operation":WARMUP,"samples_per_operation":samples,"total_measured_requests":samples*len(metrics),"measured_errors":0,"stored_review_count":samples+WARMUP,"database_file_bytes":size,"synthetic_plan_changes":2,"list_page_size":20,"outbound_provider_requests":0},
                    "latency":metrics,
                    "scope":"Sequential local latency, not production throughput, hosted network latency, cold start, or multi-user capacity."}
        finally:
            client.close();process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples",type=int,default=50,choices=range(1,MAX_SAMPLES+1),metavar="1..100")
    args=parser.parse_args()
    print(json.dumps(benchmark(args.samples),indent=2))
