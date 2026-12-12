"""The built-in model sources.

None of these sites has a partnership with Spoolmill. Printables, MakerWorld, Makeronline and Nexprint are asked the
same things their own web pages ask; Thingiverse has an official API that needs a key. Any of them can change or
close these without notice, so every call fails softly: one site failing never stops the others.
The popular lists (``popular()``) try the forms the sites' own front pages use, one after the other, and give up
quietly: the page then shows the other sites' lists and a one-line note.
Endpoints as measured by the MIT-licensed OrcaSlicer-Model-Search-Plugin (github.com/tommasobbianchi), autumn 2026.
"""
from __future__ import annotations

from urllib.parse import quote

import httpx

from .sources import (BROWSER_UA, Hit, ModelSource, NeedsLogin, RemoteFile, SourceError, kind_of, license_info,
                      need_json, plain_text, register_source)

CC = {
    "CC0": "CC0", "BY": "CC BY", "BY-SA": "CC BY-SA", "BY-NC": "CC BY-NC", "BY-NC-SA": "CC BY-NC-SA",
    "BY-ND": "CC BY-ND", "BY-NC-ND": "CC BY-NC-ND",
}
CC_BY_NUMBER = {0: "CC0", 1: "CC BY", 2: "CC BY-SA", 3: "CC BY-NC", 4: "CC BY-NC-SA", 5: "CC BY-ND",
                6: "CC BY-NC-ND", 7: "CC0"}
CC_URL = {
    "CC0": "https://creativecommons.org/publicdomain/zero/1.0/",
    "CC BY": "https://creativecommons.org/licenses/by/4.0/",
    "CC BY-SA": "https://creativecommons.org/licenses/by-sa/4.0/",
    "CC BY-NC": "https://creativecommons.org/licenses/by-nc/4.0/",
    "CC BY-NC-SA": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    "CC BY-ND": "https://creativecommons.org/licenses/by-nd/4.0/",
    "CC BY-NC-ND": "https://creativecommons.org/licenses/by-nc-nd/4.0/",
}
LIMIT = 30
POPULAR = 12          # models per site and page on the page before a search
POPULAR_PAGES = 10    # "Show more" stops here


def _hit(source, id, name, *, author="", thumbnail="", url="", license="", downloads=None, likes=None) -> Hit:
    lic, commercial = license_info(license)
    return Hit(source=source, id=str(id), name=name or "Untitled", author=author or "", thumbnail=thumbnail or "",
               url=url, license=lic, license_url=CC_URL.get(lic, ""), commercial=commercial,
               downloads=downloads if isinstance(downloads, int) else None,
               likes=likes if isinstance(likes, int) else None)


# ---------------------------------------------------------------- Printables (Prusa)

class Printables(ModelSource):
    id, name, site = "printables", "Printables", "printables.com"
    API = "https://api.printables.com/graphql/"
    SEARCH = ("query Search($query: String!, $limit: Int) { searchPrints2(query: $query, limit: $limit) {"
              " items { id name slug image { filePath } license { name } user { publicUsername } } } }")
    FILES = "query Files($id: ID!) { print(id: $id) { stls { id name } } }"
    DETAIL = "query Detail($id: ID!) { print(id: $id) { summary images { filePath } } }"
    POPULAR_Q = ("query Popular($limit: Int!, $ordering: String) { morePrints(limit: $limit, ordering: $ordering) {"
                 " items { id name slug image { filePath } license { name } user { publicUsername } } } }")
    ORDERINGS = ("-likes_count_7_days", "-popularity", "-likes_count")   # trending first, then all-time popular
    LINK = ("mutation Link($id: ID!, $printId: ID!) { getDownloadLink(id: $id, printId: $printId, fileType: stl,"
            " source: model_detail) { ok output { link } } }")

    async def _gql(self, client, query, variables):
        r = await client.post(self.API, json={"query": query, "variables": variables},
                              headers={"User-Agent": BROWSER_UA, "Content-Type": "application/json"})
        body = need_json(r, self.name)
        if body.get("errors"):
            raise SourceError("{site} answered: {error}", site=self.name, error=body["errors"][0].get("message", ""))
        return body.get("data") or {}

    async def search(self, client, query, account):
        data = await self._gql(client, self.SEARCH, {"query": query, "limit": LIMIT})
        return self._hits((data.get("searchPrints2") or {}).get("items"))

    async def popular(self, client, account, page=1):
        # morePrints has no page number we know of, so a later page asks for all models up to it and keeps the last ones
        err = None
        for ordering in self.ORDERINGS:
            try:
                data = await self._gql(client, self.POPULAR_Q, {"limit": POPULAR * page, "ordering": ordering})
            except SourceError as e:
                err = e
                continue
            hits = self._hits((data.get("morePrints") or {}).get("items"))
            if hits:
                return hits[POPULAR * (page - 1):POPULAR * page]
        if err:
            raise err
        return []

    def _hits(self, items):
        out = []
        for it in items or []:
            path = (it.get("image") or {}).get("filePath") or ""
            out.append(_hit(self.id, it.get("id"), it.get("name"),
                            author=(it.get("user") or {}).get("publicUsername", ""),
                            thumbnail=f"https://media.printables.com/{path}" if path else "",
                            url=f"https://www.printables.com/model/{it.get('id')}-{it.get('slug', '')}",
                            license=(it.get("license") or {}).get("name", "")))
        return out

    async def detail(self, client, model_id):
        p = (await self._gql(client, self.DETAIL, {"id": model_id})).get("print") or {}
        return {"images": [f"https://media.printables.com/{i['filePath']}" for i in p.get("images") or [] if i.get("filePath")],
                "text": plain_text(p.get("summary"))}

    async def files(self, client, model_id, account):
        data = await self._gql(client, self.FILES, {"id": model_id})
        return [RemoteFile(id=str(s["id"]), name=s.get("name") or f"part-{s['id']}.stl",
                           kind=kind_of(s.get("name") or ".stl"))
                for s in ((data.get("print") or {}).get("stls") or []) if s.get("id")]

    async def link(self, client, model_id, file, account):
        data = await self._gql(client, self.LINK, {"id": file.id, "printId": model_id})
        got = data.get("getDownloadLink") or {}
        link = (got.get("output") or {}).get("link")
        if not got.get("ok") or not link:
            raise SourceError("{site} gave no download for {name}.", site=self.name, name=file.name)
        return link


# ---------------------------------------------------------------- MakerWorld (Bambu Lab)

class MakerWorld(ModelSource):
    id, name, site = "makerworld", "MakerWorld", "makerworld.com"
    login = "code"
    login_help = "Your Bambu Lab account. Bambu e-mails you a six-digit code; no password is used or kept."
    API = "https://api.bambulab.com/v1"

    def _h(self, account=None):
        h = {"User-Agent": BROWSER_UA, "Referer": "https://makerworld.com/"}
        if account:
            h["Authorization"] = "Bearer " + account
        return h

    async def search(self, client, query, account):
        r = await client.get(f"{self.API}/search-service/select/design2",
                             params={"keyword": query, "limit": str(LIMIT)}, headers=self._h())
        return self._hits(need_json(r, self.name).get("hits"))

    async def popular(self, client, account, page=1):
        # the "Trending" tab of makerworld.com, else the search sorted by how hot a model is
        offset = str(POPULAR * (page - 1))
        tries = [(f"{self.API}/search-service/select/design/nav",
                  {"navKey": "Trending", "offset": offset, "limit": str(POPULAR)}),
                 (f"{self.API}/search-service/select/design2",
                  {"keyword": "", "orderBy": "hotScore", "offset": offset, "limit": str(POPULAR)})]
        err = None
        for url, params in tries:
            try:
                body = need_json(await client.get(url, params=params, headers=self._h()), self.name)
            except SourceError as e:
                err = e
                continue
            hits = self._hits(body.get("hits") if isinstance(body, dict) else None)
            if hits:
                return hits[:POPULAR]
        if err:
            raise err
        return []

    def _hits(self, items):
        out = []
        for it in items or []:
            if not isinstance(it, dict) or not it.get("id"):
                continue
            lic = it.get("license") or ""
            out.append(_hit(self.id, it.get("id"), it.get("title"),
                            author=(it.get("designCreator") or {}).get("name", ""), thumbnail=it.get("cover", ""),
                            url=f"https://makerworld.com/en/models/{it.get('id')}", license=CC.get(lic, lic),
                            downloads=it.get("downloadCount"), likes=it.get("likeCount")))
        return out

    async def detail(self, client, model_id):
        d = need_json(await client.get(f"{self.API}/design-service/design/{model_id}", headers=self._h()), self.name)
        pics = (d.get("designExtension") or {}).get("design_pictures") or []
        imgs = [p.get("url") for p in pics if p.get("url")]
        if d.get("coverUrl") and d["coverUrl"] not in imgs:
            imgs.insert(0, d["coverUrl"])
        return {"images": imgs, "text": plain_text(d.get("summary") or d.get("details"))}

    async def files(self, client, model_id, account):
        if not account:
            raise NeedsLogin("Sign in to {site} to download from it.", site=self.name)
        d = need_json(await client.get(f"{self.API}/design-service/design/{model_id}", headers=self._h()), self.name)
        inst = need_json(await client.get(f"{self.API}/design-service/design/{model_id}/instances", headers=self._h()),
                         self.name)
        out = []
        for h in inst.get("hits") or []:
            if h.get("profileId"):
                title = h.get("title") or f"profile-{h['profileId']}"
                out.append(RemoteFile(id=str(h["profileId"]), name=title + ".3mf", kind="3mf",
                                      extra={"model_id": d.get("modelId") or ""}))
        return out

    async def link(self, client, model_id, file, account):
        if not account:
            raise NeedsLogin("Sign in to {site} to download from it.", site=self.name)
        r = await client.get(f"{self.API}/iot-service/api/user/profile/{file.id}",
                             params={"model_id": file.extra.get("model_id", "")}, headers=self._h(account))
        link = need_json(r, self.name).get("url")
        if not link:
            raise SourceError("{site} gave no download for {name}.", site=self.name, name=file.name)
        return link

    async def send_code(self, client, email):
        r = await client.post(f"{self.API}/user-service/user/sendemail/code", json={"email": email, "type": "codeLogin"},
                              headers=self._h())
        if r.status_code != 200:
            raise SourceError("{site} would not send a code. Check the e-mail address.", site=self.name)

    async def sign_in(self, client, email, secret):
        r = await client.post(f"{self.API}/user-service/user/login", json={"account": email, "code": secret},
                              headers=self._h())
        if r.status_code != 200:
            raise SourceError("{site} did not accept the code. Ask for a new one.", site=self.name)
        token = (r.json() or {}).get("accessToken") or ""
        if not token:
            raise SourceError("{site} wants one more sign-in step that Spoolmill can't do.", site=self.name)
        return token


# ---------------------------------------------------------------- Thingiverse (UltiMaker)

class Thingiverse(ModelSource):
    id, name, site = "thingiverse", "Thingiverse", "thingiverse.com"
    login, login_for = "token", "search"
    login_help = "Thingiverse only answers apps with a key. Paste an app token from your Thingiverse developer account."
    API = "https://api.thingiverse.com"

    def _h(self, account):
        return {"Authorization": "Bearer " + account, "User-Agent": "Spoolmill"}

    async def search(self, client, query, account):
        if not account:
            raise NeedsLogin("Add your {site} key to search it.", site=self.name)
        r = await client.get(f"{self.API}/search/{quote(query)}", params={"type": "things", "per_page": LIMIT},
                             headers=self._h(account))
        body = need_json(r, self.name)
        return self._hits(body.get("hits") if isinstance(body, dict) else body)

    async def popular(self, client, account, page=1):
        if not account:
            raise NeedsLogin("Add your {site} key to search it.", site=self.name)
        r = await client.get(f"{self.API}/popular", params={"per_page": POPULAR, "page": page}, headers=self._h(account))
        body = need_json(r, self.name)
        return self._hits(body.get("hits") if isinstance(body, dict) else body)[:POPULAR]

    def _hits(self, items):
        out = []
        for it in items or []:
            if not isinstance(it, dict):
                continue
            out.append(_hit(self.id, it.get("id"), it.get("name"), author=(it.get("creator") or {}).get("name", ""),
                            thumbnail=it.get("preview_image") or it.get("thumbnail", ""),
                            url=it.get("public_url") or f"https://www.thingiverse.com/thing:{it.get('id')}",
                            license=it.get("license", ""), likes=it.get("like_count")))
        return out

    async def files(self, client, model_id, account):
        if not account:
            raise NeedsLogin("Add your {site} key to search it.", site=self.name)
        body = need_json(await client.get(f"{self.API}/things/{model_id}/files", headers=self._h(account)), self.name)
        return [RemoteFile(id=str(f["id"]), name=f.get("name") or f"file-{f['id']}", size=f.get("size"),
                           kind=kind_of(f.get("name") or ""),
                           extra={"url": f.get("direct_url") or f.get("download_url") or ""})
                for f in body or [] if isinstance(f, dict) and f.get("id")]

    async def link(self, client, model_id, file, account):
        url = file.extra.get("url") or ""
        if not url:
            raise SourceError("{site} gave no download for {name}.", site=self.name, name=file.name)
        if url.startswith(self.API):   # the API's own download address wants the key; it then sends us on
            url += ("&" if "?" in url else "?") + "access_token=" + quote(account or "")
        return url


# ---------------------------------------------------------------- Makeronline (Anycubic)

class Makeronline(ModelSource):
    id, name, site = "makeronline", "Makeronline", "makeronline.com"
    login = "password"
    login_help = "Your Anycubic account. The password goes straight to Anycubic and is not kept; only the sign-in is."
    thumb_referer = "https://www.makeronline.com/"
    BASE = "https://www.makeronline.com"
    CAS = "https://cas.anycubic.com/api/login"
    CAS_CLIENT, CAS_APP = "69ce24b6eaf78e597ac0", "ac_maker_online"

    def _abs(self, url: str) -> str:
        url = url.strip()
        if url.startswith("http://"):
            url = "https://" + url[7:]
        return "https:" + url if url.startswith("//") else self.BASE + url if url.startswith("/") else url

    def thumb_candidates(self, url):
        # Makeronline's list gives a "thumbnail" picture; its pages show the "400x300" one, which is not always made
        out = [url]
        if "thumbnail" in url:
            out.append(url.replace("thumbnail", "400x300"))
        base = url.split("?")[0]
        if base != url:
            out.append(base)
        return out

    async def popular(self, client, account, page=1):
        # an empty search is the site's own front list; its "hot" order first, else the order it picks itself
        for order in ("hot", ""):
            hits = await self.search(client, "", account, size=POPULAR, order=order, page=page)
            if hits:
                return hits[:POPULAR]
        return []

    async def search(self, client, query, account, size=LIMIT, order="", page=1):
        r = await client.post(f"{self.BASE}/api/search/model", json={
            "keyword": query, "page": page, "page_size": size, "order": order, "search": 1, "weight": 1, "print_type": 0,
            "category_id": "", "color": "", "license": "", "award": "", "exclusive": "", "is_free": ""},
            headers={"User-Agent": BROWSER_UA})
        body = need_json(r, self.name)
        if body.get("code") != 0:
            return []
        out = []
        for it in (body.get("data") or {}).get("data") or []:
            out.append(_hit(self.id, it.get("mold_id"), it.get("title"),
                            author=it.get("show_user_name") or it.get("user_name", ""),
                            thumbnail=self._abs(it.get("mold_image") or ""),
                            url=it.get("target_url") or f"{self.BASE}/model/{it.get('mold_id')}.html",
                            license=CC_BY_NUMBER.get(it.get("license"), "")))
        return out

    async def detail(self, client, model_id):
        body = need_json(await client.get(f"{self.BASE}/api/mold/detail", params={"id": model_id},
                                          headers={"User-Agent": BROWSER_UA}), self.name)
        d = (body.get("data") or {}) if body.get("code") == 0 else {}
        return {"images": [self._abs(i["url"]) for i in d.get("images") or [] if isinstance(i, dict) and i.get("url")],
                "text": plain_text(d.get("description") or d.get("content"))}

    async def files(self, client, model_id, account):
        if not account:
            raise NeedsLogin("Sign in to {site} to download from it.", site=self.name)
        body = need_json(await client.get(f"{self.BASE}/api/mold/detail", params={"id": model_id},
                                          headers={"User-Agent": BROWSER_UA}), self.name)
        if body.get("code") != 0:
            raise SourceError("{site} answered: {error}", site=self.name, error=body.get("message", ""))
        return [RemoteFile(id=str(f["key"]), name=f.get("file_name") or f"file-{f.get('file_id', '')}",
                           kind=kind_of(f.get("file_name") or ""))
                for f in (body.get("data") or {}).get("files") or [] if f.get("key")]

    async def link(self, client, model_id, file, account):
        if not account:
            raise NeedsLogin("Sign in to {site} to download from it.", site=self.name)
        r = await client.post(f"{self.BASE}/api/file/download",
                              json={"key": file.id, "file_type": 1, "mold_id": int(model_id), "is_batch_down": 0},
                              headers={"User-Agent": BROWSER_UA, "Authorization": account})
        body = need_json(r, self.name)
        if body.get("code") == 1003:
            raise SourceError("{site} wants a picture check for this download. Download it on the site instead.",
                              site=self.name)
        if body.get("code") != 0 or not isinstance(body.get("data"), str):
            raise SourceError("{site} gave no download for {name}.", site=self.name, name=file.name)
        return body["data"]

    async def sign_in(self, client, email, secret):
        r = await client.post(self.CAS, params={"clientId": self.CAS_CLIENT, "responseType": "code",
                                                "redirectUri": self.BASE, "scope": "read", "state": self.CAS_APP},
                              json={"application": self.CAS_APP, "organization": "anycubic", "username": email,
                                    "password": secret, "remember": True, "isRecMarEmail": False, "type": "code"},
                              headers={"User-Agent": BROWSER_UA})
        body = need_json(r, "Anycubic")
        data = body.get("data")
        code = data if isinstance(data, str) else (data or {}).get("code") if isinstance(data, dict) else ""
        if body.get("status") != "ok" or not code:
            raise SourceError("Anycubic did not accept the e-mail and password.")
        r = await client.get(f"{self.BASE}/api/login", params={"code": code, "state": self.CAS_APP},
                             headers={"User-Agent": BROWSER_UA})
        token = ((need_json(r, self.name).get("data") or {}).get("access_token")) or ""
        if not token:
            raise SourceError("{site} did not accept the sign-in. Try again.", site=self.name)
        return token


# ---------------------------------------------------------------- Nexprint (Elegoo): search only

class Nexprint(ModelSource):
    id, name, site = "nexprint", "Nexprint", "nexprint.com"
    can_download = False
    BASE = "https://www.nexprint.com"

    async def popular(self, client, account, page=1):
        return (await self.search(client, "", account, size=POPULAR, page=page))[:POPULAR]

    async def search(self, client, query, account, size=LIMIT, page=1):
        r = await client.get(f"{self.BASE}/gateway/api/v1/model-library-server/model-base-info/search",
                             params={"keyword": query, "pageNo": str(page), "pageSize": str(size)},
                             headers={"User-Agent": BROWSER_UA})
        body = need_json(r, self.name)
        if body.get("code") != 0:
            return []
        return [_hit(self.id, it.get("modelId"), it.get("modelName"),
                     author=it.get("authorName") or (it.get("author") or {}).get("nickname", ""),
                     thumbnail=it.get("coverImgUrl", ""), url=f"{self.BASE}/models/{it.get('modelId')}",
                     license=CC_BY_NUMBER.get(it.get("licenseType"), ""))
                for it in ((body.get("data") or {}).get("pageResult") or {}).get("list") or []]

    async def detail(self, client, model_id):
        body = need_json(await client.get(f"{self.BASE}/gateway/api/v1/model-library-server/model-base-info/get",
                                          params={"id": model_id}, headers={"User-Agent": BROWSER_UA}), self.name)
        d = (body.get("data") or {}) if body.get("code") == 0 else {}
        return {"images": [p.get("fileUrl") for p in d.get("modelPicList") or [] if p.get("fileUrl")],
                "text": plain_text(d.get("modelDesc") or d.get("description"))}


for _src in (Printables(), MakerWorld(), Thingiverse(), Makeronline(), Nexprint()):
    register_source(_src)
