#!/usr/bin/env bash
# Update PrintFarm from the command line. Works for Docker and for ./install.sh installs.
# (With install.sh you can also just press "Update now" in the app.)
#
#   ./update.sh
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PRINTFARM_PORT:-8080}"

echo "Taking a backup first …"
if curl -fsS -m 300 -X POST "http://localhost:$PORT/api/system/backups" -H 'Content-Type: application/json' \
     -d '{"kind": "before-update"}' >/dev/null 2>&1; then
  echo "  ✓ Backup saved in data/backups"
else
  echo "  (PrintFarm did not answer, so no backup was taken. Your data folder is not touched by the update.)"
fi

echo "Downloading the new version …"
git pull --ff-only

if [ -f compose.yaml ] && command -v docker >/dev/null && docker compose ps -q printfarm 2>/dev/null | grep -q .; then
  echo "Rebuilding and restarting the container …"
  docker compose up -d --build
elif command -v systemctl >/dev/null && systemctl is-enabled printfarm >/dev/null 2>&1; then
  .venv/bin/python -m pip install --quiet -r requirements.txt
  sudo systemctl restart printfarm
else
  [ -d .venv ] && .venv/bin/python -m pip install --quiet -r requirements.txt
  echo "Updated. Start PrintFarm again to use the new version."
  exit 0
fi
echo "✓ PrintFarm is updated."
