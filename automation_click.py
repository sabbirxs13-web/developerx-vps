"""DeveloperX Browser Automation — click test (visible preview).

Run from Files: alada Browser window-te step-by-step dekhabe.
example.com khule 'More information...' link-e click kore iana.org-e jabe.
Network block hole local page diye click test kore PASS dekhabe.
Nijer site-e use korte URL ar link text bodle nio.
"""
# dx-seed-automation-click-v1
import os, shutil, time
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
PREVIEW = os.path.join(HERE, "automation_preview")
os.makedirs(PREVIEW, exist_ok=True)

def step(page, name, label):
    path = os.path.join(PREVIEW, name + ".png")
    page.screenshot(path=path)
    shutil.copyfile(path, os.path.join(PREVIEW, "latest.png"))
    print(f"STEP {name}: {label}", flush=True)
    time.sleep(1.2)  # preview-te dekhar jonno slow

LOCAL1 = """<html><head><title>Automation Click Test</title>
<style>body{font-family:sans-serif;background:#0b1120;color:#e2e8f0;padding:60px;text-align:center}
h1{color:#38bdf8}a{display:inline-block;margin-top:24px;padding:14px 28px;background:#2563eb;
color:#fff;border-radius:10px;font-size:20px;text-decoration:none}</style></head>
<body><h1>🤖 Browser Automation</h1><p>Network block, tai local page-e click test hocche.</p>
<a href="https://iana.example/second">More information...</a></body></html>"""
LOCAL2 = """<html><head><title>Second Page — Click Kaj Koreche!</title>
<style>body{font-family:sans-serif;background:#052e16;color:#dcfce7;padding:60px;text-align:center}
h1{color:#4ade80;font-size:42px}</style></head>
<body><h1>✅ Click Kaj Koreche!</h1><p>Automation link-e click kore ei page-e esheche.</p></body></html>"""

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
    page = browser.new_page(viewport={"width": 1152, "height": 720})
    print("AUTOMATION_CLICK_START browser khulche...", flush=True)
    ok = False
    try:
        page.goto("https://example.com", timeout=20000, wait_until="domcontentloaded")
        step(page, "click1_example", "example.com khuleche: " + page.title())
        print("Ekhon 'More information...' link-e click korchi...", flush=True)
        page.click("text=More information")
        page.wait_for_load_state("domcontentloaded", timeout=20000)
        step(page, "click2_iana", "click-er por page: " + page.title() + " | " + page.url)
        ok = "iana" in page.url
        print("URL:", page.url, flush=True)
    except Exception as e:
        print("Real site-e jete parini (network/proxy):", str(e)[:100], flush=True)
        print("Local page diye click test korchi...", flush=True)
        page = browser.new_page(viewport={"width": 1152, "height": 720})
        page.route("**iana.example/**", lambda r: r.fulfill(content_type="text/html", body=LOCAL2))
        page.set_content(LOCAL1)
        step(page, "click1_local", "local page khuleche")
        print("Ekhon link-e click korchi...", flush=True)
        page.click("text=More information")
        page.wait_for_load_state("domcontentloaded")
        step(page, "click2_local", "click-er por: " + page.title())
        ok = "Click Kaj Koreche" in page.title()
    step(page, "click3_done", "automation sesh")
    browser.close()
print("AUTOMATION_CLICK_PASS" if ok else "AUTOMATION_CLICK_FAIL", flush=True)
