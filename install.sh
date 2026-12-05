#!/usr/bin/env bash
# Install PrintFarm on a Raspberry Pi or any Linux computer, and start it automatically.
#
#   git clone https://github.com/Nielsen2211/printfarm.git
#   cd printfarm
#   ./install.sh                 # options: --port 8080  --no-service
#
# Running it again is safe: it updates the Python packages and the service.
set -euo pipefail

PORT=8080
SERVICE=1
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    --no-service) SERVICE=0; shift ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
done

cd "$(dirname "$0")"
DIR="$(pwd)"
USER_NAME="$(id -un)"
bold() { printf '\n\033[1m%s\033[0m\n' "$*"; }
ok() { printf '  \033[32m✓\033[0m %s\n' "$*"; }
die() { printf '\n\033[31m%s\033[0m\n' "$*"; exit 1; }

SUDO=""
if [ "$(id -u)" -ne 0 ]; then SUDO="sudo"; fi

bold "PrintFarm installer"
echo "  Folder: $DIR"

# 1. Python 3.11+ with venv
bold "1/4 Python"
PY="$(command -v python3 || true)"
[ -n "$PY" ] || die "python3 is missing. On Raspberry Pi OS / Debian / Ubuntu: sudo apt install python3 python3-venv"
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || die "PrintFarm needs Python 3.11 or newer (you have $("$PY" -V)). Raspberry Pi OS Bookworm or newer has it."
if ! "$PY" -c 'import venv, ensurepip' 2>/dev/null; then
  if command -v apt-get >/dev/null; then
    echo "  Installing python3-venv …"
    $SUDO apt-get update -qq && $SUDO apt-get install -y -qq python3-venv git
  else
    die "Python's venv module is missing. Install the python3-venv package for your system."
  fi
fi
ok "$("$PY" -V)"

# 2. Python packages in .venv
bold "2/4 Packages"
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -r requirements.txt
ok "Installed in $DIR/.venv"

# 3. git remembers the GitHub login, so updates from the app work without a password prompt
bold "3/4 Updates"
if [ -d .git ] && command -v git >/dev/null; then
  if GIT_TERMINAL_PROMPT=0 git ls-remote -q origin HEAD >/dev/null 2>&1; then
    ok "PrintFarm can fetch new versions. Update from the app: Backup & update → Update now."
  else
    echo "  The code is in a private GitHub repository, so git needs your login once."
    echo "  Use your GitHub user name, and a token as password (github.com → Settings → Developer settings → Tokens)."
    git config credential.helper store
    if git fetch -q origin; then
      ok "Login saved. Updates from the app will work."
    else
      echo "  Could not log in. You can still use PrintFarm; run ./install.sh again later to enable updates."
    fi
  fi
else
  echo "  Not a git clone: one-click updates are off. Install with 'git clone' to get them."
fi

# 4. Start automatically
bold "4/4 Start"
if [ "$SERVICE" = 1 ] && command -v systemctl >/dev/null && [ -d /run/systemd/system ]; then
  UNIT=/etc/systemd/system/printfarm.service
  $SUDO tee "$UNIT" >/dev/null <<UNIT
[Unit]
Description=PrintFarm
Wants=network-online.target
After=network-online.target

[Service]
User=$USER_NAME
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/python run.py --port $PORT
Environment=PRINTFARM_INSTALL=service
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
  $SUDO systemctl daemon-reload
  $SUDO systemctl enable --quiet printfarm
  $SUDO systemctl restart printfarm
  ok "Runs as the service 'printfarm' and starts when the computer starts."
  echo "    Logs:    journalctl -u printfarm -f"
  echo "    Restart: sudo systemctl restart printfarm"
else
  echo "  Start it with:  $DIR/.venv/bin/python run.py --port $PORT"
fi

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
bold "Done! Open PrintFarm in a browser on any device on your network:"
echo "    http://${IP:-$(hostname)}:$PORT"
echo "    http://$(hostname).local:$PORT"
echo
