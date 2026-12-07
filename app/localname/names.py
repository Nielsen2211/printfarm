"""Pure helpers for the local name: validation, candidates and the address to show."""
from __future__ import annotations

import re

DEFAULT_NAME = "spoolmill"
# Spoolmill was called PrintFarm before: installs from then also keep answering on this name
LEGACY_NAME = "printfarm"  # legacy-name
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def clean_name(raw: str) -> str:
    """'Spoolmill Værksted' -> 'spoolmill-vaerksted'. Empty if nothing usable is left."""
    s = (raw or "").strip().lower()
    if s.endswith(".local"):
        s = s[:-6]
    for a, b in (("æ", "ae"), ("ø", "oe"), ("å", "aa"), ("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9-]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s[:63].strip("-")


def valid_name(name: str) -> bool:
    return bool(_LABEL.match(name or ""))


def candidates(name: str, count: int = 9):
    """spoolmill, spoolmill-2, spoolmill-3 ... (a second Spoolmill on the same network gets the next free one)."""
    yield name
    for i in range(2, count + 2):
        yield f"{name[:60]}-{i}"


def url_for(host: str, port: int, scheme: str = "http") -> str:
    default = 443 if scheme == "https" else 80
    return f"{scheme}://{host}" + ("" if port == default else f":{port}")


def first_free_port(host: str, ports: list[int]) -> int:
    """The first port we may listen on (port 80 can be taken by another web server, or need rights we lack)."""
    import socket
    for p in ports:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((host if host not in ("", "::") else "0.0.0.0", p))
            return p
        except OSError:
            continue
    return ports[-1]
