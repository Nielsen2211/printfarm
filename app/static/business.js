// Business module: products, production runs, stock, orders, packing and shipping.
// Optional: when it is switched off the sidebar shows only a small "turn on" link.
import { t } from "./i18n.js";
import { $, esc, api, toast, act, confirmModal } from "./ui.js";

const B = { settings: null, path: "", queue: null, library: undefined };

const PAGES = [
  ["", "Overblik"],
  ["products", "Produkter"],
  ["runs", "Produktion"],
  ["stock", "Lager"],
  ["orders", "Ordrer"],
  ["shipping", "Forsendelse"],
];

// ---------------------------------------------------------------- formatting
const cur = () => B.settings?.currency || "kr";
const num = (v, d = 0) => Number(v || 0).toLocaleString("da-DK", { minimumFractionDigits: 0, maximumFractionDigits: d });
const money = (v) => `${Number(v || 0).toLocaleString("da-DK", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${esc(cur())}`;
const fmtDate = (ts) => ts ? new Date(ts * 1000).toLocaleDateString("da-DK", { day: "numeric", month: "short" }) : "";
const fmtDateTime = (ts) => ts ? new Date(ts * 1000).toLocaleString("da-DK", { dateStyle: "short", timeStyle: "short" }) : "";
const fmtDay = (s) => s ? new Date(s + "T12:00").toLocaleDateString("da-DK", { weekday: "short", day: "numeric", month: "short" }) : "";
const today = () => new Date().toISOString().slice(0, 10);
function fmtEta(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), now = new Date();
  const days = Math.round((new Date(d.toDateString()) - new Date(now.toDateString())) / 86400000);
  const clock = d.toLocaleTimeString("da-DK", { hour: "2-digit", minute: "2-digit" });
  if (days === 0) return `${t("i dag")} ${clock}`;
  if (days === 1) return `${t("i morgen")} ${clock}`;
  if (days < 7) return d.toLocaleDateString("da-DK", { weekday: "long" }) + ` ${clock}`;
  return d.toLocaleDateString("da-DK", { day: "numeric", month: "short" });
}
const plural = (n, one, many) => `${num(n)} ${n === 1 ? t(one) : t(many)}`;

const ORDER_STATE = {
  waiting: ["paused", "Mangler varer"],
  ready: ["printing", "Klar til pakning"],
  packed: ["clear_plate", "Pakket"],
  shipped: ["offline", "Sendt"],
  cancelled: ["offline", "Annulleret"],
};
const RUN_STATE = {
  planned: ["offline", "Planlagt"],
  active: ["printing", "I gang"],
  paused: ["paused", "På pause"],
  done: ["clear_plate", "Færdig"],
  cancelled: ["offline", "Annulleret"],
};
const pill = ([cls, label]) => `<span class="status-pill s-${cls}"><span class="dot"></span>${t(label)}</span>`;

// ---------------------------------------------------------------- setup
function ensureCss() {
  if (document.querySelector("link[data-biz]")) return;
  const l = document.createElement("link");
  l.rel = "stylesheet"; l.href = "/static/business.css"; l.dataset.biz = "1";
  document.head.append(l);
}

export async function initBusiness() {
  ensureCss();
  B.settings = await api("/api/business/settings").catch(() => null);
  drawNav();
  window.addEventListener("pf-message", (e) => {
    if (e.detail?.type === "business.update") scheduleRefresh();
  });
}

function drawNav() {
  document.querySelectorAll(".biz-nav").forEach((el) => el.remove());
  const foot = $(".sidebar-foot");
  if (!foot) return;
  const nav = document.createElement("div");
  nav.className = "biz-nav";
  if (B.settings?.enabled) {
    nav.innerHTML = `<div class="nav-label">${t("Forretning")}</div>` + PAGES.map(([p, label]) =>
      `<a href="#/business${p ? "/" + p : ""}" data-route="biz-${p || "home"}" data-biz="${p}">${t(label)}</a>`).join("");
  } else {
    nav.innerHTML = `<a href="#/business" class="biz-off" data-route="biz-home" data-biz="">+ ${t("Forretning")}</a>`;
  }
  foot.before(nav);
  markNav();
}

function markNav() {
  const inBiz = location.hash.replace(/^#\/?/, "").startsWith("business");
  const sub = B.path.split("/")[0];
  document.querySelectorAll(".biz-nav a").forEach((a) => a.classList.toggle("active", inBiz && a.dataset.biz === sub));
}

// Refresh the open page when data changes elsewhere, unless the user is typing or a dialog is open.
let refreshTimer;
function scheduleRefresh() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    if (!location.hash.replace(/^#\/?/, "").startsWith("business")) return;
    if (!$("#modal").hidden) return;
    const a = document.activeElement;
    if (a && $("#main").contains(a) && ["INPUT", "SELECT", "TEXTAREA"].includes(a.tagName)) return;
    renderBusiness(B.path, true);
  }, 400);
}

// ---------------------------------------------------------------- router
export async function renderBusiness(path = "", quiet = false) {
  ensureCss();
  B.path = path;
  if (!B.settings) B.settings = await api("/api/business/settings").catch(() => null);
  markNav();
  const main = $("#main");
  document.body.classList.toggle("biz-print", path.startsWith("print/"));
  if (!B.settings?.enabled && !path.startsWith("print/")) return renderIntro(main);
  if (!quiet && !path.startsWith("print/")) main.innerHTML = `<div class="panel empty"><p>${t("Henter…")}</p></div>`;
  const [page, id, extra] = path.split("/");
  try {
    if (page === "products") await (id ? renderProductPage(main, +id) : renderProducts(main));
    else if (page === "runs") await renderRuns(main);
    else if (page === "stock") await renderStock(main);
    else if (page === "orders") await (id === "new" ? orderForm(null) : id ? renderOrder(main, +id) : renderOrders(main));
    else if (page === "shipping") await renderShipping(main);
    else if (page === "print") await renderPrint(main, id, +extra);
    else await renderOverview(main);
  } catch (e) {
    main.innerHTML = `<div class="panel empty"><p>${esc(e.message)}</p></div>`;
  }
}

async function loadQueueInfo() {
  if (B.library === undefined) {
    B.library = await api("/api/library/files").catch(() => null);
  }
  return B.library;
}

// ---------------------------------------------------------------- intro (module switched off)
function renderIntro(main) {
  main.innerHTML = `<div class="biz-intro panel">
    <div class="biz-intro-text">
      <h1>${t("Sælger du dine print?")}</h1>
      <p>${t("Forretningsmodulet holder styr på det, der sker efter printeren: produkter, produktionsserier, lager af færdige varer, ordrer, pakning og forsendelse.")}</p>
      <ul class="biz-checks">
        <li>${t("Produktionsserier tæller selv op, når et print bliver færdigt")}</li>
        <li>${t("Lageret viser, hvad der er solgt, og hvad der mangler")}</li>
        <li>${t("Kasseberegning: hvilke kasser hver ordre skal i")}</li>
        <li>${t("Adresselabels og pakkesedler klar til print")}</li>
      </ul>
      <div class="btn-row"><button class="btn primary" id="biz-on">${t("Slå forretningsmodulet til")}</button></div>
      <p class="hint">${t("Du kan slå det fra igen når som helst. Printere, kø og historik påvirkes ikke.")}</p>
    </div></div>`;
  $("#biz-on").onclick = async () => {
    const s = await act(() => api("/api/business/settings", { method: "PUT", body: { enabled: true } }), t("Forretningsmodulet er slået til"));
    if (s) { B.settings = s; drawNav(); renderBusiness(""); }
  };
}

// ---------------------------------------------------------------- modal form helper
// Shows a form in the shared modal. onSubmit(values, form) returns truthy to close.
function formModal(title, body, onSubmit, { wide = false, okLabel = t("Gem"), extraButtons = "" } = {}) {
  const m = $("#modal");
  m.innerHTML = `<form class="modal ${wide ? "biz-wide" : ""}" role="dialog" aria-modal="true" novalidate>
    <div class="biz-modal-head"><h2>${esc(title)}</h2><button type="button" class="close" data-x aria-label="${t("Luk")}">×</button></div>
    <div class="form">${body}</div>
    <div class="btn-row">${extraButtons}<span class="spacer"></span><button type="button" class="btn" data-x>${t("Annuller")}</button>
      <button class="btn primary" type="submit">${esc(okLabel)}</button></div></form>`;
  m.hidden = false;
  const form = m.querySelector("form");
  const close = () => { m.hidden = true; m.innerHTML = ""; };
  m.querySelectorAll("[data-x]").forEach((b) => b.onclick = close);
  m.onmousedown = (e) => { if (e.target === m) close(); };
  const keyClose = (e) => { if (e.key === "Escape" && !m.hidden) { close(); document.removeEventListener("keydown", keyClose); } };
  document.addEventListener("keydown", keyClose);
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (!form.reportValidity()) return;
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      if (await onSubmit(values(form), form)) close();
    } finally { btn.disabled = false; }
  };
  setTimeout(() => form.querySelector("input:not([type=hidden]),select,textarea")?.focus(), 30);
  return { form, close };
}

function values(form) {
  const out = {};
  form.querySelectorAll("[name]").forEach((el) => {
    if (el.type === "checkbox") out[el.name] = el.checked;
    else if (el.type === "number") out[el.name] = el.value === "" ? null : Number(el.value);
    else out[el.name] = el.value.trim();
  });
  return out;
}

const field = (name, label, { type = "text", value = "", hint = "", attrs = "", unit = "" } = {}) =>
  `<div class="field"><label for="f-${name}">${label}</label>
    <div class="${unit ? "biz-unit" : ""}"><input id="f-${name}" name="${name}" type="${type}" value="${esc(value ?? "")}" ${attrs}>${unit ? `<span>${unit}</span>` : ""}</div>
    ${hint ? `<span class="hint">${hint}</span>` : ""}</div>`;

// ---------------------------------------------------------------- overview
async function renderOverview(main) {
  const [ov, products, boxes] = await Promise.all([api("/api/business/overview"), api("/api/business/products"), api("/api/business/boxes")]);
  const s = B.settings;
  const steps = [
    [products.length > 0, t("Opret dit første produkt"), "#/business/products", t("Fx en krog eller en figur, med hvor mange der er på en plade.")],
    [boxes.length > 0, t("Tilføj de kasser du sender i"), "#/business/shipping", t("Så kan PrintFarm regne ud, hvilke kasser en ordre skal i.")],
    [!!s.sender?.name, t("Skriv din afsenderadresse"), "#settings", t("Den kommer på adresselabels.")],
    [ov.runs.length > 0 || ov.stock_units > 0, t("Start en produktionsserie eller tæl dit lager op"), "#/business/runs", t("Fx 500 stk. Den tæller selv op, når printene bliver færdige.")],
  ];
  const done = steps.filter((x) => x[0]).length;
  main.innerHTML = `<div class="page-head"><h1>${t("Forretning")}</h1><span class="spacer"></span>
      <button class="btn" id="biz-settings">${t("Indstillinger")}</button>
      <a class="btn" href="#/business/orders/new">+ ${t("Ny ordre")}</a>
      <button class="btn primary" id="new-run">+ ${t("Ny produktionsserie")}</button></div>
    ${done < steps.length ? `<section class="panel biz-start"><div class="biz-start-head"><h2>${t("Kom i gang")}</h2>
      <span class="hint">${t("{n} af {m} trin", { n: done, m: steps.length })}</span></div>
      <div class="bar"><i style="width:${100 * done / steps.length}%"></i></div>
      <ol>${steps.map(([ok, label, href, hint]) => `<li class="${ok ? "ok" : ""}"><span class="check">${ok ? "✓" : ""}</span>
        <div><a href="${href}" ${href === "#settings" ? 'data-settings="1"' : ""}>${label}</a><div class="hint">${hint}</div></div></li>`).join("")}</ol></section>` : ""}
    <section class="biz-stats">
      ${statCard(t("I produktion"), ov.runs.length, ov.runs.length ? t("{n} stk. mangler", { n: num(ov.runs.reduce((a, r) => a + r.remaining, 0)) }) : t("ingen serier i gang"), "#/business/runs", "printing")}
      ${statCard(t("Klar til pakning"), ov.to_pack.length, ov.waiting.length ? t("{n} venter på varer", { n: ov.waiting.length }) : t("ordrer"), "#/business/shipping", "clear_plate")}
      ${statCard(t("Klar til afsendelse"), ov.to_ship.length, t("pakkede ordrer"), "#/business/shipping", "ready")}
      ${statCard(t("Lavt lager"), ov.low_stock.length, ov.low_stock.length ? ov.low_stock.slice(0, 2).map((p) => esc(p.name)).join(", ") : t("alt er på lager"), "#/business/stock", ov.low_stock.length ? "paused" : "ready")}
    </section>
    <div class="biz-cols">
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Produktionsserier")}</h2><a href="#/business/runs">${t("Se alle")}</a></div>
        ${ov.runs.length ? ov.runs.slice(0, 6).map(runRow).join("") : `<p class="hint biz-pad">${t("Ingen serier i gang. En produktionsserie er fx \"500 stk. krog\", og den tæller op, efterhånden som pladerne bliver færdige.")}</p>`}
      </section>
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Ordrer der venter")}</h2><a href="#/business/orders">${t("Se alle")}</a></div>
        ${[...ov.late_orders.filter((o) => o.state !== "packed"), ...ov.to_pack, ...ov.waiting].filter((o, i, a) => a.findIndex((x) => x.id === o.id) === i).slice(0, 8).map(orderRow).join("")
          || `<p class="hint biz-pad">${t("Ingen åbne ordrer.")}</p>`}
      </section>
    </div>
    <section class="biz-stats small">
      ${miniStat(t("Produceret de sidste 7 dage"), plural(ov.produced_week, "stk.", "stk."))}
      ${miniStat(t("Sendt de sidste 7 dage"), plural(ov.shipped_week, "ordre", "ordrer"))}
      ${miniStat(t("På lager"), plural(ov.stock_units, "stk.", "stk."), t("salgsværdi {v}", { v: money(ov.stock_value) }))}
      ${miniStat(t("Kvalitet"), `${num(ov.scrap_pct, 1)} %`, t("kasseret · {f} % fejlede plader", { f: num(ov.fail_pct, 1) }))}
    </section>`;
  $("#new-run").onclick = () => runForm();
  $("#biz-settings").onclick = settingsForm;
  main.querySelectorAll("[data-settings]").forEach((a) => a.onclick = (e) => { e.preventDefault(); settingsForm(); });
  bindRunRows(main);
}

const statCard = (label, value, sub, href, cls) => `<a class="card stat biz-stat s-${cls}" href="${href}">
  <span class="label"><span class="dot" style="background:var(--c)"></span>${label}</span><span class="value">${num(value)}</span><span class="sub">${sub}</span></a>`;
const miniStat = (label, value, sub = "") => `<div class="card biz-mini"><span class="label">${label}</span><strong>${value}</strong>${sub ? `<span class="hint">${sub}</span>` : ""}</div>`;

function runRow(r) {
  return `<div class="biz-run" data-run="${r.id}">
    <div class="biz-run-top"><strong>${esc(r.product_name)}</strong>${r.status !== "active" ? pill(RUN_STATE[r.status]) : ""}
      <span class="spacer"></span><span class="biz-count"><b>${num(r.good)}</b> / ${num(r.target)}</span></div>
    <div class="bar s-${r.late ? "paused" : "printing"}"><i style="width:${r.progress}%"></i></div>
    <div class="biz-run-meta hint">${plural(r.plates_left, "plade tilbage", "plader tilbage")}
      ${r.eta ? ` · ${t("færdig ca.")} ${fmtEta(r.eta)}` : ""}${r.due_date ? ` · ${t("deadline")} ${fmtDay(r.due_date)}` : ""}
      ${r.late ? ` · <span class="biz-warn">${t("når ikke deadline")}</span>` : ""}
      <button class="btn small biz-plate" data-plate="${r.id}" data-upp="${r.units_per_plate}" title="${t("Registrér en færdig plade ({n} stk.)", { n: r.units_per_plate })}">+ ${t("1 plade")}</button></div>
  </div>`;
}

function bindRunRows(el) {
  el.querySelectorAll("[data-plate]").forEach((b) => b.onclick = async (e) => {
    e.stopPropagation();
    const r = await act(() => api(`/api/business/runs/${b.dataset.plate}/register`, { method: "POST", body: { good: +b.dataset.upp, plates_ok: 1 } }));
    if (r) { toast(t("{n} stk. lagt på lager", { n: r.units_per_plate })); renderBusiness(B.path, true); }
  });
  el.querySelectorAll(".biz-run[data-run]").forEach((row) => row.onclick = () => runDetails(+row.dataset.run));
}

function orderRow(o) {
  const late = o.due_date && o.due_date < today() && ["waiting", "ready"].includes(o.state);
  return `<a class="biz-order" href="#/business/orders/${o.id}">
    <span class="biz-order-no">#${esc(o.number)}</span>
    <span class="biz-order-who">${esc(o.customer || o.company || t("Uden navn"))}<span class="hint">${plural(o.units, "vare", "varer")}${o.channel ? ` · ${esc(o.channel)}` : ""}</span></span>
    <span class="spacer"></span>${late ? `<span class="biz-warn">${t("forsinket")}</span>` : o.due_date ? `<span class="hint">${fmtDay(o.due_date)}</span>` : ""}
    ${pill(ORDER_STATE[o.state])}</a>`;
}

// ---------------------------------------------------------------- settings
function settingsForm() {
  const s = B.settings, snd = s.sender || {};
  formModal(t("Indstillinger for forretning"), `
    <h3 class="biz-sub">${t("Afsender (på labels)")}</h3>
    ${field("s_name", t("Navn / firma"), { value: snd.name, attrs: 'placeholder="Min Printfarm ApS"' })}
    ${field("s_address", t("Adresse"), { value: snd.address })}
    <div class="two">${field("s_zip", t("Postnr."), { value: snd.zip })}${field("s_city", t("By"), { value: snd.city })}</div>
    <div class="two">${field("s_phone", t("Telefon"), { value: snd.phone })}${field("s_email", t("E-mail"), { value: snd.email, type: "email" })}</div>
    <h3 class="biz-sub">${t("Ordrer og priser")}</h3>
    <div class="two">${field("order_prefix", t("Ordrenummer starter med"), { value: s.order_prefix, hint: t("Fx \"PF-\". Kan være tomt.") })}
      ${field("next_order_number", t("Næste ordrenummer"), { type: "number", value: s.next_order_number, attrs: 'min="1"' })}</div>
    <div class="two">${field("filament_price_per_kg", t("Filamentpris"), { type: "number", value: s.filament_price_per_kg, attrs: 'min="0" step="any"', unit: `${esc(cur())}/kg`, hint: t("Bruges til at regne kostpris ud, hvis et produkt ikke har sin egen.") })}
      ${field("currency", t("Valuta"), { value: s.currency, attrs: 'maxlength="8"' })}</div>
    <h3 class="biz-sub">${t("Modulet")}</h3>
    <label class="biz-check"><input type="checkbox" name="enabled" ${s.enabled ? "checked" : ""}> ${t("Forretningsmodulet er slået til")}</label>
    <span class="hint">${t("Slår du det fra, skjules menupunkterne. Dine data bliver liggende.")}</span>`,
  async (v) => {
    const body = {
      enabled: v.enabled, order_prefix: v.order_prefix, next_order_number: v.next_order_number || 1,
      filament_price_per_kg: v.filament_price_per_kg ?? 0, currency: v.currency || "kr",
      sender: { name: v.s_name, address: v.s_address, zip: v.s_zip, city: v.s_city, phone: v.s_phone, email: v.s_email },
    };
    const s2 = await act(() => api("/api/business/settings", { method: "PUT", body }), t("Gemt"));
    if (!s2) return false;
    B.settings = s2; drawNav(); renderBusiness(B.path, true);
    return true;
  }, { wide: true });
}

// ---------------------------------------------------------------- products
async function renderProducts(main) {
  const list = await api("/api/business/products?archived=true");
  const active = list.filter((p) => !p.archived), archived = list.filter((p) => p.archived);
  main.innerHTML = `<div class="page-head"><h1>${t("Produkter")}</h1><span class="spacer"></span>
    <button class="btn primary" id="new-prod">+ ${t("Nyt produkt")}</button></div>
    ${active.length ? `<div class="panel biz-table"><table><thead><tr><th>${t("Produkt")}</th><th class="r">${t("Pr. plade")}</th>
      <th class="r">${t("Tid pr. stk.")}</th><th class="r">${t("Pris")}</th><th class="r">${t("Dækningsbidrag")}</th><th class="r">${t("Tilgængelig")}</th></tr></thead><tbody>
      ${active.map((p) => `<tr data-id="${p.id}" class="click"><td><strong>${esc(p.name)}</strong> ${p.sku ? `<span class="tag">${esc(p.sku)}</span>` : ""}
        ${!p.has_size ? `<div class="hint">${t("Mangler mål til kasseberegning")}</div>` : ""}</td>
        <td class="r num">${num(p.units_per_plate)} ${t("stk.")}</td>
        <td class="r num">${p.minutes_per_unit ? `${num(p.minutes_per_unit, 1)} ${t("min")}` : "–"}</td>
        <td class="r num">${p.price ? money(p.price) : "–"}</td>
        <td class="r num">${p.margin_per_unit != null ? money(p.margin_per_unit) : "–"}</td>
        <td class="r num ${p.low ? "biz-warn" : ""}">${num(p.available)}${p.in_production ? ` <span class="hint">+${num(p.in_production)}</span>` : ""}</td></tr>`).join("")}
      </tbody></table></div>` : `<div class="panel empty"><h2>${t("Ingen produkter endnu")}</h2>
      <p>${t("Et produkt er det, du sælger. Fortæl hvor mange der er på en plade, så kan PrintFarm regne tid, pris og lager ud for dig.")}</p>
      <button class="btn primary" id="new-prod2">+ ${t("Opret dit første produkt")}</button></div>`}
    ${archived.length ? `<details class="biz-archived"><summary>${t("Arkiverede produkter")} (${archived.length})</summary>
      <div class="panel biz-table"><table><tbody>${archived.map((p) => `<tr data-id="${p.id}" class="click"><td>${esc(p.name)}</td><td class="r num">${num(p.on_hand)} ${t("på lager")}</td></tr>`).join("")}</tbody></table></div></details>` : ""}`;
  main.querySelectorAll("#new-prod,#new-prod2").forEach((b) => b.onclick = () => productForm(null));
  main.querySelectorAll("tr[data-id]").forEach((tr) => tr.onclick = () => { location.hash = `#/business/products/${tr.dataset.id}`; });
}

async function productForm(p) {
  const lib = await loadQueueInfo();
  const fileField = lib ? `<div class="field"><label for="f-file_id">${t("Printfil")}</label>
      <select id="f-file_id" name="file_id"><option value="">${t("Ingen valgt")}</option>
      ${lib.map((f) => `<option value="${f.id}" ${p?.file_id === f.id ? "selected" : ""}>${esc(f.name || f.filename)}</option>`).join("")}</select>
      <span class="hint">${t("Filen fra filbiblioteket. Bruges når serien sendes til printkøen.")}</span></div>` : "";
  const hours = p ? Math.floor(p.plate_minutes / 60) : "", mins = p ? Math.round(p.plate_minutes % 60) : "";
  formModal(p ? t("Rediger {name}", { name: p.name }) : t("Nyt produkt"), `
    <div class="two">${field("name", t("Navn"), { value: p?.name, attrs: 'required maxlength="100" placeholder="Kabelholder"' })}
      ${field("sku", t("Varenummer"), { value: p?.sku, attrs: 'maxlength="40" placeholder="KH-01"', hint: t("Valgfrit") })}</div>
    <h3 class="biz-sub">${t("Print")}</h3>
    ${fileField}
    ${field("file_match", t("Filnavn på printet"), { value: p?.file_match, attrs: 'placeholder="kabelholder.3mf"', hint: t("Når et print med dette navn bliver færdigt, tæller det med i produktionsserien. Uden filendelse er også fint.") })}
    <div class="biz-three">${field("units_per_plate", t("Stk. pr. plade"), { type: "number", value: p?.units_per_plate ?? 1, attrs: 'required min="1"' })}
      <div class="field"><label>${t("Printtid pr. plade")}</label><div class="biz-time">
        <div class="biz-unit"><input name="h" type="number" min="0" value="${hours}" placeholder="0" aria-label="${t("Timer")}"><span>${t("t")}</span></div>
        <div class="biz-unit"><input name="m" type="number" min="0" max="59" value="${mins}" placeholder="0" aria-label="${t("Minutter")}"><span>${t("min")}</span></div></div></div>
      ${field("filament_g", t("Filament pr. plade"), { type: "number", value: p?.filament_g || "", attrs: 'min="0" step="any" placeholder="0"', unit: "g" })}</div>
    <h3 class="biz-sub">${t("Pris")}</h3>
    <div class="two">${field("price", t("Salgspris pr. stk."), { type: "number", value: p?.price || "", attrs: 'min="0" step="any" placeholder="0"', unit: esc(cur()) })}
      ${field("unit_cost", t("Kostpris pr. stk."), { type: "number", value: p?.unit_cost ?? "", attrs: 'min="0" step="any"', unit: esc(cur()), hint: t("Tom: regnes ud fra filamentet.") })}</div>
    <h3 class="biz-sub">${t("Pakning")}</h3>
    <div class="biz-three">${field("length_mm", t("Længde"), { type: "number", value: p?.length_mm || "", attrs: 'min="0" step="any"', unit: "mm" })}
      ${field("width_mm", t("Bredde"), { type: "number", value: p?.width_mm || "", attrs: 'min="0" step="any"', unit: "mm" })}
      ${field("height_mm", t("Højde"), { type: "number", value: p?.height_mm || "", attrs: 'min="0" step="any"', unit: "mm" })}</div>
    <div class="two">${field("weight_g", t("Vægt pr. stk., pakket"), { type: "number", value: p?.weight_g || "", attrs: 'min="0" step="any"', unit: "g" })}
      ${field("min_stock", t("Minimum på lager"), { type: "number", value: p?.min_stock || "", attrs: 'min="0"', hint: t("Du får besked, når lageret kommer under.") })}</div>
    <span class="hint">${t("Mål og vægt for én enhed, som den ligger i kassen (med pose eller indpakning). Bruges til kasseberegning.")}</span>
    <div class="field"><label for="f-notes">${t("Noter")}</label><textarea id="f-notes" name="notes" rows="2" maxlength="2000">${esc(p?.notes || "")}</textarea></div>
    ${p ? `<label class="biz-check"><input type="checkbox" name="archived" ${p.archived ? "checked" : ""}> ${t("Arkivér (sælges ikke længere)")}</label>` : ""}`,
  async (v) => {
    const body = { ...v, plate_minutes: (v.h || 0) * 60 + (v.m || 0), file_id: v.file_id ? +v.file_id : null };
    delete body.h; delete body.m;
    for (const k of ["filament_g", "price", "weight_g", "length_mm", "width_mm", "height_mm", "min_stock"]) body[k] = body[k] ?? 0;
    body.archived = !!body.archived;
    const r = await act(() => api(p ? `/api/business/products/${p.id}` : "/api/business/products", { method: p ? "PUT" : "POST", body }),
      p ? t("Gemt") : t("Produkt oprettet"));
    if (!r) return false;
    if (!p) location.hash = `#/business/products/${r.id}`; else renderBusiness(B.path, true);
    return true;
  }, { wide: true, okLabel: p ? t("Gem") : t("Opret produkt") });
}

async function renderProductPage(main, id) {
  const [p, runs, moves] = await Promise.all([api(`/api/business/products/${id}`), api(`/api/business/runs?product_id=${id}`),
    api(`/api/business/stock/moves?product_id=${id}&limit=50`)]);
  main.innerHTML = `<div class="page-head"><a class="btn small" href="#/business/products">← ${t("Produkter")}</a>
      <h1>${esc(p.name)}</h1>${p.sku ? `<span class="tag">${esc(p.sku)}</span>` : ""}${p.archived ? `<span class="tag">${t("Arkiveret")}</span>` : ""}
      <span class="spacer"></span><button class="btn" id="edit">${t("Rediger")}</button>
      <button class="btn primary" id="run">+ ${t("Produktionsserie")}</button></div>
    <section class="biz-stats">
      ${miniStat(t("På lager"), num(p.on_hand), p.reserved ? t("{n} reserveret til ordrer", { n: num(p.reserved) }) : t("ingen reserveret"))}
      ${miniStat(t("Tilgængelig"), `<span class="${p.low ? "biz-warn" : ""}">${num(p.available)}</span>`, p.min_stock ? t("minimum {n}", { n: num(p.min_stock) }) : "")}
      ${miniStat(t("I produktion"), num(p.in_production), "")}
      ${miniStat(t("Pr. stk."), p.price ? money(p.price) : "–", t("kostpris {c}", { c: money(p.cost_per_unit) }))}
    </section>
    <div class="biz-cols">
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Fakta")}</h2></div><dl class="kv biz-pad">
        <dt>${t("Stk. pr. plade")}</dt><dd>${num(p.units_per_plate)}</dd>
        <dt>${t("Printtid pr. plade")}</dt><dd>${p.plate_minutes ? `${Math.floor(p.plate_minutes / 60)} ${t("t")} ${Math.round(p.plate_minutes % 60)} ${t("min")}` : "–"}</dd>
        <dt>${t("Filament pr. plade")}</dt><dd>${p.filament_g ? `${num(p.filament_g)} g` : "–"}</dd>
        <dt>${t("Filnavn")}</dt><dd>${esc(p.file_match || "–")}</dd>
        <dt>${t("Mål (L×B×H)")}</dt><dd>${p.has_size ? `${num(p.length_mm)} × ${num(p.width_mm)} × ${num(p.height_mm)} mm` : "–"}</dd>
        <dt>${t("Vægt pakket")}</dt><dd>${p.weight_g ? `${num(p.weight_g)} g` : "–"}</dd>
        ${p.margin_per_unit != null ? `<dt>${t("Dækningsbidrag pr. stk.")}</dt><dd>${money(p.margin_per_unit)}</dd>` : ""}
      </dl>${p.notes ? `<p class="biz-pad hint">${esc(p.notes)}</p>` : ""}</section>
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Kasser")}</h2><a href="#/business/shipping">${t("Kassestørrelser")}</a></div>
        ${!p.has_size ? `<p class="hint biz-pad">${t("Skriv produktets mål, så kan du se hvor mange der kan være i hver kasse.")}</p>`
          : p.boxes.length ? `<dl class="kv biz-pad">${p.boxes.map((b) => `<dt>${esc(b.box_name)}</dt><dd>${b.units ? `${num(b.units)} ${t("stk.")}` : `<span class="hint">${t("passer ikke")}</span>`}</dd>`).join("")}</dl>`
          : `<p class="hint biz-pad">${t("Ingen kasser oprettet endnu.")}</p>`}
      </section>
    </div>
    <div class="biz-cols">
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Produktionsserier")}</h2></div>
        ${runs.length ? runs.slice(0, 8).map(runRow).join("") : `<p class="hint biz-pad">${t("Ingen endnu.")}</p>`}</section>
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Lagerbevægelser")}</h2><button class="btn small" id="adjust">${t("Ret lager")}</button></div>
        ${movesTable(moves, false)}</section>
    </div>`;
  $("#edit").onclick = () => productForm(p);
  $("#run").onclick = () => runForm({ product_id: p.id });
  $("#adjust").onclick = () => adjustForm(p);
  bindRunRows(main);
}

const REASON = { produced: "Produceret", adjust: "Rettet", packed: "Pakket til ordre", unpacked: "Taget ud af pakke", scrap: "Kasseret" };
function movesTable(moves, withProduct = true) {
  if (!moves.length) return `<p class="hint biz-pad">${t("Ingen bevægelser endnu.")}</p>`;
  return `<table class="biz-moves"><tbody>${moves.map((m) => `<tr>
    <td class="num hint">${fmtDateTime(m.created_at)}</td>
    ${withProduct ? `<td>${esc(m.product_name)}</td>` : ""}
    <td>${t(REASON[m.reason] || m.reason)}${m.order_number ? ` <a href="#/business/orders/${m.order_id}">#${esc(m.order_number)}</a>` : ""}${m.note && m.note !== "Auto" ? ` <span class="hint">${esc(m.note)}</span>` : ""}</td>
    <td class="r num ${m.qty < 0 ? "biz-neg" : "biz-pos"}">${m.qty > 0 ? "+" : ""}${num(m.qty)}</td></tr>`).join("")}</tbody></table>`;
}

function adjustForm(p) {
  formModal(t("Ret lager: {name}", { name: p.name }), `
    <p class="hint">${t("Der er {n} stk. på lager nu.", { n: num(p.on_hand) })}</p>
    <div class="biz-seg" role="radiogroup">
      <label><input type="radio" name="mode" value="count" checked> ${t("Jeg har talt op")}</label>
      <label><input type="radio" name="mode" value="add"> ${t("Læg til / træk fra")}</label></div>
    ${field("amount", t("Antal"), { type: "number", value: p.on_hand, attrs: 'required step="1"', hint: t("Ved optælling: det antal du har talt. Ellers fx 10 eller -3.") })}
    ${field("note", t("Note"), { attrs: 'maxlength="200" placeholder="Fx kasseret pga. ridser"' })}`,
  async (v, form) => {
    const mode = form.querySelector("input[name=mode]:checked").value;
    const body = mode === "count" ? { set_to: v.amount, note: v.note } : { qty: v.amount, note: v.note };
    const r = await act(() => api(`/api/business/products/${p.id}/stock`, { method: "POST", body }), t("Lageret er rettet"));
    if (r) renderBusiness(B.path, true);
    return !!r;
  });
  const m = $("#modal");
  m.querySelectorAll("input[name=mode]").forEach((r) => r.onchange = () => {
    m.querySelector("#f-amount").value = r.value === "count" ? p.on_hand : "";
  });
}

// ---------------------------------------------------------------- production runs
async function renderRuns(main) {
  const [runs, ov] = await Promise.all([api("/api/business/runs"), api("/api/business/overview")]);
  B.queue = ov.queue_available;
  const open = runs.filter((r) => ["active", "paused", "planned"].includes(r.status));
  const closed = runs.filter((r) => !["active", "paused", "planned"].includes(r.status));
  main.innerHTML = `<div class="page-head"><h1>${t("Produktion")}</h1><span class="spacer"></span>
    <button class="btn primary" id="new-run">+ ${t("Ny produktionsserie")}</button></div>
    ${open.length ? `<div class="biz-run-grid">${open.map(runCard).join("")}</div>` : `<div class="panel empty"><h2>${t("Ingen serier i gang")}</h2>
      <p>${t("En produktionsserie er et antal af ét produkt, fx 500 kroge. Den tæller selv op, når et print med produktets filnavn bliver færdigt, og du kan også registrere plader i hånden.")}</p>
      <button class="btn primary" id="new-run2">+ ${t("Start en serie")}</button></div>`}
    ${closed.length ? `<h2 class="biz-h2">${t("Afsluttede")}</h2><div class="panel biz-table"><table><thead><tr><th>${t("Produkt")}</th><th class="r">${t("Lavet")}</th>
      <th class="r">${t("Kasseret")}</th><th class="r">${t("Fejlede plader")}</th><th>${t("Afsluttet")}</th><th>${t("Status")}</th></tr></thead><tbody>
      ${closed.slice(0, 50).map((r) => `<tr class="click" data-run="${r.id}"><td>${esc(r.product_name)}${r.note ? ` <span class="hint">${esc(r.note)}</span>` : ""}</td>
        <td class="r num">${num(r.good)} / ${num(r.target)}</td><td class="r num">${r.scrap_pct ? `${num(r.scrap_pct, 1)} %` : "–"}</td>
        <td class="r num">${num(r.plates_failed)}</td><td class="num">${fmtDate(r.completed_at)}</td><td>${pill(RUN_STATE[r.status])}</td></tr>`).join("")}
      </tbody></table></div>` : ""}`;
  main.querySelectorAll("#new-run,#new-run2").forEach((b) => b.onclick = () => runForm());
  main.querySelectorAll("[data-run]").forEach((el) => el.onclick = (e) => { if (!e.target.closest("button")) runDetails(+el.dataset.run); });
  main.querySelectorAll("[data-plate]").forEach((b) => b.onclick = async () => {
    const r = await act(() => api(`/api/business/runs/${b.dataset.plate}/register`, { method: "POST", body: { good: +b.dataset.upp, plates_ok: 1 } }));
    if (r) { toast(t("{n} stk. lagt på lager", { n: r.units_per_plate })); renderBusiness(B.path, true); }
  });
}

function runCard(r) {
  return `<article class="panel biz-run-card" data-run="${r.id}">
    <div class="biz-run-top"><h3>${esc(r.product_name)}</h3><span class="spacer"></span>${pill(RUN_STATE[r.status])}</div>
    ${r.note ? `<div class="hint">${esc(r.note)}</div>` : ""}
    <div class="biz-big"><b>${num(r.good)}</b><span>/ ${num(r.target)} ${t("stk.")}</span><span class="spacer"></span><span class="biz-pct">${num(r.progress)} %</span></div>
    <div class="bar s-${r.late ? "paused" : r.status === "paused" ? "paused" : "printing"}"><i style="width:${r.progress}%"></i></div>
    <dl class="kv biz-run-kv">
      <dt>${t("Mangler")}</dt><dd>${num(r.remaining)} ${t("stk.")} · ${plural(r.plates_left, "plade", "plader")}</dd>
      ${r.eta ? `<dt>${t("Færdig ca.")}</dt><dd>${fmtEta(r.eta)}${r.printers > 1 ? ` <span class="hint">(${r.printers} ${t("printere")})</span>` : ""}</dd>` : ""}
      ${r.due_date ? `<dt>${t("Deadline")}</dt><dd class="${r.late ? "biz-warn" : ""}">${fmtDay(r.due_date)}${r.late ? ` · ${t("når det ikke")}` : ""}</dd>` : ""}
      ${r.queued ? `<dt>${t("I printkøen")}</dt><dd>${r.queue_printing ? `${r.queue_printing} ${t("printer nu")} · ` : ""}${plural(r.queue_remaining, "plade venter", "plader venter")}</dd>` : ""}
      ${r.scrap || r.plates_failed ? `<dt>${t("Kvalitet")}</dt><dd>${num(r.scrap)} ${t("kasseret")} · ${plural(r.plates_failed, "fejlet plade", "fejlede plader")}</dd>` : ""}
    </dl>
    <div class="btn-row">${r.status !== "paused" ? `<button class="btn small green" data-plate="${r.id}" data-upp="${r.units_per_plate}">+ ${t("1 plade")} (${r.units_per_plate} ${t("stk.")})</button>` : ""}
      <button class="btn small" data-reg="${r.id}">${t("Registrér…")}</button></div>
  </article>`;
}

async function runForm(pre = {}) {
  const [products, ov] = await Promise.all([api("/api/business/products"), api("/api/business/overview")]);
  if (!products.length) {
    toast(t("Opret først et produkt"), true);
    location.hash = "#/business/products";
    return;
  }
  const { form } = formModal(t("Ny produktionsserie"), `
    <div class="field"><label for="f-product_id">${t("Produkt")}</label><select id="f-product_id" name="product_id" required>
      ${products.map((p) => `<option value="${p.id}" ${pre.product_id === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
    <div class="two">${field("target", t("Antal stk."), { type: "number", value: pre.target || "", attrs: 'required min="1" placeholder="500"' })}
      ${field("printers", t("Printere på opgaven"), { type: "number", value: 1, attrs: 'min="1"', hint: t("Bruges til at regne færdigdato ud.") })}</div>
    <div class="biz-calc" id="calc"></div>
    <div class="two">${field("due_date", t("Deadline"), { type: "date", value: pre.due_date || "", hint: t("Valgfri") })}
      ${field("note", t("Note"), { attrs: 'maxlength="500" placeholder="Fx til julemarked"' })}</div>
    ${ov.queue_available ? `<label class="biz-check"><input type="checkbox" name="send_to_queue" checked> ${t("Send pladerne til printkøen med det samme")}</label>` : ""}`,
  async (v) => {
    const r = await act(() => api("/api/business/runs", { method: "POST", body: {
      product_id: +v.product_id, target: v.target, printers: v.printers || 1, due_date: v.due_date || null, note: v.note,
      send_to_queue: !!v.send_to_queue } }), t("Produktionsserie oprettet"));
    if (!r) return false;
    if (!location.hash.startsWith("#/business/runs")) location.hash = "#/business/runs"; else renderBusiness(B.path, true);
    return true;
  }, { okLabel: t("Start serie") });
  const calc = () => {
    const p = products.find((x) => x.id === +form.product_id.value);
    const n = +form.target.value || 0, printers = Math.max(1, +form.printers.value || 1);
    if (!p || !n) { $("#calc").innerHTML = `<span class="hint">${t("Skriv antal, så regner vi plader og tid ud.")}</span>`; return; }
    const plates = Math.ceil(n / p.units_per_plate), extra = plates * p.units_per_plate - n;
    const hours = plates * p.plate_minutes / 60 / printers;
    $("#calc").innerHTML = `<strong>${plural(plates, "plade", "plader")}</strong> ${t("á {n} stk.", { n: p.units_per_plate })}
      ${extra ? `<span class="hint">(${t("{n} ekstra på sidste plade", { n: extra })})</span>` : ""}
      ${hours ? ` · ${t("ca.")} <strong>${hours >= 24 ? `${num(hours / 24, 1)} ${t("døgn")}` : `${num(hours, 1)} ${t("timer")}`}</strong> ${printers > 1 ? t("med {n} printere", { n: printers }) : t("på én printer")}` : ""}
      ${p.filament_g ? ` · ${num(plates * p.filament_g / 1000, 1)} kg ${t("filament")}` : ""}
      ${p.available ? `<div class="hint">${t("Du har {n} på lager i forvejen.", { n: num(p.available) })}</div>` : ""}`;
  };
  ["product_id", "target", "printers"].forEach((k) => form[k].addEventListener("input", calc));
  calc();
}

async function runDetails(id) {
  const r = await api(`/api/business/runs/${id}`);
  const open = ["active", "paused", "planned"].includes(r.status);
  const buttons = [
    open && r.status !== "paused" ? `<button type="button" class="btn" data-st="paused">${t("Sæt på pause")}</button>` : "",
    r.status === "paused" || r.status === "planned" ? `<button type="button" class="btn" data-st="active">${t("Start")}</button>` : "",
    open && B.queue !== false && !r.queued ? `<button type="button" class="btn" data-q>${t("Send til printkø")}</button>` : "",
    open ? `<button type="button" class="btn" data-st="done">${t("Afslut")}</button>` : `<button type="button" class="btn" data-st="active">${t("Genåbn")}</button>`,
    open ? `<button type="button" class="btn danger" data-st="cancelled">${t("Annuller serie")}</button>` : "",
    !r.good && !r.scrap ? `<button type="button" class="btn danger" data-del>${t("Slet serie")}</button>` : "",
  ].join("");
  const { form, close } = formModal(`${r.product_name}: ${num(r.good)} / ${num(r.target)}`, `
    <div class="bar s-printing"><i style="width:${r.progress}%"></i></div>
    <h3 class="biz-sub">${t("Registrér færdige emner")}</h3>
    <div class="two">${field("plates", t("Færdige plader"), { type: "number", value: "", attrs: 'min="0" placeholder="0"', hint: t("{n} stk. pr. plade", { n: r.units_per_plate }) })}
      ${field("good", t("Eller antal gode stk."), { type: "number", value: "", attrs: 'placeholder="0"', hint: t("Negativt tal retter en fejl.") })}</div>
    <div class="two">${field("scrap", t("Kasserede stk."), { type: "number", value: "", attrs: 'min="0" placeholder="0"' })}
      ${field("failed", t("Fejlede plader"), { type: "number", value: "", attrs: 'min="0" placeholder="0"' })}</div>
    <h3 class="biz-sub">${t("Serien")}</h3>
    <div class="two">${field("target", t("Antal stk. i alt"), { type: "number", value: r.target, attrs: 'min="1"' })}
      ${field("printers", t("Printere på opgaven"), { type: "number", value: r.printers, attrs: 'min="1"' })}</div>
    <div class="two">${field("due_date", t("Deadline"), { type: "date", value: r.due_date || "" })}
      ${field("note", t("Note"), { value: r.note, attrs: 'maxlength="500"' })}</div>
    <div class="btn-row biz-run-actions">${buttons}</div>`,
  async (v) => {
    const good = v.good != null ? v.good : (v.plates || 0) * r.units_per_plate;
    const plates_ok = v.good != null ? 0 : (v.plates || 0);
    if (good || v.scrap || v.failed || plates_ok) {
      const ok = await act(() => api(`/api/business/runs/${id}/register`, { method: "POST",
        body: { good, scrap: v.scrap || 0, plates_ok, plates_failed: v.failed || 0 } }));
      if (!ok) return false;
    }
    const ok = await act(() => api(`/api/business/runs/${id}`, { method: "PATCH",
      body: { target: v.target, printers: v.printers, due_date: v.due_date || null, note: v.note } }), t("Gemt"));
    if (ok) renderBusiness(B.path, true);
    return !!ok;
  }, { wide: true });
  form.querySelectorAll("[data-st]").forEach((b) => b.onclick = async () => {
    const st = b.dataset.st;
    if (st === "cancelled" && !(await confirmModal(t("Annuller serien?"), t("Det der allerede er lavet bliver på lageret. Plader i printkøen fjernes."), t("Annuller serien"), true))) return;
    const ok = await act(() => api(`/api/business/runs/${id}`, { method: "PATCH", body: { status: st } }), t("Gemt"));
    if (ok) { close(); renderBusiness(B.path, true); }
  });
  form.querySelector("[data-q]")?.addEventListener("click", async () => {
    const ok = await act(() => api(`/api/business/runs/${id}/queue`, { method: "POST", body: {} }), t("Sendt til printkøen"));
    if (ok) { close(); renderBusiness(B.path, true); }
  });
  form.querySelector("[data-del]")?.addEventListener("click", async () => {
    const ok = await act(() => api(`/api/business/runs/${id}`, { method: "DELETE" }).then(() => true), t("Serien er slettet"));
    if (ok) { close(); renderBusiness(B.path, true); }
  });
}
document.addEventListener("click", (e) => {
  const b = e.target.closest?.("[data-reg]");
  if (b) { e.stopPropagation(); runDetails(+b.dataset.reg); }
}, true);

// ---------------------------------------------------------------- stock
async function renderStock(main) {
  const [list, moves] = await Promise.all([api("/api/business/products"), api("/api/business/stock/moves?limit=60")]);
  main.innerHTML = `<div class="page-head"><h1>${t("Lager")}</h1><span class="spacer"></span>
    <span class="hint">${t("Færdige varer, klar til at sælge")}</span></div>
    ${list.length ? `<div class="panel biz-table"><table><thead><tr><th>${t("Produkt")}</th><th class="r">${t("På lager")}</th>
      <th class="r">${t("Reserveret")}</th><th class="r">${t("Tilgængelig")}</th><th class="r">${t("På vej")}</th><th class="r">${t("Minimum")}</th><th></th></tr></thead><tbody>
      ${list.map((p) => `<tr><td><a href="#/business/products/${p.id}"><strong>${esc(p.name)}</strong></a>${p.low ? ` <span class="status-pill s-paused"><span class="dot"></span>${t("Lavt")}</span>` : ""}</td>
        <td class="r num biz-strong">${num(p.on_hand)}</td><td class="r num">${p.reserved ? num(p.reserved) : "–"}</td>
        <td class="r num ${p.available < 0 ? "biz-warn" : ""}">${num(p.available)}</td>
        <td class="r num">${p.in_production ? num(p.in_production) : "–"}</td><td class="r num">${p.min_stock ? num(p.min_stock) : "–"}</td>
        <td class="r"><button class="btn small" data-adj="${p.id}">${t("Ret")}</button>
          ${p.low ? `<button class="btn small" data-refill="${p.id}" data-n="${Math.max(p.min_stock * 2 - p.projected, p.units_per_plate)}">${t("Producér")}</button>` : ""}</td></tr>`).join("")}
      </tbody></table></div>
      <p class="hint biz-legend">${t("Reserveret = solgt til åbne ordrer, ikke pakket endnu. På vej = mangler i aktive produktionsserier.")}</p>
      <h2 class="biz-h2">${t("Seneste bevægelser")}</h2><div class="panel biz-table">${movesTable(moves)}</div>`
    : `<div class="panel empty"><h2>${t("Lageret er tomt")}</h2><p>${t("Opret et produkt først. Lageret fyldes op af produktionsserier, eller du kan tælle det op i hånden.")}</p>
      <a class="btn primary" href="#/business/products">${t("Gå til produkter")}</a></div>`}`;
  main.querySelectorAll("[data-adj]").forEach((b) => b.onclick = () => adjustForm(list.find((p) => p.id === +b.dataset.adj)));
  main.querySelectorAll("[data-refill]").forEach((b) => b.onclick = () => runForm({ product_id: +b.dataset.refill, target: +b.dataset.n }));
}

// ---------------------------------------------------------------- orders
const ORDER_FILTERS = [
  ["active", "Aktive"], ["waiting", "Mangler varer"], ["ready", "Klar til pakning"], ["packed", "Pakket"],
  ["shipped", "Sendt"], ["cancelled", "Annulleret"], ["", "Alle"],
];
let orderFilter = "active";
async function renderOrders(main) {
  const all = await api("/api/business/orders");
  const match = (o, f) => !f || (f === "active" ? ["waiting", "ready", "packed"].includes(o.state) : o.state === f);
  const list = all.filter((o) => match(o, orderFilter));
  main.innerHTML = `<div class="page-head"><h1>${t("Ordrer")}</h1><span class="spacer"></span>
    <a class="btn primary" href="#/business/orders/new">+ ${t("Ny ordre")}</a></div>
    <div class="toolbar">${ORDER_FILTERS.map(([k, label]) => `<button class="chip" data-f="${k}" aria-pressed="${orderFilter === k}">${t(label)}<span class="n">${all.filter((o) => match(o, k)).length}</span></button>`).join("")}</div>
    ${list.length ? `<div class="panel biz-table"><table><thead><tr><th>${t("Ordre")}</th><th>${t("Kunde")}</th><th>${t("Varer")}</th>
      <th class="r">${t("Beløb")}</th><th>${t("Deadline")}</th><th>${t("Status")}</th></tr></thead><tbody>
      ${list.map((o) => `<tr class="click" data-id="${o.id}"><td><strong>#${esc(o.number)}</strong>${o.channel ? `<div class="hint">${esc(o.channel)}</div>` : ""}</td>
        <td>${esc(o.customer || o.company || "–")}${o.city ? `<div class="hint">${esc(o.zip)} ${esc(o.city)}</div>` : ""}</td>
        <td>${o.lines.map((l) => `${num(l.qty)} × ${esc(l.name)}`).join("<br>")}</td>
        <td class="r num">${money(o.total)}</td>
        <td class="num ${o.due_date && o.due_date < today() && ["waiting", "ready"].includes(o.state) ? "biz-warn" : ""}">${o.due_date ? fmtDay(o.due_date) : "–"}</td>
        <td>${pill(ORDER_STATE[o.state])}${o.state === "waiting" ? `<div class="hint">${t("mangler {n} stk.", { n: num(o.missing_units) })}</div>` : ""}</td></tr>`).join("")}
      </tbody></table></div>`
    : `<div class="panel empty">${all.length ? `<p>${t("Ingen ordrer i denne visning.")}</p>` : `<h2>${t("Ingen ordrer endnu")}</h2>
      <p>${t("Skriv dine ordrer ind her, fx fra Etsy, din webshop eller et marked. PrintFarm holder øje med, om varerne er på lager, og fortæller hvad der skal produceres.")}</p>
      <a class="btn primary" href="#/business/orders/new">+ ${t("Opret første ordre")}</a>`}</div>`}`;
  main.querySelectorAll("[data-f]").forEach((c) => c.onclick = () => { orderFilter = c.dataset.f; renderOrders(main); });
  main.querySelectorAll("tr[data-id]").forEach((tr) => tr.onclick = () => { location.hash = `#/business/orders/${tr.dataset.id}`; });
}

async function orderForm(o) {
  const products = (await api("/api/business/products")).filter((p) => !p.archived || o?.lines.some((l) => l.product_id === p.id));
  if (!products.length) {
    toast(t("Opret først et produkt"), true);
    location.hash = "#/business/products";
    return;
  }
  const lineRow = (l = {}) => `<div class="biz-line">
    <select name="lp" aria-label="${t("Produkt")}">${products.map((p) => `<option value="${p.id}" data-price="${p.price}" ${l.product_id === p.id ? "selected" : ""}>${esc(p.name)}${p.available > 0 ? ` (${num(p.available)} ${t("på lager")})` : ""}</option>`).join("")}</select>
    <div class="biz-unit"><input name="lq" type="number" min="1" value="${l.qty || 1}" aria-label="${t("Antal")}"><span>${t("stk.")}</span></div>
    <div class="biz-unit"><input name="lu" type="number" min="0" step="any" value="${l.unit_price ?? products[0].price}" aria-label="${t("Pris pr. stk.")}"><span>${esc(cur())}</span></div>
    <button type="button" class="btn small" data-rm aria-label="${t("Fjern")}">×</button></div>`;
  const editable = !o || o.status === "open";
  const { form, close } = formModal(o ? t("Rediger ordre #{n}", { n: o.number }) : t("Ny ordre"), `
    <h3 class="biz-sub">${t("Varer")}</h3>
    <div id="lines">${(o?.lines.length ? o.lines : [{}]).map(lineRow).join("")}</div>
    ${editable ? `<div><button type="button" class="btn small" id="add-line">+ ${t("Tilføj vare")}</button></div>` : `<p class="hint">${t("Varerne kan ikke ændres, når ordren er pakket.")}</p>`}
    <h3 class="biz-sub">${t("Kunde")}</h3>
    <div class="two">${field("customer", t("Navn"), { value: o?.customer, attrs: 'maxlength="120"' })}${field("company", t("Firma"), { value: o?.company, attrs: 'maxlength="120"', hint: t("Valgfrit") })}</div>
    ${field("address", t("Adresse"), { value: o?.address, attrs: 'maxlength="300"' })}
    <div class="biz-three">${field("zip", t("Postnr."), { value: o?.zip, attrs: 'maxlength="20"' })}${field("city", t("By"), { value: o?.city, attrs: 'maxlength="80"' })}
      ${field("country", t("Land"), { value: o?.country ?? "Danmark", attrs: 'maxlength="60"' })}</div>
    <div class="two">${field("email", t("E-mail"), { value: o?.email, type: "email", attrs: 'maxlength="120"' })}${field("phone", t("Telefon"), { value: o?.phone, attrs: 'maxlength="40"' })}</div>
    <h3 class="biz-sub">${t("Ordre")}</h3>
    <div class="biz-three">${field("number", t("Ordrenummer"), { value: o?.number, attrs: 'maxlength="40"', hint: o ? "" : t("Tom: næste nummer ({n})", { n: `${B.settings.order_prefix}${B.settings.next_order_number}` }) })}
      ${field("channel", t("Kanal"), { value: o?.channel, attrs: 'maxlength="40" list="biz-channels" placeholder="Etsy, webshop…"' })}
      ${field("due_date", t("Skal sendes senest"), { type: "date", value: o?.due_date || "" })}</div>
    <datalist id="biz-channels"><option value="Etsy"><option value="Webshop"><option value="Shopify"><option value="Marked"><option value="Direkte"></datalist>
    <div class="field"><label for="f-note">${t("Note")}</label><textarea id="f-note" name="note" rows="2" maxlength="2000">${esc(o?.note || "")}</textarea></div>
    <div class="biz-total" id="total"></div>`,
  async (v, f) => {
    const lines = [...f.querySelectorAll(".biz-line")].map((row) => ({
      product_id: +row.querySelector("[name=lp]").value, qty: +row.querySelector("[name=lq]").value || 0,
      unit_price: row.querySelector("[name=lu]").value === "" ? null : +row.querySelector("[name=lu]").value,
    })).filter((l) => l.qty > 0);
    const body = { ...v, due_date: v.due_date || null, number: v.number || (o ? o.number : null) };
    delete body.lp; delete body.lq; delete body.lu;
    if (editable) body.lines = lines;
    const r = await act(() => api(o ? `/api/business/orders/${o.id}` : "/api/business/orders", { method: o ? "PUT" : "POST", body }),
      o ? t("Gemt") : t("Ordre oprettet"));
    if (!r) return false;
    if (!o) {
      B.settings = await api("/api/business/settings");
      location.hash = `#/business/orders/${r.id}`;
    } else renderBusiness(B.path, true);
    return true;
  }, { wide: true, okLabel: o ? t("Gem") : t("Opret ordre") });
  if (!o) {
    // came from #/business/orders/new: go back to the list if the dialog is closed without saving
    const m = $("#modal");
    const obs = new MutationObserver(() => {
      if (m.hidden) { obs.disconnect(); if (location.hash === "#/business/orders/new") location.hash = "#/business/orders"; }
    });
    obs.observe(m, { attributes: true, attributeFilter: ["hidden"] });
    if (location.hash === "#/business/orders/new") renderOrders($("#main"));
  }
  const total = () => {
    let sum = 0, units = 0;
    form.querySelectorAll(".biz-line").forEach((row) => {
      const q = +row.querySelector("[name=lq]").value || 0;
      units += q; sum += q * (+row.querySelector("[name=lu]").value || 0);
    });
    $("#total").innerHTML = `${plural(units, "vare", "varer")} · <strong>${money(sum)}</strong>`;
  };
  const bind = () => form.querySelectorAll(".biz-line").forEach((row) => {
    row.querySelector("[data-rm]").onclick = () => { if (form.querySelectorAll(".biz-line").length > 1) { row.remove(); total(); } };
    const sel = row.querySelector("[name=lp]");
    sel.onchange = () => { row.querySelector("[name=lu]").value = sel.selectedOptions[0].dataset.price; total(); };
    row.querySelectorAll("input").forEach((i) => i.oninput = total);
    if (!editable) row.querySelectorAll("select,input,button").forEach((x) => x.disabled = true);
  });
  form.querySelector("#add-line")?.addEventListener("click", () => {
    form.querySelector("#lines").insertAdjacentHTML("beforeend", lineRow());
    const row = form.querySelector(".biz-line:last-child");
    row.querySelector("[name=lu]").value = row.querySelector("[name=lp]").selectedOptions[0].dataset.price;
    bind(); total();
  });
  bind(); total();
  return close;
}

async function renderOrder(main, id) {
  const o = await api(`/api/business/orders/${id}`);
  const plan = o.status === "open" ? await api(`/api/business/orders/${id}/boxes`).catch((e) => ({ error: e.message })) : null;
  const addr = [o.company, o.customer, o.address, `${o.zip} ${o.city}`.trim(), o.country !== "Danmark" ? o.country : ""].filter(Boolean);
  main.innerHTML = `<div class="page-head"><a class="btn small" href="#/business/orders">← ${t("Ordrer")}</a>
      <h1>${t("Ordre")} #${esc(o.number)}</h1>${pill(ORDER_STATE[o.state])}<span class="spacer"></span>
      <button class="btn" id="edit">${t("Rediger")}</button></div>
    ${nextStep(o)}
    <div class="biz-cols">
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Varer")}</h2></div>
        <table><tbody>${o.lines.map((l) => `<tr><td><a href="#/business/products/${l.product_id}">${esc(l.name)}</a>
          ${l.missing ? `<div class="biz-warn small">${t("mangler {n}", { n: num(l.missing) })}${l.in_production ? ` · ${t("{n} i produktion", { n: num(l.in_production) })}` : ""}</div>` : ""}</td>
          <td class="r num">${num(l.qty)} × ${money(l.unit_price)}</td><td class="r num biz-strong">${money(l.total)}</td></tr>`).join("")}
          <tr><td>${t("I alt")}</td><td></td><td class="r num biz-strong">${money(o.total)}</td></tr></tbody></table>
        ${o.runs.length ? `<div class="biz-pad">${o.runs.map(runRow).join("")}</div>` : ""}
      </section>
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Kunde")}</h2></div>
        <div class="biz-pad biz-addr">${addr.length ? addr.map(esc).join("<br>") : `<span class="hint">${t("Ingen adresse")}</span>`}
          ${o.email ? `<div><a href="mailto:${esc(o.email)}">${esc(o.email)}</a></div>` : ""}${o.phone ? `<div>${esc(o.phone)}</div>` : ""}</div>
        <dl class="kv biz-pad">
          <dt>${t("Oprettet")}</dt><dd>${fmtDateTime(o.created_at)}</dd>
          ${o.channel ? `<dt>${t("Kanal")}</dt><dd>${esc(o.channel)}</dd>` : ""}
          ${o.due_date ? `<dt>${t("Sendes senest")}</dt><dd>${fmtDay(o.due_date)}</dd>` : ""}
          ${o.packed_at ? `<dt>${t("Pakket")}</dt><dd>${fmtDateTime(o.packed_at)}</dd>` : ""}
          ${o.shipped_at ? `<dt>${t("Sendt")}</dt><dd>${fmtDateTime(o.shipped_at)}</dd>` : ""}
          ${o.carrier ? `<dt>${t("Fragtfirma")}</dt><dd>${esc(o.carrier)}</dd>` : ""}
          ${o.tracking ? `<dt>${t("Track & trace")}</dt><dd>${esc(o.tracking)}</dd>` : ""}
        </dl>${o.note ? `<p class="biz-pad hint">${esc(o.note)}</p>` : ""}</section>
    </div>
    ${plan ? `<section class="panel biz-block"><div class="biz-block-head"><h2>${t("Kasseberegning")}</h2><a href="#/business/shipping">${t("Kassestørrelser")}</a></div>
      ${boxPlanHtml(plan)}</section>` : ""}
    ${o.packages.length ? `<section class="panel biz-block"><div class="biz-block-head"><h2>${t("Pakker")}</h2></div>
      <table><tbody>${o.packages.map((p, i) => `<tr><td>${t("Pakke {i} af {n}", { i: i + 1, n: o.packages.length })}</td><td>${esc(p.box_name || "–")}</td>
        <td class="r num">${p.weight_g ? `${num(p.weight_g / 1000, 2)} kg` : ""}</td></tr>`).join("")}</tbody></table></section>` : ""}
    <div class="btn-row biz-foot">
      <a class="btn" href="#/business/print/slip/${o.id}" target="_blank">${t("Pakkeseddel")}</a>
      <a class="btn" href="#/business/print/label/${o.id}" target="_blank">${t("Adresselabel")}</a>
      <span class="spacer"></span>
      ${o.status === "packed" ? `<button class="btn" id="unpack">${t("Fortryd pakning")}</button>` : ""}
      ${o.status === "cancelled" ? `<button class="btn" id="reopen">${t("Genåbn ordre")}</button>` : ""}
      ${["open", "packed"].includes(o.status) ? `<button class="btn danger" id="cancel">${t("Annuller ordre")}</button>` : ""}
      ${o.status === "open" || o.status === "cancelled" ? `<button class="btn danger" id="del">${t("Slet")}</button>` : ""}
    </div>`;
  $("#edit").onclick = () => orderForm(o);
  bindOrderActions(main, o);
}

function nextStep(o) {
  if (o.state === "waiting") {
    const short = o.lines.reduce((a, l) => a + Math.max(0, l.missing - l.in_production), 0);
    return `<div class="biz-next s-paused"><div><strong>${t("Mangler {n} stk. på lager", { n: num(o.missing_units) })}</strong>
      <div class="hint">${short ? t("Start produktion af det der mangler, så tæller ordren selv op.") : t("Det der mangler er i produktion.")}</div></div>
      <span class="spacer"></span>${short ? `<button class="btn primary" data-act="produce">${t("Producér det der mangler")}</button>` : ""}
      <button class="btn" data-act="force">${t("Pak alligevel")}</button></div>`;
  }
  if (o.state === "ready") return `<div class="biz-next s-printing"><div><strong>${t("Alle varer er på lager")}</strong>
      <div class="hint">${t("Pak ordren. Varerne trækkes fra lageret.")}</div></div><span class="spacer"></span>
      <button class="btn primary" data-act="pack">${t("Markér som pakket")}</button></div>`;
  if (o.state === "packed") return `<div class="biz-next s-clear_plate"><div><strong>${t("Pakket og klar til afsendelse")}</strong>
      <div class="hint">${t("Skriv track & trace-nummeret, når pakken er afleveret.")}</div></div><span class="spacer"></span>
      <button class="btn green" data-act="ship">${t("Markér som sendt")}</button></div>`;
  return "";
}

function bindOrderActions(el, o) {
  const reload = () => renderBusiness(B.path, true);
  el.querySelectorAll("[data-act]").forEach((b) => b.onclick = async () => {
    const a = b.dataset.act;
    if (a === "produce") {
      const queue = (await api("/api/business/overview")).queue_available;
      const r = await act(() => api(`/api/business/orders/${o.id}/produce`, { method: "POST", body: { send_to_queue: queue } }),
        queue ? t("Produktion startet og sendt til printkøen") : t("Produktionsserie oprettet"));
      if (r) reload();
    } else if (a === "pack" || a === "force") {
      if (a === "force" && !(await confirmModal(t("Pak uden alle varer?"), t("Lageret kommer i minus for de varer der mangler. Brug det, hvis du har varer der ikke er talt op."), t("Pak alligevel")))) return;
      const r = await act(() => api(`/api/business/orders/${o.id}/pack`, { method: "POST", body: { force: a === "force" } }), t("Ordren er pakket"));
      if (r) reload();
    } else if (a === "ship") shipForm(o);
  });
  el.querySelector("#unpack")?.addEventListener("click", async () => {
    if (await act(() => api(`/api/business/orders/${o.id}/unpack`, { method: "POST" }), t("Varerne er lagt tilbage på lager"))) reload();
  });
  el.querySelector("#reopen")?.addEventListener("click", async () => {
    if (await act(() => api(`/api/business/orders/${o.id}/reopen`, { method: "POST" }), t("Ordren er genåbnet"))) reload();
  });
  el.querySelector("#cancel")?.addEventListener("click", async () => {
    if (!(await confirmModal(t("Annuller ordre #{n}?", { n: o.number }), t("Er ordren pakket, lægges varerne tilbage på lager."), t("Annuller ordre"), true))) return;
    if (await act(() => api(`/api/business/orders/${o.id}/cancel`, { method: "POST" }), t("Ordren er annulleret"))) reload();
  });
  el.querySelector("#del")?.addEventListener("click", async () => {
    if (!(await confirmModal(t("Slet ordre #{n}?", { n: o.number }), t("Ordren slettes helt. Det kan ikke fortrydes."), t("Slet"), true))) return;
    if (await act(() => api(`/api/business/orders/${o.id}`, { method: "DELETE" }).then(() => true), t("Ordren er slettet"))) location.hash = "#/business/orders";
  });
}

function shipForm(o, after) {
  formModal(t("Send ordre #{n}", { n: o.number }), `
    ${field("carrier", t("Fragtfirma"), { value: o.carrier || localStorage.getItem("biz-carrier") || "", attrs: 'list="biz-carriers" maxlength="60"' })}
    <datalist id="biz-carriers"><option value="PostNord"><option value="GLS"><option value="DAO"><option value="Bring"><option value="DHL"><option value="UPS"><option value="Afhentet"></datalist>
    ${field("tracking", t("Track & trace-nummer"), { value: o.tracking, attrs: 'maxlength="80"', hint: t("Valgfrit. Du kan scanne stregkoden på fragtlabelen.") })}`,
  async (v) => {
    if (v.carrier) localStorage.setItem("biz-carrier", v.carrier);
    const r = await act(() => api(`/api/business/orders/${o.id}/ship`, { method: "POST", body: v }), t("Ordre #{n} er sendt", { n: o.number }));
    if (r) (after || (() => renderBusiness(B.path, true)))();
    return !!r;
  }, { okLabel: t("Markér som sendt") });
}

function boxPlanHtml(plan) {
  if (plan.error) return `<p class="hint biz-pad">${esc(plan.error)} <a href="#/business/shipping">${t("Tilføj kasser")}</a></p>`;
  const probs = plan.problems.map((p) => `<div class="alert warn">${esc(p.name)}: ${p.reason === "no_size"
    ? t("mangler mål, så den er ikke regnet med.") : t("passer ikke i nogen af dine kasser.")}</div>`).join("");
  if (!plan.packages.length) return `<div class="biz-pad">${probs || `<p class="hint">${t("Ingen varer at pakke.")}</p>`}</div>`;
  return `<div class="biz-pad">${probs}<div class="biz-boxes">${plan.packages.map((p, i) => `<div class="biz-box">
    <div class="biz-box-head"><span class="biz-box-icon" aria-hidden="true"></span><strong>${esc(p.box_name)}</strong>
      <span class="hint">${plan.packages.length > 1 ? `${i + 1}/${plan.packages.length}` : ""}</span></div>
    <div>${p.contents.map((c) => `${num(c.qty)} × ${esc(c.name)}`).join("<br>")}</div>
    <div class="hint">${num(p.weight_g / 1000, 2)} kg · ${t("{n} % fyldt", { n: p.fill_pct })}</div>
    <div class="bar"><i style="width:${Math.min(100, p.fill_pct)}%"></i></div></div>`).join("")}</div>
    <p class="hint">${t("I alt {w} kg i {n}.", { w: num(plan.weight_g / 1000, 2), n: plural(plan.packages.length, "kasse", "kasser") })}</p></div>`;
}

// ---------------------------------------------------------------- shipping (packing table)
async function renderShipping(main) {
  const [orders, boxes] = await Promise.all([api("/api/business/orders?status=active"), api("/api/business/boxes?archived=true")]);
  const toPack = orders.filter((o) => o.state === "ready"), packed = orders.filter((o) => o.state === "packed");
  const plans = await Promise.all(toPack.map((o) => api(`/api/business/orders/${o.id}/boxes`).catch((e) => ({ error: e.message }))));
  const need = {};
  plans.forEach((p) => Object.entries(p.boxes_needed || {}).forEach(([k, n]) => need[k] = (need[k] || 0) + n));
  const activeBoxes = boxes.filter((b) => !b.archived);
  main.innerHTML = `<div class="page-head"><h1>${t("Forsendelse")}</h1><span class="spacer"></span>
    <form id="scan" class="biz-scan"><input id="scan-in" placeholder="${t("Scan eller skriv ordrenummer")}" aria-label="${t("Scan eller skriv ordrenummer")}" autocomplete="off"></form>
    ${toPack.length ? `<a class="btn" href="#/business/print/slips/0" target="_blank">${t("Print alle pakkesedler")}</a>` : ""}</div>
    ${Object.keys(need).length ? `<div class="biz-next s-printing"><div><strong>${t("Kasser til dagens pakning")}</strong>
      <div class="hint">${Object.entries(need).map(([k, n]) => {
        const b = activeBoxes.find((x) => x.name === k);
        const short = b && b.stock != null && b.stock < n;
        return `<span class="${short ? "biz-warn" : ""}">${n} × ${esc(k)}${short ? ` (${t("kun {n} på lager", { n: b.stock })})` : ""}</span>`;
      }).join(" · ")}</div></div></div>` : ""}
    <div class="biz-cols">
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Klar til pakning")} <span class="hint">${toPack.length}</span></h2></div>
        ${toPack.length ? toPack.map((o, i) => `<div class="biz-pack">
          <div class="biz-pack-top"><a href="#/business/orders/${o.id}"><strong>#${esc(o.number)}</strong> ${esc(o.customer || o.company)}</a><span class="spacer"></span>
            <button class="btn small primary" data-pack="${o.id}">${t("Pakket")}</button></div>
          <div class="hint">${o.lines.map((l) => `${num(l.qty)} × ${esc(l.name)}`).join(", ")}</div>
          <div class="biz-pack-boxes">${plans[i].error ? `<span class="hint">${esc(plans[i].error)}</span>`
            : Object.entries(plans[i].boxes_needed).map(([k, n]) => `<span class="tag">${n} × ${esc(k)}</span>`).join(" ")
              + (plans[i].problems.length ? ` <span class="biz-warn small">${t("{n} vare(r) uden mål", { n: plans[i].problems.length })}</span>` : "")}</div>
        </div>`).join("") : `<p class="hint biz-pad">${t("Ingen ordrer klar til pakning.")}</p>`}</section>
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Klar til afsendelse")} <span class="hint">${packed.length}</span></h2></div>
        ${packed.length ? packed.map((o) => `<div class="biz-pack">
          <div class="biz-pack-top"><a href="#/business/orders/${o.id}"><strong>#${esc(o.number)}</strong> ${esc(o.customer || o.company)}</a><span class="spacer"></span>
            <a class="btn small" href="#/business/print/label/${o.id}" target="_blank">${t("Label")}</a>
            <button class="btn small green" data-ship="${o.id}">${t("Sendt")}</button></div>
          <div class="hint">${esc([o.address, `${o.zip} ${o.city}`.trim()].filter(Boolean).join(", "))}</div></div>`).join("")
          : `<p class="hint biz-pad">${t("Ingen pakkede ordrer.")}</p>`}</section>
    </div>
    <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Kassestørrelser")}</h2><button class="btn small" id="add-box">+ ${t("Tilføj kasse")}</button></div>
      ${boxes.length ? `<table><thead><tr><th>${t("Navn")}</th><th>${t("Indvendige mål")}</th><th class="r">${t("Maks. vægt")}</th>
        <th class="r">${t("Pris")}</th><th class="r">${t("På lager")}</th><th></th></tr></thead><tbody>
        ${boxes.map((b) => `<tr class="${b.archived ? "biz-dim" : ""}"><td><strong>${esc(b.name)}</strong></td><td class="num">${num(b.length_mm)} × ${num(b.width_mm)} × ${num(b.height_mm)} mm <span class="hint">${num(b.volume_l, 1)} L</span></td>
          <td class="r num">${num(b.max_weight_g / 1000, 1)} kg</td><td class="r num">${b.cost ? money(b.cost) : "–"}</td>
          <td class="r num">${b.stock == null ? "–" : num(b.stock)}</td><td class="r"><button class="btn small" data-box="${b.id}">${t("Rediger")}</button></td></tr>`).join("")}
        </tbody></table>` : `<div class="empty"><p>${t("Tilføj de kasser og poser du sender i, med indvendige mål. Så regner PrintFarm ud, hvilken kasse hver ordre skal i, og hvor mange kasser du skal bruge i dag.")}</p>
        <button class="btn primary" id="add-box2">+ ${t("Tilføj din første kasse")}</button></div>`}</section>
    <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Afsender")}</h2><button class="btn small" id="sender">${t("Rediger")}</button></div>
      <div class="biz-pad biz-addr">${senderLines().length ? senderLines().map(esc).join("<br>") : `<span class="hint">${t("Ikke udfyldt endnu. Den kommer på adresselabels.")}</span>`}</div></section>`;
  main.querySelectorAll("#add-box,#add-box2").forEach((b) => b.onclick = () => boxForm(null));
  main.querySelectorAll("[data-box]").forEach((b) => b.onclick = () => boxForm(boxes.find((x) => x.id === +b.dataset.box)));
  $("#sender").onclick = settingsForm;
  // A barcode scanner types the order number followed by Enter.
  $("#scan").onsubmit = async (e) => {
    e.preventDefault();
    const q = $("#scan-in").value.trim().replace(/^#/, "").toLowerCase();
    if (!q) return;
    const all = await api("/api/business/orders");
    const hit = all.find((o) => o.number.toLowerCase() === q) || all.find((o) => o.number.toLowerCase().endsWith(q));
    if (hit) location.hash = `#/business/orders/${hit.id}`;
    else toast(t("Fandt ingen ordre med nummer {n}", { n: q }), true);
  };
  main.querySelectorAll("[data-pack]").forEach((b) => b.onclick = async () => {
    if (await act(() => api(`/api/business/orders/${b.dataset.pack}/pack`, { method: "POST", body: {} }), t("Ordren er pakket"))) renderBusiness(B.path, true);
  });
  main.querySelectorAll("[data-ship]").forEach((b) => b.onclick = () => shipForm(packed.find((o) => o.id === +b.dataset.ship)));
}

function senderLines() {
  const s = B.settings?.sender || {};
  return [s.name, s.address, `${s.zip || ""} ${s.city || ""}`.trim(), s.country && s.country !== "Danmark" ? s.country : ""].filter(Boolean);
}

function boxForm(b) {
  formModal(b ? t("Rediger {name}", { name: b.name }) : t("Ny kasse"), `
    ${field("name", t("Navn"), { value: b?.name, attrs: 'required maxlength="60" placeholder="Lille kasse / Boblepose M"' })}
    <label class="field"><span class="hint">${t("Indvendige mål, det der faktisk kan være i kassen.")}</span></label>
    <div class="biz-three">${field("length_mm", t("Længde"), { type: "number", value: b?.length_mm, attrs: 'required min="1" step="any"', unit: "mm" })}
      ${field("width_mm", t("Bredde"), { type: "number", value: b?.width_mm, attrs: 'required min="1" step="any"', unit: "mm" })}
      ${field("height_mm", t("Højde"), { type: "number", value: b?.height_mm, attrs: 'required min="1" step="any"', unit: "mm" })}</div>
    <div class="two">${field("max_weight_g", t("Maks. vægt i alt"), { type: "number", value: b ? b.max_weight_g / 1000 : 20, attrs: 'min="0.01" step="any"', unit: "kg", hint: t("Fx fragtfirmaets grænse for pakketypen.") })}
      ${field("box_weight_g", t("Kassens egen vægt"), { type: "number", value: b?.box_weight_g || "", attrs: 'min="0" step="any"', unit: "g" })}</div>
    <div class="two">${field("cost", t("Pris pr. kasse"), { type: "number", value: b?.cost || "", attrs: 'min="0" step="any"', unit: esc(cur()) })}
      ${field("stock", t("Antal på lager"), { type: "number", value: b?.stock ?? "", attrs: 'min="0"', hint: t("Tom: tælles ikke.") })}</div>
    ${b ? `<label class="biz-check"><input type="checkbox" name="archived" ${b.archived ? "checked" : ""}> ${t("Brug ikke længere")}</label>` : ""}`,
  async (v) => {
    const body = { ...v, max_weight_g: (v.max_weight_g || 20) * 1000, box_weight_g: v.box_weight_g || 0, cost: v.cost || 0, archived: !!v.archived };
    const r = await act(() => api(b ? `/api/business/boxes/${b.id}` : "/api/business/boxes", { method: b ? "PUT" : "POST", body }), t("Gemt"));
    if (r) renderBusiness(B.path, true);
    return !!r;
  }, { extraButtons: b ? `<button type="button" class="btn danger" id="del-box">${t("Slet")}</button>` : "" });
  $("#del-box")?.addEventListener("click", async () => {
    if (await act(() => api(`/api/business/boxes/${b.id}`, { method: "DELETE" }).then(() => true), t("Kassen er slettet"))) {
      $("#modal").hidden = true; $("#modal").innerHTML = ""; renderBusiness(B.path, true);
    }
  });
}

// ---------------------------------------------------------------- print views (label, packing slip)
async function renderPrint(main, kind, id) {
  if (!B.settings) B.settings = await api("/api/business/settings");
  let orders;
  if (kind === "slips") orders = (await api("/api/business/orders?status=ready"));
  else orders = [await api(`/api/business/orders/${id}`)];
  const pages = kind === "label" ? orders.flatMap((o) => labelPages(o)) : orders.map(slipPage);
  main.innerHTML = `<div class="biz-print-bar"><button class="btn primary" id="do-print">${t("Print")}</button>
    <span class="hint">${kind === "label" ? t("Label i 100 × 150 mm (A6). Vælg papirstørrelsen i printerdialogen.") : t("Pakkeseddel i A4.")}</span>
    <span class="spacer"></span><button class="btn" id="back">${t("Luk")}</button></div>
    <div class="biz-sheets ${kind === "label" ? "labels" : "slips"}">${pages.join("") || `<p>${t("Ingen ordrer.")}</p>`}</div>`;
  $("#do-print").onclick = () => window.print();
  $("#back").onclick = () => { if (window.opener) window.close(); else history.back(); };
  let style = document.getElementById("biz-page-size");
  if (!style) { style = document.createElement("style"); style.id = "biz-page-size"; document.head.append(style); }
  style.textContent = kind === "label" ? "@page { size: 100mm 150mm; margin: 0; }" : "@page { size: A4; margin: 14mm; }";
}

function labelPages(o) {
  const n = Math.max(1, o.packages?.length || 0);
  const s = senderLines();
  const to = [o.company, o.customer, o.address, `${o.zip} ${o.city}`.trim(), o.country && o.country !== "Danmark" ? o.country : ""].filter(Boolean);
  return Array.from({ length: n }, (_, i) => `<div class="biz-label">
    <div class="biz-label-from"><span>${t("Afsender")}</span>${s.map(esc).join("<br>") || "&nbsp;"}</div>
    <div class="biz-label-to"><span>${t("Modtager")}</span><div class="biz-label-name">${to.map(esc).join("<br>")}</div>
      ${o.phone ? `<div class="biz-label-phone">${t("Tlf.")} ${esc(o.phone)}</div>` : ""}</div>
    <div class="biz-label-meta"><div><span>${t("Ordre")}</span><b>#${esc(o.number)}</b></div>
      <div><span>${t("Pakke")}</span><b>${i + 1} / ${n}</b></div>
      ${o.packages?.[i]?.weight_g ? `<div><span>${t("Vægt")}</span><b>${num(o.packages[i].weight_g / 1000, 2)} kg</b></div>` : ""}</div>
    <div class="biz-label-code">${code128Svg(String(o.number))}<div>${esc(o.number)}</div></div>
  </div>`);
}

function slipPage(o) {
  const s = senderLines();
  const to = [o.company, o.customer, o.address, `${o.zip} ${o.city}`.trim(), o.country].filter(Boolean);
  return `<div class="biz-slip">
    <div class="biz-slip-head"><div><h1>${t("Pakkeseddel")}</h1><div>${t("Ordre")} <b>#${esc(o.number)}</b> · ${fmtDateTime(o.created_at)}</div></div>
      <div class="biz-slip-from">${s.map(esc).join("<br>")}${B.settings.sender?.email ? `<br>${esc(B.settings.sender.email)}` : ""}</div></div>
    <div class="biz-slip-to"><span>${t("Leveres til")}</span>${to.map(esc).join("<br>")}</div>
    <table><thead><tr><th>${t("Vare")}</th><th>${t("Varenr.")}</th><th class="r">${t("Antal")}</th><th class="r">${t("Pakket")}</th></tr></thead>
      <tbody>${o.lines.map((l) => `<tr><td>${esc(l.name)}</td><td>${esc(l.sku || "")}</td><td class="r">${num(l.qty)}</td><td class="r"><span class="biz-tick"></span></td></tr>`).join("")}</tbody></table>
    ${o.note ? `<p class="biz-slip-note">${esc(o.note)}</p>` : ""}
    <p class="biz-slip-thanks">${t("Tak for din ordre!")}</p>
    <div class="biz-slip-code">${code128Svg(String(o.number))}</div>
  </div>`;
}

// Code 128 (set B) as SVG, so labels can be scanned at the packing table.
const C128 = "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 211232".split(" ");
export function code128Svg(text, height = 50) {
  const vals = [104];
  for (const ch of text) {
    const c = ch.charCodeAt(0);
    vals.push(c >= 32 && c < 128 ? c - 32 : 31); // unsupported characters become "?"
  }
  vals.push(vals.reduce((sum, v, i) => sum + v * (i || 1), 0) % 103);
  const widths = vals.map((v) => C128[v]).join("") + "2331112";
  let x = 10, bars = "";
  [...widths].forEach((w, i) => { if (i % 2 === 0) bars += `<rect x="${x}" y="0" width="${w}" height="${height}"/>`; x += +w; });
  return `<svg class="biz-barcode" viewBox="0 0 ${x + 10} ${height}" preserveAspectRatio="none" role="img" aria-label="${esc(text)}">${bars}</svg>`;
}
