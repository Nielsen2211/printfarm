"""Places an off-site backup can go: a folder, a network share (SMB), S3-compatible storage or WebDAV.

Every target has the same four calls: ``put`` (send a backup file), ``list`` (backups there), ``get`` (fetch one
back) and ``delete``. They only ever touch files whose name is a Spoolmill backup name (``NAME_RE``), so pruning
cannot remove anything else in a shared folder or bucket. Errors are ``TargetError`` with a text for the user.
"""
from __future__ import annotations

import errno
import hashlib
import hmac
import re
import shutil
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import httpx

from ..i18n import tr
from ..system.backup import NAME_RE

TIMEOUT = httpx.Timeout(30.0, read=300.0, write=300.0)
CHUNK = 1024 * 1024
S3_MAX = 5 * 1024 ** 3   # one PUT can hold at most 5 GB
TEST_NAME = "spoolmill-test.txt"


class TargetError(Exception):
    """Shown to the user as-is."""


def _stamp_time(name: str) -> float | None:
    m = re.search(r"-(\d{8}-\d{6})", name)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").timestamp()
    except ValueError:
        return None


def _entry(name: str, size: int | None, modified: float | None) -> dict:
    return {"name": name, "size": size, "created_at": _stamp_time(name) or modified}


def _file_chunks(path: Path):
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK):
            yield chunk


def _http_error(e: Exception, where: str) -> TargetError:
    if isinstance(e, httpx.TimeoutException):
        return TargetError(tr("{place} did not answer in time.", place=where))
    if isinstance(e, httpx.ConnectError):
        return TargetError(tr("Spoolmill cannot reach {place}. Check the address and the internet connection.", place=where))
    return TargetError(tr("The connection to {place} failed: {error}", place=where, error=e))


class Target:
    kind = ""
    label = ""

    def put(self, src: Path, name: str):
        raise NotImplementedError

    def list(self) -> list[dict]:
        raise NotImplementedError

    def get(self, name: str, dst: Path):
        raise NotImplementedError

    def delete(self, name: str):
        raise NotImplementedError

    def put_bytes(self, name: str, data: bytes):
        """Small file, for the connection test."""
        raise NotImplementedError

    def backups(self) -> list[dict]:
        return sorted((e for e in self.list() if NAME_RE.match(e["name"])),
                      key=lambda e: e["created_at"] or 0, reverse=True)

    def test(self):
        """Write, find and delete a small file. Raises TargetError with what went wrong."""
        self.put_bytes(TEST_NAME, b"Spoolmill can write here.\n")
        names = {e["name"] for e in self.list()}
        self.delete(TEST_NAME)
        if TEST_NAME not in names:
            raise TargetError(tr("The test file was written but could not be found again."))


# ---------------------------------------------------------------- folder on the server
class FolderTarget(Target):
    """A folder on the server: a USB stick, or a NAS folder mounted with NFS or SMB."""
    kind = "folder"

    def __init__(self, path: str):
        if not (path or "").strip():
            raise TargetError(tr("Type the folder."))
        self.root = Path(path.strip()).expanduser()
        self.label = str(self.root)

    def _dir(self) -> Path:
        if not self.root.is_dir():
            raise TargetError(tr("The folder {folder} does not exist on the server. Plug in the USB stick or connect "
                                 "the network folder, or check the path.", folder=self.root))
        return self.root

    def _wrap(self, fn):
        try:
            return fn()
        except OSError as e:
            raise TargetError(tr("Copying to {folder} failed: {error}", folder=self.root, error=e.strerror or e))

    def put(self, src: Path, name: str):
        d = self._dir()

        def go():
            part = d / (name + ".part")
            shutil.copyfile(src, part)
            part.replace(d / name)
        self._wrap(go)

    def put_bytes(self, name: str, data: bytes):
        d = self._dir()
        self._wrap(lambda: (d / name).write_bytes(data))

    def list(self) -> list[dict]:
        d = self._dir()

        def go():
            out = []
            for p in d.iterdir():
                if p.is_file():
                    st = p.stat()
                    out.append(_entry(p.name, st.st_size, st.st_mtime))
            return out
        return self._wrap(go)

    def get(self, name: str, dst: Path):
        d = self._dir()
        self._wrap(lambda: shutil.copyfile(d / name, dst))

    def delete(self, name: str):
        d = self._dir()
        self._wrap(lambda: (d / name).unlink(missing_ok=True))


# ---------------------------------------------------------------- network share (SMB / Windows share)
def parse_share(address: str) -> tuple[str, str, str]:
    r"""``\\nas\backup\spoolmill``, ``//nas/backup``, ``smb://nas/backup/x`` -> (server, share, path)."""
    a = (address or "").strip()
    a = re.sub(r"^smb:", "", a, flags=re.I).replace("\\", "/").strip("/")
    parts = [p for p in a.split("/") if p]
    if len(parts) < 2:
        raise TargetError(tr("Write the address of the shared folder like \\\\nas\\backup (the computer, then the shared folder)."))
    return parts[0], parts[1], "/".join(parts[2:])


class _Smb:
    """smbclient with the login and port added to every call."""

    def __init__(self, mod, kw):
        self.mod, self.kw = mod, kw

    def __getattr__(self, name):
        f = getattr(self.mod, name)
        return lambda *a, **k: f(*a, **{**self.kw, **k})


class SmbTarget(Target):
    """A shared folder on a NAS or a Windows PC, reached directly with SMB 2/3 (no mounting, no root needed)."""
    kind = "smb"

    def __init__(self, address: str, username: str = "", password: str = ""):
        self.server, self.share, self.sub = parse_share(address)
        self.port = 445
        if re.fullmatch(r"[^:\[\]]+:\d+", self.server):   # nas:4455
            self.server, port = self.server.rsplit(":", 1)
            self.port = int(port)
        self.username, self.password = username or "", password or ""
        self.label = f"\\\\{self.server}\\{self.share}" + (f"\\{self.sub.replace('/', chr(92))}" if self.sub else "")
        try:
            import smbclient  # noqa: F401 - from the smbprotocol package
        except ImportError:
            raise TargetError(tr("Network folders need the smbprotocol package. Update Spoolmill, or run "
                                 "'pip install smbprotocol' in its folder."))

    def _path(self, name: str = "") -> str:
        p = f"\\\\{self.server}\\{self.share}"
        if self.sub:
            p += "\\" + self.sub.replace("/", "\\")
        return p + ("\\" + name if name else "")

    def _call(self, fn):
        import smbclient
        from smbprotocol.exceptions import SMBAuthenticationError, SMBException, SMBOSError, SMBResponseException
        kw = {"username": self.username or None, "password": self.password or None, "port": self.port,
              "connection_timeout": 20}
        c = _Smb(smbclient, kw)
        try:
            smbclient.register_session(self.server, **kw)
            if self.sub:
                c.makedirs(self._path(), exist_ok=True)
            return fn(c)
        except SMBAuthenticationError:
            raise TargetError(tr("{place} did not accept the user name and password.", place=self.server))
        except SMBResponseException as e:
            if e.status in (0xC000006D, 0xC0000022, 0xC000006E, 0xC0000072):   # logon failure, access denied, ...
                raise TargetError(tr("{place} did not accept the user name and password.", place=self.server))
            if e.status == 0xC00000CC:   # STATUS_BAD_NETWORK_NAME
                raise TargetError(tr("{place} has no shared folder called {share}.", place=self.server, share=self.share))
            raise TargetError(tr("The connection to {place} failed: {error}", place=self.server, error=e.message))
        except SMBOSError as e:
            raise TargetError(tr("The network folder {folder} answered: {error}", folder=self.label, error=e.strerror or e))
        except SMBException as e:
            raise TargetError(tr("The connection to {place} failed: {error}", place=self.server, error=e))
        except (OSError, ValueError) as e:   # smbprotocol says "Failed to connect" with a ValueError
            raise TargetError(tr("Spoolmill cannot reach {place}. Check the address and the internet connection.",
                                 place=f"{self.server}:{self.port}" if self.port != 445 else self.server))
        finally:
            try:   # a new login each time, so a changed password is really tested
                smbclient.delete_session(self.server, port=self.port)
            except Exception:  # noqa: BLE001
                pass

    def put(self, src: Path, name: str):
        def go(c):
            # Written straight to its name (renames vary between NAS brands); a half copy is removed again,
            # and one left by a cut connection fails the check when fetched and is pruned like the others.
            try:
                with c.open_file(self._path(name), mode="wb") as out, open(src, "rb") as fh:
                    shutil.copyfileobj(fh, out, CHUNK)
            except Exception:
                try:
                    c.remove(self._path(name))
                except Exception:  # noqa: BLE001 - the first error is the one to show
                    pass
                raise
        self._call(go)

    def put_bytes(self, name: str, data: bytes):
        def go(c):
            with c.open_file(self._path(name), mode="wb") as out:
                out.write(data)
        self._call(go)

    def list(self) -> list[dict]:
        def go(c):
            out = []
            for e in c.scandir(self._path()):
                info = e.smb_info   # already in the listing; e.stat() would open a new connection on port 445
                if info.file_attributes & 0x10:   # FILE_ATTRIBUTE_DIRECTORY
                    continue
                out.append(_entry(e.name, info.end_of_file, info.last_write_time.timestamp()))
            return out
        return self._call(go)

    def get(self, name: str, dst: Path):
        def go(c):
            with c.open_file(self._path(name), mode="rb") as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out, CHUNK)
        self._call(go)

    def delete(self, name: str):
        def go(c):
            try:
                c.remove(self._path(name))
            except OSError as e:
                if e.errno != errno.ENOENT and getattr(e, "ntstatus", None) not in (0xC000000F, 0xC0000034):
                    raise   # not "no such file" / "object name not found"
        self._call(go)


# ---------------------------------------------------------------- S3-compatible storage
def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    for chunk in _file_chunks(path):
        h.update(chunk)
    return h.hexdigest()


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def sigv4_headers(method: str, url: str, region: str, access_key: str, secret_key: str, payload_hash: str,
                  headers: dict | None = None, now: datetime | None = None, service: str = "s3") -> dict:
    """AWS Signature Version 4 for one request. Returns the headers to send (Host is set by httpx)."""
    now = now or datetime.now(timezone.utc)
    amz_date, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    u = urlsplit(url)
    host = u.netloc
    hdrs = {k.lower(): str(v).strip() for k, v in (headers or {}).items()}
    hdrs.update({"host": host, "x-amz-date": amz_date, "x-amz-content-sha256": payload_hash})
    q = []
    for part in filter(None, u.query.split("&")):
        k, _, v = part.partition("=")
        q.append((quote(unquote(k), safe="-_.~"), quote(unquote(v), safe="-_.~")))
    canonical_query = "&".join(f"{k}={v}" for k, v in sorted(q))
    signed = ";".join(sorted(hdrs))
    canonical = "\n".join([method, quote(unquote(u.path or "/"), safe="/-_.~"), canonical_query,
                           "".join(f"{k}:{hdrs[k]}\n" for k in sorted(hdrs)), signed, payload_hash])
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = _hmac(("AWS4" + secret_key).encode(), day)
    for part in (region, service, "aws4_request"):
        k = _hmac(k, part)
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    out = {k: v for k, v in hdrs.items() if k != "host"}
    out["authorization"] = f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed}, Signature={sig}"
    return out


def guess_region(endpoint: str) -> str:
    host = urlsplit(endpoint).hostname or ""
    m = re.search(r"(?:^|\.)s3[.-]([a-z0-9-]+)\.(?:amazonaws\.com|backblazeb2\.com|wasabisys\.com)$", host)
    if m and m.group(1) not in ("external-1",):
        return m.group(1)
    if host.endswith(".r2.cloudflarestorage.com"):
        return "auto"
    return "us-east-1"


EMPTY_SHA = hashlib.sha256(b"").hexdigest()
_NS = re.compile(r"^\{[^}]*\}")


class S3Target(Target):
    """Any S3-compatible storage: Amazon S3, Backblaze B2, Cloudflare R2, Wasabi, MinIO, Hetzner, a Synology ..."""
    kind = "s3"

    def __init__(self, endpoint: str, bucket: str, access_key: str, secret_key: str, folder: str = "", region: str = "",
                 transport: httpx.BaseTransport | None = None):
        endpoint = (endpoint or "").strip().rstrip("/")
        if endpoint and "://" not in endpoint:
            endpoint = "https://" + endpoint
        if not urlsplit(endpoint).hostname:
            raise TargetError(tr("Type the address of the storage (endpoint), for example https://s3.eu-central-003.backblazeb2.com."))
        if not (bucket or "").strip():
            raise TargetError(tr("Type the name of the bucket."))
        if not access_key or not secret_key:
            raise TargetError(tr("Type the access key and the secret key."))
        self.endpoint, self.bucket = endpoint, bucket.strip()
        self.prefix = "/".join(p for p in (folder or "").replace("\\", "/").split("/") if p)
        self.access_key, self.secret_key = access_key.strip(), secret_key.strip()
        self.region = (region or "").strip() or guess_region(endpoint)
        self.transport = transport
        host = urlsplit(endpoint).hostname or ""
        # Amazon prefers bucket.host; everyone else (and buckets with dots) works with host/bucket.
        self.virtual = host.endswith("amazonaws.com") and re.fullmatch(r"[a-z0-9-]{3,63}", self.bucket) is not None
        self.label = f"{self.bucket}/{self.prefix}" if self.prefix else self.bucket

    def _url(self, key: str = "", query: str = "") -> str:
        u = urlsplit(self.endpoint)
        path = (u.path or "").rstrip("/")
        if self.virtual:
            base = f"{u.scheme}://{self.bucket}.{u.netloc}{path}/"
        else:
            base = f"{u.scheme}://{u.netloc}{path}/{quote(self.bucket, safe='')}/"
        return base + quote(key, safe="/-_.~") + (f"?{query}" if query else "")

    def _key(self, name: str) -> str:
        return f"{self.prefix}/{name}" if self.prefix else name

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=TIMEOUT, transport=self.transport)

    def _request(self, c: httpx.Client, method: str, url: str, payload_hash: str = EMPTY_SHA, content=None,
                 headers: dict | None = None, stream: bool = False):
        h = sigv4_headers(method, url, self.region, self.access_key, self.secret_key, payload_hash, headers)
        try:
            req = c.build_request(method, url, headers=h, content=content)
            r = c.send(req, stream=stream)
        except httpx.HTTPError as e:
            raise _http_error(e, urlsplit(self.endpoint).hostname)
        if r.status_code >= 300 and not (method == "DELETE" and r.status_code == 404):
            body = r.read().decode(errors="replace") if stream else r.text
            r.close()
            raise self._error(r.status_code, body)
        return r

    def _error(self, status: int, body: str) -> TargetError:
        code = re.search(r"<Code>([^<]+)</Code>", body or "")
        code = code.group(1) if code else ""
        if code == "NoSuchBucket" or status == 404:
            return TargetError(tr("The bucket {bucket} does not exist. Check the name, or make it first.", bucket=self.bucket))
        if code in ("InvalidAccessKeyId", "SignatureDoesNotMatch", "AccessDenied", "InvalidToken") or status in (401, 403):
            return TargetError(tr("The storage did not accept the keys ({code}). Check the access key, the secret key, "
                                  "and that the key may write to the bucket.", code=code or status))
        if code == "AuthorizationHeaderMalformed" or code == "IllegalLocationConstraintException":
            return TargetError(tr("The storage wants another region. Type it under More (for example eu-central-1)."))
        msg = re.search(r"<Message>([^<]+)</Message>", body or "")
        return TargetError(tr("The storage answered with an error: {error}", error=msg.group(1) if msg else f"{status} {code}".strip()))

    def put(self, src: Path, name: str):
        size = src.stat().st_size
        if size > S3_MAX:
            raise TargetError(tr("The backup is larger than 5 GB, which is too big for one upload. Turn off "
                                 "'Include print files' in the backup settings."))
        digest = _sha256_file(src)
        with self._client() as c:
            self._request(c, "PUT", self._url(self._key(name)), digest, _file_chunks(src),
                          {"content-length": str(size), "content-type": "application/zip"})

    def put_bytes(self, name: str, data: bytes):
        with self._client() as c:
            self._request(c, "PUT", self._url(self._key(name)), hashlib.sha256(data).hexdigest(), data,
                          {"content-type": "text/plain"})

    def list(self) -> list[dict]:
        out, token = [], None
        prefix = self.prefix + "/" if self.prefix else ""
        with self._client() as c:
            while True:
                q = "list-type=2" + (f"&prefix={quote(prefix, safe='')}" if prefix else "")
                if token:
                    q += f"&continuation-token={quote(token, safe='')}"
                r = self._request(c, "GET", self._url("", q))
                try:
                    root = ET.fromstring(r.content)
                except ET.ParseError:
                    raise TargetError(tr("The storage answered with something that is not S3. Check the address."))
                for el in root:
                    if _NS.sub("", el.tag) != "Contents":
                        continue
                    f = {_NS.sub("", x.tag): x.text or "" for x in el}
                    key = f.get("Key", "")
                    name = key[len(prefix):]
                    if not name or "/" in name:
                        continue
                    try:
                        mod = datetime.fromisoformat(f.get("LastModified", "").replace("Z", "+00:00")).timestamp()
                    except ValueError:
                        mod = None
                    out.append(_entry(name, int(f.get("Size") or 0), mod))
                truncated = next((x.text for x in root if _NS.sub("", x.tag) == "IsTruncated"), "false")
                token = next((x.text for x in root if _NS.sub("", x.tag) == "NextContinuationToken"), None)
                if truncated != "true" or not token:
                    return out

    def get(self, name: str, dst: Path):
        with self._client() as c:
            r = self._request(c, "GET", self._url(self._key(name)), stream=True)
            try:
                with open(dst, "wb") as fh:
                    for chunk in r.iter_bytes(CHUNK):
                        fh.write(chunk)
            except httpx.HTTPError as e:
                raise _http_error(e, urlsplit(self.endpoint).hostname)
            finally:
                r.close()

    def delete(self, name: str):
        with self._client() as c:
            self._request(c, "DELETE", self._url(self._key(name)))


# ---------------------------------------------------------------- WebDAV (Nextcloud, ownCloud, Synology, Hetzner ...)
PROPFIND = (b'<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:"><d:prop>'
            b'<d:resourcetype/><d:getcontentlength/><d:getlastmodified/></d:prop></d:propfind>')


class WebDavTarget(Target):
    kind = "webdav"

    def __init__(self, url: str, username: str = "", password: str = "", transport: httpx.BaseTransport | None = None):
        url = (url or "").strip()
        if url and "://" not in url:
            url = "https://" + url
        u = urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise TargetError(tr("Type the WebDAV address of the folder, for example "
                                 "https://cloud.example.com/remote.php/dav/files/you/Spoolmill."))
        self.base = url.rstrip("/") + "/"
        self.auth = (username, password or "") if username else None
        self.transport = transport
        parts = [p for p in unquote(u.path).split("/") if p]
        # short enough for one line: cloud.example.com/…/Spoolmill
        self.label = u.netloc + ("/…/" if len(parts) > 1 else "/") + parts[-1] if parts else u.netloc
        self.host = u.hostname
        self._made = False

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=TIMEOUT, transport=self.transport, auth=self.auth, follow_redirects=True)

    def _check(self, r: httpx.Response, ok=(200, 201, 204, 207)):
        if r.status_code in ok:
            return r
        if r.status_code == 401:
            raise TargetError(tr("{place} did not accept the user name and password.", place=self.host))
        if r.status_code == 403:
            raise TargetError(tr("{place} does not let this user write in the folder.", place=self.host))
        if r.status_code == 404:
            raise TargetError(tr("The folder was not found on {place}. Check the address.", place=self.host))
        if r.status_code == 507:
            raise TargetError(tr("{place} is full.", place=self.host))
        raise TargetError(tr("{place} answered with an error: {error}", place=self.host, error=f"{r.status_code} {r.reason_phrase}"))

    def _do(self, c: httpx.Client, method: str, url: str, **kw) -> httpx.Response:
        try:
            return c.request(method, url, **kw)
        except httpx.HTTPError as e:
            raise _http_error(e, self.host)

    def _ensure_folder(self, c: httpx.Client):
        if self._made:
            return
        r = self._do(c, "PROPFIND", self.base, headers={"Depth": "0"}, content=PROPFIND)
        if r.status_code == 404:
            # make the folder (and the parent folders) one level at a time
            u = urlsplit(self.base)
            parts = [p for p in u.path.split("/") if p]
            for i in range(1, len(parts) + 1):
                url = f"{u.scheme}://{u.netloc}/" + "/".join(parts[:i]) + "/"
                self._do(c, "MKCOL", url)
            r = self._do(c, "PROPFIND", self.base, headers={"Depth": "0"}, content=PROPFIND)
        self._check(r)
        self._made = True

    def _url(self, name: str) -> str:
        return self.base + quote(name, safe="-_.~")

    def put(self, src: Path, name: str):
        size = src.stat().st_size
        with self._client() as c:
            self._ensure_folder(c)
            self._check(self._do(c, "PUT", self._url(name), content=_file_chunks(src),
                                 headers={"Content-Length": str(size), "Content-Type": "application/zip"}))

    def put_bytes(self, name: str, data: bytes):
        with self._client() as c:
            self._ensure_folder(c)
            self._check(self._do(c, "PUT", self._url(name), content=data))

    def list(self) -> list[dict]:
        with self._client() as c:
            self._ensure_folder(c)
            r = self._check(self._do(c, "PROPFIND", self.base, headers={"Depth": "1", "Content-Type": "application/xml"},
                                     content=PROPFIND))
        try:
            root = ET.fromstring(r.content)
        except ET.ParseError:
            raise TargetError(tr("{place} answered with something that is not WebDAV. Check the address.", place=self.host))
        out = []
        for resp in root.iter("{DAV:}response"):
            href = unquote(resp.findtext("{DAV:}href") or "")
            if resp.find(".//{DAV:}resourcetype/{DAV:}collection") is not None or href.endswith("/"):
                continue
            name = href.rstrip("/").rsplit("/", 1)[-1]
            size = resp.findtext(".//{DAV:}getcontentlength")
            mod = resp.findtext(".//{DAV:}getlastmodified")
            try:
                ts = parsedate_to_datetime(mod).timestamp() if mod else None
            except (TypeError, ValueError):
                ts = None
            out.append(_entry(name, int(size) if size and size.isdigit() else None, ts))
        return out

    def get(self, name: str, dst: Path):
        with self._client() as c:
            try:
                with c.stream("GET", self._url(name)) as r:
                    self._check(r, ok=(200,))
                    with open(dst, "wb") as fh:
                        for chunk in r.iter_bytes(CHUNK):
                            fh.write(chunk)
            except httpx.HTTPError as e:
                raise _http_error(e, self.host)

    def delete(self, name: str):
        with self._client() as c:
            self._check(self._do(c, "DELETE", self._url(name)), ok=(200, 204, 404))


# ---------------------------------------------------------------- factory
KINDS = ("smb", "folder", "s3", "webdav")
SECRET_KEYS = ("password", "secret_key")


def make_target(kind: str, cfg: dict, transport: httpx.BaseTransport | None = None) -> Target:
    cfg = cfg or {}
    if kind == "folder":
        return FolderTarget(cfg.get("path", ""))
    if kind == "smb":
        return SmbTarget(cfg.get("address", ""), cfg.get("username", ""), cfg.get("password", ""))
    if kind == "s3":
        return S3Target(cfg.get("endpoint", ""), cfg.get("bucket", ""), cfg.get("access_key", ""), cfg.get("secret_key", ""),
                        cfg.get("folder", ""), cfg.get("region", ""), transport=transport)
    if kind == "webdav":
        return WebDavTarget(cfg.get("url", ""), cfg.get("username", ""), cfg.get("password", ""), transport=transport)
    raise TargetError(tr("Choose where the copy should go."))

