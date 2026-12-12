"""Finding, installing and running OpenSCAD for the Gridfinity generator.

Gridfinity Rebuilt needs a newer OpenSCAD than the last stable release (2021.01 can't even read its files), and
the development snapshots render a bin in seconds with the Manifold engine where 2021.01 takes many minutes.
So, like OrcaSlicer, Spoolmill can fetch its own copy with one click. Where OpenSCAD comes from, in this order:

1. the path the owner typed in (setting ``gridfinity.openscad``),
2. our own copy in ``<data>/gridfinity/openscad`` (the newest official snapshot from files.openscad.org),
3. an OpenSCAD already on the computer (PATH, /Applications, Program Files), when it is new enough.

Official snapshots exist for Linux x86_64 and ARM64 (AppImage, also Raspberry Pi OS 64-bit), Windows x64 (zip)
and macOS (dmg). Every download is checked against the SHA-256 file published next to it.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from ..i18n import tr
from ..slicer.engine import LINUX_PACKAGES, appimage_offset, system_key

log = logging.getLogger(__name__)

SNAPSHOTS = "https://files.openscad.org/snapshots/"
_DATE = r"(\d{4}\.\d{2}\.\d{2})"
# (system, machine) -> file name pattern in the snapshot folder; group 1 is the date
PATTERNS = {
    ("linux", "x86_64"): re.compile(rf"OpenSCAD-{_DATE}(?:\.ai\d+)?-x86_64\.AppImage"),
    ("windows", "x86_64"): re.compile(rf"OpenSCAD-{_DATE}-x86-64\.zip"),
    ("darwin", "any"): re.compile(rf"OpenSCAD-{_DATE}\.dmg"),
}
DOWNLOAD_MB = {("linux", "x86_64"): 60, ("linux", "aarch64"): 60, ("windows", "x86_64"): 50, ("darwin", "any"): 80}
MIN_YEAR = 2024          # older OpenSCADs can't read Gridfinity Rebuilt
RUN_TIMEOUT_S = 20 * 60  # a big baseplate on a Raspberry Pi 4 without Manifold can take long


class OpenScadError(Exception):
    """An install or render problem, already in the user's words (via tr())."""


def check_platform() -> tuple[bool, str]:
    key = system_key()
    if key[0] == "linux" and key[1] in ("armv7l", "armv6l", "armhf", "i686", "i386"):
        return False, tr("OpenSCAD needs a 64-bit system. On a Raspberry Pi, install the 64-bit Raspberry Pi OS.")
    if key not in PATTERNS and key != ("linux", "aarch64"):     # ARM Linux: the apt package (see _install_apt)
        return False, tr("OpenSCAD has no version for this computer ({system}).", system=f"{key[0]} {key[1]}")
    return True, ""


def newest(listing: str, key: tuple[str, str]) -> str | None:
    """The newest snapshot file for this computer in the folder listing (HTML), or None."""
    pat = PATTERNS.get(key)
    if not pat:
        return None
    names = {m.group(0) for m in pat.finditer(listing)}
    if not names:
        return None
    return max(names, key=lambda n: (pat.match(n).group(1), n))


def parse_sha256(text: str) -> str | None:
    m = re.search(r"\b([0-9a-fA-F]{64})\b", text or "")
    return m.group(1).lower() if m else None


def version_year(text: str) -> int | None:
    m = re.search(r"(\d{4})\.\d{2}", text or "")
    return int(m.group(1)) if m else None


@dataclass
class Install:
    """A runnable OpenSCAD."""
    kind: str                 # own | path | custom
    exe: str
    version: str = ""
    env: dict = field(default_factory=dict)


class Engine:
    def __init__(self, data_dir: Path, get_setting=None):
        self.root = Path(data_dir).resolve() / "gridfinity"  # absolute: the program runs in another working folder
        self.own_dir = self.root / "openscad"
        self._setting = get_setting or (lambda key, default=None: default)
        self._found: Install | None = None
        self._found_at = 0.0
        self._versions: dict[str, str] = {}
        self._flags: dict[str, list[str]] = {}
        self._problems: dict[str, tuple[str, float]] = {}
        self.install_state: dict = {"running": False, "step": "", "percent": 0, "error": ""}
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ finding
    def _own(self) -> Install | None:
        try:
            info = json.loads((self.own_dir / "installed.json").read_text())
        except (OSError, ValueError):
            return None
        exe = self.own_dir / info.get("exe", "")
        if not exe.exists():
            return None
        env = {"APPDIR": str(self.own_dir / info["appdir"])} if info.get("appdir") else {}
        return Install("own", str(exe), info.get("version", ""), env)

    def version_of(self, exe: str) -> str:
        """``openscad --version`` (it prints to stderr), remembered per program."""
        if exe not in self._versions:
            out = ""
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30, env=_env({}))
                out = (r.stdout or "") + (r.stderr or "")
            m = re.search(r"version\s+(\S+)", out, re.I)
            self._versions[exe] = m.group(1) if m else ""
        return self._versions[exe]

    def _system(self) -> Install | None:
        cands = [shutil.which(n) for n in ("openscad-nightly", "openscad")]
        if sys.platform == "darwin":
            cands += [f"{base}/{app}/Contents/MacOS/OpenSCAD"
                      for base in ("/Applications", str(Path.home() / "Applications"))
                      for app in ("OpenSCAD (Nightly).app", "OpenSCAD.app")]
        elif os.name == "nt":
            for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")):
                if base:
                    cands += [str(Path(base) / d / "openscad.com") for d in ("OpenSCAD (Nightly)", "OpenSCAD")]
        for c in cands:
            if c and Path(c).exists():
                v = self.version_of(c)
                if (version_year(v) or 0) >= MIN_YEAR:
                    return Install("path", c, v)
        return None

    def find(self, fresh: bool = False) -> Install | None:
        if not fresh and self._found_at and time.monotonic() - self._found_at < 30:
            return self._found
        found = None
        custom = (self._setting("gridfinity.openscad", "") or "").strip()
        if custom and Path(custom).is_file():
            found = Install("custom", custom, self.version_of(custom))
        # an OpenSCAD the system's package manager keeps up to date (openscad-nightly) beats our own download
        found = found or self._system() or self._own()
        self._found, self._found_at = found, time.monotonic()
        return found

    def old_system_version(self) -> str:
        """The version of an OpenSCAD on the computer that is too old to use, to say why it isn't used."""
        for n in ("openscad-nightly", "openscad"):
            exe = shutil.which(n)
            if exe:
                v = self.version_of(exe)
                if (version_year(v) or 0) < MIN_YEAR:
                    return v or "?"
        return ""

    def status(self) -> dict:
        inst = self.find()
        ok, reason = check_platform()
        return {
            "installed": inst is not None, "kind": inst.kind if inst else None,
            "version": inst.version if inst else "", "where": inst.exe if inst else "",
            "can_install": ok, "reason": reason, "download_mb": DOWNLOAD_MB.get(system_key()),
            "too_old": "" if inst else self.old_system_version(),
            "problem": self.problem(inst) if inst else "",
            "install": dict(self.install_state),
        }

    def problem(self, inst: Install, fresh: bool = False) -> str:
        """Why this OpenSCAD can't run here (missing library, wrong processor, ...), or "" when it starts."""
        hit = self._problems.get(inst.exe)
        if hit and not fresh and time.monotonic() - hit[1] < 60:
            return hit[0]
        text, code = "", 0
        try:
            r = subprocess.run([inst.exe, "--version"], capture_output=True, text=True, timeout=60, env=_env(inst.env))
            text, code = (r.stdout or "") + (r.stderr or ""), r.returncode
        except OSError as e:
            text, code = str(e), 127
        except subprocess.SubprocessError as e:
            text, code = str(e), -1
        why = explain(text, code) if code else ""
        if why:
            log.warning("OpenSCAD %s can't start (%s): %s", inst.exe, code, text[-1000:])
        self._problems[inst.exe] = (why, time.monotonic())
        return why

    # ------------------------------------------------------------ installing
    async def install(self, client: httpx.AsyncClient | None = None):
        """Download the newest official snapshot for this computer, check its SHA-256 and unpack it."""
        if self._lock.locked():
            raise OpenScadError(tr("OpenSCAD is already being installed"))
        async with self._lock:
            st = self.install_state
            st.update(running=True, step="download", percent=0, error="")
            own = client is None
            client = client or httpx.AsyncClient(timeout=httpx.Timeout(60, read=120), follow_redirects=True,
                                                 headers={"User-Agent": "Spoolmill"})
            try:
                ok, reason = check_platform()
                if not ok:
                    raise OpenScadError(reason)
                if not (system_key()[0] == "linux" and await self._install_apt()):
                    await self._install_download(client)
                self._flags.clear()
                self._versions.clear()
                self._problems.clear()
                inst = self.find(fresh=True)
                if not inst:
                    raise OpenScadError(tr("The download didn't contain OpenSCAD"))
                why = await asyncio.to_thread(self.problem, inst, True)
                if why:
                    raise OpenScadError(why)
                st.update(step="done")
            except OpenScadError as e:
                st.update(error=str(e))
                raise
            except (httpx.HTTPError, OSError, zipfile.BadZipFile, subprocess.SubprocessError) as e:
                log.exception("OpenSCAD install failed")
                st.update(error=tr("Couldn't install OpenSCAD: {e}", e=str(e) or type(e).__name__))
                raise OpenScadError(st["error"]) from e
            finally:
                st["running"] = False
                if own:
                    await client.aclose()

    async def _install_apt(self) -> bool:
        """Linux: install the package openscad-nightly from OpenSCAD's apt repository through Spoolmill's root
        helper (packaging/osupdate). False when this computer has no helper that can (old install, not apt)."""
        from ..osupdate import helper as H
        if not H.command():
            return False
        self.install_state.update(step="apt", percent=0)
        try:
            await H.call("openscad", timeout=2400)
        except H.HelperError as e:
            if e.code in ("no_helper", "no_sudo", "unknown_command", "no_apt", "arch", "unsupported_os"):
                log.info("OpenSCAD: no apt install through the helper (%s %s)", e.code, e.detail)
                return False
            raise OpenScadError(tr("Couldn't install OpenSCAD: {e}", e=e.detail or e.code)) from e
        return True

    async def _install_download(self, client: httpx.AsyncClient):
        """The newest official snapshot for this computer from files.openscad.org, SHA-256 checked, unpacked."""
        st = self.install_state
        st.update(step="download", percent=0)
        if system_key() == ("linux", "aarch64"):
            raise OpenScadError(no_download_text())
        r = await client.get(SNAPSHOTS)
        if r.status_code != 200:
            raise OpenScadError(tr("Couldn't reach openscad.org (HTTP {code})", code=r.status_code))
        name = newest(r.text, system_key())
        if not name:
            raise OpenScadError(tr("openscad.org has no OpenSCAD for this computer right now"))
        r = await client.get(SNAPSHOTS + name + ".sha256")
        sha = parse_sha256(r.text) if r.status_code == 200 else None
        if not sha:
            raise OpenScadError(tr("openscad.org gave no checksum for the download, so it wasn't installed"))
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix="openscad-", dir=self.root))
        try:
            file = tmp / name
            await self._download(client, SNAPSHOTS + name, file, sha)
            st.update(step="unpack", percent=100)
            new = tmp / "openscad"
            await asyncio.to_thread(self._unpack, file, new, PATTERNS[system_key()].match(name).group(1))
            file.unlink(missing_ok=True)
            old = self.root / "openscad-old"
            shutil.rmtree(old, ignore_errors=True)
            if self.own_dir.exists():
                self.own_dir.rename(old)
            new.rename(self.own_dir)
            shutil.rmtree(old, ignore_errors=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    async def _download(self, client: httpx.AsyncClient, url: str, dest: Path, sha: str):
        h = hashlib.sha256()
        async with client.stream("GET", url) as r:
            if r.status_code != 200:
                raise OpenScadError(tr("Couldn't download OpenSCAD (HTTP {code})", code=r.status_code))
            total = int(r.headers.get("content-length") or 0)
            got = 0
            with open(dest, "wb") as fh:
                async for chunk in r.aiter_bytes(1 << 20):
                    fh.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    if total:
                        self.install_state["percent"] = int(got * 100 / total)
        if h.hexdigest() != sha:
            raise OpenScadError(tr("The download was damaged. Try again."))

    def _unpack(self, file: Path, dest: Path, version: str):
        dest.mkdir(parents=True, exist_ok=True)
        low = file.name.lower()
        info: dict = {"version": version}
        if low.endswith(".appimage"):
            _unpack_appimage(file, dest)
            root = dest / "squashfs-root"
            exe = root / "AppRun"
            if not exe.exists():
                exe = next((p for p in root.rglob("openscad") if p.is_file()), None)
            if not exe:
                raise OpenScadError(tr("The download didn't contain OpenSCAD"))
            info.update(exe=str(exe.relative_to(dest)), appdir="squashfs-root")
        elif low.endswith(".zip"):
            with zipfile.ZipFile(file) as z:
                z.extractall(dest)
            exe = next(dest.rglob("openscad.com"), None) or next(dest.rglob("openscad.exe"), None)
            if not exe:
                raise OpenScadError(tr("The download didn't contain OpenSCAD"))
            info["exe"] = str(exe.relative_to(dest))
        elif low.endswith(".dmg"):
            info["exe"] = _unpack_dmg(file, dest)
        else:
            raise OpenScadError(tr("Unknown download type"))
        (dest / "installed.json").write_text(json.dumps(info))

    def remove(self):
        shutil.rmtree(self.own_dir, ignore_errors=True)
        self.find(fresh=True)

    # ------------------------------------------------------------ rendering
    def flags(self, inst: Install) -> list[str]:
        """Use the fast Manifold engine and binary STL where this OpenSCAD knows them (read from --help)."""
        if inst.exe not in self._flags:
            text = ""
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                r = subprocess.run([inst.exe, "--help"], capture_output=True, text=True, timeout=30,
                                   env=_env(inst.env))
                text = (r.stdout or "") + (r.stderr or "")
            out = []
            if "--backend" in text:
                out.append("--backend=manifold")
            elif "manifold" in text.lower():
                out.append("--enable=manifold")
            if "binstl" in text:
                out += ["--export-format", "binstl"]
            self._flags[inst.exe] = out
        return list(self._flags[inst.exe])

    async def render(self, scad: Path, defines: dict[str, str], out: Path, timeout: float = RUN_TIMEOUT_S) -> str:
        """Run OpenSCAD on ``scad`` with ``-D name=value`` for each define; the STL goes to ``out``.
        Returns the tail of OpenSCAD's output."""
        inst = self.find()
        if not inst:
            raise OpenScadError(tr("OpenSCAD isn't installed yet"))
        why = await asyncio.to_thread(self.problem, inst)
        if why:
            raise OpenScadError(why)
        args = [inst.exe, *await asyncio.to_thread(self.flags, inst), "-o", str(out)]
        for k, v in defines.items():
            args += ["-D", f"{k}={v}"]
        args.append(str(scad))
        if os.name == "posix" and shutil.which("nice"):
            args = ["nice", "-n", "10", *args]     # the printers' live connections come first
        log.info("gridfinity: %s", " ".join(args))
        proc = await asyncio.create_subprocess_exec(*args, cwd=str(scad.parent), env=_env(inst.env),
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            text, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
            raise OpenScadError(tr("OpenSCAD took too long and was stopped"))
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            raise
        tail = (text or b"").decode("utf-8", "replace")[-6000:]
        if proc.returncode or not out.exists() or out.stat().st_size < 100:
            log.warning("OpenSCAD failed (code %s) on %s: %s", proc.returncode, scad.name, tail[-2000:])
            self._problems.pop(inst.exe, None)
            raise OpenScadError(explain(tail, proc.returncode))
        return tail


def explain(output: str, code: int | None) -> str:
    low = output.lower()
    if "error while loading shared libraries" in low:
        m = re.search(r"loading shared libraries: (\S+?):", output)
        lib = m.group(1) if m else "?"
        pkg = LINUX_PACKAGES.get(lib)
        if pkg:
            return tr("OpenSCAD is missing a system library ({lib}). On Raspberry Pi OS, Debian or Ubuntu, run: "
                      "sudo apt install {pkg}", lib=lib, pkg=pkg)
        return tr("OpenSCAD is missing a system library ({lib}).", lib=lib)
    if code == 127 or "no such file or directory" in low or "exec format error" in low:
        return tr("OpenSCAD can't start on this computer: {error}", error=_last_line(output) or tr("the program wasn't found"))
    if "parser error" in low:
        return tr("This OpenSCAD is too old for Gridfinity Rebuilt. Let Spoolmill install its own copy instead.")
    for line in reversed(output.splitlines()):
        if line.startswith("ERROR"):
            return tr("OpenSCAD stopped: {error}", error=line[:300])
    line = _last_line(output)
    if line:
        return tr("OpenSCAD couldn't make the model (code {code}): {error}", code=code, error=line)
    return tr("OpenSCAD couldn't make the model (code {code})", code=code)


def _last_line(output: str) -> str:
    """The last line that says something (not OpenSCAD's ECHO/progress lines)."""
    for line in reversed((output or "").splitlines()):
        line = line.strip()
        if line and not line.startswith(("ECHO", "TRACE", "Geometries", "Rendering", "Total rendering", "Top level",
                                         "Vertices", "Halfedges", "Edges", "Facets", "Volumes", "Simple", "Status",
                                         "Genus", "   ")):
            return line[:300]
    return ""


def install_script() -> Path | None:
    """install.sh of this Spoolmill folder (git installs and the Raspberry Pi image), when there is one."""
    p = Path(__file__).resolve().parents[2] / "install.sh"
    return p if p.is_file() else None


def no_download_text() -> str:
    script = install_script()
    if script:
        return tr("OpenSCAD isn't offered as a download for this computer. Run this once in a terminal on it, and "
                  "Spoolmill's installer adds it: sudo {cmd}", cmd=str(script))
    return tr("OpenSCAD isn't offered as a download for this computer. Install the package openscad-nightly from "
              "OpenSCAD's apt repository (see openscad.org/downloads).")


def _env(extra: dict) -> dict:
    env = dict(os.environ)
    env.update(extra)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")   # no screen on a Pi or in Docker
    env.setdefault("LC_ALL", "C")
    return env


def _unpack_appimage(file: Path, dest: Path):
    """Unpack without FUSE: let the AppImage do it, or read its squashfs with unsquashfs."""
    file.chmod(file.stat().st_mode | stat.S_IXUSR)
    try:
        r = subprocess.run([str(file), "--appimage-extract"], cwd=dest, capture_output=True, timeout=900)
        if r.returncode == 0 and (dest / "squashfs-root").is_dir():
            return
    except (OSError, subprocess.SubprocessError):
        pass
    unsq = shutil.which("unsquashfs")
    if not unsq:
        raise OpenScadError(tr("Couldn't unpack OpenSCAD. Install the package squashfs-tools and try again."))
    shutil.rmtree(dest / "squashfs-root", ignore_errors=True)
    subprocess.run([unsq, "-q", "-o", str(appimage_offset(file)), "-d", str(dest / "squashfs-root"), str(file)],
                   check=True, capture_output=True, timeout=900)


def _unpack_dmg(file: Path, dest: Path) -> str:
    mnt = Path(tempfile.mkdtemp(prefix="openscad-dmg-"))
    subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mnt), str(file)],
                   check=True, capture_output=True, timeout=300)
    try:
        app = next(mnt.glob("OpenSCAD*.app"), None)
        if not app:
            raise OpenScadError(tr("The download didn't contain OpenSCAD"))
        subprocess.run(["cp", "-R", str(app), str(dest / "OpenSCAD.app")], check=True, timeout=600)
    finally:
        subprocess.run(["hdiutil", "detach", str(mnt)], capture_output=True, timeout=120)
    return "OpenSCAD.app/Contents/MacOS/OpenSCAD"
