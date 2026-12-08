// Filament page, the catalog side: filament types and makers, places (drag spools between them),
// the "find your filament" search, own fields, and connecting Klipper/OctoPrint/Home Assistant.
import { t } from "./i18n.js";
import { $, esc, api, act, confirmModal, icon, emptyState, toast } from "./ui.js";
import { openModal, closeModal, fmtG, fmtMoney } from "./modal.js";
import { MATERIALS, sw, spoolName, typeName, extraInputs, readExtra, extraRows } from "./filament-common.js";
import { combo } from "./combo.js";

export const cat = { vendors: [], types: [], places: [], fields: [], db: {} };

export async function loadCatalog() {
  const c = await api("/api/filament/catalog").catch(() => null);
  if (c) Object.assign(cat, c);
  return c;
}

export const placeOptions = (id) => `<datalist id="${id}">${cat.places.map((p) => `<option value="${esc(p.name)}">`).join("")}</datalist>`;

// Places sit inside each other (Garage › Shelf A › Top), stored as the whole path; see app/filament/catalog.py.
export const PLACE_SEP = " › ";
export const inPlace = (loc, place) => { const a = (loc || "").toLowerCase(), b = place.toLowerCase(); return a === b || a.startsWith(b + PLACE_SEP.toLowerCase()); };

/** Turn a text field into a drop-down of your places (type to search, or type a new one). */
export function placeCombo(input) {
  return combo(input, {
    items: () => cat.places.map((p) => ({ value: p.name, hint: p.total_spools ? t("{n} in stock", { n: p.total_spools }) : "" })),
    newText: (q) => t("New place: {name}", { name: q }),
    empty: t("No places yet. Type one, e.g. Shelf A."),
  });
}

const vendorEmpty = (vid) => cat.vendors.find((v) => v.id === vid)?.empty_spool_g ?? null;

// ---------------------------------------------------------------- find your filament
export function filamentFinder() {
  return `<div class="f-finder"><input id="find" type="search" autocomplete="off" placeholder="${t("e.g. Bambu PLA Basic black")}">
    <div class="f-hits" hidden></div></div>`;
}

export function bindFinder(box) {
  const input = box.querySelector("input"), hits = box.querySelector(".f-hits");
  let timer = null, seq = 0, list = [], retry = null, tries = 0;
  const pick = (p) => {
    input.value = typeName(p);
    hits.hidden = true;
    box.dispatchEvent(new CustomEvent("pick", { detail: { ...p, vendor_empty_g: vendorEmpty(p.vendor_id) } }));
  };
  const show = (r) => {
    list = [...r.own.map((p) => ({ own: p })), ...r.db.map((d) => ({ db: d }))];
    const st = r.db_status || {};
    // the community database is fetched the first time someone searches: say so, and search again once it is here
    const waiting = !st.available && !st.error;
    const note = !r.db.length && (st.loading || waiting) ? t("Getting the filament database…")
      : !r.db.length && !st.available && st.error ? t("The filament database needs internet the first time. Fill in below for now.") : "";
    clearTimeout(retry);
    if (!r.db.length && (st.loading || waiting) && tries++ < 20) retry = setTimeout(() => input.oninput(), 3000);
    if (!list.length && !note) { hits.innerHTML = `<div class="f-hit hint">${t("Nothing found. Fill in below.")}</div>`; hits.hidden = false; return; }
    hits.innerHTML = list.map((x, i) => {
      if (x.own) {
        const p = x.own;
        return `<button type="button" class="f-hit" data-i="${i}">${sw(p, "sm")}<span><strong>${esc(typeName(p))}</strong>
          <small>${fmtG(p.net_weight_g)}${p.spools ? ` · ${t("{n} in stock", { n: p.spools })}` : ""}</small></span></button>`;
      }
      const d = x.db;
      return `<button type="button" class="f-hit" data-i="${i}">${sw({ color_hex: d.color_hex, color_hexes: d.color_hexes, multi_color: d.multi_color }, "sm")}<span><strong>${esc(d.maker)} ${esc(d.name)}</strong>
        <small>${esc(d.material)} · ${fmtG(d.weight || 1000)}${d.diameter !== 1.75 ? ` · ${d.diameter} mm` : ""}${d.extruder_temp ? ` · ${d.extruder_temp}°C` : ""}</small></span></button>`;
    }).join("") + (note ? `<div class="f-hit hint">${note}</div>` : "");
    hits.hidden = false;
    hits.querySelectorAll("[data-i]").forEach((b) => b.onclick = async () => {
      const x = list[+b.dataset.i];
      if (x.own) return pick(x.own);
      b.disabled = true;
      const p = await act(() => api("/api/filament/types/from-db", { method: "POST", body: { id: x.db.id } }));
      if (p) { await loadCatalog(); pick(p); }
      b.disabled = false;
    });
  };
  input.oninput = () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) { hits.hidden = true; return; }
    timer = setTimeout(async () => {
      const n = ++seq;
      const r = await api(`/api/filament/search?q=${encodeURIComponent(q)}`).catch(() => null);
      if (r && n === seq) show(r);
    }, 220);
  };
  input.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); hits.querySelector("[data-i]")?.click(); } };
}

// ---------------------------------------------------------------- filament types tab
let tq = "", tvendor = null;

export function drawTypes(body, ctx) {
  const words = tq.toLowerCase().split(/\s+/).filter(Boolean);
  const list = cat.types.filter((p) => (tvendor == null || p.vendor_id === tvendor)
    && words.every((w) => `${p.vendor} ${p.name} ${p.material} ${p.color_name} ${p.article_nr}`.toLowerCase().includes(w)));
  const makers = cat.vendors.filter((v) => v.filaments);
  body.innerHTML = `<div class="toolbar">
      ${makers.length > 1 ? `<button class="chip" data-v="" aria-pressed="${tvendor == null}">${t("All")}</button>${makers.map((v) =>
        `<button class="chip" data-v="${v.id}" aria-pressed="${tvendor === v.id}">${esc(v.name)}<span class="n">${v.filaments}</span></button>`).join("")}` : ""}
      <span class="spacer"></span><div class="field" style="min-width:200px"><input id="tq" type="search" placeholder="${t("Search")}" value="${esc(tq)}"></div>
      <button class="btn" id="makers">${t("Makers")}</button><button class="btn" id="new-type">${icon("plus")}${t("New type")}</button></div>
    ${cat.types.length ? `<div class="panel table-wrap">${list.length ? `<table><thead><tr><th>${t("Filament")}</th><th class="num">${t("In stock")}</th><th class="hide-sm">${t("Temperatures")}</th><th class="hide-sm num">${t("Price/kg")}</th></tr></thead><tbody>
      ${list.map((p) => `<tr class="click" data-id="${p.id}"><td><div class="f-col">${sw(p, "sm")}<span><strong>${esc(p.color_name || p.name || p.material)}</strong>
        <span class="faint"> ${esc([p.vendor, p.material].filter(Boolean).join(" "))}</span>${p.name && p.color_name && p.name !== p.color_name ? `<div class="hint">${esc(p.name)}</div>` : ""}</span></div></td>
        <td class="num">${p.spools ? `<strong>${fmtG(p.grams)}</strong> <span class="faint">· ${p.spools}</span>` : `<span class="faint">–</span>`}</td>
        <td class="hide-sm">${[p.extruder_temp && `${p.extruder_temp}°`, p.bed_temp && `${p.bed_temp}°`].filter(Boolean).join(" / ") || `<span class="faint">–</span>`}</td>
        <td class="hide-sm num">${p.price ? fmtMoney(p.price / (p.net_weight_g / 1000), ctx.cur()) : `<span class="faint">–</span>`}</td></tr>`).join("")}
      </tbody></table>` : `<div class="empty"><p>${t("No filament types match.")}</p></div>`}</div>`
    : `<div class="panel">${emptyState({ art: "spool", title: t("No filament types yet"),
        text: t("They are made when you add spools. You can also add them here, e.g. from the filament database."),
        actions: `<button class="btn primary" id="first-type">${icon("plus")}${t("New type")}</button>` })}</div>`}`;
  body.querySelectorAll("[data-v]").forEach((c) => c.onclick = () => { tvendor = c.dataset.v ? +c.dataset.v : null; drawTypes(body, ctx); });
  const qi = $("#tq");
  qi.oninput = () => { tq = qi.value; drawTypes(body, ctx); const n = $("#tq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  body.querySelectorAll("tr[data-id]").forEach((r) => r.onclick = () => typeDetail(+r.dataset.id, ctx));
  $("#new-type").onclick = () => typeForm(null, ctx);
  $("#first-type")?.addEventListener("click", () => typeForm(null, ctx));
  $("#makers").onclick = () => makersModal(ctx);
}

const presetFrom = (p) => ({
  filament_id: p.id, material: p.material, color_name: p.color_name || p.name, color_hex: p.color_hex, brand: p.vendor,
  color_hexes: (p.color_hexes || "").split(",").filter(Boolean), net_weight_g: p.net_weight_g, diameter: p.diameter,
  empty_spool_g: p.empty_spool_g ?? vendorEmpty(p.vendor_id) ?? 250, price: p.price,
});

export async function typeDetail(fid, ctx) {
  await loadCatalog();
  const p = cat.types.find((x) => x.id === fid);
  if (!p) return;
  const rows = [
    [t("Maker"), esc(p.vendor) || "–"], [t("Material"), esc(p.material)],
    p.name && p.name !== p.color_name ? [t("Name"), esc(p.name)] : null,
    [t("Spool"), `${fmtG(p.net_weight_g)}${p.empty_spool_g != null ? ` · ${t("empty spool")} ${fmtG(p.empty_spool_g)}` : ""}`],
    p.price ? [t("Price"), `${fmtMoney(p.price, ctx.cur())} · ${fmtMoney(p.price / (p.net_weight_g / 1000), ctx.cur())}/kg`] : null,
    p.extruder_temp || p.bed_temp ? [t("Temperatures"), [p.extruder_temp && `${t("nozzle")} ${p.extruder_temp}°C`, p.bed_temp && `${t("bed")} ${p.bed_temp}°C`].filter(Boolean).join(" · ")] : null,
    [t("Diameter"), `${p.diameter} mm${p.density ? ` · ${p.density} g/cm³` : ""}`],
    p.article_nr ? [t("Item number"), esc(p.article_nr)] : null,
    ...extraRows(cat.fields, "filament", p.extra),
    p.note ? [t("Note"), esc(p.note)] : null,
    [t("In stock"), p.spools ? `${fmtG(p.grams)} · ${p.spools} ${p.spools === 1 ? t("spool") : t("spools")}` : t("none")],
  ].filter(Boolean);
  const mine = ctx.spools.filter((s) => s.filament_id === p.id);
  const m = openModal(`<div class="spool-hero">${sw(p)}<div><h2>${esc(p.color_name || p.name || p.material)}</h2>
      <div class="sub">${esc([p.vendor, p.material].filter(Boolean).join(" "))}</div></div></div>
    <dl class="kv">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
    ${mine.length ? `<div class="section"><h3>${t("Spools")}</h3>${mine.map((s) => `<div class="f-hist"><a href="javascript:void 0" data-spool="${s.id}">#${s.id}</a>
      <span class="hint">${esc(s.printer_name ? `${s.printer_name} ${s.slot_label}` : s.location || "")}</span><span class="num">${fmtG(s.remaining_g)}</span></div>`).join("")}</div>` : ""}
    <div class="btn-row"><button class="btn danger-ghost" id="del">${t("Delete")}</button><span class="spacer"></span>
      <button class="btn" id="edit">${t("Edit")}</button><button class="btn primary" id="add">${icon("plus")}${t("Add spool")}</button></div>`);
  m.querySelectorAll("[data-spool]").forEach((a) => a.onclick = () => ctx.spoolDetail(+a.dataset.spool));
  m.querySelector("#add").onclick = () => ctx.spoolForm(null, presetFrom(p));
  m.querySelector("#edit").onclick = () => typeForm(p, ctx);
  m.querySelector("#del").onclick = async () => {
    closeModal();
    if (await confirmModal(t("Delete this filament type?"), t("Its spools stay, with their colour and material."), t("Delete"), true)) {
      await act(() => api(`/api/filament/types/${p.id}`, { method: "DELETE" }).then(() => true), t("Deleted"));
      ctx.reload();
    }
  };
}

function typeForm(p, ctx) {
  const v = { vendor: "", name: "", material: "PLA", color_name: "", color_hex: "#888888", color_hexes: "", multi_color: "",
    net_weight_g: 1000, empty_spool_g: "", price: "", density: "", diameter: 1.75, extruder_temp: "", bed_temp: "", article_nr: "", note: "", extra: {}, ...(p || {}) };
  const hexes = (v.color_hexes || "").split(",").filter(Boolean);
  const num = (id, label, val, attrs = "") => `<div class="field"><label for="${id}">${label}</label><input id="${id}" type="number" ${attrs} value="${val ?? ""}"></div>`;
  const m = openModal(`<h2>${p ? t("Edit filament type") : t("New filament type")}</h2>
    <form class="form" id="tf">
      ${p ? "" : `<div class="field"><label for="find">${t("Find your filament")}</label>${filamentFinder()}</div>`}
      <div class="two"><div class="field"><label for="t-vendor">${t("Maker")}</label><input id="t-vendor" value="${esc(v.vendor)}" maxlength="60" list="t-vendors">
          <datalist id="t-vendors">${cat.vendors.map((x) => `<option value="${esc(x.name)}">`).join("")}</datalist></div>
        <div class="field"><label for="t-mat">${t("Material")}</label><input id="t-mat" value="${esc(v.material)}" maxlength="30" required list="t-mats">
          <datalist id="t-mats">${MATERIALS.map((x) => `<option value="${x}">`).join("")}</datalist></div></div>
      <div class="field"><label for="t-cn">${t("Colour")}</label><div class="f-colrow"><input id="t-cn" value="${esc(v.color_name)}" maxlength="40" placeholder="${t("Colour name, e.g. Jade White")}">
        <input id="t-hex" type="color" value="${esc(v.color_hex)}" aria-label="${t("Pick the exact colour")}"><span id="t-more">${hexes.slice(1).map((h) => `<input type="color" class="xcol" value="${esc(h)}" aria-label="${t("Colour")}">`).join("")}</span>
        <button type="button" class="btn ghost sm" id="t-addcol" title="${t("Several colours on one spool")}">+</button></div></div>
      <div class="field" id="t-mc" ${hexes.length > 1 ? "" : "hidden"}><label for="t-dir">${t("Several colours")}</label><select id="t-dir">
        <option value="coaxial" ${v.multi_color !== "longitudinal" ? "selected" : ""}>${t("Side by side (dual/tri colour)")}</option>
        <option value="longitudinal" ${v.multi_color === "longitudinal" ? "selected" : ""}>${t("Changes along the spool (gradient)")}</option></select></div>
      <div class="two">${num("t-net", t("Filament on the spool (g)"), v.net_weight_g, 'min="1" required')}${num("t-empty", t("Empty spool weighs (g)"), v.empty_spool_g, 'min="0"')}</div>
      <div class="two">${num("t-price", `${t("Price per spool")} (${esc(ctx.cur())})`, v.price || "", 'min="0" step="0.01"')}
        <div class="field"><label for="t-art">${t("Item number")}</label><input id="t-art" value="${esc(v.article_nr)}" maxlength="60"></div></div>
      <div class="two">${num("t-ext", t("Nozzle °C"), v.extruder_temp, 'min="0" max="500"')}${num("t-bed", t("Bed °C"), v.bed_temp, 'min="0" max="200"')}</div>
      <details class="more"><summary>${t("More settings")}</summary><div class="form" style="margin-top:.6rem">
        <div class="field"><label for="t-name">${t("Name")} <span class="hint">(${t("optional")})</span></label><input id="t-name" value="${esc(v.name)}" maxlength="80" placeholder="PLA Basic, Matte …"></div>
        <div class="two">${num("t-den", t("Density (g/cm³)"), v.density, 'min="0.5" max="5" step="0.01"')}
          <div class="field"><label for="t-dia">${t("Diameter (mm)")}</label><select id="t-dia"><option ${v.diameter == 1.75 ? "selected" : ""}>1.75</option><option ${v.diameter == 2.85 ? "selected" : ""}>2.85</option></select></div></div>
        ${extraInputs(cat.fields, "filament", v.extra)}
        <div class="field"><label for="t-note">${t("Note")}</label><textarea id="t-note" maxlength="500">${esc(v.note)}</textarea></div></div></details>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary">${t("Save")}</button></div></form>`, { wide: true });
  const more = m.querySelector("#t-more");
  const syncMc = () => { m.querySelector("#t-mc").hidden = !more.children.length; };
  m.querySelector("#t-addcol").onclick = () => {
    if (more.children.length < 3) more.insertAdjacentHTML("beforeend", `<input type="color" class="xcol" value="#ffffff" aria-label="${t("Colour")}">`);
    syncMc();
  };
  const finder = m.querySelector(".f-finder");
  if (finder) {
    bindFinder(finder);
    finder.addEventListener("pick", (e) => { closeModal(); typeDetail(e.detail.id, ctx); ctx.reload(); });
  }
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#tf").onsubmit = async (e) => {
    e.preventDefault();
    const val = (id) => m.querySelector(id).value.trim();
    const n = (id) => (val(id) === "" ? null : +val(id));
    const hx = [val("#t-hex"), ...[...more.querySelectorAll(".xcol")].map((x) => x.value)];
    const body = {
      vendor: val("#t-vendor"), material: val("#t-mat"), color_name: val("#t-cn"), color_hex: val("#t-hex"),
      color_hexes: hx.length > 1 ? hx : [], multi_color: hx.length > 1 ? val("#t-dir") : "", net_weight_g: n("#t-net") || 1000,
      empty_spool_g: n("#t-empty"), price: n("#t-price") || 0, extruder_temp: n("#t-ext"), bed_temp: n("#t-bed"),
      article_nr: val("#t-art"), name: val("#t-name"), density: n("#t-den"), diameter: +val("#t-dia"), note: val("#t-note"), extra: readExtra(m),
    };
    const r = await act(() => p ? api(`/api/filament/types/${p.id}`, { method: "PATCH", body }) : api("/api/filament/types", { method: "POST", body }), t("Saved"));
    if (r) { closeModal(); await ctx.reload(); typeDetail(r.id, ctx); }
  };
}

function makersModal(ctx) {
  const draw = () => {
    const m = openModal(`<h2>${t("Makers")}</h2>
      <p class="hint">${t("The empty spool weight is used when you weigh a spool of this maker.")}</p>
      ${cat.vendors.length ? `<div class="f-makers">${cat.vendors.map((v) => `<div class="f-maker" data-id="${v.id}">
        <input class="mk-name" value="${esc(v.name)}" maxlength="60" aria-label="${t("Name")}">
        <span class="f-unit"><input class="mk-empty" type="number" min="0" value="${v.empty_spool_g ?? ""}" placeholder="–" aria-label="${t("Empty spool weighs (g)")}"> g</span>
        <span class="hint">${v.filaments} ${t("types")}</span>
        <button class="btn sm ghost icon-only mk-del" title="${t("Delete")}" aria-label="${t("Delete")}">${icon("trash")}</button></div>`).join("")}</div>`
      : `<p>${t("No makers yet.")}</p>`}
      <div class="btn-row"><span class="spacer"></span><button class="btn primary" data-close>${t("Done")}</button></div>`);
    m.querySelector("[data-close]").onclick = () => { closeModal(); ctx.reload(); };
    m.querySelectorAll(".f-maker").forEach((row) => {
      const id = +row.dataset.id;
      const save = (body) => act(() => api(`/api/filament/vendors/${id}`, { method: "PATCH", body }), t("Saved")).then(loadCatalog);
      row.querySelector(".mk-name").onchange = (e) => e.target.value.trim() && save({ name: e.target.value.trim() });
      row.querySelector(".mk-empty").onchange = (e) => save({ empty_spool_g: e.target.value === "" ? null : +e.target.value });
      row.querySelector(".mk-del").onclick = async () => {
        await act(() => api(`/api/filament/vendors/${id}`, { method: "DELETE" }).then(() => true));
        await loadCatalog();
        draw();
      };
    });
  };
  draw();
}

// ---------------------------------------------------------------- places tab
export function drawPlaces(body, ctx) {
  const stock = ctx.spools.filter((s) => s.state !== "loaded");
  const inPrinters = ctx.spools.filter((s) => s.state === "loaded");
  const key = (x) => (x || "").toLowerCase();
  const cols = [...cat.places.map((p) => ({ ...p, named: p.id != null, list: stock.filter((s) => key(s.location) === key(p.name)) })),
    { name: "", list: stock.filter((s) => !s.location) }];
  const chip = (s) => `<button class="f-chip" draggable="true" data-spool="${s.id}" title="#${s.id}">${sw(s, "sm")}<span class="nm">${esc(spoolName(s))}</span><span class="g">#${s.id} · ${fmtG(s.remaining_g)}</span></button>`;
  const btn = (attr, val, ic, label) => `<button class="btn sm ghost icon-only" ${attr}="${esc(val)}" title="${label}" aria-label="${label}">${icon(ic)}</button>`;
  body.innerHTML = `<div class="toolbar"><span class="hint">${t("Drag a spool to move it.")}</span><span class="spacer"></span>
      <button class="btn" id="new-place">${icon("plus")}${t("New place")}</button></div>
    <div class="f-places">
      ${cols.filter((c) => c.name || c.list.length).map((c) => `<section class="f-place" data-place="${esc(c.name)}">
        <div class="f-place-head"><div class="f-place-name">${c.parent ? `<small>${esc(c.parent)}${PLACE_SEP}</small>` : ""}
          ${c.name ? `<a href="#/filament/spools" data-showplace="${esc(c.name)}"><strong>${esc(c.leaf || c.name)}</strong></a>` : `<strong>${t("No place")}</strong>`}</div>
          <span class="hint">${(c.total_grams ?? 0) || c.list.length ? fmtG(c.name ? c.total_grams : c.list.reduce((a, s) => a + s.remaining_g, 0)) : ""}</span>
          <span class="spacer"></span>${c.name ? `${c.depth < 2 ? btn("data-inside", c.name, "plus", t("New place inside")) : ""}
          ${btn("data-rename", c.name, "edit", t("Rename"))}${btn("data-delplace", c.name, "trash", t("Delete"))}` : ""}</div>
        <div class="f-drop">${c.list.map(chip).join("") || `<span class="hint">${c.total_spools ? t("{n} in the places inside", { n: c.total_spools }) : t("Empty")}</span>`}</div></section>`).join("")}
      ${inPrinters.length ? `<section class="f-place" data-printers="1"><div class="f-place-head"><strong>${t("In the printers")}</strong></div>
        <div class="f-drop">${inPrinters.map(chip).join("")}</div></section>` : ""}
    </div>`;
  if (!ctx.spools.length && !cat.places.length) {
    body.querySelector(".f-places").innerHTML = `<div class="panel">${emptyState({ art: "spool", title: t("Where do you keep your filament?"),
      text: t("Add your rooms, shelves and dry boxes, then drag the spools to where they are."),
      actions: `<button class="btn primary" id="first-place">${icon("plus")}${t("New place")}</button>` })}</div>`;
    $("#first-place").onclick = () => placeForm(null, ctx);
  }
  body.querySelectorAll("[data-spool]").forEach((b) => {
    b.onclick = () => ctx.spoolDetail(+b.dataset.spool);
    b.ondragstart = (e) => { e.dataTransfer.setData("text/plain", b.dataset.spool); e.dataTransfer.effectAllowed = "move"; };
  });
  body.querySelectorAll(".f-place[data-place]").forEach((col) => {
    col.ondragover = (e) => { e.preventDefault(); col.classList.add("over"); };
    col.ondragleave = () => col.classList.remove("over");
    col.ondrop = async (e) => {
      e.preventDefault();
      col.classList.remove("over");
      const id = +e.dataTransfer.getData("text/plain");
      const s = ctx.spools.find((x) => x.id === id);
      if (!s || (s.state !== "loaded" && key(s.location) === key(col.dataset.place))) return;
      const r = await act(() => api("/api/filament/spools/move", { method: "POST", body: { ids: [id], location: col.dataset.place } }));
      if (r) { toast(col.dataset.place ? t("Moved to {place}", { place: col.dataset.place }) : t("Moved"), "ok"); ctx.reload(); }
    };
  });
  $("#new-place").onclick = () => placeForm(null, ctx);
  body.querySelectorAll("[data-showplace]").forEach((a) => a.onclick = () => ctx.showPlace(a.dataset.showplace));
  body.querySelectorAll("[data-inside]").forEach((b) => b.onclick = () => placeForm(null, ctx, b.dataset.inside));
  body.querySelectorAll("[data-rename]").forEach((b) => b.onclick = () => placeForm(b.dataset.rename, ctx));
  body.querySelectorAll("[data-delplace]").forEach((b) => b.onclick = async () => {
    const name = b.dataset.delplace, p = cat.places.find((x) => x.name === name) || {};
    const inside = cat.places.some((x) => inPlace(x.name, name) && x.name !== name);
    const what = p.parent ? t("The spools there move to {place}.", { place: p.parent }) : t("The spools there stay, without a place.");
    if (!await confirmModal(t("Delete {name}?", { name: p.leaf || name }), (inside ? t("The places inside it go too.") + " " : "") + what, t("Delete"), true)) return;
    await act(() => api(`/api/filament/places?name=${encodeURIComponent(name)}`, { method: "DELETE" }));
    ctx.reload();
  });
}

// New place (optionally inside another), or rename / move one. Three levels at most, e.g. Garage › Shelf A › Top.
function placeForm(old, ctx, inside = "") {
  const cur = old ? cat.places.find((p) => p.name === old) || { name: old, leaf: old, parent: "" } : null;
  const parent = cur ? cur.parent : inside;
  // a place can go inside a place on the first two levels, never inside itself; a place with places inside stays where it is
  const hasKids = cur && cat.places.some((p) => p.name !== old && inPlace(p.name, old));
  const parents = cat.places.filter((p) => p.id != null && p.depth < 2 && !(old && inPlace(p.name, old)));
  const m = openModal(`<h2>${old ? t("Rename place") : t("New place")}</h2><form class="form" id="pf">
    <div class="field"><label for="pname">${t("Name")}</label><input id="pname" value="${esc(cur ? cur.leaf : "")}" maxlength="40" required placeholder="${t("e.g. Shelf A, Dry box 1")}"></div>
    ${parents.length && !hasKids ? `<div class="field"><label for="pparent">${t("Inside")} <span class="hint">(${t("optional")})</span></label>
      <select id="pparent"><option value="">${t("Nothing, it's a room or a place of its own")}</option>${parents.map((p) => `<option value="${esc(p.name)}" ${p.name === parent ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>
      <span class="hint">${t("E.g. a shelf in the garage, or a box on a shelf.")}</span></div>` : ""}
    <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary">${t("Save")}</button></div></form>`);
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#pname").focus();
  m.querySelector("#pf").onsubmit = async (e) => {
    e.preventDefault();
    const name = m.querySelector("#pname").value.trim().replace(/\s*[›>]\s*/g, " ");
    const sel = m.querySelector("#pparent");
    const up = sel ? sel.value : parent;
    const r = await act(() => old ? api("/api/filament/places/rename", { method: "PUT", body: { old, new: name, parent: up || "" } })
      : api("/api/filament/places", { method: "POST", body: { name, parent: up } }), t("Saved"));
    if (r) { closeModal(); ctx.reload(); }
  };
}

// ---------------------------------------------------------------- settings: own fields, connections, import/export
export function settingsExtras(el, ctx) {
  const nf = cat.fields.length;
  el.innerHTML = `<div class="panel f-todo">
    <div class="frow"><div class="main"><div class="title">${t("Own fields")}</div><div class="meta">${nf ? cat.fields.map((f) => esc(f.name)).join(", ") : t("Add your own information to spools, e.g. dry box or shop.")}</div></div>
      <button class="btn sm" id="x-fields">${nf ? t("Change") : t("Add")}</button></div>
    <div class="frow"><div class="main"><div class="title">${t("Klipper, OctoPrint and Home Assistant")}</div><div class="meta">${t("Use your spools in Mainsail, Fluidd, OctoPrint and Home Assistant, as a Spoolman server.")}</div></div>
      <button class="btn sm" id="x-connect">${t("Connect")}</button></div>
    <div class="frow"><div class="main"><div class="title">${t("Move from Spoolman")}</div><div class="meta">${t("Bring over makers, filament types and spools.")}</div></div>
      <button class="btn sm" id="x-import">${t("Import")}</button></div>
    <div class="frow"><div class="main"><div class="title">${t("Download your spools")}</div><div class="meta">${t("For a spreadsheet or a backup.")}</div></div>
      <a class="btn sm" href="/api/filament/export.csv" download>CSV</a><a class="btn sm" href="/api/filament/export.json" download>JSON</a></div>
  </div>`;
  $("#x-fields").onclick = () => fieldsModal(ctx);
  $("#x-connect").onclick = () => connectModal();
  $("#x-import").onclick = () => importModal(ctx);
}

const KINDS = () => [["text", t("Text")], ["number", t("A number")], ["yesno", t("Yes/no")], ["choice", t("Choice")], ["date", t("Date")]];

function fieldsModal(ctx) {
  let rows = cat.fields.map((f) => ({ ...f }));
  const m = openModal(`<h2>${t("Own fields")}</h2><p class="hint">${t("Shown under More settings when you add or edit.")}</p>
    <div id="frows"></div><button class="btn sm ghost" id="fadd">${icon("plus")}${t("Add field")}</button>
    <div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${t("Cancel")}</button><button class="btn primary" id="fsave">${t("Save")}</button></div>`, { wide: true });
  const box = m.querySelector("#frows");
  const draw = () => {
    box.innerHTML = rows.map((f, i) => `<div class="f-field" data-i="${i}">
      <input class="ff-name" value="${esc(f.name)}" maxlength="40" placeholder="${t("Name")}" aria-label="${t("Name")}">
      <select class="ff-kind" aria-label="${t("Kind")}">${KINDS().map(([k, l]) => `<option value="${k}" ${f.kind === k ? "selected" : ""}>${l}</option>`).join("")}</select>
      <select class="ff-entity" aria-label="${t("Used on")}"><option value="spool" ${f.entity !== "filament" ? "selected" : ""}>${t("Spools")}</option><option value="filament" ${f.entity === "filament" ? "selected" : ""}>${t("Filament types")}</option></select>
      <input class="ff-extra" value="${esc(f.kind === "choice" ? (f.choices || []).join(", ") : f.unit || "")}" maxlength="300"
        placeholder="${f.kind === "choice" ? t("Options, comma between") : t("Unit")}" aria-label="${f.kind === "choice" ? t("Options") : t("Unit")}" ${["text", "yesno", "date"].includes(f.kind) ? "hidden" : ""}>
      <button class="btn sm ghost icon-only ff-del" title="${t("Delete")}" aria-label="${t("Delete")}">${icon("trash")}</button></div>`).join("") || `<p class="hint">${t("No fields yet.")}</p>`;
    box.querySelectorAll(".f-field").forEach((row) => {
      const f = rows[+row.dataset.i];
      row.querySelector(".ff-name").oninput = (e) => { f.name = e.target.value; };
      row.querySelector(".ff-kind").onchange = (e) => { f.kind = e.target.value; draw(); };
      row.querySelector(".ff-entity").onchange = (e) => { f.entity = e.target.value; };
      row.querySelector(".ff-extra").oninput = (e) => {
        if (f.kind === "choice") f.choices = e.target.value.split(",").map((x) => x.trim()).filter(Boolean); else f.unit = e.target.value;
      };
      row.querySelector(".ff-del").onclick = () => { rows.splice(+row.dataset.i, 1); draw(); };
    });
  };
  draw();
  m.querySelector("#fadd").onclick = () => { rows.push({ name: "", kind: "text", entity: "spool", unit: "", choices: [] }); draw(); box.querySelector(".f-field:last-child .ff-name")?.focus(); };
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#fsave").onclick = async () => {
    const r = await act(() => api("/api/filament/fields", { method: "PUT", body: { fields: rows.filter((f) => f.name.trim()) } }), t("Saved"));
    if (r) { closeModal(); ctx.reload(); }
  };
}

function connectModal() {
  const m = openModal(`<h2>${t("Klipper, OctoPrint and Home Assistant")}</h2>
    <p>${t("They talk to this app as if it was Spoolman. Klipper then reports the filament it uses as it prints.")}</p>
    <div id="cbody"><div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${t("Cancel")}</button><button class="btn primary" id="mk">${t("Make address")}</button></div></div>`, { wide: true });
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#mk").onclick = async () => {
    const r = await act(() => api("/api/filament/connect", { method: "POST" }));
    if (!r) return;
    const url = `${location.origin}${r.path}`;
    m.querySelector("#cbody").innerHTML = `<div class="field"><label>${t("Address")}</label><code class="copy f-code">${esc(url)}</code></div>
      <h3>Klipper (Mainsail, Fluidd)</h3><p class="hint">${t("Add to moonraker.conf and restart Moonraker:")}</p>
      <pre class="f-code">[spoolman]\nserver: ${esc(url)}\nsync_rate: 5</pre>
      <p class="hint">${t("When you put a spool in a Klipper printer here, Klipper is told which spool it is.")}</p>
      <h3>OctoPrint, Home Assistant</h3><p class="hint">${t("Install their Spoolman plugin and use the address above.")}</p>
      <div class="alert warn">${icon("alert")}<span>${t("The address works like a password. It is only shown now; you can remove it under Settings → API.")}</span></div>
      <div class="btn-row"><span class="spacer"></span><button class="btn" id="cp">${t("Copy address")}</button><button class="btn primary" data-close>${t("Done")}</button></div>`;
    m.querySelector("[data-close]").onclick = closeModal;
    m.querySelector("#cp").onclick = () => navigator.clipboard?.writeText(url).then(() => toast(t("Copied"), "ok"));
  };
}

function importModal(ctx) {
  const m = openModal(`<h2>${t("Move from Spoolman")}</h2><form class="form" id="if">
    <div class="field"><label for="iurl">${t("Spoolman address")}</label><input id="iurl" required maxlength="300" placeholder="http://192.168.1.20:7912"></div>
    <p class="hint">${t("Spools that are already here are skipped, so you can run it again.")}</p>
    <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary" id="go">${t("Import")}</button></div></form>`);
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#if").onsubmit = async (e) => {
    e.preventDefault();
    m.querySelector("#go").disabled = true;
    const r = await act(() => api("/api/filament/import/spoolman", { method: "POST", body: { url: m.querySelector("#iurl").value.trim() } }));
    m.querySelector("#go").disabled = false;
    if (r) {
      closeModal();
      toast(t("{n} spools and {f} filament types brought over", { n: r.spools, f: r.filaments }), "ok");
      ctx.reload();
    }
  };
}
