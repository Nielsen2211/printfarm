// Print queue page (#/queue) and the dialogs to add / edit / print now, used by the library too.
import { t } from "./i18n.js";
import { $, esc, api, act, toast, confirmModal, fmtDur } from "./ui.js";
import { PRIORITY, fmtWhen, fmtGrams, facts, swatches, thumb, openModal, stepper, wireSteppers, seg, wireSeg, onLive, getPrinters } from "./queue-common.js";

let alive = 0;  // render generation; old live handlers stop when the page changes

export async function render(main) {
  const gen = ++alive;
  main.innerHTML = `<div class="page-head"><h1>${t("Printkø")}</h1><span class="spacer"></span>
      <a class="btn" href="#/library">${t("Bibliotek")}</a>
      <button class="btn primary" id="q-add">+ ${t("Læg i kø")}</button></div>
    <section class="q-summary">
      <div class="card"><label class="switch"><input type="checkbox" id="q-auto"><span class="track"></span>
        <span class="txt"><strong id="q-auto-t"></strong><span id="q-auto-s"></span></span></label></div>
      <div class="card"><span class="lbl">${t("Venter i køen")}</span><span class="big" id="q-left">–</span><span class="sub" id="q-left-s"></span></div>
      <div class="card"><span class="lbl">${t("Printer nu")}</span><span class="big" id="q-now">–</span><span class="sub">${t("fra køen")}</span></div>
      <div class="card"><span class="lbl">${t("Alt i køen er færdigt")}</span><span class="big" id="q-eta" style="font-size:1.25rem">–</span><span class="sub" id="q-eta-s"></span></div>
    </section>
    <div class="q-layout">
      <div><div class="q-list" id="q-list"></div><div id="q-done"></div></div>
      <aside class="q-side">
        <div class="card" id="q-next"></div>
        <div class="card"><h3>${t("Seneste hændelser")}</h3><div class="log" id="q-log"></div></div>
      </aside>
    </div>`;
  $("#q-add").onclick = () => addDialog();
  $("#q-auto").onchange = (e) => act(() => api("/api/queue/settings", { method: "PUT", body: { auto: e.target.checked } }).then(load),
    e.target.checked ? t("Køen starter print af sig selv igen") : t("Automatisk start er sat på pause"));
  const isAlive = () => gen === alive && document.body.contains($("#q-list"));
  async function load() {
    if (!isAlive()) return;
    const [items, status, done, plan] = await Promise.all([
      api("/api/queue/items"), api("/api/queue/status"), api("/api/queue/items?status=done&eta=false"), api("/api/queue/plan?hours=48")]);
    if (!isAlive()) return;
    draw(items, status, done, plan);
  }
  onLive(["queue.update"], load, isAlive, 250);
  onLive(["update"], load, isAlive, 3000);
  await act(load);
}

let dragId = null;

function draw(items, status, done, plan) {
  // summary
  $("#q-auto").checked = status.auto;
  $("#q-auto-t").textContent = status.auto ? t("Automatisk start") : t("Sat på pause");
  $("#q-auto-s").textContent = status.auto ? t("Starter næste print, når en printer er klar") : t("Intet nyt starter af sig selv");
  const left = items.reduce((n, i) => n + i.remaining, 0);
  $("#q-left").textContent = left;
  $("#q-left-s").textContent = left === 1 ? t("print") : t("print i alt");
  $("#q-now").textContent = items.reduce((n, i) => n + i.printing, 0);
  const etas = items.filter((i) => (i.status === "queued" && !i.held) || i.printing).map((i) => i.eta);
  if (!etas.length) { $("#q-eta").textContent = "–"; $("#q-eta-s").textContent = t("køen er tom"); }
  else if (etas.some((e) => e == null)) { $("#q-eta").textContent = t("Over 2 døgn"); $("#q-eta-s").textContent = t("eller noget kan ikke printes"); }
  else { $("#q-eta").textContent = fmtWhen(Math.max(...etas)); $("#q-eta-s").textContent = t("ifølge planen"); }

  // list
  const list = $("#q-list");
  if (dragId != null) return;  // don't redraw under a drag
  if (!items.length) {
    list.innerHTML = `<div class="panel empty"><h2>${t("Køen er tom")}</h2>
      <p>${t("Læg filer i køen, så starter PrintFarm dem selv, så snart en printer er klar. Du kan lægge flere kopier i på én gang.")}</p>
      <div class="btn-row" style="justify-content:center"><button class="btn primary" id="q-empty-add">+ ${t("Læg i kø")}</button>
      <a class="btn" href="#/library">${t("Upload filer til biblioteket")}</a></div></div>`;
    $("#q-empty-add").onclick = () => addDialog();
  } else {
    list.innerHTML = items.map(itemCard).join("");
    wireList(list, items);
  }

  // done
  $("#q-done").innerHTML = done.length ? `<details class="done-list"><summary>${t("Færdige")} (${done.length})</summary>
    <div class="panel" style="padding:.3rem .9rem">${done.slice(0, 50).map((d) => `<div class="done-row">${thumb(d.thumbnail_url)}
      <span><strong>${esc(d.name)}</strong> · ${d.done} ${t("stk")}${d.failed ? ` · ${d.failed} ${t("fejlede undervejs")}` : ""}</span>
      <time>${fmtWhen(d.finished_at)}</time></div>`).join("")}
    <div class="btn-row" style="padding:.7rem 0"><button class="btn small" id="q-clear">${t("Ryd listen")}</button></div></div></details>` : "";
  const clr = $("#q-clear");
  if (clr) clr.onclick = () => act(() => api("/api/queue/clear-done", { method: "POST" }));

  // next visit
  const next = plan.rounds.find((r) => r.plates.length || r.starts.length);
  $("#q-next").innerHTML = `<h3>${plan.mode === "rounds" ? t("Næste runde") : t("Næste gang du skal forbi")}</h3>` + (next
    ? `<div style="font-size:1.5rem;font-weight:800">${next.at <= plan.now + 60 ? t("Nu") : fmtWhen(next.at)}</div>
       <p class="hint" style="margin:.3rem 0 .6rem">${next.plates.length ? `${next.plates.length} ${next.plates.length === 1 ? t("plade at tømme") : t("plader at tømme")}` : ""}${next.plates.length && next.starts.length ? " · " : ""}${next.starts.length ? `${next.starts.length} ${t("nye print starter")}` : ""}</p>
       <a class="btn small" href="#/plan">${t("Se planen")}</a>`
    : `<p class="hint">${t("Intet planlagt endnu.")}</p><a class="btn small" href="#/plan">${t("Indstil din dag")}</a>`);

  $("#q-log").innerHTML = status.log.length ? status.log.slice(0, 25).map((l) =>
    `<div class="${esc(l.kind)}"><time>${new Date(l.at * 1000).toLocaleTimeString("da-DK", { hour: "2-digit", minute: "2-digit" })}</time><span>${esc(l.text)}</span></div>`).join("")
    : `<p class="hint">${t("Her kan du se, hvad køen har startet, og hvis noget går galt.")}</p>`;
}

function itemCard(i) {
  const pills = [];
  if (i.priority !== 0) pills.push(`<span class="pill ${i.priority > 0 ? "p" + i.priority : "pl"}">${esc(PRIORITY[i.priority])}</span>`);
  if (i.held) pills.push(`<span class="pill hold">${t("På hold")}</span>`);
  if (i.printer_name) pills.push(`<span class="pill">${t("Kun")} ${esc(i.printer_name)}</span>`);
  if (i.group) pills.push(`<span class="pill">${t("Kun gruppe")} ${esc(i.group)}</span>`);
  if (i.status === "cancelled") pills.push(`<span class="pill pl">${t("Fjernet, printer færdig")}</span>`);
  const meta = facts(i);
  if (i.est_time_s && i.copies > 1) meta[0] = `<span>⏱ ${fmtDur(i.est_time_s)} ${t("pr. stk")}</span>`;
  if (i.eta) meta.push(`<span>${t("Færdig ca.")} <strong>${fmtWhen(i.eta)}</strong></span>`);
  if (i.note) meta.push(`<span><em>${esc(i.note)}</em></span>`);
  const pDone = (i.done / i.copies) * 100, pRun = (i.printing / i.copies) * 100;
  const prog = i.copies > 1 || i.done ? `<div class="q-progress"><div class="bar"><i style="width:${pDone}%"></i><i style="width:${pRun}%"></i></div>
    <span>${i.done} ${t("af")} ${i.copies} ${t("færdige")}${i.failed ? ` · ${i.failed} ${t("fejlede")}` : ""}</span></div>` : "";
  const runs = i.runs.length ? `<div class="q-runs">${i.runs.map((r) => `<span class="run-chip">▶ ${esc(r.printer_name)}${r.progress != null ? ` · ${Math.round(r.progress)}%` : ""}${r.remaining_s ? ` · ${fmtDur(r.remaining_s)}` : ""}</span>`).join("")}</div>` : "";
  const calm = [t("Venter på tur"), t("Venter på en ledig printer"), t("Venter på, at en plade bliver tømt")].includes(i.waiting);
  const wait = i.waiting && i.remaining ? `<div class="q-wait ${calm ? "" : "warn"}">${calm ? "" : "⚠ "}${esc(i.waiting)}</div>` : "";
  const queued = i.status === "queued";
  return `<div class="q-item ${i.held ? "held" : ""} ${i.printing ? "printing" : ""}" data-id="${i.id}" ${queued ? 'draggable="true"' : ""}>
    <div class="q-handle">${queued ? `<button data-mv="-1" title="${t("Flyt op")}" aria-label="${t("Flyt op")}">▲</button><span class="grip" aria-hidden="true">⋮⋮</span><button data-mv="1" title="${t("Flyt ned")}" aria-label="${t("Flyt ned")}">▼</button>` : ""}</div>
    ${thumb(i.thumbnail_url)}
    <div class="q-main"><div class="q-title"><strong>${esc(i.name)}</strong>${i.copies > 1 ? `<span class="tag">× ${i.copies}</span>` : ""}${pills.join("")}</div>
      ${prog}<div class="q-meta">${meta.join("<span aria-hidden='true'>·</span>")}</div>${runs}${wait}</div>
    <div class="q-actions">${queued ? `
      ${i.remaining ? `<button class="btn small" data-a="now">▶ ${t("Print nu")}</button>` : ""}
      <button class="btn small" data-a="hold">${i.held ? t("Fortsæt") : t("Hold")}</button>
      <button class="btn small" data-a="edit">${t("Rediger")}</button>` : ""}</div>
  </div>`;
}

function wireList(list, items) {
  const byId = new Map(items.map((i) => [i.id, i]));
  const queuedIds = () => [...list.querySelectorAll(".q-item[draggable]")].map((el) => +el.dataset.id);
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
      act(() => api("/api/queue/order", { method: "POST", body: { ids } }));
    });
    // drag to reorder (desktop)
    el.addEventListener("dragstart", (e) => { dragId = it.id; el.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
    el.addEventListener("dragend", () => { dragId = null; el.classList.remove("dragging"); list.querySelectorAll(".drop-before").forEach((x) => x.classList.remove("drop-before")); });
    el.addEventListener("dragover", (e) => { if (dragId == null) return; e.preventDefault(); list.querySelectorAll(".drop-before").forEach((x) => x.classList.remove("drop-before")); el.classList.add("drop-before"); });
    el.addEventListener("drop", (e) => {
      e.preventDefault();
      const ids = queuedIds().filter((x) => x !== dragId);
      const at = ids.indexOf(it.id);
      ids.splice(at < 0 ? ids.length : at, 0, dragId);
      dragId = null;
      act(() => api("/api/queue/order", { method: "POST", body: { ids } }));
    });
  });
}

// ---------------------------------------------------------------- dialogs
function optionsForm(it, printers, file) {
  const groups = [...new Set(printers.map((p) => p.group).filter(Boolean))];
  const pin = it.printer_id ? `p:${it.printer_id}` : it.group ? `g:${it.group}` : "";
  const plates = file && file.plates && file.plates.length > 1 && it.id == null;
  return `
    <div class="two">
      <div class="field"><label for="f-copies">${t("Antal")}</label>${stepper("f-copies", it.copies || 1)}
        <span class="hint" id="f-total"></span></div>
      <div class="field"><label>${t("Prioritet")}</label>${seg("prio", [[2, PRIORITY[2]], [1, PRIORITY[1]], [0, PRIORITY[0]], [-1, PRIORITY[-1]]], it.priority ?? 0)}</div>
    </div>
    ${plates ? `<div class="field"><label for="f-plate">${t("Plader")}</label><select id="f-plate">
      <option value="0">${t("Alle {n} plader", { n: file.plates.length })}</option>
      ${file.plates.map((p) => `<option value="${p.index}">${t("Plade")} ${p.index}${p.est_time_s ? ` · ${fmtDur(p.est_time_s)}` : ""}</option>`).join("")}</select></div>` : ""}
    <div class="field"><label for="f-pin">${t("Hvilke printere må printe den?")}</label><select id="f-pin">
      <option value="">${t("Alle printere, der passer")}</option>
      ${groups.length ? `<optgroup label="${t("Gruppe")}">${groups.map((g) => `<option value="g:${esc(g)}" ${pin === `g:${g}` ? "selected" : ""}>${esc(g)}</option>`).join("")}</optgroup>` : ""}
      <optgroup label="${t("Printer")}">${printers.map((p) => `<option value="p:${p.id}" ${pin === `p:${p.id}` ? "selected" : ""}>${esc(p.name)}${p.model ? ` (${esc(p.model)})` : ""}</option>`).join("")}</optgroup>
    </select></div>
    <div class="field"><label for="f-note">${t("Note")} <span class="hint">(${t("valgfri")})</span></label>
      <input id="f-note" maxlength="200" value="${esc(it.note || "")}" placeholder="${t("Fx ordre 1042 eller rød farve")}"></div>
    <details><summary class="hint" style="cursor:pointer">${t("Flere valg")}</summary><div class="form" style="margin-top:.7rem">
      <label class="check"><input type="checkbox" id="f-any" ${it.options?.any_model ? "checked" : ""}><span>${t("Må printes på alle printermodeller")}
        <small>${t("Normalt sendes en fil kun til den printermodel, den er slicet til.")}</small></span></label>
      <label class="check"><input type="checkbox" id="f-color" ${it.options?.match_color ? "checked" : ""}><span>${t("Farven skal passe")}
        <small>${t("Kun printere med den rigtige farve i AMS får jobbet.")}</small></span></label>
      <label class="check"><input type="checkbox" id="f-held" ${it.held ? "checked" : ""}><span>${t("Sæt på hold")}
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
      time = ps.reduce((a, p) => a + (p.est_time_s || 0), 0); grams = ps.reduce((a, p) => a + (p.filament_g || 0), 0);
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
  const printers = await act(getPrinters) || [];
  if (!file) {
    const files = await act(() => api("/api/library/files")) || [];
    const { el, close } = openModal(`<h2>${t("Læg i kø")}</h2>
      <p>${t("Vælg en fil fra dit bibliotek.")}</p>
      <input class="search" id="pk-q" placeholder="${t("Søg…")}" style="max-width:none;width:100%">
      <div class="pick-list" id="pk-list"></div>
      <div class="btn-row"><a class="btn" href="#/library" id="pk-up">${t("Upload nye filer")}</a></div>`, { wide: true });
    const draw = () => {
      const q = el.querySelector("#pk-q").value.toLowerCase();
      const shown = files.filter((f) => f.name.toLowerCase().includes(q));
      el.querySelector("#pk-list").innerHTML = shown.length ? shown.map((f) => `<button data-id="${f.id}">${thumb(f.thumbnail_url)}
        <span><strong>${esc(f.name)}</strong><br><small>${facts(f).join(" · ")}</small></span><small>${f.print_count ? `${t("printet")} ${f.print_count}×` : ""}</small></button>`).join("")
        : `<p class="hint">${files.length ? t("Ingen filer matcher.") : t("Biblioteket er tomt. Upload dine .gcode- eller .3mf-filer først.")}</p>`;
      el.querySelectorAll("#pk-list button").forEach((b) => b.onclick = () => { close(); addDialog(files.find((f) => f.id === +b.dataset.id)); });
    };
    el.querySelector("#pk-q").oninput = draw;
    el.querySelector("#pk-up").onclick = close;
    draw();
    el.querySelector("#pk-q").focus();
    return;
  }
  const { el, close } = openModal(`<h2>${t("Læg i kø")}</h2>
    <div style="display:flex;gap:.8rem;align-items:center;margin-bottom:1rem">${thumb(file.thumbnail_url)}
      <div><strong>${esc(file.name)}</strong><div class="hint">${facts(file).join(" · ")}</div></div></div>
    ${!file.sliced && file.ext === ".3mf" ? `<div class="alert warn">${t("Filen er ikke slicet. Åbn den i Bambu Studio eller OrcaSlicer, slice den og gem den som .gcode.3mf, så printeren kan bruge den.")}</div>` : ""}
    <form class="form" id="f">${optionsForm({ copies: 1, priority: 0 }, printers, file)}
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" id="f-cancel">${t("Annuller")}</button>
      <button class="btn primary" type="submit">${t("Læg i kø")}</button></div></form>`);
  wireSteppers(el);
  const getPrio = wireSeg(el, "prio");
  wireTotal(el, file);
  el.querySelector("#f-cancel").onclick = close;
  el.querySelector("#f").onsubmit = async (e) => {
    e.preventDefault();
    const body = { file_id: file.id, plate: el.querySelector("#f-plate") ? +el.querySelector("#f-plate").value : 1, ...readOptions(el, getPrio) };
    const r = await act(() => api("/api/queue/items", { method: "POST", body }));
    if (r) {
      close();
      toast(t("{name} lagt i køen", { name: file.name }));
      if (!location.hash.startsWith("#/queue")) location.hash = "#/queue";
    }
  };
}

export async function editDialog(it) {
  const printers = await act(getPrinters) || [];
  const { el, close } = openModal(`<h2>${esc(it.name)}</h2>
    <form class="form" id="f">${optionsForm(it, printers, null)}
    <div class="btn-row"><button type="button" class="btn danger" id="f-del">${t("Fjern fra køen")}</button><span class="spacer"></span>
      <button type="button" class="btn" id="f-top">${t("Flyt øverst")}</button>
      <button class="btn primary" type="submit">${t("Gem")}</button></div></form>`);
  wireSteppers(el);
  const getPrio = wireSeg(el, "prio");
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

// Choose a printer and start one copy now. `it` is a queue item, or {file} to print a library file directly.
export async function printNowDialog(it, file = null) {
  const printers = await act(getPrinters) || [];
  let fits = null;
  if (it) fits = new Map(((await act(() => api(`/api/queue/items/${it.id}`)))?.fits || []).map((f) => [f.printer_id, f]));
  const ext = it ? it.ext : file.ext;
  const reason = (p) => {
    if (!p.can_start) return p.needs === "clear_plate" || p.needs === "failed" ? t("Pladen skal tømmes") : p.display_status === "offline" ? t("Offline") : t("Optaget");
    if (fits && fits.get(p.id) && !fits.get(p.id).ok) return fits.get(p.id).reason;
    if (!p.accepts.includes(ext)) return t("Tager ikke {ext}", { ext });
    return null;
  };
  const name = it ? it.name : file.name;
  const { el, close } = openModal(`<h2>${t("Print {name} nu", { name })}</h2>
    <p>${t("Vælg en ledig printer. Printet starter med det samme.")}</p>
    <div class="printer-pick">${printers.map((p) => { const why = reason(p); return `<button data-id="${p.id}" ${why ? "disabled" : ""}>
      <strong>${esc(p.name)}</strong><small>${why ? esc(why) : `${t("Klar")}${p.model ? ` · ${esc(p.model)}` : ""}`}</small></button>`; }).join("")
      || `<p class="hint">${t("Du har ingen printere endnu.")}</p>`}</div>`, { wide: true });
  el.querySelectorAll(".printer-pick button:not(:disabled)").forEach((b) => b.onclick = async () => {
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

export { swatches };
