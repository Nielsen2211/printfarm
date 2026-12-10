// Make: generators for labels, spool labels, filament swatches and calibration towers (and a way to Gridfinity).
// Each generator is an open source OpenSCAD model run on the server (app/generators); the form is built from the
// fields the server sends, so a new generator needs no page code. Towers get their temperature, flow or
// retraction per section when Spoolmill slices them (app/generators/tune.py).
import "../lang/da/make.js";
import { registerPage, go } from "../router.js";
import { t, LOCALE } from "../i18n.js";
import { $, $$, api, esc, icon, pageHead, toast } from "../ui.js";
import { segmented, wireSegmented } from "../queue-common.js";
import { plateView } from "../viewer3d.js";
import { canRun } from "../role.js";

const KEY = "spoolmill.make";
const S = { list: null, saved: {}, job: null, spools: null };
try { S.saved = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch { /* fresh start */ }
const remember = () => localStorage.setItem(KEY, JSON.stringify(S.saved));

registerPage({
  id: "make", title: "Make", icon: "sparkles", order: 24, module: "queue",
  match: /^make(?:\/([\w-]+))?$/,
  render(main, [gid]) {
    main.innerHTML = `<div id="mk-root"><div class="empty"><span class="spinner"></span></div></div>`;
    let alive = true;
    load().then(() => { if (alive) gid ? drawOne(main, gid) : drawList(main); });
    return () => { alive = false; clearTimeout(pollTimer); };
  },
});

async function load() {
  try { S.list = await api("/api/generators"); } catch (e) { S.list = null; toast(e.message, "err"); }
}

// ---------------------------------------------------------------- the list
function drawList(main) {
  if (!S.list) { main.innerHTML = pageHead(t("Make")); return; }
  const row = (href, ic, title, lead) => `<a class="mk-row" href="#/${href}">${icon(ic)}<span class="mk-txt"><strong>${esc(title)}</strong><span>${esc(lead)}</span></span>${icon("chevron")}</a>`;
  const gens = S.list.generators;
  const group = (id, title, extra = "") => {
    const rows = extra + gens.filter((g) => g.group === id).map((g) => row(`make/${g.id}`, g.icon, g.title, g.lead)).join("");
    return rows ? `<div class="section-head"><h2>${title}</h2></div><div class="panel mk-list">${rows}</div>` : "";
  };
  const gridfinity = row("gridfinity", "grid", t("Gridfinity"), t("Make boxes and baseplates for drawers in the 42 mm Gridfinity grid."));
  main.innerHTML = pageHead(t("Make"), t("Labels, filament samples and test prints, made to your measure on this computer.")) +
    `<div class="mk-groups">${group("labels", t("Labels"))}${group("storage", t("Storage"), gridfinity)}${group("filament", t("Filament"))}${group("calibration", t("Calibration"))}</div>`;
}

// ---------------------------------------------------------------- one generator
function drawOne(main, gid) {
  const g = S.list?.generators.find((x) => x.id === gid);
  if (!g) { go("make"); return; }
  S.g = g;
  S.spoolId = null;
  S.p = { ...g.defaults, ...(S.saved[gid] || {}) };
  if (S.job && S.job.generator !== gid) S.job = null;
  if (S.list.busy && !S.job && S.list.busy.generator === gid) S.job = S.list.busy;
  const credit = g.credit.url
    ? t("Model: {name} by {by} ({license}).", { name: `<a href="${esc(g.credit.url)}" target="_blank" rel="noopener">${esc(g.credit.name)}</a>`, by: esc(g.credit.by), license: esc(g.credit.license) })
    : t("Model made for Spoolmill ({license}).", { license: esc(g.credit.license) });
  main.innerHTML = pageHead(g.title, esc(g.lead), `<a class="btn ghost" href="#/make">${icon("back")}${t("All generators")}</a>`) +
    `<div class="gf">
      <section class="panel gf-form"><div class="gf-bar"><strong>${t("Choices")}</strong><span class="spacer"></span><button class="linkbtn" id="mk-reset" type="button">${t("Start over")}</button></div>
        <form class="form" id="mk-form" autocomplete="off"></form></section>
      <section class="panel gf-out"><div class="gf-bar"><strong id="gf-title">${esc(g.title)}</strong><span class="spacer"></span><span class="gf-size" id="gf-size"></span></div>
        <div class="gf-body" id="gf-out"></div></section>
    </div>
    <p class="hint gf-credit">${credit} ${t("Made on this computer with OpenSCAD.")}</p>`;
  $("#mk-reset").onclick = () => { S.p = { ...g.defaults }; delete S.saved[gid]; remember(); S.job = null; drawForm(); drawOut(); };
  drawForm();
  drawOut();
  if (S.job?.state === "running") poll();
}

const fills = (g) => g.fields.some((f) => f.fill);

function fieldHtml(f, v) {
  const id = `mk-${f.key}`;
  const hint = f.hint ? `<p class="hint">${esc(f.hint)}</p>` : "";
  if (f.kind === "bool") {
    return `<label class="toggle-row gf-toggle" data-key="${f.key}"><span>${esc(f.label)}</span><span class="switch"><input type="checkbox" id="${id}" ${v ? "checked" : ""}><span></span></span></label>`;
  }
  let body;
  if (f.kind === "choice" && f.options.length <= 2) {
    body = segmented(f.key, f.options, v);
  } else if (f.kind === "choice") {
    body = `<select id="${id}">${f.options.map(([o, l]) => `<option value="${esc(o)}" ${o === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  } else if (f.kind === "number") {
    body = `<span class="gf-mm"><input id="${id}" type="number" inputmode="decimal" min="${f.lo ?? ""}" max="${f.hi ?? ""}" step="${f.step}" value="${v ?? ""}">${f.unit ? `<span>${esc(f.unit)}</span>` : ""}</span>`;
  } else {
    body = `<input id="${id}" value="${esc(v ?? "")}" maxlength="40" spellcheck="false">`;
  }
  return `<div class="field" data-key="${f.key}"><label for="${id}">${esc(f.label)}</label>${body}${hint}</div>`;
}

function drawForm() {
  const g = S.g, f = $("#mk-form");
  // fields in their order; numbers next to each other (start / end / step of a tower) share a row
  const parts = [];
  let nums = [];
  const flush = () => {
    if (nums.length > 1) parts.push(`<div class="gf-three">${nums.join("")}</div>`);
    else parts.push(...nums);
    nums = [];
  };
  let bools = [];
  for (const x of g.fields) {
    if (x.kind === "number" && !x.show) { nums.push(fieldHtml(x, S.p[x.key])); continue; }
    flush();
    if (x.kind === "bool") bools.push(fieldHtml(x, S.p[x.key]));
    else parts.push(fieldHtml(x, S.p[x.key]));
  }
  flush();
  f.innerHTML = `${fills(g) ? `<div class="field mk-spool"><label for="mk-spool">${t("Fill in from a spool")}</label><select id="mk-spool"><option value="">${t("Loading spools …")}</option></select></div>` : ""}
    ${parts.join("")}
    ${bools.length ? `<div class="toggle-list">${bools.join("")}</div>` : ""}
    ${g.tower ? `<p class="hint mk-values" id="mk-values"></p>` : ""}`;
  for (const x of g.fields) if (x.kind === "choice" && x.options.length <= 2) wireSegmented(f, x.key, (v) => { S.p[x.key] = v; changed(); });
  $$("input, select:not(#mk-spool)", f).forEach((x) => { x.oninput = changed; x.onchange = changed; });
  f.onsubmit = (e) => { e.preventDefault(); make(); };
  if (fills(g)) spoolPicker();
  shown();
  summary();
}

function readForm() {
  for (const x of S.g.fields) {
    const el = $(`#mk-${x.key}`);
    if (x.kind === "bool") S.p[x.key] = !!el?.checked;
    else if (x.kind === "choice" && x.options.length <= 2) { /* set by the segmented control */ }
    else if (x.kind === "number") S.p[x.key] = el && el.value !== "" ? +el.value : S.p[x.key];
    else if (el) S.p[x.key] = el.value;
  }
}

function shown() {
  for (const x of S.g.fields) {
    if (!x.show) continue;
    const ok = Object.entries(x.show).every(([k, vals]) => vals.includes(S.p[k]));
    $$(`[data-key="${x.key}"]`, $("#mk-form")).forEach((el) => { el.hidden = !ok; });
  }
}

function changed() {
  readForm();
  S.saved[S.g.id] = S.p;
  remember();
  shown();
  if (S.job && S.job.state !== "running") { S.job = null; drawOut(); }
  summary();
}

// the values of a tower's sections, bottom to top (as app/generators/catalog.py tower_values)
function towerValues(p) {
  const step = Math.abs(+p.step || 0);
  if (!step) return [];
  const n = Math.ceil(Math.abs(p.end - p.start) / step + 1 - 1e-9);
  if (n > 40) return [];
  const sign = p.end > p.start ? 1 : -1;
  return Array.from({ length: n }, (_, i) => Math.round((p.start + sign * step * i) * 1000) / 1000);
}

function summary() {
  const el = $("#mk-values");
  if (el) {
    const vals = towerValues(S.p), unit = S.g.fields.find((x) => x.key === "start")?.unit || "";
    el.textContent = vals.length ? t("{n} sections, bottom to top: {list}", { n: vals.length, list: vals.map((v) => v.toLocaleString(LOCALE) + (unit === "%" ? " %" : unit ? " " + unit : "")).join(", ") }) : "";
  }
  const size = S.job?.size_mm;
  $("#gf-size").textContent = size ? size.map((v) => (+v).toLocaleString(LOCALE)).join(" × ") + " mm" : "";
}

// ---------------------------------------------------------------- spools from the filament stock
async function spoolPicker() {
  const sel = $("#mk-spool");
  if (S.spools === null) {
    try { S.spools = await api("/api/filament/spools"); } catch { S.spools = []; }
  }
  if (!sel || !document.body.contains(sel)) return;
  if (!S.spools.length) { sel.closest(".field").hidden = true; return; }
  const name = (s) => [s.brand, s.filament_name || s.material, s.color_name].filter(Boolean).join(" ");
  const seen = new Set();
  const list = S.spools.filter((s) => { const k = name(s); if (seen.has(k)) return false; seen.add(k); return true; });
  sel.innerHTML = `<option value="">${t("Choose a spool …")}</option>` + list.map((s) => `<option value="${s.id}">${esc(name(s))}</option>`).join("");
  if (S.spoolId && list.some((s) => s.id === S.spoolId)) sel.value = String(S.spoolId);
  sel.onchange = () => {
    const s = S.spools.find((x) => String(x.id) === sel.value);
    if (!s) return;
    fillFrom(s);
    S.spoolId = s.id;
    drawForm();
    changed();
  };
}

function fillFrom(s) {
  const mat = s.filament_name && !s.filament_name.toLowerCase().includes((s.material || "").toLowerCase())
    ? `${s.material} ${s.filament_name}` : (s.filament_name || s.material || "");
  const nozzle = s.extruder_temp ? Math.round(s.extruder_temp) : null;
  const round5 = (v) => Math.round(v / 5) * 5;
  const vals = {
    brand_material: [s.brand, mat].filter(Boolean).join(" "),
    material: s.material || "",
    color: s.color_name || "",
    temp: nozzle ? `${nozzle}°C` : "",
    temps: [nozzle ? `${nozzle} °C` : "", s.bed_temp ? t("bed {t} °C", { t: Math.round(s.bed_temp) }) : ""].filter(Boolean).join(" · "),
    temp_hi: nozzle ? round5(nozzle + 15) : null,
    temp_lo: nozzle ? round5(nozzle - 15) : null,
  };
  for (const x of S.g.fields) {
    if (!x.fill) continue;
    const v = vals[x.fill];
    if (v !== null && v !== undefined && v !== "") S.p[x.key] = x.kind === "text" ? String(v).slice(0, 40) : v;
  }
}

// ---------------------------------------------------------------- right side: OpenSCAD, making, result
function drawOut() {
  const box = $("#gf-out");
  if (!box) return;
  if (S.list.openscad.installed && S.list.openscad.problem) {
    box.innerHTML = `<div class="alert warn">${icon("alert")}<span>${esc(S.list.openscad.problem)}</span></div>
      <div class="btn-row end"><a class="btn" href="#/gridfinity">${icon("settings")}${t("OpenSCAD settings")}</a></div>`;
    summary();
    return;
  }
  if (!S.list.openscad.installed) {
    box.innerHTML = `<div class="gf-idle"><p>${t("The models are made with OpenSCAD, a free 3D program. It isn't installed on this computer yet.")}</p>
      <a class="btn primary" href="#/gridfinity">${icon("download")}${t("Install OpenSCAD")}</a>
      <p class="hint">${t("It is installed from the Gridfinity page, with one click, and then works for every generator.")}</p></div>`;
    summary();
    return;
  }
  const job = S.job;
  if (!job) {
    box.innerHTML = `<div class="gf-idle"><p>${t("Pick your choices and make it. You see it here in 3D before it goes to the library or the queue.")}</p>
      ${canRun() ? `<button class="btn primary" id="mk-make">${icon(S.g.icon)}${t("Make it")}</button>` : ""}</div>`;
  } else if (job.state === "running") {
    box.innerHTML = `<div class="gf-idle"><p><span class="spinner"></span> ${t("Making {name} …", { name: esc(job.name.replace(/\.stl$/, "")) })}</p>
      <p class="hint">${t("A few seconds on a PC. On a Raspberry Pi it can take a minute or two.")}</p></div>`;
  } else if (job.state === "failed") {
    box.innerHTML = `<div class="alert warn">${icon("alert")}<span>${esc(job.error)}</span></div>
      <div class="btn-row end"><button class="btn" id="mk-make">${icon("refresh")}${t("Try again")}</button></div>`;
  } else {
    const note = job.tune?.kind === "pause" ? t("Print it from Spoolmill: the printer pauses when the letters start, so you can put the other filament in. Sliced somewhere else, add the pause there.")
      : job.tune ? t("Print it from Spoolmill: when it is sliced here, each section gets its own setting. Sliced somewhere else, the tower prints with one setting.")
      : job.ext === ".3mf" ? t("Open the 3MF in OrcaSlicer or Bambu Studio: the plate is on filament 1 and the letters on filament 2. The print queue prints it in one colour.")
      : "";
    const tower = note ? `<div class="alert info">${icon("info")}<span>${note}</span></div>` : "";
    const ext = job.ext || ".stl";
    box.innerHTML = `<div class="gf-view" id="gf-view"></div>${tower}
      <p class="hint gf-made">${esc(job.name)} · ${(job.bytes / 1048576).toFixed(1)} MB${job.seconds ? ` · ${t("made in {s} s", { s: Math.round(job.seconds) })}` : ""}</p>
      <div class="btn-row end gf-acts">
        <a class="btn ghost" href="/api/generators/jobs/${job.id}/model${ext}" download="${esc(job.name)}">${icon("download")}${ext === ".3mf" ? t("Download 3MF") : t("Download STL")}</a>
        ${canRun() ? `<button class="btn" id="mk-lib">${icon("folder")}${t("Save to library")}</button>
        <button class="btn primary" id="mk-queue">${icon("layers")}${t("Add to queue")}</button>` : ""}</div>`;
    // a small plate around the model, so a 36 mm label isn't a speck on a 256 mm bed
    const side = Math.max(60, Math.ceil(Math.max(job.size_mm[0], job.size_mm[1]) * 1.3 / 10) * 10);
    plateView($("#gf-view"), { url: `/api/generators/jobs/${job.id}/model.stl`, name: "preview.stl", bed: [0, 0, side, side, 0] })
      .catch(() => { const v = $("#gf-view"); if (v) v.innerHTML = `<p class="hint">${t("The 3D view couldn't open. The file is fine; download it to look at it.")}</p>`; });
    if ($("#mk-lib")) $("#mk-lib").onclick = () => save(false);
    if ($("#mk-queue")) $("#mk-queue").onclick = () => save(true);
  }
  if ($("#mk-make")) $("#mk-make").onclick = make;
  summary();
}

async function make() {
  readForm();
  const btn = $("#mk-make");
  if (btn) btn.disabled = true;
  try {
    S.job = await api("/api/generators/make", { method: "POST", body: { generator: S.g.id, params: S.p } });
  } catch (e) {
    toast(e.message, "err");
    if (btn) btn.disabled = false;
    return;
  }
  drawOut();
  if (S.job.state === "running") poll();
}

let pollTimer = null;
function poll() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    if (!$("#gf-out") || !S.job) return;
    try { S.job = await api(`/api/generators/jobs/${S.job.id}`); } catch { S.job = null; }
    if (S.job?.state === "running") poll();
    else { drawOut(); if (matchMedia("(max-width: 900px)").matches) $("#gf-out")?.scrollIntoView({ block: "start", behavior: "smooth" }); }
  }, 800);
}

async function save(queue) {
  const btns = $$(".gf-acts .btn");
  btns.forEach((b) => { b.disabled = true; });
  try {
    const r = await api(`/api/generators/jobs/${S.job.id}/save`, { method: "POST", body: { queue } });
    if (queue) toast(t("In the queue. It is sliced for the printer that gets it."), "ok");
    else toast(r.file.duplicate ? t("It was already in your library.") : t("Saved in the library."), "ok");
  } catch (e) { toast(e.message, "err"); }
  btns.forEach((b) => { b.disabled = false; });
}
