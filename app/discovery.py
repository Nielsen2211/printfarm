"""Find printers on the local network so the user doesn't have to type IP addresses.

* Bambu Lab printers announce themselves with SSDP NOTIFY messages on UDP 2021.
* Klipper/Moonraker answers ``GET /server/info`` on port 7125.
* OctoPrint serves a page mentioning "OctoPrint" on port 80.
* Elegoo answers UDP broadcasts on port 3000 (SDCP) or 52700 (Centauri Carbon 2).
* Anycubic printers in LAN Mode answer ``GET /info`` on port 18910.
* Stock Creality printers (K1, K2, Hi, Ender-3 V3) push JSON on a WebSocket on port 9999.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from typing import Callable

import httpx

log = logging.getLogger(__name__)

# Bambu "DevModel" codes seen in SSDP announcements.
BAMBU_MODELS = {
    "3DPrinter-X1-Carbon": "X1C", "BL-P001": "X1C", "BL-P002": "X1", "3DPrinter-X1": "X1", "C13": "X1E",
    "C11": "P1P", "C12": "P1S", "N1": "A1 mini", "N2S": "A1", "O1D": "H2D",
}


# Extra networks to search besides the one of the default route, e.g. the printer network on a Raspberry Pi
# (app/printernet). Name -> callable returning network strings like "10.42.0.0/24".
EXTRA_NETWORKS: dict[str, Callable[[], list[str]]] = {}


def extra_networks() -> list[ipaddress.IPv4Network]:
    out = []
    for fn in list(EXTRA_NETWORKS.values()):
        try:
            for n in fn() or []:
                net = ipaddress.ip_network(n, strict=False)
                if net.version == 4 and net.num_addresses <= 1024 and net not in out:
                    out.append(net)
        except Exception:  # noqa: BLE001 - a broken provider must not stop the scan
            pass
    return out


SKIP_IFACES = ("lo", "docker", "br-", "veth", "virbr", "tailscale", "tun", "tap", "wg", "zt", "cni", "flannel", "lxc")


def parse_ip_addr(data: list) -> list[tuple[str, ipaddress.IPv4Network]]:
    """`ip -4 -j addr` -> [(own IP, network to search)] for real interfaces on private networks.

    Big networks are cut down to the /24 around our own address, so a scan stays a few hundred addresses."""
    out = []
    for dev in data or []:
        name = dev.get("ifname") or ""
        if name.startswith(SKIP_IFACES) or "UP" not in (dev.get("flags") or []):
            continue
        for a in dev.get("addr_info") or []:
            if a.get("family") != "inet":
                continue
            try:
                ip = ipaddress.ip_address(a.get("local", ""))
                plen = int(a.get("prefixlen") or 24)
                net = ipaddress.ip_network(f"{ip}/{24 if plen < 22 else plen}", strict=False)
            except ValueError:
                continue
            if ip.is_private and not ip.is_loopback and not ip.is_link_local and ip not in ipaddress.ip_network("100.64.0.0/10"):
                out.append((str(ip), net))
    return out


def interface_networks() -> list[tuple[str, ipaddress.IPv4Network]]:
    """Every network this computer is on (Linux), e.g. Wi-Fi to the office and a cable to the printers' own router."""
    import json
    import shutil
    import subprocess
    exe = shutil.which("ip")
    if not exe:
        return []
    try:
        out = subprocess.run([exe, "-4", "-j", "addr"], capture_output=True, text=True, timeout=3).stdout
        return parse_ip_addr(json.loads(out or "[]"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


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


# Ports, as module constants so tests can point them at fake printers.
MOONRAKER_PORT = 7125
WEB_PORT = 80
BAMBU_PORT = 8883


async def _moonraker(client: httpx.AsyncClient, ip: str) -> dict | None:
    try:
        r = await client.get(f"http://{ip}:{MOONRAKER_PORT}/server/info")
    except httpx.HTTPError:
        return None
    if r.status_code in (401, 403) or (r.status_code == 200 and "klippy" in r.text):
        name = ""
        try:
            info = (await client.get(f"http://{ip}:{MOONRAKER_PORT}/printer/info")).json()["result"]
            name = info.get("hostname") or ""
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        return {"kind": "moonraker", "host": ip, "name": name, "model": "Klipper"}
    return None


async def _port80(client: httpx.AsyncClient, ip: str) -> dict | None:
    """OctoPrint or PrusaLink answer on the normal web port."""
    try:
        r = await client.get(f"http://{ip}:{WEB_PORT}/")
    except httpx.HTTPError:
        return None
    text = r.text.lower()
    server = r.headers.get("server", "").lower()
    if "prusalink" in text or "prusa" in server or "prusa link" in text:
        return {"kind": "prusalink", "host": ip, "name": "", "model": "Prusa"}
    if "octoprint" in text:
        return {"kind": "octoprint", "host": ip, "name": "", "model": "OctoPrint"}
    try:
        v = await client.get(f"http://{ip}:{WEB_PORT}/api/version")
        realm = v.headers.get("www-authenticate", "").lower()
        if v.status_code == 401 and ("printer api" in realm or "prusa" in realm):
            return {"kind": "prusalink", "host": ip, "name": "", "model": "Prusa"}
        if v.status_code == 200 and "prusa" in v.text.lower():
            return {"kind": "prusalink", "host": ip, "name": v.json().get("hostname", ""), "model": "Prusa"}
    except (httpx.HTTPError, ValueError):
        pass
    return None


def cert_common_name(der: bytes) -> str | None:
    """Return the subject CN from a DER certificate (the last CN in it). Tiny parser, no dependencies."""
    oid = b"\x06\x03\x55\x04\x03"
    i, found = 0, None
    while (i := der.find(oid, i)) != -1:
        j = i + len(oid)
        if j + 2 <= len(der):
            length = der[j + 1]
            if length < 0x80:
                found = der[j + 2:j + 2 + length].decode("utf-8", "replace")
        i = j
    return found


async def _bambu(ip: str, timeout: float = 1.5) -> dict | None:
    """A Bambu printer has an MQTT/TLS port 8883 whose certificate is named after its serial number."""
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, BAMBU_PORT, ssl=ctx), timeout)
    except (OSError, asyncio.TimeoutError, ssl.SSLError):
        return None
    try:
        der = writer.get_extra_info("ssl_object").getpeercert(binary_form=True) or b""
    finally:
        writer.close()
    cn = cert_common_name(der) or ""
    issuer_ok = b"BBL" in der or b"Bambu" in der
    if not issuer_ok and not cn:
        return None
    return {"kind": "bambu", "host": ip, "serial": cn if issuer_ok else "", "name": "", "model": ""}


CREALITY_PORT = 9999


async def _creality(ip: str) -> dict | None:
    from .adapters.creality import identify_creality
    try:  # cheap port check first: a WebSocket handshake to every address would be slow
        _, w = await asyncio.wait_for(asyncio.open_connection(ip, CREALITY_PORT), 0.8)
        w.close()
    except (OSError, asyncio.TimeoutError):
        return None
    return await identify_creality(ip)


async def _anycubic(client: httpx.AsyncClient, ip: str) -> dict | None:
    from .adapters.anycubic import identify_anycubic
    return await identify_anycubic(ip, client)


async def _probe(client: httpx.AsyncClient, ip: str) -> dict | None:
    # Anycubic also serves an OctoPrint look-alike on port 80, so it goes before the web-port check
    any_, a, b, c = await asyncio.gather(_anycubic(client, ip), _moonraker(client, ip), _port80(client, ip), _creality(ip))
    return any_ or a or c or b


async def identify(host: str) -> dict | None:
    """Work out what kind of printer answers at host (an IP or name typed by the user)."""
    host = host.strip().replace("http://", "").replace("https://", "").strip("/")
    if not host:
        return None
    ip = host.split(":")[0]
    from .adapters.creality import identify_creality
    from .adapters.elegoo import identify_elegoo
    async with httpx.AsyncClient(timeout=2.5, trust_env=False) as client:
        bambu, moon, web, elegoo, anyc, creal = await asyncio.gather(
            _bambu(ip), _moonraker(client, ip), _port80(client, ip), identify_elegoo(ip), _anycubic(client, ip),
            identify_creality(ip))
    found = bambu or elegoo or anyc or creal or web or moon
    if found:
        found["host"] = host if found["kind"] != "bambu" else ip
    return found


def scan_networks() -> tuple[set[str], list[ipaddress.IPv4Network]]:
    """Our own addresses, and the networks to search: the default route's, every other network we are on, extras."""
    ip = local_ipv4()
    own, nets = set(), []
    if ip and ipaddress.ip_address(ip).is_private:
        own.add(ip)
        nets.append(ipaddress.ip_network(f"{ip}/24", strict=False))
    for a, n in interface_networks():
        own.add(a)
        if not any(n.overlaps(x) for x in nets):
            nets.append(n)
    for n in extra_networks():
        if not any(n.overlaps(x) for x in nets):
            nets.append(n)
    return own, nets


async def scan_http(timeout: float = 0.8) -> list[dict]:
    own, nets = scan_networks()
    if not nets:
        return []
    hosts = [str(h) for n in nets for h in n.hosts() if str(h) not in own]
    sem = asyncio.Semaphore(128)
    limits = httpx.Limits(max_connections=256, max_keepalive_connections=0)
    async with httpx.AsyncClient(timeout=timeout, limits=limits, trust_env=False) as client:
        async def one(h):
            async with sem:
                return await _probe(client, h)
        results = await asyncio.gather(*(one(h) for h in hosts))
    return [r for r in results if r]


async def discover(seconds: float = 4.0) -> list[dict]:
    n_nets = max(1, len(scan_networks()[1]))

    async def capped():
        try:  # each extra network (e.g. the printers' router on the cable) gets a little more time
            return await asyncio.wait_for(scan_http(), seconds + 1 + 2.5 * (n_nets - 1))
        except asyncio.TimeoutError:
            return []
    from .adapters.elegoo import find_elegoo

    async def elegoo():
        try:
            extra = [str(n.broadcast_address) for n in extra_networks()]
            extra += [str(n.broadcast_address) for _, n in interface_networks() if str(n.broadcast_address) not in extra]
            return await find_elegoo(min(seconds, 3.0), ["255.255.255.255", *extra] if extra else None)
        except OSError:
            return []
    bambu, http, eleg = await asyncio.gather(find_bambu(seconds), capped(), elegoo())
    seen = {i["host"] for i in eleg}
    return bambu + eleg + [i for i in http if i["host"] not in seen]


# What the user still has to type for each kind, after discovery filled in the rest.
NEEDS = {"bambu": ["access_code"], "prusalink": ["password"], "octoprint": ["api_key"], "moonraker": [],
         "elegoo": [], "creality": [], "anycubic": []}


def needs_for(item: dict) -> list[str]:
    """What the user must type to add this found printer (a Centauri Carbon 2 only asks when a code is set)."""
    if item.get("kind") == "elegoo":
        return ["access_code"] if item.get("needs_code") else []
    return NEEDS.get(item.get("kind", ""), [])


class DiscoveryCache:
    """Remembers printers seen on the network so the dashboard can say "we found a new printer"."""

    def __init__(self, min_interval: float = 300):
        self.items: dict[str, dict] = {}
        self.last_scan = 0.0
        self.min_interval = min_interval
        self._lock = asyncio.Lock()

    async def refresh(self, force: bool = False) -> list[dict]:
        import time
        async with self._lock:
            if force or time.time() - self.last_scan > self.min_interval:
                self.last_scan = time.time()
                for item in await discover():
                    item["seen_at"] = time.time()
                    self.items[item.get("serial") or item["host"]] = item
        return list(self.items.values())
