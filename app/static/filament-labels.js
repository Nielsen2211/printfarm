// Spool labels with a QR code: scan it with the phone camera and the spool opens in the app
// (weigh it, move it, put it in a printer). One label per spool, on a label printer or an A4 sheet.
import { registerPage } from "./router.js";
import { t } from "./i18n.js";
import { $, esc, api, icon } from "./ui.js";
import { qrSvg } from "./qr.js";
import { fmtG } from "./modal.js";
import { spoolName } from "./filament-common.js";

const SIZES = {
  "50x30": { w: 50, h: 30, label: () => t("Label 50 × 30 mm") },
  "62x29": { w: 62, h: 29, label: () => t("Label 62 × 29 mm (Brother)") },
  "40x30": { w: 40, h: 30, label: () => t("Label 40 × 30 mm") },
  "a4-3x8": { w: 70, h: 37.1, cols: 3, rows: 8, mt: 0, ml: 0, gap: 0, label: () => t("A4 sheet, 3 × 8 (70 × 37 mm)") },
  "a4-2x7": { w: 99.1, h: 38.1, cols: 2, rows: 7, mt: 15.1, ml: 4.7, gap: 2.5, label: () => t("A4 sheet, 2 × 7 (99 × 38 mm)") },
};
const KEY = "printfarm.labels";
const opts = () => ({ size: "50x30", temps: true, weight: true, lot: false, date: false, skip: 0, ...JSON.parse(localStorage.getItem(KEY) || "{}") });

registerPage({
  id: "filament-labels", nav: false, bare: true, order: 34, module: "filament",
  match: /^filament\/labels\/([\d,]+)$/,
  render(main, [ids]) { renderLabels(main, ids.split(",").map(Number)); },
});

function label(s, o) {
  const url = `${location.origin}/#/filament/spool/${s.id}`;
  const lines = [
    o.temps && (s.extruder_temp || s.bed_temp) ? [s.extruder_temp && `${s.extruder_temp}°C`, s.bed_temp && `${t("bed")} ${s.bed_temp}°C`].filter(Boolean).join(" · ") : "",
    o.weight ? `${fmtG(s.net_weight_g)} · ${s.diameter} mm` : "",
    o.lot && s.lot_nr ? `${t("Lot")} ${esc(s.lot_nr)}` : "",
    o.date ? new Date(s.created_at * 1000).toLocaleDateString() : "",
  ].filter(Boolean);
  return `<div class="fl-label">${qrSvg(url, { label: `#${s.id}` })}<div class="fl-txt">
    <div class="fl-id"><i style="background:${esc(s.color_hex)}"></i>#${s.id}</div>
    <strong>${esc(spoolName(s))}</strong>
    ${s.brand ? `<span>${esc(s.brand)}</span>` : ""}${lines.map((l) => `<small>${l}</small>`).join("")}</div></div>`;
}

async function renderLabels(main, ids) {
  const all = await api("/api/filament/spools?include_empty=true");
  const spools = ids.map((id) => all.find((s) => s.id === id)).filter(Boolean);
  const draw = () => {
    const o = opts(), z = SIZES[o.size] || SIZES["50x30"];
    const sheet = !!z.cols;
    const items = [...Array(sheet ? Math.min(o.skip, z.cols * z.rows - 1) : 0).fill(""), ...spools.map((s) => label(s, o))];
    main.innerHTML = `<div class="fl-bar">
        <button class="btn primary" id="do-print">${icon("download")}${t("Print")}</button>
        <select id="size" aria-label="${t("Size")}">${Object.entries(SIZES).map(([k, v]) => `<option value="${k}" ${k === o.size ? "selected" : ""}>${v.label()}</option>`).join("")}</select>
        ${[["temps", t("Temperatures")], ["weight", t("Weight")], ["lot", t("Lot number")], ["date", t("Date")]].map(([k, l]) =>
          `<label class="checkrow"><input type="checkbox" data-o="${k}" ${o[k] ? "checked" : ""}>${l}</label>`).join("")}
        ${sheet ? `<label class="checkrow">${t("Skip")} <input type="number" id="skip" min="0" max="${z.cols * z.rows - 1}" value="${o.skip}" style="width:60px"></label>` : ""}
        <span class="spacer"></span><span class="hint">${spools.length} ${spools.length === 1 ? t("label") : t("labels")}</span>
        <button class="btn" id="back">${t("Close")}</button></div>
      <div class="fl-sheet ${sheet ? "a4" : "roll"}" style="--w:${z.w}mm;--h:${z.h}mm;--cols:${z.cols || 1};--mt:${z.mt || 0}mm;--ml:${z.ml || 0}mm;--gap:${z.gap || 0}mm">
        ${items.map((x) => x || `<div class="fl-label fl-blank"></div>`).join("")}</div>`;
    let style = document.getElementById("fl-page-size");
    if (!style) { style = document.createElement("style"); style.id = "fl-page-size"; document.head.append(style); }
    style.textContent = sheet ? "@page { size: A4; margin: 0; }" : `@page { size: ${z.w}mm ${z.h}mm; margin: 0; }`;
    const save = (k, v) => { localStorage.setItem(KEY, JSON.stringify({ ...opts(), [k]: v })); draw(); };
    $("#size").onchange = (e) => save("size", e.target.value);
    main.querySelectorAll("[data-o]").forEach((c) => c.onchange = () => save(c.dataset.o, c.checked));
    $("#skip")?.addEventListener("change", (e) => save("skip", Math.max(0, +e.target.value || 0)));
    $("#do-print").onclick = () => window.print();
    $("#back").onclick = () => { if (window.opener) window.close(); else history.back(); };
  };
  draw();
}
