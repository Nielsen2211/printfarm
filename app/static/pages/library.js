// File library page (#/library): upload, find and organise print files, send them to the queue.
// Search is done on the server (forgiving: typos, any word order, -word to leave out); filters come from
// /api/library/facets; results are paged ("Show more").
import "../lang/da/queue.js";
import "../lang/da/library.js";
import { registerPage } from "../router.js";
import { lang, t, LOCALE } from "../i18n.js";
import { $, act, api, confirmModal, deferWhileTouching, emptyState, esc, fmtDur, icon, pageHead, toast } from "../ui.js";
import { facts, fmtAt, fmtGrams, live, openModal, swatches } from "../queue-common.js";
import { addDialog, printNowDialog } from "./queue.js";
import { hasLayers, layersDialog, modelFacts, sliceable, sliceDialog, slicerOn } from "../slicer.js";

const PAGE = 60;
const PRINT_EXT = /\.(gcode|3mf|gco|g|bgcode)$/i;
const MODEL_EXT = /\.(stl|step|stp|obj|amf|ply|f3d|blend|scad|skp|fbx|3ds)$/i;
const SLICE_EXT = /\.(stl|step|stp|obj)$/i;          // kept as models when slicing is on
const ACCEPT = ".gcode,.3mf,.gco,.g,.bgcode";
const accept = () => slicerOn() ? ACCEPT + ",.stl,.obj,.step,.stp" : ACCEPT;
const SORTS = [
  ["relevance", "Best match"], ["recent", "Last used"], ["newest", "Newest first"], ["oldest", "Oldest first"],
  ["name", "Name A–Z"], ["name_desc", "Name Z–A"], ["time", "Shortest print"], ["time_desc", "Longest print"],
  ["filament", "Least filament"], ["filament_desc", "Most filament"], ["size_desc", "Largest file"], ["most_printed", "Most printed"],
];
const TIMES = [["short", "Under 1 h"], ["medium", "1–4 h"], ["long", "4–12 h"], ["xlong", "Over 12 h"]];

const blank = () => ({ q: "", folder: null, tags: [], types: [], color: "", model: "", ext: "", time: "", printed: "", sliced: null });
const view = { ...blank(), sort: "", shown: PAGE, layout: localStorage.getItem("pf.lib.layout") || "grid", side: false };
const sel = { on: false, ids: new Set() };
let facetsCache = null;

const params = (withPaging = true) => {
  const qs = new URLSearchParams();
  if (view.q) qs.set("q", view.q);
  if (view.folder != null) qs.set("folder", view.folder);
  view.tags.forEach((x) => qs.append("tag", x));
  view.types.forEach((x) => qs.append("type", x));
  for (const k of ["color", "model", "ext", "time", "printed"]) if (view[k]) qs.set(k, view[k]);
  if (view.sliced != null) qs.set("sliced", view.sliced);
  if (withPaging) { if (view.sort) qs.set("sort", view.sort); qs.set("limit", view.shown); }
  return qs;
};
const filtered = () => Object.entries(blank()).some(([k, v]) => k !== "q" && JSON.stringify(view[k]) !== JSON.stringify(v));

registerPage({
  id: "library", title: "Library", icon: "box", order: 22, module: "queue",
  match: /^library$/,
  render(main) {
    main.innerHTML = pageHead(t("Library"), t("Your print files."),
      `<a class="btn" href="#/models">${icon("search")}${t("Find models")}</a>
       <label class="btn primary" for="lib-file">${icon("upload")}${t("Upload files")}</label>`) + `
      <input type="file" id="lib-file" multiple accept="${accept()}" hidden>
      <div id="lib-up"></div>
      <div id="lib-root"><div class="empty"><span class="spinner"></span></div></div>`;
    let token = 0;
    const load = deferWhileTouching(async () => {
      const my = ++token;
      let res, fc;
      try {
        [res, fc] = await Promise.all([api(`/api/library/search?${params()}`), api("/api/library/facets")]);
      } catch (e) { return toast(e.message, "err"); }
      if (my !== token || !$("#lib-root")) return;
      facetsCache = fc;
      if (!fc.total) { drawEmpty(); return; }
      if (!$("#lib-results")) drawFrame(load);
      drawSide(fc, load);
      drawResults(res, load);
    });
    $("#lib-file").onchange = (e) => { uploadFiles([...e.target.files], load); e.target.value = ""; };
    const offDrop = pageDrop((files) => uploadFiles(files, load));
    const onKey = (e) => {
      if (e.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) && $("#lib-q")) {
        e.preventDefault(); $("#lib-q").focus();
      }
    };
    document.addEventListener("keydown", onKey);
    load();
    const offLive = live(load, { printersEvery: 60000 });
    return () => { offDrop(); offLive(); document.removeEventListener("keydown", onKey); };
  },
});

function drawEmpty() {
  $("#lib-root").innerHTML = `<label class="drop q-bigdrop" for="lib-file">${icon("upload", "lg")}<strong>${t("Drag your print files here")}</strong>
    <span class="hint">${slicerOn() ? t("or click to choose. .gcode, .3mf, or 3D models (.stl, .obj, .step) to slice here.") : t("or click to choose. Sliced .gcode, .bgcode or .3mf.")}</span></label>
    <p class="lib-find">${t("No file yet?")} <a href="#/models">${t("Find a model online")}</a></p>`;
}

// ---------------------------------------------------------------- frame: side panel + toolbar
function drawFrame(load) {
  $("#lib-root").innerHTML = `<div class="lib ${view.side ? "side-open" : ""}">
    <aside class="lib-side card" id="lib-side" aria-label="${t("Folders and filters")}"></aside>
    <section class="lib-main">
      <div class="lib-bar">
        <label class="lib-search">${icon("search")}<input id="lib-q" type="search" autocomplete="off" spellcheck="false"
          placeholder="${t("Search name, note, tag, folder or filament…")}" value="${esc(view.q)}"><kbd>/</kbd></label>
        <button class="btn lib-filter-btn" id="lib-side-btn">${icon("filter")}${t("Filters")}<span class="lib-n" id="lib-nf"></span></button>
        <label class="lib-sort">${icon("sort")}<select id="lib-sort" aria-label="${t("Sort")}"></select></label>
        <span class="segmented" id="lib-layout">
          <button data-v="grid" aria-pressed="${view.layout === "grid"}" title="${t("Pictures")}" aria-label="${t("Pictures")}">${icon("grid")}</button>
          <button data-v="rows" aria-pressed="${view.layout === "rows"}" title="${t("List")}" aria-label="${t("List")}">${icon("rows")}</button></span>
        <button class="btn" id="lib-select" aria-pressed="${sel.on}">${icon("check")}${t("Select")}</button>
      </div>
      <div class="lib-active" id="lib-active"></div>
      <div class="lib-bulk card" id="lib-bulk" hidden></div>
      <div id="lib-results"></div>
    </section></div>`;
  let timer;
  $("#lib-q").oninput = (e) => {
    clearTimeout(timer);
    timer = setTimeout(() => { view.q = e.target.value.trim(); view.shown = PAGE; load(); }, 180);
  };
  $("#lib-q").onkeydown = (e) => { if (e.key === "Escape" && e.target.value) { e.stopPropagation(); e.target.value = ""; view.q = ""; load(); } };
  $("#lib-sort").onchange = (e) => { view.sort = e.target.value; load(); };
  $("#lib-layout").querySelectorAll("button").forEach((b) => b.onclick = () => {
    view.layout = b.dataset.v; localStorage.setItem("pf.lib.layout", view.layout);
    $("#lib-layout").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b));
    load();
  });
  $("#lib-side-btn").onclick = () => { view.side = !view.side; $(".lib").classList.toggle("side-open", view.side); };
  $("#lib-select").onclick = () => { sel.on = !sel.on; if (!sel.on) sel.ids.clear(); $("#lib-select").setAttribute("aria-pressed", sel.on); load(); };
}

function folderRows(fc) {
  // Top folders always; subfolders of the open folder (and its parents) too.
  const open = view.folder || "";
  return fc.folders.filter((f) => {
    const parent = f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")) : "";
    return !parent || open === parent || open.startsWith(parent + "/");
  }).map((f) => {
    const depth = f.path.split("/").length - 1;
    const label = f.path.split("/").pop();
    const hasKids = fc.folders.some((x) => x.path.startsWith(f.path + "/"));
    return `<button class="lib-folder" data-f="${esc(f.path)}" aria-pressed="${view.folder === f.path}" style="--d:${depth}">
      ${icon("folder")}<span>${esc(label)}</span>${hasKids ? `<i class="lib-more">${view.folder === f.path || open.startsWith(f.path + "/") ? "▾" : "▸"}</i>` : ""}<span class="n">${f.count}</span></button>`;
  }).join("");
}

function drawSide(fc, load) {
  const chip = (group, value, label, on, n = null) =>
    `<button class="chip" data-g="${group}" data-v="${esc(value)}" aria-pressed="${on}">${esc(label)}${n != null ? ` <span class="n">${n}</span>` : ""}</button>`;
  const group = (title, body) => body ? `<div class="lib-group"><h4>${title}</h4><div class="lib-chips">${body}</div></div>` : "";
  const many = (arr) => arr.length > 1;
  const tagsHtml = fc.tags.map((x) => chip("tag", x.value, x.value, view.tags.some((y) => y.toLowerCase() === x.value.toLowerCase()), x.count)).join("");
  $("#lib-side").innerHTML = `
    <div class="lib-sheet-head"><strong>${t("Folders and filters")}</strong>
      <button class="btn primary sm" id="lib-side-close">${t("Show files")}</button></div>
    <div class="lib-group"><h4>${t("Folders")}</h4><div class="lib-folders">
      <button class="lib-folder" data-all="1" aria-pressed="${view.folder == null}">${icon("box")}<span>${t("All files")}</span><span class="n">${fc.total}</span></button>
      ${folderRows(fc)}
      ${fc.folders.length && fc.no_folder ? `<button class="lib-folder" data-f="" aria-pressed="${view.folder === ""}">${icon("folder")}<span>${t("Not in a folder")}</span><span class="n">${fc.no_folder}</span></button>` : ""}
    </div>${view.folder ? `<button class="btn ghost sm" id="lib-ren">${icon("edit")}${t("Rename folder")}</button>` : ""}
    ${!fc.folders.length ? `<p class="hint">${t("Put files in folders from the file window or with Select. A / makes a subfolder, e.g. Customers/Ole.")}</p>` : ""}</div>
    ${group(t("Tags"), tagsHtml)}
    ${group(t("Filament"), fc.types.map((x) => chip("type", x.value, x.value, view.types.includes(x.value), x.count)).join(""))}
    ${group(t("Colour"), many(fc.colors) ? fc.colors.map((x) => `<button class="lib-color" data-g="color" data-v="${esc(x.value)}" aria-pressed="${view.color === x.value}" title="${esc(x.value)} · ${x.count}" style="--c:${esc(x.value)}"></button>`).join("") : "")}
    ${group(t("Print time"), TIMES.map(([v, l]) => chip("time", v, t(l), view.time === v)).join(""))}
    ${many(fc.models) ? `<div class="lib-group"><h4>${t("Sliced for")}</h4><div class="field"><select id="lib-model"><option value="">${t("Any printer")}</option>
      ${fc.models.map((m) => `<option value="${esc(m.value)}" ${view.model === m.value ? "selected" : ""}>${esc(m.value)} (${m.count})</option>`).join("")}</select></div></div>` : ""}
    ${group(t("File type"), many(fc.exts) ? fc.exts.map((x) => chip("ext", x.value, x.value, view.ext === x.value)).join("") : "")}
    ${group(t("Other"), [fc.never_printed && fc.never_printed < fc.total ? chip("printed", "never", t("Never printed"), view.printed === "never") : "",
      fc.not_sliced ? chip("sliced", "false", t("Not sliced"), view.sliced === false) : ""].join(""))}`;
  const side = $("#lib-side");
  side.querySelectorAll(".lib-folder").forEach((b) => b.onclick = () => {
    view.folder = b.dataset.all ? null : b.dataset.f; view.shown = PAGE; load();
  });
  side.querySelectorAll("[data-g]").forEach((b) => b.onclick = () => {
    const { g, v } = b.dataset;
    if (g === "tag") view.tags = view.tags.some((x) => x.toLowerCase() === v.toLowerCase()) ? view.tags.filter((x) => x.toLowerCase() !== v.toLowerCase()) : [...view.tags, v];
    else if (g === "type") view.types = view.types.includes(v) ? view.types.filter((x) => x !== v) : [...view.types, v];
    else if (g === "sliced") view.sliced = view.sliced === false ? null : false;
    else view[g] = view[g] === v ? "" : v;
    view.shown = PAGE; load();
  });
  $("#lib-side-close").onclick = () => { view.side = false; $(".lib").classList.remove("side-open"); };
  const m = $("#lib-model");
  if (m) m.onchange = () => { view.model = m.value; view.shown = PAGE; load(); };
  $("#lib-ren")?.addEventListener("click", () => renameFolderDialog(view.folder, load));
}

// ---------------------------------------------------------------- results
function activeChips(load) {
  const out = [];
  const add = (label, clear) => out.push([label, clear]);
  if (view.folder != null) add(`${icon("folder")}${esc(view.folder || t("Not in a folder"))}`, () => { view.folder = null; });
  view.tags.forEach((x) => add(`${icon("tag")}${esc(x)}`, () => { view.tags = view.tags.filter((y) => y !== x); }));
  view.types.forEach((x) => add(esc(x), () => { view.types = view.types.filter((y) => y !== x); }));
  if (view.color) add(`<i class="lib-dot" style="background:${esc(view.color)}"></i>${t("Colour")}`, () => { view.color = ""; });
  if (view.time) add(esc(t(TIMES.find((x) => x[0] === view.time)[1])), () => { view.time = ""; });
  if (view.model) add(esc(view.model), () => { view.model = ""; });
  if (view.ext) add(esc(view.ext), () => { view.ext = ""; });
  if (view.printed) add(t("Never printed"), () => { view.printed = ""; });
  if (view.sliced === false) add(t("Not sliced"), () => { view.sliced = null; });
  $("#lib-nf").textContent = out.length || "";
  $("#lib-active").innerHTML = out.length ? out.map(([l], i) => `<button class="chip lib-on" data-i="${i}">${l}${icon("x")}</button>`).join("")
    + `<button class="btn ghost sm" id="lib-clear">${t("Clear filters")}</button>` : "";
  $("#lib-active").querySelectorAll(".lib-on").forEach((b) => b.onclick = () => { out[+b.dataset.i][1](); view.shown = PAGE; load(); });
  $("#lib-clear")?.addEventListener("click", () => { Object.assign(view, blank(), { q: view.q, shown: PAGE }); load(); });
}

function drawResults(res, load) {
  activeChips(load);
  const s = $("#lib-sort");
  s.innerHTML = SORTS.filter(([v]) => v !== "relevance" || view.q).map(([v, l]) => `<option value="${v}" ${res.sort === v ? "selected" : ""}>${t(l)}</option>`).join("");
  const box = $("#lib-results");
  if (!res.items.length) {
    box.innerHTML = `<div class="panel">${emptyState({ art: "search", title: t("No files match"),
      text: view.q ? t("Try fewer or shorter words. Small typos are fine.") : t("No file has all the chosen filters."),
      actions: `<button class="btn" id="lib-reset">${t("Show all files")}</button>` })}</div>`;
    $("#lib-reset").onclick = () => { Object.assign(view, blank(), { shown: PAGE }); $("#lib-q").value = ""; load(); };
    drawBulk(res, load);
    return;
  }
  const count = `<div class="lib-count">${res.total === 1 ? t("1 file") : t("{n} files", { n: res.total.toLocaleString(LOCALE) })}${
    view.q ? ` · ${t("best match first")}` : ""}</div>`;
  const body = view.layout === "rows" ? rowsHtml(res.items) : `<div class="q-lib-grid ${sel.on ? "selecting" : ""}">${res.items.map(card).join("")}</div>`;
  const more = res.total > res.items.length ? `<div class="btn-row center lib-morebox"><button class="btn" id="lib-more">${t("Show more")} <span class="hint">${t("{a} of {b}", { a: res.items.length, b: res.total })}</span></button></div>` : "";
  box.innerHTML = count + body + more;
  $("#lib-more")?.addEventListener("click", () => { view.shown += PAGE; load(); });
  box.querySelectorAll("[data-id]").forEach((c) => {
    const id = +c.dataset.id;
    c.onclick = (e) => {
      if (sel.on || e.target.closest(".lib-tick")) {
        e.preventDefault();
        if (!sel.on) { sel.on = true; $("#lib-select").setAttribute("aria-pressed", true); }
        sel.ids.has(id) ? sel.ids.delete(id) : sel.ids.add(id);
        c.classList.toggle("picked", sel.ids.has(id));
        c.querySelector(".lib-tick input") && (c.querySelector(".lib-tick input").checked = sel.ids.has(id));
        drawBulk(res, load);
        return;
      }
      fileDialog(id, load);
    };
    c.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); c.click(); } };
  });
  drawBulk(res, load);
}

const tick = (f) => `<span class="lib-tick" title="${t("Select")}"><input type="checkbox" tabindex="-1" ${sel.ids.has(f.id) ? "checked" : ""} aria-label="${t("Select")}"></span>`;

function chipsOf(f, max = 3) {
  const out = [];
  if (!f.sliced) out.push(SLICE_EXT.test(f.filename || "") ? `<span class="tag">${t("3D model")}</span>` : `<span class="badge st-paused">${t("Not sliced")}</span>`);
  if (f.plates.length > 1) out.push(`<span class="tag">${f.plates.length} ${t("plates")}</span>`);
  if (view.folder == null && f.folder) out.push(`<span class="tag lib-ftag">${icon("folder")}${esc(f.folder.split("/").pop())}</span>`);
  f.tags.slice(0, max).forEach((x) => out.push(`<span class="tag lib-ttag">#${esc(x)}</span>`));
  if (f.tags.length > max) out.push(`<span class="tag">+${f.tags.length - max}</span>`);
  if (f.printer_model) out.push(`<span class="tag">${esc(f.printer_model)}</span>`);
  if (f.print_count) out.push(`<span class="tag">${t("printed")} ${f.print_count}×</span>`);
  return out.join("");
}

function card(f) {
  return `<div class="q-lib-card ${sel.ids.has(f.id) ? "picked" : ""}" data-id="${f.id}" role="button" tabindex="0">
    ${tick(f)}
    <div class="pic">${f.thumbnail_url ? `<img src="${esc(f.thumbnail_url)}" alt="" loading="lazy">` : icon("box", "lg")}</div>
    <div class="body"><strong title="${esc(f.name)}">${esc(f.name)}</strong>
      <div class="q-meta">${[...facts(f), ...modelFacts(f)].join("")}</div><div class="q-tags">${chipsOf(f)}</div></div></div>`;
}

function rowsHtml(items) {
  return `<div class="panel"><div class="table-wrap"><table class="lib-table">
    <thead><tr><th class="c-tick"></th><th>${t("Name")}</th><th>${t("Print time")}</th><th>${t("Filament")}</th><th>${t("Printed")}</th><th>${t("Added")}</th></tr></thead>
    <tbody>${items.map((f) => `<tr class="link ${sel.ids.has(f.id) ? "picked" : ""}" data-id="${f.id}" tabindex="0">
      <td class="c-tick">${tick(f)}</td>
      <td><div class="lib-namecell"><div class="lib-mini">${f.thumbnail_url ? `<img src="${esc(f.thumbnail_url)}" alt="" loading="lazy">` : icon("box")}</div>
        <div><strong>${esc(f.name)}</strong><div class="q-tags">${chipsOf(f, 4)}</div></div></div></td>
      <td>${f.est_time_s ? fmtDur(f.est_time_s) : "–"}</td>
      <td>${swatches(f.colors)}${esc(f.filament_types.join(" + "))}${f.filament_g ? ` · ${fmtGrams(f.filament_g)}` : ""}</td>
      <td>${f.print_count ? `${f.print_count}×` : "–"}</td>
      <td class="hint">${new Date(f.created_at * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" })}</td></tr>`).join("")}</tbody></table></div></div>`;
}

// ---------------------------------------------------------------- select many
function drawBulk(res, load) {
  const bar = $("#lib-bulk");
  if (!bar) return;
  bar.hidden = !sel.on;
  if (!sel.on) return;
  const n = sel.ids.size;
  bar.innerHTML = `<strong>${n ? t("{n} selected", { n }) : t("Click files to select them")}</strong>
    <button class="btn ghost sm" id="b-all">${t("Select all {n}", { n: res.total })}</button>
    ${n ? `<button class="btn ghost sm" id="b-none">${t("Clear")}</button>` : ""}
    <span class="spacer"></span>
    <button class="btn sm" id="b-move" ${n ? "" : "disabled"}>${icon("folder")}${t("Move to folder")}</button>
    <button class="btn sm" id="b-tag" ${n ? "" : "disabled"}>${icon("tag")}${t("Tags")}</button>
    <button class="btn sm danger-ghost" id="b-del" ${n ? "" : "disabled"}>${icon("trash")}${t("Delete")}</button>
    <button class="btn sm primary" id="b-done">${t("Done")}</button>`;
  $("#b-all").onclick = async () => {
    const r = await act(() => api(`/api/library/ids?${params(false)}`));
    if (r) { r.ids.forEach((id) => sel.ids.add(id)); load(); }
  };
  $("#b-none")?.addEventListener("click", () => { sel.ids.clear(); load(); });
  $("#b-done").onclick = () => { sel.on = false; sel.ids.clear(); $("#lib-select").setAttribute("aria-pressed", false); load(); };
  $("#b-move").onclick = () => moveDialog([...sel.ids], load);
  $("#b-tag").onclick = () => tagDialog([...sel.ids], load);
  $("#b-del").onclick = () => bulkDelete([...sel.ids], load);
}

const folderList = () => (facetsCache?.folders || []).map((f) => `<option value="${esc(f.path)}">`).join("");
const tagList = () => (facetsCache?.tags || []).map((x) => `<option value="${esc(x.value)}">`).join("");
const splitTags = (s) => s.split(",").map((x) => x.trim()).filter(Boolean);

async function bulk(body, okMsg, load) {
  const r = await act(() => api("/api/library/bulk", { method: "POST", body }));
  if (!r) return false;
  if (r.skipped.length) toast(t("{n} file(s) were skipped: {names}", { n: r.skipped.length, names: r.skipped.map((x) => `${x.name} (${x.reason})`).join(", ") }), "err");
  else toast(okMsg(r.done), "ok");
  load();
  return true;
}

function moveDialog(ids, load) {
  const { el, close } = openModal(`<h2>${t("Move {n} file(s)", { n: ids.length })}</h2>
    <form class="form" id="mv"><div class="field"><label for="mv-f">${t("Folder")}</label>
      <input id="mv-f" list="mv-list" maxlength="200" value="${esc(view.folder || "")}" placeholder="${t("E.g. Hooks or Customers/Ole")}" autofocus>
      <datalist id="mv-list">${folderList()}</datalist>
      <span class="hint">${t("Write a new name to make a folder. A / makes a subfolder. Leave it empty to take the files out of their folder.")}</span></div>
      <div class="btn-row end"><button class="btn primary" type="submit">${icon("folder")}${t("Move")}</button></div></form>`);
  el.querySelector("#mv").onsubmit = async (e) => {
    e.preventDefault();
    const folder = el.querySelector("#mv-f").value.trim();
    if (await bulk({ ids, action: "move", folder }, (n) => folder ? t("{n} file(s) moved to {folder}", { n, folder }) : t("{n} file(s) taken out of their folder", { n }), load)) close();
  };
}

function tagDialog(ids, load) {
  const { el, close } = openModal(`<h2>${t("Tags on {n} file(s)", { n: ids.length })}</h2>
    <form class="form" id="tg"><div class="field"><label for="tg-t">${t("Tags")}</label>
      <input id="tg-t" list="tg-list" maxlength="400" placeholder="${t("E.g. gift, Christmas, order 12")}" autofocus>
      <datalist id="tg-list">${tagList()}</datalist>
      <span class="hint">${t("Separate tags with a comma. Tags are searchable and can be picked in the filters.")}</span></div>
      <div class="btn-row end"><button class="btn" type="button" id="tg-rm">${t("Remove these tags")}</button>
        <button class="btn primary" type="submit">${icon("tag")}${t("Add tags")}</button></div></form>`);
  const tags = () => splitTags(el.querySelector("#tg-t").value);
  el.querySelector("#tg").onsubmit = async (e) => {
    e.preventDefault();
    if (!tags().length) return toast(t("Write at least one tag"), "err");
    if (await bulk({ ids, action: "add_tags", tags: tags() }, (n) => t("Tags added to {n} file(s)", { n }), load)) close();
  };
  el.querySelector("#tg-rm").onclick = async () => {
    if (!tags().length) return toast(t("Write at least one tag"), "err");
    if (await bulk({ ids, action: "remove_tags", tags: tags() }, (n) => t("Tags removed from {n} file(s)", { n }), load)) close();
  };
}

async function bulkDelete(ids, load) {
  if (!(await confirmModal(t("Delete {n} file(s)?", { n: ids.length }),
    t("The files are deleted from the library. Files that are in the queue or printing are skipped."), t("Delete"), true))) return;
  if (await bulk({ ids, action: "delete" }, (n) => t("{n} file(s) deleted", { n }), load)) sel.ids.clear();
}

function renameFolderDialog(path, load) {
  const { el, close } = openModal(`<h2>${t("Rename folder")}</h2>
    <form class="form" id="rf"><div class="field"><label for="rf-n">${t("New name")}</label>
      <input id="rf-n" maxlength="200" value="${esc(path)}" list="rf-list" autofocus><datalist id="rf-list">${folderList()}</datalist>
      <span class="hint">${t("Subfolders move along. A / moves the folder into another one, e.g. Customers/Ole.")}</span></div>
      <div class="btn-row end"><button class="btn primary" type="submit">${t("Save")}</button></div></form>`);
  el.querySelector("#rf").onsubmit = async (e) => {
    e.preventDefault();
    const now = el.querySelector("#rf-n").value.trim();
    if (!now) return toast(t("Write a name"), "err");
    const r = await act(() => api("/api/library/folders/rename", { method: "POST", body: { old: path, new: now } }), t("Folder renamed"));
    if (r) { view.folder = now.split("/").map((x) => x.trim()).filter(Boolean).join("/"); close(); load(); }
  };
}

// ---------------------------------------------------------------- upload
function pageDrop(onFiles) {
  let depth = 0;
  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  const enter = (e) => { if (!hasFiles(e)) return; depth++; document.body.classList.add("q-dragging"); };
  const leave = () => { if (--depth <= 0) { depth = 0; document.body.classList.remove("q-dragging"); } };
  const over = (e) => { if (hasFiles(e)) e.preventDefault(); };
  const drop = (e) => {
    depth = 0; document.body.classList.remove("q-dragging");
    if (!hasFiles(e)) return;
    e.preventDefault();
    onFiles([...e.dataTransfer.files]);
  };
  window.addEventListener("dragenter", enter); window.addEventListener("dragleave", leave);
  window.addEventListener("dragover", over); window.addEventListener("drop", drop);
  return () => {
    window.removeEventListener("dragenter", enter); window.removeEventListener("dragleave", leave);
    window.removeEventListener("dragover", over); window.removeEventListener("drop", drop);
    document.body.classList.remove("q-dragging");
  };
}

function warnSkipped(models, other) {
  const box = $("#lib-up");
  if (!models.length && !other.length) return;
  const list = (fs) => fs.slice(0, 5).map((f) => `<b>${esc(f.name)}</b>`).join(", ") + (fs.length > 5 ? ` +${fs.length - 5}` : "");
  box.insertAdjacentHTML("beforeend", `<div class="alert warn lib-warn">${icon("alert")}<div>
    ${models.length ? `<p>${t("{files} is a 3D model, not a print file. Open it in Bambu Studio, OrcaSlicer or PrusaSlicer, slice it, and upload the .gcode or .3mf file it makes.", { files: list(models) })}</p>` : ""}
    ${other.length ? `<p>${t("{files} was skipped. The library takes .gcode, .bgcode and .3mf.", { files: list(other) })}</p>` : ""}</div>
    <button class="btn ghost icon-only sm" aria-label="${t("Close")}">${icon("x")}</button></div>`);
  const el = box.lastElementChild;
  el.querySelector("button").onclick = () => el.remove();
}

function uploadFiles(all, done) {
  const ok = (f) => PRINT_EXT.test(f.name) || (slicerOn() && SLICE_EXT.test(f.name));
  const files = all.filter(ok);
  warnSkipped(all.filter((f) => !ok(f) && MODEL_EXT.test(f.name)), all.filter((f) => !ok(f) && !MODEL_EXT.test(f.name)));
  if (!files.length) return;
  const box = $("#lib-up");
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  if (view.folder) fd.append("folder", view.folder);
  const prog = document.createElement("div");
  prog.className = "card q-upload";
  prog.innerHTML = `<span>${t("Uploading {n} file(s)…", { n: files.length })}</span><div class="bar"><i style="width:0%"></i></div><span class="up-pct">0%</span>`;
  box.prepend(prog);
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/library/files");
  xhr.setRequestHeader("X-Lang", lang);
  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable || !prog.isConnected) return;
    const p = Math.round((e.loaded / e.total) * 100);
    prog.querySelector(".bar i").style.width = p + "%";
    prog.querySelector(".up-pct").textContent = p < 100 ? p + "%" : t("Reading the files…");
  };
  xhr.onload = () => {
    prog.remove();
    let body = null;
    try { body = JSON.parse(xhr.responseText); } catch {}
    if (xhr.status >= 400) return toast(body?.detail || t("Upload failed"), "err");
    const dup = body.filter((f) => f.duplicate).length;
    toast(dup ? t("{n} file(s) added, {d} already existed", { n: body.length - dup, d: dup }) : t("{n} file(s) added", { n: body.length }), "ok");
    done && done();
    if (body.length === 1) fileDialog(body[0].id, done);
  };
  xhr.onerror = () => { prog.remove(); toast(t("Upload failed"), "err"); };
  xhr.send(fd);
}

// ---------------------------------------------------------------- details
async function fileDialog(id, reload) {
  const f = await act(() => api(`/api/library/files/${id}`));
  if (!f) return;
  const plates = f.plates.length > 1 ? `<h3 class="q-h3">${t("Plates")}</h3><dl class="kv">${f.plates.map((p) =>
    `<dt>${t("Bed")} ${p.index}</dt><dd>${[p.est_time_s ? fmtDur(p.est_time_s) : "", p.filament_g ? fmtGrams(p.filament_g) : ""].filter(Boolean).join(" · ") || "–"}</dd>`).join("")}</dl>` : "";
  const fil = (f.plates[0]?.filaments || []).length ? `<dt>${t("Filament")}</dt><dd>${f.plates[0].filaments.map((x) =>
    `${swatches([x.color].filter(Boolean))}${esc(x.type)}${x.grams ? ` ${fmtGrams(x.grams)}` : ""}`).join("<br>")}</dd>` : "";
  const { el, close } = openModal(`
    <div class="q-file-head"><div class="pic">${f.thumbnail_url ? `<img src="${esc(f.thumbnail_url)}" alt="">` : icon("box", "lg")}</div>
      <div><h2>${esc(f.name)}</h2><div class="hint" style="word-break:break-all">${esc(f.filename)}</div>
        ${!f.sliced && !sliceable(f) ? `<div class="alert warn" style="margin-top:.7rem">${icon("alert")}<span>${t("The file isn't sliced. Open it in Bambu Studio or OrcaSlicer, slice it and save it as .gcode.3mf.")}</span></div>` : ""}
        ${f.sliced_from ? `<p class="hint" style="margin-top:.5rem">${t("Sliced from")} <a href="#" id="fd-src">${esc(f.sliced_from.name)}</a>${f.sliced_from.settings ? ` · ${esc(f.sliced_from.settings)}` : ""}${f.sliced_from.changes ? ` · ${esc(f.sliced_from.changes)}` : ""}</p>` : ""}
        <div class="btn-row" style="margin-top:1rem"><button class="btn primary" id="fd-queue">${icon("plus")}${t("Add to queue")}</button>
          <button class="btn" id="fd-now">${icon("play")}${t("Print now")}</button>
          ${sliceable(f) ? `<button class="btn" id="fd-slice">${icon("layers")}${t("Slice")}</button>` : ""}
          ${hasLayers(f) ? `<button class="btn" id="fd-layers">${icon("layers")}${t("Layers")}</button>` : ""}</div>
        ${f.queued.length ? `<p class="hint">${t("In the queue")}: ${f.queued.map((q) => `${q.remaining} ${t("pcs")}`).join(", ")}</p>` : ""}</div></div>
    ${f.model ? `<h3 class="q-h3">${t("3D model")}</h3><dl class="kv">
      ${f.model.size_mm ? `<dt>${t("Size")}</dt><dd>${f.model.size_mm.map((v) => Math.round(v * 10) / 10).join(" × ")} mm</dd>` : ""}
      ${f.model.triangles ? `<dt>${t("Triangles")}</dt><dd>${f.model.triangles.toLocaleString(LOCALE)}</dd>` : ""}
      <dt>${t("Printed")}</dt><dd>${f.print_count ? `${f.print_count}×` : t("not yet")}</dd></dl>` : `<h3 class="q-h3">${t("From the slicer")}</h3><dl class="kv">
      <dt>${t("Print time")}</dt><dd>${f.est_time_s ? fmtDur(f.est_time_s) : t("unknown")}</dd>
      <dt>${t("Filament in total")}</dt><dd>${f.filament_g ? fmtGrams(f.filament_g) : t("unknown")}</dd>
      ${fil}
      ${f.printer_model ? `<dt>${t("Sliced for")}</dt><dd>${esc(f.printer_model)}${f.nozzle ? ` · ${f.nozzle} mm ${t("nozzle")}` : ""}</dd>` : ""}
      ${f.layer_height ? `<dt>${t("Layer height")}</dt><dd>${f.layer_height} mm</dd>` : ""}
      ${f.slicer ? `<dt>${t("Program")}</dt><dd>${esc(f.slicer)}</dd>` : ""}
      <dt>${t("Printed")}</dt><dd>${f.print_count ? `${f.print_count}× · ${t("last")} ${esc(fmtAt(f.last_printed_at))}` : t("not yet")}</dd>
    </dl>`}${plates}
    <form class="form" id="fd-form"><h3 class="q-h3">${t("Name, folder and tags")}</h3>
      <div class="two"><div class="field"><label for="fd-name">${t("Name")}</label><input id="fd-name" maxlength="120" value="${esc(f.name)}"></div>
      <div class="field"><label for="fd-folder">${t("Folder")}</label><input id="fd-folder" maxlength="200" list="fd-folders" value="${esc(f.folder)}" placeholder="${t("E.g. Hooks or Customers/Ole")}">
        <datalist id="fd-folders"></datalist></div></div>
      <div class="field"><label for="fd-tags">${t("Tags")}</label><input id="fd-tags" maxlength="400" list="fd-taglist" value="${esc(f.tags.join(", "))}" placeholder="${t("E.g. gift, Christmas, order 12")}">
        <datalist id="fd-taglist">${tagList()}</datalist><span class="hint">${t("Separate tags with a comma.")}</span></div>
      <div class="field"><label for="fd-notes">${t("Notes")}</label><input id="fd-notes" maxlength="2000" value="${esc(f.notes)}" placeholder="${t("E.g. colour, customer or settings")}"></div>
      <div class="btn-row"><button type="button" class="btn danger-ghost" id="fd-del">${icon("trash")}${t("Delete file")}</button>
        <a class="btn ghost" href="/api/library/files/${f.id}/download">${t("Download file")}</a>
        <span class="spacer"></span><button class="btn primary" type="submit">${t("Save")}</button></div></form>`, { wide: true });
  api("/api/library/folders").then((fs) => { const dl = el.querySelector("#fd-folders"); if (dl) dl.innerHTML = fs.map((x) => `<option value="${esc(x)}">`).join(""); }).catch(() => {});
  const q = el.querySelector("#fd-queue"), now = el.querySelector("#fd-now"), sl = el.querySelector("#fd-slice"), src = el.querySelector("#fd-src");
  if (q) q.onclick = () => { close(); addDialog(f); };
  if (now) now.onclick = () => { close(); printNowDialog(null, f); };
  if (sl) sl.onclick = () => { close(); sliceDialog(f, { onDone: () => reload && reload(), openFile: (rid) => fileDialog(rid, reload) }); };
  const lv = el.querySelector("#fd-layers");
  if (lv) lv.onclick = () => { close(); layersDialog(f); };
  if (src) src.onclick = (e) => { e.preventDefault(); close(); fileDialog(f.sliced_from.file_id, reload); };
  el.querySelector("#fd-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { name: el.querySelector("#fd-name").value.trim(), folder: el.querySelector("#fd-folder").value.trim(),
      notes: el.querySelector("#fd-notes").value, tags: splitTags(el.querySelector("#fd-tags").value) };
    if (await act(() => api(`/api/library/files/${f.id}`, { method: "PATCH", body }), t("Saved"))) { close(); reload && reload(); }
  };
  el.querySelector("#fd-del").onclick = async () => {
    close();
    const inQueue = f.queued.length;
    if (!(await confirmModal(t("Delete {name}?", { name: f.name }),
      inQueue ? t("The file is in the queue. It will be removed from the queue too.") : t("The file is deleted from the library."), t("Delete"), true))) return;
    if (await act(() => api(`/api/library/files/${f.id}${inQueue ? "?force=true" : ""}`, { method: "DELETE" }).then(() => true), t("The file was deleted"))) reload && reload();
  };
}
