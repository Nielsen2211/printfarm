#!/bin/sh
# Before the package is removed (not on upgrade): stop the service. $1 is "remove"/"purge" (deb) or 0 (rpm).
case "$1" in
  remove|purge|0)
    if [ -d /run/systemd/system ]; then
      systemctl disable --now spoolmill >/dev/null 2>&1 || true
    fi ;;
esac
exit 0
