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

// a spool/filament-type swatch; several colours show as slices (co-extruded) or a gradient (changes along the spool)
export function sw(x, cls = "") {
  const hex = typeof x === "string" || !x ? x : x.color_hex;
  let hexes = x && typeof x === "object" ? x.color_hexes : null;
  if (typeof hexes === "string") hexes = hexes.split(",").filter(Boolean);
  let bg = "";
  if (hexes && hexes.length > 1) {
    const n = hexes.length;
    bg = x.multi_color === "longitudinal"
      ? `;background:linear-gradient(135deg,${hexes.map(esc).join(",")})`
      : `;background:conic-gradient(${hexes.map((h, i) => `${esc(h)} ${Math.round(i / n * 100)}% ${Math.round((i + 1) / n * 100)}%`).join(",")})`;
  }
  return `<span class="sw ${cls}" style="--c:${esc(hex || "#888")}${bg}"></span>`;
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
