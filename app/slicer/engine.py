"""Finding, installing and running OrcaSlicer's command line.

OrcaSlicer runs as its own program (``orca-slicer --slice ...``); nothing of it is linked into this
process. Where it comes from, in this order:

1. the path the owner typed in (setting ``slicer.path``),
2. our own copy in ``<data>/slicer/orca`` (installed from the official release with one click),
3. an OrcaSlicer already on the computer (PATH, /Applications, Program Files, Flatpak).

Official builds of the pinned version exist for Linux x86_64 and ARM64 (Raspberry Pi 4/5), Windows x64/ARM64
and macOS. The Linux builds need glibc 2.38 or newer (Raspberry Pi OS Trixie, Debian 13, Ubuntu 24.04);
``check_platform()`` says plainly when a computer can't run it.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from ..i18n import tr

log = logging.getLogger(__name__)

ORCA_VERSION = "2.5.3"
RELEASE = f"https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v{ORCA_VERSION}/"
# (system, machine) -> (file name, sha256, size in MB). Hashes checked against the downloads on 2026-12-07.
ASSETS = {
    ("linux", "x86_64"): (f"OrcaSlicer_Linux_AppImage_Ubuntu2404_V{ORCA_VERSION}.AppImage",
                          "9f267beb0d6264d0326c888616d2a5a81461acb847de1c44a5a3178b3049b89a", 201),
    ("linux", "aarch64"): (f"OrcaSlicer_Linux_AppImage_Ubuntu2404_aarch64_V{ORCA_VERSION}.AppImage",
                           "c81ccb6553e92d138d3a67e887029cf82f7f68c44df7a6c9fea9eb0675f53810", 197),
    ("windows", "x86_64"): (f"OrcaSlicer_Windows_V{ORCA_VERSION}_x64_portable.zip",
                            "b584b648c650e317fa506490317a57f38d1cf9b71d94656c717ce8ed395ea5e2", 202),
    ("windows", "aarch64"): (f"OrcaSlicer_Windows_V{ORCA_VERSION}_arm64_portable.zip",
                             "a5ec688b22de39c0e5b1a5147a03e9adf4a8404c490ba1fe486759364b29e785", 185),
    ("darwin", "any"): (f"OrcaSlicer_Mac_universal_V{ORCA_VERSION}.dmg",
                        "7bc16298bf452f6c497e639c7e87d7f91725c0758ba97828fb48282a129af7bc", 365),
}
MIN_GLIBC = (2, 38)
FLATPAK_IDS = ("com.orcaslicer.OrcaSlicer", "io.github.softfever.OrcaSlicer")
# Shared libraries the Linux build takes from the system, and the Debian/Ubuntu/Pi OS package for each.
LINUX_PACKAGES = {
    "libGL.so.1": "libgl1", "libEGL.so.1": "libegl1", "libGLX.so.0": "libglx0", "libOpenGL.so.0": "libopengl0",
    "libGLU.so.1": "libglu1-mesa", "libgtk-3.so.0": "libgtk-3-0t64", "libgdk-3.so.0": "libgtk-3-0t64",
    "libwebkit2gtk-4.1.so.0": "libwebkit2gtk-4.1-0", "libjavascriptcoregtk-4.1.so.0": "libjavascriptcoregtk-4.1-0",
    "libsoup-3.0.so.0": "libsoup-3.0-0", "libgstreamer-1.0.so.0": "libgstreamer1.0-0",
    "libgstvideo-1.0.so.0": "libgstreamer-plugins-base1.0-0", "libsecret-1.so.0": "libsecret-1-0",
    "libSM.so.6": "libsm6", "libICE.so.6": "libice6", "libX11.so.6": "libx11-6", "libXext.so.6": "libxext6",
    "libxkbcommon.so.0": "libxkbcommon0", "libwayland-egl.so.1": "libwayland-egl1",
    "libwayland-client.so.0": "libwayland-client0", "libwayland-server.so.0": "libwayland-server0",
    "libdbus-1.so.3": "libdbus-1-3", "libfontconfig.so.1": "libfontconfig1",
}
# The same list for install.sh and the Dockerfile (Debian 13 / Ubuntu 24.04 names).
APT_PACKAGES = ("libgl1 libegl1 libopengl0 libglu1-mesa libgtk-3-0t64 libwebkit2gtk-4.1-0 libsoup-3.0-0 "
                "libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 libsecret-1-0 libsm6 libice6 libxkbcommon0 "
                "libwayland-egl1 libfontconfig1")


class SlicerError(Exception):
    """A slicing or install problem, already in the user's words (via tr())."""


def system_key() -> tuple[str, str]:
    sysname = platform.system().lower()
    mach = platform.machine().lower()
    mach = {"amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64", "armv8": "aarch64"}.get(mach, mach)
    if sysname == "darwin":
        return "darwin", "any"
    return sysname, mach


def glibc_version() -> tuple[int, int] | None:
    try:
        name, ver = platform.libc_ver()
    except OSError:
        return None
    if name != "glibc" or not ver:
        return None
    m = re.match(r"(\d+)\.(\d+)", ver)
    return (int(m.group(1)), int(m.group(2))) if m else None


def memory_mb() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def check_platform() -> tuple[bool, str]:
    """Can this computer run our own copy of OrcaSlicer? (ok, reason in the user's words)."""
    key = system_key()
    if key[0] == "linux" and key[1] in ("armv7l", "armv6l", "armhf", "i686", "i386"):
        return False, tr("OrcaSlicer needs a 64-bit system. On a Raspberry Pi, install the 64-bit Raspberry Pi OS.")
    if key not in ASSETS:
        return False, tr("OrcaSlicer has no version for this computer ({system}).", system=f"{key[0]} {key[1]}")
    if key[0] == "linux":
        g = glibc_version()
        if g is not None and g < MIN_GLIBC:
            return False, tr("This system is too old for OrcaSlicer {version}. It needs Raspberry Pi OS Trixie, "
                             "Debian 13 or Ubuntu 24.04 or newer.", version=ORCA_VERSION)
    return True, ""


@dataclass
class Install:
    """A runnable OrcaSlicer."""
    kind: str                       # own | path | custom | flatpak
    cmd: list[str]                  # program (and arguments) before ours
    profiles: str | None = None     # resources/profiles folder, when we know it
    version: str = ""
    home: str = ""                  # where it lives, for the settings page
    env: dict = field(default_factory=dict)


def _version_from(path: str) -> str:
    m = re.search(r"(\d+\.\d+\.\d+)", path or "")
    return m.group(1) if m else ""


class Engine:
    def __init__(self, data_dir: Path, get_setting=None):
        self.root = Path(data_dir).resolve() / "slicer"  # absolute: the program runs in another working folder
        self.own_dir = self.root / "orca"
        self.work = self.root / "work"
        self._setting = get_setting or (lambda key, default=None: default)
        self._found: Install | None = None
        self._found_at = 0.0
        self.install_state: dict = {"running": False, "step": "", "percent": 0, "error": ""}
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ finding
    def _own(self) -> Install | None:
        info_file = self.own_dir / "installed.json"
        if not info_file.exists():
            return None
        try:
            info = json.loads(info_file.read_text())
        except ValueError:
            return None
        exe = self.own_dir / info.get("exe", "")
        if not exe.exists():
            return None
        res = self.own_dir / info.get("resources", "")
        env = {}
        if info.get("appdir"):
            env["APPDIR"] = str(self.own_dir / info["appdir"])
        return Install("own", [str(exe)], str(res / "profiles") if res.exists() else None,
                       info.get("version", ""), str(self.own_dir), env)

    @staticmethod
    def _from_exe(exe: str, kind: str) -> Install:
        p = Path(exe).resolve()
        profiles = None
        for cand in (p.parent.parent / "resources" / "profiles",                        # AppImage dir / Linux packages
                     p.parent / "resources" / "profiles",                               # Windows
                     p.parent.parent / "Resources" / "profiles",                        # macOS .app
                     p.parent.parent / "share" / "OrcaSlicer" / "profiles",
                     p.parent.parent / "share" / "orca-slicer" / "resources" / "profiles",
                     Path("/usr/share/orca-slicer/resources/profiles"),
                     Path("/opt/orca-slicer/resources/profiles")):
            if cand.is_dir():
                profiles = str(cand)
                break
        return Install(kind, [str(p)], profiles, _version_from(str(p)), str(p.parent))

    def _system(self) -> Install | None:
        for name in ("orca-slicer", "orcaslicer", "OrcaSlicer"):
            exe = shutil.which(name)
            if exe:
                return self._from_exe(exe, "path")
        cands = []
        if sys.platform == "darwin":
            cands = ["/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer",
                     str(Path.home() / "Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer")]
        elif os.name == "nt":
            for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")):
                if base:
                    cands.append(str(Path(base) / "OrcaSlicer" / "orca-slicer.exe"))
        else:
            cands = ["/opt/OrcaSlicer/bin/orca-slicer", "/opt/orca-slicer/bin/orca-slicer", "/usr/local/bin/orca-slicer"]
        for c in cands:
            if Path(c).exists():
                return self._from_exe(c, "path")
        flatpak = shutil.which("flatpak")
        if flatpak:
            for app_id in FLATPAK_IDS:
                try:
                    r = subprocess.run([flatpak, "info", app_id], capture_output=True, text=True, timeout=10)
                except (OSError, subprocess.SubprocessError):
                    break
                if r.returncode == 0:
                    m = re.search(r"Version:\s*(\S+)", r.stdout)
                    return Install("flatpak", [flatpak, "run", "--command=orca-slicer",
                                               f"--filesystem={self.root}", app_id],
                                   None, m.group(1) if m else "", app_id)
        return None

    def find(self, fresh: bool = False) -> Install | None:
        if not fresh and self._found_at and time.monotonic() - self._found_at < 30:
            return self._found
        found = None
        custom = (self._setting("slicer.path", "") or "").strip()
        if custom and Path(custom).exists():
            found = self._from_exe(custom, "custom")
        found = found or self._own() or self._system()
        self._found, self._found_at = found, time.monotonic()
        return found

    def status(self) -> dict:
        inst = self.find()
        ok, reason = check_platform()
        key = system_key()
        asset = ASSETS.get(key)
        return {
            "installed": inst is not None, "kind": inst.kind if inst else None,
            "version": inst.version if inst else "", "where": inst.home if inst else "",
            "pinned": ORCA_VERSION, "can_install": ok, "reason": reason,
            "download_mb": asset[2] if asset else None, "memory_mb": memory_mb(),
            "system": f"{platform.system()} {platform.machine()}",
            "docker": os.environ.get("SPOOLMILL_INSTALL") == "docker",
            "install": dict(self.install_state),
        }

    # ------------------------------------------------------------ installing
    async def install(self, client: httpx.AsyncClient | None = None):
        """Download the official build for this computer, check its hash and unpack it into our folder."""
        if self._lock.locked():
            raise SlicerError(tr("OrcaSlicer is already being installed"))
        async with self._lock:
            st = self.install_state
            st.update(running=True, step="download", percent=0, error="")
            try:
                ok, reason = check_platform()
                if not ok:
                    raise SlicerError(reason)
                name, sha, _ = ASSETS[system_key()]
                self.root.mkdir(parents=True, exist_ok=True)
                tmp = Path(tempfile.mkdtemp(prefix="orca-", dir=self.root))
                try:
                    file = tmp / name
                    await self._download(RELEASE + name, file, sha, client)
                    st.update(step="unpack", percent=100)
                    new = tmp / "orca"
                    await asyncio.to_thread(self._unpack, file, new)
                    file.unlink(missing_ok=True)
                    old = self.root / "orca-old"
                    shutil.rmtree(old, ignore_errors=True)
                    if self.own_dir.exists():
                        self.own_dir.rename(old)
                    new.rename(self.own_dir)
                    shutil.rmtree(old, ignore_errors=True)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
                self.find(fresh=True)
                st.update(step="done")
            except SlicerError as e:
                st.update(error=str(e))
                raise
            except (httpx.HTTPError, OSError, zipfile.BadZipFile, subprocess.SubprocessError) as e:
                log.exception("OrcaSlicer install failed")
                st.update(error=tr("Couldn't install OrcaSlicer: {e}", e=str(e) or type(e).__name__))
                raise SlicerError(st["error"]) from e
            finally:
                st["running"] = False

    async def _download(self, url: str, dest: Path, sha: str, client: httpx.AsyncClient | None):
        own = client is None
        client = client or httpx.AsyncClient(timeout=httpx.Timeout(60, read=120), follow_redirects=True)
        h = hashlib.sha256()
        try:
            async with client.stream("GET", url) as r:
                if r.status_code != 200:
                    raise SlicerError(tr("Couldn't download OrcaSlicer (HTTP {code})", code=r.status_code))
                total = int(r.headers.get("content-length") or 0)
                got = 0
                with open(dest, "wb") as fh:
                    async for chunk in r.aiter_bytes(1 << 20):
                        fh.write(chunk)
                        h.update(chunk)
                        got += len(chunk)
                        if total:
                            self.install_state["percent"] = int(got * 100 / total)
        finally:
            if own:
                await client.aclose()
        if sha and h.hexdigest() != sha:
            raise SlicerError(tr("The download was damaged. Try again."))

    def _unpack(self, file: Path, dest: Path):
        dest.mkdir(parents=True, exist_ok=True)
        low = file.name.lower()
        if low.endswith(".appimage"):
            self._unpack_appimage(file, dest)
            info = {"exe": "squashfs-root/bin/orca-slicer", "resources": "squashfs-root/resources",
                    "appdir": "squashfs-root"}
            # AppRun picks the right bundled libraries; use it when it is there
            if (dest / "squashfs-root" / "AppRun").exists():
                info["exe"] = "squashfs-root/AppRun"
        elif low.endswith(".zip"):
            with zipfile.ZipFile(file) as z:
                z.extractall(dest)
            exe = next(dest.rglob("orca-slicer.exe"), None)
            if not exe:
                raise SlicerError(tr("The download didn't contain OrcaSlicer"))
            rel = exe.relative_to(dest)
            info = {"exe": str(rel), "resources": str(rel.parent / "resources")}
        elif low.endswith(".dmg"):
            self._unpack_dmg(file, dest)
            info = {"exe": "OrcaSlicer.app/Contents/MacOS/OrcaSlicer", "resources": "OrcaSlicer.app/Contents/Resources"}
        else:
            raise SlicerError(tr("Unknown download type"))
        info["version"] = ORCA_VERSION
        (dest / "installed.json").write_text(json.dumps(info))

    @staticmethod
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
            raise SlicerError(tr("Couldn't unpack OrcaSlicer. Install the package squashfs-tools and try again."))
        offset = appimage_offset(file)
        shutil.rmtree(dest / "squashfs-root", ignore_errors=True)
        subprocess.run([unsq, "-q", "-o", str(offset), "-d", str(dest / "squashfs-root"), str(file)],
                       check=True, capture_output=True, timeout=900)

    @staticmethod
    def _unpack_dmg(file: Path, dest: Path):
        mnt = Path(tempfile.mkdtemp(prefix="orca-dmg-"))
        subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mnt), str(file)],
                       check=True, capture_output=True, timeout=300)
        try:
            subprocess.run(["cp", "-R", str(mnt / "OrcaSlicer.app"), str(dest)], check=True, timeout=600)
        finally:
            subprocess.run(["hdiutil", "detach", str(mnt)], capture_output=True, timeout=120)

    def remove(self):
        shutil.rmtree(self.own_dir, ignore_errors=True)
        self.find(fresh=True)

    def missing_libraries(self) -> list[str]:
        """Linux: system libraries our copy can't find (empty when all is well or we can't tell)."""
        inst = self.find()
        if not inst or inst.kind != "own" or not sys.platform.startswith("linux") or not shutil.which("ldd"):
            return []
        appdir = Path(inst.env.get("APPDIR", ""))
        binary = appdir / "bin" / "orca-slicer"
        if not binary.exists():
            return []
        env = dict(os.environ)
        env["LD_LIBRARY_PATH"] = f"{appdir / 'lib' / 'orca-runtime'}:{appdir / 'bin'}"
        try:
            r = subprocess.run(["ldd", str(binary)], capture_output=True, text=True, timeout=30, env=env)
        except (OSError, subprocess.SubprocessError):
            return []
        return sorted({m.group(1) for m in re.finditer(r"^\s*(\S+)\s*=>\s*not found", r.stdout, re.M)})

    # ------------------------------------------------------------ slicing
    def _data_dir(self, inst: Install) -> Path:
        """OrcaSlicer's own settings folder for our runs (never the owner's desktop OrcaSlicer settings)."""
        d = self.root / "orca-data"
        (d / "user" / "default").mkdir(parents=True, exist_ok=True)
        system = d / "system"
        if inst.profiles and Path(inst.profiles).is_dir():
            target = Path(inst.profiles).resolve()
            current = system.resolve() if system.is_symlink() else None
            if current != target:
                if system.is_symlink() or system.is_file():
                    system.unlink()
                elif system.is_dir():
                    shutil.rmtree(system, ignore_errors=True)
                try:
                    system.symlink_to(target, target_is_directory=True)
                except OSError:  # Windows without symlink rights: copy the presets once
                    shutil.copytree(target, system, dirs_exist_ok=True)
        return d

    def write_presets(self, inst: Install, job: str, machine: str, process: str, filaments: list[str],
                      overrides: dict | None = None) -> tuple[list[str], list[str], Path]:
        """Small user presets that inherit OrcaSlicer's own presets, with our changes on top.

        OrcaSlicer resolves ``inherits`` for user presets in its settings folder, so the files go there.
        Returns (settings files, filament files, the folder to clean up afterwards)."""
        data = self._data_dir(inst)
        base = data / "user" / "default"
        tag = f"Spoolmill {job}"
        ov = overrides or {}
        made = []

        def write(kind: str, name: str, body: dict) -> str:
            folder = base / kind
            folder.mkdir(parents=True, exist_ok=True)
            p = folder / f"{name}.json"
            p.write_text(json.dumps(body, indent=1))
            made.append(p)
            return str(p)
        m_name, p_name = f"{tag} printer", f"{tag} quality"
        mach = write("machine", m_name, {"type": "machine", "name": m_name, "from": "User", "inherits": machine,
                                         "printer_settings_id": m_name, **ov.get("machine", {})})
        proc = write("process", p_name, {"type": "process", "name": p_name, "from": "User", "inherits": process,
                                         "print_settings_id": p_name, "compatible_printers": [],
                                         **ov.get("process", {})})
        fils = []
        for i, f in enumerate(filaments or []):
            f_name = f"{tag} filament {i + 1}"
            fils.append(write("filament", f_name, {"type": "filament", "name": f_name, "from": "User", "inherits": f,
                                                   "filament_settings_id": [f_name], "compatible_printers": [],
                                                   **ov.get("filament", {})}))
        return [mach, proc], fils, data

    @staticmethod
    def cleanup_presets(paths: list[str]):
        for p in paths:
            with contextlib.suppress(OSError):
                Path(p).unlink()
                info = Path(p).with_suffix(".info")
                if info.exists():
                    info.unlink()

    async def run(self, inst: Install, args: list[str], cwd: Path, timeout: float, progress=None) -> tuple[int, str]:
        """Run OrcaSlicer with ``args``; returns (exit code, the tail of its output). ``progress(percent, text)``
        gets OrcaSlicer's own progress where it can report it (Linux/macOS)."""
        env = dict(os.environ)
        env.update(inst.env)
        env.setdefault("LC_ALL", "C")
        pipe = None
        reader = None
        if progress and os.name == "posix" and inst.kind != "flatpak":
            pipe = cwd / "progress.pipe"
            with contextlib.suppress(OSError):
                pipe.unlink()
            try:
                os.mkfifo(pipe)
                fd = os.open(pipe, os.O_RDONLY | os.O_NONBLOCK)
                args = [*args, "--pipe", str(pipe)]
                reader = asyncio.create_task(_read_progress(fd, progress))
            except OSError:
                pipe = None
        cmd = [*inst.cmd, *args]
        if os.name == "posix" and shutil.which("nice"):
            cmd = ["nice", "-n", "10", *cmd]     # the printers' live connections come first
        log.info("slicing: %s", " ".join(cmd))
        proc = await asyncio.create_subprocess_exec(*cmd, cwd=str(cwd), env=env, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
            raise SlicerError(tr("Slicing took too long and was stopped"))
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            raise
        finally:
            if reader:
                reader.cancel()
                with contextlib.suppress(BaseException):
                    await reader
            if pipe:
                with contextlib.suppress(OSError):
                    pipe.unlink()
        text = (out or b"").decode("utf-8", "replace")
        return proc.returncode or 0, text[-6000:]


async def _read_progress(fd: int, progress):
    buf = b""
    try:
        while True:
            await asyncio.sleep(0.4)
            try:
                chunk = os.read(fd, 65536)
            except BlockingIOError:
                continue
            except OSError:
                return
            if not chunk:
                continue
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for line in lines:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                with contextlib.suppress(Exception):
                    progress(int(j.get("total_percent") or 0), j.get("message") or j.get("warning") or "")
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


def appimage_offset(path: Path) -> int:
    """Where the squashfs starts in a type-2 AppImage: right after the ELF runtime (section headers end)."""
    with open(path, "rb") as fh:
        head = fh.read(64)
    if head[:4] != b"\x7fELF":
        raise SlicerError(tr("The download isn't an AppImage"))
    if head[4] == 2:   # 64-bit
        shoff, = struct.unpack_from("<Q", head, 0x28)
        shentsize, shnum = struct.unpack_from("<HH", head, 0x3A)
    else:
        shoff, = struct.unpack_from("<I", head, 0x20)
        shentsize, shnum = struct.unpack_from("<HH", head, 0x2E)
    return shoff + shentsize * shnum


def result_json(folder: Path) -> dict:
    """OrcaSlicer's result.json (Linux only): return code, error text, per-plate warnings."""
    try:
        return json.loads((folder / "result.json").read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}


# OrcaSlicer's exit codes (src/OrcaSlicer.hpp) that the owner can act on.
EXIT_TEXT = {
    -3: "The file to slice wasn't found",
    -5: "OrcaSlicer couldn't use the chosen printer, quality or filament",
    -6: "The model file couldn't be read",
    -14: "OrcaSlicer ran out of memory. Try a simpler model or a computer with more memory",
    -15: "This project file can't be moved to another printer",
    -16: "This project file doesn't fit the chosen printer",
    -17: "The quality in the project file doesn't fit the chosen printer",
    -20: "The chosen printer's plate is smaller than the project's",
    -21: "The models couldn't be arranged on the plate",
    -24: "The project was made with a newer slicer",
    -50: "Nothing to slice: the model is too big for the printer, or the plate is empty",
    -52: "Part of the model is outside the plate",
    -58: "Slicing took too long",
    -59: "The model has too many details to slice",
    -62: "The filaments need too different temperatures",
    -64: "Objects on the plate collide",
    -100: "Slicing failed. Open the file in OrcaSlicer to see why",
}


def explain_exit(code: int, output: str, result: dict) -> str:
    """A short reason in the user's language, with OrcaSlicer's own words when it gave any."""
    if code < 0 or code > 127:
        signed = code if code < 0 else code - 256
    else:
        signed = -code if code else 0
    text = tr(EXIT_TEXT[signed]) if signed in EXIT_TEXT else ""
    detail = (result.get("error_string") or "").strip()
    if not detail:
        lines = [x.strip() for x in output.splitlines() if x.strip() and not x.startswith("[")]
        for x in reversed(lines):
            if re.search(r"error|fail|not|can't|cannot|invalid", x, re.I):
                detail = x[:300]
                break
    low = output.lower()
    if "error while loading shared libraries" in low:
        m = re.search(r"loading shared libraries: (\S+?):", output)
        return tr("OrcaSlicer is missing a system library ({lib}). See Settings → Slicer.", lib=m.group(1) if m else "?")
    if "glibc_" in low and "not found" in low:
        return tr("This system is too old for OrcaSlicer {version}. It needs Raspberry Pi OS Trixie, "
                  "Debian 13 or Ubuntu 24.04 or newer.", version=ORCA_VERSION)
    if signed == 0 and not text:
        text = tr("Slicing failed")
    if detail and detail.lower() not in text.lower():
        return f"{text or tr('Slicing failed')}: {detail}"
    return text or tr("Slicing failed (code {code})", code=code)
