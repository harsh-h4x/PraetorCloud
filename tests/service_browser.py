"""Real authenticated browser workflow against the same-origin Uvicorn service."""
import json, os, secrets, socket, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright, expect
ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
    token=secrets.token_urlsafe(32)
    env={**os.environ,"DATABASE_URL":"sqlite:///"+str(Path(tmp)/"ui.db"),
         "PRAETOR_BOOTSTRAP_ORG":"browser-test","PRAETOR_BOOTSTRAP_TOKEN":token,"PRAETOR_HOSTED":"0"}
    # A distinct org is provisioned by operator after startup; its access is tested through the browser.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    base=f"http://127.0.0.1:{port}"
    # Test-only deterministic public-feed transport; live provider availability is not asserted by CI.
    launch_code="""import service_health, retail_prices, uvicorn, sys
service_health.fetch_summary=lambda provider: {"reported_feed_items":0,"provider_updated_at":"2026-01-01T00:00:00Z","latest_item_published_at":None} if provider=="azure" else {"indicator":"none","reported_status":"Operational","provider_updated_at":"2026-01-01T00:00:00Z"}
retail_prices.fetch_summary=lambda preset: {"region":preset,"sku":"Standard_D2s_v5","currency":"USD","unit":"1 Hour","effective_start_at":"2021-11-01T00:00:00Z","retail_hourly_usd":"0.101","assumed_monthly_hours":730,"estimated_monthly_usd":"73.73"}
uvicorn.run("controlplane:app",host="127.0.0.1",port=int(sys.argv[1]),access_log=False)
"""
    proc=subprocess.Popen([sys.executable,"-c",launch_code,str(port)],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                with urlopen(base+"/health",timeout=3) as r:
                    if r.status==200:break
            except OSError:pass
            if proc.poll() is not None:raise RuntimeError("Server exited")
            time.sleep(.1)
        else:raise RuntimeError("Server not ready")
        foreign=subprocess.check_output([sys.executable,"controlplane.py","provision-org","other-browser-org"],cwd=ROOT,env=env,text=True).strip()
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.getenv("CHROMIUM"),headless=True,args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":1280,"height":900},accept_downloads=True)
            errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(base)
            expect(page.get_by_role("heading",name="Connect to your workspace")).to_be_visible()
            expect(page.locator("#workspace")).to_be_hidden()
            def login(t,role):
                page.get_by_label("Workspace access token").fill(t)
                page.get_by_role("button",name="Sign in").click()
                expect(page.locator("#identity")).to_contain_text(role)
            def issue(label,role):
                page.get_by_label("Opaque member label").fill(label)
                page.get_by_label("Role",exact=True).select_option(role)
                page.get_by_role("button",name="Issue credential").click()
                expect(page.locator("#newCredential")).to_be_visible()
                value=page.get_by_label("One-time access token").input_value()
                assert len(value)>=43
                page.get_by_role("button",name="Clear displayed token").click()
                expect(page.locator("#newCredential")).to_be_hidden()
                return value
            login(token,"admin")
            expect(page.get_by_role("button",name="Download retail quote snapshot")).to_be_disabled()
            page.get_by_role("button",name="Refresh Azure public RSS").click()
            expect(page.get_by_text("Reported RSS items")).to_be_visible()
            expect(page.get_by_text("Public feed refreshed.")).to_be_visible()
            page.get_by_role("button",name="Refresh Azure Standard_D2s_v5 · Central India").click()
            expect(page.get_by_text("Retail quote refreshed.")).to_be_visible()
            expect(page.locator("#retailCards").get_by_text("73.73",exact=True)).to_be_visible()
            expect(page.get_by_text("Refresh every regional quote successfully",exact=False)).to_be_visible()
            page.get_by_role("button",name="Refresh Azure Standard_D2s_v5 · East US").click()
            expect(page.get_by_text("Retail quote refreshed.")).to_be_visible()
            page.get_by_role("button",name="Refresh Azure Standard_D2s_v5 · West Europe").click()
            expect(page.get_by_text("Lowest cached estimate:",exact=False)).to_be_visible()
            expect(page.locator("#retailCards").get_by_text("Range: $0.00.",exact=False)).to_be_visible()
            with page.expect_download() as quote_info:
                page.get_by_role("button",name="Download retail quote snapshot").click()
            snapshot=json.loads(Path(quote_info.value.path()).read_text())
            assert snapshot["schema_version"]==1
            assert snapshot["kind"]=="azure_public_retail_quote_snapshot"
            assert snapshot["assumed_monthly_hours"]==730
            assert "Range: $0.00" in snapshot["comparison"]
            assert {q["preset"] for q in snapshot["quotes"]}=={"centralindia","eastus","westeurope"}
            assert all(q["last_success"]["summary"]["estimated_monthly_usd"]=="73.73" for q in snapshot["quotes"])
            assert all(q["last_success"]["observed_at"]==q["latest_attempt"]["observed_at"] for q in snapshot["quotes"])
            assert token not in json.dumps(snapshot)
            reviewer=issue("reviewer-one","reviewer")
            viewer=issue("viewer-one","viewer")
            page.get_by_role("button",name="Create review").click()
            expect(page.get_by_text("$120.00",exact=True)).to_be_visible()
            expect(page.get_by_text("An independent reviewer must decide this record.")).to_be_visible()
            expect(page.locator("#decisionForm")).to_be_hidden()
            page.get_by_role("button",name="Sign out").click()
            expect(page.locator("#workspace")).to_be_hidden()
            expect(page.locator("#history")).to_be_empty()
            login(foreign,"other-browser-org")
            expect(page.get_by_text("No saved reviews on this page.")).to_be_visible()
            page.get_by_role("button",name="Sign out").click()
            login(reviewer,"reviewer")
            expect(page.locator("#membersPanel")).to_be_hidden()
            page.get_by_role("button",name="Open",exact=True).click()
            expect(page.locator("#decisionForm")).to_be_visible()
            page.get_by_label("Review note (no secrets)").fill("Reviewed supplied synthetic estimate")
            page.get_by_role("button",name="Record decision").click()
            expect(page.locator("#decisionInfo")).to_contain_text("approve_review")
            page.get_by_role("button",name="Sign out").click()
            login(viewer,"viewer")
            expect(page.locator("#createPanel")).to_be_hidden()
            expect(page.locator("#membersPanel")).to_be_hidden()
            expect(page.get_by_role("button",name="Refresh Azure public RSS")).to_have_count(0)
            expect(page.get_by_role("button",name="Refresh Azure Standard_D2s_v5 · Central India")).to_have_count(0)
            expect(page.locator("#retailCards").get_by_text("73.73",exact=True)).to_have_count(3)
            expect(page.get_by_text("Lowest cached estimate:",exact=False)).to_be_visible()
            expect(page.get_by_text("Reported RSS items")).to_be_visible()
            page.get_by_role("button",name="Open",exact=True).click()
            expect(page.locator("#decisionForm")).to_be_hidden()
            expect(page.locator("#decisionInfo")).to_contain_text("approve_review")
            if os.getenv("PRAETOR_SCREENSHOT"):
                page.screenshot(path=os.environ["PRAETOR_SCREENSHOT"],full_page=True)
            with page.expect_download() as info:
                page.get_by_role("button",name="Download evidence").click()
            export=json.loads(Path(info.value.path()).read_text())
            assert export["review"]["decision"]["decision"]=="approve_review"
            assert export["review"]["report"]["known_new_monthly_usd"]=="120"
            assert page.evaluate("Object.keys(localStorage).length + Object.keys(sessionStorage).length")==0
            assert page.context.cookies()==[]
            page.reload()
            expect(page.get_by_role("heading",name="Connect to your workspace")).to_be_visible()
            expect(page.locator("#workspace")).to_be_hidden()
            assert not errors,errors
            browser.close()
        print("Authenticated Chromium workflow: login, member issuance, plan review, tenant isolation, independent decision, viewer permissions, deterministic public-health fixture transport, export, reload logout PASS")
    finally:
        proc.terminate();proc.wait(timeout=10)
