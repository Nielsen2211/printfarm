#!/bin/sh
# Spoolmill.app: opens Spoolmill in the browser (Spoolmill itself runs in the background).
PORT="$(cat "/Library/Application Support/Spoolmill/.port" 2>/dev/null || echo 80)"
if [ "$PORT" = 80 ]; then open "http://localhost/"; else open "http://localhost:$PORT/"; fi
