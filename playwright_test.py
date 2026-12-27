"""DeveloperX Playwright automation test — run from panel: python playwright_test.py
Launches headless Chromium, types/clicks on a local page, tries example.com,
saves playwright_shot.png next to this file, prints PASS lines."""
import os
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
HTML = """<html><head><title>DeveloperX PW Test</title></head><body>
<h1>Playwright Automation OK</h1><p>বাংলা ফন্ট টেস্ট — ঢাকা</p>
<input id=q placeholder="type here"><button id=b onclick="document.title='Clicked:'+document.getElementById('q').value">Go</button>
</body></html>"""

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.set_content(HTML)
    page.fill("#q", "DeveloperX QA")
    page.click("#b")
    assert page.title() == "Clicked:DeveloperX QA", page.title()
    print("PLAYWRIGHT_LOCAL_PASS title=", page.title())
    page.screenshot(path=os.path.join(HERE, "playwright_shot.png"))
    try:
        page.goto("https://example.com", timeout=20000, wait_until="domcontentloaded")
        print("PLAYWRIGHT_EXAMPLE_PASS title=", page.title())
        page.screenshot(path=os.path.join(HERE, "playwright_example.png"))
    except Exception as e:
        print("PLAYWRIGHT_EXAMPLE_SKIP (network/proxy):", str(e)[:120])
    browser.close()
print("PLAYWRIGHT_TEST_PASS")
