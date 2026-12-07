"""Web Push: messages straight to the PrintFarm app on a phone or computer, with no extra app or account.

The browser subscribes with our public VAPID key and gives us an address at its push service (Apple, Google,
Mozilla). We encrypt each message for that one browser (RFC 8291, aes128gcm) and sign the request with our
private key (RFC 8292, VAPID), so only this PrintFarm can send to it. Needs only `cryptography`.

The key pair is made once and kept in the settings table (private key encrypted by the vault). Restoring a backup
onto another computer keeps the public key; if the private key cannot be read, a new pair is made and the phones
have to press "Turn on" again.
"""
from __future__ import annotations

import base64
import json
import os
import time
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SETTING = "push.vapid"
CONTACT = "https://github.com/nielsen2211/printfarm"  # VAPID 'sub': who runs the sender (Apple requires one)
MAX_PAYLOAD = 3000  # push services take 4096 bytes of encrypted data; keep room for the header and padding

_cache: dict[int, tuple[ec.EllipticCurvePrivateKey, str]] = {}


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _raw_public(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def keys(db) -> tuple[ec.EllipticCurvePrivateKey, str]:
    """Our VAPID key pair: (private key, public key as base64url for applicationServerKey)."""
    hit = _cache.get(id(db))
    if hit:
        return hit
    row = db.one("SELECT value FROM settings WHERE key = ?", (SETTING,))
    key = None
    if row:
        stored = db.unseal(json.loads(row["value"]), ["private"])
        try:
            key = ec.derive_private_key(int.from_bytes(unb64u(stored["private"]), "big"), ec.SECP256R1())
        except (KeyError, ValueError):
            key = None
    if key is None:
        key = ec.generate_private_key(ec.SECP256R1())
        priv = key.private_numbers().private_value.to_bytes(32, "big")
        db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                   (SETTING, json.dumps(db.seal({"private": b64u(priv)}, ["private"]))))
    _cache[id(db)] = (key, b64u(_raw_public(key)))
    return _cache[id(db)]


def public_key(db) -> str:
    return keys(db)[1]


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(p256dh: str, auth: str, payload: bytes, *, _key=None, _salt=None) -> bytes:
    """RFC 8291 message encryption with the aes128gcm content coding (RFC 8188), one record."""
    ua_public = unb64u(p256dh)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    as_key = _key or ec.generate_private_key(ec.SECP256R1())
    as_public = _raw_public(as_key)
    secret = as_key.exchange(ec.ECDH(), ua_key)
    ikm = _hkdf(unb64u(auth), secret, b"WebPush: info\x00" + ua_public + as_public, 32)
    salt = _salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_public)]) + as_public + body


def vapid_header(db, endpoint: str, now: float | None = None) -> str:
    key, public = keys(db)
    u = urlsplit(endpoint)
    claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int((now or time.time()) + 12 * 3600), "sub": CONTACT}
    signing = (b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode()) + "."
               + b64u(json.dumps(claims, separators=(",", ":")).encode()))
    r, s = decode_dss_signature(key.sign(signing.encode(), ec.ECDSA(hashes.SHA256())))
    jwt = signing + "." + b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={jwt}, k={public}"


# Push services of the browsers that support Web Push. Anything else is refused, so a subscription can never
# make PrintFarm post to an address on the local network.
PUSH_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", ".push.apple.com", ".push.services.mozilla.com",
              ".notify.windows.com")


def valid_endpoint(endpoint: str) -> bool:
    u = urlsplit(endpoint or "")
    host = (u.hostname or "").lower()
    return u.scheme == "https" and not u.port and any(host == h or (h.startswith(".") and host.endswith(h)) for h in PUSH_HOSTS)


def clean_subscription(sub: dict) -> dict:
    """{endpoint, p256dh, auth} from a browser's PushSubscription.toJSON() (or our own stored form)."""
    keys_ = sub.get("keys") or {}
    out = {"endpoint": str(sub.get("endpoint") or "").strip(), "p256dh": str(sub.get("p256dh") or keys_.get("p256dh") or "").strip(),
           "auth": str(sub.get("auth") or keys_.get("auth") or "").strip()}
    if not valid_endpoint(out["endpoint"]):
        raise ValueError("unknown push service")
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64u(out["p256dh"]))
        if len(unb64u(out["auth"])) != 16:
            raise ValueError
    except (ValueError, TypeError) as e:
        raise ValueError("bad push keys") from e
    return out


class Gone(Exception):
    """The browser turned the messages off, or the app was removed: this subscription will never work again."""


def _path(msg: dict) -> str:
    """Where a tap on the message goes, relative to the address the app was opened from (http, https, Tailscale ...)."""
    if msg.get("url"):
        u = urlsplit(msg["url"])
        return (u.path or "/") + (f"?{u.query}" if u.query else "") + (f"#{u.fragment}" if u.fragment else "")
    return f"/#/p/{msg['printer_id']}" if msg.get("printer_id") else "/"


def payload(msg: dict) -> bytes:
    data = {"title": msg.get("title") or "PrintFarm", "body": msg.get("body") or "", "url": _path(msg),
            "tag": f"{msg.get('event', '')}-{msg.get('printer_id') or ''}", "urgent": msg.get("priority") == "high"}
    raw = json.dumps(data, ensure_ascii=False).encode()
    while len(raw) > MAX_PAYLOAD and data["body"]:
        data["body"] = data["body"][: max(0, len(data["body"]) - (len(raw) - MAX_PAYLOAD) - 1)] + "…" if len(data["body"]) > 1 else ""
        raw = json.dumps(data, ensure_ascii=False).encode()
    return raw


async def send(db, sub: dict, msg: dict, client: httpx.AsyncClient) -> httpx.Response:
    """Send one message to one subscription {endpoint, p256dh, auth}. Raises Gone when it no longer exists."""
    endpoint = sub["endpoint"]
    if not valid_endpoint(endpoint):
        raise ValueError("unknown push service")
    body = encrypt(sub["p256dh"], sub["auth"], payload(msg))
    r = await client.post(endpoint, content=body, headers={
        "Authorization": vapid_header(db, endpoint), "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream", "TTL": str(24 * 3600),
        "Urgency": "high" if msg.get("priority") == "high" else "normal"})
    if r.status_code in (404, 410):
        raise Gone()
    return r
