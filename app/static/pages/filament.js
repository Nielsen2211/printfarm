// Filament page: what to bring to the printers, drying, shopping list, stock per colour and every spool.
import { registerPage } from "../router.js";
import { registerSetupStep } from "../setup.js";
import { registerDashboardSection, registerPrinterSection } from "../extensions.js";
import { t } from "../i18n.js";
import { $, esc, api, act, confirmModal, fmtDur, fmtWhen, icon, pageHead, emptyState, deferWhileTouching } from "../ui.js";
import { onMessage } from "../store.js";
import { openModal, closeModal, modalOpen, fmtG, fmtMoney, statTile } from "../modal.js";

export const STATE_LABEL = {
  sealed: t("Forseglet"), opened: t("Åben"), drying: t("Tørrer"), dried: t("Tørret"), loaded: t("I printer"), empty: t("Tom"),
};
const STATE_PILL = { sealed: "idle", opened: "idle", drying: "printing", dried: "success", loaded: "printing", empty: "offline" };

const MATERIALS = ["PLA", "PETG", "ABS", "ASA", "TPU", "PLA-CF", "PETG-CF", "PA", "PC"];
const COLORS = [
  [t("Sort"), "#1b1b1b"], [t("Hvid"), "#f5f5f2"], [t("Grå"), "#8e9089"], [t("Sølv"), "#a6a9aa"],
  [t("Rød"), "#c12e1f"], [t("Orange"), "#ff6a13"], [t("Gul"), "#f4d02a"], [t("Grøn"), "#00ae42"],
  [t("Blå"), "#0a2989"], [t("Lyseblå"), "#5fa8e8"], [t("Lilla"), "#5e43b7"], [t("Pink"), "#f55a74"],
  [t("Brun"), "#7d6556"], [t("Beige"), "#e8dbb7"], [t("Transparent"), "#dfe8ea"],
];
const WEIGHTS = [1000, 750, 500, 250, 2000];

const TABS = [["", t("Overblik")], ["spools", t("Alle ruller")], ["printers", t("I printerne")], ["settings", t("Priser og indstillinger")]];

let data = null;          // last /api/filament/overview
let spools = [];          // all spools (not empty)
let tab = "";
let filter = { state: "all", q: "", group: null };
let refreshTimer = null, tickTimer = null;

const sw = (hex, cls = "") => `<span class="sw ${cls}" style="--c:${esc(hex || "#888")}"></span>`;
const spoolName = (s) => [s.color_name, s.material].filter(Boolean).join(" ") || t("Rulle");
const spoolLong = (s) => `${[s.brand, s.material, s.color_name].filter(Boolean).join(" ")} · #${s.id}`;
const cur = () => data?.settings?.currency || "kr";
const isHere = () => location.hash.startsWith("#/filament");

// ---------------------------------------------------------------- entry
registerPage({
  id: "filament", title: "Filament", icon: "spool", order: 60, module: "filament",
  match: /^filament(?:\/(.*))?$/,
  render(main, [sub = ""]) {
    render(main, sub);
    const redraw = deferWhileTouching(() => { if (!modalOpen()) load(); });
    const off = onMessage("filament.update", () => { clearTimeout(refreshTimer); refreshTimer = setTimeout(redraw, 400); });
    return () => { off(); clearInterval(tickTimer); clearTimeout(refreshTimer); };
  },
});

async function render(main, sub = "") {
  const parts = sub.split("/");
  tab = TABS.some(([k]) => k === parts[0]) ? parts[0] : "";
  main.innerHTML = pageHead(t("Filament"), t("Dine ruller, hvad der skal hentes, tørres og købes."),
      `<button class="btn primary" id="add-spool">${icon("plus")}${t("Tilføj ruller")}</button>`) + `
    <div class="tabs" id="ftabs">${TABS.map(([k, l]) => `<a class="chip" href="#/filament${k ? "/" + k : ""}" aria-pressed="${k === tab}">${l}</a>`).join("")}</div>
    <div id="fbody"><div class="empty"><span class="spinner"></span></div></div>`;
  $("#add-spool").onclick = () => spoolForm();
  await load();
  if (parts[0] === "spool" && parts[1]) spoolDetail(+parts[1]);
  clearInterval(tickTimer);
  tickTimer = setInterval(() => { if (!isHere()) return clearInterval(tickTimer); if (!modalOpen()) draw(); }, 30000);
}

async function load() {
  const [ov, list] = await Promise.all([act(() => api("/api/filament/overview")), act(() => api("/api/filament/spools"))]);
  if (!ov || !list) return;
  data = ov; spools = list;
  if (isHere() && $("#fbody")) draw();
}

function draw() {
  const body = $("#fbody");
  if (!body) return;
  if (tab === "spools") return drawSpools(body);
  if (tab === "printers") return drawPrinters(body);
  if (tab === "settings") return drawSettings(body);
  drawOverview(body);
}

// ---------------------------------------------------------------- overview
function drawOverview(body) {
  const s = data.summary;
  if (!spools.length && !data.stock.length) {
    body.innerHTML = `<div class="panel">${emptyState({ art: "spool", title: t("Hold styr på dit filament"),
      text: t("Skriv dine filamentruller ind, så holder PrintFarm øje med, hvor meget der er tilbage, hvad der skal tørres, hvilke ruller du skal hente til printerne, og hvad hvert print koster.")
        + `<br><span class="hint">${t("Du behøver ikke skrive rullerne ind for at få pris pr. print: uden ruller bruges din standardpris pr. kg.")}</span>`,
      actions: `<button class="btn primary lg" id="first">${icon("plus")}${t("Tilføj din første rulle")}</button><a class="btn lg" href="#/filament/settings">${t("Sæt filamentpris")}</a>` })}</div>`;
    $("#first").onclick = () => spoolForm();
    return;
  }
  const fetch = data.to_fetch, drying = spools.filter((x) => x.state === "drying"),
    needDry = spools.filter((x) => x.needs_drying), buy = data.stock.filter((g) => g.to_buy > 0);
  body.innerHTML = `
    <section class="stats auto">
      ${statTile("ready", "spool", fmtG(s.grams), t("på lager"), `${s.spools} ${s.spools === 1 ? t("rulle") : t("ruller")}${s.value ? ` · ${t("værdi")} ${fmtMoney(s.value, cur())}` : ""}`, 'data-go="spools"')}
      ${statTile(s.to_fetch ? "paused" : "success", "hand", s.to_fetch, t("skal hentes til printerne"))}
      ${statTile(s.needs_drying ? "paused" : s.drying ? "printing" : "success", "thermo", s.needs_drying, t("skal tørres"), s.drying ? `${s.drying} ${t("tørrer nu")}` : "")}
      ${statTile(s.to_buy ? "paused" : "success", "box", s.to_buy, t("skal købes"))}
      ${statTile("printing", "printer", s.loaded, t("ruller i printerne"), "", 'data-go="printers"')}
    </section>
    <div class="cols">
      <section class="card"><div class="card-head"><h2>${t("Hent til printerne")}</h2>${fetch.length ? `<span class="count">${fetch.length}</span>` : ""}</div>
        ${fetch.length ? fetch.map(fetchRow).join("") : `<div class="all-good">${t("Alle printere har filament nok.")}</div>`}</section>
      <section class="card"><div class="card-head"><h2>${t("Tørring")}</h2>${drying.length + needDry.length ? `<span class="count">${drying.length + needDry.length}</span>` : ""}</div>
        ${drying.map(dryingRow).join("")}${needDry.map(needDryRow).join("")}
        ${drying.length + needDry.length ? "" : `<div class="all-good">${t("Ingen ruller skal tørres lige nu.")}</div>`}</section>
      <section class="card"><div class="card-head"><h2>${t("Indkøbsliste")}</h2>${buy.length ? `<span class="count">${buy.length}</span>` : ""}</div>
        ${buy.map((g) => `<div class="frow">${sw(g.color_hex)}<div class="main"><div class="title">${esc(g.color_name || "")} ${esc(g.material)}</div>
          <div class="meta">${t("{n} på lager, du vil have mindst {m}", { n: g.spare, m: g.min_spools })}</div></div>
          <span class="badge st-paused">${t("Køb {n}", { n: g.to_buy })}</span></div>`).join("")}
        ${buy.length ? "" : `<div class="all-good">${t("Intet mangler.")}</div>`}
        <p class="hint" style="margin:.6rem 0 0">${t("Klik på en farve nedenfor for at sætte, hvor mange ruller du altid vil have på lager.")}</p></section>
    </div>
    <section class="card"><div class="card-head"><h2>${t("Lager pr. farve")}</h2><span class="spacer"></span>
      <span class="hint">${t("Klik for at se rullerne")}</span></div>
      <div class="stock-grid">${data.stock.map(stockCard).join("")}</div></section>`;

  body.querySelectorAll("[data-go]").forEach((b) => b.onclick = () => location.hash = `#/filament/${b.dataset.go}`);
  body.querySelectorAll("[data-spool]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); spoolDetail(+b.dataset.spool); });
  body.querySelectorAll("[data-swap]").forEach((b) => b.onclick = async () => {
    const [rep, pid, slot] = b.dataset.swap.split(":").map(Number);
    await act(() => api(`/api/filament/spools/${rep}/load`, { method: "POST", body: { printer_id: pid, slot } }), t("Rullen er skiftet"));
    load();
  });
  body.querySelectorAll("[data-drydone]").forEach((b) => b.onclick = async () => {
    await act(() => api(`/api/filament/spools/${b.dataset.drydone}/dry-done`, { method: "POST" }), t("Markeret som tørret"));
    load();
  });
  body.querySelectorAll("[data-dry]").forEach((b) => b.onclick = () => dryForm(spools.find((x) => x.id === +b.dataset.dry)));
  body.querySelectorAll("[data-group]").forEach((b) => b.onclick = () => groupModal(data.stock[+b.dataset.group]));
}

function fetchRow(f) {
  const s = f.spool, r = f.replacement;
  const why = f.reason === "runs_out" ? t("løber tør under printet: {need} skal bruges, {left} tilbage", { need: fmtG(f.needed_g), left: fmtG(s.remaining_g) })
    : f.reason === "empty" ? t("tom") : t("{left} tilbage", { left: fmtG(s.remaining_g) });
  const where = r ? (r.location ? t("tag #{id} fra {loc}", { id: r.id, loc: r.location }) : t("tag rulle #{id}", { id: r.id }))
    + (r.state === "sealed" ? ` (${t("ny rulle")})` : "") : t("ingen på lager, køb en ny");
  return `<div class="frow">${sw(s.color_hex)}<div class="main">
      <div class="title">${esc(f.printer_name)}${f.slot_label ? ` · ${esc(f.slot_label)}` : ""}: ${esc(spoolName(s))}</div>
      <div class="meta"><span class="badge st-${f.reason === "low" ? "warn" : "bad"}">${esc(why)}</span> → ${esc(where)}</div></div>
    ${r ? `<button class="btn sm" data-swap="${r.id}:${f.printer_id}:${f.slot}" title="${t("Registrér at den nye rulle sidder i printeren")}">${t("Skiftet")}</button>` : ""}</div>`;
}

function dryingRow(s) {
  const done = s.drying_left_s === 0;
  return `<div class="frow">${sw(s.color_hex)}<div class="main"><div class="title"><a href="javascript:void 0" data-spool="${s.id}">${esc(spoolLong(s))}</a></div>
    <div class="meta">${done ? t("færdig") : t("{left} tilbage", { left: fmtDur(s.drying_left_s) })} · ${s.dry_temp}°C${s.location ? ` · ${esc(s.location)}` : ""}</div></div>
    <button class="btn sm ${done ? "green" : ""}" data-drydone="${s.id}">${t("Tørret")}</button></div>`;
}

function needDryRow(s) {
  return `<div class="frow">${sw(s.color_hex)}<div class="main"><div class="title"><a href="javascript:void 0" data-spool="${s.id}">${esc(spoolLong(s))}</a></div>
    <div class="meta">${t("åben i {d} dage ({m} tåler ca. {max})", { d: Math.floor(s.days_open), m: s.material, max: s.dry_days })}${s.printer_name ? ` · ${t("sidder i")} ${esc(s.printer_name)}` : ""}</div></div>
    <button class="btn sm" data-dry="${s.id}">${t("Tør")}</button></div>`;
}

function stockCard(g, i) {
  const c = g.counts;
  const pills = [["sealed", ""], ["opened", ""], ["dried", "good"], ["drying", "info"], ["loaded", "info"]]
    .filter(([k]) => c[k]).map(([k, cls]) => `<span class="badge st-${cls}">${c[k]} ${STATE_LABEL[k].toLowerCase()}</span>`);
  if (g.to_buy) pills.push(`<span class="badge st-paused">${t("køb {n}", { n: g.to_buy })}</span>`);
  if (g.needs_drying) pills.push(`<span class="badge st-paused">${g.needs_drying} ${t("skal tørres")}</span>`);
  if (!g.spools) pills.push(`<span class="badge st-failed">${t("ingen på lager")}</span>`);
  return `<button class="stock-card" data-group="${i}"><div class="head">${sw(g.color_hex)}<div><div class="name">${esc(g.color_name || t("Uden farve"))}</div>
    <div class="mat">${esc(g.material)}</div></div></div>
    <div class="big">${fmtG(g.grams)} <small>${g.spools} ${g.spools === 1 ? t("rulle") : t("ruller")}${g.min_spools ? ` · ${t("min.")} ${g.min_spools}` : ""}</small></div>
    <div class="badges">${pills.join("")}</div></button>`;
}

function groupModal(g) {
  const list = spools.filter((s) => s.material.toUpperCase() === g.material.toUpperCase() && s.color_name.toLowerCase() === g.color_name.toLowerCase());
  const m = openModal(`<div class="spool-hero">${sw(g.color_hex)}<div><h2>${esc(g.color_name || t("Uden farve"))} ${esc(g.material)}</h2>
      <div class="sub">${fmtG(g.grams)} ${t("i alt")} · ${g.spools} ${g.spools === 1 ? t("rulle") : t("ruller")}</div></div></div>
    <div class="form"><div class="field"><label for="min">${t("Hvor mange ruller vil du altid have på lager?")}</label>
      <div class="row"><input id="min" type="number" min="0" max="1000" value="${g.min_spools}" style="width:100px">
      <span class="hint">${t("Ruller i printerne tæller ikke med. Kommer du under, havner farven på indkøbslisten. 0 = ingen grænse.")}</span></div></div></div>
    ${list.length ? `<div class="section"><h3>${t("Ruller")}</h3>${list.map((s) => `<div class="frow">${sw(s.color_hex, "sm")}<div class="main">
      <div class="title"><a href="javascript:void 0" data-spool="${s.id}">#${s.id} ${esc(s.brand)}</a> <span class="badge st-${STATE_PILL[s.state]}">${STATE_LABEL[s.state]}</span></div>
      <div class="meta">${fmtG(s.remaining_g)} ${t("tilbage")}${s.printer_name ? ` · ${esc(s.printer_name)} ${esc(s.slot_label)}` : s.location ? ` · ${esc(s.location)}` : ""}</div></div></div>`).join("")}</div>` : ""}
    <div class="btn-row"><button class="btn" data-close>${t("Luk")}</button><span class="spacer"></span>
      <button class="btn" id="more">+ ${t("Tilføj rulle i denne farve")}</button><button class="btn primary" id="save">${t("Gem")}</button></div>`);
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelectorAll("[data-spool]").forEach((a) => a.onclick = () => spoolDetail(+a.dataset.spool));
  m.querySelector("#more").onclick = () => spoolForm(null, { material: g.material, color_name: g.color_name, color_hex: g.color_hex, ...(list[0] ? { brand: list[0].brand, price: list[0].price, net_weight_g: list[0].net_weight_g } : {}) });
  m.querySelector("#save").onclick = async () => {
    const r = await act(() => api("/api/filament/targets", { method: "PUT", body: { material: g.material, color_name: g.color_name, min_spools: +m.querySelector("#min").value || 0 } }), t("Gemt"));
    if (r) { closeModal(); load(); }
  };
}

// ---------------------------------------------------------------- spools tab
function drawSpools(body) {
  const counts = { all: spools.length };
  spools.forEach((s) => counts[s.state] = (counts[s.state] || 0) + 1);
  counts.low = spools.filter((s) => s.low).length;
  counts.needs_drying = spools.filter((s) => s.needs_drying).length;
  const chips = [["all", t("Alle")], ["sealed", STATE_LABEL.sealed], ["opened", STATE_LABEL.opened], ["dried", STATE_LABEL.dried],
    ["drying", STATE_LABEL.drying], ["loaded", STATE_LABEL.loaded], ["low", t("Næsten tomme")], ["needs_drying", t("Skal tørres")]];
  const q = filter.q.toLowerCase();
  const list = spools.filter((s) => (filter.state === "all" || s.state === filter.state || (filter.state === "low" && s.low) || (filter.state === "needs_drying" && s.needs_drying))
    && (!q || `${s.id} ${s.brand} ${s.material} ${s.color_name} ${s.location} ${s.printer_name || ""}`.toLowerCase().includes(q)));
  body.innerHTML = `<div class="toolbar">${chips.filter(([k]) => k === "all" || counts[k]).map(([k, l]) =>
      `<button class="chip" data-st="${k}" aria-pressed="${filter.state === k}">${l}<span class="n">${counts[k] || 0}</span></button>`).join("")}
      <span class="spacer"></span><div class="field" style="min-width:220px"><input id="q" type="search" placeholder="${t("Søg farve, mærke, placering…")}" value="${esc(filter.q)}"></div></div>
    <div class="panel table-wrap">${list.length ? `<table><thead><tr><th>${t("Rulle")}</th><th>${t("Status")}</th><th>${t("Tilbage")}</th><th>${t("Hvor")}</th><th>${t("Pris/kg")}</th></tr></thead><tbody>
      ${list.map((s) => `<tr class="click" data-id="${s.id}"><td><div style="display:flex;gap:.6rem;align-items:center">${sw(s.color_hex, "sm")}<div><strong>${esc(spoolName(s))}</strong>
        <div class="hint">#${s.id}${s.brand ? ` · ${esc(s.brand)}` : ""}</div></div></div></td>
        <td><span class="badge st-${STATE_PILL[s.state]}">${STATE_LABEL[s.state]}</span>${s.needs_drying ? ` <span class="badge st-paused">${t("skal tørres")}</span>` : ""}</td>
        <td style="min-width:130px"><div class="num"><strong>${fmtG(s.remaining_g)}</strong> <span class="hint">${s.percent ?? ""}%</span></div>
          <div class="bar st-${s.low ? "paused" : "success"}"><i style="width:${Math.min(100, s.percent || 0)}%"></i></div></td>
        <td>${s.printer_name ? `${esc(s.printer_name)} <span class="hint">${esc(s.slot_label)}</span>` : esc(s.location) || `<span class="hint">–</span>`}</td>
        <td class="num">${s.price_per_g ? fmtMoney(s.price_per_g * 1000, cur()) : `<span class="hint">–</span>`}</td></tr>`).join("")}
      </tbody></table>` : `<div class="empty"><p>${spools.length ? t("Ingen ruller matcher.") : t("Ingen ruller endnu.")}</p></div>`}</div>`;
  body.querySelectorAll("[data-st]").forEach((c) => c.onclick = () => { filter.state = c.dataset.st; drawSpools(body); });
  const qi = $("#q");
  qi.oninput = () => { filter.q = qi.value; drawSpools(body); const n = $("#q"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  body.querySelectorAll("tr[data-id]").forEach((r) => r.onclick = () => spoolDetail(+r.dataset.id));
}

// ---------------------------------------------------------------- printers tab
function slotOptions(kind) {
  if (kind === "bambu") {
    const o = [[254, t("Ekstern rulleholder")]];
    for (let u = 0; u < 4; u++) for (let i = 0; i < 4; i++) o.push([u * 4 + i, `AMS ${u + 1} · ${t("plads")} ${i + 1}`]);
    return o;
  }
  return [0, 1, 2, 3, 4].map((i) => [i, `${t("Værktøj")} ${i + 1}`]);
}

function drawPrinters(body) {
  if (!data.printers.length) {
    body.innerHTML = `<div class="panel">${emptyState({ art: "printer", title: t("Du har ingen printere endnu"), actions: `<a class="btn primary" href="#/printers/new">${icon("plus")}${t("Tilføj printer")}</a>` })}</div>`;
    return;
  }
  body.innerHTML = `<p class="lead">${t("Fortæl PrintFarm hvilken rulle der sidder hvor. Så trækkes forbruget automatisk fra rullen efter hvert print, og du får besked, før den løber tør.")}</p>
    <div class="card">${data.printers.map((p) => {
      const used = new Set(p.spools.map((s) => s.slot));
      const amsOnly = p.ams.filter((a) => !used.has(a.global_slot));
      return `<div class="printer-row"><div class="pname">${esc(p.name)}<small>${esc(p.group || "")}</small></div><div class="slots">
        ${p.spools.map((s) => `<button class="slot" data-spool="${s.id}">${sw(s.color_hex, "sm")}<span><span class="l">${esc(s.slot_label)}</span>
          <span class="v">${esc(spoolName(s))}</span> <span class="hint">${fmtG(s.remaining_g)}</span></span></button>`).join("")}
        ${amsOnly.map((a) => `<button class="slot empty" data-load="${p.id}" data-slot="${a.global_slot}" data-mat="${esc(a.type)}" data-hex="${esc(a.color)}">${sw(a.color, "sm")}<span><span class="l">${esc(a.label)}</span>
          <span class="v">${esc(a.type)}${a.remain >= 0 ? ` ${a.remain}%` : ""}</span> <span class="hint">${t("vælg rulle")}</span></span></button>`).join("")}
        <button class="slot empty" data-load="${p.id}"><span class="v">+ ${t("Sæt rulle i")}</span></button></div></div>`;
    }).join("")}</div>`;
  body.querySelectorAll("[data-spool]").forEach((b) => b.onclick = () => spoolDetail(+b.dataset.spool));
  body.querySelectorAll("[data-load]").forEach((b) => b.onclick = () => loadForm(null, +b.dataset.load,
    b.dataset.slot != null ? +b.dataset.slot : null, b.dataset.mat ? { material: b.dataset.mat, color_hex: b.dataset.hex } : null));
}

// ---------------------------------------------------------------- settings tab
function drawSettings(body) {
  const s = data.settings;
  body.innerHTML = `<form class="card form" id="fs" style="max-width:640px">
    <p class="lead" style="margin:0">${t("Bruges til at regne prisen på hvert print ud. Prisen på den enkelte rulle bruges, når den er skrevet ind; ellers bruges standardprisen.")}</p>
    <div class="two">
      <div class="field"><label for="dp">${t("Standardpris pr. kg filament")}</label><input id="dp" type="number" step="0.01" min="0" value="${s.default_price_per_kg}"><span class="hint">${t("Til print hvor rullen ikke er kendt.")}</span></div>
      <div class="field"><label for="cu">${t("Valuta")}</label><input id="cu" maxlength="8" value="${esc(s.currency)}"></div>
    </div>
    <div class="two">
      <div class="field"><label for="kwh">${t("Strømpris pr. kWh")}</label><input id="kwh" type="number" step="0.01" min="0" value="${s.kwh_price}"></div>
      <div class="field"><label for="w">${t("Printerens strømforbrug (watt)")}</label><input id="w" type="number" min="0" value="${s.printer_watts}"><span class="hint">${t("Gennemsnit mens den printer. Typisk 100-150 W for PLA, 200-350 W for ABS/ASA med varm plade.")}</span></div>
    </div>
    <div class="field"><label for="low">${t("Advar når en rulle i en printer har under (gram)")}</label><input id="low" type="number" min="0" value="${s.low_g}" style="max-width:160px"></div>
    <div class="btn-row"><span class="spacer"></span><button class="btn primary" type="submit">${t("Gem")}</button></div></form>`;
  $("#fs").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api("/api/filament/settings", { method: "PUT", body: {
      default_price_per_kg: +$("#dp").value || 0, currency: $("#cu").value.trim() || "kr", kwh_price: +$("#kwh").value || 0,
      printer_watts: +$("#w").value || 0, low_g: +$("#low").value || 0 } }), t("Gemt"));
    if (r) load();
  };
}

// ---------------------------------------------------------------- spool detail
async function spoolDetail(id) {
  let s = spools.find((x) => x.id === id) || await act(() => api(`/api/filament/spools/${id}`));
  if (!s) return;
  const rows = [
    [t("Mærke"), esc(s.brand) || "–"], [t("Materiale"), esc(s.material)],
    [t("Tilbage"), `${fmtG(s.remaining_g)} ${t("af")} ${fmtG(s.net_weight_g)} (${s.percent}%)`],
    [t("Pris"), s.price ? `${fmtMoney(s.price, cur())} · ${fmtMoney(s.price_per_g * 1000, cur())}/kg` : "–"],
    [t("Hvor"), s.printer_name ? `${esc(s.printer_name)} · ${esc(s.slot_label)}` : esc(s.location) || "–"],
    s.days_open != null ? [s.dried_at ? t("Tørret") : t("Åbnet"), s.days_open < 1 ? t("i dag") : `${Math.floor(s.days_open)} ${Math.floor(s.days_open) === 1 ? t("dag siden") : t("dage siden")}`] : null,
    [t("Tørring"), `${s.dry_temp_default}°C ${t("i")} ${s.dry_hours_default} ${t("timer")}`],
    s.note ? [t("Note"), esc(s.note)] : null,
  ].filter(Boolean);
  const m = openModal(`<div class="spool-hero">${sw(s.color_hex)}<div><h2>${esc(spoolName(s))}</h2>
      <div class="sub">#${s.id} · <span class="badge st-${STATE_PILL[s.state]}">${STATE_LABEL[s.state]}</span>
      ${s.state === "drying" ? ` ${t("færdig om")} ${fmtDur(s.drying_left_s)}` : ""}${s.needs_drying ? ` <span class="badge st-paused">${t("skal tørres")}</span>` : ""}</div></div></div>
    <div class="bar st-${s.low ? "paused" : "success"}" style="margin-bottom:1rem"><i style="width:${Math.min(100, s.percent || 0)}%"></i></div>
    <dl class="kv">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
    <div class="action-grid">
      ${s.state !== "loaded" && s.state !== "empty" ? `<button class="btn primary" data-a="load">${t("Sæt i printer")}</button>` : ""}
      ${s.state === "loaded" ? `<button class="btn" data-a="unload">${t("Tag ud af printer")}</button>` : ""}
      ${s.state === "drying" ? `<button class="btn success" data-a="drydone">${t("Færdig med tørring")}</button>` : s.state !== "empty" ? `<button class="btn" data-a="dry">${t("Tør rullen")}</button>` : ""}
      ${s.state === "sealed" ? `<button class="btn" data-a="open">${t("Åbn rullen")}</button>` : ""}
      ${s.state !== "empty" ? `<button class="btn" data-a="weigh">${t("Vej rullen")}</button>` : ""}
      <button class="btn" data-a="edit">${t("Rediger")}</button>
      <button class="btn" data-a="copy">${t("Tilføj magen til")}</button>
      ${s.state !== "empty" ? `<button class="btn danger-ghost" data-a="empty">${t("Rullen er tom")}</button>` : ""}
      <button class="btn danger-ghost" data-a="delete">${t("Slet")}</button>
    </div>
    <div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${t("Luk")}</button></div>`);
  m.querySelector("[data-close]").onclick = closeModal;
  const done = async (p, msg) => { const r = await act(p, msg); if (r !== undefined) { closeModal(); await load(); } return r; };
  m.querySelectorAll("[data-a]").forEach((b) => b.onclick = async () => {
    const a = b.dataset.a;
    if (a === "load") loadForm(s);
    if (a === "unload") unloadForm(s);
    if (a === "dry") dryForm(s);
    if (a === "drydone") done(() => api(`/api/filament/spools/${s.id}/dry-done`, { method: "POST" }), t("Markeret som tørret"));
    if (a === "open") done(() => api(`/api/filament/spools/${s.id}`, { method: "PATCH", body: { state: "opened" } }), t("Rullen er åbnet"));
    if (a === "weigh") weighForm(s);
    if (a === "edit") spoolForm(s);
    if (a === "copy") spoolForm(null, { ...s, state: "sealed", remaining_g: null, location: s.location });
    if (a === "empty") {
      closeModal();
      if (await confirmModal(t("Er rullen tom?"), t("Rullen flyttes ud af lageret. Den kan stadig ses i statistikken."), t("Ja, den er tom"), true))
        done(() => api(`/api/filament/spools/${s.id}/empty`, { method: "POST" }), t("Rullen er markeret som tom"));
    }
    if (a === "delete") {
      closeModal();
      if (await confirmModal(t("Slet rulle #{id}?", { id: s.id }), t("Brug kun slet, hvis rullen blev skrevet ind ved en fejl. En brugt rulle skal markeres som tom."), t("Slet"), true))
        done(() => api(`/api/filament/spools/${s.id}`, { method: "DELETE" }).then(() => true), t("Rullen er slettet"));
    }
  });
}

function loadForm(spool, printerId = null, slot = null, hint = null) {
  const printers = data.printers;
  if (!printers.length) { closeModal(); location.hash = "#/printers/new"; return; }
  let pid = printerId ?? printers[0].id;
  const choices = spool ? null : spools.filter((s) => s.state !== "loaded" && s.state !== "empty")
    .sort((a, b) => (hint ? (a.material.toUpperCase() === (hint.material || "").toUpperCase() ? 0 : 1) - (b.material.toUpperCase() === (hint.material || "").toUpperCase() ? 0 : 1) : 0));
  if (!spool && !choices.length) {
    openModal(`<h2>${t("Ingen ruller på lager")}</h2><p>${t("Tilføj først den rulle, du sætter i printeren.")}</p>
      <div class="btn-row"><button class="btn" data-close>${t("Annuller")}</button><button class="btn primary" id="add">${t("Tilføj rulle")}</button></div>`);
    $("#modal [data-close]").onclick = closeModal;
    $("#modal #add").onclick = () => spoolForm(null, hint || {});
    return;
  }
  const pk = () => printers.find((p) => p.id === pid);
  const freeSlot = (p) => {
    const used = new Set(p.spools.map((s) => s.slot));
    return slotOptions(p.kind).map(([v]) => v).find((v) => !used.has(v) && v !== 254) ?? 0;
  };
  const m = openModal(`<h2>${spool ? t("Sæt {name} i en printer", { name: spoolName(spool) }) : t("Hvilken rulle sætter du i?")}</h2>
    <form class="form" id="lf">
      ${choices ? `<div class="field"><label for="sp">${t("Rulle")}</label><select id="sp">${choices.map((s) =>
        `<option value="${s.id}">#${s.id} ${esc(spoolName(s))}${s.brand ? ` (${esc(s.brand)})` : ""} · ${fmtG(s.remaining_g)} · ${STATE_LABEL[s.state].toLowerCase()}</option>`).join("")}</select></div>` : ""}
      <div class="two"><div class="field"><label for="pr">${t("Printer")}</label><select id="pr">${printers.map((p) => `<option value="${p.id}" ${p.id === pid ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
      <div class="field"><label for="sl">${t("Plads")}</label><select id="sl"></select></div></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Annuller")}</button><button class="btn primary">${t("Sæt i")}</button></div></form>`);
  const fillSlots = (want) => {
    const p = pk();
    const taken = Object.fromEntries(p.spools.map((s) => [s.slot, s]));
    const v = want ?? freeSlot(p);
    m.querySelector("#sl").innerHTML = slotOptions(p.kind).map(([val, l]) =>
      `<option value="${val}" ${val === v ? "selected" : ""}>${l}${taken[val] ? ` (${t("udskifter")} ${esc(spoolName(taken[val]))})` : ""}</option>`).join("");
  };
  fillSlots(slot);
  m.querySelector("#pr").onchange = (e) => { pid = +e.target.value; fillSlots(null); };
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#lf").onsubmit = async (e) => {
    e.preventDefault();
    const sid = spool ? spool.id : +m.querySelector("#sp").value;
    const r = await act(() => api(`/api/filament/spools/${sid}/load`, { method: "POST", body: { printer_id: pid, slot: +m.querySelector("#sl").value } }), t("Rullen sidder nu i {name}", { name: pk().name }));
    if (r) { closeModal(); load(); }
  };
}

function unloadForm(s) {
  const m = openModal(`<h2>${t("Tag {name} ud", { name: spoolName(s) })}</h2><form class="form" id="uf">
    <div class="field"><label for="loc">${t("Hvor lægger du den?")} <span class="hint">(${t("valgfri")})</span></label><input id="loc" value="${esc(s.location)}" placeholder="${t("fx Tørreboks 1, Hylde A")}"></div>
    <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Annuller")}</button><button class="btn primary">${t("Tag ud")}</button></div></form>`);
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#uf").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api(`/api/filament/spools/${s.id}/unload`, { method: "POST", body: { location: m.querySelector("#loc").value.trim() } }), t("Rullen er taget ud"));
    if (r) { closeModal(); load(); }
  };
}

function dryForm(s) {
  const m = openModal(`<h2>${t("Tør {name}", { name: spoolName(s) })}</h2>
    <p>${t("Anbefalet for {m}: {temp}°C i {h} timer. Du får besked, når tiden er gået.", { m: s.material, temp: s.dry_temp_default, h: s.dry_hours_default })}</p>
    <form class="form" id="df"><div class="two">
      <div class="field"><label for="temp">${t("Temperatur (°C)")}</label><input id="temp" type="number" min="30" max="120" value="${s.dry_temp_default}"></div>
      <div class="field"><label for="hours">${t("Timer")}</label><input id="hours" type="number" step="0.5" min="0.5" max="72" value="${s.dry_hours_default}"></div></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Annuller")}</button><button class="btn primary">${t("Start tørring")}</button></div></form>`);
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#df").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api(`/api/filament/spools/${s.id}/dry`, { method: "POST", body: { temp: +m.querySelector("#temp").value, hours: +m.querySelector("#hours").value } }), t("Tørring startet"));
    if (r) { closeModal(); load(); }
  };
}

function weighForm(s) {
  const m = openModal(`<h2>${t("Vej rullen")}</h2>
    <p>${t("Læg rullen på en køkkenvægt og skriv hvad den vejer. PrintFarm trækker den tomme spole fra ({e} g).", { e: Math.round(s.empty_spool_g) })}</p>
    <form class="form" id="wf"><div class="field"><label for="gross">${t("Vægt med spole (gram)")}</label><input id="gross" type="number" min="0" step="1" required style="max-width:180px"></div>
      <div class="hint" id="calc"></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Annuller")}</button><button class="btn primary">${t("Gem")}</button></div></form>`);
  const g = m.querySelector("#gross");
  g.oninput = () => m.querySelector("#calc").textContent = g.value ? `= ${fmtG(Math.max(0, g.value - s.empty_spool_g))} ${t("filament tilbage")}` : "";
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#wf").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api(`/api/filament/spools/${s.id}/weigh`, { method: "POST", body: { gross_g: +g.value } }), t("Vægt gemt"));
    if (r) { closeModal(); load(); }
  };
}

// ---------------------------------------------------------------- add / edit
function spoolForm(spool = null, preset = {}) {
  const v = { material: "PLA", color_name: "", color_hex: "#888888", brand: "", net_weight_g: 1000, empty_spool_g: 250, price: 0,
    state: "sealed", location: "", note: "", diameter: 1.75, ...preset, ...(spool || {}) };
  const isEdit = !!spool;
  const m = openModal(`<h2>${isEdit ? t("Rediger rulle #{id}", { id: spool.id }) : t("Tilføj ruller")}</h2>
    <form class="form" id="sf">
      <div class="field"><label>${t("Materiale")}</label><div class="picks" id="mats">${MATERIALS.map((x) => `<button type="button" data-v="${x}" aria-pressed="${x === v.material}">${x}</button>`).join("")}</div>
        <input id="material" value="${esc(v.material)}" maxlength="30" required placeholder="${t("eller skriv selv, fx PLA Matte")}"></div>
      <div class="field"><label>${t("Farve")}</label><div class="swatches" id="cols">${COLORS.map(([n, h]) => `<button type="button" title="${n}" aria-label="${n}" data-n="${n}" data-h="${h}" style="background:${h}" aria-pressed="${n === v.color_name}"></button>`).join("")}</div>
        <div class="row"><input id="color_name" value="${esc(v.color_name)}" maxlength="40" placeholder="${t("Farvenavn, fx Jade White")}" style="flex:1"><input id="color_hex" type="color" value="${esc(v.color_hex)}" title="${t("Vælg præcis farve")}"></div></div>
      <div class="two">
        <div class="field"><label for="brand">${t("Mærke")} <span class="hint">(${t("valgfri")})</span></label><input id="brand" value="${esc(v.brand)}" maxlength="60" placeholder="Bambu, Prusament, eSun …" list="brands"></div>
        <div class="field"><label for="price">${t("Pris pr. rulle")} (${esc(cur())})</label><input id="price" type="number" min="0" step="0.01" value="${v.price || ""}" placeholder="0"></div>
      </div>
      <div class="field"><label>${t("Filament på rullen (netto)")}</label><div class="picks" id="wts">${WEIGHTS.map((w) => `<button type="button" data-v="${w}" aria-pressed="${w === v.net_weight_g}">${fmtG(w)}</button>`).join("")}
        <input id="net" type="number" min="1" value="${v.net_weight_g}" style="width:110px;padding:.35rem .6rem;border:1px solid var(--line);border-radius:9px;background:var(--bg)"> <span class="hint" style="align-self:center">g</span></div></div>
      ${isEdit ? `<div class="field"><label for="remaining">${t("Tilbage (gram)")}</label><input id="remaining" type="number" min="0" value="${Math.round(v.remaining_g)}" style="max-width:180px"></div>` :
      `<div class="two"><div class="field"><label>${t("Tilstand")}</label><div class="picks" id="sts">${["sealed", "opened", "dried"].map((x) => `<button type="button" data-v="${x}" aria-pressed="${x === v.state}">${STATE_LABEL[x]}</button>`).join("")}</div></div>
        <div class="field"><label for="count">${t("Antal ruller")}</label><input id="count" type="number" min="1" max="100" value="1" style="max-width:110px"></div></div>`}
      <div class="field"><label for="location">${t("Placering")} <span class="hint">(${t("valgfri")})</span></label><input id="location" value="${esc(v.location)}" maxlength="60" placeholder="${t("fx Hylde A, Tørreboks 1")}"></div>
      <details class="more"><summary>${t("Flere indstillinger")}</summary><div class="form" style="margin-top:.6rem">
        <div class="two"><div class="field"><label for="empty">${t("Tom spole vejer (g)")}</label><input id="empty" type="number" min="0" value="${v.empty_spool_g}"><span class="hint">${t("Bruges når du vejer rullen. Plastspoler vejer typisk 200-260 g, pap 140-180 g.")}</span></div>
        <div class="field"><label for="dia">${t("Diameter (mm)")}</label><select id="dia"><option ${v.diameter == 1.75 ? "selected" : ""}>1.75</option><option ${v.diameter == 2.85 ? "selected" : ""}>2.85</option></select></div></div>
        <div class="field"><label for="note">${t("Note")}</label><textarea id="note" maxlength="500">${esc(v.note)}</textarea></div></div></details>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Annuller")}</button><button class="btn primary">${isEdit ? t("Gem") : t("Tilføj")}</button></div>
    </form><datalist id="brands">${[...new Set(spools.map((s) => s.brand).filter(Boolean))].map((b) => `<option value="${esc(b)}">`).join("")}</datalist>`, { wide: true });

  const press = (box, btn) => box.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
  const mats = m.querySelector("#mats"), mat = m.querySelector("#material");
  mats.querySelectorAll("button").forEach((b) => b.onclick = () => { mat.value = b.dataset.v; press(mats, b); });
  mat.oninput = () => press(mats, [...mats.querySelectorAll("button")].find((b) => b.dataset.v === mat.value.trim().toUpperCase()));
  const cols = m.querySelector("#cols"), cn = m.querySelector("#color_name"), ch = m.querySelector("#color_hex");
  cols.querySelectorAll("button").forEach((b) => b.onclick = () => { cn.value = b.dataset.n; ch.value = b.dataset.h; press(cols, b); });
  const wts = m.querySelector("#wts"), net = m.querySelector("#net");
  wts.querySelectorAll("button").forEach((b) => b.onclick = () => { net.value = b.dataset.v; press(wts, b); });
  net.oninput = () => press(wts, [...wts.querySelectorAll("button")].find((b) => b.dataset.v === net.value));
  let state = v.state;
  const sts = m.querySelector("#sts");
  if (sts) sts.querySelectorAll("button").forEach((b) => b.onclick = () => { state = b.dataset.v; press(sts, b); });
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#sf").onsubmit = async (e) => {
    e.preventDefault();
    const body = {
      material: mat.value.trim(), color_name: cn.value.trim(), color_hex: ch.value, brand: m.querySelector("#brand").value.trim(),
      price: +m.querySelector("#price").value || 0, net_weight_g: +net.value || 1000, empty_spool_g: +m.querySelector("#empty").value || 0,
      diameter: +m.querySelector("#dia").value, location: m.querySelector("#location").value.trim(), note: m.querySelector("#note").value,
    };
    let r;
    if (isEdit) {
      body.remaining_g = +m.querySelector("#remaining").value;
      r = await act(() => api(`/api/filament/spools/${spool.id}`, { method: "PATCH", body }), t("Gemt"));
    } else {
      body.state = state;
      body.count = Math.max(1, +m.querySelector("#count").value || 1);
      r = await act(() => api("/api/filament/spools", { method: "POST", body }), body.count > 1 ? t("{n} ruller tilføjet", { n: body.count }) : t("Rulle tilføjet"));
    }
    if (r) { closeModal(); await load(); }
  };
}

// ---------------------------------------------------------------- setup wizard step
registerSetupStep({
  id: "filament", order: 40,
  when: (d) => d.modules.filament,
  title: "Hvad koster dit filament?",
  lead: "Så kan PrintFarm fortælle dig, hvad hvert print koster. Bare et cirka-tal, du kan ændre det når som helst.",
  render(el) {
    el.innerHTML = `<div class="spinner"></div>`;
    let s = null;
    api("/api/filament/settings").then((r) => {
      s = r;
      el.innerHTML = `<div class="card pad-lg form" style="max-width:560px">
        <div class="field"><label for="wz-ppk">${t("Pris pr. kg filament")} (${esc(s.currency)})</label>
          <input id="wz-ppk" type="number" min="0" step="1" value="${s.default_price_per_kg}">
          <span class="hint">${t("En rulle PLA på 1 kg koster typisk 150-200 kr.")}</span></div>
        <div class="field"><label for="wz-kwh">${t("Strømpris pr. kWh")} (${esc(s.currency)})</label>
          <input id="wz-kwh" type="number" min="0" step="0.1" value="${s.kwh_price}">
          <span class="hint">${t("Står på din elregning. Typisk 2-3 kr i Danmark.")}</span></div></div>
        <p class="hint" style="margin-top:1rem">${t("Dine ruller kan du skrive ind bagefter under Filament.")}</p>`;
    }).catch(() => { el.innerHTML = ""; });
    return {
      canSkip: true,
      save: async () => {
        if (!s) return;
        await api("/api/filament/settings", { method: "PUT", body: {
          default_price_per_kg: +$("#wz-ppk").value || 0, kwh_price: +$("#wz-kwh").value || 0 } });
      },
    };
  },
});

// ---------------------------------------------------------------- dashboard + printer drawer
// A small cache of /api/filament/overview shared by the dashboard section and the printer drawer,
// refreshed when the server says filament changed (a print ended, a spool was moved, ...).
const shared = { ov: null, loading: null, listeners: new Set() };
function refreshShared() {
  shared.loading = api("/api/filament/overview").then((ov) => {
    shared.ov = ov;
    shared.listeners.forEach((fn) => fn());
  }).catch(() => {}).finally(() => { shared.loading = null; });
  return shared.loading;
}
onMessage("filament.update", () => { if (shared.listeners.size) refreshShared(); else shared.ov = null; });

function fetchWhy(f) {
  const s = f.spool;
  if (f.reason === "runs_out") return t("løber tør under printet ({left} tilbage, {need} skal bruges)", { left: fmtG(s.remaining_g), need: fmtG(f.needed_g) });
  if (f.reason === "empty") return t("rullen er tom");
  return t("kun {left} tilbage", { left: fmtG(s.remaining_g) });
}
const cap = (x) => x ? x[0].toUpperCase() + x.slice(1) : x;
function fetchWhere(f) {
  const r = f.replacement;
  if (!r) return t("ingen på lager, køb en ny");
  return (r.location ? t("tag #{id} fra {loc}", { id: r.id, loc: r.location }) : t("tag rulle #{id}", { id: r.id })) + (r.state === "sealed" ? ` (${t("ny")})` : "");
}

registerDashboardSection({
  id: "filament", order: 10, module: "filament",
  render(el) {
    const draw = () => {
      const ov = shared.ov;
      if (!el.isConnected || !ov) return;
      const fetch = ov.to_fetch, drying = ov.drying || [], needDry = ov.needs_drying || [];
      const n = fetch.length + drying.length + (needDry.length ? 1 : 0);
      if (!n) { el.innerHTML = ""; return; }
      el.innerHTML = `<div class="section-head"><h2>${icon("spool")} ${t("Filament")}</h2><span class="meta">${n}</span><span class="spacer"></span>
          <a class="btn sm ghost" href="#/filament">${t("Åbn filament")}${icon("chevron")}</a></div>
        <div class="panel todo">
        ${fetch.map((f) => `<div class="todo-item st-${f.reason === "low" ? "paused" : "failed"}"><span class="ti">${sw(f.spool.color_hex)}</span>
          <div class="txt" data-fp="${f.printer_id}"><strong>${t("Hent {what} til {printer}", { what: spoolName(f.spool), printer: f.printer_name })}${f.slot_label ? ` · ${esc(f.slot_label)}` : ""}</strong>
          <span>${esc(fetchWhy(f))} · ${esc(fetchWhere(f))}</span></div>
          ${f.replacement ? `<button class="btn" data-swap="${f.replacement.id}:${f.printer_id}:${f.slot}">${icon("check")}${t("Skiftet")}</button>` : `<a class="btn" href="#/filament">${t("Se lager")}</a>`}</div>`).join("")}
        ${drying.map((s) => `<div class="todo-item st-${s.drying_left_s ? "printing" : "success"}"><span class="ti">${sw(s.color_hex)}</span>
          <div class="txt" data-fs="${s.id}"><strong>${t("{what} tørrer", { what: spoolName(s) })}</strong>
          <span>${s.drying_left_s ? t("færdig {when}", { when: fmtWhen(s.drying_left_s) }) : t("færdig nu, tag den ud")} · ${s.dry_temp}°C${s.location ? ` · ${esc(s.location)}` : ""}</span></div>
          ${s.drying_left_s ? "" : `<button class="btn" data-dried="${s.id}">${icon("check")}${t("Tørret")}</button>`}</div>`).join("")}
        ${needDry.length ? `<div class="todo-item st-paused"><span class="ti">${icon("thermo")}</span>
          <div class="txt"><strong>${needDry.length === 1 ? t("1 rulle bør tørres") : t("{n} ruller bør tørres", { n: needDry.length })}</strong>
          <span>${esc(needDry.slice(0, 4).map(spoolName).join(", "))}${needDry.length > 4 ? " …" : ""}</span></div>
          <a class="btn" href="#/filament">${t("Se dem")}</a></div>` : ""}</div>`;
      el.querySelectorAll("[data-swap]").forEach((b) => b.onclick = async () => {
        const [rep, pid, slot] = b.dataset.swap.split(":").map(Number);
        b.disabled = true;
        await act(() => api(`/api/filament/spools/${rep}/load`, { method: "POST", body: { printer_id: pid, slot } }), t("Rullen er skiftet"));
        refreshShared();
      });
      el.querySelectorAll("[data-dried]").forEach((b) => b.onclick = async () => {
        await act(() => api(`/api/filament/spools/${b.dataset.dried}/dry-done`, { method: "POST" }), t("Markeret som tørret"));
        refreshShared();
      });
      el.querySelectorAll("[data-fs]").forEach((x) => x.onclick = () => { location.hash = `#/filament/spool/${x.dataset.fs}`; });
      el.querySelectorAll("[data-fp]").forEach((x) => x.onclick = () => import("../printer-ui.js").then((m) => m.openPrinter(+x.dataset.fp)));
    };
    const fn = deferWhileTouching(draw);
    shared.listeners.add(fn);
    refreshShared();
    const timer = setInterval(() => { if (shared.ov?.drying?.length) refreshShared(); }, 60000);
    return () => { shared.listeners.delete(fn); clearInterval(timer); };
  },
});

registerPrinterSection({
  id: "filament", order: 10, module: "filament",
  render(p) {
    if (!shared.ov) { if (!shared.loading) refreshShared().then(() => shared.listeners.size || null); return ""; }
    const info = shared.ov.printers.find((x) => x.id === p.id);
    if (!info) return "";
    const warn = shared.ov.to_fetch.filter((f) => f.printer_id === p.id);
    return `<div class="dsec"><h3>${t("Filament i printeren")}</h3>
      ${warn.map((f) => `<div class="alert ${f.reason === "low" ? "warn" : ""}" style="margin-bottom:.7rem">${icon("alert")}<span>${esc(spoolName(f.spool))}: ${esc(fetchWhy(f))}. ${esc(cap(fetchWhere(f)))}.</span></div>`).join("")}
      ${info.spools.length ? info.spools.map((s) => `<div class="row" style="gap:.7rem;margin-bottom:.6rem">${sw(s.color_hex)}
          <div style="flex:1;min-width:0"><div class="row" style="justify-content:space-between"><strong>${esc(spoolName(s))}</strong><span class="num">${fmtG(s.remaining_g)}</span></div>
          <div class="faint" style="font-size:.84rem">${esc([s.slot_label, s.brand, `#${s.id}`].filter(Boolean).join(" · "))}</div>
          <div class="bar st-${s.low ? "paused" : "success"}" style="margin-top:.3rem"><i style="width:${Math.min(100, s.percent || 0)}%"></i></div></div></div>`).join("")
        : `<p class="muted" style="margin:0 0 .7rem">${t("Fortæl hvilken rulle der sidder i, så trækkes forbruget fra automatisk, og du får besked før den løber tør.")}</p>`}
      <div class="btn-row"><a class="btn sm" href="#/filament/printers">${icon("spool")}${info.spools.length ? t("Skift rulle") : t("Sæt rulle i")}</a></div></div>`;
  },
});
// keep the drawer fresh: when the filament cache changes, the printer drawer redraws on the next printer update anyway;
// a listener makes sure the first fetch shows up without waiting for one.
shared.listeners.add(() => { const d = document.querySelector("#drawer.open"); if (d) import("../store.js").then((m) => m.notify()); });
