"""Find models: search several model sites at once, sign in where a site wants it, fetch files into the library/queue.

The sites are never called: a mock transport answers like they did when the endpoints were measured.
"""
import io
import json
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.findmodels.ranking import rank, suggest
from app.findmodels.sources import SourceError, check_public_https, license_info
from app.main import create_app
from app.slicer.models import cube_stl
from tests.queue_samples import bambu_3mf

STL = cube_stl(20)


class Sites:
    """A fake internet: each site answers like the real one did."""

    def __init__(self):
        self.calls = []
        self.broken = set()

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        host, path = req.url.host, req.url.path
        if host in self.broken:
            return httpx.Response(500, text="down")
        if host == "api.printables.com":
            body = json.loads(req.content)
            q = body["query"]
            if "searchPrints2" in q:
                return httpx.Response(200, json={"data": {"searchPrints2": {"items": [
                    {"id": "101", "name": "Benchy", "slug": "benchy", "image": {"filePath": "media/b.png"},
                     "license": {"name": "Creative Commons — Attribution — Noncommercial"},
                     "user": {"publicUsername": "Prusa"}},
                    {"id": "102", "name": "Hook", "slug": "hook", "image": None, "license": {"name": "CC0"},
                     "user": {"publicUsername": "Ann"}}]}}})
            if "morePrints" in q:
                if body["variables"]["ordering"] != "-likes_count_7_days":
                    return httpx.Response(200, json={"errors": [{"message": "bad ordering"}]})
                return httpx.Response(200, json={"data": {"morePrints": {"items": [
                    {"id": "201", "name": "Gridfinity bin", "slug": "bin", "image": {"filePath": "media/g.png"},
                     "license": {"name": "CC0"}, "user": {"publicUsername": "Zack"}}]}}})
            if "stls" in q:
                return httpx.Response(200, json={"data": {"print": {"stls": [{"id": "9", "name": "benchy.stl"}]}}})
            if "getDownloadLink" in q:
                return httpx.Response(200, json={"data": {"getDownloadLink": {
                    "ok": True, "output": {"link": "https://files.printables.com/benchy.stl"}}}})
        if host == "files.printables.com":
            return httpx.Response(200, content=STL)
        if host == "api.bambulab.com":
            if path.endswith("/select/design/nav"):
                assert req.url.params["navKey"] == "Trending"
                return httpx.Response(200, json={"hits": [{"id": 556, "title": "Fidget", "cover": "https://x/f.png",
                                                           "license": "BY", "designCreator": {"name": "Di"}}]})
            if path.endswith("/select/design2"):
                return httpx.Response(200, json={"hits": [{"id": 555, "title": "Planter", "cover": "https://x/c.png",
                                                           "license": "BY-NC-SA", "designCreator": {"name": "Bo"},
                                                           "downloadCount": 12}]})
            if path.endswith("/sendemail/code"):
                return httpx.Response(200, json={})
            if path.endswith("/user/login"):
                ok = json.loads(req.content).get("code") == "123456"
                return httpx.Response(200 if ok else 400, json={"accessToken": "mw-token"} if ok else {"error": "bad"})
            if path.endswith("/design/555"):
                return httpx.Response(200, json={"modelId": "US55abc"})
            if path.endswith("/design/555/instances"):
                return httpx.Response(200, json={"hits": [{"profileId": 77, "title": "PLA 0.2"}]})
            if "/iot-service/api/user/profile/77" in path:
                if req.headers.get("authorization") != "Bearer mw-token":
                    return httpx.Response(401)
                assert req.url.params["model_id"] == "US55abc"
                return httpx.Response(200, json={"url": "https://cdn.makerworld.test/p.3mf"})
        if host == "cdn.makerworld.test":
            return httpx.Response(200, content=bambu_3mf(sliced=False))
        if host == "api.thingiverse.com":
            if path.startswith("/search/") or path == "/popular":
                return httpx.Response(200, json={"hits": [{"id": 1, "name": "Clip", "thumbnail": "",
                                                           "public_url": "https://www.thingiverse.com/thing:1",
                                                           "creator": {"name": "Cy"}}]})
            if path == "/things/1/files":
                return httpx.Response(200, json=[{"id": 3, "name": "clips.zip", "direct_url": "https://cdn.tv.test/c.zip"}])
        if host == "cdn.tv.test":
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("parts/clip-a.stl", STL)
                z.writestr("parts/clip-b.stl", cube_stl(10))
                z.writestr("README.txt", "hi")
            return httpx.Response(200, content=buf.getvalue())
        if host == "www.makeronline.com" and path == "/api/search/model":
            return httpx.Response(200, json={"code": 0, "data": {"data": []}})
        if host == "www.nexprint.com":
            return httpx.Response(200, json={"code": 0, "data": {"pageResult": {"list": [
                {"modelId": "n1", "modelName": "Vase", "authorName": "Ed", "licenseType": 1}]}}})
        return httpx.Response(404)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    app = create_app(tmp_path / "data")
    sites = Sites()
    with TestClient(app) as c:
        app.state.models.transport = httpx.MockTransport(sites)
        app.state.models.check_url = lambda url: url      # the fake hosts don't resolve
        yield app, c, sites


def test_sites_listed_and_accounts_kept_out_of_settings(env):
    app, c, _ = env
    s = {x["id"]: x for x in c.get("/api/models/sources").json()["sources"]}
    assert {"printables", "makerworld", "thingiverse", "makeronline", "nexprint"} <= set(s)
    assert s["printables"]["login"] is None and s["makerworld"]["login"] == "code"
    assert s["nexprint"]["can_download"] is False
    c.post("/api/models/sources/thingiverse/sign-in", json={"secret": "tv-key"})
    assert all(not k.startswith("models.") for k in c.get("/api/settings").json())
    raw = app.state.db.one("SELECT value FROM settings WHERE key = 'models.accounts'")["value"]
    assert "tv-key" not in raw


def test_search_mixes_sites_and_reports_the_ones_that_fail(env):
    _, c, sites = env
    sites.broken.add("www.makeronline.com")
    r = c.get("/api/models/search", params={"q": "benchy"}).json()
    assert [h["name"] for h in r["results"]] == ["Benchy"]       # the only title with the word
    assert [h["name"] for h in r["more"]] == ["Planter", "Vase", "Hook"]   # less close: pictures first, sites mixed
    rep = {x["id"]: x for x in r["sources"]}
    assert rep["printables"]["ok"] and rep["makerworld"]["ok"]
    assert rep["thingiverse"]["login"] is True                 # needs a key just to search
    assert not rep["makeronline"]["ok"] and "makeronline" in rep["makeronline"]["error"].lower()
    benchy = r["results"][0]
    assert benchy["license"] == "CC BY-NC" and benchy["commercial"] is False and benchy["can_fetch"]
    planter = next(h for h in r["more"] if h["name"] == "Planter")
    assert planter["license"] == "CC BY-NC-SA" and planter["can_fetch"] is False   # MakerWorld: not signed in
    assert next(h for h in r["more"] if h["name"] == "Vase")["can_fetch"] is False


def test_search_one_site_and_turned_off_sites(env):
    _, c, sites = env
    r = c.get("/api/models/search", params={"q": "x", "sources": "printables"}).json()
    assert {x["id"] for x in r["sources"]} == {"printables"}
    c.put("/api/models/sources/printables", json={"on": False})
    r = c.get("/api/models/search", params={"q": "x"}).json()
    assert "printables" not in {x["id"] for x in r["sources"]}
    assert c.get("/api/models/search", params={"q": " "}).json()["results"] == []


def test_printables_file_into_library_and_queue(env):
    app, c, _ = env
    files = c.get("/api/models/printables/101/files").json()
    assert files == [{"id": "9", "name": "benchy.stl", "size": None, "kind": "stl", "extra": {}}]
    r = c.post("/api/models/fetch", json={"source": "printables", "model_id": "101", "name": "Benchy",
                                          "files": files, "queue": True})
    assert r.status_code == 201, r.text
    out = r.json()
    assert len(out["files"]) == 1 and len(out["queued"]) == 1
    f = c.get(f"/api/library/files/{out['files'][0]['id']}").json()
    assert f["ext"] == ".stl" and "Printables" in f["tags"]
    item = c.get(f"/api/queue/items/{out['queued'][0]}").json()
    assert item["file_id"] == f["id"] and item["needs_slicing"]


def test_makerworld_sign_in_with_code_then_fetch(env):
    app, c, sites = env
    assert c.get("/api/models/makerworld/555/files").status_code == 401
    assert c.post("/api/models/sources/makerworld/code", json={"email": "me@example.com"}).status_code == 200
    bad = c.post("/api/models/sources/makerworld/sign-in", json={"email": "me@example.com", "secret": "000000"})
    assert bad.status_code == 400
    ok = c.post("/api/models/sources/makerworld/sign-in", json={"email": "me@example.com", "secret": "123456"})
    mw = next(s for s in ok.json()["sources"] if s["id"] == "makerworld")
    assert mw["signed_in"] and mw["email"] == "me@example.com"
    files = c.get("/api/models/makerworld/555/files").json()
    assert files[0]["name"] == "PLA 0.2.3mf" and files[0]["extra"] == {"model_id": "US55abc"}
    out = c.post("/api/models/fetch", json={"source": "makerworld", "model_id": "555", "files": files[:1],
                                            "queue": True}).json()
    f = c.get(f"/api/library/files/{out['files'][0]['id']}").json()
    assert f["ext"] == ".3mf" and "MakerWorld" in f["tags"] and len(out["queued"]) == max(1, len(f["plates"]))
    assert c.get("/api/models/search", params={"q": "planter", "sources": "makerworld"}).json()["results"][0]["can_fetch"]
    c.delete("/api/models/sources/makerworld/sign-in")
    assert c.get("/api/models/makerworld/555/files").status_code == 401


def test_zip_is_unpacked_and_only_printable_files_kept(env):
    _, c, _ = env
    c.post("/api/models/sources/thingiverse/sign-in", json={"secret": "tv-key"})
    files = c.get("/api/models/thingiverse/1/files").json()
    out = c.post("/api/models/fetch", json={"source": "thingiverse", "model_id": "1", "files": files}).json()
    assert sorted(f["name"] for f in out["files"]) == ["clip-a", "clip-b"] and out["queued"] == []
    again = c.post("/api/models/fetch", json={"source": "thingiverse", "model_id": "1", "files": files}).json()
    assert all(f["duplicate"] for f in again["files"])


def test_search_only_site_cannot_be_fetched(env):
    _, c, _ = env
    assert c.get("/api/models/nexprint/n1/files").status_code == 400
    assert c.get("/api/models/printables/..%2Fx/files").status_code in (400, 404)


def test_download_addresses_must_be_public_https():
    for bad in ("http://files.printables.com/a.stl", "https://127.0.0.1/a.stl", "https://localhost/a",
                "https://10.0.0.5/a.stl", "file:///etc/passwd"):
        with pytest.raises(SourceError):
            check_public_https(bad)


def test_licences():
    assert license_info("CC BY-NC-SA") == ("CC BY-NC-SA", False)
    assert license_info("Creative Commons — Attribution — Noncommercial") == ("CC BY-NC", False)
    assert license_info("Creative Commons — Attribution — Share Alike") == ("CC BY-SA", True)
    assert license_info("Creative Commons — Public Domain") == ("CC0", True)
    assert license_info("CC0")[1] is True
    assert license_info("Standard Digital File License")[1] is False
    assert license_info("")[1] is None and license_info("All rights reserved")[1] is None


def hit(name, source="printables", thumb="t.png"):
    return {"name": name, "author": "", "source": source, "thumbnail": thumb}


def test_titles_that_fit_come_first_and_typos_get_a_suggestion():
    # what the sites answered for "mikita" (Rasmus, 2026-12-08)
    hits = [hit("Mikita Carbide Compact Router base"), hit("Universal Leaf Blower Gutter", "makerworld"),
            hit("Tweezers", "makeronline", ""), hit("Makita 9403 Belt sander dust port"),
            hit("初音未来 手办", "makerworld"), hit("Taki", "makeronline", ""),
            hit("Makita Beer box Longer Handle", "makerworld"), hit("Cute Anime Hatsune Miku", "makerworld"),
            hit("MakPac Name Plate", "makerworld"), hit("Universal Makita drill holder")]
    close, rest = rank(hits, "mikita")
    names = [h["name"] for h in close]
    assert names[0] == "Mikita Carbide Compact Router base"
    assert {"Makita 9403 Belt sander dust port", "Makita Beer box Longer Handle", "Universal Makita drill holder"} <= set(names)
    assert not {"Tweezers", "Taki", "Cute Anime Hatsune Miku", "初音未来 手办"} & set(names)
    assert [h["name"] for h in rest][-2:] == ["Tweezers", "Taki"]          # no picture: last
    assert suggest(hits, "mikita") == "makita"
    assert suggest(hits, "makita") == "" and suggest(hits, "router") == ""
    close, _ = rank([hit("Drill holder"), hit("Makita drill holder for the wall")], "makita drill")
    assert [h["name"] for h in close] == ["Makita drill holder for the wall"]


def test_makeronline_pictures_go_through_spoolmill_with_its_referrer(env):
    app, c, sites = env
    real = sites.__call__

    def answer(req):
        if req.url.host == "www.makeronline.com" and req.url.path == "/api/search/model":
            return httpx.Response(200, json={"code": 0, "data": {"data": [
                {"mold_id": 7, "title": "Benchy boat", "mold_image": "//img.makeronline.test/a.jpg", "license": 1}]}})
        if req.url.host == "img.makeronline.test":
            ok = req.headers.get("referer") == "https://www.makeronline.com/"
            return httpx.Response(200 if ok else 403, content=b"\x89PNG", headers={"content-type": "image/png"})
        return real(req)

    app.state.models.transport = httpx.MockTransport(answer)
    r = c.get("/api/models/search", params={"q": "benchy", "sources": "makeronline"}).json()
    thumb = r["results"][0]["thumbnail"]
    assert thumb.startswith("/api/models/thumb?") and "img.makeronline.test" in thumb
    got = c.get(thumb)
    assert got.status_code == 200 and got.headers["content-type"] == "image/png"
    assert c.get("/api/models/thumb", params={"src": "printables", "u": "https://x/a.png"}).status_code == 404


def test_model_window_gets_pictures_and_text(env):
    app, c, sites = env
    real = sites.__call__

    def answer(req):
        if req.url.host == "api.printables.com" and "summary" in json.loads(req.content)["query"]:
            return httpx.Response(200, json={"data": {"print": {"summary": "A <b>small</b> boat.<br>Prints fast.",
                                                                "images": [{"filePath": "a.png"}, {"filePath": "b.png"}]}}})
        if req.url.host == "api.bambulab.com" and req.url.path.endswith("/design/555"):
            return httpx.Response(200, json={"modelId": "US55abc", "coverUrl": "https://mw.test/cover.jpg",
                                             "summary": "<p>Planter &amp; pot</p>",
                                             "designExtension": {"design_pictures": [{"url": "https://mw.test/1.jpg"}]}})
        return real(req)

    app.state.models.transport = httpx.MockTransport(answer)
    d = c.get("/api/models/printables/101/detail").json()
    assert d["images"] == ["https://media.printables.com/a.png", "https://media.printables.com/b.png"]
    assert d["text"] == "A small boat.\nPrints fast."
    d = c.get("/api/models/makerworld/555/detail").json()
    assert d["images"] == ["https://mw.test/cover.jpg", "https://mw.test/1.jpg"] and d["text"] == "Planter & pot"
    sites.broken.add("www.nexprint.com")
    assert c.get("/api/models/nexprint/n1/detail").json() == {"images": [], "text": ""}   # a failing site: just no extras


def test_makeronline_picture_tries_the_forms_its_pages_use(env):
    app, c, sites = env

    def answer(req):
        if req.url.host == "img.makeronline.test":
            if "thumbnail" in req.url.path or req.headers.get("referer"):
                return httpx.Response(404)
            return httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})
        return sites(req)

    app.state.models.transport = httpx.MockTransport(answer)
    got = c.get("/api/models/thumb", params={"src": "makeronline", "u": "https://img.makeronline.test/m/thumbnail/a.jpg"})
    assert got.status_code == 200
    assert c.get("/api/models/thumb", params={"src": "makeronline", "u": "https://gone.makeronline.test/a.jpg"}).status_code == 404


def test_popular_models_before_a_search(env):
    _, c, sites = env
    r = c.get("/api/models/popular").json()
    assert [h["name"] for h in r["results"]] == ["Gridfinity bin", "Fidget", "Vase"]   # one of each site first
    rep = {x["id"]: x for x in r["sources"]}
    assert rep["printables"]["ok"] and rep["makerworld"]["ok"] and rep["nexprint"]["ok"]
    assert rep["thingiverse"]["login"] is True                   # needs a key for its list too
    assert rep["makeronline"]["none"] is True                    # an empty list: the page says so in one line
    gb = r["results"][0]
    assert gb["license"] == "CC0" and gb["can_fetch"] and gb["thumbnail"] == "https://media.printables.com/media/g.png"
    asked = len(sites.calls)
    again = c.get("/api/models/popular").json()                   # kept for half an hour: the sites aren't asked again
    assert [h["name"] for h in again["results"]] == ["Gridfinity bin", "Fidget", "Vase"]
    assert len(sites.calls) - asked == 2                          # only Makeronline's two tries (nothing kept)


def test_popular_one_site_and_a_broken_site(env):
    _, c, sites = env
    sites.broken.add("api.bambulab.com")
    r = c.get("/api/models/popular", params={"sources": "makerworld,thingiverse"}).json()
    assert r["results"] == []
    rep = {x["id"]: x for x in r["sources"]}
    assert set(rep) == {"makerworld", "thingiverse"} and not rep["makerworld"]["ok"]
    c.post("/api/models/sources/thingiverse/sign-in", json={"secret": "tv-key"})
    r = c.get("/api/models/popular", params={"sources": "thingiverse"}).json()
    assert [h["name"] for h in r["results"]] == ["Clip"]


def test_popular_show_more_asks_the_next_page(env):
    """Before a search, "Show more" asks each site that gave a full page for its next page."""
    app, c, _ = env
    asked = []

    def items(start, n):
        return list(range(start, start + n))

    def answer(req: httpx.Request) -> httpx.Response:
        host, path = req.url.host, req.url.path
        if host == "api.printables.com":
            limit = json.loads(req.content)["variables"]["limit"]
            asked.append(("printables", limit))
            n = min(limit, 18)                                       # the site has 18 popular models
            return httpx.Response(200, json={"data": {"morePrints": {"items": [
                {"id": str(i), "name": f"P{i}", "slug": "p", "image": None, "license": None, "user": None}
                for i in items(1, n)]}}})
        if host == "api.bambulab.com" and path.endswith("/design/nav"):
            off = int(req.url.params["offset"])
            asked.append(("makerworld", off))
            return httpx.Response(200, json={"hits": [{"id": 1000 + i, "title": f"M{i}"} for i in items(off, 12)]})
        if host == "www.nexprint.com":
            pg = req.url.params["pageNo"]
            asked.append(("nexprint", pg))
            return httpx.Response(200, json={"code": 0, "data": {"pageResult": {"list": [
                {"modelId": f"n{pg}", "modelName": f"N{pg}"}] if pg == "1" else []}}})
        return httpx.Response(404)

    app.state.models.transport = httpx.MockTransport(answer)
    one = c.get("/api/models/popular", params={"sources": "printables,makerworld,nexprint"}).json()
    rep = {x["id"]: x for x in one["sources"]}
    assert one["page"] == 1 and len(one["results"]) == 25
    assert rep["printables"]["more"] and rep["makerworld"]["more"] and not rep["nexprint"]["more"]

    two = c.get("/api/models/popular", params={"sources": "printables,makerworld", "page": 2}).json()
    names = [h["name"] for h in two["results"]]
    assert ("printables", 24) in asked and ("makerworld", 12) in asked
    assert [n for n in names if n.startswith("P")] == [f"P{i}" for i in range(13, 19)]   # the 6 after the first 12
    assert [n for n in names if n.startswith("M")] == [f"M{i}" for i in range(12, 24)]
    rep = {x["id"]: x for x in two["sources"]}
    assert not rep["printables"]["more"] and rep["makerworld"]["more"]

    # a later page with nothing left is not "no popular list": the site just has no more
    three = c.get("/api/models/popular", params={"sources": "nexprint", "page": 2}).json()
    assert three["results"] == [] and three["sources"][0]["ok"] and not three["sources"][0]["more"]
    assert c.get("/api/models/popular", params={"page": 11}).status_code == 422
