#!/bin/sh
# After the package is removed: delete the Python packages we installed. Your data in /var/lib/spoolmill stays
# (delete it yourself if you want to), so installing Spoolmill again brings everything back.
case "$1" in
  remove|purge|0)
    rm -rf /opt/spoolmill/.venv
    rm -f /etc/sudoers.d/printfarm-printernet /etc/sudoers.d/printfarm-osupdate /etc/sudoers.d/printfarm-wifi
    find /opt/spoolmill -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
    rmdir /opt/spoolmill 2>/dev/null || true
    [ -d /run/systemd/system ] && systemctl daemon-reload >/dev/null 2>&1 || true ;;
esac
exit 0
