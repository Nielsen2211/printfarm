// Fit a logo before it is used: a dialog that shows the picture with a frame the owner can drag (move it, or pull a
// corner), starting on the logo itself with empty white or see-through edges trimmed away. Returns a PNG Blob of what
// is inside the frame, or null when cancelled. Used by the request page's look (inhouse-brand.js).
//
//   const blob = await cropLogo(file or URL);
import "./lang/da/inhouse.js";
import { $, icon } from "./ui.js";
import { openModal, closeModal } from "./modal.js";
import { t } from "./i18n.js";

const MAX_OUT = 900;    // longest side of the saved picture, px
const MIN_BOX = 0.04;   // smallest frame, as a share of the picture

function loadImage(src) {
  return new Promise((ok, fail) => {
    const img = new Image();
    img.onload = () => ok(img);
    img.onerror = () => fail(new Error(t("This picture could not be opened.")));
    img.src = src;
  });
}

/** The part of the picture that is not an empty edge (white, near-white or see-through), as shares 0..1. */
function trimBounds(img) {
  const scale = Math.min(1, 400 / Math.max(img.naturalWidth, img.naturalHeight));
  const w = Math.max(1, Math.round(img.naturalWidth * scale)), h = Math.max(1, Math.round(img.naturalHeight * scale));
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  const g = c.getContext("2d", { willReadFrequently: true });
  g.drawImage(img, 0, 0, w, h);
  const d = g.getImageData(0, 0, w, h).data;
  const empty = (i) => d[i + 3] < 16 || (d[i] > 240 && d[i + 1] > 240 && d[i + 2] > 240);
  let x0 = w, y0 = h, x1 = -1, y1 = -1;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    if (empty((y * w + x) * 4)) continue;
    if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
  }
  if (x1 < 0) return { x: 0, y: 0, w: 1, h: 1 };
  const pad = 0.02;  // a little air around the logo
  const box = { x: x0 / w - pad, y: y0 / h - pad, w: (x1 - x0 + 1) / w + 2 * pad, h: (y1 - y0 + 1) / h + 2 * pad };
  return clampBox(box);
}

function clampBox(b) {
  const w = Math.min(1, Math.max(MIN_BOX, b.w)), h = Math.min(1, Math.max(MIN_BOX, b.h));
  return { x: Math.min(1 - w, Math.max(0, b.x)), y: Math.min(1 - h, Math.max(0, b.y)), w, h };
}

export async function cropLogo(source) {
  const url = source instanceof Blob ? URL.createObjectURL(source) : source;
  try {
    const img = await loadImage(url);
    return await dialog(img, url);
  } finally {
    if (source instanceof Blob) URL.revokeObjectURL(url);
  }
}

function dialog(img, url) {
  return new Promise((resolve) => {
    let done = false;
    const finish = (v) => { if (!done) { done = true; resolve(v); } };
    const trimmed = trimBounds(img);
    let box = { ...trimmed };
    const m = openModal(`<div class="crop">
      <h2>${t("Fit the logo")}</h2>
      <p>${t("Drag the frame or its corners so it fits closely around the logo. Only what is inside the frame is used.")}</p>
      <div class="crop-stage"><div class="crop-pic"><img src="${url}" alt="" draggable="false"><div class="crop-box">
        ${["nw", "ne", "sw", "se"].map((h) => `<i data-h="${h}"></i>`).join("")}</div></div></div>
      <div class="btn-row crop-quick"><button type="button" class="btn sm" data-q="trim">${icon("expand")}${t("Fit to the logo")}</button>
        <button type="button" class="btn sm ghost" data-q="all">${t("Use the whole picture")}</button></div>
      <div class="btn-row end"><button type="button" class="btn ghost" data-q="cancel">${t("Cancel")}</button>
        <button type="button" class="btn primary" data-q="save">${icon("check")}${t("Use logo")}</button></div></div>`,
      { wide: true, close: () => finish(null) });
    const stage = $(".crop-stage", m), frame = $(".crop-box", m), pic = $("img", stage);
    const draw = () => Object.assign(frame.style, { left: `${box.x * 100}%`, top: `${box.y * 100}%`, width: `${box.w * 100}%`, height: `${box.h * 100}%` });
    draw();

    let drag = null;
    const at = (e) => { const r = pic.getBoundingClientRect(); return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height }; };
    stage.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      const p = at(e), h = e.target.dataset?.h;
      if (h) drag = { kind: h, start: p, from: { ...box } };
      else if (e.target === frame) drag = { kind: "move", start: p, from: { ...box } };
      else drag = { kind: "new", start: p, from: { x: p.x, y: p.y, w: 0, h: 0 } };
      stage.setPointerCapture(e.pointerId);
    });
    stage.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const p = at(e), dx = p.x - drag.start.x, dy = p.y - drag.start.y, f = drag.from;
      if (drag.kind === "move") box = clampBox({ ...f, x: f.x + dx, y: f.y + dy });
      else if (drag.kind === "new") {
        const x = Math.max(0, Math.min(1, p.x)), y = Math.max(0, Math.min(1, p.y));
        box = clampBox({ x: Math.min(x, drag.start.x), y: Math.min(y, drag.start.y), w: Math.abs(x - drag.start.x), h: Math.abs(y - drag.start.y) });
      } else {
        let { x, y, w, h } = f;
        const right = x + w, bottom = y + h;
        if (drag.kind.includes("w")) x = Math.min(right - MIN_BOX, Math.max(0, f.x + dx));
        if (drag.kind.includes("n")) y = Math.min(bottom - MIN_BOX, Math.max(0, f.y + dy));
        w = drag.kind.includes("e") ? Math.min(1 - x, Math.max(MIN_BOX, f.w + dx)) : right - x;
        h = drag.kind.includes("s") ? Math.min(1 - y, Math.max(MIN_BOX, f.h + dy)) : bottom - y;
        box = { x, y, w, h };
      }
      draw();
    });
    const stop = () => { drag = null; };
    stage.addEventListener("pointerup", stop);
    stage.addEventListener("pointercancel", stop);

    m.querySelectorAll("[data-q]").forEach((b) => b.onclick = () => {
      const q = b.dataset.q;
      if (q === "trim") { box = { ...trimmed }; draw(); }
      else if (q === "all") { box = { x: 0, y: 0, w: 1, h: 1 }; draw(); }
      else if (q === "cancel") closeModal();
      else {
        const sx = box.x * img.naturalWidth, sy = box.y * img.naturalHeight, sw = box.w * img.naturalWidth, sh = box.h * img.naturalHeight;
        const k = Math.min(1, MAX_OUT / Math.max(sw, sh));
        const c = document.createElement("canvas");
        c.width = Math.max(1, Math.round(sw * k)); c.height = Math.max(1, Math.round(sh * k));
        c.getContext("2d").drawImage(img, sx, sy, sw, sh, 0, 0, c.width, c.height);
        c.toBlob((blob) => { finish(blob); closeModal(); }, "image/png");
      }
    });
  });
}
