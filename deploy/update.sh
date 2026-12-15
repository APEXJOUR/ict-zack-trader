#!/usr/bin/env bash
# SMC Terminal — update on VPS (run from the app folder):  sudo bash deploy/update.sh
set -e
cd "$(dirname "$0")/.."
if [ -d .git ]; then
  git pull || true
fi
. .venv/bin/activate
pip install -r deploy/requirements-prod.txt
sudo systemctl restart smc-terminal
echo "Updated + restarted OK. Logs: journalctl -u smc-terminal -f"
