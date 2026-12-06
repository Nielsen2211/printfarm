#!/bin/sh
# Started by launchd (/Library/LaunchDaemons/dk.printfarm.server.plist) when the Mac starts.
export PRINTFARM_INSTALL=macos PYTHONUNBUFFERED=1
cd /Library/PrintFarm/printfarm || exit 1
exec /Library/PrintFarm/python/bin/python3 run.py --data "/Library/Application Support/PrintFarm" --port 80 --fallback-port 8080
