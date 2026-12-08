"""Login API (/api/auth/...), the people who can log in (/api/auth/users) and the guard that protects the rest of
the app once a password is set, including what each role may do (roles.py)."""
from __future__ import annotations

import json
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response, WebSocketDisconnect
from pydantic import BaseModel, Field

from ..i18n import tr
from . import remote
from ..publicapi.keys import token_from_headers
from .roles import ROLES, allowed
from .service import COOKIE, MIN_LENGTH, AuthService

# Reachable without logging in: the app shell, the login API and the files a phone needs to install the app.
PUBLIC_EXACT = {"/", "/api/auth/status", "/api/auth/login", "/api/auth/logout", "/api/info",
                "/manifest.webmanifest", "/sw.js", "/favicon.ico", "/request",
                "/api/brand/public", "/api/brand/image"}  # app/brand: read-only paths, the logo is changed on /api/brand/logo
# The request page for colleagues (app/inhouse) checks its own login, so the owner's login doesn't guard it.
PUBLIC_PREFIX = ("/static/", "/api/inhouse/portal/")
API_V1 = "/api/v1"                       # the open API: API keys only (see app/publicapi)
API_PUBLIC = {"/api/v1/openapi.json"}
SPOOLMAN_PREFIX = "/spoolman/"           # the Spoolman-compatible API, key in the address
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
RECHECK_S = 5.0  # how often a live connection re-checks its session


class LoginIn(BaseModel):
    username: str = Field("", max_length=200)
    password: str = Field(max_length=200)
    remember: bool = True


class PasswordIn(BaseModel):
    new: str = Field(max_length=200)
    username: str | None = Field(None, max_length=200)   # None: keep the username as it is
    current: str = Field("", max_length=200)
    remember: bool = True


class UsernameIn(BaseModel):
    username: str = Field(max_length=200)
    current: str = Field(max_length=200)


class RemoveIn(BaseModel):
    current: str = Field(max_length=200)


class UserIn(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=200)
    role: str = "viewer"


class UserEdit(BaseModel):
    username: str | None = Field(None, max_length=200)
    role: str | None = None
    password: str | None = Field(None, max_length=200)   # the owner sets a new password for them


def _headers(scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def client_ip(scope, headers: dict[str, str]) -> str:
    ip = (scope.get("client") or ("", 0))[0] or ""
    # Behind a proxy on the same machine (e.g. `tailscale serve`), trust its X-Forwarded-For.
    if ip in ("127.0.0.1", "::1") and headers.get("x-forwarded-for"):
        ip = headers["x-forwarded-for"].split(",")[0].strip()
    return ip


def is_secure(scope, headers: dict[str, str]) -> bool:
    return scope.get("scheme") in ("https", "wss") or headers.get("x-forwarded-proto", "").lower() == "https"


def cross_site(headers: dict[str, str], extra=()) -> bool:
    """True when a browser sends a request from another website (CSRF / WebSocket hijacking).

    ``extra``: host names that are this Spoolmill too (its public link, whose proxy may rewrite the Host header)."""
    origin = headers.get("origin")
    if not origin or origin == "null":
        return bool(origin)
    host = urlsplit(origin).netloc.lower()
    allowed = {headers.get("host", "").lower()}
    if headers.get("x-forwarded-host"):
        allowed.add(headers["x-forwarded-host"].split(",")[0].strip().lower())
    allowed.update(extra)
    return host not in allowed


def read_cookie(headers: dict[str, str], name: str = COOKIE) -> str | None:
    for part in headers.get("cookie", "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return None


class AuthGuard:
    """ASGI middleware: blocks cross-site writes always, and everything private when login is on."""

    def __init__(self, app, auth: AuthService, api_keys=None, public_hosts=None, local=None):
        self.app, self.auth, self.api_keys, self.local = app, auth, api_keys, local
        self.public_hosts = public_hosts or (lambda: ())

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = _headers(scope)
        path = scope.get("path", "")
        if path.startswith(SPOOLMAN_PREFIX):
            # Spoolman-compatible API (app/filament/spoolman_api.py): tools made for Spoolman can't send a key,
            # so it is the first part of the address: /spoolman/<key>/api/v1/...
            token = path[len(SPOOLMAN_PREFIX):].split("/", 1)[0]
            key = self.api_keys.check(token, client_ip(scope, headers)) if self.api_keys and token else None
            if not key:
                return await self._deny(scope, receive, send, 401, tr("A valid API key is needed. Send it as: Authorization: Bearer pf_..."))
            scope.setdefault("state", {})["api_key"] = key
            return await self.app(scope, receive, send)
        if (path == API_V1 or path.startswith(API_V1 + "/")) and path not in API_PUBLIC:
            # Programs use an API key, never the login cookie, so the cross-site guard is not needed here.
            key = self.api_keys.check(token_from_headers(headers), client_ip(scope, headers)) if self.api_keys else None
            if not key or scope["type"] != "http":
                return await self._deny(scope, receive, send, 401,
                                        tr("A valid API key is needed. Send it as: Authorization: Bearer pf_..."))
            scope.setdefault("state", {})["api_key"] = key
            return await self.app(scope, receive, send)
        if self.local is not None and scope["type"] == "http" and self.local.check(scope, headers):
            # the SSH setup menu on this computer (see auth/local.py): the owner, without a login
            scope.setdefault("state", {})["local_admin"] = True
            return await self.app(scope, receive, send)
        unsafe = scope["type"] == "websocket" or scope.get("method") in UNSAFE
        if unsafe and cross_site(headers, self.public_hosts()):
            return await self._deny(scope, receive, send, 403, tr("Requests from other websites are not allowed."))
        public = (path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIX)) and "/.." not in path
        if not public and self.auth.enabled:
            sess = self.auth.session(read_cookie(headers))
            if not sess:
                return await self._deny(scope, receive, send, 401, tr("Log in to continue."))
            scope.setdefault("state", {})["auth_session"] = sess
            method = "GET" if scope["type"] == "websocket" else scope.get("method", "GET")
            if not allowed(sess["role"], method, path):
                return await self._deny(scope, receive, send, 403, tr("Your login can't do this. Ask the owner."))
            if scope["type"] == "websocket":
                send = self._recheck(send, read_cookie(headers))
        return await self.app(scope, receive, send)

    def _recheck(self, send, token):
        """Close a live connection soon after its session is logged out or revoked from another device."""
        last = time.monotonic()

        async def checked(msg):
            nonlocal last
            if msg["type"] == "websocket.send" and time.monotonic() - last > RECHECK_S:
                last = time.monotonic()
                if not self.auth.session(token):
                    await send({"type": "websocket.close", "code": 4401})
                    raise WebSocketDisconnect(4401)
            await send(msg)
        return checked

    async def _deny(self, scope, receive, send, status: int, detail: str):
        if scope["type"] == "websocket":
            # Accept, then close with a code the browser can read (a refused handshake only shows as 1006).
            await receive()  # websocket.connect
            await send({"type": "websocket.accept"})
            await send({"type": "websocket.close", "code": 4401 if status == 401 else 4403})
            return
        body = json.dumps({"detail": detail}).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                                (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": body})


def create_router(app, db, port_hint: int = 8080) -> APIRouter:
    auth = AuthService(db)
    app.state.auth = auth
    r = APIRouter(prefix="/api/auth")

    def current(request: Request) -> dict | None:
        return auth.session(request.cookies.get(COOKIE))

    def is_owner(sess: dict | None) -> bool:
        return not auth.enabled or not sess or sess["role"] == "owner"

    def start_session(request: Request, response: Response, remember: bool, user_id: int | None = None):
        headers = _headers(request.scope)
        token, ttl = auth.create_session(remember, headers.get("user-agent", ""), client_ip(request.scope, headers),
                                         user_id=user_id)
        response.set_cookie(COOKIE, token, max_age=ttl if remember else None, httponly=True, samesite="lax",
                            secure=is_secure(request.scope, headers), path="/")

    def status(request: Request) -> dict:
        sess = current(request) if auth.enabled else None
        row = db.one("SELECT value FROM settings WHERE key = 'farm_name'")
        out = {"enabled": auth.enabled, "logged_in": bool(sess) or not auth.enabled,
               "session_id": sess["id"] if sess else None, "min_length": MIN_LENGTH,
               "name": json.loads(row["value"]) if row else "", "has_username": bool(auth.username)}
        if sess:
            out["username"] = sess["username"]   # only to a logged-in browser
            out["role"] = sess["role"]
            out["is_main_owner"] = sess["user_id"] is None
            if sess["role"] == "owner":
                out["people"] = len(auth.users())
        return out

    @r.get("/status")
    def get_status(request: Request):
        return status(request)

    @r.post("/login")
    def login(body: LoginIn, request: Request, response: Response):
        if not auth.enabled:
            return status(request)
        key = client_ip(request.scope, _headers(request.scope))
        wait = auth.limiter.wait_s(key)
        if wait:
            raise HTTPException(429, tr("Too many wrong tries. Try again in {s} seconds.", s=wait))
        who = auth.authenticate(body.username, body.password)
        if who is None:
            auth.limiter.failed(key)
            wait = auth.limiter.wait_s(key)
            if auth.username:
                raise HTTPException(401, tr("Wrong username or password. Wait {s} seconds before you try again.", s=wait)
                                    if wait else tr("Wrong username or password."))
            raise HTTPException(401, tr("Wrong password. Wait {s} seconds before you try again.", s=wait) if wait else tr("Wrong password."))
        auth.limiter.ok(key)
        start_session(request, response, body.remember, who["user_id"])
        return status(request) | {"enabled": True, "logged_in": True, "role": who["role"],
                                  "username": who["username"], "is_main_owner": who["user_id"] is None}

    @r.post("/logout")
    def logout(request: Request, response: Response):
        auth.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        return {"enabled": auth.enabled, "logged_in": not auth.enabled, "min_length": MIN_LENGTH}

    @r.post("/password")
    def set_password(body: PasswordIn, request: Request, response: Response):
        """Turn login on, or change the password. Other devices are logged out on a change."""
        was_on = auth.enabled
        local = bool(request.scope.get("state", {}).get("local_admin"))
        sess = current(request) if was_on and not local else None
        if sess and sess["user_id"] is not None:
            # someone the owner added changes their own password; their other devices log in again
            try:
                auth.set_user_password(sess["user_id"], body.new, body.current)
            except PermissionError as e:
                raise HTTPException(403, str(e))
            except ValueError as e:
                raise HTTPException(400, str(e))
            auth.revoke_others(sess["id"], sess["user_id"], everyone=False)
            return status(request)
        if sess and sess["role"] != "owner":
            raise HTTPException(403, tr("Your login can't do this. Ask the owner."))
        try:
            # the setup menu on the computer itself may set a new password without the old one (forgotten password)
            auth.set_password(body.new, None if local else body.current, force=local, username=body.username)
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        if local:
            auth.revoke_others(None)   # every device logs in again with the new password
            return status(request) | {"enabled": True, "logged_in": True, "username": auth.username}
        if was_on:
            # the owner's other devices log in again; the other people keep their own logins
            auth.revoke_others(sess["id"] if sess else None, None, everyone=False)
            if not sess:
                start_session(request, response, body.remember)
        else:
            start_session(request, response, body.remember)
        return status(request) | {"enabled": True, "logged_in": True, "username": auth.username}

    @r.post("/username")
    def set_username(body: UsernameIn, request: Request):
        if not auth.enabled:
            raise HTTPException(400, tr("Turn on login first."))
        try:
            auth.set_username(body.username, body.current)
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return status(request)

    @r.post("/password/remove")
    async def remove_password(body: RemoveIn, request: Request, response: Response):
        try:
            if request.scope.get("state", {}).get("local_admin"):
                auth.reset()      # the setup menu on the computer itself
            else:
                auth.remove_password(body.current)
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except ValueError as e:
            raise HTTPException(409, str(e))
        link = getattr(app.state, "publiclink", None)
        if link is not None:  # never leave Spoolmill on the internet without a login
            await link.check_login()
        response.delete_cookie(COOKIE, path="/")
        return {"enabled": False, "logged_in": True, "min_length": MIN_LENGTH}

    @r.get("/sessions")
    def sessions(request: Request):
        sess = current(request)
        mine = sess["id"] if sess else None
        uid = sess["user_id"] if sess else None
        return [s | {"current": s["id"] == mine, "device": " · ".join(tr(x) for x in s["device"].split(" · "))}
                for s in auth.sessions(uid, everyone=is_owner(sess))]

    @r.delete("/sessions/{sid}", status_code=204)
    def revoke(sid: int, request: Request):
        sess = current(request)
        auth.revoke(sid, sess["user_id"] if sess else None, everyone=is_owner(sess))

    @r.post("/sessions/revoke-others")
    def revoke_others(request: Request):
        sess = current(request)
        return {"logged_out": auth.revoke_others(sess["id"] if sess else None, sess["user_id"] if sess else None,
                                                 everyone=is_owner(sess))}

    # ---- more people (owners only, see roles.OWNER_READS and the guard) ----
    def user_error(e: Exception):
        raise HTTPException(404 if isinstance(e, LookupError) else 400, str(e))

    @r.get("/users")
    def users():
        return {"owner": auth.username, "users": auth.users(), "roles": list(ROLES)}

    @r.post("/users", status_code=201)
    def add_user(body: UserIn):
        try:
            return auth.add_user(body.username, body.password, body.role)
        except (ValueError, LookupError) as e:
            user_error(e)

    @r.put("/users/{uid}")
    def edit_user(uid: int, body: UserEdit, request: Request):
        sess = current(request)
        if sess and sess["user_id"] == uid and body.role not in (None, "owner"):
            raise HTTPException(400, tr("You can't take away your own owner role."))
        try:
            return auth.update_user(uid, body.username, body.role, body.password)
        except (ValueError, LookupError) as e:
            user_error(e)

    @r.delete("/users/{uid}", status_code=204)
    def delete_user(uid: int, request: Request):
        sess = current(request)
        if sess and sess["user_id"] == uid:
            raise HTTPException(400, tr("You can't remove yourself."))
        auth.delete_user(uid)

    @r.get("/secrets")
    def secrets_status():
        """Stored printer codes are encrypted; how many, and whether any can no longer be read."""
        return db.secrets_status()

    @r.get("/remote")
    async def remote_info(request: Request):
        """Where this Spoolmill can be opened from: home network addresses and Tailscale."""
        headers = _headers(request.scope)
        port = request.url.port or (443 if request.url.scheme == "https" else 80)
        app_port = getattr(app.state, "port", None) or port
        ip = client_ip(request.scope, headers)
        ts = await remote.tailscale(app_port)
        if ts.get("running") and ts.get("name") and not ts.get("https_url"):
            ts["http_url"] = f"http://{ts['name']}:{app_port}"
        return {
            "port": app_port,
            "lan": [f"http://{a}:{app_port}" for a in remote.lan_addresses()],
            "tailscale": ts,
            "this": {"url": str(request.base_url).rstrip("/"), "secure": is_secure(request.scope, headers),
                     "via_tailscale": remote.is_tailscale_ip(ip) or (headers.get("x-forwarded-host", "").endswith(".ts.net")),
                     "local": ip in ("127.0.0.1", "::1")},
            "auth": auth.enabled,
        }

    return r
