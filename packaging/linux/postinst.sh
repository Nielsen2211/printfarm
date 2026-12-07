#!/bin/sh
# After installing or upgrading the Spoolmill package (.deb and .rpm share this script).
# Makes the 'spoolmill' user, installs the Python packages in /opt/spoolmill/.venv and starts the service.
set -e
APP=/opt/spoolmill
DATA=/var/lib/spoolmill

say() { printf '%s\n' "$*"; }

if ! getent passwd spoolmill >/dev/null; then
  NOLOGIN="$(command -v nologin || echo /usr/sbin/nologin)"
  useradd --system --home-dir "$DATA" --no-create-home --shell "$NOLOGIN" --user-group spoolmill
fi
# Spoolmill was called PrintFarm before: the data of a printfarm package moves along (legacy-name)
if [ -d /var/lib/printfarm ] && { [ ! -d "$DATA" ] || [ -z "$(ls -A "$DATA" 2>/dev/null)" ]; }; then  # legacy-name
  rmdir "$DATA" 2>/dev/null || true
  mv /var/lib/printfarm "$DATA"  # legacy-name
  say "Spoolmill: moved your data from the old Spoolmill folder to $DATA"
  chown -R spoolmill:spoolmill "$DATA"
fi
# Camera devices and serial ports, if the groups exist
for g in video dialout; do getent group "$g" >/dev/null && usermod -aG "$g" spoolmill || true; done
mkdir -p "$DATA"
chown spoolmill:spoolmill "$DATA"
chmod 750 "$DATA"

PY=""
for c in python3.14 python3.13 python3.12 python3.11 python3; do
  p="$(command -v "$c" 2>/dev/null || true)"
  if [ -n "$p" ] && "$p" -c 'import sys, venv; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then PY="$p"; break; fi
done
if [ -z "$PY" ]; then
  say "Spoolmill needs Python 3.11 or newer with the venv module (Debian 12+, Ubuntu 24.04+, Fedora 39+, Raspberry Pi OS Bookworm+)."
  exit 1
fi

say "Spoolmill: installing Python packages (needs internet, about a minute) ..."
# A new Python version on the system (distro upgrade) needs a fresh venv
if [ -x "$APP/.venv/bin/python" ] && ! "$APP/.venv/bin/python" -c 'import sys' 2>/dev/null; then rm -rf "$APP/.venv"; fi
[ -x "$APP/.venv/bin/python" ] || "$PY" -m venv "$APP/.venv"
"$APP/.venv/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade pip >/dev/null 2>&1 || true
if ! "$APP/.venv/bin/python" -m pip install --quiet --disable-pip-version-check -r "$APP/requirements.txt"; then
  say "Spoolmill: the Python packages could not be downloaded. Check the internet connection and install the package again."
  exit 1
fi

# Let devices on the home network reach Spoolmill (only if a firewall is switched on)
if command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
  firewall-cmd --quiet --permanent --add-service=http --add-service=mdns --add-port=8080/tcp --add-port=8443/tcp || true
  firewall-cmd --quiet --reload || true
elif command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow 80/tcp >/dev/null || true; ufw allow 8080/tcp >/dev/null || true
  ufw allow 8443/tcp >/dev/null || true; ufw allow 5353/udp >/dev/null || true
fi

# Printer network (Settings → Printer network): the service user may run exactly the root helper, nothing else
if command -v sudo >/dev/null 2>&1 && [ -x /usr/lib/printfarm/printfarm-printernet ]; then
  T="$(mktemp)"
  echo "spoolmill ALL=(root) NOPASSWD: /usr/lib/printfarm/printfarm-printernet" > "$T"
  if visudo -cf "$T" >/dev/null 2>&1; then install -o root -g root -m 0440 "$T" /etc/sudoers.d/printfarm-printernet; fi
  echo "spoolmill ALL=(root) NOPASSWD: /usr/lib/printfarm/printfarm-wifi" > "$T"   # Settings → Wi-Fi
  if visudo -cf "$T" >/dev/null 2>&1; then install -o root -g root -m 0440 "$T" /etc/sudoers.d/printfarm-wifi; fi
  rm -f "$T"
fi

# System updates (Backup & update): the service user may run exactly the update helper, nothing else
if command -v sudo >/dev/null 2>&1 && [ -x /usr/lib/printfarm/printfarm-osupdate ]; then
  T="$(mktemp)"
  echo "spoolmill ALL=(root) NOPASSWD: /usr/lib/printfarm/printfarm-osupdate" > "$T"
  if visudo -cf "$T" >/dev/null 2>&1; then install -o root -g root -m 0440 "$T" /etc/sudoers.d/printfarm-osupdate; fi
  rm -f "$T"
fi

if [ -d /run/systemd/system ]; then
  systemctl daemon-reload || true
  systemctl enable spoolmill >/dev/null 2>&1 || true
  systemctl restart spoolmill || true
  say ""
  say "Spoolmill is running and starts by itself when the computer starts."
  say "Open it in a browser on any device on your network:  http://spoolmill.local"
  say "(If that does not open: http://$(hostname -I 2>/dev/null | awk '{print $1}')  or  http://$(hostname -I 2>/dev/null | awk '{print $1}'):8080)"
else
  say "Start Spoolmill with:  spoolmill --port 8080"
fi
exit 0
