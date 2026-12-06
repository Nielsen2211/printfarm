"""Pure helpers: read addresses and states out of tailscale/cloudflared output."""
from __future__ import annotations

import re

TS_LOGIN = re.compile(r"https://login\.tailscale\.com/[^\s\"']+")
CF_LOGIN = re.compile(r"https://dash\.cloudflare\.com/argotunnel[^\s\"']*")
TRYCF = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
CF_CONNECTED = re.compile(r"Registered tunnel connection|Connection [0-9a-f-]+ registered", re.I)
HOSTNAME = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def first(pattern: re.Pattern, text: str) -> str:
    m = pattern.search(text or "")
    return m.group(0).rstrip(".,)") if m else ""


def clean_hostname(text: str) -> str:
    """'https://Print.Firma.dk/' -> 'print.firma.dk'; '' when it is not a usable host name."""
    h = (text or "").strip().lower()
    h = re.sub(r"^[a-z]+://", "", h).split("/")[0].split(":")[0].strip(".")
    return h if HOSTNAME.match(h) else ""


def arch(machine: str, system: str = "linux") -> str | None:
    """Download name of this CPU for tailscale and cloudflared, or None when we can't install there."""
    if system.lower() != "linux":
        return None
    m = machine.lower()
    if m in ("x86_64", "amd64"):
        return "amd64"
    if m in ("aarch64", "arm64", "armv8l", "armv8"):
        return "arm64"
    if m.startswith("armv") or m in ("arm", "armhf"):
        return "arm"
    if m in ("i386", "i686", "x86", "386"):
        return "386"
    return None


def ts_state(status: dict) -> dict:
    """The parts of `tailscale status --json` we need."""
    me = status.get("Self") or {}
    return {
        "state": status.get("BackendState") or "",
        "name": (me.get("DNSName") or "").rstrip("."),
        "login_url": status.get("AuthURL") or "",
        "tailnet": ((status.get("CurrentTailnet") or {}).get("Name") or ""),
    }


def funnel_url(status: dict, port: int) -> str:
    """https:// address when `tailscale funnel status --json` shows a public funnel to our port, else ""."""
    allowed = {k for k, v in (status.get("AllowFunnel") or {}).items() if v}
    for hostport, cfg in (status.get("Web") or {}).items():
        if hostport not in allowed:
            continue
        for h in (cfg.get("Handlers") or {}).values():
            proxy = ((h or {}).get("Proxy") or "").rstrip("/")
            if proxy.endswith(f":{port}"):
                host, _, p = hostport.rpartition(":")
                return f"https://{host}" + ("" if p == "443" else f":{p}")
    return ""
