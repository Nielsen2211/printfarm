#!/bin/sh
# Remove Spoolmill from this Mac:   sudo /Library/Spoolmill/uninstall.sh
# Your data stays in "/Library/Application Support/Spoolmill" (delete that folder too to remove everything).
if [ "$(id -u)" -ne 0 ]; then exec sudo "$0" "$@"; fi
launchctl bootout system/dk.printfarm.server 2>/dev/null || true
rm -f /Library/LaunchDaemons/dk.printfarm.server.plist
for py in /Library/Spoolmill/python/bin/python3.*; do
  /usr/libexec/ApplicationFirewall/socketfilterfw --remove "$py" >/dev/null 2>&1 || true
done
rm -rf /Library/Spoolmill /Applications/Spoolmill.app
pkgutil --forget dk.printfarm.pkg >/dev/null 2>&1 || true
echo "Spoolmill is removed. Your data is still in /Library/Application Support/Spoolmill."
