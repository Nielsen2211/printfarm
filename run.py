"""Start PrintFarm:  python run.py  (then open http://<this computer>:8080)

Forgot the password?  python run.py --reset-password   (turns login off; set a new one in the app)
"""
import argparse
import logging
import os
from pathlib import Path

import uvicorn

from app.main import create_app

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="PrintFarm server")
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = reachable from other devices on your network")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PRINTFARM_PORT", 8080)))
    ap.add_argument("--data", default=os.environ.get("PRINTFARM_DATA", "data"), help="folder for the database and uploads")
    ap.add_argument("--reset-password", action="store_true",
                    help="remove the login password and log every device out, then exit")
    a = ap.parse_args()
    if a.reset_password:
        from app.auth.service import AuthService
        from app.db import Database
        AuthService(Database(Path(a.data) / "printfarm.db")).reset()
        print("The password is removed and every device is logged out. Start PrintFarm and choose a new one under Settings → Access.")
        raise SystemExit(0)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = create_app(a.data)
    app.state.port = a.port
    # proxy_headers: trust X-Forwarded-* only from this machine (e.g. `tailscale serve`)
    uvicorn.run(app, host=a.host, port=a.port, log_level="info", proxy_headers=True, forwarded_allow_ips="127.0.0.1")
