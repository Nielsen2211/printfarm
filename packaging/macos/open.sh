#!/bin/sh
# PrintFarm.app: opens PrintFarm in the browser (PrintFarm itself runs in the background).
PORT="$(cat "/Library/Application Support/PrintFarm/.port" 2>/dev/null || echo 80)"
if [ "$PORT" = 80 ]; then open "http://localhost/"; else open "http://localhost:$PORT/"; fi
