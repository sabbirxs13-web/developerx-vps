# ─────────────────────────────────────────────
# Developer X — VPS Panel Dockerfile (Render / HuggingFace / Railway)
# Python + Node.js dual-runtime + Playwright (headless Chromium)
# ─────────────────────────────────────────────
FROM python:3.11-slim

# Node.js + npm + git (python:3.11-slim = Debian bookworm)
RUN apt-get update && apt-get install -y --no-install-recommends \
        nodejs npm git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir playwright \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

# অ্যাপের সব ফাইল কপি
COPY . .

# Render / HuggingFace PORT env
ENV PORT=7860
EXPOSE 7860

# Flask অ্যাপ চালু (app.py ইতিমধ্যে PORT env পড়ে)
CMD ["python", "app.py"]
