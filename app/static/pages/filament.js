// Filament page: what to bring to the printers, drying, shopping list, stock per colour and every spool.
import "../lang/da/filament.js";
import { registerPage } from "../router.js";
import { registerDashboardSection, registerPrinterSection } from "../extensions.js";
import { t } from "../i18n.js";
import { $, esc, api, act, confirmModal, fmtDur, fmtWhen, icon, pageHead, emptyState, deferWhileTouching } from "../ui.js";
import { onMessage } from "../store.js";
import { openModal, closeModal, modalOpen, fmtG, fmtMoney } from "../modal.js";
import { currencySelect } from "../money.js";
import { combo } from "../combo.js";
import { STATE_LABEL, STATE_PILL, MATERIALS, COLORS, WEIGHTS, sw, spoolName, spoolLong, fmtM, extraInputs, readExtra, extraRows } from "../filament-common.js";
import { cat, loadCatalog, drawTypes, drawPlaces, filamentFinder, bindFinder, placeCombo, inPlace, settingsExtras, typeDetail } from "../filament-catalog.js";
import "../filament-labels.js";

const TABS = [["", t("Overview")], ["spools", t("Spools")], ["places", t("Places")], ["printers", t("In the printers")],
  ["types", t("Filament types")], ["settings", t("Settings")]];

let data = null;          // last /api/filament/overview
let spools = [];          // all spools (not empty)
let tab = "";
let filter = { state: "all", q: "", group: null, place: "" };  // place: a place and the places inside it, "-" = no place
const picked = new Set();  // spools ticked in the list (labels, move)
let refreshTimer = null, tickTimer = null;

const cur = () => data?.settings?.currency || "kr";
const isHere = () => location.hash.startsWith("#/filament");
// Storage places (shelves, dry boxes) are optional: by default all spools are one shared stock (Settings tab).
const usePlaces = () => !!data?.settings?.places;

// ---------------------------------------------------------------- entry
registerPage({
  id: "filament", title: "Filament", icon: "spool", order: 35, module: "filament",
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
  main.innerHTML = pageHead(t("Filament"), t("Your spools, and what to fetch, dry and buy."),
      `<button class="btn primary" id="add-spool">${icon("plus")}${t("Add spools")}</button>`) + `
    <div class="tabs" id="ftabs">${TABS.map(([k, l]) => `<a class="chip" href="#/filament${k ? "/" + k : ""}" aria-pressed="${k === tab}">${l}</a>`).join("")}</div>
    <div id="fbody"><div class="empty"><span class="spinner"></span></div></div>`;
  $("#add-spool").onclick = () => spoolForm();
  await load();
  if (parts[0] === "spool" && parts[1]) spoolDetail(+parts[1]);
  clearInterval(tickTimer);
  tickTimer = setInterval(() => { if (!isHere()) return clearInterval(tickTimer); if (!modalOpen()) draw(); }, 30000);
}

async function load() {
  const [ov, list] = await Promise.all([act(() => api("/api/filament/overview")), act(() => api("/api/filament/spools")), loadCatalog()]);
  if (!ov || !list) return;
  data = ov; spools = list;
  if (filter.state === "used") await loadUsed();
  if (isHere() && $("#fbody")) draw();
}

let used = [];  // used-up spools, fetched when that filter is picked
async function loadUsed() { used = (await act(() => api("/api/filament/spools?only_empty=true"))) || []; }

// what the catalog tabs need from this page
const ctx = { get spools() { return spools; }, get data() { return data; }, reload: () => load(), spoolForm: (...a) => spoolForm(...a),
  spoolDetail: (id) => spoolDetail(id), cur: () => cur(),
  showPlace: (name) => { filter.place = name; filter.state = "all"; } };

function draw() {
  const body = $("#fbody");
  if (!body) return;
  const placesTab = $('#ftabs a[href="#/filament/places"]');
  if (placesTab) placesTab.hidden = !usePlaces();
  if (tab === "spools") return drawSpools(body);
  if (tab === "printers") return drawPrinters(body);
  if (tab === "settings") return drawSettings(body);
  if (tab === "places" && usePlaces()) return drawPlaces(body, ctx);
  if (tab === "types") return drawTypes(body, ctx);
  drawOverview(body);
}

// ---------------------------------------------------------------- overview
function drawOverview(body) {
  const s = data.summary;
  if (!spools.length && !data.stock.length) {
    body.innerHTML = `<div class="panel">${emptyState({ art: "spool", title: t("Keep track of your filament"),
      text: t("Enter your filament spools, and Spoolmill keeps an eye on how much is left, what needs drying, which spools to fetch for the printers, and what each print costs.")
        + `<br><span class="hint">${t("You don't need to enter your spools to get a price per print: without spools, your default price per kg is used.")}</span>`,
      actions: `<button class="btn primary lg" id="first">${icon("plus")}${t("Add your first spool")}</button><a class="btn lg" href="#/filament/settings">${t("Set filament price")}</a>` })}</div>`;
    $("#first").onclick = () => spoolForm();
    return;
  }
  const fetch = data.to_fetch, drying = spools.filter((x) => x.state === "drying"),
    needDry = spools.filter((x) => x.needs_drying), buy = data.stock.filter((g) => g.to_buy > 0);
  const kpi = (v, l, sub, go, warn) => `<${go ? `button data-go="${go}"` : "div"} class="kpi ${warn ? "warn" : ""}"><div class="v">${v}</div><div class="l">${esc(l)}</div>${sub ? `<div class="s">${sub}</div>` : ""}</${go ? "button" : "div"}>`;
  const todo = [
    ...fetch.map(fetchRow), ...drying.map(dryingRow), ...needDry.map(needDryRow),
    ...buy.map((g) => `<div class="frow">${sw(g.color_hex)}<div class="main"><div class="title">${t("Buy {n}", { n: g.to_buy })}: ${esc(g.color_name || "")} ${esc(g.material)}</div>
      <div class="meta">${t("{n} in stock, you want at least {m}", { n: g.spare, m: g.min_spools })}</div></div>
      <button class="btn sm ghost" data-buy="${data.stock.indexOf(g)}">${t("Change")}</button></div>`),
  ];
  body.innerHTML = `
    <section class="kpis">
      ${kpi(fmtG(s.grams), t("in stock"), `${s.spools} ${s.spools === 1 ? t("spool") : t("spools")}${s.value ? ` · ${fmtMoney(s.value, cur())}` : ""}`, "spools")}
      ${kpi(s.loaded, t("spools in the printers"), "", "printers")}
      ${kpi(s.to_fetch, t("to fetch for the printers"), "", "", s.to_fetch)}
      ${kpi(s.needs_drying, t("need drying"), s.drying ? `${s.drying} ${t("drying now")}` : "", "", s.needs_drying)}
      ${kpi(s.to_buy, t("to buy"), "", "", s.to_buy)}
    </section>
    ${todo.length ? `<div class="section-head"><h2>${t("To do")}</h2><span class="meta">${todo.length}</span></div>
      <div class="panel f-todo">${todo.join("")}</div>` : ""}
    <div class="section-head" ${todo.length ? 'style="margin-top:1.6rem"' : ""}><h2>${t("Stock per colour")}</h2><span class="meta">${data.stock.length}</span></div>
    <div class="panel table-wrap"><table><thead><tr><th>${t("Colour")}</th><th class="num">${t("In stock")}</th><th class="hide-sm"></th><th></th></tr></thead>
      <tbody>${data.stock.map(stockRow).join("")}</tbody></table></div>`;

  body.querySelectorAll("[data-go]").forEach((b) => b.onclick = () => location.hash = `#/filament/${b.dataset.go}`);
  body.querySelectorAll("[data-spool]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); spoolDetail(+b.dataset.spool); });
  body.querySelectorAll("[data-swap]").forEach((b) => b.onclick = async () => {
    const [rep, pid, slot] = b.dataset.swap.split(":").map(Number);
    await act(() => api(`/api/filament/spools/${rep}/load`, { method: "POST", body: { printer_id: pid, slot } }), t("The spool was changed"));
    load();
  });
  body.querySelectorAll("[data-drydone]").forEach((b) => b.onclick = async () => {
    await act(() => api(`/api/filament/spools/${b.dataset.drydone}/dry-done`, { method: "POST" }), t("Marked as dried"));
    load();
  });
  body.querySelectorAll("[data-dry]").forEach((b) => b.onclick = () => dryForm(spools.find((x) => x.id === +b.dataset.dry)));
  body.querySelectorAll("[data-group]").forEach((b) => b.onclick = () => groupModal(data.stock[+b.dataset.group]));
  body.querySelectorAll("[data-buy]").forEach((b) => b.onclick = () => groupModal(data.stock[+b.dataset.buy]));
}

function fetchRow(f) {
  const s = f.spool, r = f.replacement;
  const why = f.reason === "runs_out" ? t("runs out during the print: {need} needed, {left} left", { need: fmtG(f.needed_g), left: fmtG(s.remaining_g) })
    : f.reason === "empty" ? t("empty") : t("{left} left", { left: fmtG(s.remaining_g) });
  const where = r ? (r.location ? t("take #{id} from {loc}", { id: r.id, loc: r.location }) : t("take spool #{id}", { id: r.id }))
    + (r.state === "sealed" ? ` (${t("new spool")})` : "") : t("none in stock, buy a new one");
  return `<div class="frow">${sw(s)}<div class="main">
      <div class="title">${esc(f.printer_name)}${f.slot_label ? ` · ${esc(f.slot_label)}` : ""}: ${esc(spoolName(s))}</div>
      <div class="meta"><span class="badge st-${f.reason === "low" ? "warn" : "bad"}">${esc(why)}</span> → ${esc(where)}</div></div>
    ${r ? `<button class="btn sm" data-swap="${r.id}:${f.printer_id}:${f.slot}" title="${t("Record that the new spool is in the printer")}">${t("Changed")}</button>` : ""}</div>`;
}

function dryingRow(s) {
  const done = s.drying_left_s === 0;
  return `<div class="frow">${sw(s)}<div class="main f-click" data-spool="${s.id}"><div class="title">${t("Drying")}: ${esc(spoolLong(s))}</div>
    <div class="meta">${done ? t("complete") : t("{left} left", { left: fmtDur(s.drying_left_s) })} · ${s.dry_temp}°C${s.location ? ` · ${esc(s.location)}` : ""}</div></div>
    <button class="btn sm ${done ? "green" : ""}" data-drydone="${s.id}">${t("Dried")}</button></div>`;
}

function needDryRow(s) {
  return `<div class="frow">${sw(s)}<div class="main f-click" data-spool="${s.id}"><div class="title">${t("Needs drying")}: ${esc(spoolLong(s))}</div>
    <div class="meta">${t("open for {d} days ({m} handles about {max})", { d: Math.floor(s.days_open), m: s.material, max: s.dry_days })}${s.printer_name ? ` · ${t("is in")} ${esc(s.printer_name)}` : ""}</div></div>
    <button class="btn sm" data-dry="${s.id}">${t("Dry")}</button></div>`;
}

function stockRow(g, i) {
  const c = g.counts;
  const pills = [["sealed", "idle"], ["opened", "idle"], ["dried", "success"], ["drying", "printing"], ["loaded", "printing"]]
    .filter(([k]) => c[k]).map(([k, cls]) => `<span class="badge st-${cls}">${c[k]} ${STATE_LABEL[k].toLowerCase()}</span>`);
  if (g.to_buy) pills.push(`<span class="badge st-paused">${t("buy {n}", { n: g.to_buy })}</span>`);
  if (g.needs_drying) pills.push(`<span class="badge st-paused">${g.needs_drying} ${t("need drying")}</span>`);
  if (!g.spools) pills.push(`<span class="badge st-failed">${t("none in stock")}</span>`);
  return `<tr class="link" data-group="${i}"><td><div class="f-col">${sw(g.color_hex, "sm")}<span><strong>${esc(g.color_name || t("No colour"))}</strong> <span class="faint">${esc(g.material)}</span></span></div></td>
    <td class="num"><strong>${fmtG(g.grams)}</strong> <span class="faint">· ${g.spools} ${g.spools === 1 ? t("spool") : t("spools")}${g.min_spools ? ` · ${t("min.")} ${g.min_spools}` : ""}</span></td>
    <td class="hide-sm"><div class="f-pills">${pills.join("")}</div></td><td class="num">${icon("chevron")}</td></tr>`;
}

function groupModal(g) {
  const list = spools.filter((s) => s.material.toUpperCase() === g.material.toUpperCase() && s.color_name.toLowerCase() === g.color_name.toLowerCase());
  const m = openModal(`<div class="spool-hero">${sw(g.color_hex)}<div><h2>${esc(g.color_name || t("No colour"))} ${esc(g.material)}</h2>
      <div class="sub">${fmtG(g.grams)} ${t("in total")} · ${g.spools} ${g.spools === 1 ? t("spool") : t("spools")}</div></div></div>
    <div class="form f-min"><div class="field"><label for="min">${t("How many spools do you always want in stock?")}</label>
      <div class="row"><input id="min" type="number" min="0" max="1000" value="${g.min_spools}" style="width:100px">
      <span class="hint">${t("Spools in the printers don't count. If you go below, the colour goes on the shopping list. 0 = no limit.")}</span></div></div></div>
    ${list.length ? `<div class="section f-group-list"><h3>${t("Spools")}</h3>${list.map((s) => `<div class="frow">${sw(s, "sm")}<div class="main">
      <div class="title"><a href="javascript:void 0" data-spool="${s.id}">#${s.id}${s.brand ? ` ${esc(s.brand)}` : ""}</a> <span class="badge st-${STATE_PILL[s.state]}">${STATE_LABEL[s.state]}</span></div>
      <div class="meta">${fmtG(s.remaining_g)} ${t("left")}${s.printer_name ? ` · ${esc(s.printer_name)} ${esc(s.slot_label)}` : s.location ? ` · ${esc(s.location)}` : ""}</div></div>
      <button class="btn sm ghost" data-remove="${s.id}" aria-label="${t("Remove spool #{id}", { id: s.id })}">${icon("trash")}<span class="hide-sm">${t("Remove")}</span></button></div>`).join("")}</div>` : ""}
    <div class="btn-row"><button class="btn" data-close>${t("Close")}</button><span class="spacer"></span>
      <button class="btn" id="more">${icon("plus")}${t("Add spool in this colour")}</button><button class="btn primary" id="save">${t("Save")}</button></div>`);
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelectorAll("[data-spool]").forEach((a) => a.onclick = () => spoolDetail(+a.dataset.spool));
  m.querySelectorAll("[data-remove]").forEach((b) => b.onclick = () => removeSpool(list.find((s) => s.id === +b.dataset.remove)));
  m.querySelector("#more").onclick = () => spoolForm(null, { material: g.material, color_name: g.color_name, color_hex: g.color_hex, ...(list[0] ? { brand: list[0].brand, price: list[0].price, net_weight_g: list[0].net_weight_g } : {}) });
  m.querySelector("#save").onclick = async () => {
    const r = await act(() => api("/api/filament/targets", { method: "PUT", body: { material: g.material, color_name: g.color_name, min_spools: +m.querySelector("#min").value || 0 } }), t("Saved"));
    if (r) { closeModal(); load(); }
  };
}

// ---------------------------------------------------------------- spools tab
function drawSpools(body) {
  const counts = { all: spools.length };
  spools.forEach((s) => counts[s.state] = (counts[s.state] || 0) + 1);
  counts.low = spools.filter((s) => s.low).length;
  counts.needs_drying = spools.filter((s) => s.needs_drying).length;
  counts.used = filter.state === "used" ? used.length : 1;
  const chips = [["all", t("All")], ["sealed", STATE_LABEL.sealed], ["opened", STATE_LABEL.opened], ["dried", STATE_LABEL.dried],
    ["drying", STATE_LABEL.drying], ["loaded", STATE_LABEL.loaded], ["low", t("Almost empty")], ["needs_drying", t("Needs drying")], ["used", t("Used up")]];
  const q = filter.q.toLowerCase();
  const fieldText = (s) => Object.values(s.extra || {}).join(" ");
  const src = filter.state === "used" ? used : spools;
  const list = src.filter((s) => (filter.state === "all" || filter.state === "used" || s.state === filter.state || (filter.state === "low" && s.low) || (filter.state === "needs_drying" && s.needs_drying))
    && (!filter.place || (filter.place === "-" ? !s.location && s.state !== "loaded" : s.state !== "loaded" && inPlace(s.location, filter.place)))
    && (!q || `${s.id} #${s.id} ${s.brand} ${s.material} ${s.color_name} ${s.location} ${s.printer_name || ""} ${s.lot_nr || ""} ${s.note || ""} ${fieldText(s)}`.toLowerCase().includes(q)));
  for (const id of [...picked]) if (!src.some((s) => s.id === id)) picked.delete(id);
  body.innerHTML = `<div class="toolbar">${chips.filter(([k]) => k === "all" || counts[k]).map(([k, l]) =>
      `<button class="chip" data-st="${k}" aria-pressed="${filter.state === k}">${l}${k === "used" && filter.state !== "used" ? "" : `<span class="n">${counts[k] || 0}</span>`}</button>`).join("")}
      <span class="spacer"></span>${usePlaces() && cat.places.length ? `<div class="field"><select id="fplace" aria-label="${t("Place")}">
        <option value="">${t("All places")}</option>${cat.places.map((p) => `<option value="${esc(p.name)}" ${p.name === filter.place ? "selected" : ""}>${"\u00a0\u00a0".repeat(p.depth)}${esc(p.leaf || p.name)}</option>`).join("")}
        <option value="-" ${filter.place === "-" ? "selected" : ""}>${t("No place")}</option></select></div>` : ""}
      <div class="field" style="min-width:220px"><input id="q" type="search" placeholder="${t("Search colour, brand, place…")}" value="${esc(filter.q)}"></div></div>
    <div class="f-bulk" ${picked.size ? "" : "hidden"}><strong>${t("{n} chosen", { n: picked.size })}</strong><span class="spacer"></span>
      <button class="btn sm" id="b-label">${icon("tag")}${t("Print labels")}</button>${usePlaces() ? `<button class="btn sm" id="b-move">${icon("pin")}${t("Move")}</button>` : ""}
      <button class="btn sm ghost" id="b-none">${t("Clear")}</button></div>
    <div class="panel table-wrap">${list.length ? `<table><thead><tr><th class="f-pick"><input type="checkbox" id="pick-all" aria-label="${t("Choose all")}" ${list.every((s) => picked.has(s.id)) ? "checked" : ""}></th><th>${t("Spool")}</th><th class="hide-sm">${t("Status")}</th><th>${t("Back")}</th><th class="hide-sm">${t("Where")}</th><th class="hide-sm">${t("Price/kg")}</th></tr></thead><tbody>
      ${list.map((s) => `<tr class="click" data-id="${s.id}"><td class="f-pick"><input type="checkbox" data-pick="${s.id}" aria-label="#${s.id}" ${picked.has(s.id) ? "checked" : ""}></td><td><div style="display:flex;gap:.6rem;align-items:center">${sw(s, "sm")}<div><strong>${esc(spoolName(s))}</strong>
        <div class="hint">#${s.id}${s.brand ? ` · ${esc(s.brand)}` : ""}${s.lot_nr ? ` · ${t("lot")} ${esc(s.lot_nr)}` : ""}</div>
        <div class="hint show-sm">${esc(STATE_LABEL[s.state])}${s.printer_name ? ` · ${esc(s.printer_name)}` : s.location ? ` · ${esc(s.location)}` : ""}</div></div></div></td>
        <td class="hide-sm"><span class="badge st-${STATE_PILL[s.state]}">${STATE_LABEL[s.state]}</span>${s.needs_drying ? ` <span class="badge st-paused">${t("need drying")}</span>` : ""}</td>
        <td style="min-width:130px"><div class="num"><strong>${fmtG(s.remaining_g)}</strong> <span class="hint">${fmtM(s.remaining_m)}</span></div>
          <div class="bar st-${s.low ? "paused" : "success"}"><i style="width:${Math.min(100, s.percent || 0)}%"></i></div></td>
        <td class="hide-sm">${s.printer_name ? `${esc(s.printer_name)} <span class="hint">${esc(s.slot_label)}</span>` : esc(s.location) || `<span class="hint">–</span>`}</td>
        <td class="num hide-sm">${s.price_per_g ? fmtMoney(s.price_per_g * 1000, cur()) : `<span class="hint">–</span>`}</td></tr>`).join("")}
      </tbody></table>` : `<div class="empty"><p>${src.length ? t("No spools match.") : filter.state === "used" ? t("No used-up spools.") : t("No spools yet.")}</p></div>`}</div>`;
  body.querySelectorAll("[data-st]").forEach((c) => c.onclick = async () => {
    filter.state = c.dataset.st;
    if (filter.state === "used") await loadUsed();
    drawSpools(body);
  });
  body.querySelectorAll("[data-pick]").forEach((c) => {
    c.onclick = (e) => e.stopPropagation();
    c.onchange = () => { c.checked ? picked.add(+c.dataset.pick) : picked.delete(+c.dataset.pick); drawSpools(body); };
  });
  body.querySelectorAll("td.f-pick").forEach((td) => td.onclick = (e) => e.stopPropagation());
  const all = $("#pick-all");
  if (all) all.onchange = () => { list.forEach((s) => all.checked ? picked.add(s.id) : picked.delete(s.id)); drawSpools(body); };
  $("#b-none").onclick = () => { picked.clear(); drawSpools(body); };
  $("#b-label").onclick = () => printLabels([...picked]);
  if ($("#b-move")) $("#b-move").onclick = () => moveForm([...picked]);
  const fp = $("#fplace");
  if (fp) fp.onchange = () => { filter.place = fp.value; drawSpools(body); };
  const qi = $("#q");
  qi.oninput = () => { filter.q = qi.value; drawSpools(body); const n = $("#q"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  body.querySelectorAll("tr[data-id]").forEach((r) => r.onclick = () => spoolDetail(+r.dataset.id));
}

// ---------------------------------------------------------------- printers tab
function slotOptions(kind) {
  if (kind === "bambu") {
    const o = [[254, t("External spool holder")]];
    for (let u = 0; u < 4; u++) for (let i = 0; i < 4; i++) o.push([u * 4 + i, `AMS ${u + 1} · ${t("slot")} ${i + 1}`]);
    return o;
  }
  return [0, 1, 2, 3, 4].map((i) => [i, `${t("Tool")} ${i + 1}`]);
}

function drawPrinters(body) {
  if (!data.printers.length) {
    body.innerHTML = `<div class="panel">${emptyState({ art: "printer", title: t("You don't have any printers yet"), actions: `<a class="btn primary" href="#/printers/new">${icon("plus")}${t("Add printer")}</a>` })}</div>`;
    return;
  }
  body.innerHTML = `<p class="lead">${t("Tell Spoolmill which spool is where. Then usage is taken off the spool automatically after each print, and you're told before it runs out.")}</p>
    <div class="card">${data.printers.map((p) => {
      const used = new Set(p.spools.map((s) => s.slot));
      const amsOnly = p.ams.filter((a) => !used.has(a.global_slot));
      return `<div class="printer-row"><div class="pname">${esc(p.name)}<small>${esc(p.group || "")}</small></div><div class="slots">
        ${p.spools.map((s) => `<button class="slot" data-spool="${s.id}">${sw(s, "sm")}<span><span class="l">${esc(s.slot_label)}</span>
          <span class="v">${esc(spoolName(s))}</span> <span class="hint">${fmtG(s.remaining_g)}</span></span></button>`).join("")}
        ${amsOnly.map((a) => `<button class="slot empty" data-load="${p.id}" data-slot="${a.global_slot}" data-mat="${esc(a.type)}" data-hex="${esc(a.color)}">${sw(a.color, "sm")}<span><span class="l">${esc(a.label)}</span>
          <span class="v">${esc(a.type)}${a.remain >= 0 ? ` ${a.remain}%` : ""}</span> <span class="hint">${t("choose spool")}</span></span></button>`).join("")}
        <button class="slot empty" data-load="${p.id}"><span class="v">+ ${t("Load spool")}</span></button></div></div>`;
    }).join("")}</div>`;
  body.querySelectorAll("[data-spool]").forEach((b) => b.onclick = () => spoolDetail(+b.dataset.spool));
  body.querySelectorAll("[data-load]").forEach((b) => b.onclick = () => loadForm(null, +b.dataset.load,
    b.dataset.slot != null ? +b.dataset.slot : null, b.dataset.mat ? { material: b.dataset.mat, color_hex: b.dataset.hex } : null));
}

// ---------------------------------------------------------------- settings tab
function drawSettings(body) {
  const s = data.settings;
  body.innerHTML = `<form class="card form" id="fs" style="max-width:640px">
    <p class="lead" style="margin:0">${t("Used to work out the price of each print. A spool's own price is used when it's entered; otherwise the default price.")}</p>
    <div class="two">
      <div class="field"><label for="dp">${t("Default price per kg of filament")}</label><input id="dp" type="number" step="0.01" min="0" value="${s.default_price_per_kg}"><span class="hint">${t("For prints where the spool is unknown.")}</span></div>
      <div class="field"><label for="cu">${t("Currency")}</label>${currencySelect("cu", s.currency_code)}<span class="hint">${t("Used for every price in Spoolmill.")}</span></div>
    </div>
    <div class="two">
      <div class="field"><label for="kwh">${t("Electricity price per kWh")}</label><input id="kwh" type="number" step="0.01" min="0" value="${s.kwh_price}"></div>
      <div class="field"><label for="w">${t("Printer power use (watts)")}</label><input id="w" type="number" min="0" value="${s.printer_watts}"><span class="hint">${t("Average while printing. Typically 100-150 W for PLA, 200-350 W for ABS/ASA with a hot bed.")}</span></div>
    </div>
    <label class="toggle-row" style="padding:.2rem 0;cursor:pointer"><span class="ti">${icon("pin")}</span>
      <div><strong>${t("Storage places")}</strong><p>${t("Shelves and dry boxes, so you know where each spool is. Off: all spools are one shared stock.")}</p></div>
      <span class="switch"><input type="checkbox" id="fplaces" ${s.places ? "checked" : ""}><span></span></span></label>
    <div class="field"><label for="low">${t("Warn when a spool in a printer has less than (grams)")}</label><input id="low" type="number" min="0" value="${s.low_g}" style="max-width:160px"></div>
    <div class="btn-row"><span class="spacer"></span><button class="btn primary" type="submit">${t("Save")}</button></div></form>
    <div id="f-extras" style="max-width:640px;margin-top:1.2rem"></div>`;
  settingsExtras($("#f-extras"), ctx);
  $("#fs").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api("/api/filament/settings", { method: "PUT", body: {
      default_price_per_kg: +$("#dp").value || 0, currency: $("#cu").value, kwh_price: +$("#kwh").value || 0,
      printer_watts: +$("#w").value || 0, low_g: +$("#low").value || 0, places: $("#fplaces").checked } }), t("Saved"));
    if (r) load();
  };
}

// ---------------------------------------------------------------- spool detail
async function spoolDetail(id) {
  let s = spools.find((x) => x.id === id) || used.find((x) => x.id === id) || await act(() => api(`/api/filament/spools/${id}`));
  if (!s) return;
  const day = (ts) => ts ? new Date(ts * 1000).toLocaleDateString() : "";
  const rows = [
    [t("Brand"), esc(s.brand) || "–"], [t("Material"), esc(s.material) + (s.filament_id ? ` <a href="javascript:void 0" data-type="${s.filament_id}" class="hint">${t("filament type")}</a>` : "")],
    [t("Back"), `${fmtG(s.remaining_g)} ${t("of")} ${fmtG(s.net_weight_g)} (${s.percent}%) · ${fmtM(s.remaining_m)}`],
    [t("Price"), s.price ? `${fmtMoney(s.price, cur())} · ${fmtMoney(s.price_per_g * 1000, cur())}/kg` : "–"],
    [t("Where"), s.printer_name ? `${esc(s.printer_name)} · ${esc(s.slot_label)}` : esc(s.location) || "–"],
    s.extruder_temp || s.bed_temp ? [t("Temperatures"), [s.extruder_temp ? `${t("nozzle")} ${s.extruder_temp}°C` : "", s.bed_temp ? `${t("bed")} ${s.bed_temp}°C` : ""].filter(Boolean).join(" · ")] : null,
    s.days_open != null ? [s.dried_at ? t("Dried") : t("Opened"), s.days_open < 1 ? t("today") : `${Math.floor(s.days_open)} ${Math.floor(s.days_open) === 1 ? t("day ago") : t("days ago")}`] : null,
    s.first_used_at ? [t("Used"), `${day(s.first_used_at)}${s.last_used_at && day(s.last_used_at) !== day(s.first_used_at) ? ` – ${day(s.last_used_at)}` : ""}`] : null,
    s.state !== "empty" ? [t("Drying"), `${s.dry_temp_default}°C ${t("for")} ${s.dry_hours_default} ${t("hours")}`] : null,
    s.lot_nr ? [t("Lot number"), esc(s.lot_nr)] : null,
    ...extraRows(cat.fields, "spool", s.extra),
    s.note ? [t("Note"), esc(s.note)] : null,
  ].filter(Boolean);
  const m = openModal(`<div class="spool-hero">${sw(s)}<div><h2>${esc(spoolName(s))}</h2>
      <div class="sub">#${s.id} · <span class="badge st-${STATE_PILL[s.state]}">${STATE_LABEL[s.state]}</span>
      ${s.state === "drying" ? ` ${t("done in")} ${fmtDur(s.drying_left_s)}` : ""}${s.needs_drying ? ` <span class="badge st-paused">${t("need drying")}</span>` : ""}</div></div></div>
    <div class="bar st-${s.low ? "paused" : "success"}" style="margin-bottom:1rem"><i style="width:${Math.min(100, s.percent || 0)}%"></i></div>
    <dl class="kv">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
    <div id="hist"></div>
    <div class="action-grid">
      ${s.state !== "loaded" && s.state !== "empty" ? `<button class="btn primary" data-a="load">${t("Put in printer")}</button>` : ""}
      ${s.state === "empty" ? `<button class="btn primary" data-a="restore">${t("Put back in stock")}</button>` : ""}
      ${s.state === "loaded" ? `<button class="btn" data-a="unload">${t("Take out of printer")}</button>` : ""}
      ${s.state === "drying" ? `<button class="btn success" data-a="drydone">${t("Done drying")}</button>` : s.state !== "empty" ? `<button class="btn" data-a="dry">${t("Dry the spool")}</button>` : ""}
      ${s.state === "sealed" ? `<button class="btn" data-a="open">${t("Open the spool")}</button>` : ""}
      ${s.state !== "empty" ? `<button class="btn" data-a="weigh">${t("Weigh the spool")}</button>` : ""}
      ${s.state !== "empty" && s.state !== "loaded" ? `<button class="btn" data-a="move">${t("Move")}</button>` : ""}
      <button class="btn" data-a="edit">${t("Edit")}</button>
      ${s.state !== "empty" ? `<button class="btn danger-ghost" data-a="remove">${icon("trash")}${t("Remove spool")}</button>` : ""}
    </div>
    <div class="btn-row"><button class="btn sm ghost" data-a="label">${icon("tag")}${t("Print label")}</button><button class="btn sm ghost" data-a="copy">${t("Add one like it")}</button>
      ${s.state === "empty" ? `<button class="btn sm ghost f-del" data-a="delete">${t("Delete")}</button>` : ""}<span class="spacer"></span><button class="btn" data-close>${t("Close")}</button></div>`);
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelectorAll("[data-type]").forEach((a) => a.onclick = () => typeDetail(+a.dataset.type, ctx));
  api(`/api/filament/spools/${s.id}/history`).then((h) => {
    const el = m.querySelector("#hist");
    if (!el || !h.length) return;
    el.innerHTML = `<div class="section"><h3>${t("Used in")}</h3>${h.slice(0, 5).map((u) => `<div class="f-hist"><span>${esc(u.name || t("Print"))}</span>
      <span class="hint">${esc(u.printer_name || "")} · ${new Date(u.started_at * 1000).toLocaleDateString()}</span><span class="num">${fmtG(u.grams)}</span></div>`).join("")}
      ${h.length > 5 ? `<div class="hint">${t("{n} prints in all", { n: h.length })}</div>` : ""}</div>`;
  }).catch(() => {});
  const done = async (p, msg) => { const r = await act(p, msg); if (r !== undefined) { closeModal(); await load(); } return r; };
  m.querySelectorAll("[data-a]").forEach((b) => b.onclick = async () => {
    const a = b.dataset.a;
    if (a === "load") loadForm(s);
    if (a === "unload") unloadForm(s);
    if (a === "dry") dryForm(s);
    if (a === "move") moveForm([s.id]);
    if (a === "label") printLabels([s.id]);
    if (a === "restore") done(() => api(`/api/filament/spools/${s.id}/restore`, { method: "POST" }), t("The spool is back in stock"));
    if (a === "drydone") done(() => api(`/api/filament/spools/${s.id}/dry-done`, { method: "POST" }), t("Marked as dried"));
    if (a === "open") done(() => api(`/api/filament/spools/${s.id}`, { method: "PATCH", body: { state: "opened" } }), t("The spool is opened"));
    if (a === "weigh") weighForm(s);
    if (a === "edit") spoolForm(s);
    if (a === "copy") spoolForm(null, { ...s, state: "sealed", remaining_g: null, location: s.location });
    if (a === "remove") removeSpool(s);
    if (a === "delete") {
      closeModal();
      if (await confirmModal(t("Delete spool #{id}?", { id: s.id }), t("Only delete if the spool was entered by mistake. A used spool should be marked as empty."), t("Delete"), true))
        done(() => api(`/api/filament/spools/${s.id}`, { method: "DELETE" }).then(() => true), t("The spool was deleted"));
    }
  });
}

// Remove a spool: used up / thrown out keeps it for the statistics, added by mistake deletes it.
async function removeSpool(s) {
  if (!s) return;
  const uses = await api(`/api/filament/spools/${s.id}/history`).then((h) => h.length).catch(() => 0);
  const m = openModal(`<h2>${t("Remove spool #{id}", { id: s.id })}</h2>
    <p class="hint" style="margin-top:-.4rem">${esc(spoolLong(s))} · ${fmtG(s.remaining_g)} ${t("left")}</p>
    ${s.in_print ? `<p>${t("{printer} is printing with this spool. Remove it when the print is done.", { printer: esc(s.printer_name) })}</p>` : `
    ${s.printer_name ? `<p>${t("It's in {printer} ({slot}) and is taken out of the printer.", { printer: esc(s.printer_name), slot: esc(s.slot_label) })}</p>` : ""}
    <div class="choices choices-2 f-remove">
      <button type="button" class="choice" data-how="used"><strong>${t("Used up or thrown out")}</strong>
        <p>${t("Leaves the stock. Its prints and usage stay in the statistics.")}</p></button>
      <button type="button" class="choice" data-how="mistake"><strong>${t("Added by mistake")}</strong>
        <p>${uses ? t("Deleted for good. It was used in {n} prints, so \"Used up\" fits better.", { n: uses }) : t("Deleted for good, as if it was never added.")}</p></button>
    </div>`}
    <div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${s.in_print ? t("Close") : t("Cancel")}</button></div>`);
  m.querySelector("[data-close]").onclick = closeModal;
  const go = async (how, msg) => {
    const r = await act(() => api(`/api/filament/spools/${s.id}/remove`, { method: "POST", body: { how } }), msg);
    if (r) { closeModal(); picked.delete(s.id); await load(); }
  };
  m.querySelectorAll("[data-how]").forEach((b) => b.onclick = async () => {
    if (b.dataset.how === "used") return go("used", t("Spool #{id} has left the stock", { id: s.id }));
    closeModal();
    if (await confirmModal(t("Delete spool #{id} for good?", { id: s.id }), t("It can't be undone."), t("Delete"), true))
      go("mistake", t("The spool was deleted"));
  });
}

function printLabels(ids) {
  if (!ids.length) return;
  window.open(`#/filament/labels/${ids.join(",")}`, "_blank", "noopener");
}

function moveForm(ids) {
  const m = openModal(`<h2>${ids.length === 1 ? t("Move spool #{id}", { id: ids[0] }) : t("Move {n} spools", { n: ids.length })}</h2>
    <form class="form" id="mf"><div class="field"><label for="mloc">${t("Place")}</label>
      <input id="mloc" maxlength="130" placeholder="${t("Pick or type a place")}"></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary">${t("Move")}</button></div></form>`);
  m.querySelector("[data-close]").onclick = closeModal;
  placeCombo(m.querySelector("#mloc"));
  m.querySelector("#mloc").focus();
  m.querySelector("#mf").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api("/api/filament/spools/move", { method: "POST", body: { ids, location: m.querySelector("#mloc").value.trim() } }), t("Moved"));
    if (r) { closeModal(); picked.clear(); load(); }
  };
}

function loadForm(spool, printerId = null, slot = null, hint = null) {
  const printers = data.printers;
  if (!printers.length) { closeModal(); location.hash = "#/printers/new"; return; }
  let pid = printerId ?? printers[0].id;
  const choices = spool ? null : spools.filter((s) => s.state !== "loaded" && s.state !== "empty")
    .sort((a, b) => (hint ? (a.material.toUpperCase() === (hint.material || "").toUpperCase() ? 0 : 1) - (b.material.toUpperCase() === (hint.material || "").toUpperCase() ? 0 : 1) : 0));
  if (!spool && !choices.length) {
    openModal(`<h2>${t("No spools in stock")}</h2><p>${t("First add the spool you're putting in the printer.")}</p>
      <div class="btn-row"><button class="btn" data-close>${t("Cancel")}</button><button class="btn primary" id="add">${t("Add spool")}</button></div>`);
    $("#modal [data-close]").onclick = closeModal;
    $("#modal #add").onclick = () => spoolForm(null, hint || {});
    return;
  }
  const pk = () => printers.find((p) => p.id === pid);
  const freeSlot = (p) => {
    const used = new Set(p.spools.map((s) => s.slot));
    return slotOptions(p.kind).map(([v]) => v).find((v) => !used.has(v) && v !== 254) ?? 0;
  };
  const m = openModal(`<h2>${spool ? t("Put {name} in a printer", { name: spoolName(spool) }) : t("Which spool are you loading?")}</h2>
    <form class="form" id="lf">
      ${choices ? `<div class="field"><label for="sp">${t("Spool")}</label><select id="sp">${choices.map((s) =>
        `<option value="${s.id}">#${s.id} ${esc(spoolName(s))}${s.brand ? ` (${esc(s.brand)})` : ""} · ${fmtG(s.remaining_g)} · ${STATE_LABEL[s.state].toLowerCase()}</option>`).join("")}</select></div>` : ""}
      <div class="two"><div class="field"><label for="pr">${t("Printer")}</label><select id="pr">${printers.map((p) => `<option value="${p.id}" ${p.id === pid ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
      <div class="field"><label for="sl">${t("Slot")}</label><select id="sl"></select></div></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary">${t("Load")}</button></div></form>`);
  const fillSlots = (want) => {
    const p = pk();
    const taken = Object.fromEntries(p.spools.map((s) => [s.slot, s]));
    const v = want ?? freeSlot(p);
    m.querySelector("#sl").innerHTML = slotOptions(p.kind).map(([val, l]) =>
      `<option value="${val}" ${val === v ? "selected" : ""}>${l}${taken[val] ? ` (${t("replaces")} ${esc(spoolName(taken[val]))})` : ""}</option>`).join("");
  };
  fillSlots(slot);
  m.querySelector("#pr").onchange = (e) => { pid = +e.target.value; fillSlots(null); };
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#lf").onsubmit = async (e) => {
    e.preventDefault();
    const sid = spool ? spool.id : +m.querySelector("#sp").value;
    const r = await act(() => api(`/api/filament/spools/${sid}/load`, { method: "POST", body: { printer_id: pid, slot: +m.querySelector("#sl").value } }), t("The spool is now in {name}", { name: pk().name }));
    if (r) { closeModal(); load(); }
  };
}

function unloadForm(s) {
  const m = openModal(`<h2>${t("Take {name} out", { name: spoolName(s) })}</h2><form class="form" id="uf">
    ${usePlaces() ? `<div class="field"><label for="loc">${t("Where are you putting it?")} <span class="hint">(${t("optional")})</span></label><input id="loc" value="${esc(s.location)}" maxlength="130" placeholder="${t("Pick or type a place")}"></div>` : ""}
    <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary">${t("Take out")}</button></div></form>`);
  if (m.querySelector("#loc")) placeCombo(m.querySelector("#loc"));
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#uf").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api(`/api/filament/spools/${s.id}/unload`, { method: "POST", body: m.querySelector("#loc") ? { location: m.querySelector("#loc").value.trim() } : {} }), t("The spool was taken out"));
    if (r) { closeModal(); load(); }
  };
}

function dryForm(s) {
  const m = openModal(`<h2>${t("Dry {name}", { name: spoolName(s) })}</h2>
    <p>${t("Recommended for {m}: {temp}°C for {h} hours. You'll be told when the time is up.", { m: s.material, temp: s.dry_temp_default, h: s.dry_hours_default })}</p>
    <form class="form" id="df"><div class="two">
      <div class="field"><label for="temp">${t("Temperature (°C)")}</label><input id="temp" type="number" min="30" max="120" value="${s.dry_temp_default}"></div>
      <div class="field"><label for="hours">${t("Hours")}</label><input id="hours" type="number" step="0.5" min="0.5" max="72" value="${s.dry_hours_default}"></div></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary">${t("Start drying")}</button></div></form>`);
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#df").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api(`/api/filament/spools/${s.id}/dry`, { method: "POST", body: { temp: +m.querySelector("#temp").value, hours: +m.querySelector("#hours").value } }), t("Drying started"));
    if (r) { closeModal(); load(); }
  };
}

function weighForm(s) {
  const m = openModal(`<h2>${t("Weigh the spool")}</h2>
    <p>${t("Put the spool on a kitchen scale and type what it weighs. Spoolmill subtracts the empty spool ({e} g).", { e: Math.round(s.empty_spool_g) })}</p>
    <form class="form" id="wf"><div class="field"><label for="gross">${t("Weight with spool (grams)")}</label><input id="gross" type="number" min="0" step="1" required style="max-width:180px"></div>
      <div class="hint" id="calc"></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary">${t("Save")}</button></div></form>`);
  const g = m.querySelector("#gross");
  g.oninput = () => m.querySelector("#calc").textContent = g.value ? `= ${fmtG(Math.max(0, g.value - s.empty_spool_g))} ${t("filament left")}` : "";
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#wf").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api(`/api/filament/spools/${s.id}/weigh`, { method: "POST", body: { gross_g: +g.value } }), t("Weight saved"));
    if (r) { closeModal(); load(); }
  };
}

// ---------------------------------------------------------------- add / edit
function spoolForm(spool = null, preset = {}) {
  const v = { material: "PLA", color_name: "", color_hex: "#888888", brand: "", net_weight_g: 1000, empty_spool_g: 250, price: 0,
    state: "sealed", location: "", note: "", diameter: 1.75, lot_nr: "", color_hexes: [], extra: {}, filament_id: null, ...preset, ...(spool || {}) };
  const isEdit = !!spool;
  let linked = v.filament_id || null;  // the filament type this spool is; dropped when brand/material/colour are changed by hand
  const more = (v.color_hexes || []).slice(1);
  const m = openModal(`<h2>${isEdit ? t("Edit spool #{id}", { id: spool.id }) : t("Add spools")}</h2>
    <form class="form" id="sf">
      ${isEdit ? "" : `<div class="field"><label for="find">${t("Find your filament")}</label>${filamentFinder()}</div>`}
      <div class="field"><label>${t("Material")}</label><div class="picks" id="mats">${MATERIALS.map((x) => `<button type="button" data-v="${x}" aria-pressed="${x === v.material}">${x}</button>`).join("")}</div>
        <input id="material" value="${esc(v.material)}" maxlength="30" required placeholder="${t("or type your own, e.g. PLA Matte")}"></div>
      <div class="field"><label>${t("Colour")}</label><div class="swatches" id="cols">${COLORS.map(([n, h]) => `<button type="button" title="${n}" aria-label="${n}" data-n="${n}" data-h="${h}" style="background:${h}" aria-pressed="${n === v.color_name}"></button>`).join("")}</div>
        <div class="f-colrow"><input id="color_name" value="${esc(v.color_name)}" maxlength="40" placeholder="${t("Colour name, e.g. Jade White")}"><input id="color_hex" type="color" value="${esc(v.color_hex)}" title="${t("Pick the exact colour")}" aria-label="${t("Pick the exact colour")}">
          <span id="more-cols">${more.map((h) => `<input type="color" class="xcol" value="${esc(h)}" aria-label="${t("Colour")}">`).join("")}</span>
          <button type="button" class="btn ghost sm" id="add-col" title="${t("Several colours on one spool")}">+</button></div></div>
      <div class="two">
        <div class="field"><label for="brand">${t("Brand")} <span class="hint">(${t("optional")})</span></label><input id="brand" value="${esc(v.brand)}" maxlength="60" placeholder="${t("Pick or type a brand")}"></div>
        <div class="field"><label for="price">${t("Price per spool")} (${esc(cur())})</label><input id="price" type="number" min="0" step="0.01" value="${v.price || ""}" placeholder="0">
          <span class="hint" id="perkg"></span></div>
      </div>
      <div class="field"><label>${t("Filament on the spool (net)")}</label><div class="picks" id="wts">${WEIGHTS.map((w) => `<button type="button" data-v="${w}" aria-pressed="${w === v.net_weight_g}">${fmtG(w)}</button>`).join("")}
        <input id="net" type="number" min="1" value="${v.net_weight_g}" style="width:110px;padding:.35rem .6rem;border:1px solid var(--line);border-radius:9px;background:var(--bg)"> <span class="hint" style="align-self:center">g</span></div></div>
      ${isEdit ? `<div class="field"><label for="remaining">${t("Left (grams)")}</label><input id="remaining" type="number" min="0" value="${Math.round(v.remaining_g)}" style="max-width:180px"></div>` :
      `<div class="two"><div class="field"><label>${t("State")}</label><div class="picks" id="sts">${["sealed", "opened", "dried"].map((x) => `<button type="button" data-v="${x}" aria-pressed="${x === v.state}">${STATE_LABEL[x]}</button>`).join("")}</div></div>
        <div class="field"><label for="count">${t("Number of spools")}</label><input id="count" type="number" min="1" max="100" value="1" style="max-width:110px"></div></div>`}
      ${usePlaces() ? `<div class="field"><label for="location">${t("Placement")} <span class="hint">(${t("optional")})</span></label><input id="location" value="${esc(v.location)}" maxlength="130" placeholder="${t("Pick or type a place")}"></div>` : ""}
      <details class="more"><summary>${t("More settings")}</summary><div class="form" style="margin-top:.6rem">
        <div class="two"><div class="field"><label for="empty">${t("Empty spool weighs (g)")}</label><input id="empty" type="number" min="0" value="${v.empty_spool_g}"><span class="hint">${t("Used when you weigh the spool. Plastic spools usually weigh 200-260 g, cardboard 140-180 g.")}</span></div>
        <div class="field"><label for="dia">${t("Diameter (mm)")}</label><select id="dia"><option ${v.diameter == 1.75 ? "selected" : ""}>1.75</option><option ${v.diameter == 2.85 ? "selected" : ""}>2.85</option></select></div></div>
        <div class="field"><label for="lot">${t("Lot number")}</label><input id="lot" value="${esc(v.lot_nr || "")}" maxlength="60" style="max-width:240px"></div>
        ${extraInputs(cat.fields, "spool", v.extra)}
        <div class="field"><label for="note">${t("Note")}</label><textarea id="note" maxlength="500">${esc(v.note)}</textarea></div></div></details>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary">${isEdit ? t("Save") : t("Add")}</button></div>
    </form>`, { wide: true });

  const press = (box, btn) => box.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
  const mats = m.querySelector("#mats"), mat = m.querySelector("#material");
  const cols = m.querySelector("#cols"), cn = m.querySelector("#color_name"), ch = m.querySelector("#color_hex");
  const wts = m.querySelector("#wts"), net = m.querySelector("#net");
  const price = m.querySelector("#price"), perkg = m.querySelector("#perkg"), brand = m.querySelector("#brand");
  const moreCols = m.querySelector("#more-cols");
  const unlink = () => { linked = null; };
  mats.querySelectorAll("button").forEach((b) => b.onclick = () => { mat.value = b.dataset.v; press(mats, b); unlink(); });
  mat.oninput = () => { press(mats, [...mats.querySelectorAll("button")].find((b) => b.dataset.v === mat.value.trim().toUpperCase())); unlink(); };
  cols.querySelectorAll("button").forEach((b) => b.onclick = () => { cn.value = b.dataset.n; ch.value = b.dataset.h; press(cols, b); unlink(); });
  cn.addEventListener("input", unlink);
  brand.addEventListener("input", unlink);
  m.querySelector("#add-col").onclick = () => {
    if (moreCols.children.length >= 3) return;
    moreCols.insertAdjacentHTML("beforeend", `<input type="color" class="xcol" value="#ffffff" aria-label="${t("Colour")}">`);
  };
  wts.querySelectorAll("button").forEach((b) => b.onclick = () => { net.value = b.dataset.v; press(wts, b); });
  net.oninput = () => press(wts, [...wts.querySelectorAll("button")].find((b) => b.dataset.v === net.value));
  // price per spool: filled in from the last spool of the same material (and brand), else from the default price per kg,
  // until you type your own. The hint shows what that is per kg, so spools of different sizes compare.
  let priceTyped = isEdit || !!v.price;
  const guessPrice = () => {
    const mt = mat.value.trim().toUpperCase(), br = brand.value.trim().toLowerCase();
    const same = [...spools].reverse().filter((x) => x.price > 0 && x.material.toUpperCase() === mt);
    const hit = same.find((x) => br && x.brand.toLowerCase() === br) || same[0];
    const kg = (+net.value || 1000) / 1000;
    if (hit) return Math.round(hit.price / ((hit.net_weight_g || 1000) / 1000) * kg * 100) / 100;
    const d = data?.settings?.default_price_per_kg;
    return d ? Math.round(d * kg * 100) / 100 : 0;
  };
  const showPerKg = () => {
    const p = +price.value, kg = (+net.value || 1000) / 1000;
    perkg.textContent = p ? `= ${fmtMoney(p / kg, cur())}/kg` : t("Used for the price of each print.");
  };
  const refreshPrice = () => { if (!priceTyped) { const g = guessPrice(); price.value = g || ""; } showPerKg(); };
  price.oninput = () => { priceTyped = price.value !== ""; showPerKg(); };
  [mat, brand, net].forEach((x) => x.addEventListener("input", refreshPrice));
  mats.querySelectorAll("button").forEach((b) => b.addEventListener("click", refreshPrice));
  wts.querySelectorAll("button").forEach((b) => b.addEventListener("click", refreshPrice));
  refreshPrice();
  // picking a filament from the finder fills in the form
  const finder = m.querySelector(".f-finder");
  if (finder) bindFinder(finder);
  if (m.querySelector("#location")) placeCombo(m.querySelector("#location"));
  // brand: a list of the brands you use and every maker in the community database; picking one fills in
  // what that maker usually sells (your own last spool of it first), unless you already picked a filament above
  combo(brand, { items: brandItems, empty: t("Nothing found. Type the brand."), newText: (q) => t("New brand: {name}", { name: q }),
    onPick: async (name, item) => {
      if (!item || isEdit || linked) return;
      const info = await api(`/api/filament/makers/info?name=${encodeURIComponent(name)}`).catch(() => null);
      if (!info || brand.value.trim() !== name) return;
      const last = info.last || {};
      const makes = info.materials || [];
      const curMat = mat.value.trim().toUpperCase();
      const material = last.material || (makes.some((x) => x.toUpperCase() === curMat) ? null : makes[0]);
      if (material) { mat.value = material; press(mats, [...mats.querySelectorAll("button")].find((b) => b.dataset.v === material.toUpperCase())); }
      const g = last.net_weight_g || info.net_weight_g;
      if (g) { net.value = Math.round(g); press(wts, [...wts.querySelectorAll("button")].find((b) => b.dataset.v === String(net.value))); }
      const empty = last.empty_spool_g ?? info.empty_spool_g;
      if (empty != null) m.querySelector("#empty").value = Math.round(empty);
      const dia = last.diameter || info.diameter;
      if (dia) m.querySelector("#dia").value = dia == 2.85 ? "2.85" : "1.75";
      refreshPrice();
    } });
  if (finder) finder.addEventListener("pick", (e) => {
    const p = e.detail;
    linked = p.id;
    mat.value = p.material; press(mats, [...mats.querySelectorAll("button")].find((b) => b.dataset.v === p.material.toUpperCase()));
    cn.value = p.color_name || p.name || ""; ch.value = p.color_hex || "#888888"; press(cols, null);
    const hx = (p.color_hexes || "").split(",").filter(Boolean);
    moreCols.innerHTML = hx.slice(1).map((h) => `<input type="color" class="xcol" value="${esc(h)}" aria-label="${t("Colour")}">`).join("");
    brand.value = p.vendor || "";
    net.value = p.net_weight_g || 1000; press(wts, [...wts.querySelectorAll("button")].find((b) => b.dataset.v === String(net.value)));
    if (p.empty_spool_g != null) m.querySelector("#empty").value = p.empty_spool_g;
    else if (p.vendor_empty_g != null) m.querySelector("#empty").value = p.vendor_empty_g;
    m.querySelector("#dia").value = p.diameter == 2.85 ? "2.85" : "1.75";
    if (p.price) { price.value = p.price; priceTyped = true; } else if (!priceTyped) refreshPrice();
    showPerKg();
  });
  let state = v.state;
  const sts = m.querySelector("#sts");
  if (sts) sts.querySelectorAll("button").forEach((b) => b.onclick = () => { state = b.dataset.v; press(sts, b); });
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#sf").onsubmit = async (e) => {
    e.preventDefault();
    const hexes = [ch.value, ...[...moreCols.querySelectorAll(".xcol")].map((x) => x.value)];
    const body = {
      material: mat.value.trim(), color_name: cn.value.trim(), color_hex: ch.value, brand: brand.value.trim(),
      price: +price.value || 0, net_weight_g: +net.value || 1000, empty_spool_g: +m.querySelector("#empty").value || 0,
      diameter: +m.querySelector("#dia").value, location: m.querySelector("#location")?.value.trim(), note: m.querySelector("#note").value,
      lot_nr: m.querySelector("#lot").value.trim(), color_hexes: hexes.length > 1 ? hexes : [], extra: readExtra(m),
    };
    if (linked) body.filament_id = linked;
    let r;
    if (isEdit) {
      body.remaining_g = +m.querySelector("#remaining").value;
      r = await act(() => api(`/api/filament/spools/${spool.id}`, { method: "PATCH", body }), t("Saved"));
    } else {
      body.state = state;
      body.count = Math.max(1, +m.querySelector("#count").value || 1);
      r = await act(() => api("/api/filament/spools", { method: "POST", body }), body.count > 1 ? t("{n} spools added", { n: body.count }) : t("Spool added"));
    }
    if (r) { closeModal(); await load(); }
  };
}

// Brands for the add-spool form: yours first (with how many spools), then every maker in the community database.
async function brandItems() {
  const r = await api("/api/filament/makers").catch(() => null);
  const list = r?.makers || [...new Set([...cat.vendors.map((x) => x.name), ...spools.map((s) => s.brand)].filter(Boolean))]
    .map((name) => ({ name, own: true, spools: 0 }));
  return list.map((x) => ({ value: x.name, group: x.own ? t("Your brands") : t("All brands"),
    hint: x.spools ? t("{n} in stock", { n: x.spools }) : "" }));
}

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
  if (f.reason === "runs_out") return t("runs out during the print ({left} left, {need} needed)", { left: fmtG(s.remaining_g), need: fmtG(f.needed_g) });
  if (f.reason === "empty") return t("the spool is empty");
  return t("only {left} left", { left: fmtG(s.remaining_g) });
}
const cap = (x) => x ? x[0].toUpperCase() + x.slice(1) : x;
function fetchWhere(f) {
  const r = f.replacement;
  if (!r) return t("none in stock, buy a new one");
  return (r.location ? t("take #{id} from {loc}", { id: r.id, loc: r.location }) : t("take spool #{id}", { id: r.id })) + (r.state === "sealed" ? ` (${t("new")})` : "");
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
          <a class="btn sm ghost" href="#/filament">${t("Open filament")}${icon("chevron")}</a></div>
        <div class="panel todo">
        ${fetch.map((f) => `<div class="todo-item st-${f.reason === "low" ? "paused" : "failed"}"><span class="ti">${sw(f.spool)}</span>
          <div class="txt" data-fp="${f.printer_id}"><strong>${t("Fetch {what} for {printer}", { what: spoolName(f.spool), printer: f.printer_name })}${f.slot_label ? ` · ${esc(f.slot_label)}` : ""}</strong>
          <span>${esc(fetchWhy(f))} · ${esc(fetchWhere(f))}</span></div>
          ${f.replacement ? `<button class="btn" data-swap="${f.replacement.id}:${f.printer_id}:${f.slot}">${icon("check")}${t("Changed")}</button>` : `<a class="btn" href="#/filament">${t("See stock")}</a>`}</div>`).join("")}
        ${drying.map((s) => `<div class="todo-item st-${s.drying_left_s ? "printing" : "success"}"><span class="ti">${sw(s)}</span>
          <div class="txt" data-fs="${s.id}"><strong>${t("{what} is drying", { what: spoolName(s) })}</strong>
          <span>${s.drying_left_s ? t("done {when}", { when: fmtWhen(s.drying_left_s) }) : t("done now, take it out")} · ${s.dry_temp}°C${s.location ? ` · ${esc(s.location)}` : ""}</span></div>
          ${s.drying_left_s ? "" : `<button class="btn" data-dried="${s.id}">${icon("check")}${t("Dried")}</button>`}</div>`).join("")}
        ${needDry.length ? `<div class="todo-item st-paused"><span class="ti">${icon("thermo")}</span>
          <div class="txt"><strong>${needDry.length === 1 ? t("1 spool should be dried") : t("{n} spools should be dried", { n: needDry.length })}</strong>
          <span>${esc(needDry.slice(0, 4).map(spoolName).join(", "))}${needDry.length > 4 ? " …" : ""}</span></div>
          <a class="btn" href="#/filament">${t("See them")}</a></div>` : ""}</div>`;
      el.querySelectorAll("[data-swap]").forEach((b) => b.onclick = async () => {
        const [rep, pid, slot] = b.dataset.swap.split(":").map(Number);
        b.disabled = true;
        await act(() => api(`/api/filament/spools/${rep}/load`, { method: "POST", body: { printer_id: pid, slot } }), t("The spool was changed"));
        refreshShared();
      });
      el.querySelectorAll("[data-dried]").forEach((b) => b.onclick = async () => {
        await act(() => api(`/api/filament/spools/${b.dataset.dried}/dry-done`, { method: "POST" }), t("Marked as dried"));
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
    return `<div class="dsec"><h3>${t("Filament")}</h3>
      ${warn.map((f) => `<div class="alert ${f.reason === "low" ? "warn" : ""}" style="margin-bottom:.7rem">${icon("alert")}<span>${esc(spoolName(f.spool))}: ${esc(fetchWhy(f))}. ${esc(cap(fetchWhere(f)))}.</span></div>`).join("")}
      ${info.spools.length ? info.spools.map((s) => `<div class="row" style="gap:.7rem;margin-bottom:.6rem">${sw(s)}
          <div style="flex:1;min-width:0"><div class="row" style="justify-content:space-between"><strong>${esc(spoolName(s))}</strong><span class="num">${fmtG(s.remaining_g)}</span></div>
          <div class="faint" style="font-size:.84rem">${esc([s.slot_label, s.brand, `#${s.id}`].filter(Boolean).join(" · "))}</div>
          <div class="bar st-${s.low ? "paused" : "success"}" style="margin-top:.3rem"><i style="width:${Math.min(100, s.percent || 0)}%"></i></div></div></div>`).join("")
        : ""}
      <div class="dsec-row">${info.spools.length ? "" : `<span class="muted" title="${esc(t("Tell Spoolmill which spool is loaded, so usage is taken off automatically and you're told before it runs out."))}">${t("No spool set")}</span>`}
        <a class="btn sm ${info.spools.length ? "ghost" : ""}" href="#/filament/printers">${icon("spool")}${info.spools.length ? t("Change spool") : t("Load spool")}</a></div></div>`;
  },
});
// keep the drawer fresh: when the filament cache changes, the printer drawer redraws on the next printer update anyway;
// a listener makes sure the first fetch shows up without waiting for one.
shared.listeners.add(() => { const d = document.querySelector("#drawer.open"); if (d) import("../store.js").then((m) => m.notify()); });
