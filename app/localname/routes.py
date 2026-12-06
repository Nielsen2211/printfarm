"""/api/localname: the easy address on the home network (printfarm.local)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..i18n import add_translations, tr
from .names import clean_name, valid_name
from .service import LocalName

add_translations("da", {
    "Use letters, numbers and dashes, for example printfarm or workshop.":
        "Brug bogstaver, tal og bindestreger, fx printfarm eller vaerksted.",
})


class NameIn(BaseModel):
    enabled: bool = True
    name: str = Field("printfarm", max_length=80)


def create_router(app, db) -> APIRouter:
    def port() -> int:
        return int(getattr(app.state, "port", None) or 8080)

    svc = LocalName(db, port)
    app.state.localname = svc
    r = APIRouter(prefix="/api/localname")

    @r.get("")
    def get_state():
        return svc.state()

    @r.put("")
    async def put_state(body: NameIn):
        name = clean_name(body.name)
        if not valid_name(name):
            raise HTTPException(400, tr("Use letters, numbers and dashes, for example printfarm or workshop."))
        svc.prefs.update({"enabled": body.enabled, "name": name})
        await svc.start()
        return svc.state()

    return r
