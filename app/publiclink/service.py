"""Public link service: one switch that makes Spoolmill reachable from anywhere, with login required.

Two ways, both without port forwarding and without anything to install for the people who open the link:

* **Tailscale Funnel** (recommended): a free, fixed https://spoolmill.<tailnet>.ts.net address. The owner logs in
  to Tailscale once with a link; the first time Tailscale may ask them to allow Funnel with a second link.
* **Cloudflare Tunnel**: with a domain on Cloudflare a fixed address like https://print.company.com (log in once with
  a link, or paste a tunnel token); without a domain a free quick link (*.trycloudflare.com) that changes every
  time the tunnel restarts.

The programs are installed into the data folder by Spoolmill itself and run as its child processes.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import shutil
import time
from pathlib import Path

import httpx

from ..auth.remote import parse_serve as remote_serve
from ..prefs import Prefs
from . import parse, tools
from .procs import Daemon, PidFile, Proc

log = logging.getLogger(__name__)

DEFAULTS = {
    "provider": "",          # "" | tailscale | cloudflare (what the owner switched on)
    "cf_mode": "quick",      # quick | domain | token
    "cf_hostname": "",       # print.company.com (domain, token)
    "cf_token": "",          # tunnel token (sealed)
    "cf_tunnel": "",         # id of the tunnel Spoolmill made (domain)
    "cf_routed": "",         # host name we already pointed at that tunnel
    "last_url": "",          # last public address, to notice a changed quick link
}
SECRET = ["cf_token"]
LOGIN_WAIT_S = 15 * 60
TS_HOSTNAME = "spoolmill"
TS_NO_URL_S = 45           # no login link from Tailscale after this long: it can't reach its servers
# Tailscale installed on the computer itself (apt, tailscale.com/install.sh): use it instead of a second copy
SYSTEM_SOCK = "/var/run/tailscale/tailscaled.sock"
# What each service needs to reach; checked first, so "no internet" is said plainly instead of a timeout later
CHECK_HOSTS = {"tailscale": "controlplane.tailscale.com", "cloudflare": "api.cloudflare.com",
               "tailscale-download": "pkgs.tailscale.com", "cloudflare-download": "github.com"}


async def reachable(host: str, port: int = 443, timeout: float = 8) -> bool:
    """Can this computer open a connection to host (DNS + TCP)? Tests replace this."""
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    w.close()
    return True


def _user() -> str:
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_name
    except (ImportError, KeyError):
        return "spoolmill"


class PublicLinkError(Exception):
    """A problem to show to the owner: an English text (translated by the caller with tr()) + parameters."""

    def __init__(self, text: str, **params):
        super().__init__(text)
        self.text, self.params = text, params


class PublicLink:
    def __init__(self, db, data_dir: Path, port_fn, auth_enabled, broadcast=None, emit=None, why_offline=None):
        self.db = db
        self.root = Path(data_dir) / ".publiclink"   # starts with "." so backups skip it
        self.bin_dir = self.root / "bin"
        self.ts_dir = self.root / "tailscale"
        self.cf_home = self.root / "cloudflare"
        self.quick_home = self.root / "cloudflare-quick"
        self.prefs = Prefs(db, "publiclink", DEFAULTS)
        self.port_fn, self.auth_enabled = port_fn, auth_enabled
        self._broadcast, self._emit = broadcast, emit
        self.pids = PidFile(self.root / "pids.json")
        self.tsd: Daemon | None = None
        self.cfd: Daemon | None = None
        self.helper: Proc | None = None
        self.flow: asyncio.Task | None = None
        self.why_offline = why_offline      # () -> English hint why the computer has no internet, or ""
        self.ts_sock = ""                   # the socket of the Tailscale we use (ours, or the computer's own)
        self._had_serve = False             # the computer's Tailscale already served Spoolmill privately
        self._reset_view()

    # ------------------------------------------------------------------ state shown to the browser
    def _reset_view(self):
        self.phase = "off"   # off | installing | starting | login | approve | on | error
        self.url = ""
        self.login_url = ""
        self.approve_url = ""
        self.error: tuple[str, dict] | None = None
        self.detail = ""
        self.progress = 0

    def _set(self, phase: str, **kw):
        self.phase = phase
        for k, v in kw.items():
            setattr(self, k, v)
        if phase != "error":
            self.error = None
        self._push()

    def _push(self):
        if self._broadcast:
            try:
                self._broadcast({"type": "publiclink.update"})
            except Exception:  # noqa: BLE001
                pass

    def view(self, tr=lambda s, **p: s.format(**p) if p else s) -> dict:
        p = self.prefs.all()
        return {
            "provider": p["provider"],
            "phase": self.phase,
            "url": self.url,
            "login_url": self.login_url,
            "approve_url": self.approve_url,
            "progress": self.progress,
            "error": tr(self.error[0], **self.error[1]) if self.error else "",
            "detail": self.detail,
            "cloudflare": {"mode": p["cf_mode"], "hostname": p["cf_hostname"], "has_token": bool(p["cf_token"]),
                           "logged_in": (self.cf_home / ".cloudflared" / "cert.pem").exists()},
            "tailscale": {"logged_in": (self.ts_dir / "tailscaled.state").exists() or self.ts_sock == SYSTEM_SOCK,
                          "system": self.ts_sock == SYSTEM_SOCK},
            "installed": {"tailscale": bool(tools.find(self.bin_dir, "tailscale") and tools.find(self.bin_dir, "tailscaled")),
                          "cloudflared": bool(tools.find(self.bin_dir, "cloudflared"))},
            "can_install": tools.can_install(),
            "login_required": True,
            "auth": bool(self.auth_enabled()),
            "port": self.port_fn(),
        }

    def hosts(self) -> set[str]:
        """Host names of the public address (the login guard accepts requests from these pages)."""
        h = parse.clean_hostname(self.url)
        return {h} if h and self.phase == "on" else set()

    # ------------------------------------------------------------------ switching
    async def boot(self):
        self.pids.kill_leftovers()
        provider = self.prefs.get("provider")
        if not provider:
            return
        if not self.auth_enabled():
            # e.g. after `run.py --reset-password`: never put Spoolmill on the internet without a login
            log.info("public link stays off: login is off")
            self.prefs.update({"provider": ""})
            return
        self._begin(provider)

    async def start(self, provider: str, **cf):
        if not self.auth_enabled():
            raise PublicLinkError("Turn on login first. Anyone with the link could otherwise control your printers.")
        if provider == "cloudflare":
            mode = cf.get("mode") or "quick"
            host = parse.clean_hostname(cf.get("hostname") or "")
            if mode in ("domain", "token") and cf.get("hostname") and not host:
                raise PublicLinkError("{host} is not a web address. Type it like print.company.com.", host=cf.get("hostname"))
            if mode == "domain" and not host:
                raise PublicLinkError("Type the address you want, e.g. print.company.com.")
            token = (cf.get("token") or "").strip()
            if mode == "token" and not token and not self.prefs.get("cf_token"):
                raise PublicLinkError("Paste the tunnel token from Cloudflare.")
            upd = {"cf_mode": mode}
            if mode in ("domain", "token"):
                if host != self.prefs.get("cf_hostname"):
                    upd["cf_routed"] = ""
                upd["cf_hostname"] = host
            if token:
                upd["cf_token"] = self.db.seal({"cf_token": token}, SECRET)["cf_token"]
            self.prefs.update(upd)
        elif provider != "tailscale":
            raise PublicLinkError("Unknown choice.")
        await self._halt()
        self.prefs.update({"provider": provider})
        self._begin(provider)
        return self.view()

    async def stop(self):
        """Take Spoolmill off the internet (the login stays as it is)."""
        self.prefs.update({"provider": ""})
        await self._halt(reset_funnel=True)
        self._reset_view()
        self._push()

    async def forget(self):
        """Stop and log out of both services here, so another account can be used."""
        await self.stop()
        for d in (self.ts_dir, self.cf_home, self.quick_home):
            shutil.rmtree(d, ignore_errors=True)
        self.prefs.update({"cf_tunnel": "", "cf_routed": "", "cf_token": "", "last_url": ""})
        self._push()

    async def close(self):
        await self._halt()

    async def check_login(self):
        """Called when login is turned off: the public link goes off with it."""
        if self.prefs.get("provider") and not self.auth_enabled():
            await self.stop()

    def _begin(self, provider: str):
        self._reset_view()
        self.flow = asyncio.create_task(self._run(provider))

    async def _run(self, provider: str):
        try:
            if provider == "tailscale":
                await self._tailscale()
            else:
                await self._cloudflare()
        except asyncio.CancelledError:
            raise
        except PublicLinkError as e:
            self._set("error", error=(e.text, e.params))
        except tools.InstallError as e:
            self._set("error", error=("Could not install the program: {why}", {"why": str(e)}))
        except Exception as e:  # noqa: BLE001 - shown to the owner, never crash the app
            log.exception("public link failed")
            self._set("error", error=("Something went wrong: {why}", {"why": str(e) or type(e).__name__}))

    async def _halt(self, reset_funnel: bool = False):
        if self.flow and not self.flow.done():
            self.flow.cancel()
            try:
                await self.flow
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        self.flow = None
        if self.helper:
            await self.helper.stop()
            self.helper = None
        if reset_funnel and self.tsd and self.tsd.running:
            await self._ts("funnel", "reset", timeout=10)
        elif reset_funnel and self.ts_sock == SYSTEM_SOCK:
            # the computer's own Tailscale: take off only our public address, and keep a private `tailscale serve`
            port = self.port_fn()
            await self._ts("funnel", "--bg", "--yes", "--https=443", f"http://127.0.0.1:{port}", "off", timeout=15)
            if self._had_serve:
                await self._ts("serve", "--bg", "--yes", f"http://127.0.0.1:{port}", timeout=15)
        self.ts_sock = ""
        for d in (self.tsd, self.cfd):
            if d:
                await d.stop()
        self.tsd = self.cfd = None

    # ------------------------------------------------------------------ installing
    async def _program(self, name: str) -> str:
        exe = tools.find(self.bin_dir, name)
        if exe:
            return exe
        if not tools.can_install():
            raise PublicLinkError("Spoolmill can install {name} by itself on Linux (e.g. a Raspberry Pi). Here, install it yourself first.", name=name)
        kind = "tailscale" if name in ("tailscale", "tailscaled") else "cloudflare"
        await self._need_internet(CHECK_HOSTS[f"{kind}-download"], name)
        self._set("installing", progress=0)

        def progress(p):
            if p != self.progress:
                self.progress = p
                self._push()
        try:
            if kind == "tailscale":
                await tools.install_tailscale(self.bin_dir, progress)
            else:
                await tools.install_cloudflared(self.bin_dir, progress)
        except httpx.HTTPError as e:
            self.detail = f"{type(e).__name__}: {e}"
            raise PublicLinkError("Could not download {name}. The connection to the internet broke off. Try again in a moment.", name=name)
        exe = tools.find(self.bin_dir, name)
        if not exe:
            raise PublicLinkError("Could not install the program: {why}", why=name)
        return exe

    async def _need_internet(self, host: str, name: str):
        if await reachable(host):
            return
        hint = ""
        if self.why_offline:
            try:
                hint = self.why_offline() or ""
            except Exception:  # noqa: BLE001 - only a hint
                hint = ""
        self.detail = f"No connection to {host}:443"
        if hint:
            raise PublicLinkError(hint)
        raise PublicLinkError("This computer has no internet right now ({host} can't be reached), so {name} can't start. Check its network cable or Wi-Fi, then press the button again.",
                              host=host, name=name.capitalize())

    async def _helper(self, name: str, args: list[str], env=None, on_line=None, timeout: float = 60) -> tuple[int | None, str]:
        """Run a short command (login, funnel, create) and wait for it."""
        self.helper = Proc(name, on_line, self.pids)
        await self.helper.start(args, env)
        code = await self.helper.wait(timeout)
        if code is None:
            await self.helper.stop()
        out = self.helper.output()
        self.helper = None
        return code, out

    # ------------------------------------------------------------------ Tailscale Funnel
    def _sock(self) -> str:
        return self.ts_sock or str(self.ts_dir / "tailscaled.sock")

    async def _system_tailscale(self) -> bool:
        """Tailscale already runs (and is logged in) on this computer: use it, so there is one Tailscale, not two."""
        if not Path(SYSTEM_SOCK).exists() or not tools.find(self.bin_dir, "tailscale"):
            return False
        self.ts_sock = SYSTEM_SOCK
        st = await self._ts_json("status")
        if st is not None and parse.ts_state(st)["state"] == "Running":
            return True
        self.ts_sock = ""
        return False

    async def _ts(self, *args: str, timeout: float = 15) -> tuple[int | None, str]:
        exe = tools.find(self.bin_dir, "tailscale")
        if not exe:
            return -1, ""
        p = Proc("tailscale-cli")
        try:
            await p.start([exe, f"--socket={self._sock()}", *args])
        except OSError as e:
            return -1, str(e)
        code = await p.wait(timeout)
        if code is None:
            await p.stop()
        return code, "\n".join(p.lines)

    async def _ts_json(self, *args: str) -> dict | None:
        code, out = await self._ts(*args, "--json")
        start = out.find("{")
        if code != 0 or start < 0:
            return None
        try:
            return json.loads(out[start:])
        except ValueError:
            return None

    async def _tailscale(self):
        self.ts_sock = ""
        await self._need_internet(CHECK_HOSTS["tailscale"], "tailscale")
        if await self._system_tailscale():
            log.info("public link: using the Tailscale that already runs on this computer")
        else:
            cli = await self._program("tailscale")
            daemon = await self._program("tailscaled")
            if not cli:
                return
            self.ts_dir.mkdir(parents=True, exist_ok=True)
            self._set("starting")
            args = [daemon, "--tun=userspace-networking", f"--statedir={self.ts_dir}", f"--socket={self._sock()}", "--port=0"]
            self.tsd = Daemon("tailscaled", args, env={"TS_LOGS_DIR": str(self.ts_dir)}, pids=self.pids)
            self.tsd.start()

            st = None
            for _ in range(60):  # the daemon needs a moment before it answers
                st = await self._ts_json("status")
                if st is not None:
                    break
                await asyncio.sleep(0.5)
            if st is None:
                self.detail = self.tsd.proc.output(20)
                raise PublicLinkError("Tailscale did not start. The details below say why.")

            if parse.ts_state(st)["state"] != "Running":
                await self._ts_login()
        self._set("starting")

        port = self.port_fn()
        fst = await self._ts_json("funnel", "status") or {}
        url = parse.funnel_url(fst, port)
        self._had_serve = self.ts_sock == SYSTEM_SOCK and not url and bool(remote_serve(fst, port))
        if not url:
            await self._ts_funnel(port)
            url = parse.funnel_url(await self._ts_json("funnel", "status") or {}, port)
        if not url:
            raise PublicLinkError("Tailscale did not give a public address.")
        self._went_on(url)
        await self._watch_tailscale(port)

    async def _ts_login(self):
        cli = tools.find(self.bin_dir, "tailscale")
        login = Proc("tailscale-up", self._ts_line, self.pids)
        self.helper = login
        await login.start([cli, f"--socket={self._sock()}", "up", f"--hostname={TS_HOSTNAME}"])
        started = time.monotonic()
        for _ in range(int(LOGIN_WAIT_S / 2)):
            st = await self._ts_json("status") or {}
            s = parse.ts_state(st)
            if s["state"] == "Running":
                break
            if s["login_url"] and s["login_url"] != self.login_url:
                self._set("login", login_url=s["login_url"])
            if not self.login_url and time.monotonic() - started > TS_NO_URL_S:
                # no login link and not connected: Tailscale can't reach its servers (no internet, blocked, wrong clock)
                await login.stop()
                self.helper = None
                self.detail = "\n".join(x for x in (login.output(8), self.tsd.proc.output(12) if self.tsd else "") if x)
                raise PublicLinkError("Tailscale could not reach its servers, so there is no login link. Check that this computer is online and its clock is right, then press the button again.")
            if not login.running and login.proc and login.proc.returncode not in (0, None) and not self.login_url:
                self.helper = None
                self.detail = login.output(12)
                raise PublicLinkError("Tailscale could not log in. The details below say why.")
            await asyncio.sleep(2)
        else:
            await login.stop()
            raise PublicLinkError("Nobody logged in to Tailscale in time. Press the button to try again.")
        await login.wait(10)
        await login.stop()
        self.helper = None
        self._set("starting", login_url="")

    def _ts_line(self, line: str):
        url = parse.first(parse.TS_LOGIN, line)
        if not url:
            return
        if self.phase in ("login", "starting") and "/a/" in url:
            self._set("login", login_url=url)
        elif "/a/" not in url:
            self._set("approve", approve_url=url)

    async def _ts_funnel(self, port: int):
        cli = tools.find(self.bin_dir, "tailscale")
        code, out = await self._helper("tailscale-funnel",
                                       [cli, f"--socket={self._sock()}", "funnel", "--bg", "--yes", f"http://127.0.0.1:{port}"],
                                       on_line=self._ts_line, timeout=LOGIN_WAIT_S)
        self.approve_url = ""
        if code is None:
            raise PublicLinkError("Funnel was not allowed in time. Press the button to try again.")
        if code != 0:
            self.detail = out
            low = out.lower()
            if "access denied" in low or "permission denied" in low:
                raise PublicLinkError("The Tailscale on this computer does not let Spoolmill open a public address. Run this once, then press the button again: {cmd}",
                                      cmd=f"sudo tailscale set --operator={_user()}")
            if "funnel" in low and ("not enabled" in low or "nodeattr" in low or "policy" in low):
                raise PublicLinkError("Funnel is not allowed on your Tailscale account. Open the Tailscale admin page, Access controls, and allow Funnel.")
            raise PublicLinkError("Tailscale could not open the public address.")

    async def _watch_tailscale(self, port: int):
        """Funnel stays configured inside tailscaled; we only notice when it disappears (e.g. logged out)."""
        misses = 0
        while True:
            await asyncio.sleep(30)
            st = await self._ts_json("funnel", "status")
            url = parse.funnel_url(st or {}, port)
            if url:
                misses = 0
                if self.phase != "on" or url != self.url:
                    self._went_on(url)
                continue
            misses += 1
            if misses >= 3 and self.phase == "on":
                self._set("starting")
                s = parse.ts_state(await self._ts_json("status") or {})
                if s["state"] and s["state"] != "Running":
                    if self.ts_sock == SYSTEM_SOCK:   # never log the computer's own Tailscale in or rename it
                        raise PublicLinkError("Tailscale on this computer is not connected. Run {cmd} on it, then press the button again.",
                                              cmd="sudo tailscale up")
                    await self._ts_login()
                await self._ts_funnel(port)

    # ------------------------------------------------------------------ Cloudflare Tunnel
    def _cf_env(self, home: Path) -> dict:
        home.mkdir(parents=True, exist_ok=True)
        return {"HOME": str(home), "NO_AUTOUPDATE": "true"}

    async def _cloudflare(self):
        await self._need_internet(CHECK_HOSTS["cloudflare"], "cloudflare")
        exe = await self._program("cloudflared")
        mode = self.prefs.get("cf_mode")
        port = self.port_fn()
        origin = f"http://127.0.0.1:{port}"
        self._set("starting")
        if mode == "quick":
            self.cfd = Daemon("cloudflared", [exe, "tunnel", "--no-autoupdate", "--url", origin],
                              env=self._cf_env(self.quick_home), on_line=self._cf_quick_line,
                              on_exit=self._cf_exit, pids=self.pids)
        elif mode == "token":
            token = self.db.unseal({"cf_token": self.prefs.get("cf_token")}, SECRET)["cf_token"]
            if not token:
                raise PublicLinkError("Paste the tunnel token from Cloudflare.")
            self.cfd = Daemon("cloudflared", [exe, "tunnel", "--no-autoupdate", "run"],
                              env={**self._cf_env(self.cf_home), "TUNNEL_TOKEN": token},
                              on_line=self._cf_named_line, on_exit=self._cf_exit, pids=self.pids)
        else:
            cfg = await self._cf_domain_setup(exe, origin)
            self.cfd = Daemon("cloudflared", [exe, "tunnel", "--no-autoupdate", "--config", str(cfg), "run"],
                              env=self._cf_env(self.cf_home), on_line=self._cf_named_line,
                              on_exit=self._cf_exit, pids=self.pids)
        self.cfd.start()
        for _ in range(90):  # give it time to connect; afterwards the output lines keep the state up to date
            if self.phase in ("on", "error"):
                break
            await asyncio.sleep(1)
        else:
            self.detail = self.cfd.proc.output()
            raise PublicLinkError("Cloudflare did not connect. Check that this computer is online.")
        await asyncio.Event().wait()  # keep the flow alive while the tunnel runs (cancelled by stop)

    def _cf_quick_line(self, line: str):
        url = parse.first(parse.TRYCF, line)
        if url:
            self._went_on(url)

    def _cf_named_line(self, line: str):
        if parse.CF_CONNECTED.search(line) and self.phase != "on":
            host = self.prefs.get("cf_hostname")
            self._went_on(f"https://{host}" if host else "")
        low = line.lower()
        if "unauthorized" in low or "invalid token" in low or "tunnel credentials" in low and "error" in low:
            self.detail = line
            self._set("error", error=("Cloudflare did not accept the tunnel. Check the token or log in again.", {}))

    def _cf_exit(self, code):
        if self.phase == "on":
            self._set("starting", url="")  # quick links get a new address when cloudflared starts again

    async def _cf_domain_setup(self, exe: str, origin: str) -> Path:
        env = self._cf_env(self.cf_home)
        cdir = self.cf_home / ".cloudflared"
        cert = cdir / "cert.pem"
        if not cert.exists():
            def on_line(line):
                url = parse.first(parse.CF_LOGIN, line)
                if url:
                    self._set("login", login_url=url)
            code, out = await self._helper("cloudflared-login", [exe, "tunnel", "login"], env=env,
                                           on_line=on_line, timeout=LOGIN_WAIT_S)
            self.login_url = ""
            if not cert.exists():
                self.detail = out
                raise PublicLinkError("Nobody logged in to Cloudflare in time. Press the button to try again.")
            self._set("starting")
        tunnel = self.prefs.get("cf_tunnel")
        if not tunnel or not (cdir / f"{tunnel}.json").exists():
            name = f"spoolmill-{secrets.token_hex(3)}"
            code, out = await self._helper("cloudflared-create", [exe, "tunnel", "create", name], env=env)
            tunnel = parse.first(parse.UUID, out)
            if code != 0 or not tunnel:
                self.detail = out
                raise PublicLinkError("Cloudflare could not make the tunnel.")
            self.prefs.update({"cf_tunnel": tunnel, "cf_routed": ""})
        host = self.prefs.get("cf_hostname")
        if self.prefs.get("cf_routed") != host:
            code, out = await self._helper("cloudflared-route",
                                           [exe, "tunnel", "route", "dns", "--overwrite-dns", tunnel, host], env=env)
            if code != 0:
                self.detail = out
                raise PublicLinkError("Cloudflare could not use {host}. It must be on the domain you chose when you logged in.", host=host)
            self.prefs.update({"cf_routed": host})
        cfg = self.cf_home / "config.yml"
        cfg.write_text(
            f"tunnel: {tunnel}\n"
            f"credentials-file: {cdir / (tunnel + '.json')}\n"
            "ingress:\n"
            f"  - hostname: {host}\n"
            f"    service: {origin}\n"
            "  - service: http_status:404\n")
        return cfg

    # ------------------------------------------------------------------ on
    def _went_on(self, url: str):
        old = self.prefs.get("last_url")
        self._set("on", url=url, login_url="", approve_url="", progress=0, detail="")
        if url and url != old:
            self.prefs.update({"last_url": url})
            if old and self._emit:
                try:
                    self._emit("public_link_changed", 0, {"url": url, "old": old})
                except Exception:  # noqa: BLE001
                    pass
