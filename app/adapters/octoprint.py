"""Printers controlled by OctoPrint (most Marlin printers over USB)."""
from __future__ import annotations

from pathlib import Path

from ..models import AdapterError, PrinterState, Status
from .polling import PollingAdapter
from ..i18n import tr


def parse(job: dict, printer: dict | None) -> PrinterState:
    text = (job.get("state") or "").lower()
    prog = job.get("progress") or {}
    completion = prog.get("completion")
    name = ((job.get("job") or {}).get("file") or {}).get("name")
    if text.startswith("offline after error") or text.startswith("error"):
        status = Status.ERROR
    elif text.startswith("offline") or text.startswith("closed") or text.startswith("detecting") or text.startswith("connecting"):
        status = Status.OFFLINE
    elif text.startswith("printing") or text.startswith("starting") or text.startswith("cancelling") or text.startswith("finishing"):
        status = Status.PRINTING
    elif text.startswith("paus") or text.startswith("resuming"):
        status = Status.PAUSED
    elif name and completion is not None and completion >= 99.9:
        status = Status.FINISHED
    else:
        status = Status.IDLE
    temps = (printer or {}).get("temperature") or {}
    tool = temps.get("tool0") or {}
    bed = temps.get("bed") or {}
    return PrinterState(
        status=status,
        progress=round(completion, 1) if completion is not None else None,
        remaining_s=prog.get("printTimeLeft") if status in (Status.PRINTING, Status.PAUSED) else None,
        elapsed_s=prog.get("printTime") if status in (Status.PRINTING, Status.PAUSED) else None,
        job_name=Path(name).stem if name else None,
        nozzle_temp=tool.get("actual"),
        nozzle_target=tool.get("target"),
        bed_temp=bed.get("actual"),
        bed_target=bed.get("target"),
        error=job.get("error") or (job.get("state") if status == Status.ERROR else None),
    )


def parse_softwareupdate(r: dict) -> dict:
    """OctoPrint's Software Update plugin (``/plugin/softwareupdate/check``) → firmware components.

    This is OctoPrint and its plugins; the printer's own firmware (Marlin, ...) is flashed by hand."""
    comps = []
    for tid, info in (r.get("information") or {}).items():
        if not isinstance(info, dict):
            continue
        local = (info.get("information") or {}).get("local") or {}
        remote = (info.get("information") or {}).get("remote") or {}
        update = bool(info.get("updateAvailable"))
        comps.append({"id": tid, "name": info.get("displayName") or tid,
                      "version": str(info.get("displayVersion") or local.get("name") or local.get("value") or ""),
                      "latest": str(remote.get("name") or remote.get("value") or "") or None,
                      "update": update, "can_install": update and bool(info.get("updatePossible")),
                      "note": "" if not update or info.get("updatePossible") else "not_possible",
                      "release_notes": info.get("releaseNotes") or remote.get("release_notes") or ""})
    comps.sort(key=lambda c: (c["id"] != "octoprint", not c["update"], c["name"].lower()))
    return {"components": comps, "busy": bool(r.get("busy")) or r.get("status") == "inProgress"}


class OctoPrintAdapter(PollingAdapter):
    kind = "octoprint"
    accepts = (".gcode",)
    capabilities = PollingAdapter.capabilities | {"gcode"}
    secret_keys = ("api_key",)

    def headers(self):
        return {"X-Api-Key": self.config.get("api_key", "")}

    async def poll(self):
        job = (await self.request("GET", "/api/job")).json()
        printer = None
        if self._client:
            r = await self._client.get("/api/printer")  # 409 when the printer is not connected
            if r.status_code == 200:
                printer = r.json()
        st = parse(job, printer)
        if st.status == Status.OFFLINE:
            st.error = tr("OctoPrint is running, but the printer isn't connected")
        return st

    async def pause(self):
        await self.request("POST", "/api/job", json={"command": "pause", "action": "pause"})

    async def resume(self):
        await self.request("POST", "/api/job", json={"command": "pause", "action": "resume"})

    async def cancel(self):
        await self.request("POST", "/api/job", json={"command": "cancel"})

    async def send_gcode(self, script):
        lines = [x.strip() for x in script.splitlines() if x.strip() and not x.strip().startswith(";")]
        await self.request("POST", "/api/printer/command", json={"commands": lines})

    firmware_method = "printfarm"
    firmware_checks_online = True

    async def firmware(self):
        try:
            return parse_softwareupdate((await self.request("GET", "/plugin/softwareupdate/check", timeout=60)).json())
        except ValueError as e:
            raise AdapterError("Unexpected answer from OctoPrint") from e

    async def refresh_firmware(self):
        await self.request("GET", "/plugin/softwareupdate/check", params={"force": "true"}, timeout=120)

    async def update_firmware(self, ids):
        # OctoPrint updates in the background and restarts; firmware()["busy"] tells when it is done.
        await self.request("POST", "/plugin/softwareupdate/update", json={"targets": list(ids)}, timeout=60)

    async def describe(self):
        try:
            profiles = (await self.request("GET", "/api/printerprofiles")).json().get("profiles") or {}
            p = next((x for x in profiles.values() if x.get("default")), None) or next(iter(profiles.values()), {})
            name = p.get("name") or ""
            return {"name": "" if name.lower() == "default" else name, "model": p.get("model") or ""}
        except (AdapterError, ValueError, StopIteration):
            return {}

    async def start_print(self, path, filename, options):
        with open(path, "rb") as fh:
            await self.request("POST", "/api/files/local", files={"file": (filename, fh)},
                               data={"select": "true", "print": "true"}, timeout=300)


class OctoPrintAuthorizer:
    """OctoPrint's "Application Keys" flow: the user clicks Allow in OctoPrint instead of copying an API key.

    start(host) asks OctoPrint for a key; we then poll once a second (OctoPrint drops the request if
    nobody polls for 5 s) until the user allows or denies it, or 3 minutes pass.
    """

    def __init__(self):
        self.sessions: dict[str, dict] = {}

    async def start(self, host: str) -> dict:
        import asyncio
        import uuid

        import httpx

        from .polling import base_url
        url = base_url(host)
        if not url:
            raise AdapterError(tr("Missing address"))
        client = httpx.AsyncClient(base_url=url, timeout=5.0, trust_env=False)
        try:
            probe = await client.get("/plugin/appkeys/probe")
        except httpx.HTTPError as e:
            await client.aclose()
            raise AdapterError(tr("Couldn't reach OctoPrint at {host}", host=host)) from e
        if probe.status_code != 204:
            await client.aclose()
            raise AdapterError(tr("This OctoPrint doesn't support one-click approval. Use an API key instead."))
        r = await client.post("/plugin/appkeys/request", json={"app": "Spoolmill"})
        if r.status_code not in (200, 201):
            await client.aclose()
            raise AdapterError(tr("OctoPrint refused the request ({code})", code=r.status_code))
        body = r.json() if r.content else {}
        poll = r.headers.get("location") or f"/plugin/appkeys/request/{body.get('app_token')}"
        sid = uuid.uuid4().hex[:12]
        sess = {"status": "pending", "api_key": None, "auth_dialog": body.get("auth_dialog") or url, "host": host}
        self.sessions[sid] = sess

        async def run():
            try:
                for _ in range(180):
                    await asyncio.sleep(1)
                    try:
                        p = await client.get(poll)
                    except httpx.HTTPError:
                        continue
                    if p.status_code == 200:
                        sess.update(status="granted", api_key=p.json().get("api_key"))
                        return
                    if p.status_code == 404:
                        sess["status"] = "denied"
                        return
                sess["status"] = "timeout"
            finally:
                await client.aclose()

        sess["task"] = asyncio.create_task(run())
        return {"id": sid, "auth_dialog": sess["auth_dialog"]}

    def status(self, sid: str) -> dict | None:
        s = self.sessions.get(sid)
        if not s:
            return None
        return {"status": s["status"], "api_key": s["api_key"], "auth_dialog": s["auth_dialog"]}
