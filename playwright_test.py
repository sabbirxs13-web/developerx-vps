"""DeveloperX Playwright automation — VISIBLE mode.

Run from Files: Alada Browser window-te step-by-step screenshot preview dekhabe.
Prottek step-e automation_preview/latest.png update hoy (panel auto-refresh kore).
Nijer script-eo evabe screenshot automation_preview/latest.png te save korlei
panel preview dekhabe.
"""
import os, shutil, time
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
PREVIEW = os.path.join(HERE, "automation_preview")
os.makedirs(PREVIEW, exist_ok=True)
HTML = """<html><head><title>DeveloperX PW Test</title>
<style>body{font-family:sans-serif;background:#0b1120;color:#e2e8f0;padding:40px}
h1{color:#38bdf8}input{padding:10px;font-size:16px;border-radius:8px}
button{padding:10px 18px;font-size:16px;background:#2563eb;color:#fff;border:0;border-radius:8px}</style>
</head><body>
<h1>Playwright Automation OK</h1><p>বাংলা ফন্ট টেস্ট — ঢাকা</p>
<input id=q placeholder="type here"><button id=b onclick="document.title='Clicked:'+document.getElementById('q').value;document.body.insertAdjacentHTML('beforeend','<h2 id=done>Clicked: '+document.getElementById('q').value+'</h2>')">Go</button>
</body></html>"""

def step(page, name, label):
    path = os.path.join(PREVIEW, name + ".png")
    page.screenshot(path=path)
    shutil.copyfile(path, os.path.join(PREVIEW, "latest.png"))
    print(f"STEP {name}: {label}", flush=True)
    time.sleep(1.4)  # user jeno preview-te step-ta dekhte pay

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
    page = browser.new_page(viewport={"width": 1152, "height": 720})
    print("PLAYWRIGHT_START visible automation preview on", flush=True)
    page.set_content(HTML)
    step(page, "step1_open", "local page opened")
    page.fill("#q", "DeveloperX QA")
    step(page, "step2_type", "typed DeveloperX QA")
    page.click("#b")
    assert page.title() == "Clicked:DeveloperX QA", page.title()
    step(page, "step3_click", "clicked Go, title=" + page.title())
    print("PLAYWRIGHT_LOCAL_PASS title=", page.title(), flush=True)
    try:
        page.goto("https://example.com", timeout=20000, wait_until="domcontentloaded")
        step(page, "step4_example", "example.com loaded: " + page.title())
        print("PLAYWRIGHT_EXAMPLE_PASS title=", page.title(), flush=True)
    except Exception as e:
        print("PLAYWRIGHT_EXAMPLE_SKIP (network/proxy):", str(e)[:120], flush=True)
        # failed navigation-er por purono page-e set_content crash kore (exit 1) —
        # notun page-e result dekhai, jate SKIP holeo script exit 0-te sesh hoy
        try:
            page = browser.new_page(viewport={"width": 1152, "height": 720})
            page.set_content(HTML)
            page.fill("#q", "DeveloperX QA"); page.click("#b")
        except Exception:
            pass
    step(page, "step5_done", "automation finished")
    browser.close()
print("PLAYWRIGHT_TEST_PASS", flush=True)  # dx-seed-v2-exit0
