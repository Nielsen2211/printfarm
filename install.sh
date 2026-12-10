#!/usr/bin/env bash
# Install Spoolmill on a Raspberry Pi or any Linux computer (Debian, Ubuntu, Raspberry Pi OS, Fedora, Arch, openSUSE)
# and start it automatically. The easiest way is the one-line installer, which downloads Spoolmill and runs this:
#
#   curl -fsSL https://raw.githubusercontent.com/Nielsen2211/printfarm/main/get.sh | bash
#
# Or by hand:   git clone https://github.com/Nielsen2211/printfarm.git spoolmill && cd spoolmill && ./install.sh
#
# Options:  --port 80          port for the web page (default 80, or 8080 if 80 is taken; an existing install keeps its port)
#           --user NAME        run the service as this user (default: you; as root: a 'spoolmill' system user)
#           --no-service       only install, don't start it automatically
#           --no-start         set up the service but don't start it now (used when building the Raspberry Pi image)
#           --appliance        this computer is only for Spoolmill (the Raspberry Pi image): open the setup menu at every
#                              SSH login, and open the setup Wi-Fi "Spoolmill-Setup" when there is no network
#           --with-slicer      also download OrcaSlicer now (about 200 MB), so slicing works right away
#           --no-slicer        don't install the system libraries OrcaSlicer needs
#
# Running it again is safe: it updates the Python packages and the service.
set -euo pipefail

PORT=""
SERVICE=1
START=1
APPLIANCE=0
SLICER=libs
{ [ -e /etc/profile.d/spoolmill-setup.sh ] || [ -e /etc/profile.d/spoolmill-setup.sh ]; } && APPLIANCE=1   # an earlier --appliance install keeps it
# Spoolmill was called PrintFarm before: an install from then has the service 'printfarm', which this replaces
OLD_UNIT=/etc/systemd/system/printfarm.service  # legacy-name
RUN_USER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    --user) RUN_USER="$2"; shift 2 ;;
    --no-service) SERVICE=0; shift ;;
    --no-start) START=0; shift ;;
    --appliance) APPLIANCE=1; shift ;;
    --with-slicer) SLICER=full; shift ;;
    --no-slicer) SLICER=none; shift ;;
    -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
done

cd "$(dirname "$0")"
DIR="$(pwd)"
bold() { printf '\n\033[1m%s\033[0m\n' "$*"; }
ok() { printf '  \033[32m✓\033[0m %s\n' "$*"; }
die() { printf '\n\033[31m%s\033[0m\n' "$*"; exit 1; }

SUDO=""
if [ "$(id -u)" -ne 0 ]; then SUDO="sudo"; fi
if [ -z "$RUN_USER" ]; then
  OLD_USER="$(sed -n 's/^User=//p' "$OLD_UNIT" /etc/systemd/system/spoolmill.service 2>/dev/null | head -1 || true)"
  if [ -n "$OLD_USER" ] && id "$OLD_USER" >/dev/null 2>&1; then RUN_USER="$OLD_USER"   # keep who owns the data
  elif [ "$(id -u)" -eq 0 ]; then RUN_USER="spoolmill"; else RUN_USER="$(id -un)"; fi
fi

pkg_install() {   # install system packages with whatever package manager this distro has
  if command -v apt-get >/dev/null; then
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get update -qq
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "$@"
  elif command -v dnf >/dev/null; then $SUDO dnf install -y -q "$@"
  elif command -v pacman >/dev/null; then $SUDO pacman -Sy --noconfirm --needed "$@"
  elif command -v zypper >/dev/null; then $SUDO zypper --non-interactive install "$@"
  else return 1; fi
}

find_python() {
  for c in python3.14 python3.13 python3.12 python3.11 python3; do
    p="$(command -v "$c" 2>/dev/null || true)"
    if [ -n "$p" ] && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}

bold "Spoolmill installer"
echo "  Folder: $DIR"

# 1. Python 3.11+ with venv, and git for updates
bold "1/5 Python"
PY="$(find_python || true)"
if [ -z "$PY" ] || ! "$PY" -c 'import venv, ensurepip' 2>/dev/null || ! command -v git >/dev/null; then
  echo "  Installing Python and git …"
  if command -v apt-get >/dev/null; then
    pkg_install python3 python3-venv python3-pip git ca-certificates || true
    # Ubuntu 22.04 / Debian 11 have an older python3: get 3.11 next to it
    find_python >/dev/null || pkg_install python3.11 python3.11-venv || true
  elif command -v dnf >/dev/null; then pkg_install python3 python3-pip git || true
  elif command -v pacman >/dev/null; then pkg_install python python-pip git || true
  elif command -v zypper >/dev/null; then pkg_install python311 python311-pip git || pkg_install python3 python3-pip git || true
  fi
  PY="$(find_python || true)"
fi
[ -n "$PY" ] || die "Spoolmill needs Python 3.11 or newer. Install it with your system's package manager and run ./install.sh again."
if ! "$PY" -c 'import venv, ensurepip' 2>/dev/null; then
  V="$("$PY" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
  pkg_install "python$V-venv" >/dev/null 2>&1 || pkg_install python3-venv >/dev/null 2>&1 || true
  "$PY" -c 'import venv, ensurepip' 2>/dev/null || die "Python's venv module is missing. Install the python3-venv package for your system."
fi
ok "$("$PY" -V)"

# 2. The user the service runs as
bold "2/5 User"
if ! id "$RUN_USER" >/dev/null 2>&1; then
  NOLOGIN="$(command -v nologin || echo /usr/sbin/nologin)"
  $SUDO useradd --system --create-home --home-dir "/var/lib/$RUN_USER" --shell "$NOLOGIN" --user-group "$RUN_USER"
  ok "Made the system user '$RUN_USER'"
fi
for g in video dialout; do getent group "$g" >/dev/null && $SUDO usermod -aG "$g" "$RUN_USER" 2>/dev/null || true; done
ok "Spoolmill runs as '$RUN_USER'"

# 3. Python packages in .venv
bold "3/5 Packages"
[ -x .venv/bin/python ] && ! .venv/bin/python -c 'import sys' 2>/dev/null && rm -rf .venv   # Python was upgraded
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --quiet --disable-pip-version-check --upgrade pip
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt
mkdir -p data
ok "Installed in $DIR/.venv"

# Slicing in the app (OrcaSlicer): the system libraries it needs, and with --with-slicer OrcaSlicer itself.
# Never stops the install: without them only slicing is off, and Settings → Slicer says what is missing.
if [ "$SLICER" != none ] && [ "$(uname -s)" = Linux ]; then
  if WHY="$(.venv/bin/python -m app.slicer check 2>&1)"; then
    PM=""
    if command -v apt-get >/dev/null; then PM=apt
    elif command -v dnf >/dev/null; then PM=dnf
    elif command -v pacman >/dev/null; then PM=pacman
    elif command -v zypper >/dev/null; then PM=zypper; fi
    if [ -n "$PM" ] && pkg_install $(.venv/bin/python -m app.slicer packages "$PM") >/dev/null 2>&1; then
      ok "Libraries for slicing installed"
    else
      echo "  Couldn't install the libraries for slicing. Settings → Slicer → Test slicing shows what is missing."
    fi
    if [ "$SLICER" = full ]; then
      .venv/bin/python -m app.slicer install --data data && ok "OrcaSlicer installed" \
        || echo "  OrcaSlicer wasn't downloaded. Install it later in the app: Settings → Slicer."
    fi
  else
    echo "  Slicing in the app isn't possible here: $WHY"
  fi
fi
if [ "$RUN_USER" != "$(id -un)" ]; then $SUDO chown -R "$RUN_USER": "$DIR"; fi

# 4. git remembers the GitHub login, so updates from the app work without a password prompt
bold "4/5 Updates"
as_user() {
  if [ "$RUN_USER" = "$(id -un)" ]; then "$@"
  elif [ "$(id -u)" -eq 0 ]; then runuser -u "$RUN_USER" -- env HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)" "$@"
  else sudo -u "$RUN_USER" -H "$@"; fi
}
if [ -d .git ] && command -v git >/dev/null; then
  as_user git config --global --add safe.directory "$DIR" 2>/dev/null || true
  # A login given to the one-line installer (as root) is handed on to the service user
  if [ "$RUN_USER" != "$(id -un)" ] && [ -f "$HOME/.git-credentials" ]; then
    UHOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
    if [ -n "$UHOME" ] && ! grep -qs "@github.com" "$UHOME/.git-credentials"; then
      grep "@github.com" "$HOME/.git-credentials" | $SUDO tee -a "$UHOME/.git-credentials" >/dev/null || true
      $SUDO chown "$RUN_USER": "$UHOME/.git-credentials" 2>/dev/null && $SUDO chmod 600 "$UHOME/.git-credentials" || true
      as_user git -C "$DIR" config credential.helper store
    fi
  fi
  if GIT_TERMINAL_PROMPT=0 as_user git -C "$DIR" ls-remote -q origin HEAD >/dev/null 2>&1; then
    ok "Spoolmill can fetch new versions. Update from the app: Backup & update → Update now."
  else
    echo "  The code is in a private GitHub repository, so updates need your GitHub login once."
    echo "  You can type it in the app later (Backup & update), or now:"
    echo "  user name, and a token as password (github.com → Settings → Developer settings → Tokens)."
    as_user git -C "$DIR" config credential.helper store
    if [ -t 0 ] && as_user git -C "$DIR" fetch -q origin; then
      ok "Login saved. Updates from the app will work."
    else
      echo "  Skipped. Type the login in the app under Backup & update when you want updates."
    fi
  fi
else
  echo "  Not a git clone: one-click updates are off. Install with the one-line installer or 'git clone' to get them."
fi

# 5. Start automatically
bold "5/5 Start"
UNIT=/etc/systemd/system/spoolmill.service
if [ -z "$PORT" ]; then
  PORT="$( { sed -n 's/.*run.py --port \([0-9]*\).*/\1/p' "$UNIT" "$OLD_UNIT" 2>/dev/null || true; } | head -1)"   # keep the port of an earlier install
  PORT="${PORT:-80}"
fi
FALLBACK=""
[ "$PORT" = 80 ] && FALLBACK=" --fallback-port 8080"
if [ "$SERVICE" = 1 ] && command -v systemctl >/dev/null && { [ -d /run/systemd/system ] || [ "$START" = 0 ]; }; then
  if [ -e "$OLD_UNIT" ]; then   # Spoolmill -> Spoolmill: same folder, data and port, new service name
    $SUDO systemctl disable --now --quiet printfarm 2>/dev/null || true  # legacy-name
    $SUDO rm -f "$OLD_UNIT"
    ok "The old service 'printfarm' is now called 'spoolmill'"  # legacy-name
  fi
  $SUDO tee "$UNIT" >/dev/null <<UNIT
[Unit]
Description=Spoolmill
Wants=network-online.target
After=network-online.target

[Service]
User=$RUN_USER
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/python run.py --port $PORT$FALLBACK
Environment=SPOOLMILL_INSTALL=service PYTHONUNBUFFERED=1
# lets Spoolmill use port 80, so the address is just http://spoolmill.local
AmbientCapabilities=CAP_NET_BIND_SERVICE
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
  $SUDO systemctl enable --quiet spoolmill 2>/dev/null || $SUDO systemctl enable spoolmill
  if [ "$START" = 1 ]; then
    $SUDO systemctl daemon-reload
    $SUDO systemctl restart spoolmill
  fi
  ok "Runs as the service 'spoolmill' and starts when the computer starts."
  echo "    Logs:    journalctl -u spoolmill -f"
  echo "    Restart: sudo systemctl restart spoolmill"
else
  echo "  Start it with:  $DIR/.venv/bin/python run.py --port 8080"
  PORT=8080
fi

# Printer network (Settings → Printer network): a small root helper that turns the Wi-Fi into the printers' own
# network. Copied to a root-owned place, and sudo allows the service user to run exactly that program.
HELPER_SRC="$DIR/packaging/printernet/printfarm-printernet"
if [ -f "$HELPER_SRC" ] && [ "$(uname -s)" = Linux ] && [ "$SERVICE" = 1 ] && { command -v nmcli >/dev/null || [ -d /etc/NetworkManager ]; }; then
  $SUDO install -o root -g root -m 0755 "$HELPER_SRC" /usr/local/sbin/printfarm-printernet
  command -v nft >/dev/null || pkg_install nftables >/dev/null 2>&1 || true
  command -v iw >/dev/null || pkg_install iw >/dev/null 2>&1 || true
  if [ "$RUN_USER" != root ] && command -v sudo >/dev/null; then
    TMP_SUDO="$(mktemp)"
    echo "$RUN_USER ALL=(root) NOPASSWD: /usr/local/sbin/printfarm-printernet" > "$TMP_SUDO"
    if $SUDO visudo -cf "$TMP_SUDO" >/dev/null 2>&1; then
      $SUDO install -o root -g root -m 0440 "$TMP_SUDO" /etc/sudoers.d/printfarm-printernet
      ok "Printer network ready (Settings → Printer network)"
    fi
    rm -f "$TMP_SUDO"
  fi
fi

# System updates (Settings → Backup & update): a small root helper that looks for and installs updates for this
# computer (apt or dnf, plus the Raspberry Pi bootloader). Same idea as above: root-owned, sudo allows only that program.
OSUP_SRC="$DIR/packaging/osupdate/printfarm-osupdate"
if [ -f "$OSUP_SRC" ] && [ "$(uname -s)" = Linux ] && [ "$SERVICE" = 1 ] && { command -v apt-get >/dev/null || command -v dnf >/dev/null; }; then
  $SUDO install -o root -g root -m 0755 "$OSUP_SRC" /usr/local/sbin/printfarm-osupdate
  if [ "$RUN_USER" != root ] && command -v sudo >/dev/null; then
    TMP_SUDO="$(mktemp)"
    echo "$RUN_USER ALL=(root) NOPASSWD: /usr/local/sbin/printfarm-osupdate" > "$TMP_SUDO"
    if $SUDO visudo -cf "$TMP_SUDO" >/dev/null 2>&1; then
      $SUDO install -o root -g root -m 0440 "$TMP_SUDO" /etc/sudoers.d/printfarm-osupdate
      ok "System updates ready (Settings → Backup & update)"
    fi
    rm -f "$TMP_SUDO"
  fi
fi

# OpenSCAD for Gridfinity and Make: the development snapshot from OpenSCAD's own apt repository (package
# openscad-nightly), installed by the helper above. Never stops the install; the Gridfinity page can do it later.
if [ -x /usr/local/sbin/printfarm-osupdate ] && command -v apt-get >/dev/null && [ "${NO_OPENSCAD:-0}" != 1 ]; then
  if command -v openscad-nightly >/dev/null || $SUDO /usr/local/sbin/printfarm-osupdate openscad >/dev/null 2>&1; then
    ok "OpenSCAD ready (Gridfinity and Make)"
  else
    echo "  OpenSCAD wasn't installed now. Install it later in the app: Gridfinity → Install OpenSCAD."
  fi
fi

# Setup menu (spoolmill-setup, also for SSH) and the Wi-Fi helper behind it and behind Settings → Wi-Fi
if [ -f "$DIR/packaging/setup/spoolmill-setup" ] && [ "$(uname -s)" = Linux ]; then
  $SUDO install -o root -g root -m 0755 "$DIR/packaging/setup/spoolmill-setup" /usr/local/bin/spoolmill-setup
  $SUDO ln -sf spoolmill-setup /usr/local/bin/printfarm-setup   # the old name still opens the menu (legacy-name)
  if [ "$SERVICE" = 1 ] && { command -v nmcli >/dev/null || [ -d /etc/NetworkManager ]; }; then
    $SUDO install -o root -g root -m 0755 "$DIR/packaging/setup/printfarm-wifi" /usr/local/sbin/printfarm-wifi
    if [ "$RUN_USER" != root ] && command -v sudo >/dev/null; then
      TMP_SUDO="$(mktemp)"
      echo "$RUN_USER ALL=(root) NOPASSWD: /usr/local/sbin/printfarm-wifi" > "$TMP_SUDO"
      if $SUDO visudo -cf "$TMP_SUDO" >/dev/null 2>&1; then
        $SUDO install -o root -g root -m 0440 "$TMP_SUDO" /etc/sudoers.d/printfarm-wifi
      fi
      rm -f "$TMP_SUDO"
    fi
  fi
  if [ "$APPLIANCE" = 1 ]; then
    $SUDO install -o root -g root -m 0644 "$DIR/packaging/setup/spoolmill-setup-login.sh" /etc/profile.d/spoolmill-setup.sh
    $SUDO rm -f /etc/profile.d/printfarm-setup.sh  # legacy-name
    if [ -x /usr/local/sbin/printfarm-wifi ] && command -v systemctl >/dev/null; then
      $SUDO install -o root -g root -m 0644 "$DIR/packaging/setup/printfarm-wifi-setup.service" /etc/systemd/system/printfarm-wifi-setup.service
      $SUDO systemctl enable --quiet printfarm-wifi-setup 2>/dev/null || true
      [ "$START" = 1 ] && [ -d /run/systemd/system ] && { $SUDO systemctl daemon-reload; $SUDO systemctl restart printfarm-wifi-setup || true; }
    fi
    ok "Setup menu opens when you log in with ssh; setup Wi-Fi when there is no network"
  else
    ok "Setup menu: type  spoolmill-setup"
  fi
fi
# Let phones and other computers reach it if a firewall is on
if command -v firewall-cmd >/dev/null && $SUDO firewall-cmd --state >/dev/null 2>&1; then
  $SUDO firewall-cmd --quiet --permanent --add-port="$PORT/tcp" --add-port=8080/tcp --add-service=mdns && $SUDO firewall-cmd --quiet --reload \
    && ok "Opened port $PORT in the firewall"
elif command -v ufw >/dev/null && $SUDO ufw status 2>/dev/null | grep -q "Status: active"; then
  $SUDO ufw allow "$PORT/tcp" >/dev/null && $SUDO ufw allow 8080/tcp >/dev/null && $SUDO ufw allow 5353/udp >/dev/null \
    && ok "Opened port $PORT in the firewall"
fi

[ "$START" = 1 ] || exit 0
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
SFX=""; [ "$PORT" = 80 ] || SFX=":$PORT"
bold "Done! Open Spoolmill in a browser on any device on your network:"
echo "    http://spoolmill.local$SFX"
echo "    http://${IP:-$(hostname)}$SFX     (if the name does not open)"
[ "$PORT" = 80 ] && echo "    (if another program already used port 80, Spoolmill is on port 8080 instead)"
echo
