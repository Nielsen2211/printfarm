"""Download a printer's product photo from its maker's web shop (only on the owner's install, then cached)."""
from __future__ import annotations

import json
import logging
import re
from html import unescape
from urllib.parse import quote, urljoin, urlparse, urlencode, parse_qsl, urlunparse

import httpx

from .catalog import Model

log = logging.getLogger(__name__)

MAX_BYTES = 6 * 1024 * 1024
HEADERS = {"User-Agent": "Mozilla/5.0 (Spoolmill; +self-hosted) AppleWebKit/537.36 (KHTML, like Gecko)",
           "Accept-Language": "en"}
_COMBO = re.compile(r"\b(combo|ams|ace)\b", re.I)
# Words in a file name or alt text that mean an advert, not a clean product shot ("best printer 2025", sale banners ...)
_NOT_CLEAN = {"banner", "banners", "award", "awards", "best", "sale", "sales", "deal", "deals", "discount", "off", "vs",
              "versus", "compare", "comparison", "review", "reviews", "poster", "video", "lifestyle", "scene", "kv",
              "promo", "promotion", "blackfriday", "black", "friday", "gift", "coupon", "winner", "ranking", "top10", "top5"}
_YEAR = re.compile(r"^20[1-3]\d$")
_META = re.compile(r"<meta\b[^>]*>", re.I)
_ATTR = re.compile(r'([a-zA-Z:_-]+)\s*=\s*("([^"]*)"|\'([^\']*)\')')

MAGIC = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"GIF8", "image/gif"))


class PictureError(Exception):
    pass


def sniff(data: bytes) -> str | None:
    """Image type from the first bytes (never trust a server's Content-Type alone)."""
    for magic, ctype in MAGIC:
        if data.startswith(magic):
            return ctype
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "image/avif"
    return None


def absolute(url: str, base: str) -> str:
    url = unescape((url or "").strip())
    if url.startswith("//"):
        url = "https:" + url
    return urljoin(base, url)


def sized(url: str, width: int = 900) -> str:
    """Ask a Shopify CDN for a reasonable size instead of the 4000 px original."""
    p = urlparse(url)
    if "cdn.shopify.com" in p.netloc or "/cdn/shop/" in p.path:
        q = [(k, v) for k, v in parse_qsl(p.query) if k != "width"] + [("width", str(width))]
        return urlunparse(p._replace(query=urlencode(q)))
    return url


def og_image(html: str, base: str) -> str | None:
    """The page's og:image (or twitter:image) as an absolute URL."""
    found = {}
    for tag in _META.findall(html[:400_000]):
        attrs = {m.group(1).lower(): (m.group(3) if m.group(3) is not None else m.group(4)) for m in _ATTR.finditer(tag)}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        if key in ("og:image", "og:image:secure_url", "twitter:image") and attrs.get("content"):
            found.setdefault(key, attrs["content"])
    for key in ("og:image:secure_url", "og:image", "twitter:image"):
        if key in found:
            return absolute(found[key], base)
    return None


def is_clean(url: str, alt: str = "") -> bool:
    """A product shot rather than an advert, judged by its file name and alt text."""
    name = urlparse(url or "").path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    words = set(re.split(r"[^a-z0-9]+", f"{name} {alt or ''}".lower()))
    return not (words & _NOT_CLEAN or any(_YEAR.match(w) for w in words))


def shop_images(product: dict, base: str) -> list[str]:
    """Every picture of a Shopify product (main one first), clean product shots before the rest."""
    seen, out = set(), []
    media = product.get("media") or []
    alts = {(m.get("src") or "").split("?")[0]: m.get("alt") or "" for m in media if isinstance(m, dict)}
    raw = [product.get("featured_image")] + list(product.get("images") or [])
    raw += [v.get("featured_image") for v in product.get("variants") or []]
    for img in raw:
        src = img.get("src") if isinstance(img, dict) else img
        if not src:
            continue
        url = absolute(src, base)
        k = url.split("?")[0]
        if k not in seen:
            seen.add(k)
            out.append((url, alts.get(src.split("?")[0], "")))
    return [sized(u) for u, a in out if is_clean(u, a)] + [sized(u) for u, a in out if not is_clean(u, a)]


def shop_image(product: dict, combo: bool, base: str) -> str | None:
    """Pick the picture from a Shopify product JSON: the combo variant's image when asked, else the main one."""
    variants = product.get("variants") or []

    def variant_img(v):
        img = v.get("featured_image")
        return (img.get("src") if isinstance(img, dict) else img) or None

    wanted = [v for v in variants if bool(_COMBO.search(v.get("title") or "")) == combo and variant_img(v)
              and is_clean(variant_img(v))]
    src = variant_img(wanted[0]) if wanted else None
    if not src:
        if combo and not _COMBO.search(product.get("title") or "") and not any(_COMBO.search(v.get("title") or "") for v in variants):
            return None  # no combo here: let the next source (a search) find it
        imgs = shop_images(product, base)
        return imgs[0] if imgs else None
    return sized(absolute(src, base))


def search_image(result: dict, query: str, base: str) -> str | None:
    """First product from Shopify's search suggestions whose title holds every word of the query."""
    products = ((result.get("resources") or {}).get("results") or {}).get("products") or []
    words = [w for w in re.split(r"\W+", query.lower()) if w]
    combo = bool(_COMBO.search(query))
    for p in products:
        title = (p.get("title") or "").lower()
        if all(w in title for w in words) and (combo or not _COMBO.search(title)) and p.get("image") and is_clean(p["image"]):
            return sized(absolute(p["image"], base))
    return None


async def _get(client: httpx.AsyncClient, url: str) -> httpx.Response:
    r = await client.get(url, headers=HEADERS, follow_redirects=True)
    r.raise_for_status()
    return r


async def image_url(client: httpx.AsyncClient, source: tuple, combo: bool) -> str | None:
    kind = source[0]
    if kind == "shop":
        _, base, handle = source
        data = (await _get(client, f"{base}/products/{handle}.js")).json()
        return shop_image(data, combo, base)
    if kind == "search":
        _, base, query = source
        url = f"{base}/search/suggest.json?q={quote(query)}&resources[type]=product&resources[limit]=10"
        return search_image((await _get(client, url)).json(), query, base)
    if kind == "page":
        r = await _get(client, source[1])
        url = og_image(r.text, str(r.url))
        return url if url and is_clean(url) else None
    if kind == "image":
        return source[1]
    return None


async def download_image(client: httpx.AsyncClient, url: str) -> tuple[bytes, str]:
    if urlparse(url).scheme not in ("http", "https"):
        raise PictureError("Only http and https addresses work")
    async with client.stream("GET", url, headers=HEADERS, follow_redirects=True) as r:
        r.raise_for_status()
        buf = bytearray()
        async for chunk in r.aiter_bytes():
            buf += chunk
            if len(buf) > MAX_BYTES:
                raise PictureError("The picture is too big")
    ctype = sniff(bytes(buf))
    if not ctype:
        # a web page instead of a picture: use its og:image
        text = bytes(buf[:400_000]).decode("utf-8", "replace")
        inner = og_image(text, url) if "<" in text else None
        if inner and inner != url:
            return await download_image(client, inner)
        raise PictureError("That address is not a picture")
    return bytes(buf), ctype


async def fetch_model_picture(model: Model, combo: bool, client: httpx.AsyncClient | None = None) -> tuple[bytes, str, str]:
    """(image bytes, content type, image URL) for a catalog model; raises PictureError when no source works."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=20)
    sources = (model.combo_sources if combo else ()) + model.sources
    try:
        for src in sources:
            try:
                url = await image_url(client, src, combo)
                if url:
                    data, ctype = await download_image(client, url)
                    return data, ctype, url
            except (httpx.HTTPError, ValueError, json.JSONDecodeError, PictureError) as e:
                log.info("picture for %s from %s failed: %s", model.key, src, e)
        raise PictureError("The maker's web shop did not give a picture")
    finally:
        if own:
            await client.aclose()


async def candidates(model: Model, combo: bool, client: httpx.AsyncClient | None = None) -> list[str]:
    """Pictures the owner can choose from when the automatic one is not right (all the shop's product photos)."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=20)
    out: list[str] = []
    try:
        for src in (model.combo_sources if combo else ()) + model.sources:
            try:
                if src[0] == "shop":
                    out += shop_images((await _get(client, f"{src[1]}/products/{src[2]}.js")).json(), src[1])
                elif src[0] == "search":
                    url = f"{src[1]}/search/suggest.json?q={quote(src[2])}&resources[type]=product&resources[limit]=10"
                    products = (((await _get(client, url)).json().get("resources") or {}).get("results") or {}).get("products") or []
                    out += [sized(absolute(p["image"], src[1])) for p in products if p.get("image")]
                elif src[0] == "page":
                    r = await _get(client, src[1])
                    if (u := og_image(r.text, str(r.url))):
                        out.append(u)
                elif src[0] == "image":
                    out.append(src[1])
            except (httpx.HTTPError, ValueError, KeyError) as e:
                log.info("picture list for %s from %s failed: %s", model.key, src, e)
    finally:
        if own:
            await client.aclose()
    seen: set[str] = set()
    return [u for u in out if not (u.split("?")[0] in seen or seen.add(u.split("?")[0]))][:24]


async def fetch_url_picture(url: str, client: httpx.AsyncClient | None = None) -> tuple[bytes, str]:
    own = client is None
    client = client or httpx.AsyncClient(timeout=20)
    try:
        return await download_image(client, url)
    except httpx.HTTPError as e:
        raise PictureError("Could not download the picture") from e
    finally:
        if own:
            await client.aclose()


def trim(data: bytes, ctype: str) -> tuple[bytes, str]:
    """Cut away the empty background around a product shot so the printer fills its small tile.

    Uses Pillow when it is installed (optional); otherwise the picture is kept as it is.
    """
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return data, ctype
    try:
        import io
        im = Image.open(io.BytesIO(data))
        im.load()
        if getattr(im, "is_animated", False):
            return data, ctype
        rgb = im.convert("RGB")
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
            # a cut-out product shot: the printer is whatever isn't see-through
            box = im.convert("RGBA").getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
        else:
            bg = Image.new("RGB", rgb.size, rgb.getpixel((0, 0)))
            diff = ImageChops.difference(rgb, bg).convert("L").point(lambda v: 255 if v > 18 else 0)
            box = diff.getbbox()
        if not box:
            return data, ctype
        w, h = rgb.size
        bw, bh = box[2] - box[0], box[3] - box[1]
        if bw * bh > 0.85 * w * h:
            return data, ctype  # nothing worth cutting
        pad = int(max(bw, bh) * 0.03)  # tight: the printer should fill even a 28 px tile
        side = max(bw, bh) + 2 * pad  # square, centred
        cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        crop = (max(0, cx - side // 2), max(0, cy - side // 2), min(w, cx + side // 2), min(h, cy + side // 2))
        out = im.crop(crop)
        out.thumbnail((800, 800))
        buf = io.BytesIO()
        if out.mode in ("RGBA", "LA", "P"):
            out.save(buf, "PNG", optimize=True)
            return buf.getvalue(), "image/png"
        out.convert("RGB").save(buf, "JPEG", quality=88)
        return buf.getvalue(), "image/jpeg"
    except Exception:  # noqa: BLE001  (a picture Pillow can't read is kept as it is)
        return data, ctype
