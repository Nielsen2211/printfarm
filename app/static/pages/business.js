// Business module pages: overview, products, production runs, stock, orders, shipping, print views.
// Shown only when the "business" module is switched on (Indstillinger → Funktioner).
import "../lang/da/business.js";
import { registerPage } from "../router.js";
import { $, esc, api, toast, act, confirmModal, icon, pageHead, emptyState, deferWhileTouching } from "../ui.js";
import { t, LOCALE } from "../i18n.js";
import { withSymbol, currencySelect } from "../money.js";
import { onMessage } from "../store.js";
import { registerSetupStep } from "../setup.js";
import { renderCalc, renderDocs, renderDoc, salesOverview, orderInvoiceButton } from "../business-sales.js";
import { renderCalendar, loadCapacity, runDates, orderDate, statePill, fmtWhen } from "../business-capacity.js";

export const B = { settings: null, path: "", el: null, queue: null, library: undefined, hold: false };

const PAGES = [
  ["", "Overview", "home"],
  ["calc", "Price calculator", "sparkles"],
  ["quotes", "Quotes & invoices", "edit"],
  ["products", "Products", "box"],
  ["runs", "Production", "layers"],
  ["calendar", "Calendar", "clock"],
  ["stock", "Stock", "grid"],
  ["orders", "Orders", "edit"],
  ["shipping", "Shipping", "upload"],
];

// ---------------------------------------------------------------- formatting
export const cur = () => B.settings?.currency || "kr";
export const num = (v, d = 0) => Number(v || 0).toLocaleString(LOCALE, { minimumFractionDigits: 0, maximumFractionDigits: d });
export const money = (v) => withSymbol(Number(v || 0).toLocaleString(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 }), esc(cur()));
const fmtDate = (ts) => ts ? new Date(ts * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short" }) : "";
const fmtDateTime = (ts) => ts ? new Date(ts * 1000).toLocaleString(LOCALE, { dateStyle: "short", timeStyle: "short" }) : "";
export const fmtDay = (s) => s ? new Date(s + "T12:00").toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" }) : "";
export const today = () => new Date().toISOString().slice(0, 10);
function fmtEta(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), now = new Date();
  const days = Math.round((new Date(d.toDateString()) - new Date(now.toDateString())) / 86400000);
  const clock = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  if (days === 0) return `${t("today")} ${clock}`;
  if (days === 1) return `${t("tomorrow")} ${clock}`;
  if (days < 7) return d.toLocaleDateString(LOCALE, { weekday: "long" }) + ` ${clock}`;
  return d.toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
}
const plural = (n, one, many) => `${num(n)} ${n === 1 ? t(one) : t(many)}`;

const ORDER_STATE = {
  waiting: ["paused", "Missing items", "clock"],
  ready: ["printing", "Ready to pack", "box"],
  packed: ["success", "Packed", "check"],
  shipped: ["offline", "Shipped", "upload"],
  cancelled: ["cancelled", "Cancelled", "x"],
};
const RUN_STATE = {
  planned: ["offline", "Planned", "clock"],
  active: ["printing", "In progress", "play"],
  paused: ["paused", "Paused", "pause"],
  done: ["success", "Finished", "check"],
  cancelled: ["cancelled", "Cancelled", "x"],
};
export const pill = ([cls, label, ic]) => `<span class="badge st-${cls}">${icon(ic)}${t(label)}</span>`;

// ---------------------------------------------------------------- pages
// Redraw the open page when business data changes elsewhere, unless the user is typing or a dialog is open.
let refreshTimer;
function scheduleRefresh() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    if (!B.el?.isConnected || !$("#modal").hidden || B.hold) return;
    const a = document.activeElement;
    if (a && B.el.contains(a) && ["INPUT", "SELECT", "TEXTAREA"].includes(a.tagName)) return;
    refresh();
  }, 400);
}
export const refresh = () => renderBusiness(B.path, true);

registerPage({
  id: "business-print", nav: false, bare: true, order: 59, module: "business",
  match: /^business\/print\/(label|slip|slips)\/(\d+)$/,
  render(main, [kind, id]) { renderPrint(main, kind, +id); },
});

registerPage({
  id: "business", title: "Business", icon: "box", order: 60, module: "business",
  match: /^business(?:\/(.*))?$/,
  render(main, [path]) {
    main.innerHTML = `<nav class="segmented biz-tabs" aria-label="${t("Business")}"></nav><div id="biz-page"></div>`;
    B.el = $("#biz-page", main);
    renderBusiness(path || "");
    const off = onMessage("business.update", deferWhileTouching(scheduleRefresh));
    return () => { off(); B.el = null; };
  },
});

function drawTabs() {
  const nav = $(".biz-tabs");
  if (!nav) return;
  const sub = B.path.split("/")[0];
  nav.innerHTML = PAGES.map(([p, label, ic]) => `<button type="button" data-p="${p}" aria-pressed="${sub === p}">${icon(ic)}<span>${t(label)}</span></button>`).join("");
  nav.querySelectorAll("button").forEach((b) => b.onclick = () => { location.hash = `#/business${b.dataset.p ? "/" + b.dataset.p : ""}`; });
}

async function renderBusiness(path = "", quiet = false) {
  B.path = path;
  const main = B.el;
  if (!main) return;
  drawTabs();
  if (!B.settings) B.settings = await api("/api/business/settings").catch(() => null);
  if (!quiet) main.innerHTML = `<div class="empty"><span class="spinner"></span></div>`;
  const [page, id] = path.split("/");
  try {
    B.hold = false;
    if (page === "calc") await renderCalc(main, id, path.split("/")[2]);
    else if (page === "quotes") await (id && /^\d+$/.test(id) ? renderDoc(main, +id) : renderDocs(main, id));
    else if (page === "products") await (id ? renderProductPage(main, +id) : renderProducts(main));
    else if (page === "runs") await renderRuns(main);
    else if (page === "calendar") await renderCalendar(main);
    else if (page === "stock") await renderStock(main);
    else if (page === "orders") await (id === "new" ? orderForm(null) : id ? renderOrder(main, +id) : renderOrders(main));
    else if (page === "shipping") await renderShipping(main);
    else await renderOverview(main);
  } catch (e) {
    main.innerHTML = `<div class="panel">${emptyState({ art: "alert", title: e.message, actions: `<a class="btn" href="#/business">${t("To the overview")}</a>` })}</div>`;
  }
}

async function loadQueueInfo() {
  if (B.library === undefined) {
    B.library = await api("/api/library/files").catch(() => null);
  }
  return B.library;
}

// ---------------------------------------------------------------- modal form helper
// Shows a form in the shared modal. onSubmit(values, form) returns truthy to close.
export function formModal(title, body, onSubmit, { wide = false, okLabel = t("Save"), extraButtons = "" } = {}) {
  const m = $("#modal");
  m.innerHTML = `<form class="modal ${wide ? "biz-wide" : ""}" role="dialog" aria-modal="true" novalidate>
    <div class="biz-modal-head"><h2>${esc(title)}</h2><button type="button" class="close" data-x aria-label="${t("Close")}">×</button></div>
    <div class="form">${body}</div>
    <div class="btn-row">${extraButtons}<span class="spacer"></span><button type="button" class="btn ghost" data-x>${t("Cancel")}</button>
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

export function values(form) {
  const out = {};
  form.querySelectorAll("[name]").forEach((el) => {
    if (el.type === "checkbox") out[el.name] = el.checked;
    else if (el.type === "number") out[el.name] = el.value === "" ? null : Number(el.value);
    else out[el.name] = el.value.trim();
  });
  return out;
}

/** The home country is left off address labels. */
const isHome = (c) => ["danmark", "denmark", "dk"].includes(String(c || "").trim().toLowerCase());
export const field = (name, label, { type = "text", value = "", hint = "", attrs = "", unit = "" } = {}) =>
  `<div class="field"><label for="f-${name}">${label}</label>
    <div class="${unit ? "biz-unit" : "biz-in"}"><input id="f-${name}" name="${name}" type="${type}" value="${esc(value ?? "")}" ${attrs}>${unit ? `<span>${unit}</span>` : ""}</div>
    ${hint ? `<span class="hint">${hint}</span>` : ""}</div>`;

// ---------------------------------------------------------------- overview
async function renderOverview(main) {
  const [ov, products, boxes, cap] = await Promise.all([api("/api/business/overview"), api("/api/business/products"),
    api("/api/business/boxes"), loadCapacity(1)]);
  ov.runs = runDates(cap, ov.runs);
  const s = B.settings;
  const steps = [
    [products.length > 0, t("Create your first product"), "#/business/products", t("E.g. a hook or a figure, with how many fit on a plate.")],
    [boxes.length > 0, t("Add the boxes you ship in"), "#/business/shipping", t("Then Spoolmill can work out which boxes an order goes in.")],
    [!!s.sender?.name, t("Enter your sender address"), "#settings", t("It goes on address labels.")],
    [ov.runs.length > 0 || ov.stock_units > 0, t("Start a production run or count your stock"), "#/business/runs", t("E.g. 500 pcs. It counts up by itself as prints finish.")],
  ];
  const done = steps.filter((x) => x[0]).length;
  const next = steps.find((x) => !x[0]);
  const orders = [...ov.late_orders.filter((o) => o.state !== "packed"), ...ov.to_pack, ...ov.waiting].filter((o, i, a) => a.findIndex((x) => x.id === o.id) === i);
  main.innerHTML = pageHead(t("Business"), t("Orders, stock and shipping."), `
      <button class="btn ghost icon-only" id="biz-settings" title="${t("Settings")}" aria-label="${t("Settings")}">${icon("settings")}</button>
      <a class="btn" href="#/business/orders/new">${icon("plus")}${t("New order")}</a>
      <button class="btn primary" id="new-run">${icon("plus")}${t("New production run")}</button>`) + `
    ${next ? `<a class="biz-nextstep" href="${next[2]}" ${next[2] === "#settings" ? 'data-settings="1"' : ""}>
      <span class="biz-nextstep-n">${t("{n} of {m}", { n: done, m: steps.length })}</span>
      <span><strong>${next[1]}</strong><span class="hint">${next[3]}</span></span>${icon("chevron")}</a>` : ""}
    ${cap?.at_risk ? `<a class="biz-nextstep cap-risk" href="#/business/calendar">${icon("alert")}
      <span><strong>${cap.at_risk === 1 ? t("1 delivery won't make its deadline") : t("{n} deliveries won't make their deadline", { n: cap.at_risk })}</strong>
      <span class="hint">${t("See the capacity calendar.")}</span></span>${icon("chevron")}</a>` : ""}
    <section class="stats biz-gap">
      ${statCard(t("In production"), ov.runs.length, ov.runs.length ? t("{n} pcs missing", { n: num(ov.runs.reduce((a, r) => a + r.remaining, 0)) }) : "", "#/business/runs", "printing", "layers")}
      ${statCard(t("Ready to pack"), ov.to_pack.length, ov.waiting.length ? t("{n} waiting for items", { n: ov.waiting.length }) : "", "#/business/shipping", "success", "box")}
      ${statCard(t("Ready to ship"), ov.to_ship.length, "", "#/business/shipping", "ready", "upload")}
      ${statCard(t("Low stock"), ov.low_stock.length, ov.low_stock.slice(0, 2).map((p) => esc(p.name)).join(", "), "#/business/stock", ov.low_stock.length ? "paused" : "ready", "alert")}
    </section>
    <div class="biz-cols">
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Production runs")}</h2><a href="#/business/runs">${t("See all")}</a></div>
        ${ov.runs.length ? ov.runs.slice(0, 6).map(runRow).join("") : `<p class="hint biz-pad">${t("No runs in progress.")}</p>`}
      </section>
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Orders waiting")}</h2><a href="#/business/orders">${t("See all")}</a></div>
        ${orders.slice(0, 8).map(orderRow).join("") || `<p class="hint biz-pad">${t("No open orders.")}</p>`}
      </section>
    </div>
    <p class="biz-facts" id="biz-sales" hidden></p>
    <p class="biz-facts"><span>${t("Last 7 days")}</span>
      <span><b>${plural(ov.produced_week, "pcs", "pcs")}</b> ${t("produced")}</span>
      <span><b>${plural(ov.shipped_week, "order", "orders")}</b> ${t("shipped")}</span>
      <span><b>${plural(ov.stock_units, "pcs", "pcs")}</b> ${t("in stock")} (${money(ov.stock_value)})</span>
      <span><b>${num(ov.scrap_pct, 1)} %</b> ${t("scrapped")}</span></p>`;
  $("#new-run").onclick = () => runForm();
  $("#biz-settings").onclick = settingsForm;
  salesOverview($("#biz-sales", main));
  main.querySelectorAll("[data-settings]").forEach((a) => a.onclick = (e) => { e.preventDefault(); settingsForm(); });
  bindRunRows(main);
}

export const statCard = (label, value, sub, href, cls, ic) => `<a class="card stat hover st-${cls} biz-stat" href="${href}">
  <span class="si">${icon(ic)}</span><span><span class="v">${num(value)}</span><span class="l">${label}</span>${sub ? `<span class="hint">${sub}</span>` : ""}</span></a>`;

function runRow(r) {
  return `<div class="biz-run" data-run="${r.id}">
    <div class="biz-run-top"><strong>${esc(r.product_name)}</strong>${r.status !== "active" ? pill(RUN_STATE[r.status]) : ""}
      <span class="spacer"></span><span class="biz-count"><b>${num(r.good)}</b> / ${num(r.target)}</span></div>
    <div class="bar st-${r.late ? "paused" : "printing"}"><i style="width:${r.progress}%"></i></div>
    <div class="biz-run-meta hint">${plural(r.plates_left, "plate left", "plates left")}
      ${r.eta ? ` · ${t("done approx.")} ${fmtEta(r.eta)}` : ""}${r.due_date ? ` · ${t("deadline")} ${fmtDay(r.due_date)}` : ""}
      ${r.late ? ` · <span class="biz-warn">${t("misses deadline")}</span>` : ""}
      <button class="btn sm biz-plate" data-plate="${r.id}" data-upp="${r.units_per_plate}" title="${t("Record a finished plate ({n} pcs)", { n: r.units_per_plate })}">${icon("plus")}${t("1 plate")}</button></div>
  </div>`;
}

function bindRunRows(el) {
  el.querySelectorAll("[data-plate]").forEach((b) => b.onclick = async (e) => {
    e.stopPropagation();
    const r = await act(() => api(`/api/business/runs/${b.dataset.plate}/register`, { method: "POST", body: { good: +b.dataset.upp, plates_ok: 1 } }));
    if (r) { toast(t("{n} pcs added to stock", { n: r.units_per_plate })); refresh(); }
  });
  el.querySelectorAll(".biz-run[data-run]").forEach((row) => row.onclick = () => runDetails(+row.dataset.run));
}

function orderRow(o) {
  const late = o.due_date && o.due_date < today() && ["waiting", "ready"].includes(o.state);
  return `<a class="biz-order" href="#/business/orders/${o.id}">
    <span class="biz-order-no">#${esc(o.number)}</span>
    <span class="biz-order-who">${esc(o.customer || o.company || t("Untitled"))}<span class="hint">${plural(o.units, "item", "items")}${o.channel ? ` · ${esc(o.channel)}` : ""}</span></span>
    <span class="spacer"></span>${late ? `<span class="biz-warn">${t("late")}</span>` : o.due_date ? `<span class="hint">${fmtDay(o.due_date)}</span>` : ""}
    ${pill(ORDER_STATE[o.state])}</a>`;
}

// ---------------------------------------------------------------- settings
function settingsForm() {
  const s = B.settings, snd = s.sender || {};
  formModal(t("Business settings"), `
    <h3 class="biz-sub">${t("Sender (on labels)")}</h3>
    ${field("s_name", t("Name / company"), { value: snd.name, attrs: `placeholder="${esc(t("My Print Farm Ltd"))}"` })}
    ${field("s_address", t("Address"), { value: snd.address })}
    <div class="two">${field("s_zip", t("Postcode"), { value: snd.zip })}${field("s_city", t("City"), { value: snd.city })}</div>
    <div class="two">${field("s_phone", t("Phone"), { value: snd.phone })}${field("s_email", t("Email"), { value: snd.email, type: "email" })}</div>
    <h3 class="biz-sub">${t("Orders and prices")}</h3>
    <div class="two">${field("order_prefix", t("Order number starts with"), { value: s.order_prefix, hint: t("E.g. \"PF-\". Can be empty.") })}
      ${field("next_order_number", t("Next order number"), { type: "number", value: s.next_order_number, attrs: 'min="1"' })}</div>
    <div class="two">${field("filament_price_per_kg", t("Filament price"), { type: "number", value: s.filament_price_per_kg, attrs: 'min="0" step="any"', unit: `${esc(cur())}/kg`, hint: t("Used to work out cost price if a product doesn't have its own.") })}
      <div class="field"><label for="currency">${t("Currency")}</label>${currencySelect("currency", s.currency_code)}<span class="hint">${t("Used for every price in Spoolmill.")}</span></div></div>
    <p class="hint">${t("The business part is turned on and off under")} <a href="#/settings">${t("Settings → Features")}</a>. ${t("Your data stays.")}</p>`,
  async (v) => {
    const body = {
      order_prefix: v.order_prefix, next_order_number: v.next_order_number || 1,
      filament_price_per_kg: v.filament_price_per_kg ?? 0, currency: v.currency,
      sender: { name: v.s_name, address: v.s_address, zip: v.s_zip, city: v.s_city, phone: v.s_phone, email: v.s_email },
    };
    const s2 = await act(() => api("/api/business/settings", { method: "PUT", body }), t("Saved"));
    if (!s2) return false;
    B.settings = s2; refresh();
    return true;
  }, { wide: true });
}

// ---------------------------------------------------------------- products
async function renderProducts(main) {
  const list = await api("/api/business/products?archived=true");
  const active = list.filter((p) => !p.archived), archived = list.filter((p) => p.archived);
  main.innerHTML = `<div class="page-head"><h1>${t("Products")}</h1><span class="spacer"></span>
    <button class="btn primary" id="new-prod">${icon("plus")}${t("New product")}</button></div>
    ${active.length ? `<div class="panel biz-table"><table><thead><tr><th>${t("Product")}</th><th class="r">${t("Per plate")}</th>
      <th class="r">${t("Time per piece")}</th><th class="r">${t("Price")}</th><th class="r">${t("Contribution margin")}</th><th class="r">${t("Available")}</th></tr></thead><tbody>
      ${active.map((p) => `<tr data-id="${p.id}" class="click"><td><strong>${esc(p.name)}</strong> ${p.sku ? `<span class="tag">${esc(p.sku)}</span>` : ""}
        ${!p.has_size ? `<div class="hint">${t("Missing size for box calculation")}</div>` : ""}</td>
        <td class="r num">${num(p.units_per_plate)} ${t("pcs")}</td>
        <td class="r num">${p.minutes_per_unit ? `${num(p.minutes_per_unit, 1)} ${t("min")}` : "–"}</td>
        <td class="r num">${p.price ? money(p.price) : "–"}</td>
        <td class="r num">${p.margin_per_unit != null ? money(p.margin_per_unit) : "–"}</td>
        <td class="r num ${p.low ? "biz-warn" : ""}">${num(p.available)}${p.in_production ? ` <span class="hint">+${num(p.in_production)}</span>` : ""}</td></tr>`).join("")}
      </tbody></table></div>` : `<div class="panel empty"><div class="empty-art">${icon("box")}</div><h2>${t("No products yet")}</h2>
      <p>${t("A product is what you sell. Say how many fit on a plate, and Spoolmill works out time, price and stock for you.")}</p>
      <button class="btn primary" id="new-prod2">${icon("plus")}${t("Create your first product")}</button></div>`}
    ${archived.length ? `<details class="biz-archived"><summary>${t("Archived products")} (${archived.length})</summary>
      <div class="panel biz-table"><table><tbody>${archived.map((p) => `<tr data-id="${p.id}" class="click"><td>${esc(p.name)}</td><td class="r num">${num(p.on_hand)} ${t("in stock")}</td></tr>`).join("")}</tbody></table></div></details>` : ""}`;
  main.querySelectorAll("#new-prod,#new-prod2").forEach((b) => b.onclick = () => productForm(null));
  main.querySelectorAll("tr[data-id]").forEach((tr) => tr.onclick = () => { location.hash = `#/business/products/${tr.dataset.id}`; });
}

async function productForm(p) {
  const lib = await loadQueueInfo();
  const fileField = lib ? `<div class="field"><label for="f-file_id">${t("Print file")}</label>
      <select id="f-file_id" name="file_id"><option value="">${t("None chosen")}</option>
      ${lib.map((f) => `<option value="${f.id}" ${p?.file_id === f.id ? "selected" : ""}>${esc(f.name || f.filename)}</option>`).join("")}</select>
      <span class="hint">${t("The file from the file library. Used when the run is sent to the print queue.")}</span></div>` : "";
  const hours = p ? Math.floor(p.plate_minutes / 60) : "", mins = p ? Math.round(p.plate_minutes % 60) : "";
  formModal(p ? t("Edit {name}", { name: p.name }) : t("New product"), `
    <div class="two">${field("name", t("Name"), { value: p?.name, attrs: `required maxlength="100" placeholder="${esc(t("Cable holder"))}"` })}
      ${field("sku", t("SKU"), { value: p?.sku, attrs: 'maxlength="40" placeholder="KH-01"', hint: t("Optional") })}</div>
    <h3 class="biz-sub">${t("Print")}</h3>
    ${fileField}
    ${field("file_match", t("File name of the print"), { value: p?.file_match, attrs: 'placeholder="kabelholder.3mf"', hint: t("When a print with this name finishes, it counts towards the production run. Without the file extension is fine too.") })}
    <div class="biz-three">${field("units_per_plate", t("Pcs per plate"), { type: "number", value: p?.units_per_plate ?? 1, attrs: 'required min="1"' })}
      <div class="field"><label>${t("Print time per plate")}</label><div class="biz-time">
        <div class="biz-unit"><input name="h" type="number" min="0" value="${hours}" placeholder="0" aria-label="${t("Hours")}"><span>${t("h")}</span></div>
        <div class="biz-unit"><input name="m" type="number" min="0" max="59" value="${mins}" placeholder="0" aria-label="${t("Minutes")}"><span>${t("min")}</span></div></div></div>
      ${field("filament_g", t("Filament per plate"), { type: "number", value: p?.filament_g || "", attrs: 'min="0" step="any" placeholder="0"', unit: "g" })}</div>
    <h3 class="biz-sub">${t("Price")}</h3>
    <div class="two">${field("price", t("Sales price per piece"), { type: "number", value: p?.price || "", attrs: 'min="0" step="any" placeholder="0"', unit: esc(cur()) })}
      ${field("unit_cost", t("Cost price per piece"), { type: "number", value: p?.unit_cost ?? "", attrs: 'min="0" step="any"', unit: esc(cur()), hint: t("Empty: worked out from the filament.") })}</div>
    <h3 class="biz-sub">${t("Packing")}</h3>
    <div class="biz-three">${field("length_mm", t("Length"), { type: "number", value: p?.length_mm || "", attrs: 'min="0" step="any"', unit: "mm" })}
      ${field("width_mm", t("Width"), { type: "number", value: p?.width_mm || "", attrs: 'min="0" step="any"', unit: "mm" })}
      ${field("height_mm", t("Height"), { type: "number", value: p?.height_mm || "", attrs: 'min="0" step="any"', unit: "mm" })}</div>
    <div class="two">${field("weight_g", t("Weight per piece, packed"), { type: "number", value: p?.weight_g || "", attrs: 'min="0" step="any"', unit: "g" })}
      ${field("min_stock", t("Minimum in stock"), { type: "number", value: p?.min_stock || "", attrs: 'min="0"', hint: t("You're told when stock goes below this.") })}</div>
    <span class="hint">${t("Size and weight of one unit as it lies in the box (with bag or wrapping). Used for box calculation.")}</span>
    <div class="field"><label for="f-notes">${t("Notes")}</label><textarea id="f-notes" name="notes" rows="2" maxlength="2000">${esc(p?.notes || "")}</textarea></div>
    ${p ? `<label class="biz-check"><input type="checkbox" name="archived" ${p.archived ? "checked" : ""}> ${t("Archive (no longer sold)")}</label>` : ""}`,
  async (v) => {
    const body = { ...v, plate_minutes: (v.h || 0) * 60 + (v.m || 0), file_id: v.file_id ? +v.file_id : null };
    delete body.h; delete body.m;
    for (const k of ["filament_g", "price", "weight_g", "length_mm", "width_mm", "height_mm", "min_stock"]) body[k] = body[k] ?? 0;
    body.archived = !!body.archived;
    const r = await act(() => api(p ? `/api/business/products/${p.id}` : "/api/business/products", { method: p ? "PUT" : "POST", body }),
      p ? t("Saved") : t("Product created"));
    if (!r) return false;
    if (!p) location.hash = `#/business/products/${r.id}`; else refresh();
    return true;
  }, { wide: true, okLabel: p ? t("Save") : t("Create product") });
}

async function renderProductPage(main, id) {
  const [p, runs, moves] = await Promise.all([api(`/api/business/products/${id}`), api(`/api/business/runs?product_id=${id}`),
    api(`/api/business/stock/moves?product_id=${id}&limit=50`)]);
  main.innerHTML = `<div class="page-head"><a class="btn sm" href="#/business/products">← ${t("Products")}</a>
      <h1>${esc(p.name)}</h1>${p.sku ? `<span class="tag">${esc(p.sku)}</span>` : ""}${p.archived ? `<span class="tag">${t("Archived")}</span>` : ""}
      <span class="spacer"></span><a class="btn" href="#/business/calc/product/${p.id}">${icon("sparkles")}${t("Price for a customer")}</a>
      <button class="btn" id="edit">${t("Edit")}</button>
      <button class="btn primary" id="run">${icon("plus")}${t("Production run")}</button></div>
    <p class="biz-facts">
      <span><b>${num(p.on_hand)}</b> ${t("in stock")}${p.reserved ? ` · ${t("{n} reserved for orders", { n: num(p.reserved) })}` : ""}</span>
      <span class="${p.low ? "biz-warn" : ""}"><b>${num(p.available)}</b> ${t("available")}${p.min_stock ? ` (${t("minimum {n}", { n: num(p.min_stock) })})` : ""}</span>
      <span><b>${num(p.in_production)}</b> ${t("in production")}</span>
      <span><b>${p.price ? money(p.price) : "–"}</b> ${t("per piece")} · ${t("cost price {c}", { c: money(p.cost_per_unit) })}</span></p>
    <div class="biz-cols">
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Facts")}</h2></div><dl class="kv biz-pad">
        <dt>${t("Pcs per plate")}</dt><dd>${num(p.units_per_plate)}</dd>
        <dt>${t("Print time per plate")}</dt><dd>${p.plate_minutes ? `${Math.floor(p.plate_minutes / 60)} ${t("h")} ${Math.round(p.plate_minutes % 60)} ${t("min")}` : "–"}</dd>
        <dt>${t("Filament per plate")}</dt><dd>${p.filament_g ? `${num(p.filament_g)} g` : "–"}</dd>
        <dt>${t("File name")}</dt><dd>${esc(p.file_match || "–")}</dd>
        <dt>${t("Size (L×W×H)")}</dt><dd>${p.has_size ? `${num(p.length_mm)} × ${num(p.width_mm)} × ${num(p.height_mm)} mm` : "–"}</dd>
        <dt>${t("Packed weight")}</dt><dd>${p.weight_g ? `${num(p.weight_g)} g` : "–"}</dd>
        ${p.margin_per_unit != null ? `<dt>${t("Contribution margin per piece")}</dt><dd>${money(p.margin_per_unit)}</dd>` : ""}
      </dl>${p.notes ? `<p class="biz-pad hint">${esc(p.notes)}</p>` : ""}</section>
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Boxes")}</h2><a href="#/business/shipping">${t("Box sizes")}</a></div>
        ${!p.has_size ? `<p class="hint biz-pad">${t("Enter the product's size to see how many fit in each box.")}</p>`
          : p.boxes.length ? `<dl class="kv biz-pad">${p.boxes.map((b) => `<dt>${esc(b.box_name)}</dt><dd>${b.units ? `${num(b.units)} ${t("pcs")}` : `<span class="hint">${t("doesn't fit")}</span>`}</dd>`).join("")}</dl>`
          : `<p class="hint biz-pad">${t("No boxes created yet.")}</p>`}
      </section>
    </div>
    <div class="biz-cols">
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Production runs")}</h2></div>
        ${runs.length ? runs.slice(0, 8).map(runRow).join("") : `<p class="hint biz-pad">${t("None yet.")}</p>`}</section>
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Stock movements")}</h2><button class="btn sm" id="adjust">${t("Adjust stock")}</button></div>
        ${movesTable(moves, false)}</section>
    </div>`;
  $("#edit").onclick = () => productForm(p);
  $("#run").onclick = () => runForm({ product_id: p.id });
  $("#adjust").onclick = () => adjustForm(p);
  bindRunRows(main);
}

const REASON = { produced: "Produced", adjust: "Adjusted", packed: "Packed for order", unpacked: "Taken out of parcel", scrap: "Scrapped" };
function movesTable(moves, withProduct = true) {
  if (!moves.length) return `<p class="hint biz-pad">${t("No movements yet.")}</p>`;
  return `<table class="biz-moves"><tbody>${moves.map((m) => `<tr>
    <td class="num hint">${fmtDateTime(m.created_at)}</td>
    ${withProduct ? `<td>${esc(m.product_name)}</td>` : ""}
    <td>${t(REASON[m.reason] || m.reason)}${m.order_number ? ` <a href="#/business/orders/${m.order_id}">#${esc(m.order_number)}</a>` : ""}${m.note && m.note !== "Auto" ? ` <span class="hint">${esc(m.note)}</span>` : ""}</td>
    <td class="r num ${m.qty < 0 ? "biz-neg" : "biz-pos"}">${m.qty > 0 ? "+" : ""}${num(m.qty)}</td></tr>`).join("")}</tbody></table>`;
}

function adjustForm(p) {
  formModal(t("Adjust stock: {name}", { name: p.name }), `
    <p class="hint">${t("There are {n} pcs in stock now.", { n: num(p.on_hand) })}</p>
    <div class="biz-seg" role="radiogroup">
      <label><input type="radio" name="mode" value="count" checked> ${t("I've counted")}</label>
      <label><input type="radio" name="mode" value="add"> ${t("Add / subtract")}</label></div>
    ${field("amount", t("Quantity"), { type: "number", value: p.on_hand, attrs: 'required step="1"', hint: t("When counting: the number you counted. Otherwise e.g. 10 or -3.") })}
    ${field("note", t("Note"), { attrs: `maxlength="200" placeholder="${esc(t("E.g. scrapped because of scratches"))}"` })}`,
  async (v, form) => {
    const mode = form.querySelector("input[name=mode]:checked").value;
    const body = mode === "count" ? { set_to: v.amount, note: v.note } : { qty: v.amount, note: v.note };
    const r = await act(() => api(`/api/business/products/${p.id}/stock`, { method: "POST", body }), t("Stock adjusted"));
    if (r) refresh();
    return !!r;
  });
  const m = $("#modal");
  m.querySelectorAll("input[name=mode]").forEach((r) => r.onchange = () => {
    m.querySelector("#f-amount").value = r.value === "count" ? p.on_hand : "";
  });
}

// ---------------------------------------------------------------- production runs
async function renderRuns(main) {
  const [all, ov, cap] = await Promise.all([api("/api/business/runs"), api("/api/business/overview"), loadCapacity(1)]);
  const runs = runDates(cap, all);
  B.queue = ov.queue_available;
  const open = runs.filter((r) => ["active", "paused", "planned"].includes(r.status));
  const closed = runs.filter((r) => !["active", "paused", "planned"].includes(r.status));
  main.innerHTML = `<div class="page-head"><h1>${t("Production")}</h1><span class="spacer"></span>
    <button class="btn primary" id="new-run">${icon("plus")}${t("New production run")}</button></div>
    ${open.length ? `<div class="biz-run-grid">${open.map(runCard).join("")}</div>` : `<div class="panel empty"><div class="empty-art">${icon("box")}</div><h2>${t("No runs in progress")}</h2>
      <p>${t("A production run is a quantity of one product, e.g. 500 hooks. It counts up by itself when a print with the product's file name finishes, and you can also record plates by hand.")}</p>
      <button class="btn primary" id="new-run2">${icon("plus")}${t("Start a run")}</button></div>`}
    ${closed.length ? `<h2 class="biz-h2">${t("Completed")}</h2><div class="panel biz-table"><table><thead><tr><th>${t("Product")}</th><th class="r">${t("Made")}</th>
      <th class="r">${t("Scrapped")}</th><th class="r">${t("Failed plates")}</th><th>${t("Closed on")}</th><th>${t("Status")}</th></tr></thead><tbody>
      ${closed.slice(0, 50).map((r) => `<tr class="click" data-run="${r.id}"><td>${esc(r.product_name)}${r.note ? ` <span class="hint">${esc(r.note)}</span>` : ""}</td>
        <td class="r num">${num(r.good)} / ${num(r.target)}</td><td class="r num">${r.scrap_pct ? `${num(r.scrap_pct, 1)} %` : "–"}</td>
        <td class="r num">${num(r.plates_failed)}</td><td class="num">${fmtDate(r.completed_at)}</td><td>${pill(RUN_STATE[r.status])}</td></tr>`).join("")}
      </tbody></table></div>` : ""}`;
  main.querySelectorAll("#new-run,#new-run2").forEach((b) => b.onclick = () => runForm());
  main.querySelectorAll("[data-run]").forEach((el) => el.onclick = (e) => { if (!e.target.closest("button")) runDetails(+el.dataset.run); });
  main.querySelectorAll("[data-plate]").forEach((b) => b.onclick = async () => {
    const r = await act(() => api(`/api/business/runs/${b.dataset.plate}/register`, { method: "POST", body: { good: +b.dataset.upp, plates_ok: 1 } }));
    if (r) { toast(t("{n} pcs added to stock", { n: r.units_per_plate })); refresh(); }
  });
}

function runCard(r) {
  return `<article class="panel biz-run-card" data-run="${r.id}">
    <div class="biz-run-top"><h3>${esc(r.product_name)}</h3><span class="spacer"></span>${pill(RUN_STATE[r.status])}</div>
    ${r.note ? `<div class="hint">${esc(r.note)}</div>` : ""}
    <div class="biz-big"><b>${num(r.good)}</b><span>/ ${num(r.target)} ${t("pcs")}</span><span class="spacer"></span><span class="biz-pct">${num(r.progress)} %</span></div>
    <div class="bar st-${r.late ? "paused" : r.status === "paused" ? "paused" : "printing"}"><i style="width:${r.progress}%"></i></div>
    <dl class="kv biz-run-kv">
      <dt>${t("Missing")}</dt><dd>${num(r.remaining)} ${t("pcs")} · ${plural(r.plates_left, "plate", "plates")}</dd>
      ${r.eta ? `<dt>${t("Done approx.")}</dt><dd>${r.cal ? `<a href="#/business/calendar">${fmtEta(r.eta)}</a>` : fmtEta(r.eta)}${r.printers > 1 && !r.cal ? ` <span class="hint">(${r.printers} ${t("printers")})</span>` : ""}</dd>` : ""}
      ${r.due_date ? `<dt>${t("Deadline")}</dt><dd class="${r.late ? "biz-warn" : ""}">${fmtDay(r.due_date)}${r.late ? ` · ${t("won't make it")}` : ""}</dd>` : ""}
      ${r.queued ? `<dt>${t("In the print queue")}</dt><dd>${r.queue_printing ? `${r.queue_printing} ${t("printing now")} · ` : ""}${plural(r.queue_remaining, "plate waiting", "plates waiting")}</dd>` : ""}
      ${r.scrap || r.plates_failed ? `<dt>${t("Quality")}</dt><dd>${num(r.scrap)} ${t("scrapped")} · ${plural(r.plates_failed, "failed plate", "failed plates")}</dd>` : ""}
    </dl>
    <div class="btn-row">${r.status !== "paused" ? `<button class="btn sm success" data-plate="${r.id}" data-upp="${r.units_per_plate}">${icon("plus")}${t("1 plate")} (${r.units_per_plate} ${t("pcs")})</button>` : ""}
      <button class="btn sm" data-reg="${r.id}">${t("Record…")}</button></div>
  </article>`;
}

async function runForm(pre = {}) {
  const [products, ov] = await Promise.all([api("/api/business/products"), api("/api/business/overview")]);
  if (!products.length) {
    toast(t("Create a product first"), true);
    location.hash = "#/business/products";
    return;
  }
  const { form } = formModal(t("New production run"), `
    <div class="field"><label for="f-product_id">${t("Product")}</label><select id="f-product_id" name="product_id" required>
      ${products.map((p) => `<option value="${p.id}" ${pre.product_id === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
    <div class="two">${field("target", t("Number of pcs"), { type: "number", value: pre.target || "", attrs: 'required min="1" placeholder="500"' })}
      ${field("printers", t("Printers on the job"), { type: "number", value: 1, attrs: 'min="1"', hint: t("Used to work out the finish date.") })}</div>
    <div class="biz-calc" id="calc"></div>
    <div class="two">${field("due_date", t("Deadline"), { type: "date", value: pre.due_date || "", hint: t("Optional") })}
      ${field("note", t("Note"), { attrs: `maxlength="500" placeholder="${esc(t("E.g. for the Christmas market"))}"` })}</div>
    ${ov.queue_available ? `<label class="biz-check"><input type="checkbox" name="send_to_queue" checked> ${t("Send the plates to the print queue right away")}</label>` : ""}`,
  async (v) => {
    const r = await act(() => api("/api/business/runs", { method: "POST", body: {
      product_id: +v.product_id, target: v.target, printers: v.printers || 1, due_date: v.due_date || null, note: v.note,
      send_to_queue: !!v.send_to_queue } }), t("Production run created"));
    if (!r) return false;
    if (!location.hash.startsWith("#/business/runs")) location.hash = "#/business/runs"; else refresh();
    return true;
  }, { okLabel: t("Start run") });
  const calc = () => {
    const p = products.find((x) => x.id === +form.product_id.value);
    const n = +form.target.value || 0, printers = Math.max(1, +form.printers.value || 1);
    if (!p || !n) { $("#calc").innerHTML = `<span class="hint">${t("Enter a quantity and we'll work out plates and time.")}</span>`; return; }
    const plates = Math.ceil(n / p.units_per_plate), extra = plates * p.units_per_plate - n;
    const hours = plates * p.plate_minutes / 60 / printers;
    $("#calc").innerHTML = `<strong>${plural(plates, "plate", "plates")}</strong> ${t("at {n} pcs", { n: p.units_per_plate })}
      ${extra ? `<span class="hint">(${t("{n} extra on the last plate", { n: extra })})</span>` : ""}
      ${hours ? ` · ${t("approx.")} <strong>${hours >= 24 ? `${num(hours / 24, 1)} ${t("days")}` : `${num(hours, 1)} ${t("hours")}`}</strong> ${printers > 1 ? t("with {n} printers", { n: printers }) : t("on one printer")}` : ""}
      ${p.filament_g ? ` · ${num(plates * p.filament_g / 1000, 1)} kg ${t("filament")}` : ""}
      ${p.available ? `<div class="hint">${t("You already have {n} in stock.", { n: num(p.available) })}</div>` : ""}`;
  };
  ["product_id", "target", "printers"].forEach((k) => form[k].addEventListener("input", calc));
  calc();
}

async function runDetails(id) {
  const r = await api(`/api/business/runs/${id}`);
  const open = ["active", "paused", "planned"].includes(r.status);
  const buttons = [
    open && r.status !== "paused" ? `<button type="button" class="btn" data-st="paused">${t("Pause")}</button>` : "",
    r.status === "paused" || r.status === "planned" ? `<button type="button" class="btn" data-st="active">${t("Start")}</button>` : "",
    open && B.queue !== false && !r.queued ? `<button type="button" class="btn" data-q>${t("Send to print queue")}</button>` : "",
    open ? `<button type="button" class="btn" data-st="done">${t("Finish")}</button>` : `<button type="button" class="btn" data-st="active">${t("Reopen")}</button>`,
    open ? `<button type="button" class="btn danger-ghost" data-st="cancelled">${t("Cancel run")}</button>` : "",
    !r.good && !r.scrap ? `<button type="button" class="btn danger-ghost" data-del>${t("Delete run")}</button>` : "",
  ].join("");
  const { form, close } = formModal(`${r.product_name}: ${num(r.good)} / ${num(r.target)}`, `
    <div class="bar st-printing"><i style="width:${r.progress}%"></i></div>
    <h3 class="biz-sub">${t("Record finished items")}</h3>
    <div class="two">${field("plates", t("Finished plates"), { type: "number", value: "", attrs: 'min="0" placeholder="0"', hint: t("{n} pcs per plate", { n: r.units_per_plate }) })}
      ${field("good", t("Or number of good pcs"), { type: "number", value: "", attrs: 'placeholder="0"', hint: t("A negative number corrects a mistake.") })}</div>
    <div class="two">${field("scrap", t("Scrapped pcs"), { type: "number", value: "", attrs: 'min="0" placeholder="0"' })}
      ${field("failed", t("Failed plates"), { type: "number", value: "", attrs: 'min="0" placeholder="0"' })}</div>
    <h3 class="biz-sub">${t("The run")}</h3>
    <div class="two">${field("target", t("Total number of pcs"), { type: "number", value: r.target, attrs: 'min="1"' })}
      ${field("printers", t("Printers on the job"), { type: "number", value: r.printers, attrs: 'min="1"' })}</div>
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
      body: { target: v.target, printers: v.printers, due_date: v.due_date || null, note: v.note } }), t("Saved"));
    if (ok) refresh();
    return !!ok;
  }, { wide: true });
  form.querySelectorAll("[data-st]").forEach((b) => b.onclick = async () => {
    const st = b.dataset.st;
    if (st === "cancelled" && !(await confirmModal(t("Cancel the run?"), t("What's already made stays in stock. Plates in the print queue are removed."), t("Cancel the run"), true))) return;
    const ok = await act(() => api(`/api/business/runs/${id}`, { method: "PATCH", body: { status: st } }), t("Saved"));
    if (ok) { close(); refresh(); }
  });
  form.querySelector("[data-q]")?.addEventListener("click", async () => {
    const ok = await act(() => api(`/api/business/runs/${id}/queue`, { method: "POST", body: {} }), t("Sent to the print queue"));
    if (ok) { close(); refresh(); }
  });
  form.querySelector("[data-del]")?.addEventListener("click", async () => {
    const ok = await act(() => api(`/api/business/runs/${id}`, { method: "DELETE" }).then(() => true), t("The run was deleted"));
    if (ok) { close(); refresh(); }
  });
}
document.addEventListener("click", (e) => {
  const b = e.target.closest?.("[data-reg]");
  if (b) { e.stopPropagation(); runDetails(+b.dataset.reg); }
}, true);

// ---------------------------------------------------------------- stock
async function renderStock(main) {
  const [list, moves] = await Promise.all([api("/api/business/products"), api("/api/business/stock/moves?limit=60")]);
  main.innerHTML = `<div class="page-head"><h1>${t("Stock")}</h1><span class="spacer"></span>
    <span class="hint">${t("Finished goods, ready to sell")}</span></div>
    ${list.length ? `<div class="panel biz-table"><table><thead><tr><th>${t("Product")}</th><th class="r">${t("In stock")}</th>
      <th class="r">${t("Reserved")}</th><th class="r">${t("Available")}</th><th class="r">${t("On the way")}</th><th class="r">${t("Minimum")}</th><th></th></tr></thead><tbody>
      ${list.map((p) => `<tr><td><a href="#/business/products/${p.id}"><strong>${esc(p.name)}</strong></a>${p.low ? ` <span class="badge st-paused">${t("Low")}</span>` : ""}</td>
        <td class="r num biz-strong">${num(p.on_hand)}</td><td class="r num">${p.reserved ? num(p.reserved) : "–"}</td>
        <td class="r num ${p.available < 0 ? "biz-warn" : ""}">${num(p.available)}</td>
        <td class="r num">${p.in_production ? num(p.in_production) : "–"}</td><td class="r num">${p.min_stock ? num(p.min_stock) : "–"}</td>
        <td class="r"><button class="btn sm" data-adj="${p.id}">${t("Adjust")}</button>
          ${p.low ? `<button class="btn sm" data-refill="${p.id}" data-n="${Math.max(p.min_stock * 2 - p.projected, p.units_per_plate)}">${t("Produce")}</button>` : ""}</td></tr>`).join("")}
      </tbody></table></div>
      <p class="hint biz-legend">${t("Reserved = sold to open orders, not packed yet. On the way = missing in active production runs.")}</p>
      <h2 class="biz-h2">${t("Recent movements")}</h2><div class="panel biz-table">${movesTable(moves)}</div>`
    : `<div class="panel empty"><div class="empty-art">${icon("box")}</div><h2>${t("Stock is empty")}</h2><p>${t("Create a product first. Stock is filled by production runs, or you can count it by hand.")}</p>
      <a class="btn primary" href="#/business/products">${t("Go to products")}</a></div>`}`;
  main.querySelectorAll("[data-adj]").forEach((b) => b.onclick = () => adjustForm(list.find((p) => p.id === +b.dataset.adj)));
  main.querySelectorAll("[data-refill]").forEach((b) => b.onclick = () => runForm({ product_id: +b.dataset.refill, target: +b.dataset.n }));
}

// ---------------------------------------------------------------- orders
const ORDER_FILTERS = [
  ["active", "Active"], ["waiting", "Missing items"], ["ready", "Ready to pack"], ["packed", "Packed"],
  ["shipped", "Shipped"], ["cancelled", "Cancelled"], ["", "All"],
];
let orderFilter = "active";
async function renderOrders(main) {
  const all = await api("/api/business/orders");
  const match = (o, f) => !f || (f === "active" ? ["waiting", "ready", "packed"].includes(o.state) : o.state === f);
  const list = all.filter((o) => match(o, orderFilter));
  main.innerHTML = `<div class="page-head"><h1>${t("Orders")}</h1><span class="spacer"></span>
    <a class="btn primary" href="#/business/orders/new">${icon("plus")}${t("New order")}</a></div>
    <div class="toolbar">${ORDER_FILTERS.map(([k, label]) => `<button class="chip" data-f="${k}" aria-pressed="${orderFilter === k}">${t(label)}<span class="n">${all.filter((o) => match(o, k)).length}</span></button>`).join("")}</div>
    ${list.length ? `<div class="panel biz-table"><table><thead><tr><th>${t("Order")}</th><th>${t("Customer")}</th><th>${t("Items")}</th>
      <th class="r">${t("Amount")}</th><th>${t("Deadline")}</th><th>${t("Status")}</th></tr></thead><tbody>
      ${list.map((o) => `<tr class="click" data-id="${o.id}"><td><strong>#${esc(o.number)}</strong>${o.channel ? `<div class="hint">${esc(o.channel)}</div>` : ""}</td>
        <td>${esc(o.customer || o.company || "–")}${o.city ? `<div class="hint">${esc(o.zip)} ${esc(o.city)}</div>` : ""}</td>
        <td>${o.lines.map((l) => `${num(l.qty)} × ${esc(l.name)}`).join("<br>")}</td>
        <td class="r num">${money(o.total)}</td>
        <td class="num ${o.due_date && o.due_date < today() && ["waiting", "ready"].includes(o.state) ? "biz-warn" : ""}">${o.due_date ? fmtDay(o.due_date) : "–"}</td>
        <td>${pill(ORDER_STATE[o.state])}${o.state === "waiting" ? `<div class="hint">${t("{n} pcs missing", { n: num(o.missing_units) })}</div>` : ""}</td></tr>`).join("")}
      </tbody></table></div>`
    : `<div class="panel empty"><div class="empty-art">${icon("edit")}</div>${all.length ? `<p>${t("No orders in this view.")}</p>` : `<h2>${t("No orders yet")}</h2>
      <p>${t("Enter your orders here, e.g. from Etsy, your web shop or a market. Spoolmill checks whether the items are in stock and tells you what to produce.")}</p>
      <a class="btn primary" href="#/business/orders/new">${icon("plus")}${t("Create first order")}</a>`}</div>`}`;
  main.querySelectorAll("[data-f]").forEach((c) => c.onclick = () => { orderFilter = c.dataset.f; renderOrders(main); });
  main.querySelectorAll("tr[data-id]").forEach((tr) => tr.onclick = () => { location.hash = `#/business/orders/${tr.dataset.id}`; });
}

async function orderForm(o) {
  const products = (await api("/api/business/products")).filter((p) => !p.archived || o?.lines.some((l) => l.product_id === p.id));
  if (!products.length) {
    toast(t("Create a product first"), true);
    location.hash = "#/business/products";
    return;
  }
  const lineRow = (l = {}) => `<div class="biz-line">
    <select name="lp" aria-label="${t("Product")}">${products.map((p) => `<option value="${p.id}" data-price="${p.price}" ${l.product_id === p.id ? "selected" : ""}>${esc(p.name)}${p.available > 0 ? ` (${num(p.available)} ${t("in stock")})` : ""}</option>`).join("")}</select>
    <div class="biz-unit"><input name="lq" type="number" min="1" value="${l.qty || 1}" aria-label="${t("Quantity")}"><span>${t("pcs")}</span></div>
    <div class="biz-unit"><input name="lu" type="number" min="0" step="any" value="${l.unit_price ?? products[0].price}" aria-label="${t("Price per piece")}"><span>${esc(cur())}</span></div>
    <button type="button" class="btn sm" data-rm aria-label="${t("Remove")}">×</button></div>`;
  const editable = !o || o.status === "open";
  const { form, close } = formModal(o ? t("Edit order #{n}", { n: o.number }) : t("New order"), `
    <h3 class="biz-sub">${t("Items")}</h3>
    <div id="lines">${(o?.lines.length ? o.lines : [{}]).map(lineRow).join("")}</div>
    ${editable ? `<div><button type="button" class="btn sm" id="add-line">${icon("plus")}${t("Add item")}</button></div>` : `<p class="hint">${t("Items can't be changed once the order is packed.")}</p>`}
    <h3 class="biz-sub">${t("Customer")}</h3>
    <div class="two">${field("customer", t("Name"), { value: o?.customer, attrs: 'maxlength="120"' })}${field("company", t("Company"), { value: o?.company, attrs: 'maxlength="120"', hint: t("Optional") })}</div>
    ${field("address", t("Address"), { value: o?.address, attrs: 'maxlength="300"' })}
    <div class="biz-three">${field("zip", t("Postcode"), { value: o?.zip, attrs: 'maxlength="20"' })}${field("city", t("City"), { value: o?.city, attrs: 'maxlength="80"' })}
      ${field("country", t("Country"), { value: o?.country ?? t("Denmark"), attrs: 'maxlength="60"' })}</div>
    <div class="two">${field("email", t("Email"), { value: o?.email, type: "email", attrs: 'maxlength="120"' })}${field("phone", t("Phone"), { value: o?.phone, attrs: 'maxlength="40"' })}</div>
    <h3 class="biz-sub">${t("Order")}</h3>
    <div class="biz-three">${field("number", t("Order number"), { value: o?.number, attrs: 'maxlength="40"', hint: o ? "" : t("Empty: next number ({n})", { n: `${B.settings.order_prefix}${B.settings.next_order_number}` }) })}
      ${field("channel", t("Channel"), { value: o?.channel, attrs: 'maxlength="40" list="biz-channels" placeholder="Etsy, webshop…"' })}
      ${field("due_date", t("Ship by"), { type: "date", value: o?.due_date || "" })}</div>
    <datalist id="biz-channels"><option value="Etsy"><option value="Webshop"><option value="Shopify"><option value="${esc(t("Market"))}"><option value="${esc(t("Direct"))}"></datalist>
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
      o ? t("Saved") : t("Order created"));
    if (!r) return false;
    if (!o) {
      B.settings = await api("/api/business/settings");
      location.hash = `#/business/orders/${r.id}`;
    } else refresh();
    return true;
  }, { wide: true, okLabel: o ? t("Save") : t("Create order") });
  if (!o) {
    // came from #/business/orders/new: go back to the list if the dialog is closed without saving
    const m = $("#modal");
    const obs = new MutationObserver(() => {
      if (m.hidden) { obs.disconnect(); if (location.hash === "#/business/orders/new") location.hash = "#/business/orders"; }
    });
    obs.observe(m, { attributes: true, attributeFilter: ["hidden"] });
    if (location.hash === "#/business/orders/new") renderOrders(B.el);
  }
  const total = () => {
    let sum = 0, units = 0;
    form.querySelectorAll(".biz-line").forEach((row) => {
      const q = +row.querySelector("[name=lq]").value || 0;
      units += q; sum += q * (+row.querySelector("[name=lu]").value || 0);
    });
    $("#total").innerHTML = `${plural(units, "item", "items")} · <strong>${money(sum)}</strong>`;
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
  const [plan, cap] = await Promise.all([
    o.status === "open" ? api(`/api/business/orders/${id}/boxes`).catch((e) => ({ error: e.message })) : null,
    o.state === "waiting" ? loadCapacity(1) : null]);
  const when = orderDate(cap, o.id);
  o.runs = runDates(cap, o.runs);
  const addr = [o.company, o.customer, o.address, `${o.zip} ${o.city}`.trim(), !isHome(o.country) ? o.country : ""].filter(Boolean);
  main.innerHTML = `<div class="page-head"><a class="btn sm" href="#/business/orders">← ${t("Orders")}</a>
      <h1>${t("Order")} #${esc(o.number)}</h1>${pill(ORDER_STATE[o.state])}<span class="spacer"></span>
      <button class="btn" id="edit">${t("Edit")}</button></div>
    ${nextStep(o)}
    <div class="biz-cols">
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Items")}</h2></div>
        <table><tbody>${o.lines.map((l) => `<tr><td><a href="#/business/products/${l.product_id}">${esc(l.name)}</a>
          ${l.missing ? `<div class="biz-warn small">${t("{n} missing", { n: num(l.missing) })}${l.in_production ? ` · ${t("{n} in production", { n: num(l.in_production) })}` : ""}</div>` : ""}</td>
          <td class="r num">${num(l.qty)} × ${money(l.unit_price)}</td><td class="r num biz-strong">${money(l.total)}</td></tr>`).join("")}
          <tr><td>${t("Total")}</td><td></td><td class="r num biz-strong">${money(o.total)}</td></tr></tbody></table>
        ${o.runs.length ? `<div class="biz-pad">${o.runs.map(runRow).join("")}</div>` : ""}
      </section>
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Customer")}</h2></div>
        <div class="biz-pad biz-addr">${addr.length ? addr.map(esc).join("<br>") : `<span class="hint">${t("No address")}</span>`}
          ${o.email ? `<div><a href="mailto:${esc(o.email)}">${esc(o.email)}</a></div>` : ""}${o.phone ? `<div>${esc(o.phone)}</div>` : ""}</div>
        <dl class="kv biz-pad">
          <dt>${t("Created")}</dt><dd>${fmtDateTime(o.created_at)}</dd>
          ${o.channel ? `<dt>${t("Channel")}</dt><dd>${esc(o.channel)}</dd>` : ""}
          ${o.due_date ? `<dt>${t("Ship by")}</dt><dd>${fmtDay(o.due_date)}</dd>` : ""}
          ${when ? `<dt>${t("Ready approx.")}</dt><dd><a href="#/business/calendar">${when.finish ? fmtWhen(when.finish) : t("Not planned")}</a>
            ${when.state !== "ok" && when.state !== "none" ? statePill(when.state) : ""}</dd>` : ""}
          ${o.packed_at ? `<dt>${t("Packed")}</dt><dd>${fmtDateTime(o.packed_at)}</dd>` : ""}
          ${o.shipped_at ? `<dt>${t("Shipped")}</dt><dd>${fmtDateTime(o.shipped_at)}</dd>` : ""}
          ${o.carrier ? `<dt>${t("Carrier")}</dt><dd>${esc(o.carrier)}</dd>` : ""}
          ${o.tracking ? `<dt>${t("Tracking")}</dt><dd>${esc(o.tracking)}</dd>` : ""}
        </dl>${o.note ? `<p class="biz-pad hint">${esc(o.note)}</p>` : ""}</section>
    </div>
    ${plan ? `<section class="panel biz-block"><div class="biz-block-head"><h2>${t("Box calculation")}</h2><a href="#/business/shipping">${t("Box sizes")}</a></div>
      ${boxPlanHtml(plan)}</section>` : ""}
    ${o.packages.length ? `<section class="panel biz-block"><div class="biz-block-head"><h2>${t("Parcels")}</h2></div>
      <table><tbody>${o.packages.map((p, i) => `<tr><td>${t("Parcel {i} of {n}", { i: i + 1, n: o.packages.length })}</td><td>${esc(p.box_name || "–")}</td>
        <td class="r num">${p.weight_g ? `${num(p.weight_g / 1000, 2)} kg` : ""}</td></tr>`).join("")}</tbody></table></section>` : ""}
    <div class="btn-row biz-foot">
      <a class="btn" href="#/business/print/slip/${o.id}" target="_blank">${t("Packing slip")}</a>
      <a class="btn" href="#/business/print/label/${o.id}" target="_blank">${t("Address label")}</a>
      ${orderInvoiceButton(o)}
      <span class="spacer"></span>
      ${o.status === "packed" ? `<button class="btn" id="unpack">${t("Undo packing")}</button>` : ""}
      ${o.status === "cancelled" ? `<button class="btn" id="reopen">${t("Reopen order")}</button>` : ""}
      ${["open", "packed"].includes(o.status) ? `<button class="btn danger-ghost" id="cancel">${t("Cancel order")}</button>` : ""}
      ${o.status === "open" || o.status === "cancelled" ? `<button class="btn danger-ghost" id="del">${t("Delete")}</button>` : ""}
    </div>`;
  $("#edit").onclick = () => orderForm(o);
  bindOrderActions(main, o);
}

function nextStep(o) {
  if (o.state === "waiting") {
    const short = o.lines.reduce((a, l) => a + Math.max(0, l.missing - l.in_production), 0);
    return `<div class="biz-next st-paused"><div><strong>${t("{n} pcs short in stock", { n: num(o.missing_units) })}</strong>
      <div class="hint">${short ? t("Start production of what's missing, and the order counts up by itself.") : t("What's missing is in production.")}</div></div>
      <span class="spacer"></span>${short ? `<button class="btn primary" data-act="produce">${t("Produce what's missing")}</button>` : ""}
      <button class="btn" data-act="force">${t("Pack anyway")}</button></div>`;
  }
  if (o.state === "ready") return `<div class="biz-next st-printing"><div><strong>${t("All items are in stock")}</strong>
      <div class="hint">${t("Pack the order. The items are taken from stock.")}</div></div><span class="spacer"></span>
      <button class="btn primary" data-act="pack">${t("Mark as packed")}</button></div>`;
  if (o.state === "packed") return `<div class="biz-next st-clear_plate"><div><strong>${t("Packed and ready to ship")}</strong>
      <div class="hint">${t("Enter the tracking number when the parcel is handed in.")}</div></div><span class="spacer"></span>
      <button class="btn success" data-act="ship">${t("Mark as shipped")}</button></div>`;
  return "";
}

function bindOrderActions(el, o) {
  const reload = () => refresh();
  el.querySelectorAll("[data-act]").forEach((b) => b.onclick = async () => {
    const a = b.dataset.act;
    if (a === "produce") {
      const queue = (await api("/api/business/overview")).queue_available;
      const r = await act(() => api(`/api/business/orders/${o.id}/produce`, { method: "POST", body: { send_to_queue: queue } }),
        queue ? t("Production started and sent to the print queue") : t("Production run created"));
      if (r) reload();
    } else if (a === "pack" || a === "force") {
      if (a === "force" && !(await confirmModal(t("Pack without all items?"), t("Stock goes negative for the missing items. Use it if you have items that weren't counted."), t("Pack anyway")))) return;
      const r = await act(() => api(`/api/business/orders/${o.id}/pack`, { method: "POST", body: { force: a === "force" } }), t("The order is packed"));
      if (r) reload();
    } else if (a === "ship") shipForm(o);
  });
  el.querySelector("#unpack")?.addEventListener("click", async () => {
    if (await act(() => api(`/api/business/orders/${o.id}/unpack`, { method: "POST" }), t("The items were put back in stock"))) reload();
  });
  el.querySelector("#reopen")?.addEventListener("click", async () => {
    if (await act(() => api(`/api/business/orders/${o.id}/reopen`, { method: "POST" }), t("The order was reopened"))) reload();
  });
  el.querySelector("#cancel")?.addEventListener("click", async () => {
    if (!(await confirmModal(t("Cancel order #{n}?", { n: o.number }), t("If the order is packed, the items are put back in stock."), t("Cancel order"), true))) return;
    if (await act(() => api(`/api/business/orders/${o.id}/cancel`, { method: "POST" }), t("The order was cancelled"))) reload();
  });
  el.querySelector("#del")?.addEventListener("click", async () => {
    if (!(await confirmModal(t("Delete order #{n}?", { n: o.number }), t("The order is deleted completely. This can't be undone."), t("Delete"), true))) return;
    if (await act(() => api(`/api/business/orders/${o.id}`, { method: "DELETE" }).then(() => true), t("The order was deleted"))) location.hash = "#/business/orders";
  });
}

function shipForm(o, after) {
  formModal(t("Ship order #{n}", { n: o.number }), `
    ${field("carrier", t("Carrier"), { value: o.carrier || localStorage.getItem("biz-carrier") || "", attrs: 'list="biz-carriers" maxlength="60"' })}
    <datalist id="biz-carriers"><option value="PostNord"><option value="GLS"><option value="DAO"><option value="Bring"><option value="DHL"><option value="UPS"><option value="${esc(t("Picked up"))}"></datalist>
    ${field("tracking", t("Tracking number"), { value: o.tracking, attrs: 'maxlength="80"', hint: t("Optional. You can scan the barcode on the shipping label.") })}`,
  async (v) => {
    if (v.carrier) localStorage.setItem("biz-carrier", v.carrier);
    const r = await act(() => api(`/api/business/orders/${o.id}/ship`, { method: "POST", body: v }), t("Order #{n} was shipped", { n: o.number }));
    if (r) (after || (() => refresh()))();
    return !!r;
  }, { okLabel: t("Mark as shipped") });
}

function boxPlanHtml(plan) {
  if (plan.error) return `<p class="hint biz-pad">${esc(plan.error)} <a href="#/business/shipping">${t("Add boxes")}</a></p>`;
  const probs = plan.problems.map((p) => `<div class="alert warn">${esc(p.name)}: ${p.reason === "no_size"
    ? t("is missing a size, so it's not counted.") : t("doesn't fit in any of your boxes.")}</div>`).join("");
  if (!plan.packages.length) return `<div class="biz-pad">${probs || `<p class="hint">${t("No items to pack.")}</p>`}</div>`;
  return `<div class="biz-pad">${probs}<div class="biz-boxes">${plan.packages.map((p, i) => `<div class="biz-box">
    <div class="biz-box-head"><span class="biz-box-icon" aria-hidden="true"></span><strong>${esc(p.box_name)}</strong>
      <span class="hint">${plan.packages.length > 1 ? `${i + 1}/${plan.packages.length}` : ""}</span></div>
    <div>${p.contents.map((c) => `${num(c.qty)} × ${esc(c.name)}`).join("<br>")}</div>
    <div class="hint">${num(p.weight_g / 1000, 2)} kg · ${t("{n} % full", { n: p.fill_pct })}</div>
    <div class="bar"><i style="width:${Math.min(100, p.fill_pct)}%"></i></div></div>`).join("")}</div>
    <p class="hint">${t("Total {w} kg in {n}.", { w: num(plan.weight_g / 1000, 2), n: plural(plan.packages.length, "box", "boxes") })}</p></div>`;
}

// ---------------------------------------------------------------- shipping (packing table)
async function renderShipping(main) {
  const [orders, boxes] = await Promise.all([api("/api/business/orders?status=active"), api("/api/business/boxes?archived=true")]);
  const toPack = orders.filter((o) => o.state === "ready"), packed = orders.filter((o) => o.state === "packed");
  const plans = await Promise.all(toPack.map((o) => api(`/api/business/orders/${o.id}/boxes`).catch((e) => ({ error: e.message }))));
  const need = {};
  plans.forEach((p) => Object.entries(p.boxes_needed || {}).forEach(([k, n]) => need[k] = (need[k] || 0) + n));
  const activeBoxes = boxes.filter((b) => !b.archived);
  main.innerHTML = `<div class="page-head"><h1>${t("Shipping")}</h1><span class="spacer"></span>
    <form id="scan" class="biz-scan"><input id="scan-in" placeholder="${t("Scan or type order number")}" aria-label="${t("Scan or type order number")}" autocomplete="off"></form>
    ${toPack.length ? `<a class="btn" href="#/business/print/slips/0" target="_blank">${t("Print all packing slips")}</a>` : ""}</div>
    ${Object.keys(need).length ? `<div class="biz-next st-printing"><div><strong>${t("Boxes for today's packing")}</strong>
      <div class="hint">${Object.entries(need).map(([k, n]) => {
        const b = activeBoxes.find((x) => x.name === k);
        const short = b && b.stock != null && b.stock < n;
        return `<span class="${short ? "biz-warn" : ""}">${n} × ${esc(k)}${short ? ` (${t("only {n} in stock", { n: b.stock })})` : ""}</span>`;
      }).join(" · ")}</div></div></div>` : ""}
    <div class="biz-cols">
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Ready to pack")} <span class="hint">${toPack.length}</span></h2></div>
        ${toPack.length ? toPack.map((o, i) => `<div class="biz-pack">
          <div class="biz-pack-top"><a href="#/business/orders/${o.id}"><strong>#${esc(o.number)}</strong> ${esc(o.customer || o.company)}</a><span class="spacer"></span>
            <button class="btn sm primary" data-pack="${o.id}">${t("Packed")}</button></div>
          <div class="hint">${o.lines.map((l) => `${num(l.qty)} × ${esc(l.name)}`).join(", ")}</div>
          <div class="biz-pack-boxes">${plans[i].error ? `<span class="hint">${esc(plans[i].error)}</span>`
            : Object.entries(plans[i].boxes_needed).map(([k, n]) => `<span class="tag">${n} × ${esc(k)}</span>`).join(" ")
              + (plans[i].problems.length ? ` <span class="biz-warn small">${t("{n} item(s) without size", { n: plans[i].problems.length })}</span>` : "")}</div>
        </div>`).join("") : `<p class="hint biz-pad">${t("No orders ready to pack.")}</p>`}</section>
      <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Ready to ship")} <span class="hint">${packed.length}</span></h2></div>
        ${packed.length ? packed.map((o) => `<div class="biz-pack">
          <div class="biz-pack-top"><a href="#/business/orders/${o.id}"><strong>#${esc(o.number)}</strong> ${esc(o.customer || o.company)}</a><span class="spacer"></span>
            <a class="btn sm" href="#/business/print/label/${o.id}" target="_blank">${t("Label")}</a>
            <button class="btn sm success" data-ship="${o.id}">${t("Shipped")}</button></div>
          <div class="hint">${esc([o.address, `${o.zip} ${o.city}`.trim()].filter(Boolean).join(", "))}</div></div>`).join("")
          : `<p class="hint biz-pad">${t("No packed orders.")}</p>`}</section>
    </div>
    <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Box sizes")}</h2><button class="btn sm" id="add-box">${icon("plus")}${t("Add box")}</button></div>
      ${boxes.length ? `<table><thead><tr><th>${t("Name")}</th><th>${t("Inside size")}</th><th class="r">${t("Max. weight")}</th>
        <th class="r">${t("Price")}</th><th class="r">${t("In stock")}</th><th></th></tr></thead><tbody>
        ${boxes.map((b) => `<tr class="${b.archived ? "biz-dim" : ""}"><td><strong>${esc(b.name)}</strong></td><td class="num">${num(b.length_mm)} × ${num(b.width_mm)} × ${num(b.height_mm)} mm <span class="hint">${num(b.volume_l, 1)} L</span></td>
          <td class="r num">${num(b.max_weight_g / 1000, 1)} kg</td><td class="r num">${b.cost ? money(b.cost) : "–"}</td>
          <td class="r num">${b.stock == null ? "–" : num(b.stock)}</td><td class="r"><button class="btn sm" data-box="${b.id}">${t("Edit")}</button></td></tr>`).join("")}
        </tbody></table>` : `<div class="empty"><p>${t("Add the boxes and bags you ship in, with inside sizes. Then Spoolmill works out which box each order goes in, and how many boxes you need today.")}</p>
        <button class="btn primary" id="add-box2">${icon("plus")}${t("Add your first box")}</button></div>`}</section>
    <p class="biz-hintline"><span>${t("Sender on labels")}:</span> ${senderLines().length ? `<b>${senderLines().map(esc).join(", ")}</b>` : `<span class="hint">${t("not filled in yet")}</span>`}
      <button class="btn sm ghost" id="sender">${icon("edit")}${t("Edit")}</button></p>`;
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
    else toast(t("Found no order with number {n}", { n: q }), true);
  };
  main.querySelectorAll("[data-pack]").forEach((b) => b.onclick = async () => {
    if (await act(() => api(`/api/business/orders/${b.dataset.pack}/pack`, { method: "POST", body: {} }), t("The order is packed"))) refresh();
  });
  main.querySelectorAll("[data-ship]").forEach((b) => b.onclick = () => shipForm(packed.find((o) => o.id === +b.dataset.ship)));
}

function senderLines() {
  const s = B.settings?.sender || {};
  return [s.name, s.address, `${s.zip || ""} ${s.city || ""}`.trim(), s.country && !isHome(s.country) ? s.country : ""].filter(Boolean);
}

function boxForm(b) {
  formModal(b ? t("Edit {name}", { name: b.name }) : t("New box"), `
    ${field("name", t("Name"), { value: b?.name, attrs: `required maxlength="60" placeholder="${esc(t("Small box / Bubble mailer M"))}"` })}
    <label class="field"><span class="hint">${t("Inside size: what actually fits in the box.")}</span></label>
    <div class="biz-three">${field("length_mm", t("Length"), { type: "number", value: b?.length_mm, attrs: 'required min="1" step="any"', unit: "mm" })}
      ${field("width_mm", t("Width"), { type: "number", value: b?.width_mm, attrs: 'required min="1" step="any"', unit: "mm" })}
      ${field("height_mm", t("Height"), { type: "number", value: b?.height_mm, attrs: 'required min="1" step="any"', unit: "mm" })}</div>
    <div class="two">${field("max_weight_g", t("Max. total weight"), { type: "number", value: b ? b.max_weight_g / 1000 : 20, attrs: 'min="0.01" step="any"', unit: "kg", hint: t("E.g. the carrier's limit for the parcel type.") })}
      ${field("box_weight_g", t("Weight of the box itself"), { type: "number", value: b?.box_weight_g || "", attrs: 'min="0" step="any"', unit: "g" })}</div>
    <div class="two">${field("cost", t("Price per box"), { type: "number", value: b?.cost || "", attrs: 'min="0" step="any"', unit: esc(cur()) })}
      ${field("stock", t("Number in stock"), { type: "number", value: b?.stock ?? "", attrs: 'min="0"', hint: t("Empty: not counted.") })}</div>
    ${b ? `<label class="biz-check"><input type="checkbox" name="archived" ${b.archived ? "checked" : ""}> ${t("No longer in use")}</label>` : ""}`,
  async (v) => {
    const body = { ...v, max_weight_g: (v.max_weight_g || 20) * 1000, box_weight_g: v.box_weight_g || 0, cost: v.cost || 0, archived: !!v.archived };
    const r = await act(() => api(b ? `/api/business/boxes/${b.id}` : "/api/business/boxes", { method: b ? "PUT" : "POST", body }), t("Saved"));
    if (r) refresh();
    return !!r;
  }, { extraButtons: b ? `<button type="button" class="btn danger-ghost" id="del-box">${t("Delete")}</button>` : "" });
  $("#del-box")?.addEventListener("click", async () => {
    if (await act(() => api(`/api/business/boxes/${b.id}`, { method: "DELETE" }).then(() => true), t("The box was deleted"))) {
      $("#modal").hidden = true; $("#modal").innerHTML = ""; refresh();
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
    <span class="hint">${kind === "label" ? t("Label in 100 × 150 mm (A6). Choose the paper size in the print dialog.") : t("Packing slip in A4.")}</span>
    <span class="spacer"></span><button class="btn" id="back">${t("Close")}</button></div>
    <div class="biz-sheets ${kind === "label" ? "labels" : "slips"}">${pages.join("") || `<p>${t("No orders.")}</p>`}</div>`;
  $("#do-print").onclick = () => window.print();
  $("#back").onclick = () => { if (window.opener) window.close(); else history.back(); };
  let style = document.getElementById("biz-page-size");
  if (!style) { style = document.createElement("style"); style.id = "biz-page-size"; document.head.append(style); }
  style.textContent = kind === "label" ? "@page { size: 100mm 150mm; margin: 0; }" : "@page { size: A4; margin: 14mm; }";
}

function labelPages(o) {
  const n = Math.max(1, o.packages?.length || 0);
  const s = senderLines();
  const to = [o.company, o.customer, o.address, `${o.zip} ${o.city}`.trim(), o.country && !isHome(o.country) ? o.country : ""].filter(Boolean);
  return Array.from({ length: n }, (_, i) => `<div class="biz-label">
    <div class="biz-label-from"><span>${t("Sender")}</span>${s.map(esc).join("<br>") || "&nbsp;"}</div>
    <div class="biz-label-to"><span>${t("Recipient")}</span><div class="biz-label-name">${to.map(esc).join("<br>")}</div>
      ${o.phone ? `<div class="biz-label-phone">${t("Tel.")} ${esc(o.phone)}</div>` : ""}</div>
    <div class="biz-label-meta"><div><span>${t("Order")}</span><b>#${esc(o.number)}</b></div>
      <div><span>${t("Parcel")}</span><b>${i + 1} / ${n}</b></div>
      ${o.packages?.[i]?.weight_g ? `<div><span>${t("Weight")}</span><b>${num(o.packages[i].weight_g / 1000, 2)} kg</b></div>` : ""}</div>
    <div class="biz-label-code">${code128Svg(String(o.number))}<div>${esc(o.number)}</div></div>
  </div>`);
}

function slipPage(o) {
  const s = senderLines();
  const to = [o.company, o.customer, o.address, `${o.zip} ${o.city}`.trim(), o.country].filter(Boolean);
  return `<div class="biz-slip">
    <div class="biz-slip-head"><div><h1>${t("Packing slip")}</h1><div>${t("Order")} <b>#${esc(o.number)}</b> · ${fmtDateTime(o.created_at)}</div></div>
      <div class="biz-slip-from">${s.map(esc).join("<br>")}${B.settings.sender?.email ? `<br>${esc(B.settings.sender.email)}` : ""}</div></div>
    <div class="biz-slip-to"><span>${t("Deliver to")}</span>${to.map(esc).join("<br>")}</div>
    <table><thead><tr><th>${t("Item")}</th><th>${t("SKU no.")}</th><th class="r">${t("Quantity")}</th><th class="r">${t("Packed")}</th></tr></thead>
      <tbody>${o.lines.map((l) => `<tr><td>${esc(l.name)}</td><td>${esc(l.sku || "")}</td><td class="r">${num(l.qty)}</td><td class="r"><span class="biz-tick"></span></td></tr>`).join("")}</tbody></table>
    ${o.note ? `<p class="biz-slip-note">${esc(o.note)}</p>` : ""}
    <p class="biz-slip-thanks">${t("Thank you for your order!")}</p>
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

// ---------------------------------------------------------------- setup wizard step
registerSetupStep({
  id: "business", order: 50,
  when: (draft) => draft.modules.business,
  title: "Your business",
  lead: "The sender goes on your address labels and packing slips. You can change it later under Business.",
  render(el) {
    const draw = (s) => {
      const snd = s?.sender || {};
      el.innerHTML = `<div class="form" style="max-width:560px">
        ${field("w_name", t("Business name"), { value: snd.name, attrs: `placeholder="${esc(t("My Print Farm"))}"` })}
        ${field("w_address", t("Address"), { value: snd.address })}
        <div class="two">${field("w_zip", t("Postcode"), { value: snd.zip })}${field("w_city", t("City"), { value: snd.city })}</div>
        ${field("w_email", t("Email"), { type: "email", value: snd.email, hint: t("Optional. Shown on the packing slip.") })}</div>`;
    };
    draw(B.settings);
    api("/api/business/settings").then((s) => { B.settings = s; if (!el.querySelector("input:focus")) draw(s); }).catch(() => {});
    return {
      canSkip: true,
      save: async () => {
        const v = (k) => el.querySelector(`#f-${k}`)?.value.trim() || "";
        B.settings = await api("/api/business/settings", { method: "PUT", body: {
          sender: { name: v("w_name"), address: v("w_address"), zip: v("w_zip"), city: v("w_city"), email: v("w_email") } } });
      },
    };
  },
});
