# 🌐 Full Anonymous Browser — প্ল্যান

> **লক্ষ্য:** VPC Browser-টা এমন যেন user-এর আসল IP / device / fingerprint কোনোভাবেই site-এ না পৌঁছায় — আর identity প্রতি কয়েক সেকেন্ডে নিজে থেকে বদলায় (live)। সাথে click/typing/speed সমস্যা সম্পূর্ণ ঠিক করা।

---

## ১. Problem Diagnosis (আগে যা ভাঙা ছিল)

| সমস্যা | কারণ | Fix |
|---|---|---|
| **খুব slow** | প্রতি action-এ worker-এর ভেতরে fixed sleep: click 1.2s, open 2.5s, back 1.5s, reload 2s — সব action সিরিয়াল queue-তে আটকে | sleep কমানো: click 350ms, open 700ms, scroll 250ms + idle-time-এ maintenance |
| **Click ঠিকঠাক কাজ করে না** | action শেষে response আসার পরেই screenshot; দ্রুত ২-৩ click করলে queue-তে জমে গিয়ে এলোমেলো কাজ | busy-guard (request চলাকালীন click disabled) + tap/drag আলাদা করা |
| **Input-এ লিখা যায় না** | ফিজিক্যাল keyboard-এর key পেজে পাঠানোই হয় না — শুধু নিচের আলাদা বারে Ctrl+Enter দিলে text যেত | keyboard forwarding: browser view visible থাকলে keydown সরাসরি পেজে পাঠানো (Enter/Backspace/Space সহ) |
| **Identity একটাই, নিজের** | সবাই এক Chrome UA + VPS-এর real IP | নিচের anonymity engine |

---

## ২. Full Anonymous Browser — যা যা থাকবে

### A. Fingerprint Randomization (প্রতি নতুন identity-তে সব বদলায়)
- **User-Agent** pool: Windows 10/11 + macOS, Chrome 12x–13x (৮-১০টা random UA)
- **Timezone** spoof: Asia/Dhaka, Asia/Kolkata, Dubai, London, NY, Singapore, Tokyo... (browser context-এ)
- **Language/Locale**: en-US, bn-BD, hi-IN, ar-AE, de-DE, fr-FR + `Accept-Language` header sync
- **Screen size** spoof: 1366×768, 1440×900, 1536×864, 1920×1080 (actual viewport 1280×800 থাকে — click mapping ভাঙে না)
- **hardwareConcurrency** (CPU cores): 2/4/8/16 random
- **deviceMemory**: 2/4/8 GB random
- **Canvas fingerprint noise**: `toDataURL`-তে প্রতিবার সামান্য random noise — একই canvas ২ বার এক না
- **WebGL spoof**: `getParameter(VENDOR/RENDERER)` random GPU vendor/renderer
- **AudioContext noise**: সামান্য random offset
- **platform/languages** override init script-এ

### B. Leak Prevention
- **WebRTC block**: `--webrtc-ip-handling-policy=disable_non_proxied_udp` → local IP কখনো leak করে না
- **Do Not Track** on, **geolocation** disabled (site permission দিলে block)
- **Cookie/storage isolation**: প্রতি identity = নতুন fresh context; rotate করলেই আগের সব cookie/localStorage মুছে যায় (trace নেই)
- **Automation flag**: `--disable-blink-features=AutomationControlled` + CDP `navigator.webdriver` cleanup → site-এ "bot detected" কমানো যায়

### C. IP Rotation (proxy pool)
- **proxies.txt** — প্রতি লাইনে একটা proxy: `host:port` বা `http://user:pass@host:port`
- প্রতি নতুন identity random proxy নেয়
- **সত্যটা:** proxy ছাড়া IP = VPS-এর নিজের IP — এটা বদলানো শুধু proxy দিয়েই সম্ভব। UI-তে proxy না থাকলে স্পষ্ট warning দেখাবে (মিথ্যা প্রতিশ্রুতি না)
- Tab-এ **live IP** দেখাবে (idle-time-এ ipify দিয়ে চেক) — proxy দিলে proxy-র IP, না দিলে নিজের IP (লাল রঙে)

### D. Auto Identity Rotation (live — প্রতি N সেকেন্ড)
- Interval select: **Off / 15s / 30s / 60s** (ডিফল্ট 30s)
- টাইমার শেষে worker নিজে থেকে: পুরনো context বন্ধ → নতুন random identity + random proxy → **একই URL আবার খুলে** → নতুন screenshot — সব automatic
- তুমি typing করছ/কাজ করছ (গত ৬ সেকেন্ডে action) → rotate আপাতত skip, পরে হবে (কাজ নষ্ট করে না)
- **🔄 New Identity** বাটন — যেকোনো সময় হাতে rotate

### E. Anonymity Status Bar (browser-এর ঠিক নিচে, সবসময় দেখা যায়)
`🛡️ IP: 103.x.x.x (proxy) | UA: Chrome 132 · Win11 | FP#7 | ⏱ 18s → auto-rotate`

---

## ৩. যে জিনিসগুলো *নিখুঁত* করা সম্ভব নয় (সৎ সীমা)
- **TLS fingerprint**: এটা শুধু paid anti-detect browser (Multilogin/AdsPower) দিয়ে বদলায় — Playwright/Chrome-এ basic-এ সম্ভব না; Cloudflare-এর মতো site গভীর check করলে ধরা পড়তে পারে
- **IP বদলানো = proxy লাগবেই**: জাদু নেই — free proxy খুঁজে auto-fetch করা যাবে, কিন্তু free proxy ধীর/মৃত হয় (slow-র অভিযোগ বাড়বে)। ভালো anonymity চাইলে paid residential proxy (Webshare/Proxy6) — UI-তে paste করলেই হবে
- **কোনো কিছুই ১০০% anonymous না** — এটা সব browser-এর জন্যই সত্য

---

## ৪. Speed Optimization
- worker action sleep কমানো (উপরে)
- screenshot: action শেষে ১বার (সম্পূর্ণ), background poll 2.5s (পেজ নিজে বদলালে দেখায়), VPC view লুকানো থাকলে poll বন্ধ
- busy-guard → duplicate click আর queue জমে না
- typing: key জমিয়ে 120ms debounce-এ chunk পাঠানো (char-by-char latency কমে)

---

## ৫. Implementation Phases
1. **Backend engine** — app.py: identity pool, context-per-identity, rotation scheduler, proxy loader, নতুন endpoints (`/vpc/rotate`, `/vpc/anon`, `/vpc/proxy`) + sleep কমানো
2. **Frontend** — index.html: anon strip, New Identity, interval select, proxy modal, keyboard forwarding, click busy-guard, visibility polling
3. **Deploy + verify** — restart, HTTP test, browser দিয়ে লাইভ চেক

## ৬. File Changes
| File | কী বদলাবে |
|---|---|
| `app.py` | VPC worker সম্পূর্ণ rewrite + ৩টা নতুন endpoint |
| `templates/index.html` | anon bar + interaction fix JS |
| `proxies.txt` (নতুন) | proxy list (user দেবে) |
