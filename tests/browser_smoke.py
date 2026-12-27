"""Optional local Chromium smoke and visual capture (Playwright + Pillow)."""
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from PIL import Image
import io, os, json
ROOT=Path(__file__).resolve().parents[1]
frames=[]
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=os.environ.get("CHROMIUM","/usr/bin/chromium"),headless=True,args=['--no-sandbox'])
    page=b.new_page(viewport={'width':1200,'height':850})
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto((ROOT/'docs/index.html').as_uri())
    frames.append(page.screenshot())
    page.get_by_role("button",name="Assess inventory").click()
    expect(page.get_by_text("$140.00",exact=True)).to_be_visible()
    expect(page.get_by_text("REVIEW REQUIRED",exact=False)).to_be_visible()
    page.locator("#invout").scroll_into_view_if_needed()
    frames.append(page.screenshot())
    page.screenshot(path=str(ROOT/'docs/governance-demo.png'),full_page=False)
    with page.expect_download() as download_info:
        page.get_by_role("button",name="Download report JSON").click()
    download=download_info.value
    report=json.loads(Path(download.path()).read_text())
    assert report["known_total_cents"]==14000 and report["missing_estimates"]==1 and report["drift"]=={"added":2,"removed":1,"changed":2}
    page.get_by_role("button",name="Deployment readiness").click()
    page.get_by_role("button",name="Review deployment").click()
    expect(page.get_by_text("$120.00",exact=True)).to_be_visible()
    expect(page.get_by_text("$85.00",exact=True)).to_be_visible()
    page.locator("#planout").scroll_into_view_if_needed()
    frames.append(page.screenshot())
    page.get_by_role("button",name="Public service health").click()
    expect(page.get_by_role("link",name="Official Azure status")).to_be_visible()
    frames.append(page.screenshot())
    page.get_by_role("button",name="Inventory governance").click()
    page.locator("#after").fill("{}")
    page.get_by_role("button",name="Assess inventory").click()
    expect(page.get_by_text("Invalid inventory",exact=False)).to_be_visible()
    assert not errors,errors
    b.close()
imgs=[Image.open(io.BytesIO(x)).convert('RGB').resize((900,638)) for x in frames]
imgs[0].save(ROOT/'docs/workflow-demo.gif',save_all=True,append_images=imgs[1:],duration=[1700,2500,2500,2000],loop=0,optimize=True)
print("Browser E2E: inventory, JSON download, deployment, service links, invalid input PASS")
