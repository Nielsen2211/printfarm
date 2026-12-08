// A QR code for every printer. Stick it on the machine; scanning it with a phone opens #/printer/<id>: a small page with
// the status, the current print, the spool and big buttons (Cleared, Pause, Change spool). Login and roles apply as
// everywhere else: the server checks every button (app/auth/roles.py), the page only hides what a role can't use.
//
// #/printers/labels[/<ids>] prints the codes as labels (the browser's print window saves a PDF) in several sizes,
// and downloads them as a 3D-printable tag (3MF with plate and code as two colours, or STL), built in qr-3d.js.
import "./lang/da/printer-qr.js";
import { registerPage, go } from "./router.js";
import { registerPrinterSection } from "./extensions.js";
import { $, $$, act, api, confirmModal, deferWhileTouching, emptyState, esc, fmtDur, fmtTemp, fmtWhen, icon, toast } from "./ui.js";
import { LOCALE, NEEDS, t } from "./i18n.js";
import { moduleOn, printersList, store, subscribe } from "./store.js";
import { canClear, isActive, openPrinter, statusBadge, statusLabel, errorText, shown } from "./printer-ui.js";
import { pictureHtml } from "./pictures.js";
import { canRun, isOwner } from "./role.js";
import { openModal, closeModal, fmtG } from "./modal.js";
import { qrMatrix, qrSvg } from "./qr.js";
import { tagModel, to3mf, toStl, BASE_MM } from "./qr-3d.js";
import { spoolName, sw } from "./filament-common.js";

/** The address a printer's code opens. base: where Spoolmill is reached, e.g. http://192.168.1.20:8080 */
export const printerLink = (base, id) => `${base.replace(/\/+$/, "")}/#/printer/${id}`;

// ---------------------------------------------------------------- the page a scanned code opens
registerPage({
  id: "printer-scan", nav: false, bare: true, order: 27,
  match: /^printer\/(\d+)$/,
  render(main, [id]) { return scanPage(main, +id); },
});

let spoolCache = null;  // { at, printers } from /api/filament/overview, refreshed after a change
async function filamentInfo(force = false) {
  if (!moduleOn("filament")) return null;
  if (!force && spoolCache && Date.now() - spoolCache.at < 15000) return spoolCache;
  const ov = await api("/api/filament/overview").catch(() => null);
  spoolCache = ov ? { at: Date.now(), printers: ov.printers } : null;
  return spoolCache;
}

function scanPage(main, id) {
  let fil = null;
  const draw = () => {
    const p = store.printers.get(id);
    if (!p) {
      main.innerHTML = `<div class="pq-scan">${emptyState({ art: "search", title: t("Printer not found"),
        text: t("The printer on this code was deleted. Print a new code from Printers."), actions: `<a class="btn" href="#/">${t("Open Spoolmill")}</a>` })}</div>`;
      return;
    }
    const st = p.state, s = shown(p), caps = new Set(p.capabilities), run = canRun();
    const hasJob = st.job_name && !["ready", "idle", "offline"].includes(s);
    const info = fil?.printers.find((x) => x.id === p.id);
    const ams = st.extra?.ams || [];
    let needs = "";
    if (p.needs) {
      const btn = !run ? "" : canClear(p) ? `<button class="btn success lg" data-a="clear-plate">${icon("check")}${t("The plate is cleared")}</button>`
        : p.needs === "paused" && caps.has("resume") ? `<button class="btn primary lg" data-a="resume">${icon("play")}${t("Resume print")}</button>`
        : p.needs === "ask_finished" ? `<button class="btn success lg" data-a="did-finish">${icon("check")}${t("Yes, it finished")}</button>
            <button class="btn lg" data-a="did-not-finish">${t("No, it stopped")}</button>` : "";
      const why = (p.needs === "paused" || p.needs === "error") && st.error ? errorText(st) : NEEDS[p.needs]?.help;
      needs = `<section class="pq-box pq-needs"><p>${esc(why || "")}</p>${btn ? `<div class="pq-btns">${btn}</div>` : ""}</section>`;
    }
    const controls = run && isActive(p) ? [
      caps.has("pause") && st.status === "printing" ? `<button class="btn lg" data-a="pause">${icon("pause")}${t("Pause")}</button>` : "",
      caps.has("resume") && st.status === "paused" && p.needs !== "paused" ? `<button class="btn primary lg" data-a="resume">${icon("play")}${t("Resume")}</button>` : "",
      caps.has("cancel") ? `<button class="btn danger-ghost lg" data-a="cancel">${icon("stop")}${t("Stop print")}</button>` : "",
    ].filter(Boolean).join("") : "";
    const spools = info ? `<section class="pq-box"><h2>${t("Filament")}</h2>
        ${info.spools.length ? info.spools.map((x) => `<div class="pq-spool">${sw(x)}<div class="grow"><strong>${esc(spoolName(x))}</strong>
          <small>${esc([x.slot_label, x.brand, `#${x.id}`].filter(Boolean).join(" · "))}</small></div><span class="num">${fmtG(x.remaining_g)}</span></div>`).join("")
          : `<p class="muted">${t("No spool set")}</p>`}
        ${run ? `<div class="pq-btns"><button class="btn lg" id="pq-spool">${icon("spool")}${info.spools.length ? t("Change spool") : t("Load spool")}</button></div>` : ""}</section>`
      : ams.length ? `<section class="pq-box"><h2>${t("Filament in AMS")}</h2><div class="ams">${ams.map((a) =>
          `<span class="spool"><i style="background:${esc(a.color)}"></i>${esc(a.type)}${a.remain >= 0 ? ` · ${a.remain}%` : ""}</span>`).join("")}</div></section>` : "";
    main.innerHTML = `<div class="pq-scan">
      <nav class="pq-top"><a href="#/">${icon("back")}${t("All printers")}</a></nav>
      <header class="pq-head st-${s}">${pictureHtml(p, "sm")}<div class="grow"><h1>${esc(p.name)}</h1>
        <div class="pq-meta">${statusBadge(p)}<span class="faint">${esc([p.model, p.group].filter(Boolean).join(" · "))}</span></div></div></header>
      ${needs}
      ${hasJob ? `<section class="pq-box"><h2>${t("Now printing")}</h2><strong class="pq-job">${esc(st.job_name)}</strong>
        ${st.progress != null ? `<div class="bar st-${s}"><i style="width:${Math.min(100, st.progress)}%"></i></div>` : ""}
        <p class="muted">${[st.progress != null ? `${Math.round(st.progress)}%` : "",
          st.remaining_s != null ? `${fmtDur(st.remaining_s)} ${t("left")} · ${t("complete")} ${fmtWhen(st.remaining_s)}` : "",
          st.layer != null && st.total_layers ? `${t("Layer")} ${st.layer} ${t("of")} ${st.total_layers}` : ""].filter(Boolean).join(" · ")}</p>
        ${controls ? `<div class="pq-btns">${controls}</div>` : ""}</section>`
        : !p.needs ? `<section class="pq-box"><p class="muted" style="margin:0">${esc(s === "offline" ? (st.error ? errorText(st) : t("No connection")) : ["ready", "idle"].includes(s) ? t("Ready for the next print") : statusLabel(p))}</p></section>` : ""}
      ${spools}
      <section class="pq-box pq-temps"><span>${t("Nozzle")} <b>${fmtTemp(st.nozzle_temp, st.nozzle_target)}</b></span>
        <span>${t("Bed")} <b>${fmtTemp(st.bed_temp, st.bed_target)}</b></span>
        ${st.chamber_temp != null ? `<span>${t("Chamber")} <b>${fmtTemp(st.chamber_temp)}</b></span>` : ""}</section>
      ${run ? "" : `<p class="hint pq-note">${t("Your login can look, but not change anything.")}</p>`}
      <div class="pq-foot"><button class="btn ghost" id="pq-full">${icon("expand")}${t("Show everything")}</button></div>
    </div>`;
    $$("[data-a]", main).forEach((b) => b.onclick = async () => {
      const a = b.dataset.a;
      if (a === "cancel" && !(await confirmModal(t("Stop the print?"), t("The print on {name} will be stopped and can't be resumed.", { name: p.name }), t("Stop print"), true))) return;
      b.disabled = true;
      await act(() => api(`/api/printers/${p.id}/${a}`, { method: "POST" }), a === "clear-plate" ? t("{name} is ready again", { name: p.name }) : null);
      b.disabled = false;
    });
    $("#pq-spool", main)?.addEventListener("click", () => changeSpool(p, info, async () => { fil = await filamentInfo(true); draw(); }));
    $("#pq-full", main).onclick = () => { go("dashboard"); setTimeout(() => openPrinter(p.id), 50); };
  };
  draw();
  filamentInfo().then((f) => { fil = f; draw(); });
  const timer = setInterval(() => filamentInfo(true).then((f) => { fil = f; }), 60000);
  const off = subscribe(deferWhileTouching(draw));
  return () => { off(); clearInterval(timer); };
}

// The slots a printer can hold a spool in (the same numbers the filament page uses)
function slotOptions(p) {
  if (p.kind === "bambu") {
    const o = [[254, t("External spool holder")]];
    const units = Math.max(1, Math.ceil(((p.state.extra?.ams || []).length || 4) / 4));
    for (let u = 0; u < units; u++) for (let i = 0; i < 4; i++) o.push([u * 4 + i, `AMS ${u + 1} · ${t("slot")} ${i + 1}`]);
    return o;
  }
  return [0, 1, 2, 3, 4].map((i) => [i, `${t("Tool")} ${i + 1}`]);
}

/** Pick the spool that is now in the printer: the spools on the shelf, grouped by where they are. */
async function changeSpool(p, info, done) {
  const all = await act(() => api("/api/filament/spools"));
  if (!all) return;
  const free = all.filter((s) => s.state !== "loaded" && s.state !== "empty" && s.state !== "drying");
  const loaded = info?.spools || [];
  const opts = slotOptions(p);
  const many = p.kind === "bambu" || loaded.some((s) => s.slot > 0);
  let slot = loaded[0]?.slot ?? 0;
  const m = openModal(`<h2>${t("Which spool is in {name} now?", { name: p.name })}</h2>
    ${many ? `<div class="field"><label for="pq-slot">${t("Slot")}</label><select id="pq-slot">${opts.map(([v, l]) => {
      const in_ = loaded.find((s) => s.slot === v);
      return `<option value="${v}" ${v === slot ? "selected" : ""}>${esc(l)}${in_ ? ` (${esc(spoolName(in_))})` : ""}</option>`;
    }).join("")}</select></div>` : ""}
    ${free.length > 6 ? `<input id="pq-q" type="search" placeholder="${t("Search colour, material or #number")}" autocomplete="off">` : ""}
    <div class="pq-pick" id="pq-list"></div>
    <div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${t("Cancel")}</button></div>`);
  const list = (q = "") => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hit = (s) => words.every((w) => `#${s.id} ${spoolName(s)} ${s.brand || ""} ${s.material || ""} ${s.location || ""}`.toLowerCase().includes(w));
    const groups = new Map();
    for (const s of free.filter(hit)) {
      const k = s.location || "";
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(s);
    }
    const keys = [...groups.keys()].sort((a, b) => (a === "") - (b === "") || a.localeCompare(b));
    $("#pq-list", m).innerHTML = keys.length ? keys.map((k) => `<h3>${icon("pin")}${esc(k || t("No place set"))}</h3>` +
      groups.get(k).map((s) => `<button class="pq-spool pick" data-sid="${s.id}">${sw(s)}<span class="grow"><strong>${esc(spoolName(s))}</strong>
        <small>${esc([s.brand, `#${s.id}`].filter(Boolean).join(" · "))}</small></span><span class="num">${fmtG(s.remaining_g)}</span></button>`).join("")).join("")
      : `<p class="muted">${free.length ? t("No spool matches.") : t("No spools on the shelf. Add them under Filament.")}</p>`;
    $$("[data-sid]", m).forEach((b) => b.onclick = async () => {
      const r = await act(() => api(`/api/filament/spools/${b.dataset.sid}/load`, { method: "POST", body: { printer_id: p.id, slot } }),
        t("The spool is now in {name}", { name: p.name }));
      if (r) { closeModal(); done?.(); }
    });
  };
  list();
  $("#pq-slot", m)?.addEventListener("change", (e) => { slot = +e.target.value; });
  $("#pq-q", m)?.addEventListener("input", (e) => list(e.target.value));
  $("[data-close]", m).onclick = closeModal;
}

// ---------------------------------------------------------------- where the code points
const ADDR_KEY = "printfarm.qr-address";
const localHost = (u) => /^https?:\/\/(localhost|127\.|\[::1\])/.test(u);

/** Addresses a phone could open Spoolmill on; the first is the best guess. */
async function addresses() {
  const out = [location.origin];
  const remote = isOwner() ? await api("/api/auth/remote").catch(() => null) : null;
  const gs = await api("/api/gettingstarted").catch(() => null);
  if (gs?.local_url) out.push(gs.local_url.replace(/\/+$/, ""));
  out.push(...(remote?.lan || []));
  if (remote?.tailscale?.https_url) out.push(remote.tailscale.https_url.replace(/\/+$/, ""));
  else if (remote?.tailscale?.http_url) out.push(remote.tailscale.http_url);
  const list = [...new Set(out)];
  if (localHost(list[0]) && list.length > 1) list.push(list.shift());  // "localhost" only works on this computer
  return list;
}

// ---------------------------------------------------------------- labels (PDF) and 3D tags
const SIZES = {
  "50x30": { w: 50, h: 30, label: () => t("Label 50 × 30 mm") },
  "62x29": { w: 62, h: 29, label: () => t("Label 62 × 29 mm (Brother)") },
  "40x30": { w: 40, h: 30, label: () => t("Label 40 × 30 mm") },
  "50x50": { w: 50, h: 50, square: true, label: () => t("Square 50 × 50 mm") },
  "80x80": { w: 80, h: 80, square: true, label: () => t("Square 80 × 80 mm") },
  "a4-3x8": { w: 70, h: 37.1, cols: 3, rows: 8, mt: 0, ml: 0, gap: 0, label: () => t("A4 sheet, 3 × 8 (70 × 37 mm)") },
  "a4-2x3": { w: 90, h: 90, cols: 2, rows: 3, mt: 13.5, ml: 12, gap: 6, square: true, label: () => t("A4 sheet, 2 × 3 (90 × 90 mm)") },
};
const KEY = "printfarm.printer-labels";
const opts = () => ({ size: "50x30", where: true, tag: 40, tagName: true, ...JSON.parse(localStorage.getItem(KEY) || "{}") });

registerPage({
  id: "printer-labels", nav: false, bare: true, order: 27,
  match: /^printers\/labels(?:\/([\d,]+))?$/,
  render(main, [ids]) { return labelsPage(main, ids ? ids.split(",").map(Number) : null); },
});

function label(p, base, o, z) {
  const sub = [`#${p.id}`, ...(o.where ? [p.model, p.group] : [])].filter(Boolean).join(" · ");
  return `<div class="pq-label${z.square ? " sq" : ""}">${qrSvg(printerLink(base, p.id), { label: p.name })}<div class="pq-ltxt">
    <strong>${esc(p.name)}</strong><span>${esc(sub)}</span><small>${t("Scan for status and actions")}</small></div></div>`;
}

function labelsPage(main, only) {
  let picked = new Set((only || printersList().map((p) => p.id)).filter((id) => store.printers.has(id)));
  let addrs = [location.origin], base = location.origin;
  const draw = () => {
    const o = opts(), z = SIZES[o.size] || SIZES["50x30"], sheet = !!z.cols;
    const ps = printersList().filter((p) => picked.has(p.id));
    const tag = ps.length ? tagModel(qrMatrix(printerLink(base, ps[0].id)), { size: +o.tag }) : null;
    main.innerHTML = `<div class="pq-bar">
        <div class="pq-bar-row"><h1>${t("QR codes for printers")}</h1><span class="spacer"></span>
          <button class="btn" id="back">${t("Close")}</button></div>
        <p class="muted">${t("Stick the code on the printer. A phone that scans it opens the printer, after logging in.")}</p>
        <div class="pq-chips">${printersList().map((p) => `<label class="chip ${picked.has(p.id) ? "on" : ""}"><input type="checkbox" data-p="${p.id}" ${picked.has(p.id) ? "checked" : ""}>${esc(p.name)}</label>`).join("")}</div>
        <div class="pq-bar-row"><label class="pq-f">${t("Address in the code")}<select id="addr">${addrs.map((a) => `<option ${a === base ? "selected" : ""}>${esc(a)}</option>`).join("")}</select></label></div>
        ${localHost(base) ? `<div class="alert warn">${icon("alert")}<span>${t("This address only works on this computer. Open Spoolmill from its network address to get a code that works on phones.")}</span></div>` : ""}
        <div class="pq-cols">
          <div class="pq-col"><h2>${t("Paper label")}</h2>
            <div class="pq-bar-row"><select id="size" aria-label="${t("Size")}">${Object.entries(SIZES).map(([k, v]) => `<option value="${k}" ${k === o.size ? "selected" : ""}>${v.label()}</option>`).join("")}</select>
            <label class="checkrow"><input type="checkbox" id="where" ${o.where ? "checked" : ""}>${t("Model and placement")}</label></div>
            <div class="pq-bar-row"><button class="btn primary" id="do-print" ${ps.length ? "" : "disabled"}>${icon("download")}${t("Print or save as PDF")}</button></div></div>
          <div class="pq-col"><h2>${t("3D-printed tag")}</h2>
            <div class="pq-bar-row"><select id="tag" aria-label="${t("Size")}">${[30, 40, 50, 60].map((s) => `<option value="${s}" ${s === +o.tag ? "selected" : ""}>${s} mm</option>`).join("")}</select>
            <label class="checkrow"><input type="checkbox" id="tagname" ${o.tagName ? "checked" : ""}>${t("Name and number under the code")}</label></div>
            <div class="pq-bar-row"><button class="btn" id="dl-3mf" ${ps.length ? "" : "disabled"}>${icon("download")}3MF</button>
            <button class="btn" id="dl-stl" ${ps.length ? "" : "disabled"}>${icon("download")}STL</button></div>
            <p class="hint">${t("White plate, black code. One colour only: change filament at {h} mm.", { h: BASE_MM.toLocaleString(LOCALE) })}</p>
            ${tag && tag.cell < 0.8 ? `<p class="hint warn-text">${t("The squares are under 0.8 mm. Choose a bigger tag if your phone can't read it.")}</p>` : ""}</div>
        </div>
      </div>
      ${ps.length ? `<div class="pq-sheet ${sheet ? "a4" : "roll"}" style="--w:${z.w}mm;--h:${z.h}mm;--cols:${z.cols || 1};--mt:${z.mt || 0}mm;--ml:${z.ml || 0}mm;--gap:${z.gap || 0}mm">
        ${ps.map((p) => label(p, base, o, z)).join("")}</div>` : `<p class="muted">${t("Pick at least one printer.")}</p>`}`;
    let style = document.getElementById("pq-page-size");
    if (!style) { style = document.createElement("style"); style.id = "pq-page-size"; document.head.append(style); }
    style.textContent = sheet ? "@page { size: A4; margin: 0; }" : `@page { size: ${z.w}mm ${z.h}mm; margin: 0; }`;
    const save = (k, v) => { localStorage.setItem(KEY, JSON.stringify({ ...opts(), [k]: v })); draw(); };
    $("#size", main).onchange = (e) => save("size", e.target.value);
    $("#where", main).onchange = (e) => save("where", e.target.checked);
    $("#tag", main).onchange = (e) => save("tag", +e.target.value);
    $("#tagname", main).onchange = (e) => save("tagName", e.target.checked);
    $("#addr", main).onchange = (e) => { base = e.target.value; localStorage.setItem(ADDR_KEY, base); draw(); };
    $$("[data-p]", main).forEach((c) => c.onchange = () => { c.checked ? picked.add(+c.dataset.p) : picked.delete(+c.dataset.p); draw(); });
    $("#do-print", main).onclick = () => window.print();
    $("#dl-3mf", main).onclick = () => download3d(ps, base, o, "3mf");
    $("#dl-stl", main).onclick = () => download3d(ps, base, o, "stl");
    $("#back", main).onclick = () => { if (history.length > 1) history.back(); else go("printers"); };
  };
  draw();
  addresses().then((list) => {
    addrs = list;
    const saved = localStorage.getItem(ADDR_KEY);
    base = list.includes(saved) ? saved : list[0];
    draw();
  });
  return () => document.getElementById("pq-page-size")?.remove();
}

/** The name as a grid of cells, drawn on a canvas: grid[row][col], row 0 at the top. */
function textGrid(text, heightMm, cellMm, maxWidthMm) {
  const c = document.createElement("canvas"), ctx = c.getContext("2d");
  let size = heightMm / cellMm;
  const font = () => `700 ${size}px Arial, Helvetica, sans-serif`;
  ctx.font = font();
  const maxW = maxWidthMm / cellMm;
  if (ctx.measureText(text).width > maxW) size *= maxW / ctx.measureText(text).width;
  ctx.font = font();
  c.width = Math.ceil(ctx.measureText(text).width) + 4;
  c.height = Math.ceil(size * 1.4) + 4;
  ctx.font = font();
  ctx.textBaseline = "top";
  ctx.fillStyle = "#000";
  ctx.fillText(text, 2, 2);
  const px = ctx.getImageData(0, 0, c.width, c.height).data;
  let grid = [];
  for (let y = 0; y < c.height; y++) {
    const row = [];
    for (let x = 0; x < c.width; x++) row.push(px[(y * c.width + x) * 4 + 3] > 127);
    grid.push(row);
  }
  grid = grid.filter((r) => r.some(Boolean));  // trim empty rows (spaces between letters stay)
  if (!grid.length) return null;
  const cols = grid[0].map((_, x) => grid.some((r) => r[x]));
  const first = cols.indexOf(true), last = cols.lastIndexOf(true);
  return { grid: grid.map((r) => r.slice(first, last + 1)) };
}

function download3d(ps, base, o, kind) {
  const tags = ps.map((p) => tagModel(qrMatrix(printerLink(base, p.id)), { size: +o.tag, name: o.tagName ? `${p.name} #${p.id}` : "", textGrid }));
  const data = kind === "3mf" ? to3mf(tags) : toStl(tags);
  const blob = new Blob([data], { type: kind === "3mf" ? "model/3mf" : "model/stl" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  const one = ps.length === 1 ? ps[0].name.replace(/[^\w.-]+/g, "-").replace(/^-+|-+$/g, "") : "";
  a.download = `qr-${one || "printers"}.${kind}`;
  document.body.append(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  toast(t("The file is downloaded. Open it in your slicer."), "ok");
}

// ---------------------------------------------------------------- a way in from the printer window
registerPrinterSection({
  id: "qr", order: 96, slot: "actions",
  render(p) { return `<a class="btn sm ghost" href="#/printers/labels/${p.id}">${icon("qr")}${t("QR code")}</a>`; },
});
