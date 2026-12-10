"""One-click update for installs that are a git clone (install.sh, Raspberry Pi, manual clone) and for the
Windows installer.

check()    git fetch, then how many commits are new upstream and what they say
update()   backup -> fast-forward to upstream -> pip install if requirements.txt changed
           -> import check of the new code -> restart. Any failure goes back to the old commit.
rollback() back to the commit before the last update, then restart

Windows (``update_windows``): backup -> download Spoolmill-Setup-<v>.exe from the latest release -> check its SHA-256
against the digest GitHub keeps for the asset (or a ``.sha256`` file beside it) -> hand it to ``update.ps1``, which
runs it silently as its own scheduled task (the installer stops this process, replaces the files and starts the new
version). The next start reads the outcome (``finish_pending``).

Docker installs update from the host (``./update.sh``); the page shows how.
"""
from __future__ import annotations

import ast
import hashlib
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from .. import __version__
from ..i18n import tr

ROOT = Path(__file__).resolve().parents[2]
STATE_FILE = "update-state.json"
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "echo", "LC_ALL": "C"}


class UpdateError(Exception):
    """Shown to the user as-is."""


class LoginNeeded(UpdateError):
    """The repository is private and git has no login for it: the page asks for one."""


PACKAGED = ("package", "windows", "macos")   # .deb/.rpm, Windows installer, Mac installer: update = newer installer
RELEASES_URL = "https://github.com/Nielsen2211/printfarm/releases/latest"
RELEASES_API = "https://api.github.com/repos/Nielsen2211/printfarm/releases/latest"
ONE_CLICK = ("git", "windows")             # installs that update themselves with "Update now"
SETUP_RE = re.compile(r"^Spoolmill-Setup-(\d+(?:\.\d+)*)\.exe$")
SETUP_MAX = 600 * 1024 * 1024              # the installer is ~40 MB; refuse anything absurd
RESULT_FILE = "windows-update-result.json"   # written by update.ps1 when the installer fails
PENDING_GIVE_UP_S = 20 * 60


def version_tuple(v: str) -> tuple[int, ...]:
    """'v0.10.2' -> (0, 10, 2); anything after the numbers (-beta) is ignored."""
    out = []
    for part in str(v).strip().lstrip("vV").split("."):
        digits = "".join(itertools.takewhile(str.isdigit, part))
        if not digits:
            break
        out.append(int(digits))
    return tuple(out)


def newer(latest: str, current: str) -> bool:
    a, b = version_tuple(latest), version_tuple(current)
    return bool(a) and a > b


def install_kind(root: Path = ROOT) -> str:
    kind = os.environ.get("SPOOLMILL_INSTALL", "")
    if kind in PACKAGED:
        return kind
    if kind == "docker" or Path("/.dockerenv").exists():
        return "docker"
    if (root / ".git").exists():
        return "git"
    return "manual"


def _version_of(source: str) -> str | None:
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "__version__" for t in node.targets):
            return ast.literal_eval(node.value)
    return None


class Updater:
    def __init__(self, data_dir: Path, root: Path = ROOT, kind: str | None = None):
        self.root = Path(root)
        self.data_dir = Path(data_dir)
        self.kind = kind or install_kind(self.root)
        self.status: dict = {"state": "idle"}   # idle | checking | updating | restarting | failed
        self.last_check: dict | None = None
        self.pip: Callable[[], None] = self._pip_install
        self.login_needed = False
        self.urlopen = urllib.request.urlopen   # tests replace this
        self.launch: Callable[[Path], None] = self._launch_installer   # tests replace this

    # ---- git helpers ----------------------------------------------------
    def git(self, *args: str, timeout: int = 120) -> str:
        try:
            r = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, timeout=timeout,
                               env={**os.environ, **GIT_ENV})
        except FileNotFoundError:
            raise UpdateError(tr("git is not installed on the server."))
        except subprocess.TimeoutExpired:
            raise UpdateError(tr("GitHub did not answer. Check the internet connection and try again."))
        if r.returncode != 0:
            err = self._explain(r.stderr.strip() or r.stdout.strip())
            self.login_needed = isinstance(err, LoginNeeded)
            raise err if isinstance(err, UpdateError) else UpdateError(err)
        return r.stdout.rstrip()  # keep leading spaces: "git status --porcelain" needs them

    @staticmethod
    def _explain(err: str) -> "str | LoginNeeded":
        low = err.lower()
        if "could not read username" in low or "authentication" in low or "terminal prompts disabled" in low \
                or "403" in low or "repository not found" in low:
            return LoginNeeded(tr("GitHub wants a login because the code is in a private repository. "
                                  "Type your GitHub login below once, and Spoolmill remembers it."))
        if "could not resolve host" in low or "unable to access" in low or "network" in low:
            return tr("The server cannot reach GitHub. Check the internet connection and try again.")
        if "dubious ownership" in low:
            return tr("git does not trust the Spoolmill folder (wrong owner). Run ./install.sh again as the same user as the service.")
        if "no upstream" in low or "no such branch" in low:
            return tr("The folder does not follow a branch on GitHub. Run 'git branch -u origin/main' in the Spoolmill folder.")
        return tr("git failed: {error}", error=err.splitlines()[-1]) if err else tr("git failed.")

    def save_login(self, username: str, token: str) -> None:
        """Remember a GitHub login (user name + token) for this folder, like install.sh does, then test it."""
        if self.kind != "git":
            raise UpdateError(tr("One-click update works when Spoolmill was installed with install.sh or git."))
        username, token = username.strip(), token.strip()
        if not username or not token or any(c in username + token for c in "\n\r\0"):
            raise UpdateError(tr("Type your GitHub user name and a token."))
        self.git("config", "credential.helper", "store", timeout=10)
        try:
            r = subprocess.run(["git", "credential", "approve"], cwd=self.root, text=True, capture_output=True,
                               input=f"protocol=https\nhost=github.com\nusername={username}\npassword={token}\n\n",
                               timeout=10, env={**os.environ, **GIT_ENV})
        except (FileNotFoundError, subprocess.TimeoutExpired):
            raise UpdateError(tr("git is not installed on the server."))
        if r.returncode != 0:
            raise UpdateError(tr("git failed: {error}", error=(r.stderr.strip().splitlines() or ["?"])[-1]))
        try:
            self.git("fetch", "--quiet")
        except LoginNeeded:
            # wrong token: forget it again, so git does not keep sending it
            subprocess.run(["git", "credential", "reject"], cwd=self.root, text=True, capture_output=True, timeout=10,
                           input=f"protocol=https\nhost=github.com\nusername={username}\n\n", env={**os.environ, **GIT_ENV})
            raise UpdateError(tr("GitHub did not accept that login. Check the user name, and that the token can read the repository."))
        self.login_needed = False

    def head(self) -> str:
        return self.git("rev-parse", "HEAD")

    def current(self) -> dict:
        out = {"version": __version__, "install": self.kind, "one_click": self.kind in ONE_CLICK, "commit": None,
               "branch": None, "committed_at": None, "login_needed": self.login_needed, "releases_url": RELEASES_URL}
        if self.kind == "git":
            try:
                c, ct, br = self.git("log", "-1", "--format=%h%x1f%ct%x1f%D", timeout=10).split("\x1f")
                out.update(commit=c, committed_at=int(ct),
                           branch=self.git("rev-parse", "--abbrev-ref", "HEAD", timeout=10))
            except (UpdateError, ValueError):
                pass
        return out

    # ---- state that survives the restart -----------------------------------
    def load_state(self) -> dict:
        try:
            return json.loads((self.data_dir / STATE_FILE).read_text())
        except (OSError, ValueError):
            return {}

    def save_state(self, **values):
        st = {**self.load_state(), **values}
        (self.data_dir / STATE_FILE).write_text(json.dumps(st))

    # ---- check ---------------------------------------------------------------
    def check(self) -> dict:
        if self.kind != "git":
            raise UpdateError(tr("One-click update works when Spoolmill was installed with install.sh or git."))
        self.git("fetch", "--quiet", "--prune")
        upstream = self.git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", timeout=10)
        behind = int(self.git("rev-list", "--count", "HEAD..@{u}", timeout=10) or 0)
        ahead = int(self.git("rev-list", "--count", "@{u}..HEAD", timeout=10) or 0)
        changes = []
        if behind:
            log = self.git("log", "--no-merges", "--format=%h%x1f%s%x1f%ct", "-n", "40", "HEAD..@{u}", timeout=10)
            for line in log.splitlines():
                h, s, ct = line.split("\x1f")
                changes.append({"commit": h, "title": s, "at": int(ct)})
        try:
            new_version = _version_of(self.git("show", "@{u}:app/__init__.py", timeout=10))
        except (UpdateError, SyntaxError, ValueError):
            new_version = None
        dirty = [ln[3:] for ln in self.git("status", "--porcelain", "--untracked-files=no", timeout=10).splitlines()]
        self.last_check = {
            "checked_at": time.time(), "available": behind > 0, "behind": behind, "ahead": ahead,
            "upstream": upstream, "new_version": new_version or __version__, "changes": changes,
            "blocked": self._blocked(ahead, dirty), "dirty": dirty,
        }
        return self.last_check

    @staticmethod
    def _blocked(ahead: int, dirty: list[str]) -> str | None:
        if dirty:
            return tr("Some Spoolmill files were changed on the server ({files}), so an update could overwrite your "
                      "changes. Run 'git stash' in the Spoolmill folder, or ask for help.", files=", ".join(dirty[:3]))
        if ahead:
            return tr("The server has its own changes that are not on GitHub. Update with 'git pull' in the Spoolmill folder.")
        return None

    def check_release(self) -> dict:
        """Installs that are not a git clone (installers, Docker): is there a newer release on GitHub?"""
        try:
            req = urllib.request.Request(RELEASES_API, headers={"Accept": "application/vnd.github+json",
                                                                "User-Agent": "Spoolmill-update-check"})
            with self.urlopen(req, timeout=20) as r:
                rel = json.loads(r.read(1_000_000))
        except urllib.error.HTTPError as e:
            if e.code == 404:   # no release published yet
                rel = None
            else:
                raise UpdateError(tr("GitHub did not answer. Check the internet connection and try again."))
        except (OSError, ValueError):
            raise UpdateError(tr("The server cannot reach GitHub. Check the internet connection and try again."))
        tag = (rel or {}).get("tag_name") or ""
        available = bool(tag) and newer(tag, __version__)
        installer, blocked = None, None
        if self.kind == "windows" and available:
            installer = self._setup_asset(rel, tag)
            if not installer:
                blocked = tr("The new version has no Windows installer yet (GitHub builds it in a few minutes after "
                             "the release). Try again soon.")
        notes = [ln.strip().lstrip("-*• ").strip() for ln in ((rel or {}).get("body") or "").splitlines()]
        notes = [n for n in notes if n and not n.startswith("#")][:20]
        self.last_check = {
            "checked_at": time.time(), "available": available, "release": True,
            "new_version": tag.lstrip("vV") or __version__, "url": (rel or {}).get("html_url") or RELEASES_URL,
            "changes": [{"commit": "", "title": n, "at": 0} for n in notes], "behind": 0, "ahead": 0,
            "blocked": blocked, "dirty": [], "installer": installer,
        }
        return self.last_check

    @staticmethod
    def _setup_asset(rel: dict, tag: str) -> dict | None:
        """The Windows installer of this release and where its SHA-256 comes from."""
        assets = {a.get("name"): a for a in rel.get("assets") or [] if isinstance(a, dict)}
        for name, a in assets.items():
            m = SETUP_RE.match(name or "")
            if not m or version_tuple(m.group(1)) != version_tuple(tag) or a.get("state", "uploaded") != "uploaded":
                continue
            digest = str(a.get("digest") or "")
            side = assets.get(name + ".sha256")
            return {"name": name, "url": a.get("browser_download_url"), "size": int(a.get("size") or 0),
                    "sha256": digest[7:].lower() if digest.startswith("sha256:") else None,
                    "sha256_url": side.get("browser_download_url") if side else None}
        return None

    def check_any(self) -> dict:
        return self.check() if self.kind == "git" else self.check_release()

    # ---- update --------------------------------------------------------------
    def _step(self, step: str, steps: list[str]):
        self.status = {"state": "updating", "step": step, "steps": steps, "started_at": self.status.get("started_at")}

    def update(self, backup: Callable[[], dict], on_progress: Callable[[dict], None] = lambda s: None) -> dict:
        """Run the whole update (blocking; call in a thread). Returns the result; the caller restarts."""
        if self.kind == "windows":
            return self.update_windows(backup, on_progress)
        steps = ["backup", "download", "install", "verify", "restart"]
        self.status = {"state": "updating", "step": "check", "steps": steps, "started_at": time.time()}
        on_progress(self.status)
        try:
            info = self.check()
            if not info["available"]:
                raise UpdateError(tr("You already have the newest version."))
            if info["blocked"]:
                raise UpdateError(info["blocked"])
            old = self.head()
            old_version = __version__
            for step in steps[:-1]:
                self._step(step, steps)
                on_progress(self.status)
                if step == "backup":
                    b = backup()
                elif step == "download":
                    self.git("merge", "--ff-only", "--quiet", "@{u}")
                elif step == "install":
                    try:
                        changed = bool(self.git("diff", "--name-only", old, "HEAD", "--", "requirements.txt"))
                        if changed:
                            self.pip()
                    except UpdateError:
                        self._reset(old)
                        raise
                elif step == "verify":
                    err = self.verify()
                    if err:
                        self._reset(old)
                        if self.git("diff", "--name-only", old, "@{u}", "--", "requirements.txt"):
                            self._try_pip()
                        raise UpdateError(tr("The new version could not start, so Spoolmill stayed on the old one. {error}", error=err))
            new = self.head()
            self.save_state(previous=old, previous_version=old_version, current=new, updated_at=time.time(),
                            backup=b.get("name"), version=self._version_on_disk())
            self.status = {"state": "restarting", "step": "restart", "steps": steps,
                           "from": old_version, "to": self._version_on_disk(), "backup": b.get("name")}
            on_progress(self.status)
            return self.status
        except UpdateError as e:
            self.status = {"state": "failed", "error": str(e), "steps": steps, "step": self.status.get("step")}
            on_progress(self.status)
            raise

    # ---- Windows: the newest installer, run silently --------------------------
    def update_windows(self, backup: Callable[[], dict], on_progress: Callable[[dict], None] = lambda s: None) -> dict:
        """Backup, download and check the installer, then start it. The installer stops this process itself."""
        steps = ["backup", "download", "checksum", "install", "restart"]
        self.status = {"state": "updating", "step": "check", "steps": steps, "started_at": time.time()}
        on_progress(self.status)
        try:
            info = self.check_release()
            if not info["available"]:
                raise UpdateError(tr("You already have the newest version."))
            if info["blocked"]:
                raise UpdateError(info["blocked"])
            inst = info["installer"]
            folder = self.data_dir / "updates"
            dest = folder / inst["name"]
            b: dict = {}
            for step in steps[:-1]:
                self._step(step, steps)
                on_progress(self.status)
                if step == "backup":
                    b = backup()
                elif step == "download":
                    shutil.rmtree(folder, ignore_errors=True)
                    folder.mkdir(parents=True, exist_ok=True)
                    self._download(inst["url"], dest, inst["size"])
                elif step == "checksum":
                    self._check_setup(dest, inst)
                elif step == "install":
                    self.save_state(pending={"from": __version__, "to": info["new_version"], "at": time.time(),
                                             "backup": b.get("name"), "installer": inst["name"]})
                    (self.data_dir / RESULT_FILE).unlink(missing_ok=True)
                    try:
                        self.launch(dest)
                    except UpdateError:
                        self.save_state(pending=None)
                        raise
            self.status = {"state": "restarting", "step": "restart", "steps": steps, "from": __version__,
                           "to": info["new_version"], "backup": b.get("name"), "installer": True}
            on_progress(self.status)
            return self.status
        except UpdateError as e:
            self.status = {"state": "failed", "error": str(e), "steps": steps, "step": self.status.get("step")}
            on_progress(self.status)
            raise

    def _download(self, url: str, dest: Path, size: int):
        if not str(url or "").startswith("https://github.com/"):
            raise UpdateError(tr("The installer is not on GitHub, so Spoolmill will not run it."))
        req = urllib.request.Request(url, headers={"User-Agent": "Spoolmill-update"})
        got = 0
        try:
            with self.urlopen(req, timeout=60) as r, open(dest, "wb") as fh:
                while chunk := r.read(1 << 20):
                    got += len(chunk)
                    if got > SETUP_MAX:
                        raise UpdateError(tr("The download is far too big, so Spoolmill stopped it."))
                    fh.write(chunk)
        except (OSError, ValueError):
            raise UpdateError(tr("The download stopped. Check the internet connection and try again."))
        if size and got != size:
            raise UpdateError(tr("The download stopped. Check the internet connection and try again."))

    def _check_setup(self, path: Path, inst: dict):
        """The file must be the one GitHub has for this release: same SHA-256. The installer is not signed, so this
        is what keeps a broken or swapped download from running."""
        want = inst.get("sha256")
        if not want and inst.get("sha256_url"):
            try:
                req = urllib.request.Request(inst["sha256_url"], headers={"User-Agent": "Spoolmill-update"})
                with self.urlopen(req, timeout=30) as r:
                    want = (r.read(4096).decode("ascii", "replace").split() or [""])[0].lower()
            except (OSError, ValueError):
                raise UpdateError(tr("The server cannot reach GitHub. Check the internet connection and try again."))
        if not want or not re.fullmatch(r"[0-9a-f]{64}", want):
            raise UpdateError(tr("GitHub has no checksum for the installer, so Spoolmill will not run it. "
                                 "Download it yourself from the release page."))
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            if fh.read(2) != b"MZ":
                raise UpdateError(tr("The downloaded file is not a Windows program."))
            fh.seek(0)
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != want:
            path.unlink(missing_ok=True)
            raise UpdateError(tr("The downloaded installer does not match the one on GitHub, so it was deleted and "
                                 "not run. Try again."))

    def _launch_installer(self, setup: Path):
        """Start update.ps1 as its own scheduled task, so it lives on when the installer stops this process."""
        script = self.root.parent / "update.ps1"
        if not script.is_file():
            raise UpdateError(tr("This Spoolmill is too old to update itself. Install the new version by hand once."))
        copy = setup.parent / "update.ps1"   # the installer replaces the original while it runs
        shutil.copyfile(script, copy)
        try:
            r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                "-File", str(copy), "-Launch", "-Installer", str(setup), "-Data", str(self.data_dir),
                                "-App", str(self.root.parent)], capture_output=True, text=True, timeout=90,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as e:
            raise UpdateError(tr("The installer could not be started: {error}", error=str(e)))
        if r.returncode != 0:
            last = ([ln for ln in (r.stderr or r.stdout).splitlines() if ln.strip()] or ["?"])[-1]
            raise UpdateError(tr("The installer could not be started: {error}", error=last))

    def finish_pending(self) -> None:
        """On start: did the Windows installer from the last "Update now" work?"""
        st = self.load_state()
        p = st.get("pending")
        if not p:
            return
        result_file = self.data_dir / RESULT_FILE
        try:
            result = json.loads(result_file.read_text())
        except (OSError, ValueError):
            result = None
        if version_tuple(__version__) >= version_tuple(p.get("to", "")):
            self.save_state(pending=None, previous_version=p.get("from"), updated_at=time.time(), version=__version__,
                            backup=p.get("backup"))
            shutil.rmtree(self.data_dir / "updates", ignore_errors=True)
            result_file.unlink(missing_ok=True)
            return
        if result and not result.get("ok"):
            err = tr("The installer stopped with code {code}, so Spoolmill stayed on {v}.", code=result.get("code", "?"),
                     v=__version__)
        elif time.time() - float(p.get("at") or 0) > PENDING_GIVE_UP_S:
            err = tr("The new version did not start, so Spoolmill stayed on {v}.", v=__version__)
        else:
            return   # the installer is still running (this is the old process, not stopped yet)
        self.save_state(pending=None)
        result_file.unlink(missing_ok=True)
        self.status = {"state": "failed", "error": err, "step": "install",
                       "steps": ["backup", "download", "checksum", "install", "restart"]}

    def rollback(self) -> dict:
        st = self.load_state()
        prev = st.get("previous")
        if self.kind != "git" or not prev:
            raise UpdateError(tr("There is no earlier version to go back to."))
        if self.head() != st.get("current"):
            raise UpdateError(tr("Spoolmill has changed since the last update, so it cannot go back automatically."))
        dirty = self.git("status", "--porcelain", "--untracked-files=no", timeout=10)
        if dirty:
            raise UpdateError(tr("Some Spoolmill files were changed on the server, so it will not go back automatically."))
        cur = self.head()
        self._reset(prev)
        if self.git("diff", "--name-only", prev, cur, "--", "requirements.txt"):
            self._try_pip()
        self.save_state(previous=None, current=prev, rolled_back_at=time.time(), version=self._version_on_disk())
        return {"version": self._version_on_disk()}

    def _reset(self, commit: str):
        self.git("reset", "--hard", "--quiet", commit)

    def _version_on_disk(self) -> str:
        try:
            return _version_of((self.root / "app" / "__init__.py").read_text()) or __version__
        except (OSError, SyntaxError):
            return __version__

    def verify(self) -> str | None:
        """Import the code on disk in a fresh Python, the same way run.py does. Returns an error or None."""
        try:
            r = subprocess.run([sys.executable, "-c", "import app.main"], cwd=self.root, capture_output=True,
                               text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return tr("The check took too long.")
        if r.returncode == 0:
            return None
        lines = [ln for ln in r.stderr.strip().splitlines() if ln.strip()]
        return lines[-1] if lines else tr("Unknown error.")

    def _pip_install(self):
        try:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                                "-r", "requirements.txt"], cwd=self.root, capture_output=True, text=True, timeout=900)
        except subprocess.TimeoutExpired:
            raise UpdateError(tr("Installing new packages took too long."))
        if r.returncode != 0:
            last = (r.stderr.strip().splitlines() or ["?"])[-1]
            raise UpdateError(tr("New packages could not be installed, so Spoolmill stayed on the old version. ({error})",
                                 error=last))

    def _try_pip(self):
        try:
            self.pip()
        except UpdateError:
            pass
