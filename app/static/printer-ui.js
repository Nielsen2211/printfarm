// Printer building blocks used by several pages: status text, card, tile, details drawer, add-printer flow.
import { $, $$, act, api, confirmModal, deferWhileTouching, esc, fmtDur, fmtTemp, fmtWhen, icon, ring, toast } from "./ui.js";
import { KIND_INFO, NEEDS, STATUS_ICON, STATUS_LABEL, t } from "./i18n.js";
import { placements, profile, store, subscribe } from "./store.js";
import { bindPrinterSections, printerCardNote, printerSectionsHtml } from "./extensions.js";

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

function subline(p) {
  const st = p.state, s = shown(p);
  if (s === "printing" && st.remaining_s != null) return `${t("Færdig")} ${fmtWhen(st.remaining_s)}`;
  if (s === "offline") return st.error || t("Ingen forbindelse");
  if (p.needs) return NEEDS[p.needs].help;
  if (s === "ready" || s === "idle") return t("Klar til næste print");
  return st.error || "";
}

/** Clear-plate quick button, used on cards, tiles and the to-do list. */
export const clearBtn = (p, cls = "sm") =>
  `<button class="btn success ${cls}" data-clear="${p.id}" title="${t("Pladen er tømt")}">${icon("check")}${t("Tømt")}</button>`;

/** Wire up [data-clear], [data-open], [data-resume] inside el. */
export function bindPrinterActions(el) {
  $$("[data-clear]", el).forEach((b) => b.onclick = (e) => {
    e.stopPropagation();
    act(() => api(`/api/printers/${b.dataset.clear}/clear-plate`, { method: "POST" }));
  });
  $$("[data-resume]", el).forEach((b) => b.onclick = (e) => {
    e.stopPropagation();
    act(() => api(`/api/printers/${b.dataset.resume}/resume`, { method: "POST" }));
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
  const job = st.job_name && !["ready", "idle", "offline"].includes(s) ? st.job_name : (s === "offline" ? t("Ingen forbindelse") : t("Ingen print i gang"));
  let action = "";
  if (canClear(p)) action = clearBtn(p);
  else if (p.needs === "paused") action = `<button class="btn sm primary" data-resume="${p.id}">${icon("play")}${t("Fortsæt")}</button>`;
  return `<article class="card hover pcard st-${s}" data-open="${p.id}" tabindex="0" aria-label="${esc(p.name)}: ${esc(statusLabel(p))}">
    <div class="top"><div><div class="pname">${esc(p.name)}</div>
      <div class="pmeta">${p.model ? `<span>${esc(p.model)}</span>` : ""}${p.group ? `<span>${icon("pin")} ${esc(p.group)}</span>` : ""}</div></div>
      ${statusBadge(p)}</div>
    <div class="mid">${art}<div><div class="job">${esc(job)}</div><div class="when">${esc(subline(p))}</div>${printerCardNote(p)}</div></div>
    <div class="foot"><span class="temps">${icon("thermo")} ${fmtTemp(st.nozzle_temp)} <span class="faint">${t("dyse")}</span> · ${fmtTemp(st.bed_temp)} <span class="faint">${t("plade")}</span></span>
      <span class="spacer"></span>${action}</div>
  </article>`;
}

export function printerTile(p) {
  const st = p.state, s = shown(p);
  const showBar = ["printing", "paused"].includes(st.status) && st.progress != null;
  const sub = st.job_name && !["ready", "idle"].includes(s) ? st.job_name : (s === "offline" ? st.error || "" : "");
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
  if (canClear(p)) return t("Tøm pladen først.");
  if (p.display_status === "offline") return t("Printeren er offline.");
  if (isActive(p)) return t("Printeren er i gang.");
  if (p.display_status === "error") return t("Printeren har en fejl.");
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
      <button class="btn ghost icon-only close" aria-label="${t("Luk")}">${icon("x")}</button>
      <h2>${esc(p.name)}</h2>
      <div class="row" style="margin-top:.5rem">${statusBadge(p)}<span class="faint">${esc([p.model, p.group].filter(Boolean).join(" · "))}</span></div>
      ${hasJob ? `<div class="row" style="margin-top:1.1rem;gap:1rem">${st.progress != null ? ring(st.progress, 72) : ""}
        <div style="min-width:0"><div style="font-weight:700;font-size:1.05rem">${esc(st.job_name)}</div>
        <div class="muted">${st.remaining_s != null ? `${fmtDur(st.remaining_s)} ${t("tilbage")} · ${t("færdig")} ${fmtWhen(st.remaining_s)}` : ""}</div>
        ${st.layer != null && st.total_layers ? `<div class="faint">${t("Lag")} ${st.layer} ${t("af")} ${st.total_layers}</div>` : ""}</div></div>` : ""}
    </div>
    <div class="drawer-body">
      ${st.error ? `<div class="dsec"><div class="alert ${s === "offline" ? "warn" : ""}">${icon("alert")}<span>${esc(st.error)}</span></div></div>` : ""}
      ${p.needs ? `<div class="dsec"><p style="margin:0 0 .8rem">${esc(NEEDS[p.needs].help)}</p><div class="btn-row">
        ${canClear(p) ? `<button class="btn success lg" data-a="clear-plate">${icon("check")}${t("Pladen er tømt")}</button>` : ""}
        ${p.needs === "paused" && caps.has("resume") ? `<button class="btn primary lg" data-a="resume">${icon("play")}${t("Fortsæt print")}</button>` : ""}
      </div></div>` : ""}
      ${printerSectionsHtml(p, true)}
      ${isActive(p) ? `<div class="dsec"><h3>${t("Styring")}</h3><div class="btn-row">
        ${caps.has("pause") && st.status === "printing" ? `<button class="btn" data-a="pause">${icon("pause")}${t("Pause")}</button>` : ""}
        ${caps.has("resume") && st.status === "paused" && p.needs !== "paused" ? `<button class="btn primary" data-a="resume">${icon("play")}${t("Fortsæt")}</button>` : ""}
        ${caps.has("cancel") ? `<button class="btn danger-ghost" data-a="cancel">${icon("stop")}${t("Stop print")}</button>` : ""}
      </div></div>` : ""}
      ${caps.has("print") && !isActive(p) ? `<div class="dsec"><h3>${t("Start et print")}</h3>
        <label class="drop" id="drop"><input type="file" id="file" accept="${p.accepts.join(",")}">
          ${icon("upload", "lg")}<strong id="drop-text">${t("Vælg en fil")}</strong><span class="hint">${t("eller træk den hertil")} · ${p.accepts.join(", ")}</span></label>
        <div class="btn-row" style="margin-top:.7rem"><button class="btn primary" id="start" disabled>${icon("play")}${t("Start print")}</button>
        <span class="hint">${esc(p.can_start ? "" : whyNot(p))}</span></div></div>` : ""}
      <div class="dsec"><h3>${t("Temperaturer")}</h3><dl class="kv">
        <dt>${t("Dyse")}</dt><dd>${fmtTemp(st.nozzle_temp, st.nozzle_target)}</dd>
        <dt>${t("Plade")}</dt><dd>${fmtTemp(st.bed_temp, st.bed_target)}</dd>
        ${st.chamber_temp != null ? `<dt>${t("Kammer")}</dt><dd>${fmtTemp(st.chamber_temp)}</dd>` : ""}</dl></div>
      ${ams.length ? `<div class="dsec"><h3>${t("Filament i AMS")}</h3><div class="ams">${ams.map((a) =>
        `<span class="spool"><i style="background:${esc(a.color)}"></i>${esc(a.type)}${a.remain >= 0 ? ` · ${a.remain}%` : ""}</span>`).join("")}</div></div>` : ""}
      ${printerSectionsHtml(p)}
      <div class="dsec"><h3>${t("Printer")}</h3><dl class="kv">
        <dt>${t("Type")}</dt><dd>${esc(KIND_INFO[p.kind]?.label || p.kind)}</dd>
        ${p.model ? `<dt>${t("Model")}</dt><dd>${esc(p.model)}</dd>` : ""}
        ${p.group ? `<dt>${t("Placering")}</dt><dd>${esc(p.group)}</dd>` : ""}</dl>
        <div class="btn-row" style="margin-top:.9rem"><a class="btn sm" href="#/printers/${p.id}">${icon("edit")}${t("Rediger")}</a></div></div>
    </div>`;

  $(".close", d).onclick = closePrinter;
  bindPrinterSections(d, p);
  $$("[data-a]", d).forEach((b) => b.onclick = async () => {
    const a = b.dataset.a;
    if (a === "cancel" && !(await confirmModal(t("Stop printet?"), t("Printet på {name} bliver afbrudt og kan ikke fortsættes.", { name: p.name }), t("Stop print"), true))) return;
    act(() => api(`/api/printers/${p.id}/${a}`, { method: "POST" }), a === "clear-plate" ? t("{name} er klar igen", { name: p.name }) : null);
  });
  const file = $("#file", d);
  if (file) {
    const start = $("#start", d), drop = $("#drop", d);
    const update = () => {
      start.disabled = !keptFile || !p.can_start;
      $("#drop-text", d).textContent = keptFile ? keptFile.name : t("Vælg en fil");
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
      start.innerHTML = `<span class="spinner" style="width:16px;height:16px;border-width:2px"></span>${t("Sender til printeren…")}`;
      const ok = await act(() => api(`/api/printers/${p.id}/print`, { method: "POST", body: fd }), t("Print startet på {name}", { name: p.name }));
      if (ok) keptFile = null;
      renderDrawer();
    };
    update();
  }
}

// ---------------------------------------------------------------- add / edit printer
/**
 * Guided add-printer flow: find on network or pick a type → fill in → test → save.
 * mount(el, { onAdded(printer), onCancel }) . Also used by the setup wizard.
 */
export function addPrinterFlow(el, { onAdded, onCancel, compact = false } = {}) {
  const st = { step: "pick", kind: null, values: {}, found: null, scanning: false, test: null };

  const draw = () => {
    if (st.step === "pick") drawPick();
    else if (st.step === "details") drawDetails();
  };

  function drawPick() {
    el.innerHTML = `
      <div class="card pad-lg" style="margin-bottom:1rem">
        <div class="row" style="align-items:flex-start;gap:1rem">
          <div class="choice-icon" style="width:44px;height:44px;border-radius:13px;display:grid;place-items:center;background:var(--accent-soft);color:var(--accent);flex:none">${icon("wifi")}</div>
          <div style="flex:1"><h3>${t("Find printere automatisk")}</h3>
          <p class="muted" style="margin:.2rem 0 .9rem">${t("Vi kigger efter printere på dit netværk. Det tager et par sekunder.")}</p>
          <div id="found"></div></div></div>
      </div>
      <h3 style="margin:1.3rem 0 .7rem">${t("Eller vælg din printertype")}</h3>
      <div class="choices">${Object.entries(KIND_INFO).map(([k, i]) => `
        <button class="choice" data-kind="${k}"><span class="choice-icon">${icon(i.icon)}</span>
        <strong>${esc(i.label)}</strong><p>${esc(i.examples)}</p></button>`).join("")}</div>
      ${onCancel && !compact ? `<div class="btn-row" style="margin-top:1.3rem"><button class="btn ghost" id="cancel">${t("Annuller")}</button></div>` : ""}`;
    $$("[data-kind]", el).forEach((b) => b.onclick = () => pick(b.dataset.kind));
    if ($("#cancel", el)) $("#cancel", el).onclick = onCancel;
    drawFound();
    if (st.found === null && !st.scanning) scan();
  }

  function drawFound() {
    const box = $("#found", el);
    if (!box) return;
    if (st.scanning) { box.innerHTML = `<div class="row muted"><span class="spinner"></span>${t("Søger på netværket…")}</div>`; return; }
    const list = st.found || [];
    box.innerHTML = list.length ? `<div class="found">${list.map((f, i) => `
      <button class="found-item" data-f="${i}" ${f.known ? "disabled" : ""}><span class="ti">${icon("printer")}</span>
        <div><strong>${esc(f.name || KIND_INFO[f.kind].label)}</strong><div class="hint">${esc([KIND_INFO[f.kind].label, f.model, f.host].filter(Boolean).join(" · "))}</div></div>
        ${f.known ? `<span class="tag">${t("Tilføjet")}</span>` : icon("chevron")}</button>`).join("")}</div>
      <button class="btn ghost sm" id="rescan" style="margin-top:.6rem">${icon("search")}${t("Søg igen")}</button>`
      : `<div class="row" style="flex-wrap:wrap"><span class="muted">${t("Vi fandt ingen printere. Vælg typen herunder, så hjælper vi dig med at finde oplysningerne.")}</span>
         <button class="btn sm" id="rescan">${icon("search")}${t("Søg igen")}</button></div>`;
    $$("[data-f]", box).forEach((b) => b.onclick = () => {
      const f = list[+b.dataset.f];
      pick(f.kind, { host: f.host, serial: f.serial || "", _name: f.name || "", _model: f.model || "" });
    });
    $("#rescan", box).onclick = scan;
  }

  async function scan() {
    st.scanning = true; drawFound();
    try { st.found = await api("/api/discover"); } catch { st.found = []; }
    st.scanning = false; drawFound();
  }

  function pick(kind, prefill = {}) {
    st.kind = kind;
    st.values = { ...prefill };
    st.test = null;
    st.step = "details";
    draw();
  }

  function suggestName() {
    const model = st.values._model || "";
    const base = model ? (st.kind === "bambu" ? `Bambu ${model}` : model) : KIND_INFO[st.kind].label;
    const names = new Set([...store.printers.values()].map((p) => p.name));
    if (!names.has(base)) return base;
    let n = 2;
    while (names.has(`${base} ${n}`)) n++;
    return `${base} ${n}`;
  }

  function drawDetails() {
    const info = KIND_INFO[st.kind];
    const places = placements();
    const farmish = profile() !== "hobby" || places.length > 0;
    el.innerHTML = `
      <button class="btn ghost sm" id="back" style="margin-bottom:.8rem">${icon("back")}${t("Tilbage")}</button>
      <div class="two" style="grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:1.4rem">
        <form class="card pad-lg form" id="pf" novalidate>
          <div class="row"><span class="choice-icon" style="width:40px;height:40px;border-radius:12px;display:grid;place-items:center;background:var(--accent-soft);color:var(--accent)">${icon(info.icon)}</span>
            <div><h2>${esc(info.label)}</h2><span class="hint">${esc(info.hint)}</span></div></div>
          ${info.fields.map((f) => `<div class="field"><label for="cfg-${f.key}">${esc(f.label)}${f.required ? "" : ` <span class="faint">(${t("valgfri")})</span>`}</label>
            <input id="cfg-${f.key}" data-key="${f.key}" type="${f.secret ? "password" : f.type || "text"}" ${f.required ? "required" : ""} autocomplete="off" spellcheck="false"
              value="${esc(st.values[f.key] ?? f.default ?? "")}" placeholder="${esc(f.placeholder || "")}">
            ${f.hint ? `<span class="hint">${f.hint}</span>` : ""}</div>`).join("")}
          <div class="field"><label for="name">${t("Hvad skal printeren hedde?")}</label>
            <input id="name" maxlength="60" required value="${esc(st.values._displayName || suggestName())}">
            <span class="hint">${t("Fx \"Bambu i stuen\" eller \"Store Bertha\". Du kan altid ændre det.")}</span></div>
          ${farmish ? `<div class="field"><label for="group">${t("Placering")} <span class="faint">(${t("valgfri")})</span></label>
            <input id="group" maxlength="40" value="${esc(st.values._group || "")}" placeholder="${t("Fx Værksted, Garage eller Hylde A")}">
            ${places.length ? `<div class="place-chips">${places.map((g) => `<button type="button" class="chip" data-g="${esc(g)}">${icon("pin")}${esc(g)}</button>`).join("")}</div>` : ""}
            <span class="hint">${t("Printere med samme placering vises samlet på oversigten.")}</span></div>` : ""}
          <div id="test"></div>
          <div class="btn-row end"><button class="btn primary lg" type="submit" id="go">${icon("wifi")}${t("Forbind og tilføj")}</button></div>
        </form>
        ${info.steps.length ? `<aside class="card pad-lg" style="background:var(--bg-2);box-shadow:none">
          <h3 style="margin-bottom:.8rem">${icon("info")} ${t("Sådan finder du oplysningerne")}</h3>
          <ol style="margin:0;padding-left:1.2rem;display:grid;gap:.6rem;color:var(--ink-2)">${info.steps.map((s) => `<li>${s}</li>`).join("")}</ol>
        </aside>` : "<div></div>"}
      </div>`;
    $("#back", el).onclick = () => { st.step = "pick"; draw(); };
    $$("[data-g]", el).forEach((b) => b.onclick = () => { $("#group", el).value = b.dataset.g; });
    $("#pf", el).onsubmit = (e) => { e.preventDefault(); submit(); };
    drawTest();
  }

  function collect() {
    const config = {};
    $$("[data-key]", el).forEach((i) => { if (i.value.trim() !== "") config[i.dataset.key] = i.type === "number" ? Number(i.value) : i.value.trim(); });
    st.values = { ...st.values, ...config, _displayName: $("#name", el).value, _group: $("#group", el)?.value || "" };
    return config;
  }

  function drawTest() {
    const box = $("#test", el);
    if (!box) return;
    const tt = st.test;
    if (!tt) { box.innerHTML = ""; return; }
    setTimeout(() => box.scrollIntoView({ block: "nearest", behavior: "smooth" }), 30);
    if (tt.running) box.innerHTML = `<div class="test-box"><span class="spinner"></span><div>${t("Forbinder til printeren…")}<div class="hint">${t("Det kan tage op til 10 sekunder.")}</div></div></div>`;
    else if (tt.ok) box.innerHTML = `<div class="test-box ok">${icon("check")}<div>${t("Forbundet!")}</div></div>`;
    else box.innerHTML = `<div class="test-box err">${icon("alert")}<div>${esc(tt.error || t("Kunne ikke forbinde"))}
      ${KIND_INFO[st.kind].tips.length ? `<ul>${KIND_INFO[st.kind].tips.map((x) => `<li>${x}</li>`).join("")}</ul>` : ""}
      <div class="btn-row" style="margin-top:.8rem"><button type="button" class="btn sm" id="retry">${t("Prøv igen")}</button>
      <button type="button" class="btn sm ghost" id="anyway">${t("Tilføj alligevel")}</button></div></div></div>`;
    if ($("#retry", box)) $("#retry", box).onclick = submit;
    if ($("#anyway", box)) $("#anyway", box).onclick = () => save(collect());
  }

  async function submit() {
    const form = $("#pf", el);
    if (!form.reportValidity()) return;
    const config = collect();
    st.test = { running: true }; drawTest();
    $("#go", el).disabled = true;
    let res;
    try { res = await api("/api/printers/test", { method: "POST", body: { kind: st.kind, config } }); }
    catch (e) { res = { ok: false, error: e.message }; }
    st.test = res; drawTest();
    $("#go", el).disabled = false;
    if (res.ok) {
      if (!st.values._model && res.state?.extra?.model) st.values._model = res.state.extra.model;
      setTimeout(() => save(config), 500);
    }
  }

  async function save(config) {
    const body = { name: st.values._displayName.trim() || suggestName(), kind: st.kind, model: st.values._model || "",
      group: (st.values._group || "").trim(), position: store.printers.size, config };
    const p = await act(() => api("/api/printers", { method: "POST", body }), t("{name} er tilføjet", { name: body.name }));
    if (p && p.id) { store.printers.set(p.id, p); onAdded?.(p); }
  }

  draw();
}

/** Edit form for an existing printer. */
export function editPrinterForm(el, p, { onDone }) {
  const info = KIND_INFO[p.kind] || KIND_INFO.simulator;
  const places = placements();
  el.innerHTML = `<div class="two" style="grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:1.4rem">
    <form class="card pad-lg form" id="pf" novalidate>
      <div class="two">
        <div class="field"><label for="name">${t("Navn")}</label><input id="name" required maxlength="60" value="${esc(p.name)}"></div>
        <div class="field"><label for="model">${t("Model")}</label><input id="model" value="${esc(p.model)}" placeholder="P1S, X1C, Voron 2.4 …"></div>
      </div>
      <div class="field"><label for="group">${t("Placering")} <span class="faint">(${t("valgfri")})</span></label>
        <input id="group" maxlength="40" value="${esc(p.group)}" placeholder="${t("Fx Værksted, Garage eller Hylde A")}">
        ${places.length ? `<div class="place-chips">${places.map((g) => `<button type="button" class="chip" data-g="${esc(g)}">${icon("pin")}${esc(g)}</button>`).join("")}</div>` : ""}</div>
      <h3 style="margin-top:.4rem">${t("Forbindelse")} · ${esc(info.label)}</h3>
      ${info.fields.map((f) => `<div class="field"><label for="cfg-${f.key}">${esc(f.label)}</label>
        <input id="cfg-${f.key}" data-key="${f.key}" type="${f.secret ? "password" : f.type || "text"}" ${f.required ? "required" : ""} autocomplete="off"
          value="${esc(p.config[f.key] ?? "")}" placeholder="${esc(f.placeholder || "")}">${f.hint ? `<span class="hint">${f.hint}</span>` : ""}</div>`).join("")}
      <label class="row" style="cursor:pointer"><span class="switch"><input type="checkbox" id="enabled" ${p.enabled ? "checked" : ""}><span></span></span>${t("Forbundet")}</label>
      <div id="test"></div>
      <div class="btn-row"><button type="button" class="btn danger-ghost" id="del">${icon("trash")}${t("Slet")}</button><span class="spacer"></span>
        <button type="button" class="btn" id="testbtn">${icon("wifi")}${t("Test forbindelse")}</button>
        <button class="btn primary" type="submit">${t("Gem")}</button></div>
    </form><div></div></div>`;
  $$("[data-g]", el).forEach((b) => b.onclick = () => { $("#group", el).value = b.dataset.g; });
  const config = () => Object.fromEntries($$("[data-key]", el).filter((i) => i.value !== "").map((i) => [i.dataset.key, i.type === "number" ? Number(i.value) : i.value.trim()]));
  $("#testbtn", el).onclick = async () => {
    const box = $("#test", el);
    box.innerHTML = `<div class="test-box"><span class="spinner"></span>${t("Forbinder til printeren…")}</div>`;
    let r;
    try { r = await api("/api/printers/test", { method: "POST", body: { kind: p.kind, config: config(), printer_id: p.id } }); }
    catch (e) { r = { ok: false, error: e.message }; }
    box.innerHTML = r.ok ? `<div class="test-box ok">${icon("check")}${t("Forbundet!")}</div>`
      : `<div class="test-box err">${icon("alert")}<div>${esc(r.error)}${info.tips.length ? `<ul>${info.tips.map((x) => `<li>${x}</li>`).join("")}</ul>` : ""}</div></div>`;
  };
  $("#pf", el).onsubmit = async (e) => {
    e.preventDefault();
    if (!e.target.reportValidity()) return;
    const body = { name: $("#name", el).value, kind: p.kind, model: $("#model", el).value, group: $("#group", el).value,
      position: p.position, enabled: $("#enabled", el).checked, config: config() };
    const r = await act(() => api(`/api/printers/${p.id}`, { method: "PUT", body }), t("Gemt"));
    if (r?.id) { store.printers.set(r.id, r); onDone?.(); }
  };
  $("#del", el).onclick = async () => {
    if (!(await confirmModal(t("Slet {name}?", { name: p.name }), t("Printeren og dens historik fjernes fra PrintFarm. Selve printeren påvirkes ikke."), t("Slet"), true))) return;
    if (await act(() => api(`/api/printers/${p.id}`, { method: "DELETE" }), t("{name} er slettet", { name: p.name }))) {
      store.printers.delete(p.id); onDone?.();
    }
  };
}

export { toast };
