#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════
#  Developer X / Shadow Hosting — এক-কমাণ্ড সেটআপ (Ubuntu 22.04 / 24.04 VPS)
#      sudo bash deploy/linux/install-panel.sh
#  এটা করবে: python3-venv + nodejs → venv-এ requirements + playwright +
#            Chromium (system deps সহ) → .env → systemd service (লগইন ছাড়াই চলে,
#            Restart=always) → ufw পোর্ট খোলা → চালু করে যাচাই
# ════════════════════════════════════════════════════════════════════
set -euo pipefail

PORT="${PORT:-15029}"
SERVICE_NAME="vps-panel"

if [ "$(id -u)" -ne 0 ]; then
    echo "root হিসেবে চালাও:  sudo bash $0"
    exit 1
fi

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
echo "প্রজেক্ট ফোল্ডার: $APP_DIR"
cd "$APP_DIR"

# ---------- ১) সিস্টেম প্যাকেজ ----------
echo "[1/7] সিস্টেম প্যাকেজ ইনস্টল..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip nodejs npm git curl ca-certificates >/dev/null

# ---------- ২) venv + পাইথন ডিপেন্ডেন্সি ----------
echo "[2/7] venv তৈরি ও ডিপেন্ডেন্সি ইনস্টল..."
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip wheel
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
"$APP_DIR/.venv/bin/pip" install -q waitress playwright

# ---------- ৩) Chromium (VPC ব্রাউজার ট্যাবের জন্য) ----------
echo "[3/7] Chromium + system libs..."
"$APP_DIR/.venv/bin/python" -m playwright install --with-deps chromium >/dev/null

# ---------- ৪) .env ----------
echo "[4/7] .env..."
if [ -f "$APP_DIR/.env" ]; then
    echo "   .env আগেই আছে — অপরিবর্তিত রাখা হলো"
else
    ADMIN_KEY="DevX-$(openssl rand -hex 16)"
    cat > "$APP_DIR/.env" <<EOF
PORT=$PORT
ADMIN_SECRET_KEY=$ADMIN_KEY
FLASK_SECRET_KEY=$(openssl rand -base64 32 | tr -d '\n')
GITHUB_TOKEN=
GITHUB_REPO=
OPENROUTER_API_KEY=
EOF
    chmod 600 "$APP_DIR/.env"
    echo "   .env তৈরি — ADMIN_SECRET_KEY = $ADMIN_KEY"
fi

# ---------- ৫) systemd service ----------
echo "[5/7] systemd service ($SERVICE_NAME)..."
cat > "/etc/systemd/system/$SERVICE_NAME.service" <<EOF
[Unit]
Description=Developer X / Shadow Hosting panel
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$APP_DIR
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/app.py
Restart=always
RestartSec=5
User=root
StandardOutput=append:$APP_DIR/server.log
StandardError=append:$APP_DIR/server.log

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$SERVICE_NAME" >/dev/null
systemctl restart "$SERVICE_NAME"

# ---------- ৬) ফায়ারওয়াল ----------
echo "[6/7] ফায়ারওয়াল..."
if command -v ufw >/dev/null 2>&1; then
    ufw allow "$PORT"/tcp >/dev/null 2>&1 || true
    echo "   ufw: TCP $PORT খোলা হলো (চাইলে পরে বন্ধ করে শুধু Tailscale ব্যবহার করো)"
else
    echo "   ufw নেই — ক্লাউড প্রোভাইডারের Security Group-এ TCP $PORT খুলে দাও"
fi

# ---------- ৭) যাচাই ----------
echo "[7/7] যাচাই..."
sleep 6
CODE="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/login" || true)"
echo
echo "──────────────────────────────────────────────"
echo " লোকাল চেক: http://127.0.0.1:$PORT/login => $CODE"
echo " স্ট্যাটাস:  systemctl status $SERVICE_NAME"
echo " লগ:        tail -f $APP_DIR/server.log"
echo " রিস্টার্ট:  systemctl restart $SERVICE_NAME"
echo
echo " শেষ ধাপ:"
echo "  1) প্রোভাইডারের Security Group/Firewall-এ TCP $PORT খোলো"
echo "  2) ব্রাউজারে: http://<সার্ভারের-IP>:$PORT"
echo "  3) অ্যাডমিন key: $APP_DIR/.env → ADMIN_SECRET_KEY"
echo "──────────────────────────────────────────────"
