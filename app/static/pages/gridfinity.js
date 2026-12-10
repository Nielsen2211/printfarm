// Gridfinity: make bins and baseplates in the standard 42 mm grid, see them in 3D and send them to the library or
// the queue. The models come from Gridfinity Rebuilt (MIT, vendored in app/gridfinity/vendor) and are made on the
// server by OpenSCAD, which the owner installs with one click (app/gridfinity/engine.py).
import "../lang/da/gridfinity.js";
import { registerPage } from "../router.js";
import { t, LOCALE } from "../i18n.js";
import { $, $$, act, api, esc, icon, pageHead, toast } from "../ui.js";
import { openModal, closeModal } from "../modal.js";
import { counter, wireCounters, segmented, wireSegmented } from "../queue-common.js";
import { plateView } from "../viewer3d.js";
import { canRun, isOwner } from "../role.js";

const KEY = "spoolmill.gridfinity";
const BED_MM = 256;    // bigger than this does not fit most printers
const S = { kind: "bin", bin: null, baseplate: null, job: null, st: null };
try { Object.assign(S, JSON.parse(localStorage.getItem(KEY) || "{}"), { job: null, st: null }); } catch { /* fresh start */ }
const remember = () => localStorage.setItem(KEY, JSON.stringify({ kind: S.kind, bin: S.bin, baseplate: S.baseplate }));

registerPage({
  id: "gridfinity", title: "Gridfinity", icon: "grid", order: 24, module: "queue", nav: false, navAs: "make",
  match: /^gridfinity$/,
  render(main) {
    main.innerHTML = pageHead(t("Gridfinity"), t("Make boxes and baseplates for drawers in the 42 mm Gridfinity grid."),
      `<a class="btn ghost" href="#/make">${icon("back")}${t("All generators")}</a>`) +
      `<div id="gf-root"><div class="empty"><span class="spinner"></span></div></div>`;
    let alive = true;
    load().then(() => alive && draw());
    return () => { alive = false; clearTimeout(pollTimer); };
  },
});

async function load() {
  try { S.st = await api("/api/gridfinity/status"); } catch (e) { toast(e.message, "err"); return; }
  const d = S.st.defaults;
  S.bin = { ...d.bin, ...(S.bin || {}) };
  S.baseplate = { ...d.baseplate, ...(S.baseplate || {}) };
  if (S.st.busy && !S.job) S.job = S.st.busy;
}

// ---------------------------------------------------------------- page
function draw() {
  const root = $("#gf-root");
  if (!root || !S.st) return;
  root.innerHTML = `<div class="gf">
      <section class="panel gf-form"><div class="gf-bar">${segmented("kind", [["bin", t("Bin")], ["baseplate", t("Baseplate")]], S.kind)}</div>
        <form class="form" id="gf-form" autocomplete="off"></form></section>
      <section class="panel gf-out"><div class="gf-bar"><strong id="gf-title"></strong><span class="spacer"></span><span class="gf-size" id="gf-size"></span></div>
        <div class="gf-body" id="gf-out"></div></section>
    </div>
    <p class="hint gf-credit">${t("The models come from {project} by kennetek (MIT licence) and are made on this computer with OpenSCAD.",
      { project: `<a href="https://github.com/kennetek/gridfinity-rebuilt-openscad" target="_blank" rel="noopener">Gridfinity Rebuilt</a>` })}
      ${isOwner() ? `<button class="linkbtn" id="gf-engine">${t("OpenSCAD settings")}</button>` : ""}</p>`;
  wireSegmented(root, "kind", (v) => { S.kind = v; S.job = null; remember(); drawForm(); drawOut(); });
  if ($("#gf-engine")) $("#gf-engine").onclick = engineDialog;
  drawForm();
  drawOut();
  if (S.job?.state === "running") poll();
}

const field = (label, body, hint = "") => `<div class="field"><label>${label}</label>${body}${hint ? `<p class="hint">${hint}</p>` : ""}</div>`;
const select = (id, options, cur) => `<select id="${id}">${options.map(([v, l]) => `<option value="${v}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
const toggle = (id, label, on) => `<label class="toggle-row gf-toggle"><span>${label}</span><span class="switch"><input type="checkbox" id="${id}" ${on ? "checked" : ""}><span></span></span></label>`;

function drawForm() {
  const f = $("#gf-form");
  const L = S.st.limits;
  if (S.kind === "bin") {
    const p = S.bin;
    f.innerHTML = `
      <div class="gf-three">
        ${field(t("Width"), counter("gf-width", p.width, 1, L.grid), t("units of 42 mm"))}
        ${field(t("Depth"), counter("gf-depth", p.depth, 1, L.grid), t("units of 42 mm"))}
        ${field(t("Height"), counter("gf-height", p.height, 2, L.units), t("units of 7 mm"))}
      </div>
      <div class="gf-two">
        ${field(t("Rooms across"), counter("gf-div_x", p.div_x, 0, L.div))}
        ${field(t("Rooms front to back"), counter("gf-div_y", p.div_y, 0, L.div))}
      </div>
      <p class="hint gf-solid" id="gf-solid">${t("0 rooms makes a solid block you can cut your own shapes into in the slicer.")}</p>
      ${field(t("Label tab"), select("gf-tab", [["auto", t("Automatic")], ["full", t("Full width")], ["left", t("Left")], ["center", t("Middle")], ["right", t("Right")], ["none", t("None")]], p.tab))}
      ${field(t("Holes in the bottom"), select("gf-holes", [["none", t("None")], ["magnets", t("Magnets (6 × 2 mm)")], ["magnets_screws", t("Magnets and M3 screws")], ["refined", t("Magnets pushed in from the side (refined)")]], p.holes))}
      <div class="toggle-list">
        ${toggle("gf-scoop", t("Scoop at the front, so small parts slide out"), p.scoop)}
        ${toggle("gf-lip", t("Stacking lip, so another bin can stand on top"), p.lip)}
        <div id="gf-corners-row">${toggle("gf-only_corners", t("Holes only in the four corners"), p.only_corners)}</div>
      </div>`;
  } else {
    const p = S.baseplate;
    f.innerHTML = `
      ${field(t("Size"), segmented("fit", [["grid", t("In grid units")], ["drawer", t("Fill a drawer")]], p.fit ? "drawer" : "grid"))}
      <div class="gf-two" id="gf-grid" ${p.fit ? "hidden" : ""}>
        ${field(t("Width"), counter("gf-width", p.width, 1, L.grid), t("units of 42 mm"))}
        ${field(t("Depth"), counter("gf-depth", p.depth, 1, L.grid), t("units of 42 mm"))}
      </div>
      <div id="gf-drawer" ${p.fit ? "" : "hidden"}>
        <div class="gf-two">
          ${field(t("Drawer width"), `<span class="gf-mm"><input id="gf-drawer_w" type="number" inputmode="numeric" min="${L.grid_mm}" max="${L.grid_mm * L.grid}" value="${p.drawer_w || ""}" placeholder="300"><span>mm</span></span>`)}
          ${field(t("Drawer depth"), `<span class="gf-mm"><input id="gf-drawer_d" type="number" inputmode="numeric" min="${L.grid_mm}" max="${L.grid_mm * L.grid}" value="${p.drawer_d || ""}" placeholder="400"><span>mm</span></span>`)}
        </div>
        <p class="hint">${t("Measure the inside of the drawer. The plate gets as many whole units as fit, with an even edge around them.")}</p>
      </div>
      ${field(t("Type"), select("gf-style", [["thin", t("Thin (least filament)")], ["weighted", t("Weighted (heavier, stays put)")], ["skeleton", t("Skeleton (light and stiff)")], ["screw", t("Screw together")], ["screw_minimal", t("Screw together, minimal")]], p.style))}
      <div class="toggle-list">${toggle("gf-magnets", t("Magnet holes (6 × 2 mm)"), p.magnets)}</div>`;
    wireSegmented(f, "fit", (v) => { S.baseplate.fit = v === "drawer"; $("#gf-grid").hidden = S.baseplate.fit; $("#gf-drawer").hidden = !S.baseplate.fit; changed(); });
  }
  wireCounters(f);
  $$("input, select", f).forEach((x) => { x.oninput = changed; x.onchange = changed; });
  f.onsubmit = (e) => { e.preventDefault(); make(); };
  readForm();
  summary();
}

function readForm() {
  const f = $("#gf-form");
  const num = (id) => { const x = $(`#gf-${id}`, f); return x ? Math.round(+x.value || 0) : undefined; };
  const on = (id) => !!$(`#gf-${id}`, f)?.checked;
  const val = (id) => $(`#gf-${id}`, f)?.value;
  if (S.kind === "bin") {
    Object.assign(S.bin, { width: num("width"), depth: num("depth"), height: num("height"), div_x: num("div_x"), div_y: num("div_y"),
      tab: val("tab"), holes: val("holes"), scoop: on("scoop"), lip: on("lip"), only_corners: on("only_corners") });
    const holes = S.bin.holes !== "none";
    $("#gf-corners-row", f).hidden = !holes;
    $("#gf-solid", f).hidden = S.bin.div_x > 0 && S.bin.div_y > 0;
  } else {
    Object.assign(S.baseplate, { width: num("width"), depth: num("depth"), drawer_w: num("drawer_w"), drawer_d: num("drawer_d"),
      style: val("style"), magnets: on("magnets") });
  }
}

function changed() {
  readForm();
  remember();
  if (S.job && S.job.state !== "running") { S.job = null; drawOut(); }
  summary();
}

function dims() {
  const L = S.st.limits;
  if (S.kind === "bin") {
    const p = S.bin;
    return [p.width * L.grid_mm, p.depth * L.grid_mm, Math.round((p.height * L.unit_mm + (p.lip ? L.lip_mm : 0)) * 10) / 10];
  }
  const p = S.baseplate;
  return p.fit ? [p.drawer_w || 0, p.drawer_d || 0] : [p.width * L.grid_mm, p.depth * L.grid_mm];
}

function summary() {
  const d = dims();
  $("#gf-title").textContent = S.kind === "bin" ? t("Bin {w} × {d} × {h}", { w: S.bin.width, d: S.bin.depth, h: S.bin.height })
    : S.baseplate.fit ? t("Baseplate for a drawer") : t("Baseplate {w} × {d}", { w: S.baseplate.width, d: S.baseplate.depth });
  $("#gf-size").textContent = d.filter(Boolean).map((v) => v.toLocaleString(LOCALE)).join(" × ") + " mm";
  const big = $("#gf-big");
  const tooBig = d[0] > BED_MM || d[1] > BED_MM;
  if (big) big.hidden = !tooBig;
}

// ---------------------------------------------------------------- right side: OpenSCAD, making, result
function drawOut() {
  const box = $("#gf-out");
  if (!box) return;
  const st = S.st;
  const big = `<div class="alert warn" id="gf-big" hidden>${icon("alert")}<span>${t("This is bigger than most print beds (about 25 cm). Make it as two or more smaller pieces.")}</span></div>`;
  if (!st.installed || (st.problem && !S.job)) { drawInstall(box); return; }
  const job = S.job;
  if (!job) {
    box.innerHTML = `${big}<div class="gf-idle"><p>${t("Pick the size and make it. You see it here in 3D before it goes to the library or the queue.")}</p>
      ${canRun() ? `<button class="btn primary" id="gf-make">${icon("grid")}${t("Make it")}</button>` : ""}</div>`;
  } else if (job.state === "running") {
    box.innerHTML = `${big}<div class="gf-idle"><p><span class="spinner"></span> ${t("Making {name} …", { name: esc(job.name.replace(/\.stl$/, "")) })}</p>
      <p class="hint">${t("A few seconds on a PC. On a Raspberry Pi it can take a minute or two.")}</p></div>`;
  } else if (job.state === "failed") {
    box.innerHTML = `${big}<div class="alert warn">${icon("alert")}<span>${esc(job.error)}</span></div>
      <div class="btn-row end"><button class="btn" id="gf-make">${icon("refresh")}${t("Try again")}</button></div>`;
  } else {
    box.innerHTML = `${big}<div class="gf-view" id="gf-view"></div>
      <p class="hint gf-made">${esc(job.name)} · ${(job.bytes / 1048576).toFixed(1)} MB${job.seconds ? ` · ${t("made in {s} s", { s: Math.round(job.seconds) })}` : ""}</p>
      <div class="btn-row end gf-acts">
        <a class="btn ghost" href="/api/gridfinity/jobs/${job.id}/model.stl" download="${esc(job.name)}">${icon("download")}${t("Download STL")}</a>
        ${canRun() ? `<button class="btn" id="gf-lib">${icon("folder")}${t("Save to library")}</button>
        <button class="btn primary" id="gf-queue">${icon("layers")}${t("Add to queue")}</button>` : ""}</div>`;
    plateView($("#gf-view"), { url: `/api/gridfinity/jobs/${job.id}/model.stl`, name: job.name, bed: null })
      .catch(() => { const v = $("#gf-view"); if (v) v.innerHTML = `<p class="hint">${t("The 3D view couldn't open. The file is fine; download it to look at it.")}</p>`; });
    if ($("#gf-lib")) $("#gf-lib").onclick = () => save(false);
    if ($("#gf-queue")) $("#gf-queue").onclick = () => save(true);
  }
  if ($("#gf-make")) $("#gf-make").onclick = make;
  summary();
}

async function make() {
  readForm();
  const btn = $("#gf-make");
  if (btn) btn.disabled = true;
  try {
    S.job = await api("/api/gridfinity/make", { method: "POST", body: { kind: S.kind, params: S.kind === "bin" ? S.bin : S.baseplate } });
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
    try { S.job = await api(`/api/gridfinity/jobs/${S.job.id}`); } catch { S.job = null; }
    if (S.job?.state === "running") poll();
    else { drawOut(); if (matchMedia("(max-width: 900px)").matches) $("#gf-out")?.scrollIntoView({ block: "start", behavior: "smooth" }); }
  }, 800);
}

async function save(queue) {
  const btns = $$(".gf-acts .btn");
  btns.forEach((b) => { b.disabled = true; });
  try {
    const r = await api(`/api/gridfinity/jobs/${S.job.id}/save`, { method: "POST", body: { queue } });
    if (queue) toast(t("In the queue. It is sliced for the printer that gets it."), "ok");
    else {
      toast(r.file.duplicate ? t("It was already in your library.") : t("Saved in the library, folder Gridfinity."), "ok");
    }
  } catch (e) { toast(e.message, "err"); }
  btns.forEach((b) => { b.disabled = false; });
}

// ---------------------------------------------------------------- installing OpenSCAD
function drawInstall(box) {
  const st = S.st, ins = st.install || {};
  if (ins.running) {
    if (ins.step === "apt") {
      box.innerHTML = `<div class="gf-idle"><p><span class="spinner"></span> ${t("Installing OpenSCAD …")}</p>
        <p class="hint">${t("It comes as a package from OpenSCAD's own source. This takes a minute or two.")}</p></div>`;
    } else {
      const label = ins.step === "unpack" ? t("Unpacking …") : t("Downloading OpenSCAD … {p}%", { p: ins.percent || 0 });
      box.innerHTML = `<div class="gf-idle"><p>${label}</p><div class="bar"><i style="width:${ins.step === "unpack" ? 100 : ins.percent || 2}%"></i></div></div>`;
    }
    clearTimeout(pollTimer);
    pollTimer = setTimeout(async () => {
      if (!$("#gf-out")) return;
      try { S.st = await api("/api/gridfinity/status"); } catch { /* try again */ }
      if (S.st.installed && !S.st.problem && !S.st.install?.running) toast(t("OpenSCAD is installed"), "ok");
      drawOut();
    }, 1000);
    return;
  }
  if (st.installed && st.problem) {
    box.innerHTML = `<div class="gf-idle"><div class="alert warn">${icon("alert")}<span>${esc(st.problem)}</span></div>
      ${isOwner() && st.can_install ? `<button class="btn primary" id="gf-install">${icon("download")}${t("Install OpenSCAD again")}</button>` : ""}
      ${!isOwner() ? `<p class="hint">${t("Ask the owner of Spoolmill to install it.")}</p>` : ""}</div>`;
    const b = $("#gf-install");
    if (b) b.onclick = async () => { const r = await act(() => api("/api/gridfinity/install", { method: "POST" })); if (r) { S.st = { ...S.st, ...r }; drawOut(); } };
    return;
  }
  const old = st.too_old ? `<p class="hint">${t("This computer has OpenSCAD {v}, which is too old for these models.", { v: esc(st.too_old) })}</p>` : "";
  box.innerHTML = `<div class="gf-idle">
      <p>${t("The models are made with OpenSCAD, a free 3D program. It isn't installed on this computer yet.")}</p>${old}
      ${ins.error ? `<div class="alert warn">${icon("alert")}<span>${esc(ins.error)}</span></div>` : ""}
      ${!isOwner() ? `<p class="hint">${t("Ask the owner of Spoolmill to install it.")}</p>`
      : st.can_install ? `<p class="hint">${t("Downloads about {mb} MB from openscad.org. It takes a minute or two.", { mb: st.download_mb })}</p>
        <button class="btn primary" id="gf-install">${icon("download")}${t("Install OpenSCAD")}</button>`
      : `<div class="alert warn">${icon("alert")}<span>${esc(st.reason)}</span></div>`}</div>`;
  const b = $("#gf-install");
  if (b) b.onclick = async () => { const r = await act(() => api("/api/gridfinity/install", { method: "POST" })); if (r) { S.st = { ...S.st, ...r }; drawOut(); } };
}

async function engineDialog() {
  const st = await api("/api/gridfinity/status").catch(() => S.st);
  const where = { own: t("Installed by the app"), path: t("Found on this computer"), custom: t("Your own path") }[st.kind] || "";
  const m = openModal(`<h2>OpenSCAD</h2>
    <p>${st.installed ? `<span class="badge st-ready">${icon("check")}OpenSCAD ${esc(st.version || "")}</span> <span class="hint">${esc(where)}</span>` : `<span class="badge st-idle">${t("Not installed")}</span>`}</p>
    ${st.installed ? `<p class="hint gf-where">${esc(st.where)}</p>` : ""}
    <form class="form" id="gf-path-f">
      <div class="field"><label for="gf-path">${t("Use another OpenSCAD")}</label>
        <input id="gf-path" value="${esc(st.path || "")}" placeholder="/usr/bin/openscad-nightly" spellcheck="false">
        <p class="hint">${t("Leave it empty to use the one Spoolmill installs. It must be from 2024 or newer.")}</p></div>
      <div class="btn-row">
        ${st.kind === "own" ? `<button type="button" class="btn danger-ghost" id="gf-rm">${t("Remove")}</button>` : ""}
        ${st.can_install ? `<button type="button" class="btn" id="gf-upd">${icon("refresh")}${st.kind === "own" ? t("Get the newest") : t("Install OpenSCAD")}</button>` : ""}
        <span class="spacer"></span><button type="button" class="btn ghost" data-close>${t("Close")}</button><button class="btn primary">${t("Save")}</button></div>
    </form>`);
  $("[data-close]", m).onclick = closeModal;
  $("#gf-path-f", m).onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api("/api/gridfinity/path", { method: "PUT", body: { path: $("#gf-path", m).value } }), t("Saved"));
    if (r) { S.st = r; closeModal(); drawOut(); }
  };
  if ($("#gf-rm", m)) $("#gf-rm", m).onclick = async () => {
    if (await act(() => api("/api/gridfinity/install", { method: "DELETE" }).then(() => true), t("Removed"))) { closeModal(); await load(); drawOut(); }
  };
  if ($("#gf-upd", m)) $("#gf-upd", m).onclick = async () => {
    const r = await act(() => api("/api/gridfinity/install", { method: "POST" }));
    if (r) { closeModal(); S.st = { ...S.st, ...r, installed: false }; S.job = null; drawOut(); }
  };
}
