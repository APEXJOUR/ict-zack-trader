#!/usr/bin/env bash
# SMC Terminal — VPS installer (Ubuntu/Debian)
# Run on the VPS as root:  sudo bash deploy/install.sh
set -e
cd "$(dirname "$0")/.."
APP_DIR="$(pwd)"
echo "==> Installing system packages..."
apt-get update -y
apt-get install -y python3 python3-venv python3-pip git curl ufw || true

echo "==> Creating virtual environment..."
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip
pip install -r deploy/requirements-prod.txt

echo "==> Preparing .env..."
if [ ! -f .env ]; then
  cp .env.example .env
  echo "!! /!\ .env created from example — EDIT IT with your real Telegram keys:"
  echo "   nano $APP_DIR/.env"
fi

echo "==> Installing systemd service (auto-start on boot + restart if crash)..."
RUN_USER="${SUDO_USER:-$(whoami)}"
sed -e "s|__APP_DIR__|${APP_DIR}|g" -e "s|__RUN_USER__|${RUN_USER}|g" deploy/smc-terminal.service > /etc/systemd/system/smc-terminal.service
# Give the app user write access to the folder (SQLite db + logs live here)
chown -R "${RUN_USER}:${RUN_USER}" "${APP_DIR}" || true
systemctl daemon-reload
systemctl enable smc-terminal

echo "==> Opening firewall port 8000 (dashboard)..."
ufw allow 8000/tcp || true
ufw allow OpenSSH || true

echo ""
echo "==================================================="
echo " DONE. Next steps:"
echo " 1) Edit .env with your Telegram token/chat id:"
echo "    nano $APP_DIR/.env"
echo " 2) Start the bot:"
echo "    sudo systemctl start smc-terminal"
echo " 3) Check status/logs:"
echo "    sudo systemctl status smc-terminal"
echo "    journalctl -u smc-terminal -f"
echo " 4) Open dashboard from your phone/PC:"
echo "    http://YOUR_VPS_IP:8000"
echo "==================================================="
