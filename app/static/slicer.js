// Slicing in the app with OrcaSlicer: the slice dialog (opened from the library) and the "Slicer" card on Settings.
// Server: app/slicer (/api/slicer/...). Live job updates arrive as "slicer.update" on the WebSocket.
import "./lang/da/slicer.js";
import { t } from "./i18n.js";
import { $, act, api, esc, icon, toast } from "./ui.js";
import { moduleOn, onMessage, printersList } from "./store.js";
import { registerSettingsSection } from "./extensions.js";
import { counter, openModal, segmented, wireCounters, wireSegmented } from "./queue-common.js";
import { layerView, plateView } from "./viewer3d.js";

export const MODEL_FILE = /\.(stl|obj|step|stp|3mf)$/i;
export const slicerOn = () => moduleOn("slicer");
/** Can this library file be sliced here? (a 3D model, or a .3mf project without G-code) */
export const sliceable = (f) => slicerOn() && !f.sliced && MODEL_FILE.test(f.filename || "");

let open = null;                 // the dialog's job listener while it is open
const watching = new Set();      // jobs started in this browser: tell when they finish if the dialog is closed

onMessage("slicer.update", (m) => {
  const j = m.job;
  if (open) open(j);
  if (!watching.has(j.id) || open) return;
  if (j.status === "done") { watching.delete(j.id); toast(t("{name} is sliced", { name: j.file_name }), "ok"); }
  if (j.status === "failed") { watching.delete(j.id); toast(`${j.file_name}: ${j.error}`, "err"); }
});

const fmtMm = (s) => s ? s.map((v) => Math.round(v)).join(" × ") + " mm" : "";
/** Files the layer view can show: plain G-code and sliced Bambu .gcode.3mf. */
export const hasLayers = (f) => slicerOn() && f.sliced && /\.(gcode|3mf)$/i.test(f.filename || "");
const VIEWABLE = /\.(stl|obj)$/i;

/** A sliced file layer by layer, in its own window. */
export function layersDialog(f) {
  let v = null;
  const { el } = openModal(`<div class="sl-dialog"><h2>${esc(f.name)}</h2><div class="sl-view sl-view-lg" id="sl-lv"></div></div>`,
    { wide: true, onClose: () => v?.destroy() });
  layerView($("#sl-lv", el), { fileId: f.id }).then((x) => { v = x; });
}

export const modelFacts = (f) => f.model?.size_mm ? [`<span>${icon("box")}${fmtMm(f.model.size_mm)}</span>`] : [];

// ---------------------------------------------------------------- the dialog
export async function sliceDialog(file, { onDone, openFile } = {}) {
  const st = await act(() => api("/api/slicer/status"));
  if (!st) return;
  const viewable = st.installed && VIEWABLE.test(file.filename);
  let view = null, viewState = null, alive = true;
  const { el, close } = openModal(`<div class="sl-dialog"><h2>${t("Slice {name}", { name: esc(file.name) })}</h2>
      <div class="${viewable ? "sl-cols" : ""}">${viewable ? `<div class="sl-view" id="sl-view"></div>` : ""}<div id="sl-body"></div></div></div>`,
    { wide: viewable, onClose: () => { open = null; alive = false; view?.destroy(); } });
  const body = $("#sl-body", el);
  if (!st.installed) return drawInstall(body, st, () => { close(); sliceDialog(file, { onDone, openFile }); });
  const viewBox = $("#sl-view", el);
  if (viewable) {
    plateView(viewBox, { url: `/api/library/files/${file.id}/download`, name: file.filename, bed: null,
      onChange: (s) => { viewState = s; } })
      .then((v) => { if (!alive) return v.destroy(); view = v; if (state.opts?.bed) v.setBed(state.opts.bed); })
      .catch(() => { viewBox.innerHTML = `<p class="v3d-wait">${t("Can't show this model")}</p>`; });
  }

  const printers = printersList().filter((p) => (p.capabilities || []).includes("print"));
  const projectSettings = /\.3mf$/i.test(file.filename) && !!file.printer_model;
  const state = { printer: printers[0]?.id ?? "other", opts: null, machine: "", fileSettings: projectSettings };

  const fetchOpts = async () => {
    const q = state.printer !== "other" ? `printer_id=${state.printer}` : `machine=${encodeURIComponent(state.machine)}`;
    state.opts = await act(() => api(`/api/slicer/options?${q}`));
    if (state.opts && state.printer !== "other") state.machine = state.opts.machine;
    if (state.opts?.bed) view?.setBed(state.opts.bed);
    draw();
  };

  const types = () => [...new Set((state.opts?.filaments || []).map((f) => f.type).filter(Boolean))]
    .sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  const rank = (x) => { const i = ["PLA", "PETG", "ABS", "ASA", "TPU", "PA", "PC"].indexOf(x); return i < 0 ? 99 : i; };

  function draw() {
    const o = state.opts;
    const fil = o?.filaments.find((f) => f.name === o.filament);
    const ftype = state.ftype || fil?.type || "PLA";
    const ofType = (o?.filaments || []).filter((f) => f.type === ftype);
    body.innerHTML = `<form class="form" id="sl-form">
      <div class="field"><label for="sl-printer">${t("Printer")}</label>
        <select id="sl-printer">${printers.map((p) => `<option value="${p.id}" ${String(p.id) === String(state.printer) ? "selected" : ""}>${esc(p.name)}${p.model ? ` · ${esc(p.model)}` : ""}</option>`).join("")}
          <option value="other" ${state.printer === "other" ? "selected" : ""}>${t("Another printer…")}</option></select></div>
      ${state.printer === "other" ? `<div class="field"><label for="sl-machine">${t("Printer model")}</label>
        <input id="sl-machine" list="sl-machines" value="${esc(state.machine)}" placeholder="${t("E.g. Bambu Lab P1S or Prusa MK4")}" autocomplete="off">
        <datalist id="sl-machines"></datalist></div>` : ""}
      ${projectSettings ? `<label class="sl-check"><input type="checkbox" id="sl-own" ${state.fileSettings ? "checked" : ""}> ${t("Use the settings saved in the file")}</label>` : ""}
      ${o && !o.machine && state.printer !== "other" ? `<div class="alert warn">${icon("alert")}<span>${t("No OrcaSlicer profile fits this printer's model. Choose “Another printer…” and pick the model.")}</span></div>` : ""}
      ${o?.machine && !state.fileSettings ? `
        <div class="two">${o.machines.length > 1 ? `<div class="field"><label for="sl-mach">${t("Nozzle")}</label><select id="sl-mach">${o.machines.map((m) =>
          `<option value="${esc(m.name)}" ${m.name === o.machine ? "selected" : ""}>${esc(m.label)}</option>`).join("")}</select></div>` : ""}
        <div class="field"><label for="sl-proc">${t("Quality")}</label><select id="sl-proc">${o.processes.map((p) =>
          `<option value="${esc(p.name)}" ${p.name === o.process ? "selected" : ""}>${esc(p.label)}</option>`).join("")}</select></div></div>
        <div class="field"><label for="sl-type">${t("Filament")}</label><div class="sl-fil">
          <select id="sl-type" aria-label="${t("Filament type")}">${types().map((x) => `<option ${x === ftype ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>
          <select id="sl-fil" aria-label="${t("Filament profile")}">${ofType.map((f) => `<option value="${esc(f.name)}" ${f.name === o.filament ? "selected" : ""}>${esc(f.label)}</option>`).join("")}</select></div></div>
        <div class="field"><label>${t("Supports")}</label>${segmented("sl-sup", [["off", t("None")], ["auto", t("From the plate")], ["everywhere", t("Everywhere")]], o.supports || "off")}</div>
        <div class="two"><div class="field"><label for="sl-infill">${t("Infill")}</label><span class="sl-pct"><input id="sl-infill" type="number" min="0" max="100" inputmode="numeric" value="${o.infill ?? ""}" placeholder="${t("Default")}"><span>%</span></span></div>
        ${/\.3mf$/i.test(file.filename) ? "" : `<div class="field"><label for="sl-copies">${t("Copies on the plate")}</label>${counter("sl-copies", 1, 1, 50)}</div>`}</div>` : ""}
      <div class="btn-row end"><button type="button" class="btn ghost" id="sl-cancel">${t("Cancel")}</button>
        <button class="btn primary" id="sl-go" ${(o?.machine || state.fileSettings) ? "" : "disabled"}>${icon("layers")}${t("Slice")}</button></div>
      ${o?.output === "3mf" ? `<p class="hint">${t("Makes a .gcode.3mf for Bambu Lab.")}</p>` : ""}</form>`;
    wireCounters(body);
    const pick = body.querySelector('[data-seg="sl-sup"]') ? wireSegmented(body, "sl-sup") : () => "off";
    $("#sl-cancel", body).onclick = close;
    $("#sl-printer", body).onchange = (e) => { state.printer = e.target.value === "other" ? "other" : +e.target.value; state.ftype = null;
      if (state.printer === "other") { state.opts = null; draw(); } else fetchOpts(); };
    const own = $("#sl-own", body);
    if (own) own.onchange = () => { state.fileSettings = own.checked; draw(); };
    const mi = $("#sl-machine", body);
    if (mi) {
      let tm = null;
      mi.oninput = () => { clearTimeout(tm); tm = setTimeout(async () => {
        const hits = await api(`/api/slicer/machines?q=${encodeURIComponent(mi.value)}`).catch(() => []);
        $("#sl-machines", body).innerHTML = hits.map((h) => `<option value="${esc(h.name)}">`).join("");
        if (hits.some((h) => h.name === mi.value)) { state.machine = mi.value; fetchOpts(); }
      }, 200); };
      if (!state.machine) setTimeout(() => mi.focus(), 0);
    }
    const mach = $("#sl-mach", body);
    if (mach) mach.onchange = async () => {
      state.opts = await act(() => api(`/api/slicer/options?machine=${encodeURIComponent(mach.value)}${state.printer !== "other" ? `&printer_id=${state.printer}` : ""}`));
      if (state.opts?.bed) view?.setBed(state.opts.bed);
      draw();
    };
    const ty = $("#sl-type", body);
    if (ty) ty.onchange = () => {
      state.ftype = ty.value;
      const list = o.filaments.filter((f) => f.type === ty.value);
      o.filament = (list.find((f) => f.own && /generic/i.test(f.name)) || list.find((f) => f.own) || list.find((f) => /generic/i.test(f.name)) || list[0] || {}).name;
      draw();
    };
    const fl = $("#sl-fil", body);
    if (fl) fl.onchange = () => { o.filament = fl.value; };
    const pr = $("#sl-proc", body);
    if (pr) pr.onchange = () => { o.process = pr.value; };
    $("#sl-form", body).onsubmit = async (e) => {
      e.preventDefault();
      const inf = $("#sl-infill", body)?.value;
      const copies = +($("#sl-copies", body)?.value || 1);
      if (viewState && !viewState.fits) return toast(t("Too big for the plate"), "err");
      const place = viewState?.changed && copies === 1 ? { m: viewState.m, c: viewState.c } : null;
      const req = { file_id: file.id, printer_id: state.printer === "other" ? null : state.printer,
        machine: o?.machine || "", process: $("#sl-proc", body)?.value || "", filament: $("#sl-fil", body)?.value || "",
        supports: pick() || "off", infill: inf === "" || inf == null ? null : +inf, copies, place,
        use_file_settings: !!state.fileSettings };
      const j = await act(() => api("/api/slicer/jobs", { method: "POST", body: req }));
      if (j) progress(j);
    };
  }

  function progress(j) {
    watching.add(j.id);
    const show = (j) => {
      if (j.status === "done") {
        watching.delete(j.id);
        body.innerHTML = `<div class="alert ok">${icon("check")}<span>${t("Done. The sliced file is in the library next to the model.")}</span></div>
          <div class="btn-row end"><button class="btn ghost" id="sl-close">${t("Close")}</button>
          <button class="btn primary" id="sl-open">${t("Open the sliced file")}</button></div>`;
        $("#sl-close", body).onclick = close;
        $("#sl-open", body).onclick = () => { close(); openFile && openFile(j.result_id); };
        onDone && onDone(j);
        if (viewBox && j.result_id) {     // the plate view becomes the sliced result, layer by layer
          view?.destroy();
          view = null;
          viewBox.innerHTML = "";
          layerView(viewBox, { fileId: j.result_id }).then((v) => { if (!alive) return v.destroy(); view = v; });
        }
        return;
      }
      if (j.status === "failed" || j.status === "cancelled") {
        watching.delete(j.id);
        body.innerHTML = `<div class="alert warn">${icon("alert")}<span>${esc(j.error || t("Cancelled"))}</span></div>
          <div class="btn-row end"><button class="btn ghost" id="sl-close">${t("Close")}</button><button class="btn primary" id="sl-again">${t("Try again")}</button></div>`;
        $("#sl-close", body).onclick = close;
        $("#sl-again", body).onclick = draw;
        return;
      }
      const pct = j.status === "waiting" ? 0 : Math.max(3, j.percent || 0);
      body.innerHTML = `<p>${j.status === "waiting" ? t("Waiting for the slice before it…") : t("Slicing…")} <span class="hint">${esc(j.message || "")}</span></p>
        <div class="bar sl-bar"><i style="width:${pct}%"></i></div>
        <p class="hint">${t("You can close this window. The file shows up in the library when it is done.")}</p>
        <div class="btn-row end"><button class="btn ghost" id="sl-stop">${t("Stop")}</button><button class="btn" id="sl-hide">${t("Close")}</button></div>`;
      $("#sl-hide", body).onclick = close;
      $("#sl-stop", body).onclick = () => api(`/api/slicer/jobs/${j.id}`, { method: "DELETE" }).catch(() => {});
    };
    open = (u) => { if (u.id === j.id) show(u); };
    show(j);
    // in case an update was missed (e.g. the connection dropped), ask now and then
    const poll = setInterval(async () => {
      if (!open) return clearInterval(poll);
      const u = await api(`/api/slicer/jobs/${j.id}`).catch(() => null);
      if (u && open) open(u);
      if (!u || ["done", "failed", "cancelled"].includes(u.status)) clearInterval(poll);
    }, 4000);
  }

  if (state.printer === "other") draw(); else fetchOpts();
}

// ---------------------------------------------------------------- installing
function drawInstall(box, st, then) {
  const draw = (st) => {
    const ins = st.install || {};
    if (ins.running) {
      const label = ins.step === "unpack" ? t("Unpacking…") : t("Downloading… {p}%", { p: ins.percent || 0 });
      box.innerHTML = `<p>${label}</p><div class="bar sl-bar"><i style="width:${ins.step === "unpack" ? 100 : ins.percent || 2}%"></i></div>`;
      return setTimeout(async () => draw(await api("/api/slicer/status").catch(() => st)), 1000);
    }
    if (st.installed) { toast(t("OrcaSlicer is installed"), "ok"); return then && then(); }
    box.innerHTML = `<p>${t("Slicing uses OrcaSlicer, a free slicer. It isn't installed on this computer yet.")}</p>
      ${ins.error ? `<div class="alert warn">${icon("alert")}<span>${esc(ins.error)}</span></div>` : ""}
      ${st.can_install ? `<p class="hint">${t("Downloads about {mb} MB from OrcaSlicer's official releases. It takes a few minutes.", { mb: st.download_mb })}</p>
        <div class="btn-row end"><button class="btn primary" id="sl-install">${icon("download")}${t("Install OrcaSlicer")}</button></div>`
        : `<div class="alert warn">${icon("alert")}<span>${esc(st.reason)}</span></div>`}`;
    const b = $("#sl-install", box);
    if (b) b.onclick = async () => { const r = await act(() => api("/api/slicer/install", { method: "POST" })); if (r) draw(r); };
  };
  draw(st);
}

// ---------------------------------------------------------------- Settings → Slicer
registerSettingsSection({
  id: "slicer", order: 30, module: "slicer",
  render(el) {
    const draw = async () => {
      const st = await api("/api/slicer/status").catch(() => null);
      if (!st) return;
      const where = { own: t("Installed by the app"), path: t("Found on this computer"), custom: t("Your own path"), flatpak: "Flatpak" }[st.kind] || "";
      el.innerHTML = `<section class="card pad-lg sl-set"><div class="sl-head"><strong>${t("Slicer")}</strong>
          ${st.installed ? `<span class="badge st-ready">${icon("check")}OrcaSlicer ${esc(st.version || "")}</span>` : `<span class="badge st-idle">${t("Not installed")}</span>`}</div>
        <p class="hint">${st.installed ? esc(where) : t("Slice STL, 3MF, OBJ and STEP files from the library with OrcaSlicer.")}</p>
        <div id="sl-inst"></div>
        <div class="btn-row" id="sl-acts">${st.installed ? `<button class="btn sm" id="sl-test">${icon("check")}${t("Test slicing")}</button>
          ${st.kind === "own" ? `<button class="btn sm ghost" id="sl-rm">${t("Remove")}</button>` : ""}` : ""}</div>
        <div id="sl-res"></div>
        <details class="sl-adv"><summary>${t("Use another OrcaSlicer")}</summary>
          <form class="form" id="sl-pathf"><div class="field"><label for="sl-path">${t("Path to orca-slicer")}</label>
            <input id="sl-path" value="${esc(st.path)}" placeholder="/usr/bin/orca-slicer"></div>
            <div class="btn-row"><button class="btn sm">${t("Save")}</button></div></form></details></section>`;
      if (!st.installed) drawInstall($("#sl-inst", el), st, draw);
      const test = $("#sl-test", el);
      if (test) test.onclick = async () => {
        test.disabled = true;
        $("#sl-res", el).innerHTML = `<p class="hint"><span class="spinner"></span> ${t("Slicing a test cube…")}</p>`;
        const r = await act(() => api("/api/slicer/test", { method: "POST" }));
        test.disabled = false;
        $("#sl-res", el).innerHTML = !r ? "" : r.ok
          ? `<div class="alert ok">${icon("check")}<span>${t("It works. A test cube took {s} s.", { s: r.seconds })}</span></div>`
          : `<div class="alert warn">${icon("alert")}<div><p>${esc(r.error)}</p>${r.missing?.length ? `<p>${t("Missing on this computer:")} <code>${r.missing.map(esc).join(" ")}</code></p>
              <p class="hint">${t("On Raspberry Pi OS, Debian or Ubuntu, run the installer again, or run:")} <code>sudo apt install ${esc(r.packages || "")}</code></p>` : ""}</div></div>`;
      };
      const rm = $("#sl-rm", el);
      if (rm) rm.onclick = async () => { if (await act(() => api("/api/slicer/install", { method: "DELETE" }).then(() => true), t("Removed"))) draw(); };
      $("#sl-pathf", el).onsubmit = async (e) => {
        e.preventDefault();
        if (await act(() => api("/api/slicer/path", { method: "PUT", body: { path: $("#sl-path", el).value.trim() } }), t("Saved"))) draw();
      };
    };
    draw();
  },
});
