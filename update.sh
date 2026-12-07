#!/usr/bin/env bash
# Update Spoolmill from the command line. Works for Docker and for ./install.sh installs.
# (With install.sh you can also just press "Update now" in the app.)
#
#   ./update.sh
set -euo pipefail
cd "$(dirname "$0")"
PORT="${SPOOLMILL_PORT:-${PRINTFARM_PORT:-8080}}"  # legacy-name

echo "Taking a backup first …"
if curl -fsS -m 300 -X POST "http://localhost:$PORT/api/system/backups" -H 'Content-Type: application/json' \
     -d '{"kind": "before-update"}' >/dev/null 2>&1; then
  echo "  ✓ Backup saved in data/backups"
else
  echo "  (Spoolmill did not answer, so no backup was taken. Your data folder is not touched by the update.)"
fi

echo "Downloading the new version …"
git pull --ff-only

# Spoolmill was called PrintFarm before: its container and service may still have the old name
if [ -f compose.yaml ] && command -v docker >/dev/null \
   && { docker compose ps -q spoolmill 2>/dev/null | grep -q . || docker ps -q -f name='^printfarm$' 2>/dev/null | grep -q .; }; then  # legacy-name
  echo "Rebuilding and restarting the container …"
  docker rm -f printfarm >/dev/null 2>&1 || true  # legacy-name
  docker compose up -d --build --remove-orphans
elif command -v systemctl >/dev/null && systemctl is-enabled spoolmill >/dev/null 2>&1; then
  .venv/bin/python -m pip install --quiet -r requirements.txt
  sudo systemctl restart spoolmill
elif command -v systemctl >/dev/null && systemctl is-enabled printfarm >/dev/null 2>&1; then  # legacy-name
  .venv/bin/python -m pip install --quiet -r requirements.txt
  sudo systemctl restart printfarm  # legacy-name
  echo "Tip: run ./install.sh once to give the service its new name, spoolmill."
else
  [ -d .venv ] && .venv/bin/python -m pip install --quiet -r requirements.txt
  echo "Updated. Start Spoolmill again to use the new version."
  exit 0
fi
echo "✓ Spoolmill is updated."
