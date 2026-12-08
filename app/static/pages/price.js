// "What should it cost?": the simple price calculator for hobby users, e.g. selling a print to a friend.
// Filament + electricity + printer wear + a little extra. No VAT, no quotes. Saved prices are stored as draft
// quotes, so they are there under Business → Quotes & invoices if the owner later turns the business part on.
// The full calculator for businesses is business-sales.js (#/business/calc).
import "../lang/da/business-sales.js";
import { registerPage } from "../router.js";
import { $, $$, esc, api, act, toast, icon, confirmModal } from "../ui.js";
import { t, LOCALE } from "../i18n.js";
import { withSymbol } from "../money.js";
import { moduleOn, profile } from "../store.js";

const P = { src: null, qty: 1, level: 25, hours: 1, minutes: 0, grams: 30, perKg: null, rates: null, last: null };
const LEVELS = [[0, "Just what it costs", "For family or a good friend."], [25, "A little extra", "Covers wear and your trouble."],
  [60, "A fair price", "What you'd ask a stranger."]];
const money = (v) => {
  const n = Number(v || 0), whole = Math.abs(n - Math.round(n)) < 0.005;
  return withSymbol(n.toLocaleString(LOCALE, { minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: whole ? 0 : 2 }), esc(P.rates?.currency || "kr"));
};
const fmtH = (h) => { const m = Math.round(h * 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} ${t("h")}${m % 60 ? ` ${m % 60} min` : ""}`; };

registerPage({
  id: "price", owner: true, title: "What should it cost?", icon: "sparkles", order: 70,
  when: () => !moduleOn("business") && profile() !== "inhouse",  // in-house: no selling, see Requests → Statistics
  match: /^price$/,
  async render(main) {
    P.rates = await api("/api/business/price/rates");
    if (P.perKg == null) P.perKg = P.rates.price_per_kg;
    draw(main);
  },
});

function draw(main) {
  main.innerHTML = `<div class="page-head"><div><h1>${t("What should it cost?")}</h1>
      <p class="sub">${t("A fair price for a print, e.g. for a friend.")}</p></div>
      ${moduleOn("business") ? `<span class="spacer"></span><a class="btn" href="#/business/calc">${t("Open the full calculator")}</a>` : ""}</div>
    <div class="calc hobby">
      <section class="card calc-in form">
        <div class="field"><label for="h-search">${t("What did you print?")}</label>
          <input class="input" id="h-search" type="search" placeholder="${esc(t("Find a file in your library…"))}" autocomplete="off">
          <div class="calc-files" id="h-files"></div></div>
        <div class="hobby-row">
          <div class="field"><label for="h-h">${t("Print time")}</label><div class="biz-time calc-time">
            <div class="biz-unit"><input id="h-h" name="hours" type="number" min="0" value="${P.hours}"><span>${t("h")}</span></div>
            <div class="biz-unit"><input name="minutes" type="number" min="0" max="59" value="${P.minutes}" aria-label="${t("minutes")}"><span>min</span></div></div></div>
          <div class="field"><label for="h-g">${t("Filament")}</label><div class="biz-unit"><input id="h-g" name="grams" type="number" min="0" step="any" value="${P.grams}"><span>g</span></div></div>
          <div class="field"><label for="h-qty">${t("How many?")}</label>
            <div class="counter"><button type="button" data-step="-1" aria-label="−">−</button><input id="h-qty" name="qty" type="number" min="1" value="${P.qty}"><button type="button" data-step="1" aria-label="+">+</button></div></div>
        </div>
        <div class="field"><label>${t("Who is it for?")}</label>
          <div class="segmented hobby-levels" role="group">${LEVELS.map(([v, l]) => `<button type="button" data-level="${v}" aria-pressed="${P.level === v}">${t(l)}</button>`).join("")}</div>
          <span class="hint" id="h-level-hint">${t(LEVELS.find(([v]) => v === P.level)?.[2] || "")}</span></div>
      </section>
      <section class="card calc-out" id="h-out" aria-live="polite"><div class="empty"><span class="spinner"></span></div></section>
    </div>
    <section class="panel biz-block hobby-saved" id="h-saved" hidden></section>`;
  const form = $(".calc-in", main);
  form.addEventListener("input", (e) => {
    const n = e.target.name;
    if (n === "hours") P.hours = +e.target.value || 0;
    else if (n === "minutes") P.minutes = +e.target.value || 0;
    else if (n === "grams") P.grams = +e.target.value || 0;
    else if (n === "perKg") P.perKg = e.target.value === "" ? null : +e.target.value;
    else if (n === "qty") P.qty = Math.max(1, Math.round(+e.target.value || 1));
    else return;
    calc();
  });
  $$("[data-step]", main).forEach((b) => b.onclick = () => { P.qty = Math.max(1, P.qty + +b.dataset.step); $("#h-qty").value = P.qty; calc(0); });
  $$("[data-level]", main).forEach((b) => b.onclick = () => {
    P.level = +b.dataset.level; $$("[data-level]", main).forEach((x) => x.setAttribute("aria-pressed", x === b));
    $("#h-level-hint").textContent = t(LEVELS.find(([v]) => v === P.level)[2]);
    calc(0);
  });
  const inp = $("#h-search", main), list = $("#h-files", main);
  let tm;
  const search = async () => {
    const r = await api(`/api/library/search?q=${encodeURIComponent(inp.value)}&limit=6`).catch(() => null);
    if (!r) { list.innerHTML = ""; return; }
    list.innerHTML = r.items.map((f) => `<button type="button" class="calc-file ${P.src?.file_id === f.id ? "on" : ""}" data-id="${f.id}">
      ${f.thumbnail_url ? `<img src="${esc(f.thumbnail_url)}" alt="">` : `<span class="calc-noimg">${icon("layers")}</span>`}
      <span><strong>${esc(f.name)}</strong><span class="hint">${f.est_time_s ? fmtH(f.est_time_s / 3600) : t("no print time")}${f.filament_g ? ` · ${Math.round(f.filament_g)} g` : ""}</span></span></button>`).join("")
      || (inp.value ? `<p class="hint">${t("No files found.")}</p>` : "");
    $$(".calc-file", list).forEach((b) => b.onclick = async () => {
      const s = await api(`/api/business/price/source?file_id=${b.dataset.id}`).catch((e) => { toast(e.message, "err"); return null; });
      if (!s) return;
      P.src = s;
      const m = Math.round(s.plate_minutes);
      P.hours = Math.floor(m / 60); P.minutes = m % 60; P.grams = s.filament_g;
      const mat = s.material && P.rates.materials.find((x) => x.material.toUpperCase() === s.material.toUpperCase());
      if (mat) P.perKg = mat.price_per_kg;
      draw(main);
    });
  };
  inp.oninput = () => { clearTimeout(tm); tm = setTimeout(search, 200); };
  search();
  calc(0);
  drawSaved();

  function calc(delay = 150) {
    clearTimeout(P.timer);
    P.timer = setTimeout(async () => {
      try {
        P.last = await api("/api/business/price", { method: "POST", body: { simple: true, qty: P.qty, units_per_plate: 1,
          plate_minutes: P.hours * 60 + P.minutes, filament_g: P.grams, price_per_kg: P.perKg, markup_pct: P.level } });
        result();
      } catch (e) { $("#h-out").innerHTML = `<div class="alert warn">${esc(e.message)}</div>`; }
    }, delay);
  }

  function result() {
    const r = P.last, out = $("#h-out");
    if (!out) return;
    const open = out.querySelector("details.more")?.open;
    const part = (k) => r.breakdown.find((b) => b.key === k)?.amount || 0;
    const wear = part("machine") + part("failures");
    out.innerHTML = `
      ${P.src ? `<div class="hobby-src">${P.src.thumbnail_url ? `<img src="${esc(P.src.thumbnail_url)}" alt="">` : ""}<strong>${esc(P.src.name)}</strong></div>` : ""}
      <div class="calc-price"><span class="label">${r.qty > 1 ? t("Price for {n} pieces", { n: r.qty }) : t("Price")}</span>
        <strong>${money(r.total)}</strong>
        ${r.qty > 1 ? `<span class="hint">${t("{v} per piece", { v: money(r.unit_price) })}</span>` : ""}</div>
      <details class="more"><summary>${t("How the price is made")}</summary>
      <ul class="calc-bars hobby-bars">
        <li><span class="calc-bl">${t("Filament")}<span class="hint">${Math.round(r.filament_g)} g</span></span><b>${money(part("filament"))}</b></li>
        <li><span class="calc-bl">${t("Filament price")}<span class="hint">${t("per kg")}</span></span>
          <span class="biz-unit hobby-kg"><input id="h-kg" name="perKg" type="number" min="0" step="any" value="${P.perKg ?? ""}" aria-label="${t("Price of a 1 kg roll")}"><span>${esc(P.rates.currency)}</span></span></li>
        <li><span class="calc-bl">${t("Electricity")}<span class="hint">${fmtH(r.print_hours)}</span></span><b>${money(part("energy"))}</b></li>
        <li><span class="calc-bl">${t("Printer wear and failed prints")}</span><b>${money(wear)}</b></li>
        ${r.profit > 0.005 ? `<li><span class="calc-bl">${t("Extra for you")}</span><b>${money(r.profit)}</b></li>` : ""}
      </ul>
      <p class="hint">${t("It costs you {c}. The price is rounded up to whole {cur}.", { c: money(r.cost), cur: esc(P.rates.currency) })}</p></details>
      <div class="hobby-save"><input class="input" id="h-who" maxlength="120" placeholder="${esc(t("Who is it for? (optional)"))}">
        <button class="btn primary" id="h-save">${icon("check")}${t("Save the price")}</button></div>`;
    if (open) out.querySelector("details.more").open = true;
    $("#h-save").onclick = save;
    $("#h-kg").onchange = (e) => { P.perKg = e.target.value === "" ? null : +e.target.value; calc(0); };
  }

  async function save() {
    const r = P.last;
    const who = $("#h-who").value.trim();
    const line = { description: P.src?.name || t("3D print"), qty: r.qty, unit: "pcs", unit_price: r.unit_price, cost: r.cost_per_unit,
      file_id: P.src?.file_id || null,
      calc: { units_per_plate: 1, plate_minutes: P.hours * 60 + P.minutes, filament_g: P.grams, price_per_kg: P.perKg, markup_pct: P.level, source: P.src ? "file" : "manual" } };
    // a hobby price is a draft quote without VAT, so it carries over when the business part is turned on
    const d = await act(() => api("/api/business/docs", { method: "POST", body: { kind: "quote", title: line.description, customer: who,
      private: true, vat_pct: 0, internal_note: t("Saved from \"What should it cost?\""), lines: [line] } }), t("Price saved"));
    if (d) drawSaved();
  }
}

async function drawSaved() {
  const el = $("#h-saved");
  const docs = await api("/api/business/docs?kind=quote").catch(() => []);
  if (!el) return;
  el.hidden = !docs.length;
  if (!docs.length) { el.innerHTML = ""; return; }
  el.innerHTML = `<div class="biz-block-head"><h2>${t("Saved prices")}</h2>${moduleOn("business") ? `<a href="#/business/quotes">${t("See all")}</a>` : ""}</div>
    <table><tbody>${docs.slice(0, 20).map((d) => `<tr><td><strong>${esc(d.title || t("3D print"))}</strong>${d.customer || d.company ? `<div class="hint">${esc(d.customer || d.company)}</div>` : ""}</td>
      <td class="hint">${d.issue_date ? new Date(d.issue_date + "T12:00").toLocaleDateString(LOCALE, { day: "numeric", month: "short" }) : ""}</td>
      <td class="r num biz-strong">${money(d.total)}</td>
      <td class="r"><button class="btn sm ghost icon-only" data-del="${d.id}" aria-label="${t("Delete")}">${icon("trash")}</button></td></tr>`).join("")}</tbody></table>
`;
  $$("[data-del]", el).forEach((b) => b.onclick = async () => {
    if (!await confirmModal(t("Delete the saved price?"), "", t("Delete"), true)) return;
    if (await act(() => api(`/api/business/docs/${b.dataset.del}`, { method: "DELETE" }).then(() => true))) drawSaved();
  });
}
