"""Model sources: the sites "Find models" searches. One small class per site, kept in a registry.

A source is the plug-in point of this feature. To add a site, subclass ``ModelSource`` and call
``register_source(MySource())`` (the built-in ones are registered in ``sites.py``). Nothing else in Spoolmill
has to change: the page lists every registered source, and the service searches them side by side.

What a source does:

- ``search(client, query, account)`` -> list of ``Hit`` (no file URLs yet; those cost extra calls)
- optional ``popular(client, account, page=1)`` -> list of ``Hit``: what is trending on the site, shown before any
  search, ``POPULAR`` models per page (page 1 first; "Show more" asks the next page of the sites that gave a full one).
  A site without such a list leaves it out; the page then says so in one line
- ``files(client, model_id, account)`` -> list of ``RemoteFile`` for one model
- ``link(client, model_id, file, account)`` -> a download URL for one picked file (signed URLs expire in minutes,
  so they are only made when the file is fetched)
- optional sign-in: ``login`` says how ("code": e-mail + a code the site mails, ``send_code`` + ``sign_in``;
  "password": e-mail + password, ``sign_in``; "token": the owner pastes a key). Only the token the site returns
  is kept (encrypted); a password is never stored.

Every call gets an ``httpx.AsyncClient`` from the service, with a short timeout; raise ``SourceError`` with a plain
English sentence (it goes through ``tr()``) when the site refuses.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import asdict, dataclass, field
from urllib.parse import urlsplit

import httpx

MODEL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


class SourceError(Exception):
    """A site said no, or answered something we can't use. The text is shown to the user (English, via tr)."""

    def __init__(self, text: str, **vars):
        super().__init__(text)
        self.text, self.vars = text, vars


class NeedsLogin(SourceError):
    pass


@dataclass
class Hit:
    source: str
    id: str
    name: str
    author: str = ""
    thumbnail: str = ""
    url: str = ""                 # the model's page on the site
    license: str = ""
    license_url: str = ""
    commercial: bool | None = None   # may prints be sold? None = unknown
    downloads: int | None = None
    likes: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RemoteFile:
    id: str
    name: str
    size: int | None = None
    kind: str = ""                # "stl", "3mf", "step", "zip", ...
    extra: dict = field(default_factory=dict)   # what link() needs again (kept in the browser, sent back)

    def to_dict(self) -> dict:
        return asdict(self)


class ModelSource:
    id = ""
    name = ""
    site = ""                     # home page, shown under the name
    login: str | None = None      # None, "code", "password" or "token"
    login_for = "download"        # what an account is needed for: "download" or "search"
    can_download = True           # False: search only, the result opens on the site
    login_help = ""               # one short English line under the sign-in fields
    thumb_referer = ""            # set when the site's pictures only load with its page as referrer: Spoolmill fetches them

    def thumb_candidates(self, url: str) -> list[str]:
        """Addresses to try for a picture (only used with ``thumb_referer``)."""
        return [url]

    def needs_account(self, account: str | None, for_what: str) -> bool:
        if not self.login or account:
            return False
        return self.login_for == "search" or for_what == "download"

    async def search(self, client: httpx.AsyncClient, query: str, account: str | None) -> list[Hit]:
        raise NotImplementedError

    async def popular(self, client: httpx.AsyncClient, account: str | None, page: int = 1) -> list[Hit]:
        """Optional: the site's trending / popular models, for the page before anyone searches. ``page`` counts from 1."""
        raise NotImplementedError

    async def detail(self, client: httpx.AsyncClient, model_id: str) -> dict:
        """Optional: {"images": [urls], "text": short description}. Best effort; {} when the site has nothing."""
        return {}

    async def files(self, client: httpx.AsyncClient, model_id: str, account: str | None) -> list[RemoteFile]:
        raise NotImplementedError

    async def link(self, client: httpx.AsyncClient, model_id: str, file: RemoteFile, account: str | None) -> str:
        raise NotImplementedError

    async def send_code(self, client: httpx.AsyncClient, email: str) -> None:
        raise NotImplementedError

    async def sign_in(self, client: httpx.AsyncClient, email: str, secret: str) -> str:
        """Returns the token to keep."""
        raise NotImplementedError

    def info(self) -> dict:
        return {"id": self.id, "name": self.name, "site": self.site, "login": self.login,
                "login_for": self.login_for if self.login else None, "can_download": self.can_download,
                "login_help": self.login_help}


SOURCES: dict[str, ModelSource] = {}


def register_source(src: ModelSource) -> ModelSource:
    if not src.id or not src.name:
        raise ValueError("a model source needs an id and a name")
    SOURCES[src.id] = src
    return src


# ---------------------------------------------------------------- helpers for sources

def license_info(name: str | None) -> tuple[str, bool | None]:
    """Plain licence name and whether prints made from it may be sold (None = we can't tell)."""
    n = " ".join((name or "").split())
    up = n.replace("-", " ").replace("_", " ").upper()
    if not n:
        return "", None
    words = set(up.split())
    if "CC0" in up or "PUBLIC DOMAIN" in up:
        return ("CC0" if "CREATIVE COMMONS" in up else n), True
    if "CREATIVE COMMONS" in up:      # Printables spells it out: "Creative Commons — Attribution — Noncommercial"
        squashed = up.replace(" ", "")
        parts = ["BY"] if "ATTRIBUTION" in up else []
        parts += ["NC"] if "NONCOMMERCIAL" in squashed else []
        parts += ["ND"] if "NODERIV" in squashed else []
        parts += ["SA"] if "SHAREALIKE" in squashed else []
        if parts:
            n = "CC " + "-".join(parts)
            up = n.replace("-", " ")
            words = set(up.split())
    if "NC" in words or "NONCOMMERCIAL" in up.replace(" ", "") or "NON COMMERCIAL" in up \
            or "STANDARD DIGITAL FILE" in up or "PERSONAL" in up:
        return n, False
    if "CREATIVE COMMONS" in up or "CC" in words or "BY" in words or "GPL" in up or "MIT" in words \
            or "BSD" in words or "APACHE" in up:
        return n, True
    return n, None


def plain_text(html: str | None, limit: int = 700) -> str:
    """A site's description as short plain text: tags, entities and extra spaces gone."""
    import html as _html
    t = re.sub(r"<(br|/p|/div|/li|/h\d)[^>]*>", "\n", html or "", flags=re.I)
    t = _html.unescape(re.sub(r"<[^>]+>", " ", t))
    t = "\n".join(" ".join(line.split()) for line in t.splitlines())
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0] + " …"


def kind_of(name: str) -> str:
    low = (name or "").lower()
    if low.endswith(".gcode.3mf"):
        return "3mf"
    return low.rsplit(".", 1)[-1] if "." in low else ""


def check_public_https(url: str) -> str:
    """A download URL must be https and point at a public address (never this computer or the LAN)."""
    parts = urlsplit(url or "")
    if parts.scheme != "https" or not parts.hostname:
        raise SourceError("The site gave a download address Spoolmill won't use.")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        raise SourceError("Spoolmill cannot reach {site}. Check the internet connection.", site=parts.hostname)
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise SourceError("The site gave a download address Spoolmill won't use.")
    return url


def need_json(r: httpx.Response, site: str):
    if r.status_code in (401, 403):
        raise NeedsLogin("{site} wants you to sign in again.", site=site)
    if r.status_code == 429:
        raise SourceError("{site} asks us to slow down. Try again in a minute.", site=site)
    if r.status_code >= 400:
        raise SourceError("{site} answered with an error ({code}). Try again later.", site=site, code=r.status_code)
    try:
        return r.json()
    except ValueError:
        raise SourceError("{site} answered something Spoolmill doesn't understand. The site may have changed.", site=site)
