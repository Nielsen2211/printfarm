// Printer building blocks used by several pages: status text, card, tile, details drawer, add-printer flow.
import { $, $$, act, api, confirmModal, deferWhileTouching, esc, fmtDur, fmtTemp, fmtWhen, icon, ring, toast } from "./ui.js";
import { KIND_INFO, NEEDS, STATUS_ICON, STATUS_LABEL, t, lang } from "./i18n.js";
import { placements, profile, store, subscribe } from "./store.js";
import { bindPrinterSections, printerCardNote, printerSectionsHtml } from "./extensions.js";
import { pictureHtml, printerBrand } from "./pictures.js";
import { canRun, isOwner } from "./role.js";

// ---------------------------------------------------------------- status helpers
/** The status class to show: a "needs you" reason wins over the raw status. */
export const shown = (p) => p.needs || p.display_status;
export const statusLabel = (p) => NEEDS[p.needs]?.label || STATUS_LABEL[p.display_status] || p.display_status;
export const isActive = (p) => ["printing", "paused", "preparing"].includes(p.state.status);
export const canClear = (p) => p.needs === "clear_plate" || p.needs === "failed";

export function statusBadge(p) {
  const s = shown(p);
  return `<span class="badge st-${s}">${icon(STATUS_ICON[s] || "info")}${esc(statusLabel(p))}</span>`;
}

export function bigText(p) {
  const st = p.state;
  if (shown(p) === "printing") return st.remaining_s != null ? fmtDur(st.remaining_s) : `${Math.round(st.progress || 0)}%`;
  return statusLabel(p);
}

/** The printer's explained codes (Bambu HMS/errors) in this browser's language, worst first. */
export function printerAlerts(st) {
  return (st.alerts || []).map((a) => ({ ...a, ...(a[lang] || a.en) }));
}
/** Short text for the printer's problem: the explained title if there is one, else the printer's own message. */
export function errorText(st) {
  const real = printerAlerts(st).find((a) => !a.harmless);
  return real ? real.title : t(st.error || "");
}
function alertsHtml(st, s) {
  const list = printerAlerts(st);
  if (!list.length) return st.error ? `<div class="dsec"><div class="alert ${s === "offline" ? "warn" : ""}">${icon("alert")}<span>${esc(t(st.error))}</span></div></div>` : "";
  return `<div class="dsec pf-alerts">${list.map((a, i) => `<details class="pf-alert sev-${esc(a.severity)}${a.harmless ? " harmless" : ""}" ${i === 0 && !a.harmless ? "open" : ""}>
    <summary>${icon(a.harmless ? "info" : "alert")}<span><strong>${esc(a.title)}</strong><small>${esc(a.code)}</small></span></summary>
    <p>${esc(a.text)}</p>
    ${a.steps?.length ? `<p class="pf-alert-h">${t("What to do")}</p><ol>${a.steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>` : ""}
    ${a.official ? `<p class="hint">${t("Bambu's own text")}: <span lang="en">${esc(a.official)}</span></p>` : ""}
    <a class="hint" href="${esc(a.link)}" target="_blank" rel="noopener">${t("Read more at Bambu Lab")} ↗</a>
  </details>`).join("")}</div>`;
}

function subline(p) {
  const st = p.state, s = shown(p);
  if (s === "printing" && st.remaining_s != null) return `${t("Finished")} ${fmtWhen(st.remaining_s)}`;
  if (s === "offline") return st.error ? errorText(st) : t("No connection");
  if (p.needs) return (p.needs === "paused" || p.needs === "error") && st.error ? errorText(st) : NEEDS[p.needs].help;
  if (s === "ready" || s === "idle") return t("Ready for the next print");
  return st.error ? errorText(st) : "";
}

/** Clear-plate quick button, used on cards, tiles and the to-do list. */
export const clearBtn = (p, cls = "sm") => !canRun() ? "" :
  `<button class="btn success ${cls}" data-clear="${p.id}" title="${t("The plate is cleared")}">${icon("check")}${t("Cleared")}</button>`;

/** "Did it finish?" answer buttons, for a print that ended while the printer was offline. */
export const finishedBtns = (p, cls = "sm") =>
  `<button class="btn success ${cls}" data-finished="${p.id}" data-yes="1">${icon("check")}${t("Yes, it finished")}</button>
  <button class="btn ${cls}" data-finished="${p.id}">${t("No, it stopped")}</button>`;

/** Wire up [data-clear], [data-open], [data-resume], [data-finished] inside el. */
export function bindPrinterActions(el) {
  $$("[data-clear]", el).forEach((b) => b.onclick = (e) => {
    e.stopPropagation();
    act(() => api(`/api/printers/${b.dataset.clear}/clear-plate`, { method: "POST" }));
  });
  $$("[data-resume]", el).forEach((b) => b.onclick = (e) => {
    e.stopPropagation();
    act(() => api(`/api/printers/${b.dataset.resume}/resume`, { method: "POST" }));
  });
  $$("[data-finished]", el).forEach((b) => b.onclick = (e) => {
    e.stopPropagation();
    act(() => api(`/api/printers/${b.dataset.finished}/${b.dataset.yes ? "did-finish" : "did-not-finish"}`, { method: "POST" }));
  });
  $$("[data-open]", el).forEach((b) => {
    b.onclick = (e) => { if (!e.target.closest("button:not([data-open])")) openPrinter(+b.dataset.open); };
    b.onkeydown = (e) => { if (e.key === "Enter" && e.target === b) openPrinter(+b.dataset.open); };
  });
}

// ---------------------------------------------------------------- card & tile
export function printerCard(p) {
  const st = p.state, s = shown(p);
  const showRing = ["printing", "paused"].includes(st.status) && st.progress != null;
  const art = showRing ? ring(st.progress, 64) : `<span class="state-art">${icon(STATUS_ICON[s] || "printer")}</span>`;
  const job = st.job_name && !["ready", "idle", "offline"].includes(s) ? st.job_name : (s === "offline" ? t("No connection") : t("Nothing printing"));
  let action = "";
  if (!canRun()) action = "";
  else if (canClear(p)) action = clearBtn(p);
  else if (p.needs === "paused") action = `<button class="btn sm primary" data-resume="${p.id}">${icon("play")}${t("Resume")}</button>`;
  else if (p.needs === "ask_finished") action = finishedBtns(p);
  return `<article class="card hover pcard st-${s}" data-open="${p.id}" tabindex="0" aria-label="${esc(p.name)}: ${esc(statusLabel(p))}">
    <div class="top">${pictureHtml(p, "sm")}<div><div class="pname">${esc(p.name)}</div>
      <div class="pmeta">${p.model ? `<span class="pmodel">${printerBrand(p)}<span>${esc(p.model)}</span></span>` : ""}${p.group ? `<span>${icon("pin")} ${esc(p.group)}</span>` : ""}</div></div>
      ${statusBadge(p)}</div>
    <div class="mid">${art}<div><div class="job">${esc(job)}</div><div class="when">${esc(subline(p))}</div>${printerCardNote(p)}</div></div>
    <div class="foot"><span class="temps">${icon("thermo")} ${fmtTemp(st.nozzle_temp)} <span class="faint">${t("nozzle")}</span> · ${fmtTemp(st.bed_temp)} <span class="faint">${t("bed")}</span></span>
      <span class="spacer"></span>${action}</div>
  </article>`;
}

export function printerTile(p) {
  const st = p.state, s = shown(p);
  const showBar = ["printing", "paused"].includes(st.status) && st.progress != null;
  const sub = st.job_name && !["ready", "idle"].includes(s) ? st.job_name : (s === "offline" && st.error ? errorText(st) : "");
  return `<div class="tile st-${s}" data-open="${p.id}" role="button" tabindex="0" aria-label="${esc(p.name)}: ${esc(bigText(p))}">
    <div class="r1"><span class="dot"></span><span class="nm">${esc(p.name)}</span><span class="m">${esc(p.model)}</span></div>
    <div class="big">${esc(bigText(p))}</div>
    <div class="job">${esc(sub)}</div>
    ${showBar ? `<div class="bar"><i style="width:${st.progress}%"></i></div>` : ""}
    ${canClear(p) ? `<span class="quick">${clearBtn(p)}</span>` : ""}
  </div>`;
}

// ---------------------------------------------------------------- details drawer
let openId = null, unsub = null, keptFile = null;

export function openPrinter(id) {
  openId = id;
  keptFile = null;
  renderDrawer();
  $("#drawer").classList.add("open");
  $("#drawer").setAttribute("aria-hidden", "false");
  $("#scrim").classList.add("open");
  unsub?.();
  unsub = subscribe(deferWhileTouching(renderDrawer));
  $("#drawer .close")?.focus();
}

export function closePrinter() {
  openId = null;
  unsub?.(); unsub = null;
  $("#drawer").classList.remove("open");
  $("#drawer").setAttribute("aria-hidden", "true");
  $("#scrim").classList.remove("open");
}

function whyNot(p) {
  if (canClear(p)) return t("Clear the plate first.");
  if (p.display_status === "offline") return t("The printer is offline.");
  if (isActive(p)) return t("The printer is busy.");
  if (p.display_status === "error") return t("The printer has an error.");
  return "";
}

function renderDrawer() {
  if (openId == null) return;
  const p = store.printers.get(openId);
  const d = $("#drawer");
  if (!p) return closePrinter();
  if (d.contains(document.activeElement) && document.activeElement.matches("input")) return; // don't disturb typing
  const st = p.state, s = shown(p), caps = new Set(p.capabilities);
  const ams = st.extra?.ams || [];
  const hasJob = st.job_name && !["ready", "idle", "offline"].includes(s);
  d.innerHTML = `
    <div class="drawer-hero st-${s}">
      <button class="btn ghost icon-only close" aria-label="${t("Close")}">${icon("x")}</button>
      <div class="hero-head">${pictureHtml(p, "lg")}<div class="grow"><h2>${esc(p.name)}</h2>
      <div class="row" style="margin-top:.5rem">${statusBadge(p)}<span class="faint pmodel">${printerBrand(p)}${esc([p.model, p.group].filter(Boolean).join(" · "))}</span></div></div></div>
      ${hasJob ? `<div class="row" style="margin-top:1.1rem;gap:1rem">${st.progress != null ? ring(st.progress, 72) : ""}
        <div style="min-width:0"><div style="font-weight:700;font-size:1.05rem">${esc(st.job_name)}</div>
        <div class="muted">${st.remaining_s != null ? `${fmtDur(st.remaining_s)} ${t("left")} · ${t("complete")} ${fmtWhen(st.remaining_s)}` : ""}</div>
        ${st.layer != null && st.total_layers ? `<div class="faint">${t("Layer")} ${st.layer} ${t("of")} ${st.total_layers}</div>` : ""}</div></div>` : ""}
    </div>
    <div class="drawer-body">
      ${alertsHtml(st, s)}
      ${p.needs ? `<div class="dsec"><p style="margin:0 0 .8rem">${esc(NEEDS[p.needs].help)}</p>${!canRun() ? "" : `<div class="btn-row">
        ${canClear(p) ? `<button class="btn success lg" data-a="clear-plate">${icon("check")}${t("The plate is cleared")}</button>` : ""}
        ${p.needs === "paused" && caps.has("resume") ? `<button class="btn primary lg" data-a="resume">${icon("play")}${t("Resume print")}</button>` : ""}
        ${p.needs === "ask_finished" ? `<button class="btn success lg" data-a="did-finish">${icon("check")}${t("Yes, it finished")}</button>
          <button class="btn lg" data-a="did-not-finish">${t("No, it stopped")}</button>` : ""}
      </div>`}</div>` : ""}
      ${printerSectionsHtml(p, true)}
      ${isActive(p) && canRun() ? `<div class="dsec"><h3>${t("Controls")}</h3><div class="btn-row">
        ${caps.has("pause") && st.status === "printing" ? `<button class="btn" data-a="pause">${icon("pause")}${t("Pause")}</button>` : ""}
        ${caps.has("resume") && st.status === "paused" && p.needs !== "paused" ? `<button class="btn primary" data-a="resume">${icon("play")}${t("Resume")}</button>` : ""}
        ${caps.has("cancel") ? `<button class="btn danger-ghost" data-a="cancel">${icon("stop")}${t("Stop print")}</button>` : ""}
      </div></div>` : ""}
      ${caps.has("print") && !isActive(p) && canRun() ? `<div class="dsec"><h3>${t("Start a print")}</h3>
        <label class="drop" id="drop"><input type="file" id="file" accept="${p.accepts.join(",")}">
          ${icon("upload", "lg")}<strong id="drop-text">${t("Choose a file")}</strong><span class="hint">${t("or drag it here")} · ${p.accepts.join(", ")}</span></label>
        <div class="btn-row" style="margin-top:.7rem"><button class="btn primary" id="start" disabled>${icon("play")}${t("Start print")}</button>
        <span class="hint">${esc(p.can_start ? "" : whyNot(p))}</span></div></div>` : ""}
      <div class="dsec dsec-line"><h3>${t("Temperatures")}</h3><div class="temps-line">
        <span>${t("Nozzle")} <b>${fmtTemp(st.nozzle_temp, st.nozzle_target)}</b></span>
        <span>${t("Bed")} <b>${fmtTemp(st.bed_temp, st.bed_target)}</b></span>
        ${st.chamber_temp != null ? `<span>${t("Chamber")} <b>${fmtTemp(st.chamber_temp)}</b></span>` : ""}</div></div>
      ${ams.length ? `<div class="dsec"><h3>${t("Filament in AMS")}</h3><div class="ams">${ams.map((a) =>
        `<span class="spool"><i style="background:${esc(a.color)}"></i>${esc(a.type)}${a.remain >= 0 ? ` · ${a.remain}%` : ""}</span>`).join("")}</div></div>` : ""}
      ${printerSectionsHtml(p)}
      <div class="dsec"><h3>${t("Printer")}</h3><dl class="kv">
        <dt>${t("Type")}</dt><dd>${esc(KIND_INFO[p.kind]?.label || p.kind)}</dd>
        ${p.model ? `<dt>${t("Model")}</dt><dd>${esc(p.model)}</dd>` : ""}
        ${p.group ? `<dt>${t("Placement")}</dt><dd>${esc(p.group)}</dd>` : ""}
        ${printerSectionsHtml(p, false, "facts")}</dl>
        ${isOwner() ? `<div class="btn-row" style="margin-top:.9rem"><a class="btn sm" href="#/printers/${p.id}">${icon("edit")}${t("Edit")}</a>${printerSectionsHtml(p, false, "actions")}</div>` : ""}</div>
    </div>`;

  $(".close", d).onclick = closePrinter;
  bindPrinterSections(d, p);
  $$("[data-a]", d).forEach((b) => b.onclick = async () => {
    const a = b.dataset.a;
    if (a === "cancel" && !(await confirmModal(t("Stop the print?"), t("The print on {name} will be stopped and can't be resumed.", { name: p.name }), t("Stop print"), true))) return;
    act(() => api(`/api/printers/${p.id}/${a}`, { method: "POST" }), a === "clear-plate" ? t("{name} is ready again", { name: p.name }) : null);
  });
  const file = $("#file", d);
  if (file) {
    const start = $("#start", d), drop = $("#drop", d);
    const update = () => {
      start.disabled = !keptFile || !p.can_start;
      $("#drop-text", d).textContent = keptFile ? keptFile.name : t("Choose a file");
    };
    file.onchange = () => { keptFile = file.files[0] || null; update(); };
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); keptFile = e.dataTransfer.files[0] || null; update(); };
    start.onclick = async () => {
      const fd = new FormData();
      fd.append("file", keptFile);
      fd.append("options", "{}");
      start.disabled = true;
      start.innerHTML = `<span class="spinner" style="width:16px;height:16px;border-width:2px"></span>${t("Sending to the printer…")}`;
      const ok = await act(() => api(`/api/printers/${p.id}/print`, { method: "POST", body: fd }), t("Print started on {name}", { name: p.name }));
      if (ok) keptFile = null;
      renderDrawer();
    };
    update();
  }
}

// ---------------------------------------------------------------- add / edit printer
// The add-printer flow lives in add-printer.js; re-exported here so existing imports keep working.
export { addPrinterFlow } from "./add-printer.js";

/** Edit form for an existing printer. */
export function editPrinterForm(el, p, { onDone }) {
  const info = KIND_INFO[p.kind] || KIND_INFO.simulator;
  const places = placements();
  el.innerHTML = `<div class="two" style="grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:1.4rem">
    <form class="card pad-lg form" id="pf" novalidate>
      <div class="two">
        <div class="field"><label for="name">${t("Name")}</label><input id="name" required maxlength="60" value="${esc(p.name)}"></div>
        <div class="field"><label for="model">${t("Model")}</label><input id="model" value="${esc(p.model)}" placeholder="P1S, X1C, Voron 2.4 …"></div>
      </div>
      <div class="field"><label for="group">${t("Placement")} <span class="faint">(${t("optional")})</span></label>
        <input id="group" maxlength="40" value="${esc(p.group)}" placeholder="${t("E.g. Workshop, Garage or Shelf A")}">
        ${places.length ? `<div class="place-chips">${places.map((g) => `<button type="button" class="chip" data-g="${esc(g)}">${icon("pin")}${esc(g)}</button>`).join("")}</div>` : ""}</div>
      <h3 style="margin-top:.4rem">${t("Connection")} · ${esc(info.label)}</h3>
      ${info.fields.map((f) => `<div class="field"><label for="cfg-${f.key}">${esc(f.label)}</label>
        <input id="cfg-${f.key}" data-key="${f.key}" type="${f.secret ? "password" : f.type || "text"}" ${f.required ? "required" : ""} autocomplete="off"
          value="${esc(p.config[f.key] ?? "")}" placeholder="${esc(f.placeholder || "")}">${f.hint ? `<span class="hint">${f.hint}</span>` : ""}</div>`).join("")}
      <label class="row" style="cursor:pointer"><span class="switch"><input type="checkbox" id="enabled" ${p.enabled ? "checked" : ""}><span></span></span>${t("Connected")}</label>
      <div id="test"></div>
      <div class="btn-row"><button type="button" class="btn danger-ghost" id="del">${icon("trash")}${t("Delete")}</button><span class="spacer"></span>
        <button type="button" class="btn" id="testbtn">${icon("wifi")}${t("Test connection")}</button>
        <button class="btn primary" type="submit">${t("Save")}</button></div>
    </form><div></div></div>`;
  $$("[data-g]", el).forEach((b) => b.onclick = () => { $("#group", el).value = b.dataset.g; });
  const config = () => Object.fromEntries($$("[data-key]", el).filter((i) => i.value !== "").map((i) => [i.dataset.key, i.type === "number" ? Number(i.value) : i.value.trim()]));
  $("#testbtn", el).onclick = async () => {
    const box = $("#test", el);
    box.innerHTML = `<div class="test-box"><span class="spinner"></span>${t("Connecting to the printer…")}</div>`;
    let r;
    try { r = await api("/api/printers/test", { method: "POST", body: { kind: p.kind, config: config(), printer_id: p.id } }); }
    catch (e) { r = { ok: false, error: e.message }; }
    box.innerHTML = r.ok ? `<div class="test-box ok">${icon("check")}${t("Connected!")}</div>`
      : `<div class="test-box err">${icon("alert")}<div>${esc(r.error)}${info.tips.length ? `<ul>${info.tips.map((x) => `<li>${x}</li>`).join("")}</ul>` : ""}</div></div>`;
  };
  $("#pf", el).onsubmit = async (e) => {
    e.preventDefault();
    if (!e.target.reportValidity()) return;
    const body = { name: $("#name", el).value, kind: p.kind, model: $("#model", el).value, group: $("#group", el).value,
      position: p.position, enabled: $("#enabled", el).checked, config: config() };
    const r = await act(() => api(`/api/printers/${p.id}`, { method: "PUT", body }), t("Saved"));
    if (r?.id) { store.printers.set(r.id, r); onDone?.(); }
  };
  $("#del", el).onclick = async () => {
    if (!(await confirmModal(t("Delete {name}?", { name: p.name }), t("The printer and its history are removed from Spoolmill. The printer itself is not affected."), t("Delete"), true))) return;
    if (await act(() => api(`/api/printers/${p.id}`, { method: "DELETE" }), t("{name} was deleted", { name: p.name }))) {
      store.printers.delete(p.id); onDone?.();
    }
  };
}

export { toast };
