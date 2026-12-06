"""Start PrintFarm:  python run.py  (then open http://<this computer>:8080)

Forgot the password?  python run.py --reset-password   (turns login off; set a new one in the app)
HTTPS stopped working?  python run.py --no-https     (turns HTTPS off and starts on plain http)
"""
import argparse
import asyncio
import contextlib
import logging
import os
import signal
from pathlib import Path

import uvicorn

from app.main import create_app


class _Server(uvicorn.Server):
    """A uvicorn server that leaves signal handling to us, so two servers (http + https) stop together."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield


async def serve_both(app, host: str, port: int, tls) -> None:
    common = dict(log_level="info", proxy_headers=True, forwarded_allow_ips="127.0.0.1")
    servers = [
        _Server(uvicorn.Config(app, host=host, port=port, **common)),
        # The second server shares the app; the app's startup/shutdown runs once, in the first.
        _Server(uvicorn.Config(app, host=host, port=tls.port, ssl_certfile=tls.cert_file, ssl_keyfile=tls.key_file,
                               lifespan="off", **common)),
    ]
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, lambda: [setattr(s, "should_exit", True) for s in servers])
    await asyncio.gather(*(s.serve() for s in servers))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="PrintFarm server")
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = reachable from other devices on your network")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PRINTFARM_PORT", 8080)))
    ap.add_argument("--data", default=os.environ.get("PRINTFARM_DATA", "data"), help="folder for the database and uploads")
    ap.add_argument("--reset-password", action="store_true",
                    help="remove the login password and log every device out, then exit")
    ap.add_argument("--no-https", action="store_true", help="turn HTTPS off (if a certificate stopped working)")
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
    if a.no_https:
        app.state.tls.prefs.update({"mode": "off"})
    tls = app.state.tls.server_config()
    if tls:
        app.state.tls.active = tls
        logging.getLogger("printfarm").info("HTTPS on port %s, http on %s", tls.port, a.port)
        asyncio.run(serve_both(app, a.host, a.port, tls))
    else:
        # proxy_headers: trust X-Forwarded-* only from this machine (e.g. `tailscale serve`)
        uvicorn.run(app, host=a.host, port=a.port, log_level="info", proxy_headers=True, forwarded_allow_ips="127.0.0.1")
