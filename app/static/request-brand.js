// The request page's own look: company logo, name, a welcome line and one accent colour.
// Used by the request page itself (/request) and by the print room's preview (Requests → Request page, setup guide),
// so the preview is drawn with the same markup and styles as the real page.
import { esc, icon } from "./ui.js";
import { t } from "./i18n.js";

export const DEFAULT_WELCOME = "Order 3D printed parts and tools from the print room.";
// A few plain colours to pick from; "" is PrintFarm's own.
export const SWATCHES = ["", "#1f6feb", "#0f766e", "#15803d", "#b45309", "#c2410c", "#be123c", "#7e22ce", "#334155"];

// ---------------------------------------------------------------- colour maths
const hex2rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const rgb2hex = (c) => "#" + c.map((v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, "0")).join("");
const mix = (a, b, k) => a.map((v, i) => v + (b[i] - v) * k);
function lum(c) {
  const [r, g, b] = c.map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };

/** Turn one picked colour into the app's accent variables, readable on a light or a dark page. */
export function accentVars(hex, dark = false) {
  if (!/^#[0-9a-f]{6}$/i.test(hex || "")) return null;
  const bg = dark ? [22, 25, 32] : [255, 255, 255];
  const toward = dark ? [255, 255, 255] : [0, 0, 0];
  let c = hex2rgb(hex);
  // A very light colour (yellow, mint) gets a little darker on white, a dark one lighter on dark, until text is readable.
  for (let i = 0; i < 12 && contrast(c, bg) < (dark ? 4.5 : 3.2); i++) c = mix(c, toward, 0.12);
  const ink = contrast(c, [255, 255, 255]) >= contrast(c, [14, 16, 21]) ? "#ffffff" : "#0e1015";
  return {
    "--accent": rgb2hex(c),
    "--accent-2": rgb2hex(mix(c, dark ? [255, 255, 255] : [0, 0, 0], 0.14)),
    "--accent-ink": ink,
    "--accent-soft": rgb2hex(mix(bg, c, dark ? 0.2 : 0.1)),
    "--hero": rgb2hex(c),
  };
}

const varsCss = (v) => Object.entries(v).map(([k, x]) => `${k}:${x}`).join(";");

/** CSS for the whole page (light and dark). Empty for PrintFarm's own colour. */
export function brandCss(hex) {
  const light = accentVars(hex), dark = accentVars(hex, true);
  if (!light) return "";
  return `:root{${varsCss(light)}}@media (prefers-color-scheme: dark){:root{${varsCss(dark)}}}`;
}

/** Inline style for a preview box, in the colour scheme the print room sees now. */
export function brandStyle(hex) {
  const v = accentVars(hex, matchMedia("(prefers-color-scheme: dark)").matches);
  return v ? varsCss(v) : "";
}

// ---------------------------------------------------------------- pieces of the page
/** The logo square: the company logo when there is one, else the inbox icon on the accent colour. */
export function brandMark(b, cls = "logo") {
  return b.logo
    ? `<span class="${cls} rq-has-logo"><img src="${esc(b.logo)}" alt="" data-rq-logo></span>`
    : `<span class="${cls}">${icon("inbox")}</span>`;
}

// A wide logo usually has the company's name in it already: then the header shows the logo alone.
document.addEventListener("load", (e) => {
  const img = e.target;
  if (img instanceof HTMLImageElement && img.hasAttribute("data-rq-logo") && img.naturalWidth > img.naturalHeight * 1.8) {
    img.parentElement.classList.add("rq-wide");
  }
}, true);

/** Put the look on the real request page: colour, tab title, browser icon. */
export function applyBrand(b) {
  let st = document.getElementById("rq-brand-css");
  if (!st) { st = document.createElement("style"); st.id = "rq-brand-css"; document.head.append(st); }
  st.textContent = brandCss(b.accent);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta && b.accent) meta.content = accentVars(b.accent)["--accent"];
  const title = document.querySelector('meta[name="apple-mobile-web-app-title"]');
  if (title && b.name) title.content = b.name;
  if (b.logo) {
    const link = document.querySelector('link[rel="icon"]');
    if (link) { link.removeAttribute("type"); link.href = b.logo; }
    const touch = document.querySelector('link[rel="apple-touch-icon"]');
    if (touch) touch.href = b.logo;
  }
}

/** Find a strong colour in a logo (for "Use the logo's colour"). Resolves "" when there is none (black/white/grey logo). */
export function logoColour(src) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      try {
        const n = 40, cv = document.createElement("canvas");
        cv.width = cv.height = n;
        const cx = cv.getContext("2d");
        cx.drawImage(img, 0, 0, n, n);
        const d = cx.getImageData(0, 0, n, n).data;
        const buckets = new Map();
        for (let i = 0; i < d.length; i += 4) {
          const [r, g, b, a] = [d[i], d[i + 1], d[i + 2], d[i + 3]];
          if (a < 160) continue;
          const mx = Math.max(r, g, b), mn = Math.min(r, g, b);
          if (mx - mn < 60 || mx < 50 || mn > 225) continue;  // grey, near black, near white
          const key = `${r >> 5},${g >> 5},${b >> 5}`;
          const e = buckets.get(key) || { n: 0, r: 0, g: 0, b: 0 };
          e.n++; e.r += r; e.g += g; e.b += b;
          buckets.set(key, e);
        }
        const best = [...buckets.values()].sort((a, b) => b.n - a.n)[0];
        resolve(best && best.n > 8 ? rgb2hex([best.r / best.n, best.g / best.n, best.b / best.n]) : "");
      } catch { resolve(""); }
    };
    img.onerror = () => resolve("");
    img.src = src;
  });
}

/**
 * A live preview of the request page: the login screen and the home screen, side by side, small.
 * b: {name, welcome, accent, logo}. Drawn with the request page's own classes, so it looks like the real thing.
 */
export function portalPreview(b) {
  const name = b.name || t("Requests");
  const kinds = [["box", "Order a spare part"], ["printer", "Print something new"], ["upload", "Print my file or link"], ["ruler", "Design request"]];
  return `<div class="rqp" style="${brandStyle(b.accent)}" aria-hidden="true">
    <div class="rqp-phone"><div class="rqp-screen rqp-login">
      ${brandMark(b, "login-logo")}<strong class="rqp-name">${esc(name)}</strong>
      <p class="rqp-lead">${esc(b.welcome || t(DEFAULT_WELCOME))}</p>
      <span class="rqp-input"></span><span class="rqp-input"></span>
      <span class="btn primary rqp-btn">${t("Log in")}</span></div></div>
    <div class="rqp-phone"><div class="rqp-screen rqp-home">
      <div class="rqp-top">${brandMark(b)}<span>${esc(name)}</span></div>
      <div class="rqp-body"><strong class="rqp-hello">${t("Hi {name}", { name: "Anna" })}</strong>
        <div class="rqp-kinds">${kinds.map(([ic, l]) => `<span class="rqp-kind"><span class="rqp-kind-ic">${icon(ic)}</span><span>${t(l)}</span></span>`).join("")}</div></div>
      <div class="rqp-tabs">${["inbox", "plus", "box", "settings"].map((ic, i) => `<span class="${i === 0 ? "on" : ""} ${i === 1 ? "rqp-new" : ""}">${icon(ic)}</span>`).join("")}</div>
    </div></div></div>`;
}
