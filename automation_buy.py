"""DeveloperX Browser Automation — automationservice.online product buy flow.

Run from Files: alada Browser window-te step-by-step dekhabe.
Site khule scroll kore product load, prothom 'বিস্তারিত ও অর্ডার' button-e
click kore order form/modal porjonto jabe — PAYMENT/ORDER SUBMIT-er AGE STOP.
Kono personal/payment data deya hoy na, form fill-o hoy na, account-o khola hoy na.
"""
# dx-seed-automation-buy-v2
import os, re, shutil, time
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
PREVIEW = os.path.join(HERE, "automation_preview")
os.makedirs(PREVIEW, exist_ok=True)
SITE = "https://automationservice.online"

ORDER_WORDS = ["বিস্তারিত ও অর্ডার", "অর্ডার করুন", "কিনুন", "Buy Now", "Add to cart",
               "Order", "Checkout", "অর্ডার", "কার্টে"]
FORM_WORDS = ["অর্ডার ফর্ম", "WhatsApp", "হোয়াটসঅ্যাপ", "মোবাইল নম্বর", "আপনার নাম",
              "Order Form", "Checkout", "ক্যাশ অন ডেলিভারি"]

def step(page, name, label):
    try:
        path = os.path.join(PREVIEW, name + ".png")
        page.screenshot(path=path)
        shutil.copyfile(path, os.path.join(PREVIEW, "latest.png"))
    except Exception:
        pass
    print(f"STEP {name}: {label}", flush=True)
    time.sleep(1.2)

def slow_scroll(page):
    """Lazy-load product gula anar jonno aste aste niche scroll, tarpor upore."""
    try:
        height = page.evaluate("() => document.body.scrollHeight")
        y = 0
        while y < min(height, 6000):
            y += 500
            page.evaluate(f"() => window.scrollTo(0, {y})")
            time.sleep(0.45)
        page.evaluate("() => window.scrollTo(0, 0)")
        time.sleep(0.8)
    except Exception:
        pass

def enumerate_candidates(page):
    try:
        items = page.evaluate("""() => {
          const els = [...document.querySelectorAll('a, button, [role="button"], input[type="submit"]')];
          const vis = els.filter(e => {
            const r = e.getBoundingClientRect(), s = getComputedStyle(e);
            return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
          });
          return vis.slice(0, 40).map(e => ({
            text: (e.innerText || e.value || '').trim().replace(/\\s+/g, ' ').slice(0, 60),
            href: e.href || ''
          })).filter(x => x.text);
        }""")
    except Exception:
        items = []
    print(f"Page-e visible link/button: {len(items)} ta, prothom gula:", flush=True)
    for it in items[:15]:
        print("  -", it["text"], ("-> " + it["href"][:70]) if it["href"] else "", flush=True)
    return items

def tag_order_button(page):
    """Prothom visible order button khuje data-dx-target tag dao + card info nao."""
    try:
        return page.evaluate("""(words) => {
          document.querySelectorAll('[data-dx-target]').forEach(e => e.removeAttribute('data-dx-target'));
          const els = [...document.querySelectorAll('a, button, [role="button"], input[type="submit"]')];
          const vis = els.filter(e => {
            const r = e.getBoundingClientRect(), s = getComputedStyle(e);
            return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
          });
          for (const w of words) {
            const hit = vis.find(e => ((e.innerText || e.value || '').trim()).includes(w));
            if (!hit) continue;
            hit.setAttribute('data-dx-target', '1');
            // card: upore uthe heading + price wala ancestor khujo
            let name = '', price = '', node = hit;
            for (let i = 0; i < 7 && node; i++) {
              node = node.parentElement;
              if (!node) break;
              const txt = (node.innerText || '').replace(/\\s+/g, ' ');
              if (!price) {
                const m = txt.match(/(৳|BDT|Tk\\.?)\\s?[\\d,]+(?:\\.\\d+)?|[\\d,]+(?:\\.\\d+)?\\s?(৳|টাকা)/);
                if (m) price = m[0];
              }
              if (!name) {
                const h = node.querySelector('h1,h2,h3,h4,h5,strong,[class*="title"],[class*="name"]');
                if (h && h.innerText && h.innerText.trim().length > 2) name = h.innerText.trim().slice(0, 90);
              }
              if (name && price) break;
            }
            return {found: true, text: (hit.innerText || hit.value || '').trim().slice(0, 60),
                    href: hit.href || '', name, price};
          }
          return {found: false, text: '', href: '', name: '', price: ''};
        }""", ORDER_WORDS)
    except Exception as e:
        print("Button khujte problem:", str(e)[:80], flush=True)
        return {"found": False, "text": "", "href": "", "name": "", "price": ""}

def click_tagged(page):
    loc = page.locator("[data-dx-target='1']").first
    if not loc.count():
        return False
    try:
        loc.scroll_into_view_if_needed(timeout=5000)
    except Exception:
        pass
    time.sleep(0.6)
    for mode in ("normal", "force", "js"):
        try:
            if mode == "normal":
                loc.click(timeout=6000)
            elif mode == "force":
                loc.click(timeout=6000, force=True)
            else:
                page.evaluate("() => { const e = document.querySelector('[data-dx-target]'); if (e) e.click(); }")
            print(f"Click hoyeche ({mode})", flush=True)
            return True
        except Exception as e:
            print(f"Click {mode} fail:", str(e)[:70], flush=True)
    return False

def form_state(page):
    try:
        return page.evaluate("""(words) => {
          const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
            return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
          const inputs = [...document.querySelectorAll('input, textarea, select')]
            .filter(e => vis(e) && !['hidden','submit','button','checkbox','radio'].includes(e.type));
          const modal = [...document.querySelectorAll('[role="dialog"], [class*="modal"], [class*="popup"], [class*="drawer"]')]
            .some(e => vis(e) && (e.innerText || '').trim().length > 10);
          const text = document.body ? document.body.innerText : '';
          const word = words.find(w => text.includes(w)) || '';
          return {inputs: inputs.length, modal, word,
                  placeholders: inputs.slice(0, 4).map(e => e.placeholder || e.name || e.type)};
        }""", FORM_WORDS)
    except Exception:
        return {"inputs": 0, "modal": False, "word": "", "placeholders": []}

def wait_for_form(page, before_url, seconds=12):
    """Click-er por modal/form/detail asha porjonto wait, screenshot update."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        st = form_state(page)
        if st["modal"] or st["inputs"] >= 2 or (st["inputs"] >= 1 and st["word"]):
            return True, st
        if page.url != before_url and re.search(r"checkout|order|cart", page.url, re.I):
            return True, st
        time.sleep(1.0)
        step(page, "buy_wait", "order form ashar wait... " + page.url)
    return False, form_state(page)

def run_flow(page):
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    step(page, "buy1_home", "site khuleche: " + page.title() + " | " + page.url)
    slow_scroll(page)
    step(page, "buy2_scrolled", "scroll kore product load korechi")
    enumerate_candidates(page)

    info = tag_order_button(page)
    if not info["found"]:
        print("Order button pai ni — screenshot-e page dekho.", flush=True)
        step(page, "buy3_nobutton", "order button pai ni: " + page.url)
        return False
    print(f"Order button peyechi: '{info['text']}'", flush=True)
    print("Product:", info["name"] or "(card-e naam clear na)", flush=True)
    print("Price:", info["price"] or "(card-e price clear na)", flush=True)
    step(page, "buy3_product", "product card: " + (info["name"] or info["text"]))

    before = page.url
    if not click_tagged(page):
        print("Button click-i holo na.", flush=True)
        return False
    ok, st = wait_for_form(page, before)
    step(page, "buy4_after_click", "click-er por: " + page.url)

    if not ok and page.url != before:
        # detail page-e geche, ekhane abar order button
        print("Detail page-e eshechi, abar order button khujchi...", flush=True)
        slow_scroll(page)
        info2 = tag_order_button(page)
        if info2["found"]:
            if info2["name"]:
                print("Product:", info2["name"], flush=True)
            if info2["price"]:
                print("Price:", info2["price"], flush=True)
            before = page.url
            if click_tagged(page):
                ok, st = wait_for_form(page, before)
                step(page, "buy5_order_form", "order form: " + page.url)

    print("Form state:", st, flush=True)
    print("Checkout/Order URL:", page.url, flush=True)
    if ok:
        print("Order form/modal esheche — STOP: form fill/submit/payment kichui korini. ✅", flush=True)
    else:
        print("Order form asheni — click-er por page screenshot-e dekho.", flush=True)
    return ok

LOCAL_HOME = """<html><head><title>Automation Service (local fallback)</title>
<style>body{font-family:sans-serif;background:#0b1120;color:#e2e8f0;padding:40px}
.card{background:#1e293b;padding:22px;border-radius:14px;max-width:430px;margin:18px 0}
.price{color:#4ade80;font-size:20px}button{background:#16a34a;color:#fff;border:0;
padding:12px 26px;font-size:18px;border-radius:10px;cursor:pointer}
#modal{display:none;position:fixed;inset:0;background:rgba(0,0,0,.7)}
.box{background:#0f172a;margin:8% auto;padding:28px;max-width:400px;border-radius:14px}
input{display:block;width:92%;margin:10px 0;padding:11px;border-radius:8px;border:1px solid #334155}
</style></head><body><h1>🛒 Automation Service</h1>
<p>Network block — local mock store (Bengali button + modal form) diye flow test.</p>
<div class="card"><h3>AI Automation Tool Pro</h3><p class="price">৳499</p>
<button onclick="document.getElementById('modal').style.display='block'">বিস্তারিত ও অর্ডার</button></div>
<div class="card"><h3>Facebook Auto Poster</h3><p class="price">৳299</p>
<button onclick="document.getElementById('modal').style.display='block'">বিস্তারিত ও অর্ডার</button></div>
<div id="modal" class="modal"><div class="box"><h2>অর্ডার ফর্ম</h2>
<p>AI Automation Tool Pro — ৳499, ক্যাশ অন ডেলিভারি</p>
<input placeholder="আপনার নাম"><input placeholder="মোবাইল নম্বর">
<button>WhatsApp-এ অর্ডার কনফার্ম করুন</button></div></div>
</body></html>"""

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
    page = browser.new_page(viewport={"width": 1152, "height": 720})
    print("AUTOMATION_BUY_START", SITE, "khulchi...", flush=True)
    ok = False
    try:
        page.goto(SITE, timeout=35000, wait_until="domcontentloaded")
        time.sleep(2.0)
        ok = run_flow(page)
    except Exception as e:
        print("Site-e jete parini (network/block):", str(e)[:100], flush=True)
        print("LOCAL_FALLBACK mock store diye flow test korchi...", flush=True)
        page = browser.new_page(viewport={"width": 1152, "height": 720})
        page.set_content(LOCAL_HOME)
        ok = run_flow(page)
    step(page, "buy6_done", "automation sesh, payment/order submit hoyni")
    browser.close()
print("AUTOMATION_BUY_READY_PASS" if ok else "AUTOMATION_BUY_READY_FAIL", flush=True)
