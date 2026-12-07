"""REST API for in-house production.

- ``/api/inhouse/...``: the print room (the owner, behind the normal login).
- ``/api/inhouse/portal/...``: the request page for colleagues (``/request``). The owner's login guard lets these
  through (see ``auth/routes.py``); every call here checks the colleague's own session cookie instead.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from functools import wraps
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

from ..auth.routes import _headers, client_ip, is_secure
from ..auth.service import COOKIE as OWNER_COOKIE
from ..i18n import tr
from ..notify import webpush
from ..settings import Module, register_module
from .service import (COOKIE, FILE_EXT, IMAGE_EXT, LOGO_MAX, MAX_FILES, SESSION_DAYS, InhouseError, InhouseService,
                      safe_name)

register_module(Module("inhouse", "Requests",
                       "Colleagues request parts and tools, you approve and print them. Usage per department, no prices.",
                       ("inhouse",), ready=True, order=45, icon="inbox"))

STATIC = Path(__file__).resolve().parent.parent / "static"


def _errors(fn):
    if asyncio.iscoroutinefunction(fn):
        @wraps(fn)
        async def wrapper(*a, **kw):
            try:
                return await fn(*a, **kw)
            except InhouseError as e:
                raise HTTPException(e.code, str(e))
        return wrapper

    @wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except InhouseError as e:
            raise HTTPException(e.code, str(e))
    return wrapper


class SettingsIn(BaseModel):
    approval: str | None = None
    auto_max_qty: int | None = Field(None, ge=0, le=10000)
    pickup: str | None = Field(None, max_length=200)
    signup_code: str | None = Field(None, max_length=60)
    signup: str | None = None
    signup_domains: str | None = Field(None, max_length=300)
    notify_requesters: bool | None = None
    ask_cost_code: bool | None = None
    auto_release: bool | None = None
    personal_allowed: bool | None = None
    personal_max_qty: int | None = Field(None, ge=1, le=10000)
    personal_label: str | None = Field(None, max_length=40)
    next_number: int | None = Field(None, ge=1, le=10_000_000)
    portal: bool | None = None
    portal_name: str | None = Field(None, max_length=60)
    portal_welcome: str | None = Field(None, max_length=160)
    portal_accent: str | None = Field(None, max_length=7)


class DepartmentIn(BaseModel):
    name: str = Field(max_length=80)
    cost_centre: str = Field("", max_length=60)
    budget_g: float = Field(0, ge=0, le=10_000_000)
    budget_h: float = Field(0, ge=0, le=100_000)
    archived: bool = False


class PersonIn(BaseModel):
    name: str = Field(max_length=80)
    login: str = Field(max_length=80)
    email: str | None = Field(None, max_length=120)
    department_id: int | None = None
    role: str = "requester"
    active: bool = True
    ntfy_topic: str | None = Field(None, max_length=200)  # old; phones are set up by the colleague (MeIn.push)
    password: str = Field("", max_length=200)


class PartIn(BaseModel):
    name: str = Field(max_length=120)
    description: str = Field("", max_length=2000)
    location: str = Field("", max_length=120)
    file_id: int | None = None
    plate: int = Field(1, ge=1, le=100)
    material: str = Field("", max_length=60)
    default_qty: int = Field(1, ge=1, le=10000)
    department_id: int | None = None
    archived: bool = False


class RequestIn(BaseModel):
    title: str = Field("", max_length=200)
    description: str = Field("", max_length=4000)
    qty: int = Field(1, ge=1, le=10000)
    needed_by: str | None = Field(None, max_length=10)
    priority: str = "normal"
    department_id: int | None = None
    cost_code: str = Field("", max_length=60)
    project: str = Field("", max_length=80)
    part_id: int | None = None
    file_id: int | None = None
    plate: int | None = Field(None, ge=1, le=100)
    material: str = Field("", max_length=60)
    requester: str = Field("", max_length=80)
    kind: str = "print"                           # print | design | file
    location: str = Field("", max_length=120)
    personal: bool = False
    link: str = Field("", max_length=500)
    colour: str = Field("", max_length=60)


class RequestPatch(BaseModel):
    title: str | None = Field(None, max_length=200)
    description: str | None = Field(None, max_length=4000)
    qty: int | None = Field(None, ge=1, le=10000)
    needed_by: str | None = Field(None, max_length=10)
    department_id: int | None = None
    cost_code: str | None = Field(None, max_length=60)
    project: str | None = Field(None, max_length=80)
    material: str | None = Field(None, max_length=60)
    file_id: int | None = None
    plate: int | None = Field(None, ge=1, le=100)
    location: str | None = Field(None, max_length=120)
    visit_at: str | None = Field(None, max_length=16)


class DecideIn(BaseModel):
    # approve | ask | reject | cancel | ready | collected | reopen | queue
    # design requests: visit | design | prototype; the requester: fits | changes
    action: str
    visit_kind: str = "visit"
    at: str | None = Field(None, max_length=16)
    text: str = Field("", max_length=4000)
    file_id: int | None = None
    plate: int | None = Field(None, ge=1, le=100)
    priority: str | None = None
    qty: int = Field(0, ge=0, le=10000)
    grams: float = Field(0, ge=0, le=1_000_000)
    minutes: float = Field(0, ge=0, le=1_000_000)


class MessageIn(BaseModel):
    text: str = Field(max_length=4000)
    internal: bool = False


class BuyIn(BaseModel):
    text: str = Field("", max_length=200)
    qty: float = Field(1, ge=0, le=100000)
    link: str = Field("", max_length=500)
    done: bool | None = None


class PriorityIn(BaseModel):
    priority: str


class LoginIn(BaseModel):
    login: str = Field(max_length=80)
    password: str = Field(max_length=200)


class InviteIn(BaseModel):
    token: str = Field(max_length=100)
    password: str = Field(max_length=200)


class SignupIn(BaseModel):
    code: str = Field("", max_length=60)
    name: str = Field(max_length=80)
    login: str = Field(max_length=80)                  # their work e-mail
    password: str = Field(max_length=200)
    department_id: int | None = None
    note: str = Field("", max_length=500)              # "what do you need it for?" (shown to the print room)


class ApprovePersonIn(BaseModel):
    department_id: int | None = None                   # 0 = no department; None = keep what they chose
    role: str | None = None


class RejectPersonIn(BaseModel):
    text: str = Field("", max_length=1000)


class MeIn(BaseModel):
    push: dict | None = None  # PushSubscription.toJSON() of the colleague's phone
    push_off: bool = False
    department_id: int | None = None
    current: str = Field("", max_length=200)
    new: str = Field("", max_length=200)


async def _save_uploads(svc: InhouseService, rid: int, files: list[UploadFile], internal: bool = False) -> list[dict]:
    out = []
    svc.root.mkdir(parents=True, exist_ok=True)
    for f in files or []:
        if not f or not f.filename:
            continue
        tmpdir = Path(tempfile.mkdtemp(dir=svc.root))
        try:
            tmp = tmpdir / "upload"
            with open(tmp, "wb") as fh:
                await asyncio.to_thread(shutil.copyfileobj, f.file, fh)
            out.append(svc.add_attachment(rid, f.filename, tmp, internal))
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    return out


def _file_response(path: Path, filename: str, inline: bool) -> FileResponse:
    return FileResponse(path, filename=filename, content_disposition_type="inline" if inline else "attachment",
                        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"})


def _logo_response(path: Path) -> FileResponse:
    return FileResponse(path, headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff",
                                       "Content-Security-Policy": "default-src 'none'"})


# /request while the print room has switched the request page off. Plain, no name, no links into the app.
CLOSED_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Not available</title>
<style>body{font:16px/1.5 system-ui,sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;
background:#f6f7f9;color:#1d2230}main{max-width:360px;padding:1.5rem;text-align:center}h1{font-size:1.25rem;margin:0 0 .4rem}
p{margin:0;color:#5b6273}@media(prefers-color-scheme:dark){body{background:#0e1015;color:#eef0f5}p{color:#b1b6c4}}</style>
</head><body><main><h1>This page is not available</h1><p>Ask the person who sent you the link.</p>
<p lang="da" style="margin-top:1rem">Siden er ikke tilg\u00e6ngelig. Sp\u00f8rg den, der sendte dig linket.</p></main></body></html>"""


def create_router(app, db, manager, data_dir) -> APIRouter:
    svc = InhouseService(db, manager, data_dir, app.state)
    app.state.inhouse = svc
    notify = getattr(app.state, "notify", None)
    if notify:
        notify.register_event("inhouse_request", urgent=False, default=True, tags=["inbox_tray"],
                              render=svc.render_notification("inhouse_request"))
        notify.register_event("inhouse_urgent", urgent=True, default=True, tags=["rotating_light"],
                              render=svc.render_notification("inhouse_urgent"))
        notify.register_event("inhouse_reply", urgent=False, default=True, tags=["speech_balloon"],
                              render=svc.render_notification("inhouse_reply"))
        notify.register_event("inhouse_signup", urgent=False, default=True, tags=["bust_in_silhouette"],
                              render=svc.render_signup)

    r = APIRouter(prefix="/api/inhouse")
    room = lambda: "Print room"  # noqa: E731 - who did it; the browser translates it

    # ---- settings and overview -----------------------------------------
    @r.get("/settings")
    def get_settings():
        return svc.settings()

    @r.put("/settings")
    @_errors
    def put_settings(body: SettingsIn):
        return svc.update_settings(body.model_dump(exclude_none=True))

    # ---- the request page's look: logo (in <data>/inhouse/brand, so backups have it), name, colour
    @r.get("/brand")
    def brand():
        return {**svc.brand(app.state.settings.get("farm_name") or "", public=False), "portal": svc.portal_on}

    @r.get("/logo")
    def owner_logo():
        p = svc.logo_path()
        if not p:
            raise HTTPException(404)
        return _logo_response(p)

    @r.post("/logo")
    @_errors
    def upload_logo(file: UploadFile = File(...)):
        svc.set_logo(file.file.read(LOGO_MAX + 1))
        return brand()

    @r.delete("/logo")
    def delete_logo():
        svc.delete_logo()
        return brand()

    @r.get("/overview")
    def overview():
        return {"counts": svc.counts(), "settings": svc.settings(),
                "departments": svc.departments(), "people": len(svc.people()),
                "parts": len(svc.parts())}

    # ---- departments ---------------------------------------------------
    @r.get("/departments")
    def departments(archived: bool = False):
        return svc.departments(archived)

    @r.post("/departments", status_code=201)
    @_errors
    def add_department(body: DepartmentIn):
        return svc.save_department(None, **body.model_dump())

    @r.put("/departments/{did}")
    @_errors
    def update_department(did: int, body: DepartmentIn):
        return svc.save_department(did, **body.model_dump())

    @r.delete("/departments/{did}")
    @_errors
    def delete_department(did: int):
        return svc.delete_department(did)

    # ---- people --------------------------------------------------------
    @r.get("/people")
    def people():
        return svc.people()

    @r.post("/people", status_code=201)
    @_errors
    def add_person(body: PersonIn):
        return svc.add_person(body.name, body.login, body.department_id, body.role, body.password, email=body.email or "")

    @r.put("/people/{pid}")
    @_errors
    def update_person(pid: int, body: PersonIn):
        return svc.update_person(pid, body.name, body.login, body.department_id, body.role, body.active,
                                 body.ntfy_topic, body.password, body.email)

    # async: so the "your account is ready" e-mail can be sent on the running loop
    @r.post("/people/{pid}/approve")
    @_errors
    async def approve_person(pid: int, body: ApprovePersonIn, request: Request):
        return svc.approve_person(pid, body.department_id, body.role, str(request.base_url))

    @r.post("/people/{pid}/reject")
    @_errors
    async def reject_person(pid: int, body: RejectPersonIn):
        return svc.reject_person(pid, body.text)

    @r.post("/people/{pid}/invite")
    @_errors
    def invite(pid: int):
        if not svc.person(pid):
            raise InhouseError(tr("Person not found"), 404)
        return {"invite": svc.new_invite(pid)}

    @r.delete("/people/{pid}", status_code=204)
    def delete_person(pid: int):
        svc.delete_person(pid)

    # ---- spare parts ---------------------------------------------------
    @r.get("/parts")
    def parts(q: str = "", archived: bool = False):
        return svc.parts(q, archived)

    @r.post("/parts", status_code=201)
    @_errors
    def add_part(body: PartIn):
        return svc.save_part(None, **body.model_dump())

    @r.put("/parts/{pid}")
    @_errors
    def update_part(pid: int, body: PartIn):
        return svc.save_part(pid, **body.model_dump())

    @r.delete("/parts/{pid}", status_code=204)
    @_errors
    def delete_part(pid: int):
        svc.delete_part(pid)

    # ---- requests ------------------------------------------------------
    @r.get("/requests")
    def requests(status: str = "open", department_id: int | None = None, q: str = "", limit: int = 500):
        return svc.requests(status, department_id=department_id, q=q, limit=limit)

    @r.post("/requests", status_code=201)
    @_errors
    def add_request(body: RequestIn):
        """A request the print room types in (someone called or came by)."""
        data = body.model_dump()
        return svc.create(**data, by_print_room=True)

    @r.get("/requests/{rid}")
    @_errors
    def request(rid: int):
        return svc.request(rid)

    @r.patch("/requests/{rid}")
    @_errors
    def patch_request(rid: int, body: RequestPatch):
        return svc.update(rid, **body.model_dump(exclude_unset=True))

    @r.delete("/requests/{rid}", status_code=204)
    @_errors
    def delete_request(rid: int):
        svc.delete(rid)

    @r.post("/requests/{rid}/decide")
    @_errors
    def decide(rid: int, body: DecideIn):
        return _decide(rid, body, room(), None)

    @r.post("/requests/{rid}/priority")
    @_errors
    def priority(rid: int, body: PriorityIn):
        return svc.set_priority(rid, body.priority, room())

    @r.post("/requests/{rid}/messages")
    @_errors
    def message(rid: int, body: MessageIn):
        return svc.message(rid, room(), body.text, internal=body.internal)

    @r.post("/requests/{rid}/again", status_code=201)
    @_errors
    def again(rid: int):
        return svc.again(rid, None)

    @r.post("/requests/{rid}/save-part", status_code=201)
    @_errors
    def save_part(rid: int):
        return svc.part_from_request(rid)

    @r.post("/requests/{rid}/files", status_code=201)
    @_errors
    async def upload(rid: int, files: list[UploadFile] = File(...), internal: bool = Form(False)):
        """Files from the print room; ``internal`` (measurements, CAD) are not shown to the requester."""
        svc._row(rid)
        return await _save_uploads(svc, rid, files, internal)

    @r.post("/requests/{rid}/buy", status_code=201)
    @_errors
    def add_buy(rid: int, body: BuyIn):
        return svc.add_buy(rid, body.text, body.qty, body.link)

    @r.patch("/buy/{bid}")
    @_errors
    def update_buy(bid: int, body: BuyIn):
        return svc.update_buy(bid, body.done, body.text or None, body.qty)

    @r.delete("/buy/{bid}")
    @_errors
    def delete_buy(bid: int):
        return svc.delete_buy(bid)

    @r.get("/shopping")
    def shopping():
        return svc.shopping_list()

    @r.get("/files/{aid}")
    @_errors
    def download(aid: int, inline: bool = False):
        a, path = svc.attachment(aid)
        return _file_response(path, a["filename"], inline and Path(a["filename"]).suffix.lower() in IMAGE_EXT)

    @r.delete("/files/{aid}", status_code=204)
    @_errors
    def delete_file(aid: int):
        svc.delete_attachment(aid)

    @r.post("/files/{aid}/library")
    @_errors
    def file_to_library(aid: int):
        return svc.attachment_to_library(aid)

    @r.get("/scan/{token}")
    @_errors
    def scan(token: str):
        return svc.by_token(token)

    # ---- usage ---------------------------------------------------------
    @r.get("/usage")
    @_errors
    def usage(month: str | None = None):
        return svc.usage(month)

    @r.get("/stats")
    def stats(days: int = 30):
        return svc.stats(days)

    @r.get("/usage.csv")
    @_errors
    def usage_csv(month: str | None = None):
        m = month or svc.usage()["month"]
        return PlainTextResponse(svc.usage_csv(month), media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="usage-{m}.csv"'})

    def _decide(rid: int, body: DecideIn, who: str, person: dict | None):
        a = body.action
        if a == "approve":
            return svc.approve(rid, who, body.file_id, body.plate, body.priority, body.text)
        if a == "queue":
            return svc.send_to_queue(rid, body.file_id, body.plate)
        if a == "ask":
            return svc.ask(rid, who, body.text)
        if a == "visit":
            return svc.plan_visit(rid, who, body.visit_kind, body.at, body.text)
        if a == "design":
            return svc.start_design(rid, who, body.text)
        if a == "prototype":
            return svc.prototype(rid, who, body.file_id, body.plate, body.text)
        if a == "reject":
            return svc.reject(rid, who, body.text)
        if a == "cancel":
            return svc.cancel(rid, who, body.text)
        if a == "ready" and person is None:
            return svc.mark_ready(rid, who, body.grams, body.minutes, body.text)
        if a == "release" and person is None:
            return svc.release(rid, who, body.text)
        if a == "misprint" and person is None:
            return svc.misprint(rid, who, body.qty, body.text)
        if a == "collected":
            return svc.collected(rid, who)
        if a == "reopen" and person is None:
            return svc.reopen(rid, who)
        raise InhouseError(tr("Unknown action"))

    # ================================================================ portal for colleagues
    p = APIRouter(prefix="/api/inhouse/portal")

    def on():
        if not svc.portal_on:
            raise HTTPException(404, tr("Requests are switched off. Ask the print room to turn them on."))

    def me(request: Request) -> dict:
        on()
        person = svc.session_person(request.cookies.get(COOKIE))
        if not person:
            raise HTTPException(401, tr("Log in to continue."))
        return person

    def start(request: Request, response: Response, token: str):
        headers = _headers(request.scope)
        response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax",
                            secure=is_secure(request.scope, headers), path="/")

    def me_view(person: dict) -> dict:
        dept = svc.department(person["department_id"])
        return {"id": person["id"], "name": person["name"], "login": person["login"], "role": person["role"],
                "department_id": person["department_id"], "department": (dept or {}).get("name", ""),
                "department_usage": {k: dept[k] for k in ("budget_g", "budget_h", "month_g", "month_s", "budget_used", "over_budget")}
                if dept and person["role"] == "approver" else None,
                "push_key": webpush.public_key(db), "push_endpoint": (svc.push_of(person) or {}).get("endpoint")}

    @p.get("/info")
    def info(request: Request):
        """What the request page needs before login: the name, whether sign-up is open, departments to pick."""
        if not svc.portal_on:
            # Switched off: say only that, nothing about the company, its departments or settings.
            return {"enabled": False}
        b = svc.brand(app.state.settings.get("farm_name") or "")
        person = svc.session_person(request.cookies.get(COOKIE))
        owner = False
        auth = getattr(app.state, "auth", None)
        if auth and auth.enabled and auth.session(request.cookies.get(OWNER_COOKIE)):
            owner = True
        st = svc.settings()
        mode = svc.signup_mode()
        return {"enabled": True, "name": b["name"], "brand": b, "signup": mode != "invite", "signup_mode": mode,
                "pickup": st["pickup"], "ask_cost_code": st["ask_cost_code"],
                "departments": [{"id": d["id"], "name": d["name"]} for d in svc.departments()],
                "me": me_view(person) if person else None, "print_room": owner,
                "approval": st["approval"], "auto_max_qty": st["auto_max_qty"],
                "personal_allowed": st["personal_allowed"], "personal_max_qty": st["personal_max_qty"],
                "personal_label": st["personal_label"]}

    @p.post("/login")
    @_errors
    def login(body: LoginIn, request: Request, response: Response):
        on()
        key = "inhouse:" + client_ip(request.scope, _headers(request.scope))
        wait = svc.limiter.wait_s(key)
        if wait:
            raise HTTPException(429, tr("Too many wrong tries. Try again in {s} seconds.", s=wait))
        try:
            token = svc.login(body.login, body.password)
        except InhouseError:
            svc.limiter.failed(key)
            raise
        svc.limiter.ok(key)
        start(request, response, token)
        return me_view(svc.session_person(token))

    @p.post("/logout")
    def logout(request: Request, response: Response):
        svc.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @p.get("/invite/{token}")
    @_errors
    def invite_info(token: str):
        on()
        return svc.invite_info(token)

    @p.post("/invite")
    @_errors
    def accept_invite(body: InviteIn, request: Request, response: Response):
        on()
        token = svc.accept_invite(body.token, body.password)
        start(request, response, token)
        return me_view(svc.session_person(token))

    @p.post("/signup", status_code=201)
    @_errors
    def signup(body: SignupIn, request: Request, response: Response):
        on()
        key = "inhouse:" + client_ip(request.scope, _headers(request.scope))
        wait = svc.limiter.wait_s(key)
        if wait:
            raise HTTPException(429, tr("Too many wrong tries. Try again in {s} seconds.", s=wait))
        try:
            out = svc.signup(body.code, body.name, body.login, body.password, body.department_id, body.note)
        except InhouseError as e:
            if e.code == 403:
                svc.limiter.failed(key)
            raise
        if out.get("pending"):
            response.status_code = 202   # made, but the print room approves it before they can log in
            return out
        start(request, response, out["token"])
        return me_view(svc.session_person(out["token"]))

    @p.put("/me")
    @_errors
    def update_me(body: MeIn, request: Request):
        person = me(request)
        if body.new:
            svc.set_own_password(person, body.current, body.new)
        if body.push or body.push_off:
            svc.set_own_push(person, None if body.push_off else body.push)
        svc.set_own_settings(person, None, body.department_id)
        return me_view(svc.session_person(request.cookies.get(COOKIE)))

    def visible(person: dict, rid: int) -> dict:
        row = svc._row(rid)
        if row["person_id"] != person["id"] and not svc.can_decide(person, row):
            raise InhouseError(tr("Request not found"), 404)
        return row

    @p.get("/requests")
    def my_requests(request: Request, status: str = "all"):
        person = me(request)
        return svc.requests(status, person_id=person["id"], limit=300, internal=False)

    @p.get("/approve")
    def to_approve(request: Request):
        """Requests an approver may decide on: their department (or all, without a department)."""
        person = me(request)
        if person["role"] != "approver":
            return []
        return svc.requests("open", department_id=person["department_id"] or None, internal=False)

    @p.post("/requests", status_code=201)
    @_errors
    async def new_request(request: Request, data: str = Form(...), files: list[UploadFile] = File(default=[])):
        person = me(request)
        try:
            body = RequestIn(**json.loads(data))
        except (ValueError, TypeError) as e:
            raise InhouseError(tr("Something in the form is not right: {error}", error=str(e)[:200]))
        vals = body.model_dump()
        vals.pop("requester", None)
        vals.pop("file_id", None)  # colleagues pick a spare part or attach files; the print room picks print files
        vals.pop("plate", None)
        # Check the files before the request exists, so a refused file doesn't leave a half request behind.
        real = [f for f in files if f and f.filename]
        if len(real) > MAX_FILES:
            raise InhouseError(tr("At most {n} files per request", n=MAX_FILES))
        for f in real:
            if Path(safe_name(f.filename)).suffix.lower() not in FILE_EXT:
                raise InhouseError(tr("{name}: this type of file can't be attached. Use a 3D file (STL, 3MF, STEP), a photo or a PDF.",
                                      name=safe_name(f.filename)))
        if not vals.get("part_id") and not vals.get("title"):
            raise InhouseError(tr("Write what you need"))
        if vals.get("kind") == "file" and not real and not vals.get("link"):
            raise InhouseError(tr("Add your 3D file or paste a link to the model"))
        out = svc.create(**vals, person=person)
        if real:
            await _save_uploads(svc, out["id"], real)
            out = svc.request(out["id"], internal=False)
        return out

    @p.get("/requests/{rid}")
    @_errors
    def my_request(rid: int, request: Request):
        person = me(request)
        row = visible(person, rid)
        out = svc.request(rid, internal=False)
        out["can_decide"] = svc.can_decide(person, row) and row["status"] in ("new", "question")
        out["mine"] = row["person_id"] == person["id"]
        return out

    @p.post("/requests/{rid}/messages")
    @_errors
    def my_message(rid: int, body: MessageIn, request: Request):
        person = me(request)
        row = visible(person, rid)
        return svc.message(rid, person["name"], body.text, from_requester=row["person_id"] == person["id"])

    @p.post("/requests/{rid}/files", status_code=201)
    @_errors
    async def my_upload(rid: int, request: Request, files: list[UploadFile] = File(...)):
        person = me(request)
        row = visible(person, rid)
        if row["status"] not in ("new", "question", "approved"):
            raise InhouseError(tr("This request is already being made"), 409)
        await _save_uploads(svc, rid, files)
        return svc.request(rid, internal=False)

    @p.post("/requests/{rid}/decide")
    @_errors
    def my_decide(rid: int, body: DecideIn, request: Request):
        person = me(request)
        row = visible(person, rid)
        mine = row["person_id"] == person["id"]
        if body.action == "cancel" and mine:
            return svc.cancel(rid, person["name"], body.text, by_requester=True)
        if body.action == "collected" and mine:
            return svc.collected(rid, person["name"])
        if body.action in ("fits", "changes") and mine:
            return svc.feedback(rid, person["name"], body.action == "fits", body.text)
        if body.action in ("approve", "ask", "reject") and svc.can_decide(person, row):
            if body.action == "approve":
                svc.approve(rid, person["name"], text=body.text, priority=body.priority)
            elif body.action == "ask":
                svc.ask(rid, person["name"], body.text)
            else:
                svc.reject(rid, person["name"], body.text)
            return svc.request(rid, internal=False)
        raise InhouseError(tr("You can't do that with this request"), 403)

    @p.post("/requests/{rid}/again", status_code=201)
    @_errors
    def my_again(rid: int, request: Request):
        person = me(request)
        visible(person, rid)
        return svc.again(rid, person)

    @p.get("/files/{aid}")
    @_errors
    def my_file(aid: int, request: Request, inline: bool = False):
        person = me(request)
        a, path = svc.attachment(aid)
        visible(person, a["request_id"])
        return _file_response(path, a["filename"], inline and Path(a["filename"]).suffix.lower() in IMAGE_EXT)

    @p.get("/parts")
    def my_parts(request: Request, q: str = ""):
        me(request)
        return [{k: x[k] for k in ("id", "name", "description", "location", "material", "default_qty", "department",
                                   "times_ordered", "file", "est_time_s")} for x in svc.parts(q)]

    @p.get("/thumb/{file_id}")
    @_errors
    def thumb(file_id: int, request: Request):
        """Picture of a spare part or a request's print file (only those, not the whole library)."""
        me(request)
        used = db.one("SELECT 1 AS x FROM inhouse_parts WHERE file_id = ? AND archived = 0 UNION "
                      "SELECT 1 FROM inhouse_requests WHERE file_id = ?", (file_id, file_id))
        lib = svc.library
        if not used or not lib:
            raise InhouseError(tr("File not found"), 404)
        path = lib.thumb_path(file_id)
        if not path.is_file():
            raise InhouseError(tr("File not found"), 404)
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})

    @p.get("/scan/{token}")
    @_errors
    def my_scan(token: str, request: Request):
        """A scanned QR label: what this part is, and a button to order it again."""
        me(request)
        v = svc.by_token(token)
        return {k: v[k] for k in ("id", "ref", "title", "description", "qty", "status", "department", "requester", "part",
                                  "created_at", "ready_at", "material")}

    @p.post("/scan/{token}/again", status_code=201)
    @_errors
    def scan_again(token: str, request: Request):
        person = me(request)
        v = svc.by_token(token)
        return svc.again(v["id"], person)

    @p.get("/logo")
    def portal_logo():
        on()
        path = svc.logo_path()
        if not path:
            raise HTTPException(404)
        return _logo_response(path)

    app.include_router(p)

    @app.get("/request")
    def request_page():
        if not svc.portal_on:
            # Switched off by the print room: nothing to see, not even the login form.
            return HTMLResponse(CLOSED_PAGE, status_code=404, headers={"Cache-Control": "no-cache"})
        return FileResponse(STATIC / "request.html", headers={"Cache-Control": "no-cache"})

    return r
