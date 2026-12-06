#!/bin/sh
# /usr/bin/printfarm: run PrintFarm's own commands, e.g.  sudo printfarm --reset-password
# (the background service is started by systemd: sudo systemctl status printfarm)
if [ "$(id -u)" -eq 0 ]; then
  exec runuser -u printfarm -- /opt/printfarm/.venv/bin/python /opt/printfarm/run.py --data /var/lib/printfarm "$@"
fi
exec /opt/printfarm/.venv/bin/python /opt/printfarm/run.py --data /var/lib/printfarm "$@"
