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
  const state = { printer: printers[0]?.id ?? "other", opts: null, machine: "", fileSettings: projectSettings,
    tune: blankTune(), more: false, saving: false };
  let tuning = { settings: [], groups: [], profiles: [] };
  const loadTuning = async () => { tuning = await api("/api/slicer/tuning").catch(() => tuning); };

  const fetchOpts = async () => {
    const q = state.printer !== "other" ? `printer_id=${state.printer}` : `machine=${encodeURIComponent(state.machine)}`;
    state.opts = await act(() => api(`/api/slicer/options?${q}`));
    if (state.opts && state.printer !== "other") state.machine = state.opts.machine;
    if (state.opts) state.tune = tuneFrom(state.opts, tuning.profiles);
    if (state.opts?.bed) view?.setBed(state.opts.bed);
    draw();
  };

  const types = () => [...new Set((state.opts?.filaments || []).map((f) => f.type).filter(Boolean))]
    .sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  const rank = (x) => { const i = ["PLA", "PETG", "ABS", "ASA", "TPU", "PA", "PC"].indexOf(x); return i < 0 ? 99 : i; };

  function draw() {
    const o = state.opts;
    const tn = state.tune;
    const fil = o?.filaments.find((f) => f.name === o.filament);
    const ftype = state.ftype || fil?.type || "PLA";
    const ofType = (o?.filaments || []).filter((f) => f.type === ftype);
    const levels = o?.levels || {};
    const lvKeys = ["fast", "normal", "fine"].filter((k) => levels[k]);
    const level = lvKeys.find((k) => levels[k] === o?.process);
    const custom = o && !level ? o.processes.find((p) => p.name === o.process) : null;
    const changed = tuneSummary(tn);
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
        <div class="field"><label>${t("Quality")}</label>${lvKeys.length > 1
          ? segmented("sl-level", [...lvKeys.map((k) => [k, LEVELS[k]()]), ...(custom ? [["custom", custom.label]] : [])], level || "custom")
          : qualitySelect(o)}</div>
        <div class="field"><label for="sl-type">${t("Filament")}</label><div class="sl-fil">
          <select id="sl-type" aria-label="${t("Filament type")}">${types().map((x) => `<option ${x === ftype ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>
          <select id="sl-fil" aria-label="${t("Filament profile")}">${ofType.map((f) => `<option value="${esc(f.name)}" ${f.name === o.filament ? "selected" : ""}>${esc(f.label)}</option>`).join("")}</select></div>
          ${o.filament ? spoolHint(o, ftype) : ""}</div>
        ${/\.3mf$/i.test(file.filename) ? "" : `<div class="field"><label for="sl-copies">${t("Copies on the plate")}</label>${counter("sl-copies", state.copies || 1, 1, 50)}</div>`}
        ${tuning.profiles.length ? `<div class="field"><label for="sl-prof">${t("My settings")}</label><select id="sl-prof">
          <option value="">${t("None")}</option>${tuning.profiles.map((p) => `<option value="${esc(p.id)}" ${p.id === tn.profile ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>` : ""}
        <details class="more sl-more" id="sl-more" ${state.more ? "open" : ""}><summary>${t("More settings")}${changed ? ` <span class="hint">· ${esc(changed)}</span>` : ""}</summary>
          ${moreHtml(o, tn)}</details>` : ""}
      <div class="btn-row end"><button type="button" class="btn ghost" id="sl-cancel">${t("Cancel")}</button>
        <button class="btn primary" id="sl-go" ${(o?.machine || state.fileSettings) ? "" : "disabled"}>${icon("layers")}${t("Slice")}</button></div>
      ${o?.output === "3mf" ? `<p class="hint">${t("Makes a .gcode.3mf for Bambu Lab.")}</p>` : ""}</form>`;
    wireCounters(body);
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
    const copies = $("#sl-copies", body);
    if (copies) copies.oninput = () => { state.copies = +copies.value || 1; };
    if (body.querySelector('[data-seg="sl-level"]')) wireSegmented(body, "sl-level", (v) => { if (levels[v]) o.process = levels[v]; draw(); });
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
      o.filament_reason = "manual";
      draw();
    };
    const fl = $("#sl-fil", body);
    if (fl) fl.onchange = () => { o.filament = fl.value; o.filament_reason = "manual"; draw(); };
    const pr = $("#sl-proc", body);
    if (pr) pr.onchange = () => { o.process = pr.value; draw(); };
    const prof = $("#sl-prof", body);
    if (prof) prof.onchange = () => {
      const p = tuning.profiles.find((x) => x.id === prof.value);
      state.tune = p ? { ...blankTune(), ...pick(p, TUNE_KEYS), extra: { ...(p.extra || {}) }, profile: p.id } : blankTune();
      draw();
    };
    const more = $("#sl-more", body);
    if (more) { more.ontoggle = () => { state.more = more.open; }; wireMore(more, o); }
    $("#sl-form", body).onsubmit = async (e) => {
      e.preventDefault();
      const copies = +($("#sl-copies", body)?.value || 1);
      if (viewState && !viewState.fits) return toast(t("Too big for the plate"), "err");
      const place = viewState?.changed && copies === 1 ? { m: viewState.m, c: viewState.c } : null;
      const tn = state.tune;
      const req = { file_id: file.id, printer_id: state.printer === "other" ? null : state.printer,
        machine: o?.machine || "", process: o?.process || "", filament: $("#sl-fil", body)?.value || "",
        supports: tn.supports, infill: tn.infill, walls: tn.walls, brim: tn.brim, extra: tn.extra, profile: tn.profile || "",
        spool_id: o?.spool?.id ?? null,
        copies, place, use_file_settings: !!state.fileSettings };
      const j = await act(() => api("/api/slicer/jobs", { method: "POST", body: req }));
      if (j) progress(j);
    };
  }

  // "More settings": the simple overrides, the full quality list, OrcaSlicer's settings by group, any other key, save as mine
  function moreHtml(o, tn) {
    const known = new Set(tuning.settings.map((x) => x.key));
    const others = Object.entries(tn.extra).filter(([k]) => !known.has(k));
    return `<div class="sl-more-body">
      ${o.machines.length > 1 ? `<div class="field"><label for="sl-mach">${t("Nozzle")}</label><select id="sl-mach">${o.machines.map((m) =>
        `<option value="${esc(m.name)}" ${m.name === o.machine ? "selected" : ""}>${esc(m.label)}</option>`).join("")}</select></div>` : ""}
      <div class="field"><label>${t("Supports")}</label>${segmented("sl-sup", [["off", t("None")], ["auto", t("From the plate")], ["everywhere", t("Everywhere")]], tn.supports)}</div>
      <div class="two"><div class="field"><label for="sl-infill">${t("Infill")}</label>${numInput("sl-infill", tn.infill, 0, 100, "%")}</div>
        <div class="field"><label for="sl-walls">${t("Walls")}</label>${numInput("sl-walls", tn.walls, 1, 20, "")}</div></div>
      <div class="field"><label>${t("Brim")}</label>${segmented("sl-brim", [["auto", t("Auto")], ["on", t("Yes")], ["off", t("No")]], tn.brim)}</div>
      ${o.levels && Object.keys(o.levels).length > 1 ? `<div class="field"><label for="sl-proc">${t("Quality profile")}</label>${qualitySelect(o)}</div>` : ""}
      ${tuning.groups.map((g) => `<details class="more sl-group"><summary>${esc(t(g))}${groupCount(g, tn) ? ` <span class="hint">· ${groupCount(g, tn)}</span>` : ""}</summary><div class="sl-grid">
        ${tuning.settings.filter((x) => x.group === g).map((x) => settingField(x, tn.extra[x.key])).join("")}</div></details>`).join("")}
      <details class="more sl-group" ${others.length ? "open" : ""}><summary>${t("Other OrcaSlicer settings")}</summary>
        <p class="hint">${t("Any setting by its OrcaSlicer name, e.g. wall_generator = arachne.")}</p>
        ${others.map(([k, v]) => `<div class="sl-kv"><code>${esc(k)}</code><span>${esc(v)}</span>
          <button type="button" class="btn ghost icon-only sm" data-rm="${esc(k)}" aria-label="${t("Remove")}">${icon("x")}</button></div>`).join("")}
        <div class="sl-kv-add"><input id="sl-key" placeholder="${t("Setting name")}" autocomplete="off" spellcheck="false">
          <input id="sl-val" placeholder="${t("Value")}" autocomplete="off" spellcheck="false">
          <button type="button" class="btn sm" id="sl-add">${t("Add")}</button></div></details>
      ${state.saving ? `<div class="sl-kv-add"><input id="sl-pname" placeholder="${t("Name, e.g. Strong parts")}" maxlength="60" value="${esc(tuning.profiles.find((p) => p.id === tn.profile)?.name || "")}">
          <button type="button" class="btn sm primary" id="sl-psave">${t("Save")}</button></div>`
        : `<div class="btn-row"><button type="button" class="btn sm ghost" id="sl-save">${t("Save as my settings")}</button>
          ${hasTune(tn) ? `<button type="button" class="btn sm ghost" id="sl-reset">${t("Use the defaults")}</button>` : ""}</div>`}</div>`;
  }

  function wireMore(box, o) {
    const tn = state.tune;
    const touched = () => {      // a changed value is no longer the saved set; keep the closed line up to date
      tn.profile = "";
      const ps = $("#sl-prof", body);
      if (ps) ps.value = "";
      const c = tuneSummary(tn);
      box.querySelector("summary").innerHTML = `${t("More settings")}${c ? ` <span class="hint">· ${esc(c)}</span>` : ""}`;
    };
    wireSegmented(box, "sl-sup", (v) => { tn.supports = v; touched(); });
    wireSegmented(box, "sl-brim", (v) => { tn.brim = v; touched(); });
    const num = (id, key) => { const el = $(`#${id}`, box); el.oninput = () => { tn[key] = el.value === "" ? null : +el.value; touched(); }; };
    num("sl-infill", "infill");
    num("sl-walls", "walls");
    box.querySelectorAll("[data-key]").forEach((el) => el.onchange = el.oninput = () => {
      if (el.value === "") delete tn.extra[el.dataset.key]; else tn.extra[el.dataset.key] = el.value;
      touched();
    });
    box.querySelectorAll("[data-rm]").forEach((b) => b.onclick = () => { delete tn.extra[b.dataset.rm]; touched(); draw(); });
    const add = $("#sl-add", box);
    if (add) add.onclick = () => {
      const k = $("#sl-key", box).value.trim(), v = $("#sl-val", box).value.trim();
      if (!/^[a-z][a-z0-9_]{1,63}$/.test(k)) return toast(t("Use the setting's OrcaSlicer name, like wall_loops"), "err");
      if (!v) return $("#sl-val", box).focus();
      tn.extra[k] = v; touched(); draw();
    };
    const sv = $("#sl-save", box);
    if (sv) sv.onclick = () => { state.saving = true; draw(); setTimeout(() => $("#sl-pname", body)?.focus(), 0); };
    const rs = $("#sl-reset", box);
    if (rs) rs.onclick = () => { state.tune = blankTune(); draw(); };
    const ps = $("#sl-psave", box);
    if (ps) ps.onclick = async () => {
      const name = $("#sl-pname", box).value.trim();
      if (!name) return $("#sl-pname", box).focus();
      const same = tuning.profiles.find((p) => p.name.toLowerCase() === name.toLowerCase());
      const data = { name, ...pick(tn, TUNE_KEYS), extra: tn.extra };
      const p = await act(() => api(same ? `/api/slicer/profiles/${same.id}` : "/api/slicer/profiles",
        { method: same ? "PUT" : "POST", body: data }), t("Saved"));
      if (!p) return;
      await loadTuning();
      state.tune.profile = p.id;
      state.saving = false;
      draw();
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

  const groupCount = (g, tn) => tuning.settings.filter((x) => x.group === g && tn.extra[x.key] != null).length;

  await loadTuning();
  if (state.printer === "other") draw(); else fetchOpts();
}

// ---------------------------------------------------------------- own settings (helpers for the dialog)
const TUNE_KEYS = ["supports", "infill", "walls", "brim"];
const LEVELS = { fast: () => t("Fast"), normal: () => t("Normal"), fine: () => t("Fine") };
const blankTune = () => ({ supports: "off", infill: null, walls: null, brim: "auto", extra: {}, profile: "" });
const pick = (o, keys) => Object.fromEntries(keys.map((k) => [k, o[k] ?? null]));
const hasTune = (tn) => tn.supports !== "off" || tn.infill != null || tn.walls != null || tn.brim !== "auto" || Object.keys(tn.extra).length > 0;

/** What the dialog starts with: the printer's last choices, or the saved set used last time. */
function tuneFrom(o, profiles) {
  const p = o.profile && profiles.find((x) => x.id === o.profile);
  const src = p || o;
  return { ...blankTune(), ...pick(src, TUNE_KEYS), supports: src.supports || "off", brim: src.brim || "auto",
    extra: { ...(src.extra || {}) }, profile: p ? p.id : "" };
}

/** "supports, 25% infill, 3 more" for the closed "More settings" line. */
function tuneSummary(tn) {
  const bits = [];
  if (tn.supports !== "off") bits.push(t("supports"));
  if (tn.infill != null) bits.push(t("{n}% infill", { n: tn.infill }));
  if (tn.walls != null) bits.push(t("{n} walls", { n: tn.walls }));
  if (tn.brim === "on") bits.push(t("brim"));
  if (tn.brim === "off") bits.push(t("no brim"));
  const n = Object.keys(tn.extra).length;
  if (n) bits.push(t("{n} more", { n }));
  return bits.join(", ");
}

/** One plain line: which filament profile is used and why (the maker's own, or generic and why). */
function spoolHint(o, ftype) {
  const sp = o.spool;
  const prof = (o.filaments || []).find((f) => f.name === o.filament);
  const name = `<strong>${esc(prof?.label || o.filament || "")}</strong>`;
  const generic = /^generic/i.test(o.filament || "");
  const maker = esc(sp?.brand || "");
  const why = o.filament_reason;
  let text;
  if (why === "manual") text = t("Uses {profile}, your own choice.", { profile: name });
  else if (sp && why === "spool_chosen") text = t("Uses {profile}, which you chose for this filament before.", { profile: name });
  else if (sp && !generic) text = t("Uses {profile} from {maker}, made for the spool in the printer.", { profile: name, maker });
  else if (sp && sp.brand) text = t("Uses {profile} because OrcaSlicer doesn't know {maker}.", { profile: name, maker });
  else if (sp) text = t("Uses {profile} because the spool has no maker.", { profile: name });
  else if (why === "printer_spool") text = t("Uses {profile}, the printer read the Bambu spool.", { profile: name });
  else if (why === "printer_type") text = t("Uses {profile} because the printer says {type} but not the maker.", { profile: name, type: esc(ftype) });
  else if (why === "last_time") text = t("Uses {profile}, like last time on this printer.", { profile: name });
  else text = t("Uses {profile}. Add the spool under Filament to get the maker's own profile.", { profile: name });
  const temp = sp && generic && sp.extruder_temp && why !== "manual" ? ` ${t("Nozzle {temp} °C from the spool.", { temp: sp.extruder_temp })}` : "";
  const dot = sp?.color_hex ? `<i class="sl-dot" style="background:${esc(sp.color_hex)}"></i>` : "";
  return `<p class="hint sl-spool">${dot}<span>${text}${temp}</span></p>`;
}

const qualitySelect = (o) => `<select id="sl-proc" aria-label="${t("Quality profile")}">${o.processes.map((p) =>
  `<option value="${esc(p.name)}" ${p.name === o.process ? "selected" : ""}>${esc(p.label)}</option>`).join("")}</select>`;

const numInput = (id, v, min, max, unit) => `<span class="sl-pct"><input id="${id}" type="number" min="${min}" max="${max}" inputmode="numeric" value="${v ?? ""}" placeholder="${t("Default")}">${unit ? `<span>${unit}</span>` : ""}</span>`;

function settingField(x, v) {
  const id = `sl-x-${x.key}`;
  const label = `<label for="${id}">${esc(t(x.label))}</label>`;
  if (x.kind === "choice" || x.kind === "bool") {
    const opts = x.kind === "bool" ? [["1", t("On")], ["0", t("Off")]] : x.choices.map(([cv, cl]) => [cv, cv === cl ? cl : t(cl)]);
    return `<div class="field">${label}<select id="${id}" data-key="${esc(x.key)}"><option value="">${t("Default")}</option>${opts.map(([cv, cl]) =>
      `<option value="${esc(cv)}" ${String(v) === cv ? "selected" : ""}>${esc(cl)}</option>`).join("")}</select></div>`;
  }
  return `<div class="field">${label}<span class="sl-pct"><input id="${id}" data-key="${esc(x.key)}" type="number" step="${x.kind === "int" ? 1 : "any"}"
    ${x.min != null ? `min="${x.min}"` : ""} ${x.max != null ? `max="${x.max}"` : ""} inputmode="decimal" value="${esc(v ?? "")}" placeholder="${t("Default")}">${x.unit ? `<span>${esc(x.unit)}</span>` : ""}</span></div>`;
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
        ${st.installed ? `<div id="sl-profs"></div>` : ""}
        <details class="sl-adv"><summary>${t("Use another OrcaSlicer")}</summary>
          <form class="form" id="sl-pathf"><div class="field"><label for="sl-path">${t("Path to orca-slicer")}</label>
            <input id="sl-path" value="${esc(st.path)}" placeholder="/usr/bin/orca-slicer"></div>
            <div class="btn-row"><button class="btn sm">${t("Save")}</button></div></form></details></section>`;
      if (!st.installed) drawInstall($("#sl-inst", el), st, draw);
      const profs = $("#sl-profs", el);
      if (profs) drawProfiles(profs);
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

/** Settings → Slicer: the saved setting sets ("My settings"), with delete. They are made in the slice dialog. */
async function drawProfiles(box) {
  const tu = await api("/api/slicer/tuning").catch(() => null);
  if (!tu?.profiles?.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<h3 class="sl-sub">${t("My settings")}</h3><ul class="sl-profs-list">${tu.profiles.map((p) => `<li>
    <div><strong>${esc(p.name)}</strong><span class="hint">${esc(tuneSummary(p) || t("Defaults"))}</span></div>
    <button class="btn sm ghost" data-del="${esc(p.id)}">${t("Delete")}</button></li>`).join("")}</ul>`;
  box.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => {
    if (await act(() => api(`/api/slicer/profiles/${b.dataset.del}`, { method: "DELETE" }).then(() => true), t("Deleted"))) drawProfiles(box);
  });
}
