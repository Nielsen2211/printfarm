#!/bin/sh
# /usr/bin/spoolmill: run Spoolmill's own commands, e.g.  sudo spoolmill --reset-password
# (the background service is started by systemd: sudo systemctl status spoolmill)
if [ "$(id -u)" -eq 0 ]; then
  exec runuser -u spoolmill -- /opt/spoolmill/.venv/bin/python /opt/spoolmill/run.py --data /var/lib/spoolmill "$@"
fi
exec /opt/spoolmill/.venv/bin/python /opt/spoolmill/run.py --data /var/lib/spoolmill "$@"
