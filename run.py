"""Start PrintFarm:  python run.py  (then open http://<this computer>:8080)"""
import argparse
import logging
import os

import uvicorn

from app.main import create_app

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="PrintFarm server")
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = reachable from other devices on your network")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PRINTFARM_PORT", 8080)))
    ap.add_argument("--data", default=os.environ.get("PRINTFARM_DATA", "data"), help="folder for the database and uploads")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(create_app(a.data), host=a.host, port=a.port, log_level="info")
