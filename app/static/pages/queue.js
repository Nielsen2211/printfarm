// Print queue page (#/queue) and the dialogs to add / edit / print now (used by the library too).
import { registerPage, go } from "../router.js";
import { t } from "../i18n.js";
import { $, act, api, confirmModal, deferWhileTouching, emptyState, esc, fmtDur, icon, pageHead, toast } from "../ui.js";
import { printersList } from "../store.js";
import { PRIORITY, counter, facts, fmtAt, fmtGrams, isNow, live, openModal, segmented, thumb, wireCounters, wireSegmented } from "../queue-common.js";

registerPage({
  id: "queue", title: "Printkø", icon: "layers", order: 20, module: "queue",
  match: /^queue$/,
  render(main) {
    main.innerHTML = pageHead(t("Printkø"), t("Det, der skal printes. Næste print starter af sig selv, når en printer er klar."),
      `<label class="q-auto" title="${t("Automatisk start")}"><span class="switch"><input type="checkbox" id="q-auto"><span></span></span><span id="q-auto-t"></span></label>
       <a class="btn ghost" href="#/library">${icon("upload")}${t("Bibliotek")}</a>
       <button class="btn primary" id="q-add">${icon("plus")}${t("Læg i kø")}</button>`) + `
      <div class="stats q-stats" id="q-stats"></div>
      <div class="q-layout"><div><div class="q-list" id="q-list"><div class="empty"><span class="spinner"></span></div></div><div id="q-done"></div></div>
        <aside class="q-side"><div class="card" id="q-next"></div>
          <div class="card"><h3 class="q-h3">${t("Seneste hændelser")}</h3><div class="q-log" id="q-log"></div></div></aside></div>`;
    $("#q-add").onclick = () => addDialog();
    $("#q-auto").onchange = (e) => act(() => api("/api/queue/settings", { method: "PUT", body: { auto: e.target.checked } }),
      e.target.checked ? t("Køen starter print af sig selv igen") : t("Automatisk start er sat på pause"));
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

let dragId = null;
const stat = (st, ic, v, l, id = "") => `<div class="card stat st-${st}" style="cursor:default"><span class="si">${icon(ic)}</span><span><div class="v" ${id}>${v}</div><div class="l">${l}</div></span></div>`;

function draw(items, status, done, plan) {
  $("#q-auto").checked = status.auto;
  $("#q-auto-t").textContent = status.auto ? t("Automatisk start") : t("Sat på pause");
  const left = items.reduce((n, i) => n + i.remaining, 0);
  const printing = items.reduce((n, i) => n + i.printing, 0);
  const etas = items.filter((i) => (i.status === "queued" && !i.held) || i.printing).map((i) => i.eta);
  const eta = !etas.length ? "–" : etas.some((e) => e == null) ? t("Over 2 døgn") : fmtAt(Math.max(...etas));
  const next = plan.rounds.find((r) => r.plates.length || r.starts.length);
  $("#q-stats").innerHTML =
    stat("ready", "layers", left, left === 1 ? t("print venter") : t("print venter i køen")) +
    stat("printing", "printer", printing, t("printer nu fra køen")) +
    stat("success", "check", `<span class="q-small">${esc(eta)}</span>`, t("er alt i køen færdigt")) +
    stat("paused", "hand", `<span class="q-small">${next ? (isNow(next.at) ? t("Nu") : esc(fmtAt(next.at))) : "–"}</span>`,
      plan.mode === "rounds" ? t("næste runde") : t("skal du forbi næste gang"));

  const list = $("#q-list");
  if (dragId == null) {
    if (!items.length) {
      list.innerHTML = `<div class="panel">${emptyState({ art: "layers", title: t("Køen er tom"),
        text: t("Læg filer i køen, så starter PrintFarm dem selv, så snart en printer er klar. Du kan lægge flere kopier i på én gang."),
        actions: `<button class="btn primary" id="q-empty-add">${icon("plus")}${t("Læg i kø")}</button><a class="btn ghost" href="#/library">${icon("upload")}${t("Upload filer")}</a>` })}</div>`;
      $("#q-empty-add").onclick = () => addDialog();
    } else {
      list.innerHTML = items.map(itemCard).join("");
      wireList(list, items);
    }
  }

  $("#q-done").innerHTML = done.length ? `<details class="q-done-list"><summary>${t("Færdige")} (${done.length})</summary>
    <div class="panel">${done.slice(0, 50).map((d) => `<div class="q-done-row">${thumb(d.thumbnail_url)}
      <span><strong>${esc(d.name)}</strong> · ${d.done} ${t("stk")}${d.failed ? ` · ${d.failed} ${t("fejlede undervejs")}` : ""}</span>
      <time>${esc(fmtAt(d.finished_at))}</time></div>`).join("")}
    <div class="btn-row" style="padding:.7rem 1rem"><button class="btn sm ghost" id="q-clear">${icon("trash")}${t("Ryd listen")}</button></div></div></details>` : "";
  const clr = $("#q-clear");
  if (clr) clr.onclick = () => act(() => api("/api/queue/clear-done", { method: "POST" }));

  $("#q-next").innerHTML = `<h3 class="q-h3">${plan.mode === "rounds" ? t("Næste runde") : t("Næste gang du skal forbi")}</h3>` + (next
    ? `<div class="q-when">${isNow(next.at) ? t("Nu") : esc(fmtAt(next.at))}</div>
       <p class="hint">${[next.plates.length ? `${next.plates.length} ${next.plates.length === 1 ? t("plade at tømme") : t("plader at tømme")}` : "",
         next.starts.length ? `${next.starts.length} ${t("nye print starter")}` : ""].filter(Boolean).join(" · ")}</p>
       <a class="btn sm" href="#/plan">${icon("clock")}${t("Se planen")}</a>`
    : `<p class="hint">${t("Intet planlagt endnu.")}</p><a class="btn sm" href="#/plan">${icon("clock")}${t("Din dag")}</a>`);

  $("#q-log").innerHTML = status.log.length ? status.log.slice(0, 25).map((l) =>
    `<div class="q-log-${esc(l.kind)}"><time>${esc(new Date(l.at * 1000).toLocaleTimeString("da-DK", { hour: "2-digit", minute: "2-digit" }).replace(".", ":"))}</time><span>${esc(l.text)}</span></div>`).join("")
    : `<p class="hint">${t("Her kan du se, hvad køen har startet, og hvis noget går galt.")}</p>`;
}

const CALM = [t("Venter på tur"), t("Venter på en ledig printer"), t("Venter på, at en plade bliver tømt")];

function itemCard(i) {
  const tags = [];
  if (i.priority === 2) tags.push(`<span class="badge st-failed">${icon("alert")}${esc(PRIORITY[2])}</span>`);
  if (i.priority === 1) tags.push(`<span class="badge st-paused">${esc(PRIORITY[1])}</span>`);
  if (i.priority === -1) tags.push(`<span class="tag">${esc(PRIORITY[-1])}</span>`);
  if (i.held) tags.push(`<span class="badge st-paused">${icon("pause")}${t("På hold")}</span>`);
  if (i.printer_name) tags.push(`<span class="tag">${icon("printer")}${esc(i.printer_name)}</span>`);
  if (i.group) tags.push(`<span class="tag">${icon("pin")}${esc(i.group)}</span>`);
  if (i.status === "cancelled") tags.push(`<span class="tag">${t("Fjernet, printer færdig")}</span>`);
  const meta = facts(i);
  if (i.est_time_s && i.copies > 1) meta[0] = `<span>${icon("clock")}${fmtDur(i.est_time_s)} ${t("pr. stk")}</span>`;
  if (i.eta) meta.push(`<span>${t("Færdig")} <strong>${esc(fmtAt(i.eta))}</strong></span>`);
  if (i.note) meta.push(`<span><em>${esc(i.note)}</em></span>`);
  const pDone = (i.done / i.copies) * 100, pRun = (i.printing / i.copies) * 100;
  const prog = i.copies > 1 || i.done ? `<div class="q-progress"><div class="q-bar"><i class="d" style="width:${pDone}%"></i><i class="r" style="width:${pRun}%"></i></div>
    <span>${i.done} ${t("af")} ${i.copies} ${t("færdige")}${i.failed ? ` · ${i.failed} ${t("fejlede")}` : ""}</span></div>` : "";
  const runs = i.runs.length ? `<div class="q-runs">${i.runs.map((r) => `<span class="badge st-printing">${icon("play")}${esc(r.printer_name)}${r.progress != null ? ` · ${Math.round(r.progress)}%` : ""}${r.remaining_s ? ` · ${fmtDur(r.remaining_s)}` : ""}</span>`).join("")}</div>` : "";
  const calm = CALM.includes(i.waiting);
  const wait = i.waiting && i.remaining ? `<div class="q-wait ${calm ? "" : "warn"}">${calm ? "" : icon("alert")}${esc(i.waiting)}</div>` : "";
  const queued = i.status === "queued";
  return `<div class="q-item ${i.held ? "held" : ""} ${i.printing ? "printing" : ""}" data-id="${i.id}" ${queued ? 'draggable="true"' : ""}>
    <div class="q-handle">${queued ? `<button data-mv="-1" aria-label="${t("Flyt op")}">▲</button><span class="grip" aria-hidden="true">⋮⋮</span><button data-mv="1" aria-label="${t("Flyt ned")}">▼</button>` : ""}</div>
    ${thumb(i.thumbnail_url)}
    <div class="q-main"><div class="q-title"><strong>${esc(i.name)}</strong>${i.copies > 1 ? `<span class="tag">× ${i.copies}</span>` : ""}${tags.join("")}</div>
      ${prog}<div class="q-meta">${meta.join("")}</div>${runs}${wait}</div>
    <div class="q-actions">${queued ? `
      ${i.remaining ? `<button class="btn sm" data-a="now">${icon("play")}${t("Print nu")}</button>` : ""}
      <button class="btn sm ghost" data-a="hold">${i.held ? icon("play") + t("Fortsæt") : icon("pause") + t("Hold")}</button>
      <button class="btn sm ghost" data-a="edit">${icon("edit")}${t("Rediger")}</button>` : ""}</div>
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
        it.held ? t("Taget af hold") : t("Sat på hold"));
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
      <div class="field"><label for="f-copies">${t("Antal")}</label>${counter("f-copies", it.copies || 1)}<span class="hint" id="f-total"></span></div>
      <div class="field"><label>${t("Prioritet")}</label>${segmented("prio", [[2, PRIORITY[2]], [1, PRIORITY[1]], [0, PRIORITY[0]], [-1, PRIORITY[-1]]], it.priority ?? 0)}</div>
    </div>
    ${plates ? `<div class="field"><label for="f-plate">${t("Plader")}</label><select id="f-plate">
      <option value="0">${t("Alle {n} plader", { n: file.plates.length })}</option>
      ${file.plates.map((p) => `<option value="${p.index}">${t("Plade")} ${p.index}${p.est_time_s ? ` · ${fmtDur(p.est_time_s)}` : ""}</option>`).join("")}</select></div>` : ""}
    ${printers.length > 1 ? `<div class="field"><label for="f-pin">${t("Hvilke printere må printe den?")}</label><select id="f-pin">
      <option value="">${t("Alle printere, der passer")}</option>
      ${groups.length > 1 ? `<optgroup label="${t("Placering")}">${groups.map((g) => `<option value="g:${esc(g)}" ${pin === `g:${g}` ? "selected" : ""}>${esc(g)}</option>`).join("")}</optgroup>` : ""}
      <optgroup label="${t("Printer")}">${printers.map((p) => `<option value="p:${p.id}" ${pin === `p:${p.id}` ? "selected" : ""}>${esc(p.name)}${p.model ? ` (${esc(p.model)})` : ""}</option>`).join("")}</optgroup>
    </select></div>` : `<input type="hidden" id="f-pin" value="${esc(pin)}">`}
    <div class="field"><label for="f-note">${t("Note")} <span class="hint">(${t("valgfri")})</span></label>
      <input id="f-note" maxlength="200" value="${esc(it.note || "")}" placeholder="${t("Fx ordre 1042 eller rød farve")}"></div>
    <details class="q-more"><summary>${t("Flere valg")}</summary><div class="form">
      <label class="q-check"><input type="checkbox" id="f-any" ${it.options?.any_model ? "checked" : ""}><span>${t("Må printes på alle printermodeller")}
        <small>${t("Normalt sendes en fil kun til den printermodel, den er slicet til.")}</small></span></label>
      <label class="q-check"><input type="checkbox" id="f-color" ${it.options?.match_color ? "checked" : ""}><span>${t("Farven skal passe")}
        <small>${t("Kun printere med den rigtige farve i AMS får jobbet.")}</small></span></label>
      <label class="q-check"><input type="checkbox" id="f-held" ${it.held ? "checked" : ""}><span>${t("Sæt på hold")}
        <small>${t("Ligger i køen, men starter ikke før du tager den af hold.")}</small></span></label>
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
    if (time) parts.push(`${fmtDur(time * n)} ${t("printtid")}`);
    if (grams) parts.push(fmtGrams(grams * n));
    el.querySelector("#f-total").textContent = (n > 1 || plateSel) && parts.length ? `${t("I alt")} ${parts.join(" · ")}` : "";
  };
  el.querySelector("#f-copies").addEventListener("input", upd);
  el.querySelector("#f-plate")?.addEventListener("change", upd);
  upd();
}

export async function addDialog(file = null) {
  if (!file) {
    const files = await act(() => api("/api/library/files")) || [];
    const { el, close } = openModal(`<h2>${t("Læg i kø")}</h2>
      <p>${t("Vælg en fil fra dit bibliotek.")}</p>
      <div class="field"><input id="pk-q" type="search" placeholder="${t("Søg…")}"></div>
      <div class="q-pick" id="pk-list"></div>
      <div class="btn-row"><a class="btn ghost" href="#/library" id="pk-up">${icon("upload")}${t("Upload nye filer")}</a></div>`, { wide: true });
    const drawList = () => {
      const q = el.querySelector("#pk-q").value.toLowerCase();
      const shown = files.filter((f) => f.name.toLowerCase().includes(q));
      el.querySelector("#pk-list").innerHTML = shown.length ? shown.map((f) => `<button data-id="${f.id}">${thumb(f.thumbnail_url)}
        <span><strong>${esc(f.name)}</strong><span class="q-meta">${facts(f).join("")}</span></span>
        <small>${f.print_count ? `${t("printet")} ${f.print_count}×` : ""}</small></button>`).join("")
        : `<p class="hint">${files.length ? t("Ingen filer matcher.") : t("Biblioteket er tomt. Upload dine .gcode- eller .3mf-filer først.")}</p>`;
      el.querySelectorAll("#pk-list button").forEach((b) => b.onclick = () => { close(); addDialog(files.find((f) => f.id === +b.dataset.id)); });
    };
    el.querySelector("#pk-q").oninput = drawList;
    el.querySelector("#pk-up").onclick = close;
    drawList();
    el.querySelector("#pk-q").focus();
    return;
  }
  const { el, close } = openModal(`<h2>${t("Læg i kø")}</h2>
    <div class="q-file-line">${thumb(file.thumbnail_url)}<div><strong>${esc(file.name)}</strong><div class="q-meta">${facts(file).join("")}</div></div></div>
    ${!file.sliced && file.ext === ".3mf" ? `<div class="alert warn">${icon("alert")}<span>${t("Filen er ikke slicet. Åbn den i Bambu Studio eller OrcaSlicer, slice den og gem den som .gcode.3mf, så printeren kan bruge den.")}</span></div>` : ""}
    <form class="form" id="f">${optionsForm({ copies: 1, priority: 0 }, file)}
      <div class="btn-row end"><button type="button" class="btn ghost" id="f-cancel">${t("Annuller")}</button>
      <button class="btn primary" type="submit">${icon("plus")}${t("Læg i kø")}</button></div></form>`, { wide: true });
  wireCounters(el);
  const getPrio = wireSegmented(el, "prio");
  wireTotal(el, file);
  el.querySelector("#f-cancel").onclick = close;
  el.querySelector("#f").onsubmit = async (e) => {
    e.preventDefault();
    const body = { file_id: file.id, plate: el.querySelector("#f-plate") ? +el.querySelector("#f-plate").value : 1, ...readOptions(el, getPrio) };
    if (await act(() => api("/api/queue/items", { method: "POST", body }))) {
      close();
      toast(t("{name} er lagt i køen", { name: file.name }), "ok");
      if (!location.hash.startsWith("#/queue")) go("queue");
    }
  };
}

export async function editDialog(it) {
  const { el, close } = openModal(`<h2>${esc(it.name)}</h2>
    <form class="form" id="f">${optionsForm(it, null)}
    <div class="btn-row"><button type="button" class="btn danger-ghost" id="f-del">${icon("trash")}${t("Fjern fra køen")}</button><span class="spacer"></span>
      <button type="button" class="btn ghost" id="f-top">${t("Flyt øverst")}</button>
      <button class="btn primary" type="submit">${t("Gem")}</button></div></form>`, { wide: true });
  wireCounters(el);
  const getPrio = wireSegmented(el, "prio");
  wireTotal(el, it);
  el.querySelector("#f").onsubmit = async (e) => {
    e.preventDefault();
    if (await act(() => api(`/api/queue/items/${it.id}`, { method: "PATCH", body: readOptions(el, getPrio) }), t("Gemt"))) close();
  };
  el.querySelector("#f-top").onclick = async () => {
    if (await act(() => api("/api/queue/order", { method: "POST", body: { ids: [it.id] } }), t("Flyttet øverst"))) close();
  };
  el.querySelector("#f-del").onclick = async () => {
    close();
    const extra = it.printing ? " " + t("Det, der printer lige nu, bliver færdigt.") : "";
    if (await confirmModal(t("Fjern {name} fra køen?", { name: it.name }), t("Filen bliver i biblioteket.") + extra, t("Fjern"), true))
      act(() => api(`/api/queue/items/${it.id}`, { method: "DELETE" }), t("Fjernet fra køen"));
  };
}

/** Choose a printer and start one copy now. `it` is a queue item, or pass (null, file) to print a library file. */
export async function printNowDialog(it, file = null) {
  const printers = printersList();
  let fits = null;
  if (it) fits = new Map(((await act(() => api(`/api/queue/items/${it.id}`)))?.fits || []).map((f) => [f.printer_id, f]));
  const ext = it ? it.ext : file.ext;
  const reason = (p) => {
    if (!p.can_start) return p.needs === "clear_plate" || p.needs === "failed" ? t("Pladen skal tømmes") : p.display_status === "offline" ? t("Offline") : t("Optaget");
    if (fits && fits.get(p.id) && !fits.get(p.id).ok) return fits.get(p.id).reason;
    if (!p.accepts.includes(ext)) return t("Tager ikke {ext}", { ext });
    return null;
  };
  const { el, close } = openModal(`<h2>${t("Print {name} nu", { name: it ? it.name : file.name })}</h2>
    <p>${t("Vælg en ledig printer. Printet starter med det samme.")}</p>
    <div class="q-printer-pick">${printers.map((p) => { const why = reason(p); return `<button data-id="${p.id}" ${why ? "disabled" : ""}>
      <strong>${esc(p.name)}</strong><small>${why ? esc(why) : `${t("Klar")}${p.model ? ` · ${esc(p.model)}` : ""}`}</small></button>`; }).join("")
      || `<p class="hint">${t("Du har ingen printere endnu.")}</p>`}</div>`, { wide: true });
  el.querySelectorAll(".q-printer-pick button:not(:disabled)").forEach((b) => b.onclick = async () => {
    const pid = +b.dataset.id;
    b.disabled = true;
    let item = it;
    if (!item) {
      const r = await act(() => api("/api/queue/items", { method: "POST", body: { file_id: file.id, copies: 1, priority: 2, printer_id: pid, top: true, held: true } }));
      if (!r) return close();
      item = r[0];
    }
    const ok = await act(() => api(`/api/queue/items/${item.id}/start`, { method: "POST", body: { printer_id: pid } }), t("Printet er startet"));
    if (!ok && !it) api(`/api/queue/items/${item.id}`, { method: "DELETE" }).catch(() => {});
    close();
  });
}
