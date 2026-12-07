"""Web Push: messages straight to the PrintFarm app on a phone, without an extra app."""
import json

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi.testclient import TestClient

from app.main import create_app
from app.notify import webpush
from app.notify.webpush import b64u, unb64u

ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc123"


class Browser:
    """What a browser keeps for one push subscription, and how it reads a message."""

    def __init__(self, endpoint=ENDPOINT):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public = self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.auth = b"0123456789abcdef"
        self.endpoint = endpoint

    def sub(self):
        return {"endpoint": self.endpoint, "keys": {"p256dh": b64u(self.public), "auth": b64u(self.auth)}}

    def decrypt(self, body: bytes) -> dict:
        salt, idlen = body[:16], body[20]
        as_public, data = body[21:21 + idlen], body[21 + idlen:]
        secret = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))

        def hk(salt_, ikm, info, n):
            return HKDF(algorithm=hashes.SHA256(), length=n, salt=salt_, info=info).derive(ikm)
        ikm = hk(self.auth, secret, b"WebPush: info\x00" + self.public + as_public, 32)
        plain = AESGCM(hk(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)).decrypt(
            hk(salt, ikm, b"Content-Encoding: nonce\x00", 12), data, None)
        assert plain.endswith(b"\x02")
        return json.loads(plain[:-1])


def check_vapid(header: str, server_key: str, endpoint=ENDPOINT):
    t, k = header.removeprefix("vapid ").split(", ")
    jwt, key = t.removeprefix("t="), k.removeprefix("k=")
    assert key == server_key
    head, claims, sig = jwt.split(".")
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64u(key))
    raw = unb64u(sig)
    pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
               f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    c = json.loads(unb64u(claims))
    assert c["aud"] == "https://fcm.googleapis.com" and c["sub"].startswith("https://")


@pytest.fixture()
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        yield c


def fake_push(app, status=201):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(status)

    async def post(db, sub, msg, client):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await webpush.send(db, sub, msg, c)
    app.state.notify.push_post = post
    return seen


def test_subscribe_send_and_read(client):
    key = client.get("/api/notify/push/key").json()["key"]
    assert len(unb64u(key)) == 65 and client.get("/api/notify/push/key").json()["key"] == key
    phone = Browser()
    sub = phone.sub()
    ch = client.post("/api/notify/channels", json={"kind": "push", "name": "iPhone",
                                                   "config": {"endpoint": sub["endpoint"], **sub["keys"], "device": "iPhone"}}).json()
    assert ch["config"]["auth"] == "••••••" and ch["config"]["endpoint"] == ENDPOINT
    # pressing "Turn on" again on the same phone updates it instead of adding a second recipient
    again = client.post("/api/notify/channels", json={"kind": "push", "config": {"endpoint": sub["endpoint"], **sub["keys"]}}).json()
    assert again["id"] == ch["id"] and len(client.get("/api/notify/channels").json()) == 1

    seen = fake_push(client.app)
    assert client.post(f"/api/notify/channels/{ch['id']}/test").json() == {"ok": True}
    req = seen[0]
    assert str(req.url) == ENDPOINT and req.headers["content-encoding"] == "aes128gcm" and req.headers["ttl"]
    check_vapid(req.headers["authorization"], key)
    msg = phone.decrypt(req.content)
    assert msg["title"] == "PrintFarm" and msg["body"]


def test_refuses_addresses_that_are_not_push_services(client):
    sub = Browser("https://192.168.1.10/hook").sub()
    r = client.post("/api/notify/channels", json={"kind": "push", "config": {"endpoint": sub["endpoint"], **sub["keys"]}})
    assert r.status_code == 400
    good = Browser().sub()
    r = client.post("/api/notify/channels", json={"kind": "push", "config": {"endpoint": ENDPOINT, "p256dh": "xx", "auth": good["keys"]["auth"]}})
    assert r.status_code == 400
    assert webpush.valid_endpoint("https://web.push.apple.com/QGx")
    assert webpush.valid_endpoint("https://updates.push.services.mozilla.com/wpush/v2/x")
    assert not webpush.valid_endpoint("https://evil.com/push.apple.com")
    assert not webpush.valid_endpoint("http://fcm.googleapis.com/x")


def test_turned_off_phone_is_switched_off(client):
    sub = Browser().sub()
    ch = client.post("/api/notify/channels", json={"kind": "push", "config": {"endpoint": ENDPOINT, **sub["keys"]}}).json()
    fake_push(client.app, status=410)
    r = client.post(f"/api/notify/channels/{ch['id']}/test")
    assert r.status_code == 502 and "turned off" in r.json()["detail"]
    assert client.get("/api/notify/channels").json()[0]["enabled"] is False


def test_long_message_fits():
    phone = Browser()
    msg = {"title": "Printer", "body": "æøå " * 3000, "url": "https://x/#/p/1", "event": "print_done", "printer_id": 1}
    data = webpush.payload(msg)
    assert len(data) <= webpush.MAX_PAYLOAD
    body = webpush.encrypt(b64u(phone.public), b64u(phone.auth), data)
    assert phone.decrypt(body)["body"].endswith("…")


def test_old_ntfy_recipients_are_switched_off(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app):
        app.state.db.execute("INSERT INTO notify_channels (kind, name, config, events, enabled, created_at) "
                             "VALUES ('ntfy', 'Old', ?, ?, 1, 0)", (json.dumps({"topic": "x"}), json.dumps(["print_done"])))
    app2 = create_app(tmp_path)
    with TestClient(app2) as c:
        assert c.get("/api/notify/channels").json()[0]["enabled"] is False
        assert c.post("/api/notify/channels", json={"kind": "ntfy", "config": {"topic": "x"}}).status_code == 400


def test_key_survives_restart(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        k1 = c.get("/api/notify/push/key").json()["key"]
    webpush._cache.clear()
    with TestClient(create_app(tmp_path)) as c:
        assert c.get("/api/notify/push/key").json()["key"] == k1
        row = c.app.state.db.one("SELECT value FROM settings WHERE key = 'push.vapid'")
        assert "enc:" in row["value"]


def test_colleague_turns_on_messages_on_own_phone(tmp_path, monkeypatch):
    from tests.test_inhouse import ask, client as inhouse_client, login, person  # noqa: F401
    import time
    gen = inhouse_client.__wrapped__(tmp_path, monkeypatch)
    c = next(gen)
    try:
        p = person(c)
        me = login(c)
        assert me["push_key"] and me["push_endpoint"] is None
        phone = Browser("https://web.push.apple.com/QGabc")
        assert c.put("/api/inhouse/portal/me", json={"push": {"endpoint": "https://10.0.0.5/x", "keys": phone.sub()["keys"]}}).status_code == 400
        me = c.put("/api/inhouse/portal/me", json={"push": phone.sub()}).json()
        assert me["push_endpoint"] == phone.endpoint
        r = ask(c)
        c.cookies.clear()
        people = c.get("/api/inhouse/people").json()
        assert people[0]["phone_messages"] is True and "ntfy_topic" not in people[0]
        # the print room edits the person: the phone stays on
        c.put(f"/api/inhouse/people/{p['id']}", json={"name": "Ole H", "login": "ole"})
        assert c.get("/api/inhouse/people").json()[0]["phone_messages"] is True
        seen = fake_push(c.app)
        c.post(f"/api/inhouse/requests/{r['id']}/decide", json={"action": "ready", "grams": 40, "minutes": 60})
        end = time.time() + 3
        while not seen and time.time() < end:
            time.sleep(0.05)
        assert seen and seen[0].url.host == "web.push.apple.com"
        msg = phone.decrypt(seen[0].content)
        assert "ready" in msg["title"] and msg["url"] == f"/request#/r/{r['id']}"
        login(c)
        assert c.put("/api/inhouse/portal/me", json={"push_off": True}).json()["push_endpoint"] is None
    finally:
        gen.close()


def test_encryption_matches_rfc_8291_example():
    """The worked example in RFC 8291 appendix A, byte for byte."""
    as_key = ec.derive_private_key(int.from_bytes(unb64u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
    out = webpush.encrypt("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                          "BTBZMqHH6r4Tts7J_aSIgg", b"When I grow up, I want to be a watermelon",
                          _key=as_key, _salt=unb64u("DGv6ra1nlYgDCS1FRnbzlw"))
    assert b64u(out) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl"
                         "7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
