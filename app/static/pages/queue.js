// Print queue page (#/queue) and the dialogs to add / edit / print now (used by the library too).
import "../lang/da/queue.js";
import { registerPage, go } from "../router.js";
import { t, LOCALE } from "../i18n.js";
import { $, act, api, confirmModal, deferWhileTouching, emptyState, esc, fmtDur, icon, pageHead, toast } from "../ui.js";
import { printersList } from "../store.js";
import { slicerOn } from "../slicer.js";
import { PRIORITY, counter, facts, fmtAt, fmtGrams, isNow, live, openModal, segmented, thumb, wireCounters, wireSegmented } from "../queue-common.js";
import { printerThumb } from "../pictures.js";

registerPage({
  id: "queue", title: "Print queue", icon: "layers", order: 20, module: "queue",
  match: /^queue$/,
  render(main) {
    main.innerHTML = pageHead(t("Print queue"), t("Prints start by themselves when a printer is ready."),
      `<label class="q-auto" title="${t("Auto start")}"><span class="switch"><input type="checkbox" id="q-auto"><span></span></span><span id="q-auto-t"></span></label>
       <a class="btn ghost" href="#/library">${icon("upload")}${t("Library")}</a>
       <button class="btn primary" id="q-add">${icon("plus")}${t("Add to queue")}</button>`) + `
      <div class="stats q-stats" id="q-stats"></div>
      <div class="q-layout"><div><div class="q-list" id="q-list"><div class="empty"><span class="spinner"></span></div></div><div id="q-done"></div></div>
        <aside class="q-side"><div class="card" id="q-next"></div>
          <div class="card" id="q-logcard" hidden><h3 class="q-h3">${t("Recent events")}</h3><div class="q-log" id="q-log"></div></div></aside></div>`;
    $("#q-add").onclick = () => addDialog();
    $("#q-auto").onchange = (e) => act(() => api("/api/queue/settings", { method: "PUT", body: { auto: e.target.checked } }),
      e.target.checked ? t("The queue starts prints by itself again") : t("Auto start is paused"));
    const load = deferWhileTouching(async () => {
      try {
        const [items, status, done, plan] = await Promise.all([
          api("/api/queue/items"), api("/api/queue/status"), api("/api/queue/items?status=done&eta=false"), api("/api/queue/plan?hours=48")]);
        if ($("#q-list")) draw(items, status, done, plan);
      } catch (e) { toast(e.message, "err"); }
    });
    load();
    return live(load);
  },
});

/** A 3D model or a .3mf without G-code: sliced for the printer that gets it (app/slicer/autoslice.py). */
const needsSlicing = (f) => /\.(stl|obj|step|stp)$/i.test(f.ext || f.filename || "") || (/\.3mf$/i.test(f.ext || f.filename || "") && !f.sliced);

let dragId = null;
const stat = (st, ic, v, l, id = "") => `<div class="card stat st-${st}" style="cursor:default"><span class="si">${icon(ic)}</span><span><div class="v" ${id}>${v}</div><div class="l">${l}</div></span></div>`;

function draw(items, status, done, plan) {
  $("#q-auto").checked = status.auto;
  $("#q-auto-t").textContent = status.auto ? t("Auto start") : t("Paused");
  const left = items.reduce((n, i) => n + i.remaining, 0);
  const printing = items.reduce((n, i) => n + i.printing, 0);
  const blocked = items.filter((i) => i.blocked).length;
  const etas = items.filter((i) => ((i.status === "queued" && !i.held) || i.printing) && !i.blocked).map((i) => i.eta);
  const eta = !etas.length ? "–" : etas.some((e) => e == null) ? t("Over 2 days") : fmtAt(Math.max(...etas));
  const next = plan.rounds.find((r) => r.plates.length || r.starts.length || r.attention?.length);
  $("#q-stats").hidden = !items.length && !done.length;
  $("#q-stats").innerHTML =
    stat("ready", "layers", left, left === 1 ? t("prints waiting") : t("prints waiting in the queue")) +
    stat("printing", "printer", printing, t("printing from the queue now")) +
    (blocked && !etas.length ? stat("failed", "alert", blocked, t("can't be printed"))
      : stat("success", "check", `<span class="q-small">${esc(eta)}</span>`, blocked
        ? `${t("everything else is done")} · <strong class="q-bad">${blocked} ${t("can't be printed")}</strong>` : t("everything in the queue is done"))) +
    stat("paused", "hand", `<span class="q-small">${next ? (isNow(next.at) ? t("Now") : esc(fmtAt(next.at))) : "–"}</span>`,
      plan.mode === "rounds" ? t("next round") : t("is your next visit"));

  const list = $("#q-list");
  if (dragId == null) {
    if (!items.length) {
      list.innerHTML = `<div class="panel">${emptyState({ art: "layers", title: t("The queue is empty"),
        text: t("Add files and they start when a printer is ready."),
        actions: `<button class="btn primary" id="q-empty-add">${icon("plus")}${t("Add to queue")}</button><a class="btn ghost" href="#/library">${icon("upload")}${t("Upload files")}</a>` })}</div>`;
      $("#q-empty-add").onclick = () => addDialog();
    } else {
      list.innerHTML = items.map(itemCard).join("");
      wireList(list, items);
    }
  }

  $("#q-done").innerHTML = done.length ? `<details class="q-done-list"><summary>${t("Done")} (${done.length})</summary>
    <div class="panel">${done.slice(0, 50).map((d) => `<div class="q-done-row">${thumb(d.thumbnail_url)}
      <span><strong>${esc(d.name)}</strong> · ${d.done} ${t("pcs")}${d.failed ? ` · ${d.failed} ${t("failed along the way")}` : ""}</span>
      <time>${esc(fmtAt(d.finished_at))}</time></div>`).join("")}
    <div class="btn-row" style="padding:.7rem 1rem"><button class="btn sm ghost" id="q-clear">${icon("trash")}${t("Clear the list")}</button></div></div></details>` : "";
  const clr = $("#q-clear");
  if (clr) clr.onclick = () => act(() => api("/api/queue/clear-done", { method: "POST" }));

  $("#q-next").innerHTML = `<h3 class="q-h3">${plan.mode === "rounds" ? t("Next round") : t("Next time you come by")}</h3>` + (next
    ? `<div class="q-when">${isNow(next.at) ? t("Now") : esc(fmtAt(next.at))}</div>
       <p class="hint">${[next.attention?.length ? `${next.attention.length} ${next.attention.length === 1 ? t("printer to check") : t("printers to check")}` : "",
         next.plates.length ? `${next.plates.length} ${next.plates.length === 1 ? t("plate to clear") : t("plates to clear")}` : "",
         next.starts.length ? `${next.starts.length} ${t("new prints start")}` : ""].filter(Boolean).join(" · ")}</p>
       <a class="btn sm" href="#/plan">${icon("clock")}${t("See the plan")}</a>`
    : `<p class="hint">${t("Nothing planned yet.")}</p><a class="btn sm" href="#/plan">${icon("clock")}${t("Working hours")}</a>`);

  $("#q-logcard").hidden = !status.log.length;
  $("#q-log").innerHTML = status.log.length ? status.log.slice(0, 25).map((l) =>
    `<div class="q-log-${esc(l.kind)}"><time>${esc(new Date(l.at * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }).replace(".", ":"))}</time><span>${esc(l.text)}</span></div>`).join("")
    : `<p class="hint">${t("Here you can see what the queue has started, and if something goes wrong.")}</p>`;
}

const CALM = [t("Waiting for its turn"), t("Waiting for a free printer"), t("Waiting for a plate to be cleared")];

function itemCard(i) {
  const tags = [];
  if (i.priority === 2) tags.push(`<span class="badge st-failed">${icon("alert")}${esc(PRIORITY[2])}</span>`);
  if (i.priority === 1) tags.push(`<span class="badge st-paused">${esc(PRIORITY[1])}</span>`);
  if (i.priority === -1) tags.push(`<span class="tag">${esc(PRIORITY[-1])}</span>`);
  if (i.held) tags.push(`<span class="badge st-paused">${icon("pause")}${t("On hold")}</span>`);
  if (i.printer_name) tags.push(`<span class="tag tag-pic">${printerThumb(i.printer_id)}${esc(i.printer_name)}</span>`);
  if (i.group) tags.push(`<span class="tag">${icon("pin")}${esc(i.group)}</span>`);
  if (i.has_model && (i.filaments || []).filter((f) => f.type).length <= 1) tags.push(`<span class="tag" title="${t("Printers of another model slice it for themselves first.")}">${icon("layers")}${t("Other models slice it")}</span>`);
  if (i.needs_slicing) tags.push(`<span class="tag" title="${t("It is sliced for the printer that gets it.")}">${icon("layers")}${t("Sliced at start")}</span>`);
  if (i.status === "cancelled") tags.push(`<span class="tag">${t("Removed, printer done")}</span>`);
  const meta = facts(i);
  if (i.est_time_s && i.copies > 1) meta[0] = `<span>${icon("clock")}${fmtDur(i.est_time_s)} ${t("per piece")}</span>`;
  if (i.eta) meta.push(`<span>${t("Finished")} <strong>${esc(fmtAt(i.eta))}</strong></span>`);
  if (i.note) meta.push(`<span><em>${esc(i.note)}</em></span>`);
  const pDone = (i.done / i.copies) * 100, pRun = (i.printing / i.copies) * 100;
  const prog = i.copies > 1 || i.done ? `<div class="q-progress"><div class="q-bar"><i class="d" style="width:${pDone}%"></i><i class="r" style="width:${pRun}%"></i></div>
    <span>${i.done} ${t("of")} ${i.copies} ${t("done")}${i.failed ? ` · ${i.failed} ${t("failed")}` : ""}</span></div>` : "";
  const slicing = (i.preparing || []).map((r) => `<span class="badge st-preparing">${icon("layers")}${t("Slicing for {printer}", { printer: esc(r.printer_name) })}</span>`);
  const runs = i.runs.length || slicing.length ? `<div class="q-runs">${i.runs.map((r) => `<span class="badge st-printing badge-pic">${printerThumb(r.printer_id)}${esc(r.printer_name)}${r.progress != null ? ` · ${Math.round(r.progress)}%` : ""}${r.remaining_s ? ` · ${fmtDur(r.remaining_s)}` : ""}</span>`).join("")}${slicing.join("")}</div>` : "";
  const calm = CALM.includes(i.waiting);
  const wait = i.blocked ? `<div class="q-wait bad">${icon("alert")}<span><strong>${t("Can't be printed")}.</strong> ${esc(i.blocked)}</span></div>`
    : i.waiting && i.remaining ? `<div class="q-wait ${calm ? "" : "warn"}">${calm ? "" : icon("alert")}${esc(i.waiting)}</div>` : "";
  const queued = i.status === "queued";
  return `<div class="q-item ${i.held ? "held" : ""} ${i.printing ? "printing" : ""}" data-id="${i.id}" ${queued ? 'draggable="true"' : ""}>
    <div class="q-handle">${queued ? `<button data-mv="-1" aria-label="${t("Move up")}">▲</button><span class="grip" aria-hidden="true">⋮⋮</span><button data-mv="1" aria-label="${t("Move down")}">▼</button>` : ""}</div>
    ${thumb(i.thumbnail_url)}
    <div class="q-main"><div class="q-title"><strong>${esc(i.name)}</strong>${i.copies > 1 ? `<span class="tag">× ${i.copies}</span>` : ""}${tags.join("")}</div>
      ${prog}<div class="q-meta">${meta.join("")}</div>${runs}${wait}</div>
    <div class="q-actions">${queued ? `
      ${i.remaining && !i.blocked ? `<button class="btn sm" data-a="now">${icon("play")}${t("Print now")}</button>` : ""}
      <button class="btn sm ghost" data-a="hold">${i.held ? icon("play") + t("Resume") : icon("pause") + t("Hold")}</button>
      <button class="btn sm ghost" data-a="edit">${icon("edit")}${t("Edit")}</button>` : ""}</div>
  </div>`;
}

function wireList(list, items) {
  const byId = new Map(items.map((i) => [i.id, i]));
  const queuedIds = () => [...list.querySelectorAll(".q-item[draggable]")].map((el) => +el.dataset.id);
  const send = (ids) => act(() => api("/api/queue/order", { method: "POST", body: { ids } }));
  list.querySelectorAll(".q-item").forEach((el) => {
    const it = byId.get(+el.dataset.id);
    el.querySelectorAll("[data-a]").forEach((b) => b.onclick = () => {
      if (b.dataset.a === "edit") editDialog(it);
      if (b.dataset.a === "now") printNowDialog(it);
      if (b.dataset.a === "hold") act(() => api(`/api/queue/items/${it.id}`, { method: "PATCH", body: { held: !it.held } }),
        it.held ? t("Released from hold") : t("Now on hold"));
    });
    el.querySelectorAll("[data-mv]").forEach((b) => b.onclick = () => {
      const ids = queuedIds(), i = ids.indexOf(it.id), j = i + +b.dataset.mv;
      if (j < 0 || j >= ids.length) return;
      [ids[i], ids[j]] = [ids[j], ids[i]];
      send(ids);
    });
    el.addEventListener("dragstart", (e) => { dragId = it.id; el.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
    el.addEventListener("dragend", () => { dragId = null; el.classList.remove("dragging"); list.querySelectorAll(".drop-before").forEach((x) => x.classList.remove("drop-before")); });
    el.addEventListener("dragover", (e) => {
      if (dragId == null) return;
      e.preventDefault();
      list.querySelectorAll(".drop-before").forEach((x) => x.classList.remove("drop-before"));
      el.classList.add("drop-before");
    });
    el.addEventListener("drop", (e) => {
      e.preventDefault();
      const ids = queuedIds().filter((x) => x !== dragId);
      const at = ids.indexOf(it.id);
      ids.splice(at < 0 ? ids.length : at, 0, dragId);
      dragId = null;
      send(ids);
    });
  });
}

// ---------------------------------------------------------------- dialogs
function optionsForm(it, file) {
  const printers = printersList();
  const groups = [...new Set(printers.map((p) => p.group).filter(Boolean))];
  const pin = it.printer_id ? `p:${it.printer_id}` : it.group ? `g:${it.group}` : "";
  const plates = file && file.plates && file.plates.length > 1 && it.id == null;
  return `
    <div class="two">
      <div class="field"><label for="f-copies">${t("Quantity")}</label>${counter("f-copies", it.copies || 1)}<span class="hint" id="f-total"></span></div>
      <div class="field"><label>${t("Priority")}</label>${segmented("prio", [[2, PRIORITY[2]], [1, PRIORITY[1]], [0, PRIORITY[0]], [-1, PRIORITY[-1]]], it.priority ?? 0)}</div>
    </div>
    ${plates ? `<div class="field"><label for="f-plate">${t("Plates")}</label><select id="f-plate">
      <option value="0">${t("All {n} plates", { n: file.plates.length })}</option>
      ${file.plates.map((p) => `<option value="${p.index}">${t("Bed")} ${p.index}${p.est_time_s ? ` · ${fmtDur(p.est_time_s)}` : ""}</option>`).join("")}</select></div>` : ""}
    ${printers.length > 1 ? `<div class="field"><label for="f-pin">${t("Which printers may print it?")}</label><select id="f-pin">
      <option value="">${t("All printers that fit")}</option>
      ${groups.length > 1 ? `<optgroup label="${t("Placement")}">${groups.map((g) => `<option value="g:${esc(g)}" ${pin === `g:${g}` ? "selected" : ""}>${esc(g)}</option>`).join("")}</optgroup>` : ""}
      <optgroup label="${t("Printer")}">${printers.map((p) => `<option value="p:${p.id}" ${pin === `p:${p.id}` ? "selected" : ""}>${esc(p.name)}${p.model ? ` (${esc(p.model)})` : ""}</option>`).join("")}</optgroup>
    </select></div>` : `<input type="hidden" id="f-pin" value="${esc(pin)}">`}
    <div class="field"><label for="f-note">${t("Note")} <span class="hint">(${t("optional")})</span></label>
      <input id="f-note" maxlength="200" value="${esc(it.note || "")}" placeholder="${t("E.g. order 1042 or red colour")}"></div>
    <details class="q-more"><summary>${t("More options")}</summary><div class="form">
      <label class="q-check"><input type="checkbox" id="f-any" ${it.options?.any_model ? "checked" : ""}><span>${t("May print on any printer model")}
        <small>${t("Normally a file is only sent to the printer model it was sliced for.")}</small></span></label>
      <label class="q-check"><input type="checkbox" id="f-color" ${it.options?.match_color ? "checked" : ""}><span>${t("Colour must match")}
        <small>${t("Only printers with the right colour in the AMS get the job.")}</small></span></label>
      <label class="q-check"><input type="checkbox" id="f-held" ${it.held ? "checked" : ""}><span>${t("Put on hold")}
        <small>${t("Stays in the queue but doesn't start until you release it.")}</small></span></label>
    </div></details>`;
}

function readOptions(el, getPrio) {
  const pin = el.querySelector("#f-pin").value;
  return {
    copies: Math.max(1, +el.querySelector("#f-copies").value || 1),
    priority: +getPrio(),
    printer_id: pin.startsWith("p:") ? +pin.slice(2) : null,
    group: pin.startsWith("g:") ? pin.slice(2) : null,
    note: el.querySelector("#f-note").value.trim(),
    held: el.querySelector("#f-held").checked,
    options: { ...(el.querySelector("#f-any").checked ? { any_model: true } : {}), ...(el.querySelector("#f-color").checked ? { match_color: true } : {}) },
  };
}

function wireTotal(el, file) {
  const upd = () => {
    const n = +el.querySelector("#f-copies").value || 1;
    const plateSel = el.querySelector("#f-plate");
    let time = file?.est_time_s, grams = file?.filament_g;
    if (plateSel && file?.plates?.length) {
      const ps = +plateSel.value ? file.plates.filter((p) => p.index === +plateSel.value) : file.plates;
      time = ps.reduce((a, p) => a + (p.est_time_s || 0), 0);
      grams = ps.reduce((a, p) => a + (p.filament_g || 0), 0);
    }
    const parts = [];
    if (time) parts.push(`${fmtDur(time * n)} ${t("print time")}`);
    if (grams) parts.push(fmtGrams(grams * n));
    el.querySelector("#f-total").textContent = (n > 1 || plateSel) && parts.length ? `${t("Total")} ${parts.join(" · ")}` : "";
  };
  el.querySelector("#f-copies").addEventListener("input", upd);
  el.querySelector("#f-plate")?.addEventListener("change", upd);
  upd();
}

export async function addDialog(file = null) {
  if (!file) {
    // Search on the server: forgiving (typos, any word order) and fast with thousands of files.
    const first = await act(() => api("/api/library/search?limit=40"));
    if (!first) return;
    const { el, close } = openModal(`<h2>${t("Add to queue")}</h2>
      <p>${t("Choose a file from your library.")}</p>
      <div class="field"><input id="pk-q" type="search" placeholder="${t("Search…")}" autocomplete="off"></div>
      <div class="q-pick" id="pk-list"></div>
      <div class="btn-row"><a class="btn ghost" href="#/library" id="pk-up">${icon("upload")}${t("Upload new files")}</a></div>`, { wide: true });
    const empty = !first.total;
    let files = first.items, timer, token = 0;
    const drawList = () => {
      el.querySelector("#pk-list").innerHTML = files.length ? files.map((f) => `<button data-id="${f.id}">${thumb(f.thumbnail_url)}
        <span><strong>${esc(f.name)}</strong><span class="q-meta">${facts(f).join("")}</span></span>
        <small>${f.print_count ? `${t("printed")} ${f.print_count}×` : ""}</small></button>`).join("")
        : `<p class="hint">${empty ? t("The library is empty. Upload your .gcode or .3mf files first.") : t("No files match.")}</p>`;
      el.querySelectorAll("#pk-list button").forEach((b) => b.onclick = () => { close(); addDialog(files.find((f) => f.id === +b.dataset.id)); });
    };
    el.querySelector("#pk-q").oninput = (e) => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const my = ++token;
        const r = await api(`/api/library/search?limit=40&q=${encodeURIComponent(e.target.value.trim())}`).catch(() => null);
        if (r && my === token) { files = r.items; drawList(); }
      }, 160);
    };
    el.querySelector("#pk-up").onclick = close;
    drawList();
    el.querySelector("#pk-q").focus();
    return;
  }
  const { el, close } = openModal(`<h2>${t("Add to queue")}</h2>
    <div class="q-file-line">${thumb(file.thumbnail_url)}<div><strong>${esc(file.name)}</strong><div class="q-meta">${facts(file).join("")}</div></div></div>
    ${needsSlicing(file) && slicerOn() ? `<p class="hint">${t("It is sliced for the printer that gets it, with that printer's profiles and the spool in it.")}</p>` : ""}
    ${!file.sliced && file.ext === ".3mf" && !slicerOn() ? `<div class="alert warn">${icon("alert")}<span>${t("The file isn't sliced. Open it in Bambu Studio or OrcaSlicer, slice it and save it as .gcode.3mf so the printer can use it.")}</span></div>` : ""}
    <form class="form" id="f">${optionsForm({ copies: 1, priority: 0 }, file)}
      <div class="btn-row end"><button type="button" class="btn ghost" id="f-cancel">${t("Cancel")}</button>
      <button class="btn primary" type="submit">${icon("plus")}${t("Add to queue")}</button></div></form>`, { wide: true });
  wireCounters(el);
  const getPrio = wireSegmented(el, "prio");
  wireTotal(el, file);
  el.querySelector("#f-cancel").onclick = close;
  el.querySelector("#f").onsubmit = async (e) => {
    e.preventDefault();
    const body = { file_id: file.id, plate: el.querySelector("#f-plate") ? +el.querySelector("#f-plate").value : 1, ...readOptions(el, getPrio) };
    if (await act(() => api("/api/queue/items", { method: "POST", body }))) {
      close();
      toast(t("{name} was added to the queue", { name: file.name }), "ok");
      if (!location.hash.startsWith("#/queue")) go("queue");
    }
  };
}

export async function editDialog(it) {
  const { el, close } = openModal(`<h2>${esc(it.name)}</h2>
    <form class="form" id="f">${optionsForm(it, null)}
    <div class="btn-row"><button type="button" class="btn danger-ghost" id="f-del">${icon("trash")}${t("Remove from queue")}</button><span class="spacer"></span>
      <button type="button" class="btn ghost" id="f-top">${t("Move to top")}</button>
      <button class="btn primary" type="submit">${t("Save")}</button></div></form>`, { wide: true });
  wireCounters(el);
  const getPrio = wireSegmented(el, "prio");
  wireTotal(el, it);
  el.querySelector("#f").onsubmit = async (e) => {
    e.preventDefault();
    if (await act(() => api(`/api/queue/items/${it.id}`, { method: "PATCH", body: readOptions(el, getPrio) }), t("Saved"))) close();
  };
  el.querySelector("#f-top").onclick = async () => {
    if (await act(() => api("/api/queue/order", { method: "POST", body: { ids: [it.id] } }), t("Moved to top"))) close();
  };
  el.querySelector("#f-del").onclick = async () => {
    close();
    const extra = it.printing ? " " + t("What's printing right now will finish.") : "";
    if (await confirmModal(t("Remove {name} from the queue?", { name: it.name }), t("The file stays in the library.") + extra, t("Remove"), true))
      act(() => api(`/api/queue/items/${it.id}`, { method: "DELETE" }), t("Removed from the queue"));
  };
}

/** Choose a printer and start one copy now. `it` is a queue item, or pass (null, file) to print a library file. */
export async function printNowDialog(it, file = null) {
  const printers = printersList();
  let fits = null;
  if (it) fits = new Map(((await act(() => api(`/api/queue/items/${it.id}`)))?.fits || []).map((f) => [f.printer_id, f]));
  const ext = it ? it.ext : file.ext;
  const reason = (p) => {
    if (!p.can_start) return p.needs === "clear_plate" || p.needs === "failed" ? t("The plate needs clearing") : p.display_status === "offline" ? t("Offline") : t("Busy");
    if (fits && fits.get(p.id) && !fits.get(p.id).ok) return fits.get(p.id).reason;
    if (!p.accepts.includes(ext) && !(slicerOn() && needsSlicing(it || file))) return t("Doesn't take {ext}", { ext });
    return null;
  };
  const { el, close } = openModal(`<h2>${t("Print {name} now", { name: it ? it.name : file.name })}</h2>
    <p>${t("Choose a free printer. The print starts right away.")}</p>
    <div class="q-printer-pick">${printers.map((p) => { const why = reason(p); return `<button data-id="${p.id}" ${why ? "disabled" : ""}>
      ${printerThumb(p, "sm")}<span class="grow"><strong>${esc(p.name)}</strong><small>${why ? esc(why) : `${t("Ready")}${p.model ? ` · ${esc(p.model)}` : ""}${fits?.get(p.id)?.slices ? ` · ${t("Sliced first")}` : ""}`}</small></span></button>`; }).join("")
      || `<p class="hint">${t("You don't have any printers yet.")}</p>`}</div>`, { wide: true });
  el.querySelectorAll(".q-printer-pick button:not(:disabled)").forEach((b) => b.onclick = async () => {
    const pid = +b.dataset.id;
    b.disabled = true;
    let item = it;
    if (!item) {
      const r = await act(() => api("/api/queue/items", { method: "POST", body: { file_id: file.id, copies: 1, priority: 2, printer_id: pid, top: true, held: true } }));
      if (!r) return close();
      item = r[0];
    }
    const ok = await act(() => api(`/api/queue/items/${item.id}/start`, { method: "POST", body: { printer_id: pid } }));
    if (ok) toast(ok.start === "slicing" ? t("Slicing first. The print starts by itself when it is done.") : t("The print has started"), "ok");
    if (!ok && !it) api(`/api/queue/items/${item.id}`, { method: "DELETE" }).catch(() => {});
    close();
  });
}
