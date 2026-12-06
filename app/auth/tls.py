"""HTTPS for PrintFarm itself: a certificate PrintFarm makes (self-signed) or your own certificate files.

With HTTPS on, run.py serves the app twice: https on ``https.port`` (default 8443) and plain http on the
normal port, where browsers from other devices are sent on to https (``HttpsRedirect``). Requests from this
computer itself stay on http, so ``tailscale serve`` and the Docker health check keep working.

Changing the setting restarts PrintFarm. If the certificate cannot be loaded at start, PrintFarm logs why
and starts on plain http instead of not starting at all. ``python run.py --no-https`` turns it off.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import socket
import ssl
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..i18n import tr
from ..prefs import Prefs
from . import remote

log = logging.getLogger(__name__)
DEFAULTS = {"mode": "off", "port": 8443, "cert_file": "", "key_file": "", "redirect": True}
MODES = ("off", "self-signed", "files")
TLS_DIR = ".tls"  # starts with "." so backups skip the private key; a self-signed one is simply made again


@dataclass
class ServerTls:
    port: int
    cert_file: str
    key_file: str


class TlsError(Exception):
    """Shown to the user as-is."""


def cert_info(path: str | Path) -> dict | None:
    """Subject, issuer, expiry and host names of a PEM certificate (None if it cannot be read)."""
    try:
        d = ssl._ssl._test_decode_cert(str(path))  # noqa: SLF001 - stdlib, no extra dependency
    except Exception:  # noqa: BLE001
        return None

    def name(x):
        return ", ".join(v for rdn in x for k, v in rdn if k in ("commonName", "organizationName"))
    expires = ssl.cert_time_to_seconds(d["notAfter"]) if d.get("notAfter") else None
    return {"subject": name(d.get("subject", ())), "issuer": name(d.get("issuer", ())),
            "self_signed": d.get("subject") == d.get("issuer"),
            "expires_at": expires, "days_left": int((expires - time.time()) // 86400) if expires else None,
            "hosts": [v for k, v in d.get("subjectAltName", ()) if k in ("DNS", "IP Address")]}


def check_pair(cert_file: str, key_file: str) -> dict:
    """Load the certificate and key like the server will; raises TlsError with a plain reason."""
    for f in (cert_file, key_file):
        if not f or not Path(f).is_file():
            raise TlsError(tr("The file {path} does not exist on the PrintFarm computer.", path=f or "?"))
        if not os.access(f, os.R_OK):
            raise TlsError(tr("PrintFarm is not allowed to read {path}.", path=f))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        ctx.load_cert_chain(cert_file, key_file)
    except ssl.SSLError:
        raise TlsError(tr("The certificate and the key don't belong together, or one of them is not a PEM file."))
    info = cert_info(cert_file) or {}
    if info.get("days_left") is not None and info["days_left"] < 0:
        raise TlsError(tr("The certificate has expired. Get a new one."))
    return info


def port_free(port: int, host: str = "0.0.0.0") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError:
            return False
    return True


class Tls:
    def __init__(self, db, data_dir: Path):
        self.prefs = Prefs(db, "https", DEFAULTS)
        self.dir = Path(data_dir) / TLS_DIR
        self.active: ServerTls | None = None  # set by run.py when https is really being served
        self.problem: str | None = None       # why https is on but not served

    # ---- self-signed ---------------------------------------------------
    @property
    def self_cert(self) -> Path:
        return self.dir / "printfarm.crt"

    @property
    def self_key(self) -> Path:
        return self.dir / "printfarm.key"

    @staticmethod
    def hosts() -> list[str]:
        name = socket.gethostname()
        hosts = [name, f"{name}.local", "localhost", "127.0.0.1", *remote.lan_addresses()]
        return list(dict.fromkeys(h for h in hosts if h))

    def make_self_signed(self) -> dict:
        """Make a certificate for this computer's names and addresses, valid 10 years."""
        openssl = shutil.which("openssl")
        if not openssl:
            raise TlsError(tr("To make a certificate PrintFarm needs the openssl program. Install it with: sudo apt install openssl"))
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        san = ",".join(("IP:" if h.replace(".", "").isdigit() or ":" in h else "DNS:") + h for h in self.hosts())
        tmp_key, tmp_crt = self.dir / "new.key", self.dir / "new.crt"
        cmd = [openssl, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
               "-keyout", str(tmp_key), "-out", str(tmp_crt), "-days", "3650", "-sha256",
               "-subj", f"/CN={socket.gethostname()}/O=PrintFarm", "-addext", f"subjectAltName={san}",
               "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "extendedKeyUsage=serverAuth"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise TlsError(tr("Could not make the certificate: {error}", error=e))
        if r.returncode != 0:
            log.warning("openssl failed: %s", r.stderr)
            raise TlsError(tr("Could not make the certificate: {error}", error=(r.stderr.strip().splitlines() or ["?"])[-1]))
        os.chmod(tmp_key, 0o600)
        tmp_key.replace(self.self_key)
        tmp_crt.replace(self.self_cert)
        return cert_info(self.self_cert) or {}

    # ---- what the server should use --------------------------------------
    def files(self, p: dict | None = None) -> tuple[str, str]:
        p = p or self.prefs.all()
        if p["mode"] == "self-signed":
            return str(self.self_cert), str(self.self_key)
        return p["cert_file"], p["key_file"]

    def server_config(self) -> ServerTls | None:
        """Called by run.py before starting. None = plain http only (off, or a problem that is logged)."""
        p = self.prefs.all()
        self.problem = None
        if p["mode"] not in ("self-signed", "files"):
            return None
        try:
            if p["mode"] == "self-signed" and not (self.self_cert.is_file() and self.self_key.is_file()):
                self.make_self_signed()  # e.g. after a restore on a new computer
            cert, key = self.files(p)
            check_pair(cert, key)
            if not port_free(int(p["port"])):
                raise TlsError(tr("Port {port} is already used by another program.", port=p["port"]))
        except TlsError as e:
            self.problem = str(e)
            log.error("HTTPS is on but cannot start, using plain http: %s", e)
            return None
        return ServerTls(int(p["port"]), cert, key)

    def status(self, request: Request | None = None) -> dict:
        p = self.prefs.all()
        cert = None
        if p["mode"] != "off":
            c, _ = self.files(p)
            cert = cert_info(c) if c and Path(c).is_file() else None
        return {**p, "active": self.active is not None, "active_port": self.active.port if self.active else None,
                "problem": self.problem, "cert": cert, "openssl": bool(shutil.which("openssl")),
                "hosts": self.hosts()}


class HttpsRedirect:
    """ASGI middleware: when https is served, send plain-http browsers from other devices to it."""

    def __init__(self, app, tls: Tls):
        self.app, self.tls = app, tls

    async def __call__(self, scope, receive, send):
        t = self.tls
        if (scope["type"] != "http" or scope.get("scheme") != "http" or t.active is None
                or not t.prefs.get("redirect")):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        ip = (scope.get("client") or ("", 0))[0]
        if ip in ("127.0.0.1", "::1") or headers.get("x-forwarded-proto"):
            return await self.app(scope, receive, send)  # this computer, or a proxy that already did https
        host = headers.get("host", "")
        host = host if host.endswith("]") else host.rsplit(":", 1)[0]
        port = t.active.port
        url = f"https://{host}{'' if port == 443 else f':{port}'}{scope.get('raw_path', b'').decode('latin-1') or scope['path']}"
        if scope.get("query_string"):
            url += "?" + scope["query_string"].decode("latin-1")
        await send({"type": "http.response.start", "status": 307,
                    "headers": [(b"location", url.encode("latin-1")), (b"content-length", b"0")]})
        await send({"type": "http.response.body", "body": b""})


class HttpsIn(BaseModel):
    mode: str
    port: int = Field(8443, ge=1, le=65535)
    cert_file: str = Field("", max_length=500)
    key_file: str = Field("", max_length=500)
    redirect: bool = True
    renew: bool = False  # make a new self-signed certificate (e.g. after the computer got a new address)


def create_router(app, tls: Tls) -> APIRouter:
    r = APIRouter(prefix="/api/https")

    @r.get("")
    def get_status(request: Request):
        return tls.status(request)

    @r.put("")
    async def put(body: HttpsIn, request: Request):
        """Save and restart. The browser then moves to the new address itself."""
        if body.mode not in MODES:
            raise HTTPException(400, tr("Unknown choice"))
        current_port = request.url.port or 8080
        port = body.port
        if body.mode != "off" and port == current_port and request.url.scheme == "http":
            raise HTTPException(400, tr("Pick another port than {port}, which PrintFarm already uses for http.", port=port))
        try:
            if body.mode == "self-signed" and (body.renew or not tls.self_cert.is_file()):
                await asyncio.to_thread(tls.make_self_signed)
            if body.mode == "files":
                check_pair(body.cert_file.strip(), body.key_file.strip())
            elif body.mode == "self-signed":
                check_pair(str(tls.self_cert), str(tls.self_key))
            serving_here = tls.active and tls.active.port == port
            if body.mode != "off" and not serving_here and not port_free(port):
                raise TlsError(tr("Port {port} is already used by another program.", port=port))
        except TlsError as e:
            raise HTTPException(400, str(e))
        tls.prefs.update({"mode": body.mode, "port": port, "cert_file": body.cert_file.strip(),
                          "key_file": body.key_file.strip(), "redirect": body.redirect})
        system = getattr(app.state, "system", None)
        if system is not None:
            system.push(restarting=True, reason="https")
            system.schedule_restart()
        host = (request.url.hostname or "localhost")
        host = f"[{host}]" if ":" in host else host
        http_port = getattr(app.state, "port", None) or request.url.port or 8080
        url = f"https://{host}:{port}/#/access" if body.mode != "off" else f"http://{host}:{http_port}/#/access"
        return tls.status(request) | {"restarting": system is not None, "url": url}

    return r
