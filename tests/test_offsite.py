"""Off-site backup: off by default, copies to a folder / SMB / S3 / WebDAV, keeps N copies, fetches back."""
import hashlib
import re
import sys
import time
import types
from datetime import datetime, timezone
from email.utils import formatdate
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.offsite import targets as T
from app.offsite.targets import S3Target, SmbTarget, TargetError, WebDavTarget, guess_region, parse_share, sigv4_headers


@pytest.fixture()
def app_and_client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    app = create_app(tmp_path / "data")
    with TestClient(app) as c:
        yield app, c


@pytest.fixture()
def client(app_and_client):
    return app_and_client[1]


def wait(pred, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    raise AssertionError("timeout")


# ---- the feature through the API -------------------------------------------------

def test_off_by_default_and_nothing_is_sent(client, tmp_path):
    s = client.get("/api/offsite").json()
    assert s["enabled"] is False and s["last_ok_at"] is None
    assert client.post("/api/system/backups", json={}).status_code == 201
    time.sleep(0.3)
    assert client.get("/api/offsite").json()["pending"] is None


def test_folder_target_copies_prunes_and_fetches_back(app_and_client, tmp_path):
    app, client = app_and_client
    nas = tmp_path / "nas"
    nas.mkdir()
    # a file that is not a backup must never be touched
    (nas / "holiday.jpg").write_bytes(b"x")
    r = client.put("/api/offsite", json={"kind": "folder", "config": {"path": str(nas)}, "enabled": True, "keep": 2})
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] and r.json()["label"] == str(nas)
    assert not (nas / "spoolmill-test.txt").exists()   # the connection test cleans up

    b = client.post("/api/system/backups", json={}).json()
    wait(lambda: (nas / b["name"]).exists() and client.get("/api/offsite").json()["last_ok_name"] == b["name"])
    assert (nas / b["name"]).read_bytes() == (tmp_path / "data" / "backups" / b["name"]).read_bytes()

    # nightly copies: only the newest `keep` stay there; manual ones stay until deleted
    svc = app.state.offsite
    for day in (1, 2, 3):
        name = f"spoolmill-2026120{day}-033000-auto.zip"
        (tmp_path / "data" / "backups" / name).write_bytes((tmp_path / "data" / "backups" / b["name"]).read_bytes())
        svc.prefs.update({"pending": name})
        assert svc.send_pending()["ok"]
    left = sorted(p.name for p in nas.iterdir())
    assert left == sorted(["holiday.jpg", b["name"], "spoolmill-20261202-033000-auto.zip", "spoolmill-20261203-033000-auto.zip"])

    # backups there, and fetching one back into the local list
    there = client.get("/api/offsite/backups").json()
    assert [e["name"] for e in there][0] == b["name"] or len(there) == 3
    assert all(e["here"] for e in there)
    client.delete(f"/api/system/backups/{b['name']}")
    r = client.post(f"/api/offsite/backups/{b['name']}/fetch")
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "uploaded" and r.json()["counts"] is not None
    assert any(x["kind"] == "uploaded" for x in client.get("/api/system/backups").json())
    assert client.post("/api/offsite/backups/..%2Fetc/fetch").status_code in (400, 404)


def test_bad_place_is_refused_and_stays_off(client, tmp_path):
    r = client.put("/api/offsite", json={"kind": "folder", "config": {"path": str(tmp_path / "nope")}, "enabled": True})
    assert r.status_code == 400 and "does not exist" in r.json()["detail"]
    assert client.get("/api/offsite").json()["enabled"] is False
    r = client.put("/api/offsite", json={"kind": "smb", "config": {"address": "just-a-name"}, "enabled": True},
                   headers={"X-Lang": "da"})
    assert r.status_code == 400 and "delte mappe" in r.json()["detail"]


def test_failure_is_shown_and_retried(app_and_client, tmp_path):
    app, client = app_and_client
    nas = tmp_path / "nas"
    nas.mkdir()
    assert client.put("/api/offsite", json={"kind": "folder", "config": {"path": str(nas)}, "enabled": True}).status_code == 200
    nas.rmdir()   # the NAS goes away
    b = client.post("/api/system/backups", json={}).json()
    wait(lambda: client.get("/api/offsite").json()["last_error"])
    s = client.get("/api/offsite").json()
    assert s["pending"] == b["name"] and "does not exist" in s["last_error"]
    assert "copy away from this computer failed" in client.get("/api/system/notice").json()["backup_error"]

    svc = app.state.offsite
    assert not svc.retry_due()                       # tried just now
    assert svc.retry_due(time.time() + 3601)          # an hour later
    nas.mkdir()
    assert svc.send_pending()["ok"] and (nas / b["name"]).exists()
    s = client.get("/api/offsite").json()
    assert s["pending"] is None and s["last_error"] is None
    assert client.get("/api/system/notice").json()["backup_error"] is None

    r = client.post("/api/offsite/off").json()
    assert r["enabled"] is False
    client.post("/api/system/backups", json={})
    time.sleep(0.3)
    assert len(list(nas.iterdir())) == 1


def test_send_now(client, tmp_path):
    nas = tmp_path / "nas"
    nas.mkdir()
    client.put("/api/offsite", json={"kind": "folder", "config": {"path": str(nas)}, "enabled": True})
    r = client.post("/api/offsite/send")
    assert r.status_code == 400 and "no backup yet" in r.json()["detail"]
    b = client.app.state.system.store.create("manual")
    r = client.post("/api/offsite/send")
    assert r.status_code == 200 and r.json()["name"] == b["name"] and (nas / b["name"]).exists()


def test_secrets_are_encrypted_and_never_sent_back(app_and_client):
    app, client = app_and_client
    svc = app.state.offsite
    svc.save("webdav", {"url": "https://cloud.example.com/dav/Spoolmill", "username": "rasmus", "password": "hemmelig"})
    row = app.state.db.one("SELECT value FROM settings WHERE key = 'offsite.config'")
    assert "hemmelig" not in row["value"] and "enc:v1:" in row["value"]
    s = client.get("/api/offsite").json()
    assert s["config"]["webdav"]["password"] is True and "hemmelig" not in str(s)
    # saving again without a password keeps the old one
    svc.save("webdav", {"url": "https://cloud.example.com/dav/Spoolmill", "username": "rasmus", "password": ""})
    assert svc.config("webdav")["password"] == "hemmelig"


def test_old_copy_to_folder_becomes_offsite(tmp_path, monkeypatch):
    usb = tmp_path / "usb"
    usb.mkdir()
    app = create_app(tmp_path / "data")
    with TestClient(app) as c:
        c.put("/api/system/settings", json={"copy_to": str(usb)})
    app = create_app(tmp_path / "data")
    with TestClient(app) as c:
        s = c.get("/api/offsite").json()
        assert s["enabled"] and s["kind"] == "folder" and s["config"]["folder"]["path"] == str(usb)
        assert c.get("/api/system").json()["settings"]["copy_to"] == ""


# ---- WebDAV against a small in-memory server ---------------------------------------

class FakeDav:
    def __init__(self, user="rasmus", password="hemmelig"):
        self.files, self.dirs, self.auth = {}, {"/"}, httpx.BasicAuth(user, password)

    def __call__(self, req: httpx.Request) -> httpx.Response:
        want = self.auth._auth_header
        if req.headers.get("authorization") != want:
            return httpx.Response(401)
        path = unquote(req.url.path)
        if req.method == "MKCOL":
            if path.rstrip("/") + "/" in self.dirs:
                return httpx.Response(405)
            self.dirs.add(path.rstrip("/") + "/")
            return httpx.Response(201)
        if req.method == "PROPFIND":
            d = path.rstrip("/") + "/"
            if d not in self.dirs:
                return httpx.Response(404)
            items = [f"<d:response><d:href>{d}</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>"]
            if req.headers.get("depth") == "1":
                for p, data in self.files.items():
                    if p.rsplit("/", 1)[0] + "/" == d:
                        items.append(f"<d:response><d:href>{p}</d:href><d:propstat><d:prop><d:resourcetype/>"
                                     f"<d:getcontentlength>{len(data)}</d:getcontentlength>"
                                     f"<d:getlastmodified>{formatdate(usegmt=True)}</d:getlastmodified></d:prop></d:propstat></d:response>")
            return httpx.Response(207, content=f'<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">{"".join(items)}</d:multistatus>')
        if req.method == "PUT":
            if path.rsplit("/", 1)[0] + "/" not in self.dirs:
                return httpx.Response(409)
            self.files[path] = req.read()
            return httpx.Response(201)
        if req.method == "GET":
            return httpx.Response(200, content=self.files[path]) if path in self.files else httpx.Response(404)
        if req.method == "DELETE":
            return httpx.Response(204 if self.files.pop(path, None) is not None else 404)
        return httpx.Response(405)


def test_webdav_target(tmp_path):
    srv = FakeDav()
    t = WebDavTarget("https://cloud.example.com/remote.php/dav/files/rasmus/Spoolmill", "rasmus", "hemmelig",
                     transport=httpx.MockTransport(srv))
    t.test()   # makes the folders on the way
    assert "/remote.php/dav/files/rasmus/Spoolmill/" in srv.dirs and not srv.files
    src = tmp_path / "b.zip"
    src.write_bytes(b"zipdata" * 1000)
    t.put(src, "spoolmill-20261208-033000-auto.zip")
    got = t.backups()
    assert [(e["name"], e["size"]) for e in got] == [("spoolmill-20261208-033000-auto.zip", 7000)]
    assert got[0]["created_at"] == datetime(2026, 12, 8, 3, 30).timestamp()
    t.get("spoolmill-20261208-033000-auto.zip", tmp_path / "back.zip")
    assert (tmp_path / "back.zip").read_bytes() == src.read_bytes()
    t.delete("spoolmill-20261208-033000-auto.zip")
    assert t.backups() == []

    bad = WebDavTarget("https://cloud.example.com/dav/x", "rasmus", "forkert", transport=httpx.MockTransport(srv))
    with pytest.raises(TargetError, match="did not accept"):
        bad.test()


def test_webdav_through_the_api(app_and_client):
    app, client = app_and_client
    srv = FakeDav()
    app.state.offsite.transport = httpx.MockTransport(srv)
    cfg = {"url": "cloud.example.com/dav/Spoolmill", "username": "rasmus", "password": "forkert"}
    r = client.put("/api/offsite", json={"kind": "webdav", "config": cfg, "enabled": True})
    assert r.status_code == 400 and "did not accept" in r.json()["detail"]
    assert client.post("/api/offsite/test", json={"kind": "webdav", "config": {**cfg, "password": "hemmelig"}}).json() == {"ok": True}
    r = client.put("/api/offsite", json={"kind": "webdav", "config": {**cfg, "password": "hemmelig"}, "enabled": True})
    assert r.status_code == 200 and r.json()["label"] == "cloud.example.com/…/Spoolmill"
    b = client.post("/api/system/backups", json={}).json()
    wait(lambda: f"/dav/Spoolmill/{b['name']}" in srv.files)


# ---- S3 against a small in-memory server that checks the signature ----------------------

class FakeS3:
    def __init__(self, bucket="farm", key="AKID", secret="SECRET", region="eu-central-003"):
        self.bucket, self.key, self.secret, self.region, self.objects = bucket, key, secret, region, {}
        self.hosts = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.hosts.append(req.url.host)
        body = req.read()
        auth = req.headers.get("authorization", "")
        m = re.search(r"SignedHeaders=([^,]+)", auth)
        signed = {h: req.headers[h] for h in (m.group(1).split(";") if m else []) if h not in ("host", "x-amz-date", "x-amz-content-sha256")}
        now = datetime.strptime(req.headers.get("x-amz-date", "19700101T000000Z"), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        want = sigv4_headers(req.method, str(req.url), self.region, self.key, self.secret,
                             req.headers.get("x-amz-content-sha256", ""), signed, now=now)["authorization"]
        if auth != want:
            return httpx.Response(403, content=b"<Error><Code>SignatureDoesNotMatch</Code></Error>")
        if req.headers["x-amz-content-sha256"] != hashlib.sha256(body).hexdigest():
            return httpx.Response(400, content=b"<Error><Code>XAmzContentSHA256Mismatch</Code></Error>")
        path = unquote(req.url.path).lstrip("/")
        bucket, _, key = path.partition("/")
        if bucket != self.bucket:
            return httpx.Response(404, content=b"<Error><Code>NoSuchBucket</Code></Error>")
        if req.method == "PUT":
            self.objects[key] = body
            return httpx.Response(200)
        if req.method == "GET" and not key:
            prefix = req.url.params.get("prefix", "")
            items = "".join(f"<Contents><Key>{k}</Key><Size>{len(v)}</Size><LastModified>2026-12-08T03:30:00.000Z</LastModified></Contents>"
                            for k, v in self.objects.items() if k.startswith(prefix))
            return httpx.Response(200, content=f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>false</IsTruncated>{items}</ListBucketResult>')
        if req.method == "GET":
            return httpx.Response(200, content=self.objects[key]) if key in self.objects else httpx.Response(404, content=b"<Error><Code>NoSuchKey</Code></Error>")
        if req.method == "DELETE":
            self.objects.pop(key, None)
            return httpx.Response(204)
        return httpx.Response(405)


def test_sigv4_matches_the_aws_example():
    """The GET Object example from the Amazon S3 documentation ("Signature Calculations ... Authorization header")."""
    h = sigv4_headers("GET", "https://examplebucket.s3.amazonaws.com/test.txt", "us-east-1", "AKIAIOSFODNN7EXAMPLE",
                      "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", T.EMPTY_SHA, {"Range": "bytes=0-9"},
                      now=datetime(2013, 5, 24, tzinfo=timezone.utc))
    assert h["authorization"].endswith("Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")
    assert "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date" in h["authorization"]


def test_s3_target(tmp_path):
    srv = FakeS3()
    t = S3Target("s3.eu-central-003.backblazeb2.com", "farm", "AKID", "SECRET", folder="/spoolmill/",
                 transport=httpx.MockTransport(srv))
    assert t.region == "eu-central-003" and t.label == "farm/spoolmill"
    t.test()
    assert srv.objects == {}
    src = tmp_path / "b.zip"
    src.write_bytes(b"zip" * 5000)
    t.put(src, "spoolmill-20261208-033000-auto.zip")
    assert srv.objects["spoolmill/spoolmill-20261208-033000-auto.zip"] == src.read_bytes()
    srv.objects["other/spoolmill-20261201-033000-auto.zip"] = b"not ours"
    assert [e["name"] for e in t.backups()] == ["spoolmill-20261208-033000-auto.zip"]
    t.get("spoolmill-20261208-033000-auto.zip", tmp_path / "back.zip")
    assert (tmp_path / "back.zip").read_bytes() == src.read_bytes()
    t.delete("spoolmill-20261208-033000-auto.zip")
    assert list(srv.objects) == ["other/spoolmill-20261201-033000-auto.zip"]

    with pytest.raises(TargetError, match="did not accept the keys"):
        S3Target("s3.eu-central-003.backblazeb2.com", "farm", "AKID", "WRONG", transport=httpx.MockTransport(srv)).test()
    with pytest.raises(TargetError, match="does not exist"):
        S3Target("s3.eu-central-003.backblazeb2.com", "nope", "AKID", "SECRET", transport=httpx.MockTransport(srv)).test()
    with pytest.raises(TargetError, match="bucket"):
        S3Target("s3.example.com", "", "AKID", "SECRET")


def test_s3_amazon_uses_the_bucket_host():
    srv = FakeS3(bucket="farm", region="eu-north-1")
    t = S3Target("https://s3.eu-north-1.amazonaws.com", "farm", "AKID", "SECRET", transport=httpx.MockTransport(srv))
    assert t._url("a.zip") == "https://farm.s3.eu-north-1.amazonaws.com/a.zip"


def test_region_and_share_parsing():
    assert guess_region("https://s3.eu-central-1.amazonaws.com") == "eu-central-1"
    assert guess_region("https://abc.r2.cloudflarestorage.com") == "auto"
    assert guess_region("http://minio.local:9000") == "us-east-1"
    assert parse_share(r"\\nas\backup\spoolmill\pi") == ("nas", "backup", "spoolmill/pi")
    assert parse_share("smb://192.168.1.5/Backup") == ("192.168.1.5", "Backup", "")
    assert parse_share("//nas/share/") == ("nas", "share", "")
    with pytest.raises(TargetError):
        parse_share("nas")


# ---- SMB with smbclient replaced by a folder ---------------------------------------------

def test_smb_target_with_a_fake_smbclient(tmp_path, monkeypatch):
    import smbclient
    root = tmp_path / "share"
    root.mkdir()
    calls = []

    def local(p):
        assert p.startswith("\\\\nas:") is False
        parts = p.strip("\\").split("\\")
        assert parts[0] == "nas" and parts[1] == "backup"
        return root.joinpath(*parts[2:])

    def register_session(server, **kw):
        calls.append(kw)
        if kw.get("password") != "hemmelig":
            from smbprotocol.exceptions import SMBAuthenticationError
            raise SMBAuthenticationError("nope")

    class Entry:
        def __init__(self, p):
            self.name = p.name
            st = p.stat()
            self.smb_info = types.SimpleNamespace(file_attributes=0x10 if p.is_dir() else 0x20, end_of_file=st.st_size,
                                                  last_write_time=datetime.fromtimestamp(st.st_mtime))

    fake = {
        "register_session": register_session,
        "delete_session": lambda server, **kw: None,
        "makedirs": lambda p, exist_ok=False, **kw: local(p).mkdir(parents=True, exist_ok=exist_ok),
        "open_file": lambda p, mode="rb", **kw: open(local(p), mode),
        "scandir": lambda p, **kw: [Entry(x) for x in local(p).iterdir()],
        "remove": lambda p, **kw: local(p).unlink(),
    }
    for k, v in fake.items():
        monkeypatch.setattr(smbclient, k, v)

    t = SmbTarget(r"\\nas:4455\backup\spoolmill", "rasmus", "hemmelig")
    assert t.port == 4455 and t.label == r"\\nas\backup\spoolmill"
    t.test()
    assert calls[0]["port"] == 4455 and calls[0]["username"] == "rasmus"
    src = tmp_path / "b.zip"
    src.write_bytes(b"z" * 1234)
    t.put(src, "spoolmill-20261208-033000-auto.zip")
    (root / "spoolmill" / "sub").mkdir()
    assert [(e["name"], e["size"]) for e in t.backups()] == [("spoolmill-20261208-033000-auto.zip", 1234)]
    t.get("spoolmill-20261208-033000-auto.zip", tmp_path / "back.zip")
    assert (tmp_path / "back.zip").read_bytes() == src.read_bytes()
    t.delete("spoolmill-20261208-033000-auto.zip")
    t.delete("spoolmill-20261208-033000-auto.zip")   # already gone is fine
    with pytest.raises(TargetError, match="did not accept"):
        SmbTarget(r"\\nas\backup", "rasmus", "forkert").test()


def test_smb_without_the_package(monkeypatch):
    monkeypatch.setitem(sys.modules, "smbclient", None)
    with pytest.raises(TargetError, match="smbprotocol"):
        SmbTarget(r"\\nas\backup")
