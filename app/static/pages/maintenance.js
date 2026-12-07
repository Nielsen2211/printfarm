// Maintenance: reminders after print hours / prints / days, maintenance mode (printer takes no new prints) and a log.
// Also adds a dashboard section, a printer drawer section and a card line. API: /api/maintenance/...
import "../lang/da/maintenance.js";
import { registerPage } from "../router.js";
import { registerDashboardSection, registerPrinterCardNote, registerPrinterSection } from "../extensions.js";
import { LOCALE, t } from "../i18n.js";
import { $, $$, act, api, confirmModal, emptyState, esc, icon, pageHead, toast } from "../ui.js";
import { onMessage, store, subscribe } from "../store.js";
import { closeModal, openModal, statTile } from "../modal.js";
import { EVENT_LABEL } from "./notify.js";

EVENT_LABEL.maintenance_due = [t("Maintenance due"), t("When a printer needs cleaning, oil or a check.")];

let ov = null;            // last /api/maintenance/overview
let loading = null;
const listeners = new Set();

function load() {
  if (loading) return loading;
  loading = api("/api/maintenance/overview").then((d) => { ov = d; listeners.forEach((fn) => fn()); })
    .catch(() => {}).finally(() => { loading = null; });
  return loading;
}
let lt = null;
onMessage("maintenance.update", () => { if (!listeners.size) return; clearTimeout(lt); lt = setTimeout(load, 250); });

// ---------------------------------------------------------------- formatting
const num = (v, d = 0) => Number(v).toLocaleString(LOCALE, { maximumFractionDigits: d });
const ST = { due: "failed", soon: "paused", ok: "success" };

/** "every 200 print hours or 30 days" */
export function everyText(task) {
  const parts = [];
  if (task.every_hours) parts.push(t("{n} print hours", { n: num(task.every_hours) }));
  if (task.every_jobs) parts.push(task.every_jobs === 1 ? t("1 print") : t("{n} prints", { n: num(task.every_jobs) }));
  if (task.every_days) parts.push(task.every_days === 1 ? t("1 day") : t("{n} days", { n: num(task.every_days) }));
  return t("Every {what}", { what: parts.join(` ${t("or")} `) });
}

function amount(unit, v) {
  const n = Math.abs(v);
  if (unit === "hours") return n < 1 ? t("less than 1 print hour") : t("{n} print hours", { n: num(n) });
  if (unit === "jobs") return Math.round(n) === 1 ? t("1 print") : t("{n} prints", { n: num(n) });
  return n < 1 ? t("less than a day") : Math.round(n) === 1 ? t("1 day") : t("{n} days", { n: num(n) });
}

/** "Due in 12 print hours" / "Overdue by 3 days" */
export function whenText(task) {
  const nx = task.next;
  if (!nx || nx.unit == null) return "";
  if (nx.left <= 0) return nx.left === 0 ? t("Due now") : t("Overdue by {what}", { what: amount(nx.unit, nx.left) });
  return t("Due in {what}", { what: amount(nx.unit, nx.left) });
}

const doneAgo = (task) => {
  const d = (Date.now() / 1000 - task.last_done_at) / 86400;
  return d < 1 ? t("done today") : t("done {n} days ago", { n: num(Math.floor(d)) });
};

const pct = (task) => Math.min(100, Math.round(task.progress * 100));

// ---------------------------------------------------------------- shared actions
async function markDone(task, printerName) {
  const box = openModal(`<h2>${icon("check")} ${esc(t(task.name))}</h2>
    <p class="muted">${esc(printerName || "")}${task.how ? ` · ${esc(t(task.how))}` : ""}</p>
    <form class="form" id="mdone"><div class="field"><label for="mnote">${t("Note")} <span class="faint">(${t("optional")})</span></label>
      <input id="mnote" maxlength="1000" placeholder="${esc(t("E.g. used the oil from the accessory box"))}"></div>
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button>
      <button class="btn success" type="submit">${icon("check")}${t("Mark as done")}</button></div></form>`);
  $("[data-x]", box).onclick = closeModal;
  $("#mdone", box).onsubmit = async (e) => {
    e.preventDefault();
    if (await act(() => api(`/api/maintenance/tasks/${task.id}/done`, { method: "POST", body: { note: $("#mnote", box).value } }), t("Done. The counter starts again."))) {
      closeModal(); load();
    }
  };
}

async function quickDone(id) {
  if (await act(() => api(`/api/maintenance/tasks/${id}/done`, { method: "POST", body: { note: "" } }), t("Done. The counter starts again."))) load();
}

function startMode(printerId, name) {
  const box = openModal(`<h2>${icon("wrench")} ${t("Start maintenance on {name}", { name: esc(name) })}</h2>
    <p class="muted">${t("The printer takes no new prints from the queue until you finish. A print that is running now finishes normally.")}</p>
    <form class="form" id="mmode"><div class="field"><label for="mnote">${t("What are you doing?")} <span class="faint">(${t("optional")})</span></label>
      <input id="mnote" maxlength="300" placeholder="${esc(t("E.g. new nozzle, cleaning the rods"))}"></div>
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button>
      <button class="btn primary" type="submit">${icon("wrench")}${t("Start maintenance")}</button></div></form>`);
  $("[data-x]", box).onclick = closeModal;
  $("#mmode", box).onsubmit = async (e) => {
    e.preventDefault();
    if (await act(() => api(`/api/maintenance/printers/${printerId}/mode`, { method: "POST", body: { on: true, note: $("#mnote", box).value } }),
      t("{name} is in maintenance", { name }))) { closeModal(); load(); }
  };
}

async function finishMode(printerId, name) {
  const d = await act(() => api(`/api/maintenance/printers/${printerId}`));
  if (!d) return;
  const todo = d.task_list.filter((x) => x.status !== "ok");
  const rest = d.task_list.filter((x) => x.status === "ok");
  const row = (x, on) => `<label class="toggle-row"><span class="ti st-${ST[x.status]}">${icon("wrench")}</span>
    <div><strong>${esc(t(x.name))}</strong><p>${esc(whenText(x))}</p></div>
    <span class="switch"><input type="checkbox" data-t="${x.id}" ${on ? "checked" : ""}><span></span></span></label>`;
  const box = openModal(`<h2>${icon("check")} ${t("Finish maintenance on {name}", { name: esc(name) })}</h2>
    <p class="muted">${t("Tick what you did. Those counters start again, and the printer goes back in the queue.")}</p>
    <div class="panel toggle-list" style="max-height:52vh;overflow:auto">${todo.map((x) => row(x, true)).join("")}${rest.map((x) => row(x, false)).join("")}</div>
    <div class="btn-row end" style="margin-top:1rem"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button>
      <button class="btn success" id="mfin">${icon("check")}${t("Printer is ready again")}</button></div>`, { wide: true });
  $("[data-x]", box).onclick = closeModal;
  $("#mfin", box).onclick = async () => {
    const ids = $$("[data-t]", box).filter((i) => i.checked).map((i) => +i.dataset.t);
    if (await act(() => api(`/api/maintenance/printers/${printerId}/mode`, { method: "POST", body: { on: false, note: d.mode_note, done_task_ids: ids } }),
      t("{name} is ready again", { name }))) { closeModal(); load(); }
  };
}

function editTask(printerId, task) {
  const v = task || { name: "", how: "", every_hours: null, every_jobs: null, every_days: 30 };
  const f = (k) => v[k] ?? "";
  const box = openModal(`<h2>${icon(task ? "edit" : "plus")} ${task ? t("Edit task") : t("New maintenance task")}</h2>
    <form class="form" id="mtask" novalidate>
      <div class="field"><label for="tn">${t("What needs doing")}</label><input id="tn" required maxlength="120" value="${esc(task ? t(v.name) : "")}" placeholder="${esc(t("E.g. Replace the nozzle"))}"></div>
      <div class="field"><label for="th">${t("How")} <span class="faint">(${t("optional")})</span></label><input id="th" maxlength="1000" value="${esc(task ? t(v.how) : "")}"></div>
      <p class="hint" style="margin:0">${t("Remind me after whichever comes first. Leave a box empty to not use it.")}</p>
      <div class="two" style="grid-template-columns:repeat(3,minmax(0,1fr))">
        <div class="field"><label for="eh">${t("Print hours")}</label><input id="eh" type="number" min="0" step="1" value="${f("every_hours")}"></div>
        <div class="field"><label for="ej">${t("Prints")}</label><input id="ej" type="number" min="0" step="1" value="${f("every_jobs")}"></div>
        <div class="field"><label for="ed">${t("Days")}</label><input id="ed" type="number" min="0" step="1" value="${f("every_days")}"></div></div>
      <div class="field"><label for="ago">${t("Last done")}</label>
        <select id="ago"><option value="">${task ? t("Keep as it is") : t("Today")}</option><option value="0">${t("Today")}</option>
          <option value="7">${t("About a week ago")}</option><option value="30">${t("About a month ago")}</option>
          <option value="90">${t("About 3 months ago")}</option><option value="365">${t("Never / don't know")}</option></select></div>
      <div class="btn-row">${task ? `<button type="button" class="btn danger-ghost" id="tdel">${icon("trash")}${t("Delete")}</button>` : ""}<span class="spacer"></span>
        <button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn primary" type="submit">${t("Save")}</button></div>
    </form>`);
  $("[data-x]", box).onclick = closeModal;
  $("#tdel", box)?.addEventListener("click", async () => {
    if (!(await confirmModal(t("Delete this task?"), t("The reminder is removed. The log keeps what was done."), t("Delete"), true))) return;
    if (await act(() => api(`/api/maintenance/tasks/${task.id}`, { method: "DELETE" }), t("Deleted"))) { closeModal(); load(); }
  });
  $("#mtask", box).onsubmit = async (e) => {
    e.preventDefault();
    if (!e.target.reportValidity()) return;
    const n = (id) => { const x = $(id, box).value; return x === "" ? null : Number(x); };
    const ago = $("#ago", box).value;
    const nameIn = $("#tn", box).value.trim(), howIn = $("#th", box).value.trim();
    const body = {
      // keep the English source text when the translated preset text was left unchanged
      name: task && nameIn === t(v.name) ? v.name : nameIn,
      how: task && howIn === t(v.how) ? v.how : howIn,
      every_hours: n("#eh"), every_jobs: n("#ej"), every_days: n("#ed"),
      last_done_days_ago: ago === "" ? null : Number(ago),
    };
    const r = await act(() => task ? api(`/api/maintenance/tasks/${task.id}`, { method: "PUT", body })
      : api(`/api/maintenance/printers/${printerId}/tasks`, { method: "POST", body }), t("Saved"));
    if (r) { closeModal(); load(); }
  };
}

async function addFromList(printerId, name) {
  const d = await act(() => api(`/api/maintenance/printers/${printerId}/presets`));
  if (!d) return;
  const row = (x) => `<label class="toggle-row"><span class="ti">${icon("wrench")}</span>
    <div><strong>${esc(t(x.name))}</strong><p>${esc(everyText(x))}${x.added ? ` · ${t("already added")}` : ""}</p></div>
    <span class="switch"><input type="checkbox" data-k="${x.preset}" ${x.added ? "disabled checked" : ""}><span></span></span></label>`;
  const box = openModal(`<h2>${icon("plus")} ${t("Add tasks to {name}", { name: esc(name) })}</h2>
    <p class="muted">${t("Recommended for {family}. You can change the intervals afterwards.", { family: esc(t(d.family)) })}</p>
    <div class="panel toggle-list" style="max-height:50vh;overflow:auto">${d.recommended.map(row).join("")}
      ${d.other.length ? `<div class="toggle-row" style="background:var(--bg-2)"><div><strong>${t("Other tasks")}</strong></div></div>${d.other.map(row).join("")}` : ""}</div>
    <div class="btn-row" style="margin-top:1rem"><button class="btn ghost" id="own">${icon("edit")}${t("Write your own")}</button><span class="spacer"></span>
      <button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn primary" id="addp">${t("Add")}</button></div>`, { wide: true });
  $("[data-x]", box).onclick = closeModal;
  $("#own", box).onclick = () => editTask(printerId, null);
  $("#addp", box).onclick = async () => {
    const keys = $$("[data-k]", box).filter((i) => i.checked && !i.disabled).map((i) => i.dataset.k);
    const all = [...d.recommended, ...d.other];
    for (const k of keys) {
      const x = all.find((y) => y.preset === k);
      await act(() => api(`/api/maintenance/printers/${printerId}/tasks`, { method: "POST", body: x }));
    }
    closeModal(); load();
    if (keys.length) toast(keys.length === 1 ? t("1 task added") : t("{n} tasks added", { n: keys.length }), "ok");
  };
}

function hoursBefore(pr) {
  const box = openModal(`<h2>${icon("clock")} ${t("Print hours before Spoolmill")}</h2>
    <p class="muted">${t("If {name} printed before you added it here, type about how many hours. It only changes the total, not the reminders.", { name: esc(pr.name) })}</p>
    <form class="form" id="mh"><div class="field"><label for="hh">${t("Print hours")}</label><input id="hh" type="number" min="0" step="1" value="${Math.round(pr.hours_offset || 0)}"></div>
    <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn primary" type="submit">${t("Save")}</button></div></form>`);
  $("[data-x]", box).onclick = closeModal;
  $("#mh", box).onsubmit = async (e) => {
    e.preventDefault();
    if (await act(() => api(`/api/maintenance/printers/${pr.printer_id}`, { method: "PUT", body: { hours_offset: Number($("#hh", box).value || 0) } }), t("Saved"))) { closeModal(); load(); }
  };
}

// ---------------------------------------------------------------- page
let view = { printer: null };

registerPage({
  id: "maintenance", title: "Maintenance", icon: "wrench", order: 86, module: "maintenance",
  match: /^maintenance(?:\/(\d+))?$/,
  render(main, [pid]) {
    view.printer = pid ? +pid : null;
    showAll = false;
    main.innerHTML = pageHead(t("Maintenance"), t("Spoolmill counts print hours and prints on every printer, and tells you when it is time to clean, oil or check something."))
      + `<div id="mbody"><div class="empty"><span class="spinner"></span></div></div>`;
    const draw = () => { if ($("#mbody")) drawPage($("#mbody")); };
    listeners.add(draw);
    const unsub = subscribe(() => {});  // printers are drawn from the overview; nothing live per second
    load();
    return () => { listeners.delete(draw); unsub(); };
  },
});

function taskRow(x, pr) {
  return `<div class="todo-item st-${ST[x.status]}" data-task="${x.id}" data-p="${pr.printer_id}">
    <span class="ti">${icon(x.status === "ok" ? "check" : "wrench")}</span>
    <div class="txt" data-edit="${x.id}" title="${esc(t("Edit"))}"><strong>${esc(t(x.name))}</strong>
      <span>${esc(whenText(x))} · ${esc(everyText(x))} · ${esc(doneAgo(x))}</span>
      <div class="bar" style="margin-top:.4rem;max-width:22rem"><i style="width:${pct(x)}%"></i></div></div>
    <button class="btn sm ${x.status === "ok" ? "ghost" : "success"}" data-done="${x.id}">${icon("check")}${t("Done")}</button></div>`;
}

let showAll = false;

function modeButton(p) {
  return p.mode ? `<button class="btn sm success" data-fin="${p.printer_id}">${icon("check")}${t("Finish maintenance")}</button>`
    : `<button class="btn sm" data-mode="${p.printer_id}">${icon("wrench")}${t("Start maintenance")}</button>`;
}

function printerCard(p) {
  const top = p.task_list.slice(0, 3);
  const state = p.mode ? "offline" : p.due ? "failed" : p.soon ? "paused" : "success";
  const label = p.mode ? t("In maintenance") : p.due ? (p.due === 1 ? t("1 task due") : t("{n} tasks due", { n: p.due }))
    : p.soon ? t("Soon") : t("All good");
  return `<article class="card m-card st-${state}">
    <div class="m-head"><div style="min-width:0"><a class="pname" href="#/maintenance/${p.printer_id}">${esc(p.name)}</a>
      <div class="faint">${esc([p.model, t("{n} print hours", { n: num(p.hours_total) })].filter(Boolean).join(" · "))}</div></div>
      <span class="badge st-${state}">${icon(p.mode ? "wrench" : p.due ? "alert" : p.soon ? "clock" : "check")}${esc(label)}</span></div>
    ${p.mode && p.mode_note ? `<p class="muted" style="margin:.2rem 0 .6rem">${esc(p.mode_note)}</p>` : ""}
    <div class="m-list">${top.length ? top.map((x) => `<div class="m-row st-${ST[x.status]}" data-edit="${x.id}" title="${esc(t("Edit"))}">
        <div class="row" style="justify-content:space-between;gap:.6rem"><span class="m-name">${esc(t(x.name))}</span><span class="faint m-when">${esc(whenText(x))}</span></div>
        <div class="bar"><i style="width:${pct(x)}%"></i></div></div>`).join("")
      : `<p class="muted" style="margin:0">${t("No reminders for this printer.")}</p>`}</div>
    <div class="btn-row" style="margin-top:.9rem">${modeButton(p)}<span class="spacer"></span>
      <a class="btn sm ghost" href="#/maintenance/${p.printer_id}">${p.task_list.length ? t("All {n} tasks", { n: p.task_list.length }) : t("Add tasks")}${icon("chevron")}</a></div>
  </article>`;
}

function printerDetail(p) {
  return `<div class="section-head"><h2>${esc(p.name)}</h2>
      <span class="meta">${esc([p.model, t(p.family)].filter(Boolean).join(" · "))} · ${t("{n} print hours", { n: num(p.hours_total) })}</span>
      ${p.mode ? `<span class="badge st-offline">${icon("wrench")}${t("In maintenance")}</span>` : ""}<span class="spacer"></span>
      <button class="btn sm ghost" data-hours="${p.printer_id}">${icon("clock")}${t("Hours before Spoolmill")}</button>
      <button class="btn sm ghost" data-add="${p.printer_id}">${icon("plus")}${t("Add task")}</button>${modeButton(p)}</div>
    ${p.mode && p.mode_note ? `<div class="alert info" style="margin-bottom:.8rem">${icon("wrench")}<span>${esc(p.mode_note)}</span></div>` : ""}
    ${p.task_list.length ? `<div class="panel todo">${p.task_list.map((x) => taskRow(x, p)).join("")}</div>`
      : `<div class="card"><p class="muted" style="margin:0 0 .8rem">${t("No reminders for this printer.")}</p><button class="btn sm primary" data-add="${p.printer_id}">${icon("plus")}${t("Add recommended tasks")}</button></div>`}`;
}

function drawPage(el) {
  if (!ov) return;
  const ps = ov.printers;
  if (!ps.length) {
    el.innerHTML = emptyState({ art: icon("wrench", "lg"), title: t("No printers yet"), text: t("Add a printer, and Spoolmill suggests the maintenance it needs."),
      actions: `<a class="btn primary" href="#/printers/new">${icon("plus")}${t("Add printer")}</a>` });
    return;
  }
  const c = ov.counts;
  const hours = ps.reduce((a, p) => a + p.hours_total, 0);
  const todo = ps.flatMap((p) => p.task_list.filter((x) => x.status !== "ok").map((x) => ({ x, p })))
    .sort((a, b) => b.x.progress - a.x.progress);
  const one = view.printer ? ps.find((p) => p.printer_id === view.printer) : null;
  const todoShown = one ? todo.filter((r) => r.p.printer_id === one.printer_id) : todo;
  const MAX = 8;
  el.innerHTML = `
    ${one ? `<div class="btn-row" style="margin-bottom:1rem"><a class="btn sm ghost" href="#/maintenance">${icon("back")}${t("All printers")}</a></div>` : ""}
    ${one ? "" : `<div class="stats">
      ${statTile(c.due ? "failed" : "success", c.due ? "alert" : "check", c.due, t("Due now"))}
      ${statTile(c.soon ? "paused" : "idle", "clock", c.soon, t("Due soon"))}
      ${statTile(c.mode ? "offline" : "idle", "wrench", c.mode, t("In maintenance"))}
      ${statTile("printing", "printer", num(hours), t("Print hours in total"))}
    </div>`}
    ${one ? printerDetail(one) : `
    ${todo.length ? `<div class="section-head"><h2>${t("To do")}</h2><span class="meta">${todo.length}</span></div>
      <div class="panel todo">${todoShown.slice(0, showAll ? 999 : MAX).map(({ x, p }) => `<div class="todo-item st-${ST[x.status]}">
        <span class="ti">${icon("wrench")}</span>
        <div class="txt" data-how="${x.id}"><strong>${esc(t(x.name))} · ${esc(p.name)}</strong><span>${esc(whenText(x))}${x.how ? ` · ${esc(t(x.how))}` : ""}</span></div>
        <button class="btn sm success" data-done="${x.id}">${icon("check")}${t("Done")}</button></div>`).join("")}
        ${todo.length > MAX && !showAll ? `<div class="todo-item"><div class="txt"><span>${t("{n} more", { n: todo.length - MAX })}</span></div><button class="btn sm" id="mall">${t("See all")}</button></div>` : ""}</div>`
    : `<div class="alert ok" style="margin-top:1.2rem">${icon("check")}<span>${t("All printers are up to date. Nice!")}</span></div>`}
    <div class="section-head" style="margin-top:1.8rem"><h2>${t("Printers")}</h2><span class="meta">${ps.length}</span></div>
    <div class="m-grid">${ps.map(printerCard).join("")}</div>`}
    ${one ? "" : `<div class="section-head" style="margin-top:2rem"><h2>${t("Settings")}</h2></div>
    <div class="panel toggle-list">
      <label class="toggle-row"><span class="ti">${icon("layers")}</span><div><strong>${t("Pause the queue on a printer while maintenance is overdue")}</strong>
        <p>${t("Off: you only get a reminder. On: the printer takes no new prints until you mark the task done.")}</p></div>
        <span class="switch"><input type="checkbox" data-set="block_overdue" ${ov.settings.block_overdue ? "checked" : ""}><span></span></span></label>
      <label class="toggle-row"><span class="ti">${icon("sparkles")}</span><div><strong>${t("Add recommended tasks to new printers")}</strong>
        <p>${t("Based on the printer model (Bambu Lab, Prusa, Klipper/Voron and others).")}</p></div>
        <span class="switch"><input type="checkbox" data-set="auto_add" ${ov.settings.auto_add ? "checked" : ""}><span></span></span></label>
    </div>
    <p class="hint" style="margin-top:.8rem">${t("Intervals are suggestions from the makers' maintenance guides for a printer that prints most days. Click a task to change it.")}</p>`}
    <div id="mlog"></div>`;
  const byId = new Map(ps.flatMap((p) => p.task_list.map((x) => [x.id, { x, p }])));
  $$("[data-done]", el).forEach((b) => b.onclick = (e) => { e.stopPropagation(); const r = byId.get(+b.dataset.done); markDone(r.x, r.p.name); });
  $$("[data-edit]", el).forEach((b) => b.onclick = () => { const r = byId.get(+b.dataset.edit); editTask(r.p.printer_id, r.x); });
  $$("[data-how]", el).forEach((b) => b.onclick = () => { const r = byId.get(+b.dataset.how); editTask(r.p.printer_id, r.x); });
  $$("[data-add]", el).forEach((b) => b.onclick = () => { const p = ps.find((x) => x.printer_id === +b.dataset.add); addFromList(p.printer_id, p.name); });
  $$("[data-mode]", el).forEach((b) => b.onclick = () => { const p = ps.find((x) => x.printer_id === +b.dataset.mode); startMode(p.printer_id, p.name); });
  $$("[data-fin]", el).forEach((b) => b.onclick = () => { const p = ps.find((x) => x.printer_id === +b.dataset.fin); finishMode(p.printer_id, p.name); });
  $$("[data-hours]", el).forEach((b) => b.onclick = () => hoursBefore(ps.find((x) => x.printer_id === +b.dataset.hours)));
  $("#mall", el)?.addEventListener("click", () => { showAll = true; drawPage(el); });
  $$("[data-set]", el).forEach((i) => i.onchange = () => act(() => api("/api/maintenance/settings", { method: "PUT", body: { [i.dataset.set]: i.checked } }), t("Saved")).then(load));
  drawLog($("#mlog", el));
}

async function drawLog(el) {
  const rows = await api(`/api/maintenance/log?limit=15${view.printer ? `&printer_id=${view.printer}` : ""}`).catch(() => []);
  if (!el.isConnected || !rows.length) return;
  el.innerHTML = `<div class="section-head" style="margin-top:2rem"><h2>${t("Done lately")}</h2></div>
    <div class="panel"><div class="table-wrap"><table><thead><tr><th>${t("When")}</th><th>${t("Printer")}</th><th>${t("Task")}</th><th>${t("Note")}</th><th class="num">${t("Print hours")}</th></tr></thead>
    <tbody>${rows.map((r) => `<tr><td>${new Date(r.done_at * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" })}</td>
      <td>${esc(r.printer_name)}</td><td>${esc(t(r.name))}</td><td class="muted">${esc(r.note)}</td><td class="num">${r.hours_total != null ? num(r.hours_total) : "–"}</td></tr>`).join("")}</tbody></table></div></div>`;
}

// ---------------------------------------------------------------- dashboard
registerDashboardSection({
  id: "maintenance", order: 15, module: "maintenance",
  render(el) {
    const draw = () => {
      if (!el.isConnected || !ov) return;
      const mode = ov.printers.filter((p) => p.mode);
      const due = ov.printers.filter((p) => !p.mode && p.due).map((p) => ({ p, tasks: p.task_list.filter((x) => x.status === "due") }));
      if (!mode.length && !due.length) { el.innerHTML = ""; return; }
      const MAX = 5;
      el.innerHTML = `<div class="section-head"><h2>${icon("wrench")} ${t("Maintenance")}</h2><span class="meta">${mode.length + due.length}</span><span class="spacer"></span>
          <a class="btn sm ghost" href="#/maintenance">${t("Open maintenance")}${icon("chevron")}</a></div>
        <div class="panel todo">
        ${mode.map((p) => `<div class="todo-item st-offline"><span class="ti">${icon("wrench")}</span>
          <div class="txt"><strong>${t("{name} is in maintenance", { name: esc(p.name) })}</strong><span>${esc(p.mode_note || t("Takes no new prints until you finish."))}</span></div>
          <button class="btn sm success" data-fin="${p.printer_id}">${icon("check")}${t("Finish")}</button></div>`).join("")}
        ${due.slice(0, MAX).map(({ p, tasks }) => tasks.length === 1
          ? `<div class="todo-item st-failed"><span class="ti">${icon("wrench")}</span>
            <div class="txt"><strong>${esc(t(tasks[0].name))} · ${esc(p.name)}</strong><span>${esc(whenText(tasks[0]))}</span></div>
            <button class="btn sm success" data-done="${tasks[0].id}">${icon("check")}${t("Done")}</button></div>`
          : `<div class="todo-item st-failed"><span class="ti">${icon("wrench")}</span>
            <div class="txt"><strong>${t("{name}: {n} maintenance tasks", { name: esc(p.name), n: tasks.length })}</strong><span>${esc(tasks.map((x) => t(x.name)).join(", "))}</span></div>
            <a class="btn sm" href="#/maintenance/${p.printer_id}">${t("Show")}</a></div>`).join("")}
        ${due.length > MAX ? `<div class="todo-item"><div class="txt"><span>${t("{n} more", { n: due.length - MAX })}</span></div><a class="btn sm" href="#/maintenance">${t("See all")}</a></div>` : ""}</div>`;
      const byId = new Map(due.flatMap(({ p, tasks }) => tasks.map((x) => [x.id, { x, p }])));
      $$("[data-done]", el).forEach((b) => b.onclick = () => { const r = byId.get(+b.dataset.done); markDone(r.x, r.p.name); });
      $$("[data-fin]", el).forEach((b) => b.onclick = () => { const p = mode.find((x) => x.printer_id === +b.dataset.fin); finishMode(p.printer_id, p.name); });
    };
    listeners.add(draw);
    // the printers' live summary changes when something becomes due: refresh then
    let last = "";
    const unsub = subscribe(() => {
      const key = JSON.stringify([...store.printers.values()].map((p) => p.maintenance && [p.maintenance.mode, p.maintenance.due]));
      if (key !== last) { last = key; load(); }
    });
    load();
    return () => { listeners.delete(draw); unsub(); };
  },
});

// ---------------------------------------------------------------- printer card and drawer
registerPrinterCardNote({
  id: "maintenance", order: 2, module: "maintenance",
  render(p) {
    const m = p.maintenance;
    if (!m) return "";
    if (m.mode) return `<div class="q-cardnext m-note">${icon("wrench")}<span><b>${t("In maintenance")}</b>${m.mode_note ? ` · ${esc(m.mode_note)}` : ""}</span></div>`;
    if (m.due) return `<div class="q-cardnext m-note due">${icon("wrench")}<span>${t("Maintenance")}: <b>${esc(t(m.due_names[0] || ""))}</b>${m.due > 1 ? ` +${m.due - 1}` : ""}</span></div>`;
    return "";
  },
});

registerPrinterSection({
  id: "maintenance", order: 30, module: "maintenance",
  render(p) {
    const m = p.maintenance;
    if (!m) return "";
    const nx = m.next;
    return `<div class="dsec"><h3>${t("Maintenance")}</h3>
      ${m.mode ? `<div class="alert info" style="margin-bottom:.7rem">${icon("wrench")}<span><b>${t("In maintenance")}</b>${m.mode_note ? `: ${esc(m.mode_note)}` : ""}. ${t("Takes no new prints until you finish.")}</span></div>` : ""}
      ${(m.due_tasks || []).map((x) => `<div class="row" style="gap:.6rem;margin-bottom:.5rem"><span class="badge st-failed">${icon("wrench")}${t("Due")}</span>
        <strong style="flex:1;min-width:0">${esc(t(x.name))}</strong><button class="btn sm success" data-mdone="${x.id}">${icon("check")}${t("Done")}</button></div>`).join("")}
      ${!m.due && nx ? `<p class="muted" style="margin:0 0 .7rem">${t("Next")}: <b>${esc(t(nx.name))}</b> · ${esc(whenText(nx))}</p>` : ""}
      <p class="faint" style="margin:0 0 .7rem">${t("{n} print hours in total", { n: num(m.hours_total) })}</p>
      <div class="btn-row">${m.mode ? `<button class="btn sm success" data-mfin>${icon("check")}${t("Finish maintenance")}</button>`
        : `<button class="btn sm" data-mstart>${icon("wrench")}${t("Start maintenance")}</button>`}
        <a class="btn sm ghost" href="#/maintenance/${p.id}">${t("All tasks")}${icon("chevron")}</a></div></div>`;
  },
  bind(el, p) {
    $$("[data-mdone]", el).forEach((b) => b.onclick = () => quickDone(+b.dataset.mdone));
    $("[data-mstart]", el)?.addEventListener("click", () => startMode(p.id, p.name));
    $("[data-mfin]", el)?.addEventListener("click", () => finishMode(p.id, p.name));
  },
});
