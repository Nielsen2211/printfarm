// PrintFarm dashboard. Plain ES modules, no build step.
import { t, STATUS_LABEL, NEEDS_LABEL, KIND_INFO } from "./i18n.js";
import * as filamentPage from "./filament.js";
import * as statsPage from "./stats.js";
import * as notifyPage from "./notify.js";

const $ = (sel, el = document) => el.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const store = { printers: new Map(), filter: "all", openId: null, connected: false };

// ---------------------------------------------------------------- api
async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {},
    ...opts,
    body: opts.body && !(opts.body instanceof FormData) ? JSON.stringify(opts.body) : opts.body,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

function toast(msg, err = false) {
  const el = document.createElement("div");
  el.className = "toast" + (err ? " err" : "");
  el.textContent = msg;
  $("#toasts").append(el);
  setTimeout(() => el.remove(), err ? 6000 : 3000);
}

async function act(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg); return r; }
  catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- live
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => { store.connected = true; $("#conn").classList.add("ok"); };
  ws.onclose = () => {
    store.connected = false; $("#conn").classList.remove("ok");
    setTimeout(connect, 2000);
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    window.dispatchEvent(new CustomEvent("pf:ws", {detail: msg}));
    if (msg.type === "snapshot") store.printers = new Map(msg.printers.map((p) => [p.id, p]));
    if (msg.type === "update") {
      msg.printers.forEach((p) => store.printers.set(p.id, p));
      (msg.removed || []).forEach((id) => store.printers.delete(id));
    }
    onData();
  };
}

// Don't redraw while a mouse button or finger is down, or a click can land on a replaced element.
let pointerDown = false, pendingRender = false;
document.addEventListener("pointerdown", () => { pointerDown = true; }, true);
document.addEventListener("pointerup", () => {
  setTimeout(() => { pointerDown = false; if (pendingRender) { pendingRender = false; onData(); } }, 150);
}, true);

function onData() {
  if (pointerDown) { pendingRender = true; return; }
  const r = route();
  if (r === "dashboard") renderDashboard();
  if (store.openId != null) renderDrawer();
}

// ---------------------------------------------------------------- helpers
function fmtDur(s) {
  if (s == null) return "";
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  if (h >= 24) return `${Math.floor(h / 24)}d ${h % 24}t`;
  if (h) return `${h}t ${m}m`;
  return m ? `${m}m` : `${s}s`;
}
const fmtClock = (d) => d.toLocaleTimeString("da-DK", { hour: "2-digit", minute: "2-digit" });
const fmtTemp = (a, b) => a == null ? "–" : `${Math.round(a)}°` + (b ? ` / ${Math.round(b)}°` : "");

// The status we show: "needs you" reasons win over the raw printer status.
const shown = (p) => p.needs || p.display_status;

function bigText(p) {
  const st = p.state;
  switch (shown(p)) {
    case "printing": return st.remaining_s != null ? fmtDur(st.remaining_s) : `${Math.round(st.progress || 0)}%`;
    case "preparing": return t("Forbereder");
    default: return NEEDS_LABEL[p.needs] || STATUS_LABEL[p.display_status] || p.display_status;
  }
}

const FILTERS = [
  ["all", "Alle", () => true],
  ["needs", "Har brug for dig", (p) => !!p.needs],
  ["printing", "Printer", (p) => ["printing", "preparing"].includes(p.display_status) && !p.needs],
  ["ready", "Klar", (p) => ["ready", "idle"].includes(p.display_status)],
  ["offline", "Offline", (p) => p.display_status === "offline"],
];

// ---------------------------------------------------------------- dashboard
let clockTimer;
function renderDashboard() {
  const main = $("#main");
  const list = [...store.printers.values()];
  if (!list.length) {
    main.innerHTML = `<div class="panel empty">
      <h1>${t("Velkommen til PrintFarm")}</h1>
      <p>${t("Tilføj din første printer for at se den her. Har du ingen printer ved hånden, kan du prøve med en demo-farm af simulerede printere.")}</p>
      <div class="btn-row" style="justify-content:center">
        <a class="btn primary" href="#/printers/new">${t("Tilføj printer")}</a>
        <button class="btn" id="demo">${t("Prøv med demo-printere")}</button>
      </div></div>`;
    $("#demo").onclick = addDemo;
    return;
  }
  const counts = Object.fromEntries(FILTERS.map(([k, , f]) => [k, list.filter(f).length]));
  const printing = list.filter((p) => p.state.status === "printing").length;
  const nextDone = list.filter((p) => p.state.status === "printing" && p.state.remaining_s != null)
    .sort((a, b) => a.state.remaining_s - b.state.remaining_s)[0];

  if (!$("#dash")) {
    main.innerHTML = `<div id="dash">
      <section class="top">
        <div class="card clock"><div class="date" id="date"></div><div class="time" id="time"></div></div>
        <button class="card stat needs" data-f="needs"><span class="label"><span class="dot" style="background:var(--paused)"></span>${t("Har brug for dig")}</span><span class="value" id="c-needs"></span><span class="sub" id="c-needs-sub"></span></button>
        <button class="card stat" data-f="printing"><span class="label"><span class="dot" style="background:var(--printing)"></span>${t("Printer nu")}</span><span class="value" id="c-printing"></span><span class="sub" id="c-printing-sub"></span></button>
        <button class="card stat" data-f="ready"><span class="label"><span class="dot" style="background:var(--ready)"></span>${t("Klar")}</span><span class="value" id="c-ready"></span><span class="sub">${t("kan starte nyt print")}</span></button>
        <button class="card stat" data-f="offline"><span class="label"><span class="dot" style="background:var(--offline)"></span>${t("Offline")}</span><span class="value" id="c-offline"></span><span class="sub">${t("ingen forbindelse")}</span></button>
      </section>
      <div class="toolbar" id="filters"></div>
      <div id="groups"></div></div>`;
    main.querySelectorAll("[data-f]").forEach((b) => b.onclick = () => { store.filter = b.dataset.f; renderDashboard(); });
    tickClock();
    clearInterval(clockTimer);
    clockTimer = setInterval(tickClock, 1000);
  }
  $("#c-needs").textContent = counts.needs;
  $("#c-needs-sub").textContent = counts.needs ? summarizeNeeds(list) : t("alt kører");
  $("#c-printing").textContent = `${printing}/${list.length}`;
  $("#c-printing-sub").textContent = nextDone ? `${t("næste færdig")} ${fmtClock(new Date(Date.now() + nextDone.state.remaining_s * 1000))}` : t("ingen i gang");
  $("#c-ready").textContent = counts.ready;
  $("#c-offline").textContent = counts.offline;

  $("#filters").innerHTML = FILTERS.map(([k, label]) =>
    `<button class="chip" data-k="${k}" aria-pressed="${store.filter === k}">${t(label)}<span class="n">${counts[k]}</span></button>`).join("");
  $("#filters").querySelectorAll(".chip").forEach((c) => c.onclick = () => { store.filter = c.dataset.k; renderDashboard(); });

  const f = FILTERS.find(([k]) => k === store.filter)[2];
  const groups = new Map();
  list.filter(f).forEach((p) => {
    const g = p.group || t("Printere");
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(p);
  });
  const html = [...groups.entries()].map(([g, ps]) => {
    const n = ps.filter((p) => p.needs).length;
    return `<section class="group"><div class="group-head"><h2>${esc(g)}</h2>
      <span class="meta">${ps.length} ${ps.length === 1 ? t("printer") : t("printere")}${n ? ` · ${n} ${t("har brug for dig")}` : ""}</span></div>
      <div class="grid">${ps.map(tile).join("")}</div></section>`;
  }).join("") || `<div class="panel empty"><p>${t("Ingen printere matcher filteret.")}</p></div>`;
  $("#groups").innerHTML = html;
  $("#groups").querySelectorAll(".tile").forEach((el) => el.onclick = (e) => {
    if (e.target.closest(".quick")) return;
    openDrawer(+el.dataset.id);
  });
  $("#groups").querySelectorAll(".quick").forEach((b) => b.onclick = () =>
    act(() => api(`/api/printers/${b.dataset.id}/clear-plate`, { method: "POST" })));
}

function summarizeNeeds(list) {
  const c = {};
  list.forEach((p) => p.needs && (c[p.needs] = (c[p.needs] || 0) + 1));
  return Object.entries(c).map(([k, n]) => `${n} ${NEEDS_LABEL[k].toLowerCase()}`).join(" · ");
}

function tile(p) {
  const s = shown(p), st = p.state;
  const showBar = ["printing", "paused"].includes(st.status) && st.progress != null;
  const quick = p.needs === "clear_plate" || p.needs === "failed"
    ? `<button class="btn small quick" data-id="${p.id}" title="${t("Markér pladen som ryddet")}">✓ ${t("Ryddet")}</button>` : "";
  return `<div class="tile s-${s}" data-id="${p.id}" role="button" tabindex="0" aria-label="${esc(p.name)}: ${esc(bigText(p))}">
    <div class="row1"><span class="dot"></span><span class="name">${esc(p.name)}</span><span class="model">${esc(p.model)}</span></div>
    <div class="big">${esc(bigText(p))}</div>
    <div class="job">${esc(st.job_name && s !== "ready" && s !== "idle" ? st.job_name : (s === "offline" ? st.error || "" : ""))}</div>
    ${showBar ? `<div class="bar"><i style="width:${st.progress}%"></i></div>` : ""}
    ${quick}
  </div>`;
}

function tickClock() {
  const d = new Date();
  if (!$("#time")) return clearInterval(clockTimer);
  $("#time").textContent = d.toLocaleTimeString("da-DK", { hour: "2-digit", minute: "2-digit" });
  $("#date").textContent = d.toLocaleDateString("da-DK", { weekday: "long", day: "numeric", month: "long" });
}

async function addDemo() {
  await act(() => api("/api/demo", { method: "POST", body: { racks: 3, per_rack: 6 } }), t("Demo-printere tilføjet"));
  location.hash = "#/";
}

// ---------------------------------------------------------------- drawer
function openDrawer(id) {
  store.openId = id;
  renderDrawer();
  $("#drawer").classList.add("open");
  $("#drawer").setAttribute("aria-hidden", "false");
  $("#scrim").classList.add("open");
}
function closeDrawer() {
  store.openId = null;
  $("#drawer").classList.remove("open");
  $("#drawer").setAttribute("aria-hidden", "true");
  $("#scrim").classList.remove("open");
}

function renderDrawer() {
  const p = store.printers.get(store.openId);
  const d = $("#drawer");
  if (!p) return closeDrawer();
  const st = p.state, s = shown(p), caps = new Set(p.capabilities);
  const active = ["printing", "paused", "preparing"].includes(st.status);
  const eta = st.remaining_s != null ? fmtClock(new Date(Date.now() + st.remaining_s * 1000)) : null;
  const ams = (st.extra && st.extra.ams) || [];
  // keep the file input across live updates
  const keepFile = d.querySelector("#file")?.files?.[0];
  d.innerHTML = `
    <div class="drawer-head"><h2>${esc(p.name)}</h2>
      <span class="status-pill s-${s}"><span class="dot"></span>${esc(NEEDS_LABEL[p.needs] || STATUS_LABEL[p.display_status])}</span>
      <button class="close" aria-label="${t("Luk")}">×</button></div>
    ${st.error ? `<div class="alert ${st.status === "offline" ? "warn" : ""}">${esc(st.error)}</div>` : ""}
    ${st.job_name && s !== "ready" && s !== "idle" ? `<div class="section">
      <h3>${t("Print")}</h3>
      <div style="font-weight:700;margin-bottom:.5rem">${esc(st.job_name)}</div>
      ${st.progress != null ? `<div class="progress-big"><strong>${Math.round(st.progress)}%</strong>
        <span>${st.remaining_s != null ? `${fmtDur(st.remaining_s)} ${t("tilbage")} · ${t("færdig")} ${eta}` : ""}</span></div>
        <div class="bar s-${s}"><i style="width:${st.progress}%"></i></div>` : ""}
      ${st.layer != null && st.total_layers ? `<p class="hint">${t("Lag")} ${st.layer} / ${st.total_layers}</p>` : ""}
    </div>` : ""}
    <div class="section"><h3>${t("Handlinger")}</h3><div class="btn-row">
      ${p.needs === "clear_plate" || p.needs === "failed" ? `<button class="btn green" data-a="clear-plate">✓ ${t("Pladen er ryddet")}</button>` : ""}
      ${caps.has("pause") && st.status === "printing" ? `<button class="btn" data-a="pause">${t("Pause")}</button>` : ""}
      ${caps.has("resume") && st.status === "paused" ? `<button class="btn primary" data-a="resume">${t("Fortsæt")}</button>` : ""}
      ${caps.has("cancel") && active ? `<button class="btn danger" data-a="cancel">${t("Stop print")}</button>` : ""}
      ${!active && p.needs !== "clear_plate" && p.needs !== "failed" ? `<span class="hint">${p.can_start ? t("Printeren er klar til et nyt print.") : ""}</span>` : ""}
    </div></div>
    ${caps.has("print") ? `<div class="section"><h3>${t("Start print")}</h3>
      <label class="drop" id="drop"><input type="file" id="file" accept="${p.accepts.join(",")}">
        <span id="drop-text">${t("Vælg eller træk en fil hertil")} (${p.accepts.join(", ")})</span></label>
      <div class="btn-row" style="margin-top:.6rem"><button class="btn primary" id="start" disabled>${t("Start print")}</button>
      ${!p.can_start ? `<span class="hint">${esc(whyNot(p))}</span>` : ""}</div></div>` : ""}
    <div class="section"><h3>${t("Temperaturer")}</h3><dl class="kv">
      <dt>${t("Dyse")}</dt><dd>${fmtTemp(st.nozzle_temp, st.nozzle_target)}</dd>
      <dt>${t("Plade")}</dt><dd>${fmtTemp(st.bed_temp, st.bed_target)}</dd>
      ${st.chamber_temp != null ? `<dt>${t("Kammer")}</dt><dd>${fmtTemp(st.chamber_temp)}</dd>` : ""}
    </dl></div>
    ${ams.length ? `<div class="section"><h3>${t("Filament (AMS)")}</h3><div class="ams">${ams.map((a) =>
      `<span class="spool"><i style="background:${esc(a.color)}"></i>${esc(a.type)}${a.remain >= 0 ? ` ${a.remain}%` : ""}</span>`).join("")}</div></div>` : ""}
    <div class="section"><h3>${t("Printer")}</h3><dl class="kv">
      <dt>${t("Type")}</dt><dd>${esc(KIND_INFO[p.kind]?.label || p.kind)}</dd>
      ${p.model ? `<dt>${t("Model")}</dt><dd>${esc(p.model)}</dd>` : ""}
      ${p.group ? `<dt>${t("Gruppe / reol")}</dt><dd>${esc(p.group)}</dd>` : ""}
    </dl><div class="btn-row" style="margin-top:.8rem"><a class="btn small" href="#/printers/${p.id}">${t("Rediger")}</a></div></div>`;

  d.querySelector(".close").onclick = closeDrawer;
  d.querySelectorAll("[data-a]").forEach((b) => b.onclick = async () => {
    const a = b.dataset.a;
    if (a === "cancel" && !(await confirmModal(t("Stop printet?"), t("Printet på {name} bliver afbrudt og kan ikke fortsættes.", { name: p.name }), t("Stop print"), true))) return;
    act(() => api(`/api/printers/${p.id}/${a}`, { method: "POST" }));
  });
  const file = d.querySelector("#file"), start = d.querySelector("#start"), drop = d.querySelector("#drop");
  if (file) {
    let chosen = keepFile || null;
    const update = () => {
      start.disabled = !chosen || !p.can_start;
      d.querySelector("#drop-text").textContent = chosen ? chosen.name : `${t("Vælg eller træk en fil hertil")} (${p.accepts.join(", ")})`;
    };
    file.onchange = () => { chosen = file.files[0] || null; update(); };
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); chosen = e.dataTransfer.files[0] || null; update(); };
    start.onclick = async () => {
      const fd = new FormData();
      fd.append("file", chosen);
      fd.append("options", JSON.stringify({}));
      start.disabled = true; start.textContent = t("Sender…");
      const ok = await act(() => api(`/api/printers/${p.id}/print`, { method: "POST", body: fd }), t("Print startet på {name}", { name: p.name }));
      if (!ok) { start.textContent = t("Start print"); update(); }
    };
    update();
  }
}

function whyNot(p) {
  if (p.needs === "clear_plate" || p.needs === "failed") return t("Ryd pladen først.");
  if (p.display_status === "offline") return t("Printeren er offline.");
  if (["printing", "paused", "preparing"].includes(p.state.status)) return t("Printeren er optaget.");
  if (p.display_status === "error") return t("Printeren har en fejl.");
  return "";
}

function confirmModal(title, text, okLabel, danger = false) {
  return new Promise((resolve) => {
    const m = $("#modal");
    m.innerHTML = `<div class="modal" role="dialog" aria-modal="true"><h2>${esc(title)}</h2><p>${esc(text)}</p>
      <div class="btn-row"><button class="btn" data-r="0">${t("Annuller")}</button>
      <button class="btn ${danger ? "danger solid" : "primary"}" data-r="1">${esc(okLabel)}</button></div></div>`;
    m.hidden = false;
    const done = (v) => { m.hidden = true; m.innerHTML = ""; resolve(v); };
    m.querySelectorAll("[data-r]").forEach((b) => b.onclick = () => done(b.dataset.r === "1"));
    m.onclick = (e) => e.target === m && done(false);
    m.querySelector("[data-r='1']").focus();
  });
}

// ---------------------------------------------------------------- printers page
async function renderPrinters() {
  const list = [...store.printers.values()];
  $("#main").innerHTML = `<div class="page-head"><h1>${t("Printere")}</h1><span class="spacer"></span>
    <button class="btn" id="demo">${t("Tilføj demo-printere")}</button>
    <a class="btn primary" href="#/printers/new">+ ${t("Tilføj printer")}</a></div>
    <div class="panel">${list.length ? `<table><thead><tr><th>${t("Navn")}</th><th>${t("Gruppe")}</th><th>${t("Type")}</th><th>${t("Status")}</th><th></th></tr></thead><tbody>
    ${list.map((p) => `<tr><td><strong>${esc(p.name)}</strong> <span class="tag">${esc(p.model)}</span></td><td>${esc(p.group)}</td>
      <td>${esc(KIND_INFO[p.kind]?.label || p.kind)}</td>
      <td><span class="status-pill s-${shown(p)}"><span class="dot"></span>${esc(NEEDS_LABEL[p.needs] || STATUS_LABEL[p.display_status])}</span></td>
      <td style="text-align:right"><a class="btn small" href="#/printers/${p.id}">${t("Rediger")}</a></td></tr>`).join("")}
    </tbody></table>` : `<div class="empty"><p>${t("Ingen printere endnu.")}</p></div>`}</div>`;
  $("#demo").onclick = addDemo;
}

function renderPrinterForm(id) {
  const p = id === "new" ? null : store.printers.get(+id);
  if (id !== "new" && !p) { $("#main").innerHTML = `<p>${t("Printeren findes ikke.")}</p>`; return; }
  const kind = p?.kind || "bambu";
  $("#main").innerHTML = `<div class="page-head"><h1>${p ? t("Rediger {name}", { name: p.name }) : t("Tilføj printer")}</h1></div>
    <form class="panel form" id="pf" style="padding:1.3rem;max-width:640px">
      <div class="field"><label for="kind">${t("Printertype")}</label><select id="kind" name="kind">
        ${Object.entries(KIND_INFO).map(([k, i]) => `<option value="${k}" ${k === kind ? "selected" : ""}>${esc(i.label)}</option>`).join("")}
      </select><span class="hint" id="kind-hint"></span></div>
      <div class="two">
        <div class="field"><label for="name">${t("Navn")}</label><input id="name" name="name" required maxlength="60" value="${esc(p?.name || "")}" placeholder="R1-01"></div>
        <div class="field"><label for="model">${t("Model")}</label><input id="model" name="model" value="${esc(p?.model || "")}" placeholder="P1S, X1C, Voron 2.4 …"></div>
      </div>
      <div class="two">
        <div class="field"><label for="group">${t("Gruppe / reol")}</label><input id="group" name="group" value="${esc(p?.group || "")}" placeholder="R1"><span class="hint">${t("Printere i samme gruppe vises sammen.")}</span></div>
        <div class="field"><label for="position">${t("Plads i gruppen")}</label><input id="position" name="position" type="number" min="0" value="${p?.position ?? 0}"></div>
      </div>
      <div id="kind-fields" class="form"></div>
      <label style="display:flex;gap:.5rem;align-items:center"><input type="checkbox" id="enabled" ${p?.enabled === false ? "" : "checked"}> ${t("Forbind til printeren")}</label>
      <div class="btn-row">${p ? `<button type="button" class="btn danger" id="del">${t("Slet printer")}</button>` : ""}
        <span class="spacer"></span><a class="btn" href="#/printers">${t("Annuller")}</a><button class="btn primary" type="submit">${p ? t("Gem") : t("Tilføj")}</button></div>
    </form>`;
  const sel = $("#kind");
  const drawFields = () => {
    const info = KIND_INFO[sel.value];
    $("#kind-hint").innerHTML = info.hint;
    $("#kind-fields").innerHTML = info.fields.map((f) => `<div class="field"><label for="cfg-${f.key}">${esc(f.label)}${f.required ? "" : ` <span class="hint">(${t("valgfri")})</span>`}</label>
      <input id="cfg-${f.key}" data-key="${f.key}" type="${f.secret ? "password" : f.type || "text"}" ${f.required ? "required" : ""} autocomplete="off"
        value="${esc(p && p.kind === sel.value ? p.config[f.key] ?? "" : f.default ?? "")}" placeholder="${esc(f.placeholder || "")}">
      ${f.hint ? `<span class="hint">${f.hint}</span>` : ""}</div>`).join("");
  };
  sel.onchange = drawFields;
  drawFields();
  $("#pf").onsubmit = async (e) => {
    e.preventDefault();
    const config = {};
    $("#kind-fields").querySelectorAll("input").forEach((i) => {
      if (i.value !== "") config[i.dataset.key] = i.type === "number" ? Number(i.value) : i.value.trim();
    });
    const body = { name: $("#name").value, kind: sel.value, model: $("#model").value, group: $("#group").value,
      position: Number($("#position").value || 0), enabled: $("#enabled").checked, config };
    const r = await act(() => api(p ? `/api/printers/${p.id}` : "/api/printers", { method: p ? "PUT" : "POST", body }), p ? t("Gemt") : t("Printer tilføjet"));
    if (r) { store.printers.set(r.id, r); location.hash = "#/printers"; }
  };
  if (p) $("#del").onclick = async () => {
    if (!(await confirmModal(t("Slet {name}?", { name: p.name }), t("Printeren og dens historik slettes fra PrintFarm. Selve printeren påvirkes ikke."), t("Slet"), true))) return;
    if (await act(() => api(`/api/printers/${p.id}`, { method: "DELETE" }).then(() => true), t("Printer slettet"))) {
      store.printers.delete(p.id); location.hash = "#/printers";
    }
  };
}

// ---------------------------------------------------------------- history page
async function renderHistory() {
  $("#main").innerHTML = `<div class="page-head"><h1>${t("Historik")}</h1></div><div class="panel" id="hist"><div class="empty"><p>${t("Henter…")}</p></div></div>`;
  const rows = await act(() => api("/api/history?limit=300"));
  if (!rows) return;
  const OUT = { success: ["clear_plate", t("Færdig")], failed: ["failed", t("Fejlede")], cancelled: ["offline", t("Stoppet")] };
  $("#hist").innerHTML = rows.length ? `<table><thead><tr><th>${t("Print")}</th><th>${t("Printer")}</th><th>${t("Startet")}</th><th>${t("Varighed")}</th><th>${t("Resultat")}</th></tr></thead><tbody>
    ${rows.map((r) => {
      const o = r.outcome ? OUT[r.outcome] : ["printing", t("I gang")];
      return `<tr><td>${esc(r.name || "–")}</td><td>${esc(r.printer_name)}</td>
      <td class="num">${new Date(r.started_at * 1000).toLocaleString("da-DK", { dateStyle: "short", timeStyle: "short" })}</td>
      <td class="num">${fmtDur((r.ended_at || Date.now() / 1000) - r.started_at)}</td>
      <td><span class="status-pill s-${o[0]}"><span class="dot"></span>${o[1]}</span></td></tr>`;
    }).join("")}</tbody></table>` : `<div class="empty"><p>${t("Ingen print endnu. Historikken fyldes op, når dine printere printer.")}</p></div>`;
}

// ---------------------------------------------------------------- router
function route() {
  const h = location.hash.replace(/^#\/?/, "");
  if (h.startsWith("printers")) return "printers";
  if (h.startsWith("history")) return "history";
  if (h.startsWith("filament")) return "filament";
  if (h.startsWith("stats")) return "stats";
  if (h.startsWith("notify")) return "notify";
  return "dashboard";
}

function render() {
  const h = location.hash.replace(/^#\/?/, "");
  const r = route();
  document.querySelectorAll(".sidebar a").forEach((a) => a.classList.toggle("active", a.dataset.route === r));
  closeDrawer();
  if (r === "dashboard") {
    $("#main").innerHTML = ""; renderDashboard();
    // #/p/<id> opens a printer directly (handy for a QR code stuck on the printer)
    const m = h.match(/^p\/(\d+)/);
    if (m && store.printers.has(+m[1])) openDrawer(+m[1]);
  }
  else if (r === "history") renderHistory();
  else if (r === "filament") filamentPage.render($("#main"), h.replace(/^filament\/?/, ""));
  else if (r === "stats") statsPage.render($("#main"));
  else if (r === "notify") notifyPage.render($("#main"));
  else {
    const m = h.match(/^printers\/(new|\d+)/);
    m ? renderPrinterForm(m[1]) : renderPrinters();
  }
}

window.addEventListener("hashchange", render);
$("#scrim").onclick = closeDrawer;
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { if (!$("#modal").hidden) return; closeDrawer(); }
  if (e.key === "Enter" && e.target.classList?.contains("tile")) openDrawer(+e.target.dataset.id);
});

api("/api/info").then((i) => $("#version").textContent = `v${i.version}`).catch(() => {});
api("/api/printers").then((ps) => { store.printers = new Map(ps.map((p) => [p.id, p])); render(); connect(); })
  .catch((e) => { toast(e.message, true); render(); connect(); });
