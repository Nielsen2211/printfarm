// Business module: price calculator, quotes, invoices and credit notes (tabs "Price calculator" and
// "Quotes & invoices" on the business page). Server side: app/business/sales.py, pricing.py, docpdf.py.
import "./lang/da/business-sales.js";
import { $, $$, esc, api, toast, act, confirmModal, icon, emptyState } from "./ui.js";
import { t, LOCALE } from "./i18n.js";
import { B, cur, num, money, fmtDay, today, pill, refresh, formModal, field, values, statCard } from "./pages/business.js";

const S = { rates: null, settings: null, calc: null, last: null, timer: null };

const DOC_STATE = {
  draft: ["offline", "Draft", "edit"],
  sent: ["printing", "Sent", "upload"],
  expired: ["paused", "Expired", "clock"],
  accepted: ["success", "Accepted", "check"],
  declined: ["cancelled", "Declined", "x"],
  overdue: ["failed", "Overdue", "alert"],
  paid: ["success", "Paid", "check"],
  credited: ["cancelled", "Credited", "x"],
};
const KIND = { quote: "Quote", invoice: "Invoice", credit: "Credit note" };
const docState = (d) => {
  if (d.kind === "credit") return pill(["cancelled", "Credit note", "x"]);
  if (d.kind === "invoice" && d.state === "sent") return pill(["printing", "Waiting for payment", "clock"]);
  if (d.kind === "quote" && d.state === "sent") return pill(["printing", "Waiting for answer", "clock"]);
  return pill(DOC_STATE[d.state] || DOC_STATE.draft);
};
const docName = (d) => `${t(KIND[d.kind])} ${d.number || t("(draft)")}`;
const money2 = (v) => money(v);
const fmtH = (h) => {
  if (!h) return "0 min";
  const m = Math.round(h * 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} ${t("h")}${m % 60 ? ` ${m % 60} min` : ""}`;
};
const pct = (v) => `${num(v, 1)} %`;

async function loadRates(force = false) {
  if (!S.rates || force) S.rates = await api("/api/business/price/rates");
  return S.rates;
}
async function loadSettings(force = false) {
  if (!S.settings || force) S.settings = await api("/api/business/sales/settings");
  return S.settings;
}

// ================================================================ price calculator
const CALC_DEFAULT = { source: "manual", name: "", qty: 1, units_per_plate: 1, plate_minutes: 60, filament_g: 50,
  price_per_kg: null, material: "", extra_per_unit: 0, finish_minutes_per_unit: null, setup_fee: null, markup_pct: null,
  private: false, product_id: null, file_id: null };

/** #/business/calc[/product/<id> | /file/<id> | /add/<docId>] */
export async function renderCalc(main, kind, id) {
  const rates = await loadRates(true);
  const addTo = kind === "add" && id ? await api(`/api/business/docs/${id}`).catch(() => null) : null;
  if (!S.calc || kind === "product" || kind === "file") S.calc = { ...CALC_DEFAULT, price_per_kg: rates.price_per_kg };
  if ((kind === "product" || kind === "file") && id) {
    const src = await api(`/api/business/price/source?${kind}_id=${id}`).catch((e) => { toast(e.message, "err"); return null; });
    if (src) applySource(src);
  }
  if (addTo) S.calc.private = addTo.private;
  const c = S.calc;
  main.innerHTML = `<div class="page-head"><div><h1>${t("Price calculator")}</h1>
      <p class="sub">${t("What a print costs you, and what to charge. Filament, electricity, machine time, your time and profit, with VAT.")}</p></div>
      <span class="spacer"></span><button class="btn ghost" id="rates">${icon("settings")}${t("Your rates")}</button></div>
    ${addTo ? `<div class="alert info">${t("You are adding a line to {doc}.", { doc: `<b>${esc(docName(addTo))}</b>` })}
      <a href="#/business/quotes/${addTo.id}">${t("Back without adding")}</a></div>` : ""}
    <div class="calc">
      <section class="card calc-in">
        <h2 class="biz-h2">${t("What are you pricing?")}</h2>
        <div class="segmented calc-src" role="group">
          ${[["product", "A product", "box"], ["file", "A file from the library", "folder"], ["manual", "Enter it myself", "edit"]].map(([k, l, ic]) =>
            `<button type="button" data-src="${k}" aria-pressed="${c.source === k}">${icon(ic)}<span>${t(l)}</span></button>`).join("")}</div>
        <div id="calc-pick"></div>
        <div class="form calc-form">
          ${field("name", t("Description on the quote"), { value: c.name, attrs: `maxlength="200" placeholder="${esc(t("E.g. Keyrings with logo, PLA"))}"` })}
          <div class="field calc-qty"><label for="f-qty">${t("How many pieces?")}</label>
            <div class="counter"><button type="button" data-step="-1" aria-label="−">−</button>
              <input id="f-qty" name="qty" type="number" min="1" step="1" value="${c.qty}">
              <button type="button" data-step="1" aria-label="+">+</button></div></div>
          <div class="two">
            ${field("units_per_plate", t("Pieces per plate"), { type: "number", value: c.units_per_plate, attrs: 'min="1" step="1"' })}
            <div class="field"><label for="f-ph">${t("Print time per plate")}</label>
              <div class="biz-time calc-time"><div class="biz-unit"><input id="f-ph" name="ph" type="number" min="0" step="1" value="${Math.floor(c.plate_minutes / 60)}"><span>${t("h")}</span></div>
              <div class="biz-unit"><input name="pm" type="number" min="0" max="59" step="1" value="${Math.round(c.plate_minutes % 60)}" aria-label="${t("minutes")}"><span>min</span></div></div></div>
          </div>
          <div class="two">
            ${field("filament_g", t("Filament per plate"), { type: "number", value: c.filament_g, attrs: 'min="0" step="any"', unit: "g" })}
            <div class="field"><label for="f-mat">${t("Filament price")}</label>
              <div class="calc-mat">${rates.materials.length ? `<select id="f-mat" name="material" aria-label="${t("Material")}">
                <option value="">${t("Choose…")}</option>
                ${rates.materials.map((m) => `<option value="${esc(m.material)}" data-kg="${m.price_per_kg}" ${c.material === m.material ? "selected" : ""}>${esc(m.material)}</option>`).join("")}</select>` : ""}
              <div class="biz-unit"><input name="price_per_kg" type="number" min="0" step="any" value="${c.price_per_kg ?? ""}" aria-label="${t("Filament price")}"><span>${esc(cur())}/kg</span></div></div>
              ${rates.materials.length ? `<span class="hint">${t("Choosing a material uses the average price of your spools.")}</span>` : ""}</div>
          </div>
          <details class="calc-more" ${c.extra_per_unit || c.finish_minutes_per_unit != null || c.setup_fee != null || c.markup_pct != null ? "open" : ""}>
            <summary>${t("Extras for this job")}</summary>
            <div class="two">
              ${field("extra_per_unit", t("Bought parts per piece"), { type: "number", value: c.extra_per_unit || "", attrs: 'min="0" step="any" placeholder="0"', unit: esc(cur()), hint: t("Magnets, screws, key rings, bags…") })}
              ${field("finish_minutes_per_unit", t("Hand work per piece"), { type: "number", value: c.finish_minutes_per_unit ?? "", attrs: `min="0" step="any" placeholder="${num(rates.finish_minutes_per_unit, 1)}"`, unit: "min", hint: t("Support removal, sanding, assembly, packing.") })}
            </div>
            <div class="two">
              ${field("setup_fee", t("One-off start fee"), { type: "number", value: c.setup_fee ?? "", attrs: `min="0" step="any" placeholder="${num(rates.setup_fee, 2)}"`, unit: esc(cur()), hint: t("Design, file preparation, test print.") })}
              ${field("markup_pct", t("Profit on top"), { type: "number", value: c.markup_pct ?? "", attrs: `min="0" step="any" placeholder="${num(rates.markup_pct, 1)}"`, unit: "%", hint: t("Empty: your usual {p} %.", { p: num(rates.markup_pct, 1) }) })}
            </div>
          </details>
          <div class="field"><label>${t("The customer is")}</label>
            <div class="segmented" id="calc-who" role="group">
              <button type="button" data-private="0" aria-pressed="${!c.private}">${t("A business")}</button>
              <button type="button" data-private="1" aria-pressed="${c.private}">${t("A private person")}</button></div>
            <span class="hint">${t("Businesses see prices without VAT, private people with VAT. The price per piece is rounded to what they see.")}</span></div>
        </div>
      </section>
      <section class="card calc-out" id="calc-out" aria-live="polite"><div class="empty"><span class="spinner"></span></div></section>
    </div>`;
  $("#rates").onclick = ratesForm;
  $$(".calc-src button", main).forEach((b) => b.onclick = () => { c.source = b.dataset.src; $$(".calc-src button", main).forEach((x) => x.setAttribute("aria-pressed", x === b)); drawPick(); });
  $$("#calc-who button", main).forEach((b) => b.onclick = () => { c.private = b.dataset.private === "1"; $$("#calc-who button", main).forEach((x) => x.setAttribute("aria-pressed", x === b)); recalc(); });
  $$(".counter [data-step]", main).forEach((b) => b.onclick = () => {
    const i = $("#f-qty"); const v = Math.max(1, (+i.value || 1) + +b.dataset.step); i.value = v; readForm(); recalc();
  });
  const form = $(".calc-form", main);
  form.addEventListener("input", (e) => {
    if (e.target.name === "material") {
      const o = e.target.selectedOptions[0];
      if (o?.dataset.kg) form.querySelector("[name=price_per_kg]").value = o.dataset.kg;
    }
    readForm(); recalc();
  });
  drawPick();
  recalc(0);

  async function drawPick() {
    const el = $("#calc-pick", main);
    if (c.source === "product") {
      const products = (await api("/api/business/products")).filter((p) => !p.archived);
      el.innerHTML = products.length ? `<div class="field"><label for="f-prod">${t("Product")}</label>
        <select id="f-prod"><option value="">${t("Choose a product…")}</option>${products.map((p) => `<option value="${p.id}" ${c.product_id === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>`
        : `<p class="hint">${t("You have no products yet.")} <a href="#/business/products">${t("Create one")}</a></p>`;
      $("#f-prod", el)?.addEventListener("change", async (e) => {
        if (!e.target.value) return;
        applySource(await api(`/api/business/price/source?product_id=${e.target.value}`));
        renderCalc(main, addTo ? "add" : null, addTo?.id);
      });
    } else if (c.source === "file") {
      el.innerHTML = `<div class="field"><label for="f-file">${t("Find the file")}</label>
        <input id="f-file" type="search" placeholder="${esc(t("Type part of the name…"))}" autocomplete="off" value="">
        <div class="calc-files" id="calc-files"></div></div>`;
      const inp = $("#f-file", el), list = $("#calc-files", el);
      let tm;
      const search = async () => {
        const r = await api(`/api/library/search?q=${encodeURIComponent(inp.value)}&limit=8`).catch(() => null);
        if (!r) { list.innerHTML = `<p class="hint">${t("The file library is not available.")}</p>`; return; }
        list.innerHTML = r.items.length ? r.items.map((f) => `<button type="button" class="calc-file ${c.file_id === f.id ? "on" : ""}" data-id="${f.id}">
          ${f.thumbnail_url ? `<img src="${esc(f.thumbnail_url)}" alt="">` : `<span class="calc-noimg">${icon("layers")}</span>`}
          <span><strong>${esc(f.name)}</strong><span class="hint">${f.est_time_s ? fmtH(f.est_time_s / 3600) : t("no print time")}${f.filament_g ? ` · ${num(f.filament_g, 0)} g` : ""}</span></span></button>`).join("")
          : `<p class="hint">${t("No files found.")}</p>`;
        $$(".calc-file", list).forEach((b) => b.onclick = async () => {
          applySource(await api(`/api/business/price/source?file_id=${b.dataset.id}`));
          renderCalc(main, addTo ? "add" : null, addTo?.id);
        });
      };
      inp.oninput = () => { clearTimeout(tm); tm = setTimeout(search, 200); };
      search();
    } else el.innerHTML = "";
  }

  function readForm() {
    const v = values(form);
    c.name = v.name;
    c.qty = Math.max(1, Math.round(v.qty || 1));
    c.units_per_plate = Math.max(1, Math.round(v.units_per_plate || 1));
    c.plate_minutes = (v.ph || 0) * 60 + (v.pm || 0);
    c.filament_g = v.filament_g || 0;
    c.price_per_kg = v.price_per_kg;
    c.material = v.material || "";
    c.extra_per_unit = v.extra_per_unit || 0;
    c.finish_minutes_per_unit = v.finish_minutes_per_unit;
    c.setup_fee = v.setup_fee;
    c.markup_pct = v.markup_pct;
  }

  function recalc(delay = 180) {
    clearTimeout(S.timer);
    S.timer = setTimeout(async () => {
      const body = { qty: c.qty, units_per_plate: c.units_per_plate, plate_minutes: c.plate_minutes, filament_g: c.filament_g,
        price_per_kg: c.price_per_kg, extra_per_unit: c.extra_per_unit, finish_minutes_per_unit: c.finish_minutes_per_unit,
        setup_fee: c.setup_fee, markup_pct: c.markup_pct, private: c.private };
      try {
        S.last = await api("/api/business/price", { method: "POST", body });
        drawResult();
      } catch (e) {
        $("#calc-out").innerHTML = `<div class="alert warn">${esc(e.message)}</div>`;
      }
    }, delay);
  }

  function drawResult() {
    const r = S.last, out = $("#calc-out");
    if (!out) return;
    const big = c.private ? r.unit_price_incl_vat : r.unit_price;
    const max = Math.max(...r.breakdown.map((b) => b.amount), 0.01);
    const days = r.printers > 1 ? r.print_hours / r.printers : r.print_hours;
    out.innerHTML = `
      <div class="calc-price"><span class="label">${t("Price per piece")} · ${c.private ? t("incl. VAT") : t("excl. VAT")}</span>
        <strong>${money2(big)}</strong>
        <span class="hint">${c.private ? t("{v} excl. VAT", { v: money2(r.unit_price) }) : t("{v} incl. VAT", { v: money2(r.unit_price_incl_vat) })}</span></div>
      <dl class="calc-sum">
        <div><dt>${t("{n} pcs excl. VAT", { n: num(r.qty) })}</dt><dd>${money2(r.total)}</dd></div>
        <div><dt>${t("VAT {p} %", { p: num(r.vat_pct, 1) })}</dt><dd>${money2(r.vat)}</dd></div>
        <div class="tot"><dt>${t("Total incl. VAT")}</dt><dd>${money2(r.total_incl_vat)}</dd></div>
      </dl>
      ${r.min_price_applied ? `<p class="alert info">${t("Your minimum price for a job is used.")}</p>` : ""}
      <h3 class="biz-sub">${t("What it costs you")}</h3>
      <ul class="calc-bars">${r.breakdown.map((b) => `<li><span class="calc-bl">${t(b.label)}<span class="hint">${detail(b)}</span></span>
        <span class="calc-bar"><i style="width:${Math.max(2, 100 * b.amount / max)}%"></i></span><b>${money2(b.amount)}</b></li>`).join("")}</ul>
      <dl class="calc-sum small">
        <div><dt>${t("Your cost")}</dt><dd>${money2(r.cost)} <span class="hint">(${money2(r.cost_per_unit)} ${t("per piece")})</span></dd></div>
        <div class="${r.profit < 0 ? "biz-warn" : "calc-profit"}"><dt>${t("Profit")}</dt><dd>${money2(r.profit)} <span class="hint">(${pct(r.margin_pct)} ${t("of the price")})</span></dd></div>
      </dl>
      <p class="hint calc-time-note">${icon("clock")} ${(r.plates === 1 ? t("{h} of printing on 1 plate", { h: fmtH(r.print_hours) }) : t("{h} of printing on {p} plates", { h: fmtH(r.print_hours), p: num(r.plates) }))}${r.printers > 1
        ? ` · ${t("about {h} with {n} printers", { h: fmtH(days), n: r.printers })}` : ""} · ${num(r.filament_g >= 1000 ? r.filament_g / 1000 : r.filament_g, r.filament_g >= 1000 ? 2 : 0)} ${r.filament_g >= 1000 ? "kg" : "g"} ${t("filament")}</p>
      <details class="calc-tiers"><summary>${t("Price for other quantities")}</summary>
        <table><thead><tr><th>${t("Pieces")}</th><th class="r">${t("Per piece")}</th><th class="r">${t("Total")}</th><th class="r">${t("Profit")}</th></tr></thead>
        <tbody>${r.tiers.map((x) => `<tr class="${x.current ? "on" : "click"}" data-q="${x.qty}"><td>${num(x.qty)}</td>
          <td class="r num">${money2(c.private ? x.unit_price_incl_vat : x.unit_price)}</td><td class="r num">${money2(x.total)}</td><td class="r num">${pct(x.margin_pct)}</td></tr>`).join("")}</tbody></table>
        <p class="hint">${t("Click a row to use that quantity. Totals are excl. VAT.")}</p></details>
      <div class="btn-row calc-actions">
        ${addTo ? `<button class="btn primary lg" id="calc-add">${icon("plus")}${t("Add to {doc}", { doc: esc(docName(addTo)) })}</button>`
          : `<button class="btn primary lg" id="calc-quote">${icon("edit")}${t("Make a quote")}</button>
             <button class="btn" id="calc-addto">${t("Add to a quote…")}</button>`}
      </div>`;
    $$(".calc-tiers tr[data-q]", out).forEach((tr) => tr.onclick = () => {
      c.qty = +tr.dataset.q; $("#f-qty").value = c.qty; recalc(0);
      setTimeout(() => { const d = $(".calc-tiers"); if (d) d.open = true; }, 260);
    });
    $("#calc-quote", out)?.addEventListener("click", () => quoteFromCalc(null));
    $("#calc-addto", out)?.addEventListener("click", pickQuote);
    $("#calc-add", out)?.addEventListener("click", () => quoteFromCalc(addTo));
  }

  function detail(b) {
    const d = b.detail || {};
    if (b.key === "filament") return `${num(d.g, 0)} g · ${money2(d.per_kg)}/kg`;
    if (b.key === "energy") return `${num(d.kwh, d.kwh < 1 ? 2 : 1)} kWh`;
    if (b.key === "machine") return fmtH(d.hours);
    if (b.key === "failures") return `${num(d.pct, 1)} %`;
    if (b.key === "labour") return fmtH(d.minutes / 60);
    return "";
  }

  function lineFromCalc() {
    const r = S.last;
    return {
      description: c.name || t("3D print"), qty: r.qty, unit: "pcs", unit_price: r.unit_price, cost: r.cost_per_unit,
      product_id: c.product_id || null, file_id: c.file_id || null,
      calc: { units_per_plate: c.units_per_plate, plate_minutes: c.plate_minutes, filament_g: c.filament_g,
        price_per_kg: c.price_per_kg, extra_per_unit: c.extra_per_unit, finish_minutes_per_unit: c.finish_minutes_per_unit,
        setup_fee: c.setup_fee, markup_pct: c.markup_pct, material: c.material, source: c.source },
    };
  }

  async function quoteFromCalc(doc) {
    if (!S.last) return;
    const line = lineFromCalc();
    let d;
    if (doc) {
      d = await act(() => api(`/api/business/docs/${doc.id}`, { method: "PUT", body: { lines: [...doc.lines.map(cleanLine), line] } }), t("Line added"));
    } else {
      d = await act(() => api("/api/business/docs", { method: "POST", body: { kind: "quote", title: c.name, private: c.private, lines: [line] } }), t("Quote made"));
    }
    if (d) { S.calc = null; location.hash = `#/business/quotes/${d.id}`; }
  }

  async function pickQuote() {
    const open = (await api("/api/business/docs?kind=quote&status=open")).filter((d) => d.editable);
    if (!open.length) { toast(t("You have no open quotes. Make a new one.")); return; }
    formModal(t("Add to a quote"), `<div class="toggle-list calc-pickq">${open.map((d, i) => `<label class="toggle-row"><input type="radio" name="doc" value="${d.id}" ${i ? "" : "checked"}>
      <span><strong>${esc(docName(d))}</strong> ${esc(d.company || d.customer || "")}<span class="hint">${esc(d.title || "")}${d.title ? " · " : ""}${money(d.net)}</span></span></label>`).join("")}</div>`,
    async (_v, f) => {
      const id = f.querySelector("[name=doc]:checked")?.value;
      if (!id) return false;
      await quoteFromCalc(await api(`/api/business/docs/${id}`));
      return true;
    }, { okLabel: t("Add") });
  }
}

function applySource(src) {
  const c = S.calc;
  c.source = src.kind;
  c.product_id = src.product_id || null;
  c.file_id = src.file_id || null;
  c.name = src.name;
  c.units_per_plate = src.units_per_plate || 1;
  c.plate_minutes = src.plate_minutes || 0;
  c.filament_g = src.filament_g || 0;
  const m = src.material && S.rates?.materials.find((x) => x.material.toUpperCase() === src.material.toUpperCase());
  if (m) { c.material = m.material; c.price_per_kg = m.price_per_kg; }
}

const cleanLine = (l) => ({ description: l.description, qty: l.qty, unit: l.unit, unit_price: l.unit_price, cost: l.cost,
  product_id: l.product_id, file_id: l.file_id, calc: l.calc });

function ratesForm() {
  const r = S.rates;
  formModal(t("Your rates"), `
    <p class="hint">${t("These are used for every calculation. You can change the extras for a single job in the calculator.")}</p>
    <h3 class="biz-sub">${t("Your time and profit")}</h3>
    <div class="two">${field("hourly_rate", t("Hourly rate for your time"), { type: "number", value: r.hourly_rate, attrs: 'min="0" step="any"', unit: `${esc(cur())}/${t("h")}` })}
      ${field("markup_pct", t("Profit on top of the cost"), { type: "number", value: r.markup_pct, attrs: 'min="0" step="any"', unit: "%" })}</div>
    <div class="two">${field("setup_minutes_per_plate", t("Your time per plate"), { type: "number", value: r.setup_minutes_per_plate, attrs: 'min="0" step="any"', unit: "min", hint: t("Start the print, take the plate off, check it.") })}
      ${field("finish_minutes_per_unit", t("Hand work per piece"), { type: "number", value: r.finish_minutes_per_unit, attrs: 'min="0" step="any"', unit: "min" })}</div>
    <h3 class="biz-sub">${t("The printer")}</h3>
    <div class="two">${field("machine_per_hour", t("Machine cost per print hour"), { type: "number", value: r.machine_per_hour, attrs: 'min="0" step="any"', unit: `${esc(cur())}/${t("h")}`, hint: t("Wear, spare parts and paying off the printer. E.g. a 6,000 kr printer over 3,000 hours = 2 kr.") })}
      ${field("failure_pct", t("Extra for failed prints"), { type: "number", value: r.failure_pct, attrs: 'min="0" step="any"', unit: "%", hint: t("Added to filament, power and machine time.") })}</div>
    <div class="two">${field("kwh_price", t("Electricity price"), { type: "number", value: r.kwh_price, attrs: 'min="0" step="any"', unit: `${esc(cur())}/kWh` })}
      ${field("printer_watts", t("Printer power while printing"), { type: "number", value: r.printer_watts, attrs: 'min="0" step="any"', unit: "W", hint: t("Also used by statistics.") })}</div>
    <h3 class="biz-sub">${t("Price")}</h3>
    <div class="two">${field("vat_pct", t("VAT"), { type: "number", value: r.vat_pct, attrs: 'min="0" max="100" step="any"', unit: "%" })}
      <div class="field"><label for="f-round">${t("Round the price per piece up to")}</label><select id="f-round" name="round_to">
        ${[[0, t("Don't round")], [0.5, "0,50"], [1, "1"], [5, "5"], [10, "10"]].map(([v, l]) => `<option value="${v}" ${+r.round_to === v ? "selected" : ""}>${l}${v ? ` ${esc(cur())}` : ""}</option>`).join("")}</select></div></div>
    <div class="two">${field("setup_fee", t("Start fee for every job"), { type: "number", value: r.setup_fee, attrs: 'min="0" step="any"', unit: esc(cur()), hint: t("Usually 0. Use it if you always charge for setting up.") })}
      ${field("min_price", t("Smallest price for a job"), { type: "number", value: r.min_price, attrs: 'min="0" step="any"', unit: esc(cur()), hint: t("Excl. VAT. 0 = no minimum.") })}</div>`,
  async (v) => {
    const body = {};
    for (const [k, x] of Object.entries(v)) body[k] = x === "" || x == null ? 0 : +x;
    const r2 = await act(() => api("/api/business/price/rates", { method: "PUT", body }), t("Saved"));
    if (!r2) return false;
    S.rates = r2; refresh();
    return true;
  }, { wide: true });
}

// ================================================================ overview strip (business overview page)
export async function salesOverview(el) {
  if (!el) return;
  const ov = await api("/api/business/sales/overview").catch(() => null);
  if (!ov || !el.isConnected) return;
  if (!ov.quotes_waiting && !ov.unpaid && !ov.drafts && !ov.quotes_expired) { el.innerHTML = ""; return; }
  el.innerHTML = `<section class="stats biz-gap">
    ${statCard(t("Quotes waiting"), ov.quotes_waiting, ov.quotes_waiting ? t("worth {v}", { v: money(ov.quotes_value) }) : ov.quotes_expired ? t("{n} expired", { n: ov.quotes_expired }) : t("no answers to wait for"), "#/business/quotes", "printing", "edit")}
    ${statCard(t("Unpaid invoices"), ov.unpaid, ov.unpaid ? money(ov.unpaid_value) : t("everything is paid"), "#/business/quotes/invoices", ov.overdue ? "failed" : "ready", "clock")}
    ${ov.overdue ? statCard(t("Overdue"), ov.overdue, money(ov.overdue_value), "#/business/quotes/invoices", "failed", "alert") : ""}
    ${statCard(t("Invoiced this month"), Math.round(ov.invoiced_month), t("{cur} excl. VAT", { cur: esc(cur()) }), "#/business/quotes/invoices", "success", "check")}
  </section>`;
}

export function orderInvoiceButton(o) {
  setTimeout(() => {
    const b = $("#order-invoice");
    if (b) b.onclick = async () => {
      const d = await act(() => api(`/api/business/orders/${o.id}/invoice`, { method: "POST" }));
      if (d) location.hash = `#/business/quotes/${d.id}`;
    };
  });
  return o.status === "cancelled" ? "" : `<button class="btn" id="order-invoice">${icon("edit")}${t("Invoice")}</button>`;
}

// ================================================================ documents list
let listKind = "quote", listQ = "";
export async function renderDocs(main, sub) {
  if (sub === "invoices") listKind = "invoices";
  else if (sub === "quotes" || sub === undefined) listKind = sub === "quotes" ? "quote" : listKind;
  const [docs, ov] = await Promise.all([
    api(`/api/business/docs?kind=${listKind}${listQ ? `&q=${encodeURIComponent(listQ)}` : ""}`),
    api("/api/business/sales/overview"),
  ]);
  await loadSettings();
  main.innerHTML = `<div class="page-head"><div><h1>${t("Quotes & invoices")}</h1>
      <p class="sub">${t("Send a nice quote, and turn it into an order and an invoice when the customer says yes.")}</p></div>
      <span class="spacer"></span>
      <button class="btn ghost" id="doc-settings">${icon("settings")}${t("Your details")}</button>
      <button class="btn" id="new-invoice">${icon("plus")}${t("New invoice")}</button>
      <button class="btn primary" id="new-quote">${icon("plus")}${t("New quote")}</button></div>
    ${!S.settings.sender?.name || !S.settings.vat_number ? `<div class="alert info doc-setup">${icon("info")}<span>${t("Add your company name, CVR number, bank details and logo once, and they go on every quote and invoice.")}</span>
      <button class="btn sm primary" id="doc-setup">${t("Add your details")}</button></div>` : ""}
    <section class="stats biz-gap">
      ${statCard(t("Waiting for answer"), ov.quotes_waiting, ov.quotes_waiting ? t("worth {v}", { v: money(ov.quotes_value) }) : t("quotes"), "#/business/quotes/quotes", "printing", "edit")}
      ${statCard(t("Unpaid invoices"), ov.unpaid, ov.unpaid ? money(ov.unpaid_value) : t("everything is paid"), "#/business/quotes/invoices", ov.overdue ? "failed" : "ready", "clock")}
      ${statCard(t("Overdue"), ov.overdue, ov.overdue ? money(ov.overdue_value) : t("nothing overdue"), "#/business/quotes/invoices", ov.overdue ? "failed" : "ready", "alert")}
      ${statCard(t("Invoiced this month"), Math.round(ov.invoiced_month), t("{cur} excl. VAT", { cur: esc(cur()) }), "#/business/quotes/invoices", "success", "check")}
    </section>
    <div class="toolbar"><div class="segmented" role="group">
        <button type="button" data-k="quote" aria-pressed="${listKind === "quote"}">${t("Quotes")}</button>
        <button type="button" data-k="invoices" aria-pressed="${listKind === "invoices"}">${t("Invoices")}</button></div>
      <span class="spacer"></span>
      <input class="input doc-search" type="search" placeholder="${esc(t("Search customer, number…"))}" value="${esc(listQ)}" aria-label="${t("Search")}"></div>
    ${docs.length ? `<div class="panel biz-table"><table><thead><tr><th>${t("Number")}</th><th>${t("Customer")}</th><th class="hide-sm">${t("What")}</th>
        <th class="hide-sm">${t("Date")}</th><th class="r">${t("Amount")}</th><th>${t("Status")}</th></tr></thead><tbody>
      ${docs.map((d) => `<tr class="click" data-id="${d.id}"><td><strong>${esc(d.number || t("Draft"))}</strong>${d.kind === "credit" ? `<div class="hint">${t("Credit note")}</div>` : ""}</td>
        <td>${esc(d.company || d.customer || "–")}${d.company && d.customer ? `<div class="hint">${esc(d.customer)}</div>` : ""}</td>
        <td class="hide-sm">${esc(d.title || "")}<div class="hint">${(d.line_count === 1 ? t("1 line") : t("{n} lines", { n: d.line_count }))}</div></td>
        <td class="hide-sm">${d.issue_date ? fmtDay(d.issue_date) : "–"}${d.due_date && ["sent", "overdue", "expired"].includes(d.state) ? `<div class="hint">${d.kind === "quote" ? t("valid until") : t("due")} ${fmtDay(d.due_date)}</div>` : ""}</td>
        <td class="r num biz-strong">${money((d.kind === "credit" ? -1 : 1) * d.total)}</td>
        <td>${docState(d)}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="panel">${emptyState({ art: "edit", title: listQ ? t("Nothing found") : listKind === "quote" ? t("No quotes yet") : t("No invoices yet"),
        text: listKind === "quote" ? t("Work out a price in the calculator and make it a quote with one click, or start with an empty quote.") : t("Invoices are made from an accepted quote or an order. You can also write one from scratch."),
        actions: listKind === "quote" ? `<a class="btn primary" href="#/business/calc">${icon("sparkles")}${t("Open the price calculator")}</a> <button class="btn" data-new="quote">${t("Empty quote")}</button>`
          : `<button class="btn primary" data-new="invoice">${t("New invoice")}</button>` })}</div>`}`;
  $$("[data-k]", main).forEach((b) => b.onclick = () => { location.hash = `#/business/quotes/${b.dataset.k === "quote" ? "quotes" : "invoices"}`; });
  $$("tr[data-id]", main).forEach((tr) => tr.onclick = () => { location.hash = `#/business/quotes/${tr.dataset.id}`; });
  const s = $(".doc-search", main);
  let tm;
  s.oninput = () => { clearTimeout(tm); tm = setTimeout(() => { listQ = s.value.trim(); renderDocs(main).then(() => { const x = $(".doc-search"); x.focus(); x.setSelectionRange(x.value.length, x.value.length); }); }, 250); };
  const make = async (kind) => {
    const d = await act(() => api("/api/business/docs", { method: "POST", body: { kind } }));
    if (d) location.hash = `#/business/quotes/${d.id}`;
  };
  $("#new-quote").onclick = () => make("quote");
  $("#new-invoice").onclick = () => make("invoice");
  $$("[data-new]", main).forEach((b) => b.onclick = () => make(b.dataset.new));
  $("#doc-settings").onclick = docSettingsForm;
  $("#doc-setup")?.addEventListener("click", docSettingsForm);
}

// ================================================================ one document
export async function renderDoc(main, id) {
  const [d, products] = await Promise.all([api(`/api/business/docs/${id}`), api("/api/business/products").catch(() => [])]);
  await loadSettings();
  B.hold = d.editable;  // don't redraw under the user's hands while they edit
  const lines = d.lines.map(cleanLine);
  const back = d.kind === "quote" ? "quotes" : "invoices";
  main.innerHTML = `<div class="page-head"><a class="btn sm" href="#/business/quotes/${back}">← ${t(d.kind === "quote" ? "Quotes" : "Invoices")}</a>
      <h1>${esc(docName(d))}</h1>${docState(d)}<span class="spacer"></span>
      <span class="hint" id="doc-saved"></span>
      <a class="btn" href="/api/business/docs/${d.id}/pdf" target="_blank" rel="noopener">${icon("expand")}${t("Show PDF")}</a>
      <a class="btn" href="/api/business/docs/${d.id}/pdf?download=1">${icon("download")}${t("Download")}</a></div>
    ${nextStep(d)}
    <div class="doc-grid">
      <div class="doc-main">
        <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Lines")}</h2>
          ${d.editable ? `<a href="#/business/calc/add/${d.id}">${icon("sparkles")} ${t("Add from the calculator")}</a>` : ""}</div>
          <div class="doc-lines" id="doc-lines"></div>
          ${d.editable ? `<div class="btn-row biz-pad"><button class="btn sm" id="add-line">${icon("plus")}${t("Add line")}</button>
            ${products.length ? `<select class="input sm" id="add-product" aria-label="${t("Add a product")}"><option value="">${t("+ Add a product…")}</option>
              ${products.filter((p) => !p.archived).map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select>` : ""}</div>` : ""}
          <div class="doc-totals" id="doc-totals"></div>
        </section>
        ${!d.editable ? roTexts(d) : `<section class="panel biz-block"><div class="biz-block-head"><h2>${t("Text on the document")}</h2></div>
          <div class="form biz-pad">
            ${field("title", t("Heading"), { value: d.title, attrs: `maxlength="200" ${ro(d)} placeholder="${esc(t("E.g. 100 keyrings for the summer party"))}"` })}
            ${area("intro", t("Text above the lines"), d.intro, d, t("E.g. Thank you for your enquiry. Here is our offer."))}
            ${area("note", d.kind === "quote" ? t("Terms under the lines") : t("Note under the lines"), d.note, d, d.kind === "quote" ? t("E.g. Delivery about 2 weeks after you accept.") : "")}
          </div></section>`}
      </div>
      <aside class="doc-side">
        ${!d.editable ? roSide(d) : `<section class="panel biz-block"><div class="biz-block-head"><h2>${t("Customer")}</h2>
          ${d.editable ? `<button class="btn sm ghost" id="pick-cust">${icon("search")}${t("Earlier customers")}</button>` : ""}</div>
          <div class="form biz-pad doc-cust">
            ${field("company", t("Company"), { value: d.company, attrs: `maxlength="120" ${ro(d)}` })}
            ${field("customer", t("Name"), { value: d.customer, attrs: `maxlength="120" ${ro(d)}` })}
            ${field("address", t("Address"), { value: d.address, attrs: `maxlength="300" ${ro(d)}` })}
            <div class="two">${field("zip", t("Postcode"), { value: d.zip, attrs: `maxlength="20" ${ro(d)}` })}${field("city", t("City"), { value: d.city, attrs: `maxlength="80" ${ro(d)}` })}</div>
            <div class="two">${field("country", t("Country"), { value: d.country, attrs: `maxlength="60" ${ro(d)}` })}${field("vat_number", t("CVR / VAT no."), { value: d.vat_number, attrs: `maxlength="40" ${ro(d)}` })}</div>
            <div class="two">${field("email", t("Email"), { value: d.email, type: "email", attrs: `maxlength="120" ${ro(d)}` })}${field("phone", t("Phone"), { value: d.phone, attrs: `maxlength="40" ${ro(d)}` })}</div>
            ${field("reference", t("Their reference"), { value: d.reference, attrs: `maxlength="120" ${ro(d)}`, hint: t("E.g. their order number or contact person.") })}
          </div></section>
        <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Details")}</h2></div>
          <div class="form biz-pad">
            <div class="two">${field("issue_date", t("Date"), { type: "date", value: d.issue_date || "", attrs: ro(d), hint: d.kind === "invoice" && !d.number ? t("Empty: the day you issue it") : "" })}
              ${field("due_date", d.kind === "quote" ? t("Valid until") : t("Pay by"), { type: "date", value: d.due_date || "", attrs: ro(d), hint: d.kind === "invoice" && !d.number ? t("Empty: {n} days after the date", { n: S.settings.payment_days }) : "" })}</div>
            <div class="field"><label>${t("Prices are shown")}</label><div class="segmented" id="doc-who" role="group">
              <button type="button" data-private="0" aria-pressed="${!d.private}" ${d.editable ? "" : "disabled"}>${t("excl. VAT (business)")}</button>
              <button type="button" data-private="1" aria-pressed="${d.private}" ${d.editable ? "" : "disabled"}>${t("incl. VAT (private)")}</button></div></div>
            <div class="two">${field("discount_pct", t("Discount"), { type: "number", value: d.discount_pct || "", attrs: `min="0" max="100" step="any" placeholder="0" ${ro(d)}`, unit: "%" })}
              ${field("vat_pct", t("VAT"), { type: "number", value: d.vat_pct, attrs: `min="0" max="100" step="any" ${ro(d)}`, unit: "%" })}</div>
            <div class="field"><label for="f-lang">${t("Language on the PDF")}</label><select id="f-lang" name="lang" ${d.editable ? "" : "disabled"}>
              <option value="da" ${d.lang === "da" ? "selected" : ""}>Dansk</option><option value="en" ${d.lang === "en" ? "selected" : ""}>English</option></select></div>
            ${noteField(d)}
          </div></section>`}
        ${linksHtml(d)}
      </aside>
    </div>
    <div class="btn-row biz-foot"><button class="btn" id="dup">${t("Copy")}</button><span class="spacer"></span>
      ${d.kind === "quote" || d.status === "draft" ? `<button class="btn danger-ghost" id="del">${t("Delete")}</button>` : ""}</div>`;

  const saved = $("#doc-saved");
  let saveTm, dirty = false;
  const collect = () => {
    const body = {};
    $$(".doc-grid [name]", main).forEach((el) => {
      if (el.closest(".doc-line")) return;
      body[el.name] = el.type === "number" ? (el.value === "" ? 0 : +el.value) : el.value;
    });
    body.issue_date ||= null; body.due_date ||= null;
    if (d.editable) { body.lines = lines; body.private = d.private; }
    return body;
  };
  const save = async () => {
    clearTimeout(saveTm);
    if (!dirty) return;
    dirty = false;
    saved.textContent = t("Saving…");
    try {
      const r = await api(`/api/business/docs/${d.id}`, { method: "PUT", body: collect() });
      Object.assign(d, r);
      drawTotals();
      saved.textContent = t("Saved");
    } catch (e) { saved.textContent = ""; toast(e.message, "err"); }
  };
  const later = () => { dirty = true; saved.textContent = ""; clearTimeout(saveTm); saveTm = setTimeout(save, 700); };
  $(".doc-grid", main).addEventListener("input", (e) => { if (!e.target.closest(".doc-line")) later(); });
  $$("a[href*='/pdf'], a[href*='/calc/add']", main).forEach((a) => a.addEventListener("click", save));
  window.addEventListener("hashchange", save, { once: true });

  // ---- lines editor
  const unitSel = (u) => `<select name="unit" aria-label="${t("Unit")}">${[["pcs", t("pcs")], ["hours", t("hours")], ["none", "–"]].map(([v, l]) => `<option value="${v}" ${u === v ? "selected" : ""}>${l}</option>`).join("")}</select>`;
  const vatF = () => 1 + (d.vat_pct || 0) / 100;
  const shown = (v) => d.private ? v * vatF() : v;
  function drawLines() {
    const el = $("#doc-lines");
    if (!lines.length) {
      el.innerHTML = `<p class="hint biz-pad">${d.editable ? t("No lines yet. Add one from the calculator, a product, or write it yourself.") : t("No lines.")}</p>`;
      return;
    }
    el.innerHTML = `<div class="doc-line doc-line-head"><span>${t("Description")}</span><span class="r">${t("Quantity")}</span><span></span>
        <span class="r">${t("Price")} ${d.private ? t("incl. VAT") : t("excl. VAT")}</span><span class="r">${t("Amount")}</span><span></span></div>` +
      lines.map((l, i) => d.editable ? `<div class="doc-line" data-i="${i}">
        <textarea name="description" rows="1" maxlength="1000" aria-label="${t("Description")}" placeholder="${esc(t("What the customer gets"))}">${esc(l.description)}</textarea>
        <input name="qty" type="number" min="0" step="any" value="${+l.qty}" aria-label="${t("Quantity")}">
        ${unitSel(l.unit)}
        <input name="unit_price" type="number" step="any" value="${+shown(l.unit_price).toFixed(4)}" aria-label="${t("Price")}">
        <span class="r num biz-strong">${money(shown(l.qty * l.unit_price))}</span>
        <button type="button" class="btn sm ghost icon-only" data-rm aria-label="${t("Remove")}">${icon("x")}</button>
        ${l.cost != null ? `<span class="hint doc-line-cost">${t("Your cost {c} per piece · profit {p}", { c: money(l.cost), p: money(l.qty * (l.unit_price - l.cost)) })}${l.calc ? ` · <a href="#" data-recalc="${i}">${t("open in calculator")}</a>` : ""}</span>` : ""}
      </div>` : `<div class="doc-line ro"><span>${esc(l.description).replace(/\n/g, "<br>")}</span><span class="r num">${num(l.qty, 2)}</span><span>${l.unit === "none" ? "" : t(l.unit)}</span>
        <span class="r num">${money(shown(l.unit_price))}</span><span class="r num biz-strong">${money(shown(l.qty * l.unit_price))}</span><span></span></div>`).join("");
    $$(".doc-line[data-i]", el).forEach((row) => {
      const l = lines[+row.dataset.i];
      const ta = row.querySelector("textarea");
      const fit = () => { ta.style.height = "auto"; ta.style.height = `${ta.scrollHeight + 2}px`; };
      requestAnimationFrame(fit);
      row.addEventListener("input", (e) => {
        const n = e.target.name;
        if (n === "description") { l.description = e.target.value; fit(); }
        else if (n === "qty") l.qty = +e.target.value || 0;
        else if (n === "unit_price") l.unit_price = (+e.target.value || 0) / (d.private ? vatF() : 1);
        else if (n === "unit") l.unit = e.target.value;
        row.querySelector(".biz-strong").innerHTML = money(shown(l.qty * l.unit_price));
        later();
      });
      row.querySelector("[data-rm]").onclick = () => { lines.splice(+row.dataset.i, 1); drawLines(); later(); };
      row.querySelector("[data-recalc]")?.addEventListener("click", (e) => { e.preventDefault(); openInCalc(l); });
    });
  }
  function drawTotals() {
    const el = $("#doc-totals");
    const f = d.private ? vatF() : 1;
    el.innerHTML = `<dl class="calc-sum">
      ${d.discount ? `<div><dt>${t("Subtotal")}</dt><dd>${money(d.subtotal * f)}</dd></div><div><dt>${t("Discount {p} %", { p: num(d.discount_pct, 1) })}</dt><dd>−${money(d.discount * f)}</dd></div>` : ""}
      ${d.private ? `<div class="tot"><dt>${t("Total")}</dt><dd>${money(d.total)}</dd></div><div><dt>${t("Of which VAT")}</dt><dd>${money(d.vat)}</dd></div>`
        : `<div><dt>${t("Total excl. VAT")}</dt><dd>${money(d.net)}</dd></div><div><dt>${t("VAT {p} %", { p: num(d.vat_pct, 1) })}</dt><dd>${money(d.vat)}</dd></div>
           <div class="tot"><dt>${t("Total incl. VAT")}</dt><dd>${money(d.total)}</dd></div>`}
      ${d.profit != null ? `<div class="calc-profit small"><dt>${t("Your profit (only you see this)")}</dt><dd>${money(d.profit)}</dd></div>` : ""}
    </dl>`;
  }
  drawLines(); drawTotals();

  $("#add-line")?.addEventListener("click", () => {
    lines.push({ description: "", qty: 1, unit: "pcs", unit_price: 0, cost: null, product_id: null, file_id: null, calc: null });
    drawLines(); $$("#doc-lines textarea").at(-1)?.focus();
  });
  $("#add-product")?.addEventListener("change", (e) => {
    const p = products.find((x) => x.id === +e.target.value);
    e.target.value = "";
    if (!p) return;
    // product prices are shop prices incl. VAT; on a business quote they are shown without
    lines.push({ description: p.name, qty: 1, unit: "pcs", unit_price: +(p.price / vatF()).toFixed(4), cost: p.unit_cost_effective ?? null, product_id: p.id, file_id: p.file_id || null, calc: null });
    drawLines(); later();
  });
  $$("#doc-who button", main).forEach((b) => b.onclick = () => {
    if (!d.editable) return;
    d.private = b.dataset.private === "1";
    $$("#doc-who button", main).forEach((x) => x.setAttribute("aria-pressed", x === b));
    drawLines(); drawTotals(); later();
  });
  $("#pick-cust")?.addEventListener("click", () => pickCustomer((c) => {
    for (const [k, v] of Object.entries(c)) { const el = $(`.doc-cust [name=${k}]`, main); if (el) el.value = v || ""; }
    later();
  }));
  $("#dup").onclick = async () => {
    await save();
    const r = await act(() => api(`/api/business/docs/${d.id}/duplicate`, { method: "POST" }), t("Copied"));
    if (r) location.hash = `#/business/quotes/${r.id}`;
  };
  $("#del")?.addEventListener("click", async () => {
    if (!await confirmModal(t("Delete {doc}?", { doc: docName(d) }), t("It can't be undone."), t("Delete"), true)) return;
    dirty = false;
    if (await act(() => api(`/api/business/docs/${d.id}`, { method: "DELETE" }).then(() => true), t("Deleted"))) location.hash = `#/business/quotes/${back}`;
  });
  bindNext(main, d, save);

  function openInCalc(l) {
    const c = l.calc || {};
    S.calc = { ...CALC_DEFAULT, ...c, name: l.description, qty: Math.max(1, Math.round(l.qty)), private: d.private,
      product_id: l.product_id, file_id: l.file_id, source: c.source || "manual", price_per_kg: c.price_per_kg ?? S.rates?.price_per_kg ?? null };
    save().then(() => { location.hash = `#/business/calc/add/${d.id}`; });
  }
}

const noteField = (d) => `<div class="field"><label for="f-internal_note">${t("Your own note")}</label>
  <textarea id="f-internal_note" name="internal_note" rows="2" maxlength="3000" placeholder="${esc(t("Only you see this."))}">${esc(d.internal_note)}</textarea></div>`;

/** A locked document: plain text instead of empty read-only boxes. */
function roTexts(d) {
  const parts = [d.title && `<h3 class="doc-ro-title">${esc(d.title)}</h3>`, d.intro && `<p>${esc(d.intro).replace(/\n/g, "<br>")}</p>`,
    d.note && `<p class="hint">${esc(d.note).replace(/\n/g, "<br>")}</p>`].filter(Boolean);
  return parts.length ? `<section class="panel biz-block"><div class="biz-block-head"><h2>${t("Text on the document")}</h2></div>
    <div class="biz-pad doc-ro">${parts.join("")}</div></section>` : "";
}

function roSide(d) {
  const addr = [d.company, d.customer !== d.company ? d.customer : "", d.address, `${d.zip} ${d.city}`.trim(), d.country].filter(Boolean);
  const kv = (k, v) => v ? `<dt>${k}</dt><dd>${v}</dd>` : "";
  return `<section class="panel biz-block"><div class="biz-block-head"><h2>${t("Customer")}</h2></div>
    <div class="biz-pad biz-addr">${addr.map(esc).join("<br>") || `<span class="hint">${t("No address")}</span>`}
      ${d.email ? `<div><a href="mailto:${esc(d.email)}">${esc(d.email)}</a></div>` : ""}${d.phone ? `<div>${esc(d.phone)}</div>` : ""}</div>
    <dl class="kv biz-pad">${kv(t("CVR / VAT no."), esc(d.vat_number))}${kv(t("Their reference"), esc(d.reference))}
      ${kv(t("Date"), fmtDay(d.issue_date))}${kv(d.kind === "quote" ? t("Valid until") : t("Pay by"), d.kind !== "credit" ? fmtDay(d.due_date) : "")}
      ${kv(t("Prices are shown"), d.private ? t("incl. VAT (private)") : t("excl. VAT (business)"))}
      ${kv(t("Discount"), d.discount_pct ? `${num(d.discount_pct, 1)} %` : "")}${kv(t("Language on the PDF"), d.lang === "da" ? "Dansk" : "English")}</dl>
    <div class="form biz-pad">${noteField(d)}</div></section>`;
}

const ro = (d) => d.editable ? "" : "readonly";
const area = (name, label, value, d, ph = "") => `<div class="field"><label for="f-${name}">${label}</label>
  <textarea id="f-${name}" name="${name}" rows="3" maxlength="3000" ${ro(d)} placeholder="${esc(ph)}">${esc(value || "")}</textarea></div>`;

function linksHtml(d) {
  const rows = [];
  if (d.links.quote) rows.push(`<a href="#/business/quotes/${d.links.quote.id}">${t("Quote")} ${esc(d.links.quote.number)}</a>`);
  if (d.links.invoice) rows.push(`<a href="#/business/quotes/${d.links.invoice.id}">${t("Invoice")} ${esc(d.links.invoice.number)}</a>`);
  if (d.links.order) rows.push(`<a href="#/business/orders/${d.links.order.id}">${t("Order")} #${esc(d.links.order.number)}</a>`);
  for (const m of d.made) rows.push(`<a href="#/business/quotes/${m.id}">${t(KIND[m.kind])} ${esc(m.number || t("(draft)"))}</a>`);
  if (!rows.length) return "";
  return `<section class="panel biz-block"><div class="biz-block-head"><h2>${t("Linked")}</h2></div>
    <ul class="doc-links biz-pad">${rows.map((r) => `<li>${r}</li>`).join("")}</ul></section>`;
}

function nextStep(d) {
  const box = (cls, title, text, buttons) => `<div class="biz-next st-${cls}"><div><strong>${title}</strong><div class="hint">${text}</div></div>
    <span class="spacer"></span>${buttons}</div>`;
  const s = d.state;
  if (d.kind === "quote") {
    if (s === "draft") return box("idle", t("Send the quote to the customer"), t("Download the PDF and send it by email. Then mark it as sent, so you remember to follow up."),
      `<button class="btn primary" data-act="send">${icon("upload")}${t("Mark as sent")}</button>`);
    if (s === "sent" || s === "expired") return box(s === "expired" ? "paused" : "printing",
      s === "expired" ? t("The quote expired on {d}", { d: fmtDay(d.due_date) }) : t("Waiting for the customer's answer"),
      s === "expired" ? t("Still interested? Change the date and send it again.") : t("When they say yes, PrintFarm can make the order and the invoice."),
      `<button class="btn" data-act="decline">${t("They said no")}</button><button class="btn success" data-act="accept">${icon("check")}${t("They said yes")}</button>`);
    if (s === "accepted") {
      const inv = d.made.find((m) => m.kind === "invoice");
      return box("success", t("Accepted"), inv ? t("The invoice is made.") : t("Make the invoice when you deliver, or now if they pay up front."),
        `<button class="btn ghost" data-act="undo">${t("Undo")}</button>${inv ? `<a class="btn primary" href="#/business/quotes/${inv.id}">${t("Open the invoice")}</a>` : `<button class="btn primary" data-act="invoice">${t("Make the invoice")}</button>`}`);
    }
    if (s === "declined") return box("cancelled", t("Declined"), t("Keep it for later, or copy it for a new quote."), `<button class="btn ghost" data-act="undo">${t("Undo")}</button>`);
  }
  if (d.kind === "invoice") {
    if (s === "draft") return box("idle", t("Check the invoice and issue it"), t("It gets the next invoice number ({n}) and can't be changed after that. Mistakes are fixed with a credit note.", { n: `${S.settings.invoice_prefix}${S.settings.next_invoice_number}` }),
      `<button class="btn primary" data-act="issue">${t("Issue invoice")}</button>`);
    if (s === "sent" || s === "overdue") return box(s === "overdue" ? "failed" : "printing",
      s === "overdue" ? t("Overdue since {d}", { d: fmtDay(d.due_date) }) : t("Waiting for payment"),
      s === "overdue" ? t("Send the customer a friendly reminder with the PDF.") : t("Mark it paid when the money arrives. Due {d}", { d: fmtDay(d.due_date) }),
      `<button class="btn ghost" data-act="credit">${t("Make a credit note")}</button><button class="btn success" data-act="paid">${icon("check")}${t("Mark as paid")}</button>`);
    if (s === "paid") return box("success", t("Paid"), d.paid_at ? new Date(d.paid_at * 1000).toLocaleDateString(LOCALE, { dateStyle: "medium" }) : "",
      `<button class="btn ghost" data-act="unpaid">${t("Not paid after all")}</button><button class="btn ghost" data-act="credit">${t("Make a credit note")}</button>`);
    if (s === "credited") return box("cancelled", t("Cancelled with a credit note"), t("The invoice no longer counts."), "");
  }
  if (d.kind === "credit") return box("cancelled", t("Credit note"), t("Cancels invoice {n}. Send it to the customer.", { n: esc(d.links.invoice?.number || "") }), "");
  return "";
}

function bindNext(main, d, save) {
  const post = async (path, body, msg) => {
    await save();
    const r = await act(() => api(`/api/business/docs/${d.id}/${path}`, { method: "POST", body: body || {} }), msg);
    return r;
  };
  $$("[data-act]", main).forEach((b) => b.onclick = async () => {
    const a = b.dataset.act;
    let r;
    if (a === "send") r = await post("send", null, t("Marked as sent"));
    else if (a === "issue") {
      if (!await confirmModal(t("Issue the invoice?"), t("It gets number {n} and can't be changed after that.", { n: `${S.settings.invoice_prefix}${S.settings.next_invoice_number}` }), t("Issue invoice"))) return;
      r = await post("issue", null, t("The invoice is issued"));
      S.settings = null;
    } else if (a === "decline") r = await post("decide", { accepted: false }, t("Saved"));
    else if (a === "accept") return acceptForm(d, save);
    else if (a === "undo") r = await post("undo", null, t("Saved"));
    else if (a === "invoice") {
      const inv = await post("invoice", null, t("Invoice made"));
      if (inv) location.hash = `#/business/quotes/${inv.id}`;
      return;
    } else if (a === "paid" || a === "unpaid") r = await post("paid", { paid: a === "paid" }, a === "paid" ? t("Marked as paid") : t("Saved"));
    else if (a === "credit") {
      if (!await confirmModal(t("Make a credit note?"), t("The whole invoice is cancelled with a credit note in the invoice number series. Then you can make a new, correct invoice."), t("Make a credit note"), true)) return;
      const c = await post("credit", null, t("Credit note made"));
      S.settings = null;
      if (c) location.hash = `#/business/quotes/${c.id}`;
      return;
    }
    if (r) refresh();
  });
}

async function acceptForm(d, save) {
  await save();
  const prod = await api(`/api/business/docs/${d.id}/producible`);
  formModal(t("The customer said yes"), `
    <p>${t("Great! What should PrintFarm do now?")}</p>
    <div class="toggle-list">
      <label class="toggle-row"><span class="ti">${icon("box")}</span><span><strong>${t("Make an order")}</strong>
        <span class="hint">${prod.lines.length ? t("Then you can produce it, pack it and ship it like any other order. Lines that aren't products yet become products.") : t("None of the lines can be produced, so no order is needed.")}</span>
        ${prod.skipped.length && prod.lines.length ? `<span class="hint">${t("Not in the order: {x}", { x: esc(prod.skipped.join(", ")) })}</span>` : ""}</span>
        <span class="switch"><input type="checkbox" name="make_order" ${prod.lines.length ? "checked" : "disabled"}><span></span></span></label>
      <label class="toggle-row"><span class="ti">${icon("edit")}</span><span><strong>${t("Make the invoice now")}</strong>
        <span class="hint">${t("As a draft you can check before it gets a number. You can also do it later.")}</span></span>
        <span class="switch"><input type="checkbox" name="make_invoice"><span></span></span></label>
    </div>`,
  async (v) => {
    const r = await act(() => api(`/api/business/docs/${d.id}/decide`, { method: "POST", body: { accepted: true, make_order: !!v.make_order, make_invoice: !!v.make_invoice } }), t("The quote is accepted"));
    if (!r) return false;
    const inv = v.make_invoice && r.made.find((m) => m.kind === "invoice");
    if (inv) location.hash = `#/business/quotes/${inv.id}`; else refresh();
    return true;
  }, { okLabel: t("Accept the quote") });
}

async function pickCustomer(onPick) {
  const list = await api("/api/business/sales/customers");
  if (!list.length) { toast(t("No earlier customers yet")); return; }
  const { close } = formModal(t("Earlier customers"), `<input class="input" type="search" id="cust-q" placeholder="${esc(t("Search…"))}">
    <div class="cust-list" id="cust-list"></div>`, async () => false, { okLabel: t("Close") });
  const draw = (rows) => {
    $("#cust-list").innerHTML = rows.map((c, i) => `<button type="button" class="cust" data-i="${i}"><strong>${esc(c.company || c.customer)}</strong>
      <span class="hint">${esc([c.company ? c.customer : "", c.city, c.email].filter(Boolean).join(" · "))}</span></button>`).join("") || `<p class="hint">${t("Nothing found")}</p>`;
    $$("#cust-list .cust").forEach((b) => b.onclick = () => { onPick(rows[+b.dataset.i]); close(); });
  };
  draw(list);
  let tm;
  $("#cust-q").oninput = (e) => { clearTimeout(tm); tm = setTimeout(async () => draw(await api(`/api/business/sales/customers?q=${encodeURIComponent(e.target.value)}`)), 200); };
}

// ================================================================ your details (company, bank, logo, numbers)
async function docSettingsForm() {
  const s = await loadSettings(true), snd = s.sender || {};
  const { form } = formModal(t("Your details on quotes and invoices"), `
    <h3 class="biz-sub">${t("Logo")}</h3>
    <div class="doc-logo"><div class="doc-logo-img" id="logo-prev">${s.has_logo ? `<img src="/api/business/sales/logo?t=${Date.now()}" alt="">` : `<span class="hint">${t("No logo")}</span>`}</div>
      <div><label class="btn sm">${icon("upload")}${t("Choose a picture")}<input type="file" accept="image/png,image/jpeg,image/webp,image/gif" id="logo-file" hidden></label>
      ${s.has_logo ? `<button type="button" class="btn sm ghost" id="logo-del">${t("Remove")}</button>` : ""}
      <div class="hint">${t("PNG or JPG. A wide logo on a white or transparent background looks best.")}</div></div>
      <div class="field doc-color"><label for="f-color">${t("Colour")}</label><input id="f-color" name="color" type="color" value="${esc(s.color)}"></div></div>
    <h3 class="biz-sub">${t("Your company")}</h3>
    <div class="two">${field("s_name", t("Name / company"), { value: snd.name })}${field("vat_number", t("CVR / VAT no."), { value: s.vat_number, attrs: 'maxlength="40"' })}</div>
    ${field("s_address", t("Address"), { value: snd.address })}
    <div class="two">${field("s_zip", t("Postcode"), { value: snd.zip })}${field("s_city", t("City"), { value: snd.city })}</div>
    <div class="biz-three">${field("s_phone", t("Phone"), { value: snd.phone })}${field("s_email", t("Email"), { value: snd.email, type: "email" })}${field("website", t("Website"), { value: s.website, attrs: 'maxlength="100"' })}</div>
    <h3 class="biz-sub">${t("Payment")}</h3>
    <div class="biz-three">${field("bank_reg", t("Reg. no."), { value: s.bank_reg, attrs: 'maxlength="10"' })}${field("bank_account", t("Account no."), { value: s.bank_account, attrs: 'maxlength="30"' })}${field("mobilepay", "MobilePay", { value: s.mobilepay, attrs: 'maxlength="30"' })}</div>
    <div class="two">${field("iban", "IBAN", { value: s.iban, attrs: 'maxlength="40"', hint: t("For customers abroad.") })}${field("swift", "SWIFT / BIC", { value: s.swift, attrs: 'maxlength="15"' })}</div>
    <div class="two">${field("payment_days", t("Days to pay"), { type: "number", value: s.payment_days, attrs: 'min="0" max="365"', unit: t("calendar days"), hint: t("8 days is common in Denmark.") })}
      ${field("quote_valid_days", t("A quote is valid for"), { type: "number", value: s.quote_valid_days, attrs: 'min="0" max="365"', unit: t("calendar days") })}</div>
    <h3 class="biz-sub">${t("Numbers")}</h3>
    <div class="two">${field("quote_prefix", t("Quote numbers start with"), { value: s.quote_prefix, attrs: 'maxlength="10" placeholder="T-"' })}${field("next_quote_number", t("Next quote number"), { type: "number", value: s.next_quote_number, attrs: 'min="1"' })}</div>
    <div class="two">${field("invoice_prefix", t("Invoice numbers start with"), { value: s.invoice_prefix, attrs: 'maxlength="10"' })}${field("next_invoice_number", t("Next invoice number"), { type: "number", value: s.next_invoice_number, attrs: 'min="1"', hint: t("Invoice numbers must follow each other without gaps.") })}</div>
    <h3 class="biz-sub">${t("Standard texts")}</h3>
    <div class="field"><label for="f-quote_terms">${t("Terms on new quotes")}</label><textarea id="f-quote_terms" name="quote_terms" rows="2" maxlength="3000" placeholder="${esc(t("E.g. Delivery about 2 weeks after you accept. Prices excl. shipping."))}">${esc(s.quote_terms)}</textarea></div>
    <div class="field"><label for="f-invoice_note">${t("Note on new invoices")}</label><textarea id="f-invoice_note" name="invoice_note" rows="2" maxlength="3000">${esc(s.invoice_note)}</textarea></div>
    ${field("footer", t("Small text at the bottom"), { value: s.footer, attrs: 'maxlength="300"' })}
    <div class="field"><label for="f-language">${t("Language on new documents")}</label><select id="f-language" name="language">
      <option value="" ${!s.language ? "selected" : ""}>${t("The language I use the app in")}</option><option value="da" ${s.language === "da" ? "selected" : ""}>Dansk</option><option value="en" ${s.language === "en" ? "selected" : ""}>English</option></select></div>`,
  async (v) => {
    const sender = { name: v.s_name, address: v.s_address, zip: v.s_zip, city: v.s_city, phone: v.s_phone, email: v.s_email };
    const body = {};
    for (const k of ["vat_number", "website", "bank_reg", "bank_account", "mobilepay", "iban", "swift", "quote_prefix", "invoice_prefix",
      "quote_terms", "invoice_note", "footer", "language", "color"]) body[k] = v[k] ?? "";
    for (const k of ["payment_days", "quote_valid_days", "next_quote_number", "next_invoice_number"]) if (v[k] != null) body[k] = v[k];
    const ok = await act(async () => {
      B.settings = await api("/api/business/settings", { method: "PUT", body: { sender } });
      S.settings = await api("/api/business/sales/settings", { method: "PUT", body });
      return true;
    }, t("Saved"));
    if (ok) refresh();
    return !!ok;
  }, { wide: true });
  const fileIn = $("#logo-file", form);
  fileIn.onchange = async () => {
    const f = fileIn.files[0];
    if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    const r = await act(() => api("/api/business/sales/logo", { method: "POST", body: fd }), t("Logo saved"));
    window.dispatchEvent(new Event("pf:brand-refresh"));  // the app logo may come from this one
    if (r) { S.settings = r; $("#logo-prev").innerHTML = `<img src="/api/business/sales/logo?t=${Date.now()}" alt="">`; }
  };
  $("#logo-del", form)?.addEventListener("click", async () => {
    const r = await act(() => api("/api/business/sales/logo", { method: "DELETE" }), t("Logo removed"));
    window.dispatchEvent(new Event("pf:brand-refresh"));  // the app logo may come from this one
    if (r) { S.settings = r; $("#logo-prev").innerHTML = `<span class="hint">${t("No logo")}</span>`; }
  });
}
