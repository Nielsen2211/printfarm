"""Find or install tailscale and cloudflared. Installed copies live in <data>/.publiclink/bin (not in backups).

Both are single programs that need no root: tailscaled runs in "userspace networking" mode with its state in our
data folder, so it also works in Docker and doesn't touch the computer's network settings.
"""
from __future__ import annotations

import hashlib
import io
import os
import platform
import shutil
import tarfile
from pathlib import Path

import httpx

from .parse import arch

TS_INDEX = "https://pkgs.tailscale.com/stable/?mode=json"
TS_BASE = "https://pkgs.tailscale.com/stable/"
CF_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-{arch}"
ENV_BIN = "SPOOLMILL_PUBLICLINK_BIN"  # tests: use the programs in this folder, never download


class InstallError(Exception):
    pass


def this_arch() -> str | None:
    return arch(platform.machine(), platform.system())


def _exe(p: Path | str | None) -> str | None:
    return str(p) if p and Path(p).is_file() and os.access(p, os.X_OK) else None


def find(bin_dir: Path, name: str) -> str | None:
    """Our own copy first, then one installed on the computer (e.g. from apt)."""
    override = os.environ.get(ENV_BIN)
    if override:
        return _exe(Path(override) / name)
    return _exe(bin_dir / name) or _exe(shutil.which(name)) or _exe(Path("/usr/sbin") / name)


def can_install() -> bool:
    return not os.environ.get(ENV_BIN) and this_arch() is not None


async def _download(client: httpx.AsyncClient, url: str, progress, limit: int = 200 << 20) -> bytes:
    buf = io.BytesIO()
    async with client.stream("GET", url) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length") or 0)
        async for chunk in r.aiter_bytes(1 << 16):
            buf.write(chunk)
            if buf.tell() > limit:
                raise InstallError("download too big")
            if progress and total:
                progress(min(99, int(buf.tell() * 100 / total)))
    return buf.getvalue()


def _place(bin_dir: Path, name: str, data: bytes) -> str:
    bin_dir.mkdir(parents=True, exist_ok=True)
    tmp = bin_dir / f".{name}.new"
    tmp.write_bytes(data)
    tmp.chmod(0o755)
    tmp.replace(bin_dir / name)
    return str(bin_dir / name)


async def install_tailscale(bin_dir: Path, progress=None) -> tuple[str, str]:
    a = this_arch()
    if not a or os.environ.get(ENV_BIN):
        raise InstallError("not supported here")
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as c:
        idx = (await c.get(TS_INDEX)).json()
        name = (idx.get("Tarballs") or {}).get(a)
        if not name:
            raise InstallError(f"no tailscale download for {a}")
        blob = await _download(c, TS_BASE + name, progress)
        try:  # Tailscale publishes a checksum next to each file; check it when we can get it
            want = (await c.get(TS_BASE + name + ".sha256")).text.split()[0].strip().lower()
            if len(want) == 64 and hashlib.sha256(blob).hexdigest() != want:
                raise InstallError("checksum does not match")
        except (httpx.HTTPError, IndexError):
            pass
    out = {}
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
        for m in tf.getmembers():
            base = m.name.rsplit("/", 1)[-1]
            if m.isfile() and base in ("tailscale", "tailscaled"):
                f = tf.extractfile(m)
                if f:
                    out[base] = _place(bin_dir, base, f.read())
    if set(out) != {"tailscale", "tailscaled"}:
        raise InstallError("the download did not contain tailscale")
    return out["tailscale"], out["tailscaled"]


async def install_cloudflared(bin_dir: Path, progress=None) -> str:
    a = this_arch()
    if not a or os.environ.get(ENV_BIN):
        raise InstallError("not supported here")
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as c:
        blob = await _download(c, CF_URL.format(arch=a), progress)
    if not blob.startswith(b"\x7fELF"):
        raise InstallError("the download is not a program")
    return _place(bin_dir, "cloudflared", blob)
