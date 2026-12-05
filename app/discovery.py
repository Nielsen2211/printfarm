"""Find printers on the local network so the user doesn't have to type IP addresses.

* Bambu Lab printers announce themselves with SSDP NOTIFY messages on UDP 2021.
* Klipper/Moonraker answers ``GET /server/info`` on port 7125.
* OctoPrint serves a page mentioning "OctoPrint" on port 80.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket

import httpx

log = logging.getLogger(__name__)

# Bambu "DevModel" codes seen in SSDP announcements.
BAMBU_MODELS = {
    "3DPrinter-X1-Carbon": "X1C", "BL-P001": "X1C", "BL-P002": "X1", "3DPrinter-X1": "X1", "C13": "X1E",
    "C11": "P1P", "C12": "P1S", "N1": "A1 mini", "N2S": "A1", "O1D": "H2D",
}


def local_ipv4() -> str | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent; just picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def parse_ssdp(data: bytes, addr: str) -> dict | None:
    text = data.decode("utf-8", "replace")
    if "bambu" not in text.lower():
        return None
    headers = {}
    for line in text.split("\r\n")[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    model_code = headers.get("devmodel.bambu.com", "")
    return {
        "kind": "bambu",
        "host": headers.get("location", addr).replace("http://", "").split("/")[0] or addr,
        "serial": headers.get("usn", ""),
        "name": headers.get("devname.bambu.com", ""),
        "model": BAMBU_MODELS.get(model_code, model_code),
    }


async def find_bambu(seconds: float) -> list[dict]:
    found: dict[str, dict] = {}

    class Proto(asyncio.DatagramProtocol):
        def datagram_received(self, data, addr):
            item = parse_ssdp(data, addr[0])
            if item and item["serial"]:
                found[item["serial"]] = item

    loop = asyncio.get_running_loop()
    transports = []
    for port in (2021, 1990):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            sock.bind(("", port))
            tr, _ = await loop.create_datagram_endpoint(Proto, sock=sock)
            transports.append(tr)
        except OSError as e:
            log.info("cannot listen on UDP %s: %s", port, e)
    await asyncio.sleep(seconds)
    for tr in transports:
        tr.close()
    return list(found.values())


async def _moonraker(client: httpx.AsyncClient, ip: str) -> dict | None:
    try:
        r = await client.get(f"http://{ip}:7125/server/info")
        if r.status_code in (200, 401, 403) and ("klippy" in r.text or r.status_code != 200):
            return {"kind": "moonraker", "host": ip, "name": "", "model": "Klipper"}
    except httpx.HTTPError:
        pass
    return None


async def _octoprint(client: httpx.AsyncClient, ip: str) -> dict | None:
    try:
        r = await client.get(f"http://{ip}/")
        if "octoprint" in r.text.lower():
            return {"kind": "octoprint", "host": ip, "name": "", "model": "OctoPrint"}
    except httpx.HTTPError:
        pass
    return None


async def _probe(client: httpx.AsyncClient, ip: str) -> dict | None:
    a, b = await asyncio.gather(_moonraker(client, ip), _octoprint(client, ip))
    return a or b


async def scan_http(timeout: float = 0.8) -> list[dict]:
    ip = local_ipv4()
    if not ip:
        return []
    addr = ipaddress.ip_address(ip)
    if not addr.is_private:
        return []
    net = ipaddress.ip_network(f"{ip}/24", strict=False)
    sem = asyncio.Semaphore(128)
    limits = httpx.Limits(max_connections=256, max_keepalive_connections=0)
    async with httpx.AsyncClient(timeout=timeout, limits=limits, trust_env=False) as client:
        async def one(h):
            async with sem:
                return await _probe(client, str(h))
        results = await asyncio.gather(*(one(h) for h in net.hosts() if str(h) != ip))
    return [r for r in results if r]


async def discover(seconds: float = 4.0) -> list[dict]:
    async def capped():
        try:
            return await asyncio.wait_for(scan_http(), seconds + 1)
        except asyncio.TimeoutError:
            return []
    bambu, http = await asyncio.gather(find_bambu(seconds), capped())
    return bambu + http
