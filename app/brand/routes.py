"""/api/brand: the company logo the app shows instead of PrintFarm's mark.

Which logo is used, first one found:
  1. the logo set under Settings → Logo (<data>/brand/logo.png|jpg, so backups have it)
  2. the request page's logo (app/inhouse)
  3. the logo on quotes and invoices (app/business/sales)
None of them: the browser draws PrintFarm's own mark (static/brand.js).

GET /api/brand/public and GET /api/brand/image are public (the login screen shows the logo), the rest needs a login.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ..i18n import add_translations, tr

LOGO_MAX = 3 * 1024 * 1024
LOGO_TYPES = {b"\x89PNG\r\n\x1a\n": ".png", b"\xff\xd8\xff": ".jpg"}

add_translations("da", {
    "The logo is too big. Use a picture under 3 MB.": "Logoet er for stort. Brug et billede under 3 MB.",
    "Use a PNG or JPG picture for the logo.": "Brug et PNG- eller JPG-billede til logoet.",
    "There is nowhere to save the logo": "Der er ikke noget sted at gemme logoet",
})


def _normalize(raw: bytes) -> bytes:
    from ..inhouse.service import _normalize_logo  # same rules as the request page's logo
    return _normalize_logo(raw)


def create_router(app, data_dir: Path | None) -> APIRouter:
    folder = Path(data_dir) / "brand" if data_dir else None
    r = APIRouter(prefix="/api/brand")

    def own() -> Path | None:
        if not folder or not folder.is_dir():
            return None
        return next((p for p in sorted(folder.glob("logo.*")) if p.suffix in (".png", ".jpg")), None)

    def found() -> tuple[str, Path | None]:
        p = own()
        if p:
            return "own", p
        for source, attr in (("request", "inhouse"), ("quotes", "sales")):
            svc = getattr(app.state, attr, None)
            try:
                p = svc.logo_path() if svc else None
            except Exception:  # noqa: BLE001 - a broken feature must not break the menu
                p = None
            if p and Path(p).is_file():
                return source, Path(p)
        return "", None

    def state() -> dict:
        source, p = found()
        url = f"/api/brand/image?v={int(p.stat().st_mtime)}{source}" if p else ""
        return {"logo": url, "source": source}

    app.state.brand_logo = found

    @r.get("/public")
    def public():
        return state()

    @r.get("")
    def get_state():
        return state()

    @r.get("/image")
    def image():
        _, p = found()
        if not p:
            raise HTTPException(404)
        return FileResponse(p, headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff",
                                        "Content-Security-Policy": "default-src 'none'"})

    @r.post("/logo")
    def upload(file: UploadFile = File(...)):
        if not folder:
            raise HTTPException(500, tr("There is nowhere to save the logo"))
        raw = file.file.read(LOGO_MAX + 1)
        if len(raw) > LOGO_MAX:
            raise HTTPException(413, tr("The logo is too big. Use a picture under 3 MB."))
        raw = _normalize(raw)
        ext = next((e for magic, e in LOGO_TYPES.items() if raw.startswith(magic)), None)
        if not ext:
            raise HTTPException(400, tr("Use a PNG or JPG picture for the logo."))
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("logo.*"):
            old.unlink(missing_ok=True)
        (folder / f"logo{ext}").write_bytes(raw)
        return _changed()

    @r.delete("/logo")
    def remove():
        if folder and folder.is_dir():
            for old in folder.glob("logo.*"):
                old.unlink(missing_ok=True)
        return _changed()

    def _changed() -> dict:
        st = state()
        manager = getattr(app.state, "manager", None)
        if manager:
            manager.broadcast({"type": "brand", **st})
        return st

    return r
