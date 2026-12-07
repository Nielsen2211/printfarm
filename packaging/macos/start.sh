#!/bin/sh
# Started by launchd (/Library/LaunchDaemons/dk.printfarm.server.plist) when the Mac starts.
export SPOOLMILL_INSTALL=macos PYTHONUNBUFFERED=1
cd /Library/Spoolmill/printfarm || exit 1
exec /Library/Spoolmill/python/bin/python3 run.py --data "/Library/Application Support/Spoolmill" --port 80 --fallback-port 8080
