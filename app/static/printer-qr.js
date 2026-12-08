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
    // the few things you do standing at the printer, biggest first: what it waits for, then filament, then the print
    const big = [];
    if (run && canClear(p)) big.push(`<button class="btn success xl" data-a="clear-plate">${icon("check")}${t("The plate is cleared")}</button>`);
    if (run && p.needs === "paused" && caps.has("resume")) big.push(`<button class="btn primary xl" data-a="resume">${icon("play")}${t("Resume print")}</button>`);
    if (run && p.needs === "ask_finished") big.push(`<button class="btn success xl" data-a="did-finish">${icon("check")}${t("Yes, it finished")}</button>`,
      `<button class="btn xl" data-a="did-not-finish">${t("No, it stopped")}</button>`);
    if (run && info) big.push(`<button class="btn xl" id="pq-fill">${icon("spool")}${t("I put filament in")}</button>`);
    if (run && caps.has("pause") && st.status === "printing") big.push(`<button class="btn xl" data-a="pause">${icon("pause")}${t("Pause")}</button>`);
    if (run && caps.has("resume") && st.status === "paused" && p.needs !== "paused") big.push(`<button class="btn primary xl" data-a="resume">${icon("play")}${t("Resume")}</button>`);
    const why = !p.needs ? "" : (p.needs === "paused" || p.needs === "error") && st.error ? errorText(st) : NEEDS[p.needs]?.help;
    const now = hasJob ? `<strong class="pq-job">${esc(st.job_name)}</strong>
        ${st.progress != null ? `<div class="bar st-${s}"><i style="width:${Math.min(100, st.progress)}%"></i></div>` : ""}
        <small class="muted">${[st.progress != null ? `${Math.round(st.progress)}%` : "",
          st.remaining_s != null ? `${fmtDur(st.remaining_s)} ${t("left")} · ${t("complete")} ${fmtWhen(st.remaining_s)}` : ""].filter(Boolean).join(" · ")}</small>`
      : `<span class="muted">${esc(s === "offline" ? (st.error ? errorText(st) : t("No connection")) : ["ready", "idle"].includes(s) ? t("Ready for the next print") : statusLabel(p))}</span>`;
    const spools = info ? (info.spools.length ? info.spools.map((x) => `<div class="pq-spool">${sw(x)}<div class="grow"><strong>${esc(spoolName(x))}</strong>
          <small>${esc([x.slot_label, x.brand, `#${x.id}`].filter(Boolean).join(" · "))}</small></div><span class="num">${fmtG(x.remaining_g)}</span></div>`).join("")
        : `<p class="muted">${t("No spool set")}</p>`)
      : ams.length ? `<div class="ams">${ams.map((a) => `<span class="spool"><i style="background:${esc(a.color)}"></i>${esc(a.type)}${a.remain >= 0 ? ` · ${a.remain}%` : ""}</span>`).join("")}</div>` : "";
    main.innerHTML = `<div class="pq-scan">
      <nav class="pq-top"><a href="#/">${icon("back")}${t("All printers")}</a></nav>
      <header class="pq-head st-${s}">${pictureHtml(p, "sm")}<div class="grow"><h1>${esc(p.name)}</h1>
        <div class="pq-meta">${statusBadge(p)}<span class="faint">${esc([p.model, p.group].filter(Boolean).join(" · "))}</span></div></div></header>
      ${why ? `<p class="pq-why">${esc(why)}</p>` : ""}
      ${big.length ? `<div class="pq-big">${big.join("")}</div>` : ""}
      <section class="pq-box">${now}</section>
      ${spools ? `<section class="pq-box"><h2>${t("Filament")}</h2>${spools}</section>` : ""}
      <p class="pq-temps">${t("Nozzle")} <b>${fmtTemp(st.nozzle_temp, st.nozzle_target)}</b> · ${t("Bed")} <b>${fmtTemp(st.bed_temp, st.bed_target)}</b></p>
      ${run ? "" : `<p class="hint pq-note">${t("Your login can look, but not change anything.")}</p>`}
      <div class="pq-foot">${run && caps.has("cancel") && isActive(p) ? `<button class="btn ghost danger-text" data-a="cancel">${icon("stop")}${t("Stop print")}</button>` : ""}
        <button class="btn ghost" id="pq-full">${icon("expand")}${t("Show everything")}</button></div>
    </div>`;
    $$("[data-a]", main).forEach((b) => b.onclick = async () => {
      const a = b.dataset.a;
      if (a === "cancel" && !(await confirmModal(t("Stop the print?"), t("The print on {name} will be stopped and can't be resumed.", { name: p.name }), t("Stop print"), true))) return;
      b.disabled = true;
      await act(() => api(`/api/printers/${p.id}/${a}`, { method: "POST" }), a === "clear-plate" ? t("{name} is ready again", { name: p.name }) : null);
      b.disabled = false;
    });
    $("#pq-fill", main)?.addEventListener("click", () => fillFlow(p, async () => { fil = await filamentInfo(true); draw(); }));
    $("#pq-full", main).onclick = () => { go("dashboard"); setTimeout(() => openPrinter(p.id), 50); };
  };
  draw();
  filamentInfo().then((f) => { fil = f; draw(); });
  const timer = setInterval(() => filamentInfo(true).then((f) => { fil = f; }), 60000);
  const off = subscribe(deferWhileTouching(draw));
  return () => { off(); clearInterval(timer); };
}

// ---------------------------------------------------------------- "I put filament in"
/** "#3 · Polymaker · Shelf A › Top · 820 g" */
export const spoolLine = (s) => [`#${s.id}`, s.brand, s.printer_name ? `${s.printer_name}${s.slot_label ? ` (${s.slot_label})` : ""}` : s.location, fmtG(s.remaining_g)].filter(Boolean).join(" · ");
export const spoolButton = (s, attr = "data-sid") => `<button class="pq-spool pick" ${attr}="${s.id}">${sw(s)}<span class="grow"><strong>${esc(spoolName(s))}</strong>
  <small>${esc(spoolLine(s))}</small></span></button>`;

/** Put spool in printer p (slot) and show what happened, with the other likely spools to switch to in one tap.
 * from: the line under the title (default: where it was taken from). again: a "Put another one in" button. */
export async function loadAndConfirm(m, p, slot, spool, others, done, { from = "", again = null } = {}) {
  const r = await act(() => api(`/api/filament/spools/${spool.id}/load`, { method: "POST", body: { printer_id: p.id, slot } }));
  if (!r) return;
  const whence = from ? esc(from) : spool.location ? t("Taken from {place}", { place: `<b>${esc(spool.location)}</b>` }) : t("Taken from stock");
  m.innerHTML = `<div class="pq-done">${icon("check", "lg")}
      <h2>${t("{what} is in {printer}", { what: esc(spoolName(r)), printer: esc(p.name) })}${r.slot_label ? ` <span class="faint">${esc(r.slot_label)}</span>` : ""}</h2>
      <p>${whence} · #${r.id}${r.brand ? ` · ${esc(r.brand)}` : ""} · ${fmtG(r.remaining_g)}</p></div>
    ${others.length ? `<h3 class="pq-sub">${t("Not that spool? Tap the right one")}</h3><div class="pq-pick">${others.map((s) => spoolButton(s)).join("")}</div>` : ""}
    <div class="pq-big">${again ? `<button class="btn xl" id="pq-again">${icon("plus")}${t("Put another one in")}</button>` : ""}
      <button class="btn primary xl" data-close>${t("Done")}</button></div>`;
  $$("[data-sid]", m).forEach((b) => b.onclick = async () => {
    const right = others.find((s) => s.id === +b.dataset.sid);
    // the wrong guess goes back as it was (loading the right one put it back as "opened")
    await api(`/api/filament/spools/${spool.id}`, { method: "PATCH", body: { state: spool.state } }).catch(() => null);
    loadAndConfirm(m, p, slot, right, [spool, ...others.filter((s) => s.id !== right.id)], done, { from, again });
  });
  $("#pq-again", m)?.addEventListener("click", again);
  $("[data-close]", m).onclick = closeModal;
  done?.();
}

/** Scanned a printer and said "I put filament in": tap the colour, Spoolmill takes it from stock. Which spool (an open
 * one first, else the oldest) and which slot (the one the AMS shows it in, else the first free one) it works out itself;
 * both can be changed with one tap. A printer with an AMS or several tools can get several in a row. */
async function fillFlow(p, done) {
  const m = openModal(`<span class="spinner"></span>`);
  const pick = async () => {
    const d = await act(() => api(`/api/scan/printers/${p.id}/fill`));
    if (!d) return closeModal();
    const many = d.slots.length > 1;
    let slot = null;  // null: worked out per filament
    m.innerHTML = `<h2>${t("What did you put in {name}?", { name: esc(p.name) })}</h2>
      ${many ? `<div class="pq-slots">${d.slots.map((x) => `<button class="chip" data-slot="${x.slot}" aria-pressed="false">
        ${x.spool ? sw(x.spool, "sm") : x.ams?.color ? sw(x.ams.color, "sm") : ""}${esc(x.label)}</button>`).join("")}</div>
        <p class="hint">${t("Spoolmill picks the slot. Tap one to choose it yourself.")}</p>` : ""}
      ${d.kinds.length > 8 ? `<input id="pq-q" type="search" placeholder="${t("Search colour, material or #number")}" autocomplete="off">` : ""}
      <div class="pq-kinds" id="pq-kinds"></div>
      <div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${t("Cancel")}</button></div>`;
    const draw = (q = "") => {
      const words = q.toLowerCase().split(/\s+/).filter(Boolean);
      const hit = (k) => words.every((w) => [k.pick, ...k.others].some((s) => `#${s.id} ${spoolName(s)} ${s.brand || ""} ${s.location || ""}`.toLowerCase().includes(w)));
      const list = d.kinds.filter(hit);
      $("#pq-kinds", m).innerHTML = list.length ? list.map((k) => `<button class="pq-kind" data-k="${esc(k.key)}">${sw(k)}
          <span><strong>${esc(spoolName(k))}</strong><small>${t("{n} in stock", { n: k.count })}</small></span></button>`).join("")
        : `<p class="muted">${d.kinds.length ? t("No spool matches.") : t("No filament in stock. Add spools under Filament.")}</p>`;
      $$("[data-k]", m).forEach((b) => b.onclick = () => {
        const k = d.kinds.find((x) => x.key === b.dataset.k);
        const free = d.slots.find((x) => x.slot !== 254 && !x.spool) || d.slots.find((x) => !x.spool);
        const use = slot ?? k.slot ?? free?.slot ?? d.slots[0].slot;
        loadAndConfirm(m, p, use, k.pick, k.others, done, { again: many ? pick : null });
      });
    };
    draw();
    $$("[data-slot]", m).forEach((b) => b.onclick = () => {
      slot = +b.dataset.slot;
      $$("[data-slot]", m).forEach((x) => x.setAttribute("aria-pressed", x === b));
    });
    $("#pq-q", m)?.addEventListener("input", (e) => draw(e.target.value));
    $("[data-close]", m).onclick = closeModal;
  };
  pick();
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
  match: /^(printers|places)\/labels(?:\/([\d,]+))?$/,
  render(main, [kind, ids]) { return labelsPage(main, kind, ids ? ids.split(",").map(Number) : null); },
});

export const placeLink = (base, id) => `${base.replace(/\/+$/, "")}/#/place/${id}`;

/** What goes on the labels: printers, or storage places (by id, so a code still works after a rename). */
async function labelItems(kind) {
  if (kind === "places") {
    const places = await api("/api/filament/places").catch(() => []);
    return places.filter((x) => x.id != null).map((x) => {
      const parts = x.name.split(/\s*›\s*/);
      return { id: x.id, name: parts.at(-1), num: "", sub: parts.slice(0, -1).join(" › "), tag: parts.at(-1),
        link: (base) => placeLink(base, x.id), hint: t("Scan to take filament out or put it in") };
    });
  }
  return printersList().map((p) => ({ id: p.id, name: p.name, num: `#${p.id}`, sub: [p.model, p.group].filter(Boolean).join(" · "),
    tag: `${p.name} #${p.id}`, link: (base) => printerLink(base, p.id), hint: t("Scan for status and actions") }));
}

function label(x, base, o, z) {
  const sub = [x.num, o.where ? x.sub : ""].filter(Boolean).join(" · ");
  return `<div class="pq-label${z.square ? " sq" : ""}">${qrSvg(x.link(base), { label: x.name })}<div class="pq-ltxt">
    <strong>${esc(x.name)}</strong>${sub ? `<span>${esc(sub)}</span>` : ""}<small>${esc(x.hint)}</small></div></div>`;
}

function labelsPage(main, kind, only) {
  let items = [], picked = new Set(only || []), addrs = [location.origin], base = location.origin, hasPlaces = false;
  const places = kind === "places";
  const draw = () => {
    const o = opts(), z = SIZES[o.size] || SIZES["50x30"], sheet = !!z.cols;
    const ps = items.filter((x) => picked.has(x.id));
    const tag = ps.length ? tagModel(qrMatrix(ps[0].link(base)), { size: +o.tag }) : null;
    main.innerHTML = `<div class="pq-bar">
        <div class="pq-bar-row"><h1>${t("QR codes")}</h1>
          ${hasPlaces || places ? `<div class="pq-tabs"><a class="chip" aria-pressed="${!places}" href="#/printers/labels">${icon("printer")}${t("Printers")}</a>
            <a class="chip" aria-pressed="${places}" href="#/places/labels">${icon("pin")}${t("Storage places")}</a></div>` : ""}
          <span class="spacer"></span><button class="btn" id="back">${t("Close")}</button></div>
        <p class="muted">${places ? t("Stick the code on the shelf or box. Scanning it shows the spools there, to take out or put in.")
          : t("Stick the code on the printer. A phone that scans it opens the printer, after logging in.")}</p>
        <div class="pq-chips">${items.map((x) => `<label class="chip ${picked.has(x.id) ? "on" : ""}"><input type="checkbox" data-p="${x.id}" ${picked.has(x.id) ? "checked" : ""}>${esc(places && x.sub ? `${x.sub} › ${x.name}` : x.name)}</label>`).join("")}</div>
        <div class="pq-bar-row"><label class="pq-f">${t("Address in the code")}<select id="addr">${addrs.map((a) => `<option ${a === base ? "selected" : ""}>${esc(a)}</option>`).join("")}</select></label></div>
        ${localHost(base) ? `<div class="alert warn">${icon("alert")}<span>${t("This address only works on this computer. Open Spoolmill from its network address to get a code that works on phones.")}</span></div>` : ""}
        <div class="pq-cols">
          <div class="pq-col"><h2>${t("Paper label")}</h2>
            <div class="pq-bar-row"><select id="size" aria-label="${t("Size")}">${Object.entries(SIZES).map(([k, v]) => `<option value="${k}" ${k === o.size ? "selected" : ""}>${v.label()}</option>`).join("")}</select>
            <label class="checkrow"><input type="checkbox" id="where" ${o.where ? "checked" : ""}>${places ? t("Where it is") : t("Model and placement")}</label></div>
            <div class="pq-bar-row"><button class="btn primary" id="do-print" ${ps.length ? "" : "disabled"}>${icon("download")}${t("Print or save as PDF")}</button></div></div>
          <div class="pq-col"><h2>${t("3D-printed tag")}</h2>
            <div class="pq-bar-row"><select id="tag" aria-label="${t("Size")}">${[30, 40, 50, 60].map((s) => `<option value="${s}" ${s === +o.tag ? "selected" : ""}>${s} mm</option>`).join("")}</select>
            <label class="checkrow"><input type="checkbox" id="tagname" ${o.tagName ? "checked" : ""}>${places ? t("Name under the code") : t("Name and number under the code")}</label></div>
            <div class="pq-bar-row"><button class="btn" id="dl-3mf" ${ps.length ? "" : "disabled"}>${icon("download")}3MF</button>
            <button class="btn" id="dl-stl" ${ps.length ? "" : "disabled"}>${icon("download")}STL</button></div>
            <p class="hint">${t("White plate, black code. One colour only: change filament at {h} mm.", { h: BASE_MM.toLocaleString(LOCALE) })}</p>
            ${tag && tag.cell < 0.8 ? `<p class="hint warn-text">${t("The squares are under 0.8 mm. Choose a bigger tag if your phone can't read it.")}</p>` : ""}</div>
        </div>
      </div>
      ${ps.length ? `<div class="pq-sheet ${sheet ? "a4" : "roll"}" style="--w:${z.w}mm;--h:${z.h}mm;--cols:${z.cols || 1};--mt:${z.mt || 0}mm;--ml:${z.ml || 0}mm;--gap:${z.gap || 0}mm">
        ${ps.map((x) => label(x, base, o, z)).join("")}</div>`
        : `<p class="muted">${!items.length && places ? t("No storage places yet. Add them under Filament.") : places ? t("Pick at least one place.") : t("Pick at least one printer.")}</p>`}`;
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
    $("#dl-3mf", main).onclick = () => download3d(ps, base, o, "3mf", kind);
    $("#dl-stl", main).onclick = () => download3d(ps, base, o, "stl", kind);
    $("#back", main).onclick = () => { if (history.length > 1) history.back(); else go(places ? "filament" : "printers"); };
  };
  draw();
  // storage places are optional: the tab only shows when there are places to label
  // and storage places are turned on (Filament settings; off = one shared stock)
  if (!places && moduleOn("filament")) Promise.all([api("/api/filament/settings"), api("/api/filament/places")])
    .then(([st, l]) => { hasPlaces = !!st.places && l.some((x) => x.id != null); draw(); }).catch(() => {});
  labelItems(kind).then((list) => {
    items = list;
    if (!only) picked = new Set(list.map((x) => x.id));
    draw();
  });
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

function download3d(ps, base, o, kind, what) {
  const tags = ps.map((x) => tagModel(qrMatrix(x.link(base)), { size: +o.tag, name: o.tagName ? x.tag : "", textGrid }));
  const data = kind === "3mf" ? to3mf(tags) : toStl(tags);
  const blob = new Blob([data], { type: kind === "3mf" ? "model/3mf" : "model/stl" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  const one = ps.length === 1 ? ps[0].name.replace(/[^\w.-]+/g, "-").replace(/^-+|-+$/g, "") : "";
  a.download = `qr-${one || what}.${kind}`;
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
