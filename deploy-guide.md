# HuggingFace Spaces-এ Developer X Deploy গাইড (বাংলা)

এই গাইড অনুসরণ করলে তোমার panel HuggingFace-এ চলবে।

> ⚠️ **জরুরি জানা:** HuggingFace-এ এখন **Docker Space বানাতে PRO প্ল্যান লাগে** (ফ্রি account-এ শুধু Static Space বা ZeroGPU Gradio Space — এই panel ওগুলোতে চলবে না)। PRO-র খরচ $৯/মাস কাছাকাছি, তবে Space-এর CPU Basic হার্ডওয়্যার নিজেই **ফ্রি** ($0/ঘণ্টা)।

---

## ধাপ ১: Space তৈরি করো

1. [huggingface.co/spaces](https://huggingface.co/spaces) খুলো → **Create new Space**
2. নাম দাও (যেমন `shadow-hosting`)
3. License: `MIT` (বা যেকোনো)
4. Visibility: **Public** (সবার জন্য খোলা) বা **Private** (শুধু তুমি)
5. SDK: **Docker** ← এটাই সবচেয়ে গুরুত্বপূর্ণ
6. Hardware: **CPU basic** (ফ্রি)
7. Create চাপো

## ধাপ ২: ফাইলগুলো আপলোড করো

দুইভাবে করা যায়:

**ক) Git দিয়ে (সহজ):**
```bash
git clone https://huggingface.co/spaces/<তোমার-username>/<space-নাম>
cd <space-নাম>
# এই ফোল্ডারে নিচের ফাইলগুলো কপি করো:
#   app.py, requirements.txt, templates/, Dockerfile, README.md
cp -r <আসল-প্রজেক্ট-ফোল্ডার>/* .
git add .
git commit -m "Initial deploy"
git push
```

**খ) ব্রাউজার দিয়ে:** Space-এর **Files** ট্যাবে গিয়ে প্রতিটা ফাইল
(Add file → Upload files) আপলোড করো। `templates/` ফোল্ডারের ভেতরের
৬টা html ফাইলও আলাদা করে আপলোড করতে হবে।

> ⚠️ **মনে রাখো:** `users.json` আর `users/` ফোল্ডার আপলোড করার দরকার নেই —
> এগুলো GitHub backup থেকে নিজে থেকেই সিঙ্ক হবে। তবে প্রথমবারের জন্য একটা
> `users.json` থাকলে ভালো, যাতে লগইন করা যায়।

## ধাপ ৩: Secrets সেট করো

Space-এর **Settings** ট্যাবে → **Secrets and variables** → নতুন করে যোগ করো:

| Secret নাম | কী বসাবে |
|---|---|
| `GITHUB_TOKEN` | তোমার GitHub personal access token (repo write permission সহ) |
| `GITHUB_REPO` | `username/reponame` ফরম্যাটে (যেখানে `users.json` + `users/` backup হয়) |
| `ADMIN_SECRET_KEY` | অ্যাডমিন প্যানেলের জন্য একটা শক্তিশালী পাসওয়ার্ড |
| `OPENROUTER_API_KEY` | (ঐচ্ছিক) AI agent ফিচার চালাতে |
| `FLASK_SECRET_KEY` | (ঐচ্ছিক) সেশন এনক্রিপশন key |

## ধাপ ৪: চালু করো

- Push করলেই Space নিজে থেকে build + restart হবে।
- কিছুক্ষণ পর URL-টা দেখবে: `https://<তোমার-username>-<space-নাম>.hf.space`
- Logs দেখতে: Space পেজের **Logs** ট্যাব
- Build fail হলে Logs-এ error দেখাবে — সাধারণত missing secret বা syntax error হয়।

---

## ⚠️ HuggingFace-এর সীমাবদ্ধতা (জেনে রাখো)

| বিষয় | বাস্তবতা |
|---|---|
| **Sleep** | ফ্রি CPU Space ৪৮ ঘণ্টা ইনঅ্যাক্টিভ থাকলে ঘুমিয়ে যায় → সব বট বন্ধ। কেউ ভিজিট করলে আবার চালু হয়। ২৪/৭ বট চালানোর জন্য ঠিক না। |
| **Disk persistent না** | রিস্টার্টে `users/` ফোল্ডারের ফাইল মুছে যায়। কিন্তু অ্যাপ boot-এ GitHub থেকে সিঙ্ক করে, তাই **ডেটা হারায় না**। |
| **রানটাইমে apt-get নেই** | টার্মিনালে system package install করা যাবে না (শুধু pip/npm)। |
| **পোর্ট** | শুধু 80/443/8080 খোলা — OpenRouter API, GitHub backup চলবে। |

## 🔁 ২৪/৭ চলানোর পদ্ধতি (Keep-Alive)

**এই অ্যাপে বিল্ট-ইন keep-alive আছে** — HuggingFace-এ deploy করলে অ্যাপ নিজে
থেকেই প্রতি ৫ মিনিটে নিজের URL-এ ping করবে, ফলে ৪৮ ঘণ্টার sleep টাইমার
রিসেট হতে থাকবে এবং Space ঘুমাবে না। (HF-এ `SPACE_HOST` env অটো-সেট হয়,
কোড সেটা ডিটেক্ট করেই চালু হয় — কোনো সেটআপ লাগে না।)

**অতিরিক্ত নিশ্চয়তার জন্য (ঐচ্ছিক):** বাইরের ফ্রি সার্ভিস দিয়ে পিং করাও যায়:

1. [uptimerobot.com](https://uptimerobot.com) → ফ্রি account খোলো
2. **Add New Monitor** → Monitor Type: **HTTP(s)**
3. URL: তোমার Space-এর লিংক (`https://<username>-<space>.hf.space/`)
4. Interval: **5 minutes** → Create Monitor

এতে ভিজিট না করলেও Space জেগে থাকবে। মনে রেখো — এটা কমিউনিটি-ব্যবহৃত
পদ্ধতি; HuggingFace ফ্রি টিয়ার আসলে sleep করার জন্যই ডিজাইন করা, তাই
পলিসি বদলে গেলে গ্যারান্টি দেওয়া যায় না। দীর্ঘমেয়াদী ২৪/৭ বট
হোস্টিংয়ের জন্য নিজের VPS-ই সেরা বিকল্প।

## বেস্ট পরামর্শ

- **২৪/৭ বট হোস্টিং:** আসল VPS-ই সেরা (তোমার কাছে থাকা VPS-এই চালাও)।
- **HuggingFace:** ডেমো, ট্রায়াল, বা ফ্রি প্ল্যাটফর্ম হিসেবে দেখানোর জন্য।
- কোনো কারণে HF-এ গেলে **মাসে একবার ভিজিট** করলে Space ঘুমাবে না (এতেও
  নিশ্চয়তা নেই — কখনো কখনো ৪৮ ঘণ্টা পেরিয়ে গেলেই ঘুমিয়ে যায়)।
