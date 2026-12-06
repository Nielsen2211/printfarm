#!/bin/sh
# After the package is removed: delete the Python packages we installed. Your data in /var/lib/printfarm stays
# (delete it yourself if you want to), so installing PrintFarm again brings everything back.
case "$1" in
  remove|purge|0)
    rm -rf /opt/printfarm/.venv
    rm -f /etc/sudoers.d/printfarm-printernet /etc/sudoers.d/printfarm-osupdate /etc/sudoers.d/printfarm-wifi
    find /opt/printfarm -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
    rmdir /opt/printfarm 2>/dev/null || true
    [ -d /run/systemd/system ] && systemctl daemon-reload >/dev/null 2>&1 || true ;;
esac
exit 0
