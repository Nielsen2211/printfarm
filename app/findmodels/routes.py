"""Find models: /api/models/..."""
from __future__ import annotations

from fastapi import APIRouter, FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, Field

from . import da  # noqa: F401 - registers the Danish texts
from .service import ModelFinder, say
from .sites import POPULAR_PAGES
from .sources import MODEL_ID_RE, SOURCES, NeedsLogin, SourceError


class OnIn(BaseModel):
    on: bool


class CodeIn(BaseModel):
    email: str = Field(..., max_length=200)


class SignInIn(BaseModel):
    email: str = Field("", max_length=200)
    secret: str = Field(..., max_length=4000)   # the code, password or key; a password is never stored


class FetchIn(BaseModel):
    source: str
    model_id: str
    name: str = Field("", max_length=300)
    files: list[dict] = Field(..., min_length=1, max_length=40)
    folder: str = ""
    queue: bool = False
    copies: int = Field(1, ge=1, le=1000)
    printer_id: int | None = None


def create_router(app: FastAPI) -> APIRouter:
    finder = ModelFinder(app.state.settings, app.state.db.vault, app.state.library, app.state.queue)
    app.state.models = finder
    r = APIRouter(prefix="/api/models")

    def fail(e: SourceError):
        raise HTTPException(401 if isinstance(e, NeedsLogin) else 400, say(e))

    def model_id(v: str) -> str:
        if not MODEL_ID_RE.match(v or ""):
            raise HTTPException(400, "bad model id")
        return v

    @r.get("/sources")
    def sources():
        return finder.overview()

    @r.put("/sources/{sid}")
    def set_on(sid: str, body: OnIn):
        try:
            finder.set_on(sid, body.on)
        except SourceError as e:
            fail(e)
        return finder.overview()

    @r.post("/sources/{sid}/code")
    async def send_code(sid: str, body: CodeIn):
        try:
            await finder.send_code(sid, body.email)
        except SourceError as e:
            fail(e)
        return {"ok": True}

    @r.post("/sources/{sid}/sign-in")
    async def sign_in(sid: str, body: SignInIn):
        try:
            await finder.sign_in(sid, body.email, body.secret)
        except SourceError as e:
            fail(e)
        except Exception:
            raise HTTPException(400, say(SourceError("Spoolmill cannot reach {site}. Check the internet connection.", site=getattr(SOURCES.get(sid), "name", sid))))
        return finder.overview()

    @r.delete("/sources/{sid}/sign-in")
    def sign_out(sid: str):
        finder.sign_out(sid)
        return finder.overview()

    @r.get("/search")
    async def search(q: str = Query("", max_length=200), sources: str = ""):
        only = [s for s in sources.split(",") if s] or None
        return await finder.search(q, only)

    @r.get("/popular")
    async def popular(sources: str = "", page: int = Query(1, ge=1, le=POPULAR_PAGES)):
        return await finder.popular([s for s in sources.split(",") if s] or None, page)

    @r.get("/thumb")
    async def thumb(src: str, u: str = Query(..., max_length=2000)):
        try:
            data, kind = await finder.thumb(src, u)
        except Exception:
            raise HTTPException(404, "no picture")
        return Response(data, media_type=kind, headers={"Cache-Control": "private, max-age=86400"})

    @r.get("/{sid}/{mid}/detail")
    async def detail(sid: str, mid: str):
        try:
            return await finder.detail(sid, model_id(mid))
        except SourceError as e:
            fail(e)

    @r.get("/{sid}/{mid}/files")
    async def files(sid: str, mid: str):
        try:
            return await finder.files(sid, model_id(mid))
        except SourceError as e:
            fail(e)
        except Exception:
            raise HTTPException(502, say(SourceError("Spoolmill cannot reach {site}. Check the internet connection.", site=getattr(SOURCES.get(sid), "name", sid))))

    @r.post("/fetch", status_code=201)
    async def fetch(body: FetchIn):
        try:
            return await finder.fetch(body.source, model_id(body.model_id), body.files, name=body.name,
                                      folder=body.folder, to_queue=body.queue, copies=body.copies,
                                      printer_id=body.printer_id)
        except SourceError as e:
            fail(e)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except Exception:
            raise HTTPException(502, say(SourceError("The download failed. Try again.")))

    return r
