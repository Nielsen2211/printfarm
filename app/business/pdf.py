"""A small PDF writer for quotes and invoices: text, lines, boxes and a logo. Standard library only.

Uses the built-in PDF fonts Helvetica / Helvetica-Bold with WinAnsi encoding, so Danish letters (æ ø å),
the euro sign and the usual punctuation work without embedding a font. Coordinates are in points
(1/72 inch) from the *top left* of an A4 page, which is easier to lay out than PDF's bottom-left origin.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

from .pdffonts import HELVETICA, HELVETICA_BOLD

A4 = (595.28, 841.89)
MM = 72 / 25.4


def _enc(s: str) -> bytes:
    return str(s).encode("cp1252", errors="replace")


def _esc(b: bytes) -> bytes:
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").replace(b"\r", b"").replace(b"\n", b" ")


def text_width(s: str, size: float, bold: bool = False) -> float:
    table = HELVETICA_BOLD if bold else HELVETICA
    return sum(table[c - 32] if c >= 32 else 0 for c in _enc(s)) * size / 1000


def wrap(s: str, width: float, size: float, bold: bool = False) -> list[str]:
    """Break text into lines that fit ``width``. Keeps the user's own line breaks."""
    out: list[str] = []
    for para in str(s or "").replace("\r\n", "\n").split("\n"):
        words = para.split(" ")
        line = ""
        for w in words:
            cand = f"{line} {w}" if line else w
            if text_width(cand, size, bold) <= width:
                line = cand
                continue
            if line:
                out.append(line)
            # a single word wider than the line: cut it
            while text_width(w, size, bold) > width and len(w) > 1:
                n = len(w)
                while n > 1 and text_width(w[:n], size, bold) > width:
                    n -= 1
                out.append(w[:n])
                w = w[n:]
            line = w
        out.append(line)
    return out


def hex_rgb(h: str | None, fallback=(0.36, 0.25, 0.85)) -> tuple[float, float, float]:
    h = (h or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return fallback


# ---------------------------------------------------------------- images
@dataclass
class Image:
    width: int
    height: int
    data: bytes            # stream bytes
    filter: str            # DCTDecode | FlateDecode
    colorspace: str        # DeviceRGB | DeviceGray | DeviceCMYK
    alpha: bytes | None = None  # FlateDecode'd 8-bit soft mask


class ImageError(ValueError):
    pass


def load_image(raw: bytes) -> Image:
    """A JPEG or PNG for the PDF. PNG must be 8-bit and not interlaced (Pillow, when installed, converts others)."""
    if raw[:2] == b"\xff\xd8":
        return _jpeg(raw)
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return _png(raw)
    raise ImageError("unsupported image")


def _jpeg(raw: bytes) -> Image:
    i = 2
    while i < len(raw) - 9:
        if raw[i] != 0xFF:
            i += 1
            continue
        marker = raw[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg = struct.unpack(">H", raw[i + 2:i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", raw[i + 5:i + 9])
            comps = raw[i + 9]
            cs = {1: "DeviceGray", 3: "DeviceRGB", 4: "DeviceCMYK"}.get(comps)
            if not cs or not w or not h:
                break
            return Image(w, h, raw, "DCTDecode", cs)
        i += 2 + seg
    raise ImageError("bad jpeg")


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _png(raw: bytes) -> Image:
    pos, idat, palette, trns = 8, [], b"", b""
    w = h = depth = ctype = interlace = 0
    while pos < len(raw):
        n = struct.unpack(">I", raw[pos:pos + 4])[0]
        kind = raw[pos + 4:pos + 8]
        body = raw[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b"IHDR":
            w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if depth != 8 or interlace or ctype not in (0, 2, 3, 4, 6) or not w or not h:
        raise ImageError("unsupported png")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    data = zlib.decompress(b"".join(idat))
    stride = w * channels
    rows: list[bytearray] = []
    prev = bytearray(stride)
    i = 0
    for _ in range(h):
        f = data[i]
        line = bytearray(data[i + 1:i + 1 + stride])
        i += 1 + stride
        if f == 1:
            for x in range(channels, stride):
                line[x] = (line[x] + line[x - channels]) & 0xFF
        elif f == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 0xFF
        elif f == 3:
            for x in range(stride):
                left = line[x - channels] if x >= channels else 0
                line[x] = (line[x] + ((left + prev[x]) >> 1)) & 0xFF
        elif f == 4:
            for x in range(stride):
                left = line[x - channels] if x >= channels else 0
                ul = prev[x - channels] if x >= channels else 0
                line[x] = (line[x] + _paeth(left, prev[x], ul)) & 0xFF
        rows.append(line)
        prev = line
    pixels = bytes(b for r in rows for b in r)
    alpha = None
    if ctype == 6:
        color = bytearray(w * h * 3)
        color[0::3], color[1::3], color[2::3] = pixels[0::4], pixels[1::4], pixels[2::4]
        alpha, cs = pixels[3::4], "DeviceRGB"
        pixels = bytes(color)
    elif ctype == 4:
        alpha, pixels, cs = pixels[1::2], pixels[0::2], "DeviceGray"
    elif ctype == 3:
        if not palette:
            raise ImageError("png without palette")
        rgb = bytearray(w * h * 3)
        a = bytearray(w * h) if trns else None
        for k, idx in enumerate(pixels):
            rgb[k * 3:k * 3 + 3] = palette[idx * 3:idx * 3 + 3]
            if a is not None:
                a[k] = trns[idx] if idx < len(trns) else 255
        pixels, cs = bytes(rgb), "DeviceRGB"
        alpha = bytes(a) if a is not None else None
    else:
        cs = "DeviceGray" if ctype == 0 else "DeviceRGB"
    if alpha is not None and all(v == 255 for v in alpha):
        alpha = None
    return Image(w, h, zlib.compress(pixels, 6), "FlateDecode", cs, zlib.compress(alpha, 6) if alpha else None)


# ---------------------------------------------------------------- document
class Page:
    def __init__(self, doc: "Pdf"):
        self.doc = doc
        self.ops: list[bytes] = []
        self.images: set[int] = set()

    def _y(self, y: float) -> float:
        return self.doc.size[1] - y

    def text(self, x: float, y: float, s: str, size: float = 10, bold: bool = False,
             color=(0.1, 0.1, 0.12), align: str = "left"):
        """Draw one line. ``y`` is the baseline, from the top of the page."""
        if not s:
            return
        if align != "left":
            w = text_width(s, size, bold)
            x -= w if align == "right" else w / 2
        r, g, b = color
        self.ops.append(b"BT /%s %.2f Tf %.3f %.3f %.3f rg %.2f %.2f Td (%s) Tj ET" % (
            b"F2" if bold else b"F1", size, r, g, b, x, self._y(y), _esc(_enc(s))))

    def lines(self, x: float, y: float, rows: list[str], size: float = 10, bold: bool = False,
              color=(0.1, 0.1, 0.12), leading: float | None = None, align: str = "left") -> float:
        """Several lines from baseline ``y`` down; returns the baseline after the last one."""
        lead = leading or size * 1.35
        for r in rows:
            self.text(x, y, r, size, bold, color, align)
            y += lead
        return y

    def rect(self, x: float, y: float, w: float, h: float, fill=None, stroke=None, width: float = 0.6,
             radius: float = 0):
        ops = []
        if fill:
            ops.append(b"%.3f %.3f %.3f rg" % fill)
        if stroke:
            ops.append(b"%.3f %.3f %.3f RG %.2f w" % (*stroke, width))
        top = self._y(y)
        if radius:
            r = min(radius, w / 2, h / 2)
            k = 0.5523 * r
            x0, y0, x1, y1 = x, top - h, x + w, top
            ops.append(b"%.2f %.2f m %.2f %.2f l %.2f %.2f %.2f %.2f %.2f %.2f c %.2f %.2f l "
                       b"%.2f %.2f %.2f %.2f %.2f %.2f c %.2f %.2f l %.2f %.2f %.2f %.2f %.2f %.2f c "
                       b"%.2f %.2f l %.2f %.2f %.2f %.2f %.2f %.2f c h" % (
                           x0 + r, y0, x1 - r, y0, x1 - r + k, y0, x1, y0 + r - k, x1, y0 + r, x1, y1 - r,
                           x1, y1 - r + k, x1 - r + k, y1, x1 - r, y1, x0 + r, y1, x0 + r - k, y1, x0, y1 - r + k,
                           x0, y1 - r, x0, y0 + r, x0, y0 + r - k, x0 + r - k, y0, x0 + r, y0))
        else:
            ops.append(b"%.2f %.2f %.2f %.2f re" % (x, top - h, w, h))
        ops.append(b"B" if fill and stroke else b"f" if fill else b"S")
        self.ops.append(b"q " + b" ".join(ops) + b" Q")

    def line(self, x1: float, y1: float, x2: float, y2: float, color=(0.85, 0.85, 0.88), width: float = 0.6):
        self.ops.append(b"q %.3f %.3f %.3f RG %.2f w %.2f %.2f m %.2f %.2f l S Q" % (
            *color, width, x1, self._y(y1), x2, self._y(y2)))

    def image(self, img: Image, x: float, y: float, w: float, h: float):
        """Draw ``img`` in the box with its top-left corner at x, y."""
        n = self.doc._image_id(img)
        self.images.add(n)
        self.ops.append(b"q %.2f 0 0 %.2f %.2f %.2f cm /Im%d Do Q" % (w, h, x, self._y(y + h), n))


class Pdf:
    def __init__(self, size=A4, title: str = "", author: str = ""):
        self.size = size
        self.title, self.author = title, author
        self.pages: list[Page] = []
        self._images: list[Image] = []

    def add_page(self) -> Page:
        p = Page(self)
        self.pages.append(p)
        return p

    def _image_id(self, img: Image) -> int:
        for i, x in enumerate(self._images):
            if x is img:
                return i
        self._images.append(img)
        return len(self._images) - 1

    def output(self) -> bytes:
        objs: list[bytes] = []

        def add(body: bytes) -> int:
            objs.append(body)
            return len(objs)

        def stream(head: bytes, data: bytes) -> bytes:
            return b"<< " + head + b" /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"

        catalog = add(b"")  # filled in below
        pages_id = add(b"")
        f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        img_ids = []
        for img in self._images:
            smask = b""
            if img.alpha:
                sid = add(stream(b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray "
                                 b"/BitsPerComponent 8 /Filter /FlateDecode" % (img.width, img.height), img.alpha))
                smask = b" /SMask %d 0 R" % sid
            decode = b" /Decode [1 0 1 0 1 0 1 0]" if img.colorspace == "DeviceCMYK" and img.filter == "DCTDecode" else b""
            img_ids.append(add(stream(b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /%s "
                                      b"/BitsPerComponent 8 /Filter /%s%s%s" % (
                                          img.width, img.height, img.colorspace.encode(), img.filter.encode(),
                                          smask, decode), img.data)))
        kids = []
        for p in self.pages:
            content = zlib.compress(b"\n".join(p.ops), 6)
            cid = add(stream(b"/Filter /FlateDecode", content))
            xo = b" ".join(b"/Im%d %d 0 R" % (n, img_ids[n]) for n in sorted(p.images))
            res = b"<< /Font << /F1 %d 0 R /F2 %d 0 R >>%s >>" % (f1, f2, (b" /XObject << " + xo + b" >>") if xo else b"")
            kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] /Resources %s /Contents %d 0 R >>" % (
                pages_id, self.size[0], self.size[1], res, cid)))
        objs[pages_id - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
        objs[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id

        def pdf_text(s: str) -> bytes:  # UTF-16 so any title works in the document properties
            return b"<FEFF" + s.encode("utf-16-be").hex().upper().encode() + b">"
        info = add(b"<< /Producer (PrintFarm) /Title %s /Author %s >>" % (pdf_text(self.title), pdf_text(self.author)))

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for off in offsets:
            out += b"%010d 00000 n \n" % off
        out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, info, xref)
        return bytes(out)
