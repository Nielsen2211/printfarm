"""How this PrintFarm can be reached: addresses on the home network and Tailscale (for use outside the house).

Everything here is best effort and read-only: we only look at what is installed, we never change it.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import shutil
import socket


# Networks whose addresses other devices cannot use to reach PrintFarm (the printer network, app/printernet):
# left out of the addresses we show and publish as printfarm.local.
HIDDEN_NETWORKS: set[str] = set()


def _hidden(ip: str) -> bool:
    for n in HIDDEN_NETWORKS:
        try:
            if ipaddress.ip_address(ip) in ipaddress.ip_network(n, strict=False):
                return True
        except ValueError:
            pass
    return False


def lan_addresses() -> list[str]:
    """IPv4 addresses of this machine on the local network (no traffic is sent)."""
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # UDP connect only picks a route
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    out = []
    for ip in found:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.is_private and not a.is_loopback and not is_tailscale_ip(ip) and not _hidden(ip) and ip not in out:
            out.append(ip)
    return out


def is_tailscale_ip(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a in ipaddress.ip_network("100.64.0.0/10") or a in ipaddress.ip_network("fd7a:115c:a1e0::/48")


def parse_status(data: dict) -> dict:
    """The parts of `tailscale status --json` we show: running?, machine name and addresses."""
    me = data.get("Self") or {}
    dns = (me.get("DNSName") or "").rstrip(".")
    return {
        "running": data.get("BackendState") == "Running",
        "state": data.get("BackendState") or "",
        "name": dns,
        "host": me.get("HostName") or "",
        "ips": list(me.get("TailscaleIPs") or []),
        "login_url": data.get("AuthURL") or "",
    }


def parse_serve(data: dict, port: int) -> str:
    """The https:// address when `tailscale serve` already points at our port, else ""."""
    for hostport, cfg in (data.get("Web") or {}).items():
        for h in (cfg.get("Handlers") or {}).values():
            proxy = (h or {}).get("Proxy") or ""
            if proxy.rstrip("/").endswith(f":{port}"):
                host = hostport.split(":")[0]
                p = hostport.rsplit(":", 1)[-1]
                return f"https://{host}" + ("" if p == "443" else f":{p}")
    return ""


async def _run(*args: str, timeout: float = 3.0) -> tuple[int, str]:
    try:
        proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        return proc.returncode or 0, out.decode(errors="replace")
    except (OSError, asyncio.TimeoutError):
        return -1, ""


async def tailscale(port: int) -> dict:
    exe = shutil.which("tailscale")
    if not exe:
        return {"installed": False, "running": False}
    code, out = await _run(exe, "status", "--json")
    try:
        st = parse_status(json.loads(out)) if out.strip() else {"running": False}
    except ValueError:
        st = {"running": False}
    st["installed"] = True
    st["https_url"] = ""
    if st.get("running"):
        code, out = await _run(exe, "serve", "status", "--json")
        try:
            st["https_url"] = parse_serve(json.loads(out), port) if out.strip() else ""
        except ValueError:
            pass
    return st
