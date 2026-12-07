"""Publish this Spoolmill as ``spoolmill.local`` on the home network (mDNS, also called Bonjour / Zeroconf).

Every phone and computer that speaks mDNS (iPhone, Mac, Windows 10+, Linux with avahi, recent Android) can then
open ``http://spoolmill.local`` without knowing the IP address. We also announce an ``_http._tcp`` service called
"Spoolmill", so it shows up in Bonjour browsers and on Linux in the file manager's network view.

Works the same on Linux, Raspberry Pi, Windows and macOS: the ``zeroconf`` package answers the questions itself, so
avahi or Bonjour is not needed (they do no harm either). If another device already uses the name, we take
``spoolmill-2`` and so on. If the package is missing or the network does not allow multicast, Spoolmill runs as
before and the page simply shows the IP address.
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
from typing import Callable

from ..auth.remote import lan_addresses
from ..prefs import Prefs
from .names import DEFAULT_NAME, LEGACY_NAME, candidates, url_for

log = logging.getLogger("spoolmill.localname")
SERVICE_TYPE = "_http._tcp.local."
# The old name is answered through a service of a type no browser lists, so Bonjour views show Spoolmill once
ALIAS_TYPE = "_device-info._tcp.local."
REFRESH_S = 60


class LocalName:
    def __init__(self, db, port: Callable[[], int], scheme: Callable[[], str] = lambda: "http",
                 addresses: Callable[[], list[str]] = lan_addresses, backend=None):
        self.prefs = Prefs(db, "localname", {"enabled": True, "name": DEFAULT_NAME})
        self.port, self.scheme, self.addresses = port, scheme, addresses
        self.backend = backend  # tests pass a fake; None = the real zeroconf
        self.host: str | None = None   # e.g. "spoolmill.local" once published
        self.status = "off"            # off | starting | on | unavailable | failed
        self.error = ""
        self._zc = None
        self._info = None
        self._alias = None   # the old name spoolmill.local, for installs from before the rename
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    # ---- state -----------------------------------------------------------
    def state(self) -> dict:
        p = self.prefs.all()
        return {
            "enabled": p["enabled"], "name": p["name"], "status": self.status, "error": self.error,
            "host": self.host,
            "url": url_for(self.host, self.port(), self.scheme()) if self.host and self.status == "on" else None,
            "taken": bool(self.host and self.host != f"{p['name']}.local"),
        }

    # ---- start / stop ----------------------------------------------------
    async def start(self):
        async with self._lock:
            await self._stop()
            if not self.prefs.get("enabled") or os.environ.get("SPOOLMILL_NO_MDNS"):
                self.status = "off"
                return
            self.status, self.error = "starting", ""
            try:
                backend = self.backend or _ZeroconfBackend.create()
            except ImportError:
                self.status, self.error = "unavailable", "zeroconf is not installed"
                return
            except OSError as e:  # no multicast on this network / port 5353 refused
                self.status, self.error = "failed", str(e)
                log.info("spoolmill.local is not available: %s", e)
                return
            self._zc = backend
            try:
                await self._publish()
            except Exception as e:  # noqa: BLE001 - never stop Spoolmill because of mDNS
                self.status, self.error = "failed", str(e)
                log.info("could not publish the local name: %s", e)
                await self._stop()
                return
            self._task = asyncio.create_task(self._watch())

    async def _publish(self):
        addrs = self.addresses()
        if not addrs:
            raise OSError("no network address")
        wanted = self.prefs.get("name") or DEFAULT_NAME
        mine = set(addrs)
        chosen = None
        for cand in candidates(wanted):
            others = await self._zc.lookup(f"{cand}.local.")
            if not others or set(others) <= mine:   # free, or it is us (e.g. avahi on this machine)
                chosen = cand
                break
        if not chosen:
            raise OSError("every name is taken")
        self._info = await self._zc.register(chosen, addrs, self.port())
        self.host, self.status = f"{chosen}.local", "on"
        self._addrs = addrs
        if chosen == DEFAULT_NAME:
            await self._publish_alias(addrs, mine)
        log.info("Spoolmill is on the network as %s", url_for(self.host, self.port(), self.scheme()))

    async def _publish_alias(self, addrs: list[str], mine: set[str]):
        """Spoolmill was called PrintFarm before: keep printfarm.local working for bookmarks and phones that use it."""
        try:
            others = await self._zc.lookup(f"{LEGACY_NAME}.local.")
            if not others or set(others) <= mine:
                self._alias = await self._zc.register_alias(LEGACY_NAME, addrs, self.port())
        except Exception as e:  # noqa: BLE001 - the old name is a nicety, never a reason to fail
            log.debug("could not publish the old local name: %s", e)

    async def _watch(self):
        """Follow a new IP address (DHCP) so the name keeps working."""
        while True:
            await asyncio.sleep(REFRESH_S)
            try:
                addrs = self.addresses()
                if addrs and addrs != self._addrs:
                    self._addrs = addrs
                    self._info = await self._zc.update(self._info, addrs, self.port())
                    if self._alias:
                        self._alias = await self._zc.update(self._alias, addrs, self.port())
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.debug("local name refresh failed: %s", e)

    async def _stop(self):
        if self._task:
            self._task.cancel()
            self._task = None
        if self._zc:
            try:
                await self._zc.close()
            except Exception:  # noqa: BLE001
                pass
            self._zc = None
        self.host, self._info, self._alias = None, None, None

    async def stop(self):
        async with self._lock:
            await self._stop()
            self.status = "off"


class _ZeroconfBackend:
    """The real thing, with python-zeroconf."""

    def __init__(self, azc):
        self.azc = azc

    @classmethod
    def create(cls):
        from zeroconf import IPVersion
        from zeroconf.asyncio import AsyncZeroconf
        return cls(AsyncZeroconf(ip_version=IPVersion.V4Only))

    async def lookup(self, host: str) -> list[str]:
        from zeroconf import AddressResolverIPv4
        r = AddressResolverIPv4(host)
        if await r.async_request(self.azc.zeroconf, 1500):
            return r.parsed_addresses()
        return []

    def _info(self, name: str, addrs: list[str], port: int, type_: str = SERVICE_TYPE):
        from zeroconf import ServiceInfo
        return ServiceInfo(type_, f"Spoolmill ({name}).{type_}",
                           addresses=[socket.inet_aton(a) for a in addrs], port=port,
                           properties={"path": "/", "app": "spoolmill"}, server=f"{name}.local.")

    async def register(self, name: str, addrs: list[str], port: int):
        info = self._info(name, addrs, port)
        await self.azc.async_register_service(info, allow_name_change=True)
        return info

    async def register_alias(self, name: str, addrs: list[str], port: int):
        info = self._info(name, addrs, port, ALIAS_TYPE)
        await self.azc.async_register_service(info, allow_name_change=True)
        return info

    async def update(self, info, addrs: list[str], port: int):
        new = self._info(info.server[:-len(".local.")], addrs, port, info.type)
        new.name = info.name
        await self.azc.async_update_service(new)
        return new

    async def close(self):
        await self.azc.async_unregister_all_services()
        await self.azc.async_close()
