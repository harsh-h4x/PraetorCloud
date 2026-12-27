"""Start the real Uvicorn entry point, call HTTP, restart and verify SQLite persistence."""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request,urlopen
from urllib.error import HTTPError

def http(base,path,token=None,body=None):
    headers={"Authorization":"Bearer "+token} if token else {}
    payload=None
    if body is not None:
        headers["Content-Type"]="application/json"
        payload=json.dumps(body).encode()
    try:
        with urlopen(Request(base+path,headers=headers,data=payload),timeout=5) as r:
            return r.status,json.loads(r.read())
    except HTTPError as e:
        return e.code,json.loads(e.read())

with tempfile.TemporaryDirectory() as tmp:
    token=secrets.token_urlsafe(32)
    env={**os.environ,"DATABASE_URL":"sqlite:///"+str(Path(tmp)/"smoke.db"),
         "PRAETOR_BOOTSTRAP_ORG":"smoke","PRAETOR_BOOTSTRAP_TOKEN":token,"PRAETOR_HOSTED":"0"}
    with socket.socket() as s:
        s.bind(("127.0.0.1",0));port=s.getsockname()[1]
    base=f"http://127.0.0.1:{port}"
    p=None
    def launch():
        p=subprocess.Popen([sys.executable,"-m","uvicorn","controlplane:app","--host","127.0.0.1","--port",str(port),"--no-access-log"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                if http(base,"/health")[0]==200:return p
            except OSError:pass
            if p.poll() is not None:raise RuntimeError("Server exited")
            time.sleep(.1)
        p.terminate();p.wait(timeout=10);raise RuntimeError("Startup timeout")
    def stop(p):
        p.terminate();p.wait(timeout=10)
    try:
        p=launch()
        assert http(base,"/api/v1/me")[0]==401
        status,m=http(base,"/api/v1/members",token,{"label":"second","role":"reviewer"})
        assert status==201
        status,r=http(base,"/api/v1/reviews",token,{"kind":"plan","budget":"100","plan":{"resource_changes":[{"type":"aws_instance","change":{"actions":["create"]}}]},"rates":{"aws_instance":"120"}})
        assert status==201 and r["report"]["known_new_monthly_usd"]=="120"
        path="/api/v1/reviews/"+r["id"]
        assert http(base,path+"/decision",token,{"decision":"approve_review","note":"Self decision blocked"})[0]==409
        assert http(base,path+"/decision",m["token"],{"decision":"approve_review","note":"Reviewed supplied synthetic assumptions"})[0]==201
        stop(p);p=None
        del env["PRAETOR_BOOTSTRAP_ORG"],env["PRAETOR_BOOTSTRAP_TOKEN"]
        p=launch()
        status,saved=http(base,path+"/export",m["token"])
        assert status==200 and saved["review"]["decision"]["decision"]=="approve_review"
        print("Real HTTP service: auth, review, independent decision, restart persistence and export PASS")
    finally:
        if p is not None:stop(p)
