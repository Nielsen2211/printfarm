// Shared bits of the filament pages: names, swatches, states.
import { t } from "./i18n.js";
import { esc } from "./ui.js";

export const STATE_LABEL = {
  sealed: t("Sealed"), opened: t("Opened"), drying: t("Drying now"), dried: t("Dried"), loaded: t("In printer"), empty: t("Empty"),
};
export const STATE_PILL = { sealed: "idle", opened: "idle", drying: "printing", dried: "success", loaded: "printing", empty: "offline" };

export const MATERIALS = ["PLA", "PETG", "ABS", "ASA", "TPU", "PLA-CF", "PETG-CF", "PA", "PC"];
export const COLORS = [
  [t("Black"), "#1b1b1b"], [t("White"), "#f5f5f2"], [t("Grey"), "#8e9089"], [t("Silver"), "#a6a9aa"],
  [t("Red"), "#c12e1f"], [t("Orange"), "#ff6a13"], [t("Yellow"), "#f4d02a"], [t("Green"), "#00ae42"],
  [t("Blue"), "#0a2989"], [t("Light blue"), "#5fa8e8"], [t("Purple"), "#5e43b7"], [t("Pink"), "#f55a74"],
  [t("Brown"), "#7d6556"], [t("Beige"), "#e8dbb7"], [t("Transparent"), "#dfe8ea"],
];
export const WEIGHTS = [1000, 750, 500, 250, 2000];

// A spool icon in the filament's colour; a spool shows how full it is (percent). Several colours show as
// stripes (co-extruded) or a gradient (changes along the spool). SPOOL_LOOK picks the drawing.
let uid = 0;
export const SPOOL_LOOKS = ["front", "side", "angled"];
const lookNow = () => { try { return localStorage.getItem("spoolmill.spoollook") || "front"; } catch { return "front"; } };

export function sw(x, cls = "") {
  const hex = esc((typeof x === "string" || !x ? x : x.color_hex) || "#888888");
  let hexes = x && typeof x === "object" ? x.color_hexes : null;
  if (typeof hexes === "string") hexes = hexes.split(",").filter(Boolean);
  const pct = x && typeof x === "object" && x.percent != null && x.net_weight_g ? Math.max(0, Math.min(100, x.percent)) : 100;
  const f = pct <= 0 ? 0 : 0.12 + 0.88 * pct / 100;   // a nearly empty spool still shows a sliver
  const id = `swg${++uid}`;
  const multi = hexes && hexes.length > 1 ? hexes.map(esc) : null;
  let paint = hex, defs = "";
  if (multi) {
    const n = multi.length, along = x.multi_color === "longitudinal";
    const stops = multi.map((h, i) => along ? `<stop offset="${i / (n - 1)}" stop-color="${h}"/>`
      : `<stop offset="${i / n}" stop-color="${h}"/><stop offset="${(i + 1) / n}" stop-color="${h}"/>`).join("");
    defs = `<defs><linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1">${stops}</linearGradient></defs>`;
    paint = `url(#${id})`;
  }
  const look = lookNow();
  const body = look === "side" ? side(f, paint) : look === "angled" ? angled(f, paint) : front(f, paint);
  return `<span class="sw sw-${look} ${cls}" style="--c:${hex}"><svg viewBox="0 0 32 32" aria-hidden="true">${defs}${body}</svg></span>`;
}

// seen straight on: flange, filament ring (thicker = fuller), hub with a hole
function front(f, paint) {
  const hub = 6.2, rim = 14.2, out = hub + (rim - hub) * f;
  const ring = f ? `<circle cx="16" cy="16" r="${((hub + out) / 2).toFixed(2)}" fill="none" stroke="${paint}" stroke-width="${(out - hub).toFixed(2)}"/>
    <circle class="edge" cx="16" cy="16" r="${out.toFixed(2)}" fill="none"/>
    <circle class="wind" cx="16" cy="16" r="${(out - 1.6).toFixed(2)}" fill="none"/>` : "";
  return `<circle class="fl" cx="16" cy="16" r="15.2"/>${ring}
    <path class="hub" fill-rule="evenodd" d="M16 ${16 - hub}a${hub} ${hub} 0 1 1 0 ${2 * hub}a${hub} ${hub} 0 1 1 0 -${2 * hub}zM16 13.4a2.6 2.6 0 1 0 0 5.2a2.6 2.6 0 1 0 0 -5.2z"/>`;
}

// seen from the side: two flanges with the filament wound between them
function side(f, paint) {
  const h = 6 + 20 * f, y = 16 - h / 2;
  const lines = [];
  for (let yy = y + 2.5; yy < y + h - 1; yy += 3) lines.push(`<path class="wind" d="M8 ${yy.toFixed(2)}h16"/>`);
  return `<rect class="hubs" x="7" y="13" width="18" height="6"/>
    ${f ? `<rect x="7.5" y="${y.toFixed(2)}" width="17" height="${h.toFixed(2)}" rx="1" fill="${paint}" class="fil"/>${lines.join("")}` : ""}
    <rect class="fl" x="3" y="1.5" width="4.5" height="29" rx="1.6"/><rect class="fl" x="24.5" y="1.5" width="4.5" height="29" rx="1.6"/>`;
}

// at an angle: back flange, the wound filament as a short cylinder, front flange with the hub hole
function angled(f, paint) {
  const r = 4.5 + 8.5 * f;
  return `<ellipse class="fl back" cx="21" cy="16" rx="6.5" ry="14.5"/>
    ${f ? `<path d="M11 ${16 - r}H21a${(r * 0.45).toFixed(2)} ${r} 0 0 1 0 ${2 * r}H11z" fill="${paint}" class="fil"/><path class="wind" d="M11 ${16 - r}H21M11 ${16 + r}H21"/>` : ""}
    <path class="fl" fill-rule="evenodd" d="M11 1.5a6.5 14.5 0 1 1 0 29a6.5 14.5 0 1 1 0 -29zM11 13a1.6 3 0 1 0 0 6a1.6 3 0 1 0 0 -6z"/>`;
}

// "PLA Basic Jade White" already says PLA: don't add the material again
const has = (name, mat) => !!name && !!mat && name.toLowerCase().includes(mat.toLowerCase());
export const spoolName = (s) => (has(s.color_name, s.material) ? s.color_name : [s.color_name, s.material].filter(Boolean).join(" ")) || t("Spool");
export const spoolLong = (s) => `${[s.brand, has(s.color_name, s.material) ? "" : s.material, s.color_name].filter(Boolean).join(" ")} · #${s.id}`;
export const typeName = (p) => {
  const c = p.color_name || p.name;
  return [p.vendor, has(c, p.material) ? "" : p.material, c].filter(Boolean).join(" ") || t("Filament");
};
export const fmtM = (m) => m >= 10 ? `${Math.round(m)} m` : `${(m || 0).toFixed(1)} m`;

// The owner's own fields (Settings → Own fields): inputs for a form, and reading them back.
export function extraInputs(fields, entity, values = {}) {
  const mine = (fields || []).filter((f) => f.entity === entity);
  if (!mine.length) return "";
  return `<div class="two">${mine.map((f) => {
    const v = values?.[f.key] ?? "", id = `x-${esc(f.key)}`, unit = f.unit ? ` <span class="hint">(${esc(f.unit)})</span>` : "";
    let input;
    if (f.kind === "yesno") input = `<label class="checkrow"><input type="checkbox" id="${id}" data-x="${esc(f.key)}" ${v ? "checked" : ""}><span>${esc(f.name)}</span></label>`;
    else if (f.kind === "choice") input = `<select id="${id}" data-x="${esc(f.key)}"><option value=""></option>${f.choices.map((c) => `<option ${c === v ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>`;
    else input = `<input id="${id}" data-x="${esc(f.key)}" type="${f.kind === "number" ? "number" : f.kind === "date" ? "date" : "text"}" ${f.kind === "number" ? 'step="any"' : ""} value="${esc(v)}" maxlength="200">`;
    return f.kind === "yesno" ? `<div class="field">${input}</div>` : `<div class="field"><label for="${id}">${esc(f.name)}${unit}</label>${input}</div>`;
  }).join("")}</div>`;
}

export function readExtra(root) {
  const out = {};
  root.querySelectorAll("[data-x]").forEach((el) => {
    out[el.dataset.x] = el.type === "checkbox" ? el.checked : el.value.trim();
  });
  return out;
}

export function extraRows(fields, entity, values = {}) {
  return (fields || []).filter((f) => f.entity === entity && values?.[f.key] !== undefined && values[f.key] !== "")
    .map((f) => [esc(f.name), f.kind === "yesno" ? (values[f.key] ? t("Yes") : t("No")) : `${esc(values[f.key])}${f.unit ? " " + esc(f.unit) : ""}`]);
}
