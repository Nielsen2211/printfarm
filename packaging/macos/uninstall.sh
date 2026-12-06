#!/bin/sh
# Remove PrintFarm from this Mac:   sudo /Library/PrintFarm/uninstall.sh
# Your data stays in "/Library/Application Support/PrintFarm" (delete that folder too to remove everything).
if [ "$(id -u)" -ne 0 ]; then exec sudo "$0" "$@"; fi
launchctl bootout system/dk.printfarm.server 2>/dev/null || true
rm -f /Library/LaunchDaemons/dk.printfarm.server.plist
for py in /Library/PrintFarm/python/bin/python3.*; do
  /usr/libexec/ApplicationFirewall/socketfilterfw --remove "$py" >/dev/null 2>&1 || true
done
rm -rf /Library/PrintFarm /Applications/PrintFarm.app
pkgutil --forget dk.printfarm.pkg >/dev/null 2>&1 || true
echo "PrintFarm is removed. Your data is still in /Library/Application Support/PrintFarm."
