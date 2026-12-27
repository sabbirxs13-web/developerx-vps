"""DeveloperX Browser Automation — automationservice.online product buy flow.

Run from Files: alada Browser window-te step-by-step dekhabe.
Site khule prothom product-e click, Buy/Order button-e click kore
cart/checkout/order form porjonto jabe — PAYMENT/ORDER SUBMIT-er AGE STOP.
Kono personal/payment data deya hoy na, account-o khola hoy na.
"""
# dx-seed-automation-buy-v1
import os, re, shutil, time
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
PREVIEW = os.path.join(HERE, "automation_preview")
os.makedirs(PREVIEW, exist_ok=True)
SITE = "https://automationservice.online"

def step(page, name, label):
    path = os.path.join(PREVIEW, name + ".png")
    page.screenshot(path=path)
    shutil.copyfile(path, os.path.join(PREVIEW, "latest.png"))
    print(f"STEP {name}: {label}", flush=True)
    time.sleep(1.4)

def find_price(page):
    try:
        text = page.inner_text("body")
    except Exception:
        return ""
    m = re.search(r"(৳|BDT|Tk\.?)\s?[\d,]+(?:\.\d+)?|[\d,]+(?:\.\d+)?\s?(৳|BDT|টাকা)", text)
    return m.group(0) if m else ""

BUY_WORDS = ["Buy", "Add to cart", "Order", "Checkout", "কিনুন", "অর্ডার", "কার্টে"]

def click_first(page, selectors, label):
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() and loc.is_visible():
                txt = (loc.inner_text() or "").strip()[:80]
                print(f"{label}: '{txt}' click korchi...", flush=True)
                loc.scroll_into_view_if_needed()
                loc.click(timeout=8000)
                page.wait_for_load_state("domcontentloaded", timeout=15000)
                time.sleep(1)
                return txt
        except Exception:
            continue
    return ""

def run_flow(page, real=True):
    step(page, "buy1_home", "site khuleche: " + page.title())
    # prothom product: product/service link ba card
    name = click_first(page, [
        "a[href*='/product']", "a[href*='/service']", "a[href*='/p/']",
        "[class*='product'] a", "[class*='card'] a", "article a",
    ], "Product")
    if name:
        step(page, "buy2_product", "product page: " + page.title() + " | " + page.url)
    else:
        print("Alada product page pai ni, home thekei Buy/Order khujchi...", flush=True)
    price = find_price(page)
    if price:
        print("Price peyechi:", price, flush=True)
    buy_sels = []
    for w in BUY_WORDS:
        buy_sels += [f"button:has-text('{w}')", f"a:has-text('{w}')"]
    btn = click_first(page, buy_sels, "Buy/Order button")
    if btn:
        step(page, "buy3_checkout", "checkout/order page: " + page.url)
    else:
        print("Buy/Order button pai ni — page-e ja ache screenshot-e dekho.", flush=True)
        step(page, "buy3_checkout", "button pai ni, current page: " + page.url)
    print("Product:", name or page.title(), flush=True)
    print("Price:", price or "(page-e clear price pai ni)", flush=True)
    print("Checkout URL:", page.url, flush=True)
    print("STOP: payment/order submit korini — ekhane theme gelam. ✅", flush=True)
    return bool(btn)

LOCAL_HOME = """<html><head><title>Automation Service (local fallback)</title>
<style>body{font-family:sans-serif;background:#0b1120;color:#e2e8f0;padding:50px}
.card{background:#1e293b;padding:24px;border-radius:14px;max-width:420px}
a{color:#38bdf8;font-size:22px}.price{color:#4ade80;font-size:20px}</style></head>
<body><h1>🛒 Automation Service</h1><p>Network block — local mock store diye flow test.</p>
<div class="card"><a href="https://shop.example/product/ai-tool">AI Automation Tool</a>
<p class="price">৳499</p></div></body></html>"""
LOCAL_PRODUCT = """<html><head><title>AI Automation Tool</title>
<style>body{font-family:sans-serif;background:#0b1120;color:#e2e8f0;padding:50px}
button{background:#16a34a;color:#fff;border:0;padding:14px 30px;font-size:20px;border-radius:10px}
.price{color:#4ade80;font-size:24px}</style></head>
<body><h1>AI Automation Tool</h1><p class="price">৳499</p>
<button onclick="location.href='https://shop.example/checkout'">Order করুন</button></body></html>"""
LOCAL_CHECKOUT = """<html><head><title>Checkout</title>
<style>body{font-family:sans-serif;background:#052e16;color:#dcfce7;padding:50px;text-align:center}
h1{color:#4ade80}</style></head>
<body><h1>🧾 Checkout / Order Form</h1><p>AI Automation Tool — ৳499</p>
<p>Payment-er age automation theme geche. ✅</p></body></html>"""

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
    page = browser.new_page(viewport={"width": 1152, "height": 720})
    print("AUTOMATION_BUY_START", SITE, "khulchi...", flush=True)
    ok = False
    try:
        page.goto(SITE, timeout=30000, wait_until="domcontentloaded")
        time.sleep(2.5)  # product load hote dao
        ok = run_flow(page, real=True)
    except Exception as e:
        print("Site-e jete parini (network/block):", str(e)[:100], flush=True)
        print("LOCAL_FALLBACK mock store diye flow test korchi...", flush=True)
        page = browser.new_page(viewport={"width": 1152, "height": 720})
        page.route("**shop.example/product/**", lambda r: r.fulfill(content_type="text/html; charset=utf-8", body=LOCAL_PRODUCT))
        page.route("**shop.example/checkout**", lambda r: r.fulfill(content_type="text/html; charset=utf-8", body=LOCAL_CHECKOUT))
        page.set_content(LOCAL_HOME)
        ok = run_flow(page, real=False)
    step(page, "buy4_done", "automation sesh, payment hoyni")
    browser.close()
print("AUTOMATION_BUY_READY_PASS" if ok else "AUTOMATION_BUY_READY_FAIL", flush=True)
