"""Printer network: keep the printers on a network of their own, apart from the company/home network.

Two setups ("modes"):

* ``router``: the printers have their own router (often without internet) on the Pi's network cable, and the Pi's
  Wi-Fi joins the normal network. Such a router still hands out a default route, which would send the Pi's internet
  (updates, Tailscale, notifications) into a dead end. Turning this on tells NetworkManager never to use the cable for
  internet or DNS. It is turned on by itself when the cable clearly has no internet and the Wi-Fi does.
* ``ap``: the computer's Wi-Fi becomes the printers' network, the cable stays on the normal one (below).

Colleagues open PrintFarm over the cable as before; the printers sit behind this computer and are not reachable from
the company/home network (and cannot reach it). Internet for the printers is a switch (off by default).

Safety:
* Only with a working cable connection, and never when this browser reaches PrintFarm over the Wi-Fi that would go.
* After turning it on, the browser must reach PrintFarm again within CONFIRM_S, or it is turned off by itself.
* "Turn off" puts the Wi-Fi back as it was (NetworkManager reconnects the old Wi-Fi by itself).

Printers that move over keep working: before switching we note each printer's hardware (MAC) address, and when that
address shows up on the printer network with a new IP, the printer's address in PrintFarm is changed by itself.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import secrets
import time
from pathlib import Path

from .. import discovery as discovery_mod
from ..auth import remote
from ..prefs import Prefs
from . import helper
from .helper import HelperError

log = logging.getLogger(__name__)

DEFAULTS = {
    "enabled": False,      # the owner turned it on (and confirmed it)
    "ssid": "",
    "password": "",        # sealed
    "country": "",
    "channel": 0,          # 0 = automatic
    "internet": False,     # printers may reach the internet (never the company/home network)
    "macs": {},            # printer id -> hardware address, to follow a printer that moved to the printer network
    "router_off_by_owner": False,  # the owner stopped the router setup: never turn it on by itself again
}
CONFIRM_S = 120
LOOP_S = 20
AUTO_S = 60                # how often we look for a printer router that took the Pi's internet
AUTO_HITS = 2              # ... and how many looks in a row before we fix it by ourselves
CAPACITY_PI = 8            # Raspberry Pi Wi-Fi (CYW43455 / 43438) firmware: about 8 devices at once in access-point mode
WORDS = ["print", "layer", "nozzle", "spool", "bed", "fila", "orca", "benchy", "brim", "raft", "vase", "infill"]

# Error codes from the helper -> English text for the owner (tr() in routes)
TEXTS = {
    "no_helper": "The printer network needs a small helper that is installed with PrintFarm on Linux. Run this once on the computer: {cmd}",
    "no_sudo": "The printer network helper is not allowed to run. Run this once on the computer: {cmd}",
    "no_networkmanager": "This computer does not use NetworkManager, which the printer network needs (Raspberry Pi OS Bookworm or newer has it).",
    "no_nft": "The firewall program nftables is missing. Install it with: sudo apt install nftables",
    "no_wifi": "This computer has no Wi-Fi.",
    "no_ethernet": "Plug in a network cable first. Your colleagues and PrintFarm's updates use the cable once the Wi-Fi is for the printers.",
    "no_subnet": "Could not find a free address range for the printer network.",
    "bad_ssid": "The network name can have letters, digits, spaces, dots, dashes and underscores (max 32).",
    "bad_password": "The password needs 8 to 63 characters (no backslash, no space at the start or end).",
    "bad_country": "Pick the country you are in.",
    "bad_channel": "Unknown Wi-Fi channel.",
    "ap_failed": "The Wi-Fi could not start the printer network. The Wi-Fi is back to how it was. Details: {detail}",
    "not_on": "The printer network is off.",
    "timeout": "The computer took too long to answer. Try again.",
    "via_wifi": "You are connected to PrintFarm over this computer's Wi-Fi. Open PrintFarm over the cable instead (e.g. {url}), or you would lose the connection.",
    "wifi_uplink": "This computer reaches the internet over Wi-Fi right now. Plug in a network cable that has internet first.",
    "reverted": "We turned the printer network off again, because your browser could not reach PrintFarm afterwards. Nothing else changed.",
    "unsupported_os": "The printer network works on a Raspberry Pi or a Linux computer with Wi-Fi and a network cable.",
    "docker": "The printer network is not available when PrintFarm runs in Docker. Use the Raspberry Pi image or the normal Linux install.",
    "ap_on": "The Pi's Wi-Fi is the printers' network right now. Turn that off first.",
    "router_on": "The printers use their own router on the network cable right now. Stop that first.",
    "no_printer_router": "Plug the network cable into a LAN port on the printers' router (not its internet/WAN port) and wait until the Pi gets an address.",
    "no_wifi_uplink": "Connect the Pi's Wi-Fi to your normal network first (Settings, Wi-Fi).",
    "failed": "Something went wrong: {detail}",
    "command_failed": "Something went wrong: {detail}",
}
def _install_cmd() -> str:
    """What the owner runs once to add the helper to an install made before this feature (packages bring it along)."""
    root = Path(__file__).resolve().parents[2]
    try:
        import pwd
        user = pwd.getpwuid(os.getuid()).pw_name
    except (ImportError, KeyError):
        user = ""
    # a root install ('printfarm' system user, e.g. /opt/printfarm and the Pi image) or one in the owner's own folder
    return f"sudo {root}/install.sh" if user in ("printfarm", "root") else f"cd {root} && ./install.sh"


INSTALL_CMD = _install_cmd()


def _subnet(addrs: list[str]) -> str:
    """'192.168.18.23/24' -> '192.168.18.0/24' (the first IPv4 address)."""
    for a in addrs or []:
        try:
            n = ipaddress.ip_network(a, strict=False)
        except ValueError:
            continue
        if n.version == 4:
            return str(n)
    return ""


def _in(ip: str, subnet: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(subnet)
    except ValueError:
        return False


class PrinterNetError(Exception):
    def __init__(self, code: str, **params):
        super().__init__(code)
        self.code, self.params = code, params


def make_password() -> str:
    """Easy to type on a printer's touch screen: two short words and four digits, e.g. nozzle-spool-4821."""
    a, b = secrets.choice(WORDS), secrets.choice(WORDS)
    return f"{a}-{b}-{secrets.randbelow(9000) + 1000}"


def read_arp() -> dict[str, str]:
    """IP -> hardware address of devices this computer talked to recently (/proc/net/arp, readable by anyone)."""
    out = {}
    try:
        with open("/proc/net/arp") as f:
            for line in f.read().splitlines()[1:]:
                p = line.split()
                if len(p) >= 4 and p[3] != "00:00:00:00:00:00":
                    out[p[0]] = p[3].lower()
    except OSError:
        pass
    return out


def host_ip(host: str) -> str:
    return (host or "").strip().replace("http://", "").replace("https://", "").split("/")[0].split(":")[0]


def capacity(model: str) -> int | None:
    return CAPACITY_PI if "raspberry pi" in (model or "").lower() else None


class PrinterNet:
    def __init__(self, db, manager, discovery, broadcast=None, install_kind: str = "", system: str = "Linux",
                 arp=read_arp):
        self.db, self.manager, self.discovery = db, manager, discovery
        self.prefs = Prefs(db, "printernet", DEFAULTS)
        self._broadcast = broadcast
        self.install_kind, self.system, self.arp = install_kind, system, arp
        self.st: dict | None = None
        self.st_at = 0.0
        self.st_error: str = ""
        self.clients: list[dict] = []
        self.moved: list[dict] = []          # printers whose address we changed: {printer_id, name, old, new, at}
        self.error: tuple[str, dict] | None = None
        self.busy = ""                       # "" | starting | stopping
        self.confirm_until = 0.0
        self._revert: asyncio.Task | None = None
        self._loop: asyncio.Task | None = None
        self._last_scan = 0.0
        self._auto: asyncio.Task | None = None
        self._auto_hits = 0
        self.notice = ""                     # "auto_router": we set up the printers' router by ourselves
        discovery_mod.EXTRA_NETWORKS["printernet"] = self.networks

    # ------------------------------------------------------------------ helpers
    def _push(self):
        if self._broadcast:
            try:
                self._broadcast({"type": "printernet.update"})
            except Exception:  # noqa: BLE001
                pass

    def settings(self) -> dict:
        p = self.prefs.all()
        p["password"] = self.db.unseal({"password": p["password"]}, ["password"]).get("password", "")
        return p

    def subnet(self) -> str:
        ap = (self.st or {}).get("ap") or {}
        return ap.get("subnet", "") if ap.get("active") else ""

    def router_active(self) -> bool:
        return bool(((self.st or {}).get("router") or {}).get("active"))

    def router_subnet(self) -> str:
        """The printers' router network on the cable, while the router setup is on."""
        if not self.router_active():
            return ""
        return _subnet(((self.st or {}).get("ethernet") or {}).get("addresses") or [])

    def networks(self) -> list[str]:
        """Extra networks for printer discovery (the printer network, while it is on)."""
        return [s for s in (self.subnet(), self.router_subnet()) if s]

    def _sync_hidden(self):
        """The printer network's address is not one colleagues can use: keep it out of QR codes and printfarm.local."""
        remote.HIDDEN_NETWORKS.clear()
        for s in self.networks():
            remote.HIDDEN_NETWORKS.add(s)

    async def status(self, force: bool = False) -> dict | None:
        if not force and self.st is not None and time.time() - self.st_at < 3:
            return self.st
        if self.unsupported():
            return None
        try:
            self.st = await helper.call("status", timeout=20)
            self.st_error = ""
        except HelperError as e:
            self.st, self.st_error = None, e.code
        self.st_at = time.time()
        self._sync_hidden()
        return self.st

    def unsupported(self) -> str:
        if self.install_kind == "docker":
            return "docker"
        if self.system != "Linux":
            return "unsupported_os"
        return ""

    # ------------------------------------------------------------------ view
    def view(self, tr, via: str = "", lan_url: str = "") -> dict:
        st = self.st or {}
        s = self.settings()
        reason = self.unsupported() or self.st_error
        if not reason and st:
            if not st.get("tools", {}).get("nmcli"):
                reason = "no_networkmanager"
            elif not st.get("wifi"):
                reason = "no_wifi"
            elif not st.get("tools", {}).get("nft"):
                reason = "no_nft"
        ap = st.get("ap") or {}
        eth = st.get("ethernet") or None
        wifi = st.get("wifi") or None
        checks = self._checks(st, via) if st else {}
        cap = capacity(st.get("model", ""))
        printers = {p["id"]: p for p in self.db.list_printers()}
        found = {i.get("host"): i for i in self.discovery.items.values()} if self.discovery else {}
        clients = []
        for c in self.clients:
            pid = self._printer_at(c, printers)
            f = found.get(c.get("ip")) if not pid else None
            clients.append({**c, "printer_id": pid, "printer_name": printers[pid]["name"] if pid else "",
                            "found": {"kind": f.get("kind"), "model": f.get("model", ""), "name": f.get("name", "")} if f else None})
        version_ok = not st or int(st.get("version") or 0) >= helper.VERSION
        links = self.links(st, printers, found) if st else {}
        def text(code, **p):
            return tr(TEXTS.get(code, TEXTS["failed"]), **{"cmd": INSTALL_CMD, "detail": "", "url": lan_url, **p})
        return {
            "supported": not reason,
            "reason": reason,
            "reason_text": text(reason) if reason else "",
            "install_cmd": INSTALL_CMD,
            "helper_outdated": not version_ok,
            "on": bool(ap.get("active")),
            "enabled": bool(s["enabled"]),
            "busy": self.busy,
            "confirm_in": max(0, int(self.confirm_until - time.time())) if self.confirm_until else 0,
            "error": text(self.error[0], **self.error[1]) if self.error else "",
            "settings": {"ssid": s["ssid"] or self.default_ssid(), "password": s["password"] or self._suggested(),
                         "country": s["country"] or st.get("country", ""), "channel": s["channel"], "internet": s["internet"]},
            "machine": {"model": st.get("model", ""), "country": st.get("country", ""),
                        "ethernet": {"iface": eth["iface"], "connected": eth["connected"], "addresses": eth["addresses"],
                                     "gateway": eth.get("gateway", "")} if eth else None,
                        "wifi": {"iface": wifi["iface"], "connection": wifi.get("connection", "")} if wifi else None},
            "checks": checks,
            "subnet": self.subnet(),
            "address": self._ap_address(),
            "capacity": cap,
            "clients": clients,
            "moved": self.moved[-10:],
            "mode": "router" if self.router_active() else "ap" if ap.get("active") else "",
            "suggested": self.suggest(st) if st else "",
            "links": links,
            "internet_via": next((k for k, l in links.items() if l and l["default"] and l["internet"]), ""),
            "router": self._router_view(st, links) if st else {},
            "notice": self.notice,
        }

    # ------------------------------------------------------------------ the two connections, and the router setup
    def links(self, st: dict, printers: dict, found: dict) -> dict:
        """Live state of the cable and the Wi-Fi: which network, address, internet yes/no, printers on it."""
        router, ap = self.router_active(), bool((st.get("ap") or {}).get("active"))
        out = {}
        for key, d in (("cable", st.get("ethernet")), ("wifi", st.get("wifi"))):
            if not d:
                out[key] = None
                continue
            addrs = d.get("addresses") or []
            subnet = _subnet(addrs)
            on = bool(d.get("connected") and addrs)
            if key == "cable":
                role = "printers" if router else "network" if on else ""
                name = ""
            else:
                role = "printers" if ap else "network" if on else ""
                name = d.get("ssid") or ("" if (d.get("connection") or "") == "preconfigured" else d.get("connection") or "")
            mine = [p["name"] for p in printers.values() if subnet and _in(host_ip(p["config"].get("host", "")), subnet)]
            added = {host_ip(p["config"].get("host", "")) for p in printers.values()}
            new = [i for h, i in found.items() if subnet and h and _in(host_ip(h), subnet) and host_ip(h) not in added]
            out[key] = {
                "iface": d.get("iface", ""), "connected": on, "plugged": bool(d.get("carrier")) if key == "cable" else on,
                "name": name, "ip": addrs[0].split("/")[0] if addrs else "", "subnet": subnet,
                "gateway": d.get("gateway") or d.get("router_gateway") or "",
                "internet": bool(d.get("internet")), "default": bool(d.get("iface")) and st.get("default_iface") == d.get("iface"),
                "role": role, "printers": mine, "found": len(new),
            }
        return out

    def suggest(self, st: dict) -> str:
        """Which setup fits what is plugged in: printers' router on the cable, or the Pi's Wi-Fi for the printers."""
        if self.router_active():
            return "router"
        if (st.get("ap") or {}).get("active"):
            return "ap"
        eth, wifi = st.get("ethernet") or {}, st.get("wifi") or {}
        if eth.get("internet"):
            return "ap"
        return "router" if wifi.get("mode") == "client" and wifi.get("addresses") else "ap"

    def _router_view(self, st: dict, links: dict) -> dict:
        cable, wifi = links.get("cable") or {}, links.get("wifi") or {}
        return {
            "active": self.router_active(),
            "checks": {"cable": bool(cable.get("connected")), "wifi": wifi.get("role") == "network",
                       "wifi_internet": bool(wifi.get("internet")), "cable_internet": bool(cable.get("internet"))},
            "wifi_name": wifi.get("name", ""),
            "gateway": cable.get("gateway", ""),
            "subnet": cable.get("subnet", ""),
        }

    async def router_on(self, auto: bool = False):
        if self.busy:
            return
        bad = self.unsupported()
        if bad:
            raise PrinterNetError(bad)
        self.busy, self.error = "router", None
        self._push()
        try:
            try:
                self.st = await helper.call("router-on", timeout=120)
                self.st_at = time.time()
            except HelperError as e:
                await self.status(force=True)
                raise PrinterNetError(e.code, detail=e.detail)
            self.prefs.update({"router_off_by_owner": False})
            self.notice = "auto_router" if auto else ""
            self._sync_hidden()
            if self.discovery:
                asyncio.create_task(self._scan())   # look for printers on the router's network now
        finally:
            self.busy = ""
            self._push()

    async def router_off(self):
        if self.busy:
            return
        self.busy, self.notice = "router", ""
        self._push()
        try:
            try:
                self.st = await helper.call("router-off", timeout=120)
                self.st_at = time.time()
            except HelperError as e:
                await self.status(force=True)
                raise PrinterNetError(e.code, detail=e.detail)
            self.prefs.update({"router_off_by_owner": True})
            self._sync_hidden()
        finally:
            self.busy = ""
            self._push()

    def needs_router_fix(self, st: dict | None) -> bool:
        """The Pi sends its internet to a router on the cable that has none, while its Wi-Fi has internet."""
        if not st or self.router_active() or (st.get("ap") or {}).get("active") \
                or int(st.get("version") or 0) < helper.VERSION:
            return False
        eth, wifi = st.get("ethernet") or {}, st.get("wifi") or {}
        return bool(eth.get("connected") and eth.get("addresses") and eth.get("gateway") and not eth.get("internet")
                    and st.get("default_iface") == eth.get("iface")
                    and wifi.get("mode") == "client" and wifi.get("internet"))

    async def auto_check(self):
        """Set up the printers' router by ourselves when it clearly took the Pi's internet (unless the owner said no)."""
        st = await self.status(force=True)
        if self.prefs.get("router_off_by_owner") or not self.needs_router_fix(st):
            self._auto_hits = 0
            return
        self._auto_hits += 1
        if self._auto_hits >= AUTO_HITS:
            self._auto_hits = 0
            log.warning("printer network: the cable's router has no internet; using the Wi-Fi for internet")
            try:
                await self.router_on(auto=True)
            except PrinterNetError as e:
                log.warning("printer network: could not set up the printers' router: %s %s", e.code, e.params)

    async def _auto_loop(self):
        while True:
            try:
                await self.auto_check()
            except asyncio.CancelledError:
                return
            except Exception:  # noqa: BLE001 - keep watching
                log.exception("printer network check failed")
            await asyncio.sleep(AUTO_S)

    def _suggested(self) -> str:
        if not getattr(self, "_suggest", ""):
            self._suggest = make_password()
        return self._suggest

    def default_ssid(self) -> str:
        return "PrintFarm-Printers"

    def _ap_address(self) -> str:
        s = self.subnet()
        return str(next(ipaddress.ip_network(s).hosts())) if s else ""

    def _checks(self, st: dict, via: str) -> dict:
        eth = st.get("ethernet") or {}
        wifi = st.get("wifi") or {}
        cable = bool(eth.get("connected") and eth.get("addresses"))
        wifi_ips = {a.split("/")[0] for a in (wifi.get("addresses") or [])}
        ap_on = bool((st.get("ap") or {}).get("active"))
        via_wifi = bool(via) and via in wifi_ips and not ap_on
        uplink_wifi = bool(wifi) and st.get("default_iface") == wifi.get("iface") and not ap_on
        return {"cable": cable, "internet_on_cable": bool(eth.get("gateway")), "via_cable": not via_wifi,
                "uplink_ok": not uplink_wifi}

    def _printer_at(self, client: dict, printers: dict) -> int | None:
        macs = self.prefs.get("macs") or {}
        for pid, mac in macs.items():
            if mac == client.get("mac") and int(pid) in printers:
                return int(pid)
        for pid, p in printers.items():
            if client.get("ip") and host_ip(p["config"].get("host", "")) == client["ip"]:
                return pid
        return None

    # ------------------------------------------------------------------ actions
    def _remember_macs(self):
        """Note the hardware address of every printer we can see now, so we find it again on the new network."""
        arp = self.arp()
        macs = dict(self.prefs.get("macs") or {})
        for p in self.db.list_printers():
            mac = arp.get(host_ip(p["config"].get("host", "")))
            if mac:
                macs[str(p["id"])] = mac
        self.prefs.update({"macs": macs})

    async def turn_on(self, body: dict, via: str = ""):
        if self.busy:
            return
        bad = self.unsupported()
        if bad:
            raise PrinterNetError(bad)
        st = await self.status(force=True)
        if st is None:
            raise PrinterNetError(self.st_error or "no_helper")
        checks = self._checks(st, via)
        if not checks["cable"]:
            raise PrinterNetError("no_ethernet")
        if not checks["via_cable"]:
            raise PrinterNetError("via_wifi")
        if not checks["uplink_ok"]:
            raise PrinterNetError("wifi_uplink")
        cfg = {"ssid": (body.get("ssid") or self.default_ssid()).strip(), "password": body.get("password") or make_password(),
               "country": (body.get("country") or "").upper(), "channel": int(body.get("channel") or 0),
               "internet": bool(body.get("internet"))}
        self.busy, self.error = "starting", None
        self._push()
        try:
            self._remember_macs()
            self.prefs.update({**{k: v for k, v in cfg.items() if k != "password"},
                               "password": self.db.seal({"password": cfg["password"]}, ["password"])["password"]})
            try:
                self.st = await helper.call("up", cfg)
                self.st_at = time.time()
            except HelperError as e:
                await self.status(force=True)
                raise PrinterNetError(e.code, detail=e.detail)
            self._sync_hidden()
            self.confirm_until = time.time() + CONFIRM_S
            if self._revert:
                self._revert.cancel()
            self._revert = asyncio.create_task(self._revert_unless_confirmed())
            self._start_loop()
        finally:
            self.busy = ""
            self._push()

    async def _revert_unless_confirmed(self):
        try:
            await asyncio.sleep(max(0.0, self.confirm_until - time.time()))
        except asyncio.CancelledError:
            return
        if self.confirm_until:
            log.warning("printer network: not confirmed within %ss, turning it off again", CONFIRM_S)
            await self.turn_off(reason="reverted")

    def confirm(self) -> bool:
        if not self.confirm_until:
            return False
        self.confirm_until = 0.0
        if self._revert:
            self._revert.cancel()
            self._revert = None
        self.prefs.update({"enabled": True})
        self._push()
        return True

    async def turn_off(self, reason: str | None = None):
        self.busy, self.confirm_until = "stopping", 0.0
        if self._revert and self._revert is not asyncio.current_task():
            self._revert.cancel()
        self._revert = None
        self._push()
        try:
            self.st = await helper.call("down")
            self.st_at = time.time()
        except HelperError as e:
            await self.status(force=True)
            self.busy = ""
            self._push()
            raise PrinterNetError(e.code, detail=e.detail)
        self.prefs.update({"enabled": False})
        self.clients = []
        self.error = (reason, {}) if reason else None
        self.busy = ""
        self._sync_hidden()
        self._push()

    async def set_internet(self, on: bool):
        self.prefs.update({"internet": bool(on)})
        if (self.st or {}).get("ap", {}).get("active"):
            try:
                self.st = await helper.call("firewall", {"internet": bool(on)})
                self.st_at = time.time()
            except HelperError as e:
                raise PrinterNetError(e.code, detail=e.detail)
        self._push()

    def dismiss(self):
        self.error = None
        self.moved = []
        self.notice = ""
        self._push()

    # ------------------------------------------------------------------ while on
    def _start_loop(self):
        if self._loop is None or self._loop.done():
            self._loop = asyncio.create_task(self._watch())

    async def _watch(self):
        while True:
            try:
                st = await self.status(force=True)
                if not st or not (st.get("ap") or {}).get("active"):
                    if self.clients:
                        self.clients = []
                        self._push()
                    if not self.prefs.get("enabled"):
                        return
                else:
                    await self.tick()
            except asyncio.CancelledError:
                return
            except Exception:  # noqa: BLE001 - keep watching
                log.exception("printer network watch failed")
            await asyncio.sleep(LOOP_S)

    async def tick(self):
        """Read who is on the printer network, learn printers' hardware addresses and follow printers that moved."""
        try:
            data = await helper.call("clients", timeout=20)
        except HelperError:
            return
        clients = sorted(data.get("clients") or [], key=lambda c: tuple(int(x) for x in c.get("ip", "0.0.0.0").split(".")) if c.get("ip") else (999,))
        changed = clients != self.clients
        self.clients = clients
        await self.follow_moved_printers()
        # new device without a printer: look for printers on the printer network (at most every 2 minutes)
        printers = {p["id"]: p for p in self.db.list_printers()}
        unknown = [c for c in clients if c.get("ip") and not self._printer_at(c, printers)
                   and c["ip"] not in {i.get("host") for i in self.discovery.items.values()}]
        if unknown and self.discovery and time.time() - self._last_scan > 120:
            self._last_scan = time.time()
            asyncio.create_task(self._scan())
        if changed:
            self._push()

    async def _scan(self):
        try:
            await self.discovery.refresh(force=True)
        except Exception:  # noqa: BLE001 - best effort
            pass
        self._push()

    async def follow_moved_printers(self):
        macs = dict(self.prefs.get("macs") or {})
        printers = {p["id"]: p for p in self.db.list_printers()}
        learned = False
        for c in self.clients:
            if not c.get("ip"):
                continue
            for pid, p in printers.items():
                if host_ip(p["config"].get("host", "")) == c["ip"] and macs.get(str(pid)) != c["mac"]:
                    macs[str(pid)] = c["mac"]
                    learned = True
        if learned:
            self.prefs.update({"macs": macs})
        by_serial = {i.get("serial"): i.get("host") for i in self.discovery.items.values() if i.get("serial")} if self.discovery else {}
        subnet = self.subnet()
        for pid, p in printers.items():
            cfg = p["config"]
            old = cfg.get("host", "")
            new = ""
            mac = macs.get(str(pid))
            hit = next((c for c in self.clients if mac and c["mac"] == mac and c.get("ip")), None)
            if hit:
                new = hit["ip"]
            elif cfg.get("serial") and by_serial.get(cfg["serial"]) and subnet \
                    and ipaddress.ip_address(by_serial[cfg["serial"]]) in ipaddress.ip_network(subnet):
                new = by_serial[cfg["serial"]]
            if new and host_ip(old) != new:
                port = old.split(":")[1] if ":" in old.replace("http://", "").replace("https://", "") else ""
                cfg = {**cfg, "host": new + (f":{port}" if port and port.isdigit() else "")}
                self.db.update_printer(pid, config=cfg)
                log.info("printer network: %s moved from %s to %s", p["name"], old, cfg["host"])
                self.moved.append({"printer_id": pid, "name": p["name"], "old": old, "new": cfg["host"], "at": time.time()})
                await self.manager.reload(pid)
                self._push()

    # ------------------------------------------------------------------ start / stop of PrintFarm
    async def boot(self):
        if self.unsupported() or not helper.command():
            return
        st = await self.status(force=True)
        self._sync_hidden()
        if st and ((st.get("ap") or {}).get("active") or self.prefs.get("enabled")):
            self._start_loop()
        self._auto = asyncio.create_task(self._auto_loop())

    async def close(self):
        for t in (self._loop, self._revert, self._auto):
            if t:
                t.cancel()

    def hint(self) -> dict:
        """For the getting-started list: can this computer give the printers their own Wi-Fi?"""
        return {"available": bool(helper.command()) and not self.unsupported() and self.st_error == ""
                and bool((self.st or {}).get("wifi")), "on": bool(self.subnet()) or self.router_active()}
