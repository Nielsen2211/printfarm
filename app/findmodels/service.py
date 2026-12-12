"""Find models: search every model site at once, then fetch the picked files into the library (and the queue).

Settings ``models.off`` (source ids the owner turned off) and ``models.accounts`` ({source id: {"email", "token"}});
``models.`` is a protected prefix, so neither shows in the general settings API. Tokens are encrypted with the vault;
passwords are never stored.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import time
import zipfile
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlencode

import httpx

from ..i18n import tr
from ..queue.library import ALLOWED, SLICEABLE, file_ext, safe_filename
from . import sites  # noqa: F401 - registers the built-in sources
from .sites import POPULAR, POPULAR_PAGES
from .ranking import rank, suggest
from .sources import BROWSER_UA, SOURCES, NeedsLogin, RemoteFile, SourceError, check_public_https

log = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(20.0, connect=8.0)
SEARCH_TIMEOUT = 20
MAX_BYTES = 500 * 1024 * 1024        # one download
MAX_FILES = 40                      # one fetch
KEEP = set(ALLOWED) | set(SLICEABLE)
POPULAR_FOR = 30 * 60               # seconds a site's popular list is kept before it is asked again


def say(e: SourceError) -> str:
    return tr(e.text, **e.vars)


class ModelFinder:
    def __init__(self, settings, vault, library, queue, transport: httpx.AsyncBaseTransport | None = None):
        self.settings, self.vault, self.library, self.queue = settings, vault, library, queue
        self.transport = transport      # tests put a mock here
        self.check_url = check_public_https
        self._thumbs: OrderedDict = OrderedDict()   # (site, url) -> (bytes, content type), the last 300
        self._popular: dict = {}         # (site, signed in, page) -> (time, report, hits); only good answers are kept

    def client(self, follow=False) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT, transport=self.transport, follow_redirects=follow)

    # ------------------------------------------------------------ settings and accounts
    def _cfg(self) -> dict:
        return {"off": list(self.settings.get("models.off") or []),
                "accounts": dict(self.settings.get("models.accounts") or {})}

    def _save(self, c: dict):
        self.settings.set("models.off", c["off"])
        self.settings.set("models.accounts", c["accounts"])

    def account(self, sid: str) -> str | None:
        a = self._cfg()["accounts"].get(sid) or {}
        tok = a.get("token")
        if not tok:
            return None
        try:
            return self.vault.decrypt(tok)
        except Exception:
            return None

    def overview(self) -> dict:
        c = self._cfg()
        out = []
        for s in SOURCES.values():
            acc = c["accounts"].get(s.id) or {}
            out.append({**s.info(), "on": s.id not in c["off"], "signed_in": bool(acc.get("token")),
                        "email": acc.get("email", "")})
        return {"sources": out}

    def set_on(self, sid: str, on: bool):
        self._source(sid)
        c = self._cfg()
        c["off"] = [x for x in c["off"] if x != sid] + ([] if on else [sid])
        self._save(c)

    def _source(self, sid: str):
        s = SOURCES.get(sid)
        if not s:
            raise SourceError("Unknown model site.")
        return s

    async def send_code(self, sid: str, email: str):
        s = self._source(sid)
        if s.login != "code":
            raise SourceError("{site} doesn't sign in with a code.", site=s.name)
        async with self.client() as c:
            await s.send_code(c, email.strip())

    async def sign_in(self, sid: str, email: str, secret: str):
        s = self._source(sid)
        if not s.login:
            raise SourceError("{site} needs no account.", site=s.name)
        secret = secret.strip()
        if not secret:
            raise SourceError("Fill in the field first.")
        if s.login == "token":
            token = secret
        else:
            async with self.client() as c:
                token = await s.sign_in(c, email.strip(), secret)
        c = self._cfg()
        c["accounts"][sid] = {"email": email.strip() if s.login != "token" else "", "token": self.vault.encrypt(token)}
        self._save(c)

    def sign_out(self, sid: str):
        c = self._cfg()
        c["accounts"].pop(sid, None)
        self._save(c)

    # ------------------------------------------------------------ search
    def _picked(self, only: list[str] | None):
        off = self._cfg()["off"]
        return [s for s in SOURCES.values() if (s.id in only if only else s.id not in off)]

    async def _ask(self, s, call, for_what: str):
        """One site, failing softly: (report, hits). ``call(client, account)`` does the asking."""
        acc = self.account(s.id)
        if s.needs_account(acc, "search"):
            return {"id": s.id, "ok": False, "login": True, "error": tr("Add your {site} key to search it.", site=s.name)}, []
        try:
            async with self.client() as client:
                hits = await asyncio.wait_for(call(client, acc), SEARCH_TIMEOUT)
            return {"id": s.id, "ok": True, "count": len(hits)}, hits
        except NotImplementedError:
            return {"id": s.id, "ok": False, "none": True, "error": tr("{site} has no popular list Spoolmill can show.", site=s.name)}, []
        except NeedsLogin as e:
            return {"id": s.id, "ok": False, "login": True, "error": say(e)}, []
        except SourceError as e:
            return {"id": s.id, "ok": False, "error": say(e)}, []
        except (httpx.HTTPError, asyncio.TimeoutError, OSError) as e:
            log.info("model %s on %s failed: %r", for_what, s.id, e)
            return {"id": s.id, "ok": False, "error": tr("Spoolmill cannot reach {site}. Check the internet connection.", site=s.name)}, []
        except Exception as e:      # a site that changed shape must never break the page
            log.warning("model %s on %s broke: %r", for_what, s.id, e)
            return {"id": s.id, "ok": False, "error": tr("{site} answered something Spoolmill doesn't understand. The site may have changed.", site=s.name)}, []

    def _mix(self, picked, lists) -> list[dict]:
        """The sites' lists as one, a bit of each first, ready for the page (fetchable, pictures via Spoolmill)."""
        results, i = [], 0
        while any(i < len(h) for h in lists):
            results += [h[i].to_dict() for h in lists if i < len(h)]
            i += 1
        accounts = {s.id: self.account(s.id) for s in picked}
        for r in results:
            s = SOURCES[r["source"]]
            r["can_fetch"] = s.can_download and not s.needs_account(accounts.get(s.id), "download")
            if r["thumbnail"] and s.thumb_referer:     # the site's pictures only load with its own page as referrer
                r["thumbnail"] = "/api/models/thumb?" + urlencode({"src": s.id, "u": r["thumbnail"]})
        return results

    async def search(self, query: str, only: list[str] | None = None) -> dict:
        query = " ".join((query or "").split())[:120]
        picked = self._picked(only)
        report, lists = [], []
        if query:
            done = await asyncio.gather(*(self._ask(s, lambda c, a, s=s: s.search(c, query, a), "search")
                                          for s in picked))
            for rep, hits in done:
                report.append(rep)
                lists.append(hits)
        results = self._mix(picked, lists)
        close, rest = rank(results, query)
        return {"query": query, "results": close, "more": rest, "suggest": suggest(results, query), "sources": report}

    async def popular(self, only: list[str] | None = None, page: int = 1) -> dict:
        """What is trending on each site, for the page before a search. Good answers are kept for half an hour.

        ``page`` (from 1) is the next ``POPULAR`` models of each site. A site that gave a full page says ``more``,
        and the page asks only those sites for the next one ("Show more").
        """
        page = max(1, min(int(page or 1), POPULAR_PAGES))
        picked = self._picked(only)
        now = time.monotonic()

        async def one(s):
            key = (s.id, bool(self.account(s.id)), page)
            got = self._popular.get(key)
            if got and now - got[0] < POPULAR_FOR:
                return got[1], got[2]
            rep, hits = await self._ask(s, lambda c, a: s.popular(c, a, page), "popular list")
            if rep["ok"] and not hits and page == 1:
                rep = {"id": s.id, "ok": False, "none": True,
                       "error": tr("{site} has no popular list Spoolmill can show.", site=s.name)}
            if rep["ok"]:
                rep["more"] = len(hits) >= POPULAR and page < POPULAR_PAGES
                self._popular[key] = (now, rep, hits)
            return rep, hits

        done = await asyncio.gather(*(one(s) for s in picked))
        return {"page": page, "results": self._mix(picked, [h for _, h in done]), "sources": [r for r, _ in done]}

    async def thumb(self, sid: str, url: str) -> tuple[bytes, str]:
        """A site's picture, fetched with the site as referrer (for sites that refuse other pages)."""
        s = self._source(sid)
        if not s.thumb_referer:
            raise SourceError("Unknown model site.")
        key = (sid, url)
        if key in self._thumbs:
            self._thumbs.move_to_end(key)
            return self._thumbs[key]
        got = None
        async with self.client(follow=True) as c:
            # the address as the site gave it, the forms its own pages use, with and without the site as referrer
            for cand in s.thumb_candidates(url):
                for ref in (s.thumb_referer, None):
                    try:
                        self.check_url(cand)
                        h = {"User-Agent": BROWSER_UA, **({"Referer": ref} if ref else {})}
                        r = await c.get(cand, headers=h)
                        kind = r.headers.get("content-type", "").split(";")[0].strip()
                        if r.status_code < 400 and kind.startswith("image/") and 0 < len(r.content) <= 5 * 1024 * 1024:
                            self.check_url(str(r.url))
                            got = (r.content, kind)
                            break
                    except (SourceError, httpx.HTTPError, OSError):
                        continue
                if got:
                    break
        if not got:
            log.info("no picture from %s for %s", sid, url)
            raise SourceError("{site} gave no picture.", site=s.name)
        self._thumbs[key] = got
        while len(self._thumbs) > 300:
            self._thumbs.popitem(last=False)
        return got

    # ------------------------------------------------------------ files and fetching
    async def detail(self, sid: str, model_id: str) -> dict:
        """More pictures and a short description. Never fails: a site without them gives an empty answer."""
        s = self._source(sid)
        try:
            async with self.client() as c:
                d = await asyncio.wait_for(s.detail(c, model_id), SEARCH_TIMEOUT)
        except Exception as e:
            log.info("model detail on %s failed: %r", sid, e)
            d = {}
        imgs = []
        for u in (d.get("images") or [])[:12]:
            if isinstance(u, str) and u.startswith("https://") and u not in imgs:
                imgs.append(u)
        if s.thumb_referer:
            imgs = ["/api/models/thumb?" + urlencode({"src": s.id, "u": u}) for u in imgs]
        return {"images": imgs, "text": d.get("text") or ""}

    async def files(self, sid: str, model_id: str) -> list[dict]:
        s = self._source(sid)
        if not s.can_download:
            raise SourceError("{site} can only be opened on its own site.", site=s.name)
        async with self.client() as c:
            fs = await s.files(c, model_id, self.account(sid))
        return [f.to_dict() for f in fs]

    async def fetch(self, sid: str, model_id: str, files: list[dict], *, name: str = "", folder: str = "",
                    to_queue: bool = False, copies: int = 1, printer_id: int | None = None) -> dict:
        s = self._source(sid)
        if not s.can_download:
            raise SourceError("{site} can only be opened on its own site.", site=s.name)
        if not files:
            raise SourceError("Pick at least one file.")
        acc = self.account(sid)
        tmpdir = Path(tempfile.mkdtemp(dir=self.library.root))
        added, skipped = [], []
        try:
            async with self.client(follow=True) as c:
                for raw in files[:MAX_FILES]:
                    f = RemoteFile(id=str(raw.get("id", "")), name=str(raw.get("name") or "model"),
                                   extra=dict(raw.get("extra") or {}))
                    url = self.check_url(await s.link(c, model_id, f, acc))
                    dest = tmpdir / "download"
                    await self._download(c, url, dest)
                    for path, fname in self._unpack(dest, f.name, tmpdir):
                        try:
                            v = await asyncio.to_thread(self.library.add, path, fname, folder)
                        except ValueError:
                            skipped.append(fname)
                            continue
                        if not v.get("duplicate"):
                            self.library.add_tags(v["id"], [s.name])
                            self.library.annotate(v["id"], origin={"site": s.id, "model_id": model_id, "name": name,
                                                                   "at": time.time()})
                        added.append(v)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        queued = []
        if to_queue:
            for v in added:
                plates = [p["index"] for p in v.get("plates") or []] or [1]
                for plate in plates:
                    queued.append(self.queue.add_item(v["id"], copies=copies, printer_id=printer_id, plate=plate))
        return {"files": [{"id": v["id"], "name": v["name"], "duplicate": v.get("duplicate", False)} for v in added],
                "skipped": skipped, "queued": queued}

    async def _download(self, c: httpx.AsyncClient, url: str, dest: Path):
        size = 0
        async with c.stream("GET", url, headers={"User-Agent": "Spoolmill"}) as r:
            if r.status_code >= 400:
                raise SourceError("The download failed ({code}). Try again.", code=r.status_code)
            self.check_url(str(r.url))     # where a redirect ended up must be public too
            with open(dest, "wb") as fh:
                async for chunk in r.aiter_bytes(1 << 16):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise SourceError("The file is larger than 500 MB, which is too big to fetch.")
                    fh.write(chunk)

    def _unpack(self, path: Path, name: str, tmpdir: Path):
        """The files to put in the library: the file itself, or the printable files inside a zip."""
        name = safe_filename(name)
        if not zipfile.is_zipfile(path) or file_ext(name) == ".3mf":
            if file_ext(name) == "":      # a site that leaves off the extension: Printables only gives STL
                name += ".stl"
            out = tmpdir / f"f{time.monotonic_ns()}"
            path.rename(out)
            return [(out, name)]
        out = []
        with zipfile.ZipFile(path) as z:
            for info in z.infolist()[:500]:
                inner = safe_filename(Path(info.filename).name)
                if info.is_dir() or file_ext(inner) not in KEEP or info.file_size > MAX_BYTES:
                    continue
                dest = tmpdir / f"z{time.monotonic_ns()}"
                with z.open(info) as src, open(dest, "wb") as fh:
                    left = MAX_BYTES
                    while chunk := src.read(1 << 20):
                        left -= len(chunk)
                        if left < 0:
                            raise SourceError("The file is larger than 500 MB, which is too big to fetch.")
                        fh.write(chunk)
                out.append((dest, inner))
                if len(out) >= MAX_FILES:
                    break
        path.unlink(missing_ok=True)
        return out
