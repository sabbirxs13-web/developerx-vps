# "PC বন্ধ থাকলেও চলবে" — এটা কীভাবে সম্ভব

**মূল কথা:** তোমার PC বন্ধ থাকলে যে প্রোগ্রাম তার ভিতরে ছিল সেটাও বন্ধ। তাই প্যানেল + বটগুলো
বসাতে হবে এমন একটা মেশিনে **যেটা ২৪/৭ চালু থাকে** — সেটা ভাড়া করা VPS হোক বা বাসার always-on
মিনি-PC। নিচে অপশনগুলো সাজানো, আর `deploy/` ফোল্ডারে এক-কমাণ্ড ইনস্টলার দেওয়া আছে।

| অপশন | খরচ (2026) | এই প্রজেক্টে কেমন | কোথায় ইনস্টলার |
|---|---|---|---|
| **সস্তা Windows VPS (RDP)** | ~$5.49–$5.99/mo (2–4 GB) থেকে শুরু; লাইসেন্সসহ সাধারণত $10–20/mo; কিছু ডিল $95–120/বছর | **সবচেয়ে সহজ** — কোড পুরোটাই Windows-এর জন্য ঠিক করা, শুধু ফোল্ডার কপি + ইনস্টলার | `deploy/windows/install-panel.ps1` |
| **Linux VPS (Ubuntu)** | সাধারণত $3–6/mo | ভালো, তবে Chromium/Playwright ডিপেন্ডেন্সি ইনস্টল করতে হয় (ইনস্টলার করে দেয়) | `deploy/linux/install-panel.sh` |
| **Docker হোস্ট / Render / Railway** | প্ল্যান অনুযায়ী | `Dockerfile` রেডি — `docker run` করলেই চলে, কিন্তু ডেটা persistent ভলিউমে রাখতে হবে | `Dockerfile` |
| **বাসার always-on মিনি-PC / পুরনো ল্যাপটপ** | এককালীন কেনা, বিদ্যুৎ মাসে ~৫০–৮০ টাকা | ফ্রি-র মতো, কিন্তু বাসার বিদ্যুৎ/নেট গেলে বন্ধ | `deploy/windows/install-panel.ps1` |
| **এই PC** (এখন যেভাবে চলছে) | ০ | শুধু PC চালু থাকলেই কাজ করে | — |

> খরচের রেফারেন্স: [BearHost](https://bearhost.com/blogs/cheap-windows-vps-with-rdp-2026) ·
> [Contabo গাইড](https://contabo.com/blog/windows-vps-rdp-affordable-guide/) ·
> [VPS-Mart](https://www.vps-mart.com/windows-vps) · [LowEndBox](https://lowendbox.com/best-cheap-windows-vps-hosting/)
> — দাম বদলায়, কেনার আগে নিজে যাচাই করে নিও।

---

## ১) নতুন Windows VPS-এ নেওয়ার ধাপ

1. **ফোল্ডার কপি করো** (নতুন মেশিনে): `app.py`, `templates/`, `requirements.txt`, `Dockerfile`,
   `proxies.txt`, `users.json`, `users/`, `deploy/`
2. প্রজেক্ট ফোল্ডারে PowerShell **অ্যাডমিন** খুলে:
   ```powershell
   powershell -ExecutionPolicy Bypass -File deploy\windows\install-panel.ps1
   ```
   এটা করবে: Python ডিপেন্ডেন্সি ইনস্টল → Chrome/Chromium চেক → ফায়ারওয়ালে পোর্ট খোলা →
   **Startup টাস্ক (SYSTEM হিসেবে)** বানানো, যাতে **কেউ লগইন না করলেও** সার্ভার ওঠে →
   `.env` বানানো (নিজের ADMIN_SECRET_KEY দিয়ে)।
3. প্রোভাইডারের প্যানেলে পোর্ট **খুলে দাও** (Security Group / Firewall)।
4. ব্রাউজারে: `http://<vps-ip>:15029` → লগইন → Run চাপলে বট চলবে, প্যানেল বন্ধ হলেও বট ফিরে আসবে।

## ২) Linux VPS-এ নেওয়ার ধাপ

```bash
sudo bash deploy/linux/install-panel.sh      # Ubuntu 22.04/24.04
```
এটা করবে: python3-venv + nodejs ইনস্টল → venv-এ requirements + playwright → **Chromium + system
লাইব্রেরি** → `.env` (random ADMIN_SECRET_KEY/FLASK_SECRET_KEY) → **systemd service**
(`vps-panel.service`, `Restart=always`, লগইন লাগে না) → `ufw allow <port>`।

চেক: `systemctl status vps-panel` · লগ: `tail -f server.log`

## ৩) কী কপি করবে, কী করবে না

| কপি করো | কপি করো না |
|---|---|
| `app.py`, `templates/`, `requirements.txt`, `users.json` | `server.log`, `logs/`, `backups/`, `__pycache__/` |
| `users/<name>/` এর বট ফাইলগুলো (`main.py`, `telegram_bot.py`, `main.js`, `token.txt`) | **`users/*/lib_env/`** — Windows-এর হুইল Linux-এ চলে না; প্যানেলের Terminal থেকে `pip install <প্যাকেজ>` দিয়ে আবার বসাও |
| `proxies.txt` (থাকলে), `.env` | `users/*/node_modules/` (নতুন করে `npm install` করো) |

## ৪) যেসব জিনিস মাথায় রাখতে হবে

- **পোর্ট খোলা না রেখে Tailscale ব্যবহার করা নিরাপদ** — VPS-এ Tailscale ইনস্টল করে
  `tailscale serve --bg 15029` করলে পাবলিক ইন্টারনেটে পোর্ট খোলা লাগে না, শুধু তোমার ডিভাইস ঢোকে।
- **অবশ্যই `.env`-এ `ADMIN_SECRET_KEY` ও `FLASK_SECRET_KEY` সেট করো** (ইনস্টলার নিজেই random বসায়)।
  না দিলে app.py নিজে একটা random key বানায় — তবু env-এ নিজেরটা রাখাই ভালো।
- বটগুলোর কোড **portable** হতে হবে: প্লেইন Python/Node ঠিক আছে (তোমার `telegram_bot.py`, `main.py`
  সব প্ল্যাটফর্মে চলে)। যদি কোনো বট `pyautogui`, `win32com`, Windows-only পাথ ব্যবহার করে, সেটা
  Linux-এ চলবে না — তখন Windows VPS বেছে নাও।
- **VPC ব্রাউজার:** Windows-এ সিস্টেম Chrome, Linux-এ Playwright-এর নিজের Chromium ব্যবহার হয়
  (`playwright install --with-deps chromium` ইনস্টলারই করে দেয়)।
- রিসোর্স: প্রতি ২–৩টা প্লেইন বটের জন্য ১ GB RAM ধরে নাও; VPC ব্রাউজার ব্যবহার করলে ২ GB+ রাখো।

## ৪.১) আমার cPanel / React হোস্টিং দিয়ে হবে কি? — হবে না

এই প্রজেক্ট **স্ট্যাটিক সাইট না, বট-চালানোর ইঞ্জিন**। cPanel shared hosting-এ এর মূল কাজগুলো
করা যায় না:

| দরকার | কেন cPanel-এ হয় না |
|---|---|
| বট = ২৪/৭ চলা আলাদা প্রসেস (`spawn_bot`, `_bot_supervisor` প্রতি ২০s) | shared hosting-এ **Entry Process / CPU / IO লিমিট** থাকে; অনেকক্ষণ CPU খাওয়া প্রসেস হোস্ট নিজেই কিল করে দেয় (অনেক হোস্টের ToS-এ background daemon নিষিদ্ধ) |
| Stop / Restart / Process list (PID ধরে kill, process-tree kill) | shared hosting-এ অন্য প্রসেস সিগন্যাল পাঠানো বা `taskkill`/`killpg` করার অনুমতি থাকে না |
| VPC ব্রাউজার (Playwright + Chromium) | root লাগে (system libs, browser install) — shared hosting-এ অসম্ভব |
| প্রতি-ইউজার `pip install --target`, হাজারো ফাইল | ইনোড লিমিট + pip বিধিনিষেধ |
| লম্বা সময় বাঁচা থ্রেড (supervisor / backup loop / keep-alive) | cPanel-এর Python app (Passenger) request-ভিত্তিক; idle হলে অ্যাপ বন্ধ হয়ে যায় → supervisor মরে যায় → বট আর auto-restart হয় না |

**অর্থাৎ cPanel-এ রাখলে বট আর ২৪/৭ চলবে না — শুধু একটা প্যানেল UI থাকবে যার ভিতরে কিছু নেই।**

**cPanel-কে তাহলে কাজে লাগাবে কীভাবে**
- ডোমেইন + ইমেইল ওখানেই থাকুক (দরকার নেই সেটা ছাড়ার)।
- প্যানেলটা যেখানে চলবে (PC/VPS), সেখান থেকে **Cloudflare Tunnel** দিয়ে নিজের সাবডোমেইন
  (যেমন `panel.tomardomain.com`) ওই মেশিনে পয়েন্ট করাতে পারবে — cPanel হোস্টিং লাগবে না,
  পোর্টও খোলা লাগবে না। (এজন্য ডোমেইনের DNS Cloudflare-এ নিয়ে আসতে হবে — ফ্রি।)
- চাইলে ভবিষ্যতে একটা **আলাদা React ড্যাশবোর্ড** বানিয়ে cPanel-এ (স্ট্যাটিক বিল্ড হিসেবে) রাখতে
  পারবে, যেটা always-on মেশিনের API-তে কথা বলবে — কিন্তু বট চলবে ওই always-on মেশিনেই।

### নিজের ডোমেইন দিয়ে খোলার সহজ উপায় (Cloudflare Tunnel — ফ্রি)

ডোমেইনটা cPanel-এ থাকলেও DNS Cloudflare-এ নিয়ে এলে (ফ্রি) প্যানেলটা নিজের সাবডোমেইনে পাওয়া যায়,
আর কোনো পোর্ট খোলা লাগে না:

```bash
# যে মেশিনে প্যানেল চলবে সেখানে:
cloudflared tunnel login                       # ব্রাউজারে ডোমেইন সিলেক্ট
cloudflared tunnel create vps-panel
cloudflared tunnel route dns vps-panel panel.tomardomain.com
# ~/.cloudflared/config.yml
#   tunnel: vps-panel
#   credentials-file: /root/.cloudflared/<id>.json
#   ingress:
#     - hostname: panel.tomardomain.com
#       service: http://127.0.0.1:15029
#     - service: http_status:404
cloudflared tunnel run vps-panel               # টেস্ট
sudo cloudflared service install               # বুটে নিজে চালু
```
TLS সার্টিফিকেট Cloudflare-ই দেয়, তাই HTTPS আলাদা করে সেট করতে হয় না।

## ৪.২) GitHub দিয়ে হবে? — কোড রাখার জন্য হ্যাঁ, বট চালানোর জন্য না

- **GitHub Actions** দিয়ে ২৪/৭ বট চালানো যায় না: প্রতিটি job-এর সর্বোচ্চ সময় **৬ ঘণ্টা**
  ([GitHub Docs — Actions limits](https://docs.github.com/en/actions/reference/limits)), আর
  রানারটা ephemeral (ফাইল সিস্টেম মুছে যায়)। তাই ঘণ্টা-ভিত্তিক কাজ (cron-এর মতো) চলতে পারে,
  কিন্তু "সবসময় চলা বট" না।
- **GitHub = এই প্রজেক্টে কোড ও ডেটা ব্যাকআপের জন্য।** প্যানেলে আগে থেকেই GitHub ব্যাকআপ সাপোর্ট
  আছে (`GITHUB_TOKEN` + `GITHUB_REPO` → `users.json` + ইউজার ফাইল) — `.env`-এ ওটা সেট করে দিলেই
  GitHub সত্যিকারের কাজে লাগবে।

## ৪.৩) ফ্রি / সস্তা always-on অপশন

| অপশন | এখনকার অবস্থা (2026) | মন্তব্য |
|---|---|---|
| **Oracle Cloud Always Free** | এখনো আছে; ARM Ampere A1 **4 OCPU/24GB → 2 OCPU/12GB** করে দেওয়া হয়েছে (জুন 2026) | এই প্রজেক্টের জন্য **ফ্রিতে সেরা**; `deploy/linux/install-panel.sh` দিয়ে সোজা বসে। ⚠️ ৭ দিন ধরে CPU/RAM <১০% থাকলে Oracle ইনস্ট্যান্স reclaim করতে পারে — আমাদের প্যানেল+বট সারাক্ষণ সক্রিয় থাকে, তাই সাধারণত সমস্যা হয় না। কার্ড ভেরিফিকেশন লাগে |
| সস্তা Windows VPS | ~$5.49–5.99/mo | ঝামেলা ছাড়া, Windows কোড সরাসরি চলে |
| সস্তা Linux VPS | ~$3–6/mo | সস্তা, ইনস্টলার সব বসায় |
| বাসার always-on মিনি-PC / পুরনো ল্যাপটপ / পুরনো ফোন (Termux) | এককালীন কেনা | বিদ্যুৎ/নেট গেলে বন্ধ |

> Oracle-এর ফ্রি টিয়ার বদলে যাচ্ছে — নেওয়ার আগে নিজে বর্তমান টার্মস দেখে নিও:
> [Oracle Free Tier](https://www.oracle.com/cloud/free/) ·
> [রিলিজ নোট সোর্স](https://www.infoq.com/news/2026/07/oracle-cloud-free-tier-limits/)

**আমার সাজেশন:** ফ্রি চাইলে → Oracle ARM (Linux) + `deploy/linux/install-panel.sh`.
ঝামেলা ছাড়া, এক ঘণ্টায় শেষ করতে চাইলে → সস্তা Windows VPS + `deploy/windows/install-panel.ps1`.
cPanel ডোমেইন/ইমেইলের জন্য রাখো, GitHub কোড ব্যাকআপের জন্য।

## ৪.৪) "Render + GitHub দিয়ে ফ্রি ২৪/৭" — ওটা কীভাবে করে, আর এখানে কেন হবে না

অনেকে এই কম্বো ব্যবহার করে, পদ্ধতিটা এরকম:
1. **Render**-এ ফ্রি web service ডিপ্লয় (ফ্রি টিয়ারে **৭৫০ instance-hours / মাস / workspace**)।
2. ফ্রি সার্ভিস **১৫ মিনিট নিষ্ক্রিয় থাকলে ঘুমিয়ে পড়ে** → GitHub Actions-এর একটা scheduled
   workflow (বা cron-job.org / Pipedream) প্রতি ~১০–১৪ মিনিটে URL পিং করে জাগিয়ে রাখে।
   ([Render free-tier ডক](https://render.com/docs/free) · [Render-এর ২০২৬ আর্টিকেল](https://render.com/articles/platforms-with-a-real-free-tier-for-developers-in-2026) ·
   [dev.to গাইড](https://dev.to/hassanyosuf/how-to-keep-your-render-free-tier-app-alive-without-paying-for-it-o8e))

**কিন্তু এই প্রজেক্টে সেটা দিয়ে হবে না:**
- Render ফ্রি ইনস্ট্যান্স = **512 MB RAM + 0.1 CPU** ([সোর্স](https://www.srvrlss.io/provider/render/)) —
  Flask + Chromium/Playwright + বট একসাথে চললে RAM শেষ হয়ে OOM হবে, 0.1 CPU-তে ব্রাউজার অটোমেশন অব্যবহারযোগ্য।
- **ফ্রি ইনস্ট্যান্সে persistent disk নেই** (paid ফিচার) → প্রতিটি রিস্টার্ট/রিডিপ্লয়ে `users.json`,
  `users/`, বট ফাইল সব মুছে যাবে ([সোর্স](https://kuberns.com/blogs/render-pricing/))।
- আমাদের বটগুলো প্যানেলের **child process** + `_bot_supervisor` একই প্রসেসে — Render যেই মাত্র সার্ভিস
  ঘুমাবে/রিস্টার্ট করবে, supervisor-ও মরে যাবে, বট আর ফিরবে না।
- **GitHub-এর টার্ম**: hosted runner ব্যবহার করা যাবে শুধু ওই রিপোর সফটওয়্যার-প্রজেক্টের
  development/testing-এর কাজে — "বট চালানোর হোস্ট" হিসেবে ২৪/৭ চালানো শর্ত-বহির্ভূত
  ([GitHub Terms](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features))।
  যারা সত্যিই চালায়, তারা সাধারণত রিস্টার্ট-সহনশীল হালকা Telegram/periodic বট চালায় —
  multi-user bot-hosting প্যানেল নয়।

**ফ্রিতে সত্যিকারের অপশন** = Oracle Cloud Always Free (ARM Linux) + `deploy/linux/install-panel.sh`,
নাহলে সস্তা VPS। অস্থায়ীভাবে টেস্ট করতে Render দিয়ে কষ্ট করে চালানো যেতেও পারে, কিন্তু বট ২৪/৭ চলবে না।

## ৪.৫) Hugging Face + GitHub — কেমন হবে?

**GitHub: ✅ দারুণ ফিট** — কোড রিপো রাখো, আর প্যানেলের নিজের backup ফিচার (`GITHUB_TOKEN` +
`GITHUB_REPO`) দিয়ে `users.json` + ইউজার ফাইল অটো-ব্যাকআপ করো। হোস্ট যেটাই হোক, GitHub এই
প্রজেক্টে সবসময় লাগবে (আর অ্যাপ boot-এ GitHub থেকে সিঙ্ক করে, তাই ডিস্ক মুছে গেলেও ডেটা ফেরে)।

**Hugging Face: ⚠️ শুধু ডেমো/ট্রায়ালের জন্য — ২৪/৭ বট হোস্টিংয়ের জন্য না।** অফিশিয়াল ডক
অনুযায়ী:

| বিষয় | অফিশিয়াল ডকে যা আছে |
|---|---|
| **Docker Space** | "Static Spaces are free for everyone. **Gradio and Docker Spaces run on compute and require a paid plan to create: PRO**…" → অর্থাৎ এই প্যানেল চালাতে **PRO প্ল্যান লাগবে** (তোমার নিজের `deploy-guide.md`-ও এটাই বলছে) — [spaces-overview](https://huggingface.co/docs/hub/spaces-overview) |
| **হার্ডওয়্যার** | বাই-ডিফল্ট সীমা **16 GB RAM, 2 CPU cores, 50 GB (not persistent) disk**; CPU Basic হার্ডওয়্যারের hourly খরচ FREE — অর্থাৎ RAM দিক থেকে Render-এর চেয়ে ভালো |
| **ঘুম** | "On free hardware, your Space will 'go to sleep' and stop executing after a period of time if unused" — ডকে নির্দিষ্ট ঘণ্টা নেই; তোমার গাইডে ৪৮ ঘণ্টা লেখা, সেটা যাচাই করে নিও |
| **ডিস্ক** | "This disk space is **ephemeral**, meaning its content will be lost if your Space restarts or is stopped" — persist করতে Storage Bucket লাগে — [spaces-storage](https://huggingface.co/docs/hub/spaces-storage) |
| **পোর্ট** | শুধু 80 / 443 / 8080 বাইরে যেতে পারবে (Telegram API, GitHub backup চলবে) |
| **⚠️ Content Policy** | Restricted Content-এর তালিকায় আছে: "Using **unauthorized bot APIs or remote management tools**", "Using tools like **Cloudflare Tunnel, TOR, proxies, VNC**, Chrome Remote Server, etc., to bypass restrictions" — আমাদের প্যানেলটা আসলে remote-management + বট চালানোর টুল, আর VPC ব্রাউজারে proxy সাপোর্টও আছে → **পলিসি-রিস্ক আছে** — [content-policy](https://huggingface.co/content-policy) |

**সারকথা:** Docker Space-এর জন্য PRO লাগে বলেই HF আর "ফ্রি অপশন" নয় — তখন $5–6-এর VPS সস্তা
আর বেশি স্বাধীন। আর HF-এ থাকলে Space ঘুমালে বট বন্ধ, ডিস্ক ephemeral, উপরে পলিসি-রিস্ক।
তাই: **HF = ডেমো/শোকেস, VPS বা Oracle Free = আসল ২৪/৭ হোস্ট, GitHub = কোড + ব্যাকআপ।**

## ৫) মাইগ্রেশনের পর যাচাই

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:15029/login     # 200 আসা উচিত
```
তারপর প্যানেলে লগইন → একটা বট Run → `/api/processes`-এ `alive: true` → বট প্রসেস হাতে
kill করে দেখো ~২০ সেকেন্ডে ফিরে আসে কি না (24/7 supervisor)।
