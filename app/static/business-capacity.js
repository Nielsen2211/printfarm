// Business module: the capacity calendar (tab "Calendar"). One plan for every production run and open order
// on the same printers, "Can we make it?" for a new order, and the dates the run cards and orders show.
// Server side: app/business/capacity.py.
import "./lang/da/business-capacity.js";
import { $, esc, api, icon } from "./ui.js";
import { t, LOCALE } from "./i18n.js";
import { B, num, fmtDay, today } from "./pages/business.js";

const C = { days: 14, ask: null, last: null };

export const STATE = {
  ok: ["success", "On time"],
  risk: ["paused", "At risk"],
  late: ["failed", "Late"],
  none: ["offline", "No deadline"],
  unknown: ["offline", "Not planned"],
};
const PACE = {
  measured: "Time per plate measured on your last plates.",
  file: "Time per plate from the print file.",
  product: "Time per plate from the product.",
  guess: "No time per plate on the product, so 2 h is guessed.",
};

export const statePill = (s) => `<span class="badge st-${STATE[s][0]}">${t(STATE[s][1])}</span>`;

// "Tue 15 Dec 14:00", or "today 14:00" / "tomorrow 14:00"
export function fmtWhen(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), now = new Date();
  const days = Math.round((new Date(d.toDateString()) - new Date(now.toDateString())) / 86400000);
  const clock = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  if (days === 0) return `${t("today")} ${clock}`;
  if (days === 1) return `${t("tomorrow")} ${clock}`;
  return `${d.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" })} ${clock}`;
}

const slack = (n) => n == null ? "" : n === 0 ? t("On the day") : n > 0
  ? (n === 1 ? t("1 day to spare") : t("{n} days to spare", { n }))
  : (n === -1 ? t("1 day late") : t("{n} days late", { n: -n }));

export const loadCapacity = (days = 14) => api(`/api/business/capacity?days=${days}`).catch(() => null);

// ---------------------------------------------------------------- page
export async function renderCalendar(main) {
  const [c, products] = await Promise.all([loadCapacity(C.days), api("/api/business/products")]);
  if (!c) throw new Error(t("The calendar couldn't be worked out"));
  C.last = c;
  const s = c.schedule;
  const day = s.mode === "rounds" ? t("{n} set times a day", { n: s.rounds.length })
    : s.awake_from === s.awake_to ? t("Plates are cleared all day") : `${t("Working hours")} ${s.awake_from}–${s.awake_to}`;
  const deliveries = [
    ...c.orders.map((o) => ({ ...o, href: `#/business/orders/${o.id}`, name: `#${o.number}`, sub: o.customer, pcs: o.ready ? o.units : o.missing_units })),
    ...c.demands.filter((d) => d.kind === "run" && !d.order_id).map((d) => ({ ...d, href: "#/business/runs", name: d.product, sub: d.label, pcs: d.units })),
  ].sort((a, b) => (a.due_date || "9999").localeCompare(b.due_date || "9999") || (a.finish || 9e12) - (b.finish || 9e12));
  main.innerHTML = `<div class="page-head"><h1>${t("Capacity")}</h1><span class="spacer"></span></div>
    <p class="cap-lead">${c.printers.length === 1 ? t("1 printer") : t("{n} printers", { n: c.printers.length })} · ${esc(day)}
      ${B.queue !== false ? ` · <a href="#/plan">${t("Change hours")}</a>` : ""}
      ${c.left_out.length ? `<br><span class="hint">${t("Not counted")}: ${c.left_out.map((p) => `${esc(p.name)} (${esc(t(p.reason))})`).join(", ")}</span>` : ""}</p>
    ${!c.printers.length ? `<p class="biz-warn cap-lead">${t("No printer can print right now, so nothing can be planned.")}</p>` : ""}
    <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Can we make it?")}</h2></div>
      ${products.length ? `<form class="cap-ask biz-pad" id="cap-ask">
        <div class="field"><label for="cap-p">${t("Product")}</label><select id="cap-p" name="product_id">
          ${products.map((p) => `<option value="${p.id}" ${C.ask?.product_id === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
        <div class="field"><label for="cap-q">${t("Pcs")}</label><input id="cap-q" name="qty" type="number" min="1" required value="${C.ask?.qty || ""}" placeholder="500"></div>
        <div class="field"><label for="cap-by">${t("By")} <span class="hint">${t("Optional")}</span></label><input id="cap-by" name="by" type="date" min="${today()}" value="${C.ask?.by || ""}"></div>
        <button class="btn primary">${t("Work it out")}</button></form>
        <div id="cap-answer"></div>` : `<p class="hint biz-pad">${t("Create a product first")}</p>`}
    </section>
    <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Deliveries")}</h2>
      ${c.at_risk ? `<span class="badge st-paused">${c.at_risk === 1 ? t("1 at risk") : t("{n} at risk", { n: c.at_risk })}</span>` : ""}</div>
      ${deliveries.length ? `<div class="biz-table"><table class="cap-deliv"><thead><tr><th>${t("Order")}</th><th class="r">${t("Pcs")}</th><th>${t("Deadline")}</th>
        <th>${t("Ready approx.")}</th><th>${t("Status")}</th></tr></thead><tbody>
        ${deliveries.map((d) => `<tr class="click" data-href="${d.href}"><td><strong>${esc(d.name)}</strong>${d.sub ? ` <span class="hint">${esc(d.sub)}</span>` : ""}</td>
          <td class="r num">${num(d.pcs)}</td><td class="num" data-l="${esc(t("Deadline"))}">${d.due_date ? fmtDay(d.due_date) : "–"}</td>
          <td class="num" data-l="${esc(t("Ready approx."))}">${d.ready ? t("Ready to pack") : d.finish ? fmtWhen(d.finish) : t("Not within {n} days", { n: c.horizon_days })}</td>
          <td>${statePill(d.state)} <span class="hint">${slack(d.slack_days)}</span></td></tr>`).join("")}
        </tbody></table></div>` : `<p class="hint biz-pad">${t("No open orders or production runs.")}</p>`}
    </section>
    <section class="panel biz-block"><div class="biz-block-head"><h2>${t("Day by day")}</h2></div>
      <ol class="cap-days">${c.days.map(dayRow).join("")}</ol>
      ${C.days < Math.min(c.horizon_days, c.plan_days) ? `<p class="biz-pad"><button class="btn sm" id="cap-more">${t("Show more days")}</button></p>` : ""}
    </section>`;
  main.querySelectorAll("tr[data-href]").forEach((tr) => tr.onclick = () => { location.hash = tr.dataset.href; });
  $("#cap-more")?.addEventListener("click", () => { C.days = Math.min(c.horizon_days, C.days + 28); renderCalendar(main); });
  const form = $("#cap-ask");
  if (form) {
    form.onsubmit = (e) => { e.preventDefault(); ask(form); };
    if (C.ask) ask(form);
  }
}

function dayRow(d) {
  const date = new Date(d.day + "T12:00");
  const weekend = [0, 6].includes(date.getDay());
  return `<li class="cap-day${weekend ? " weekend" : ""}${d.day === today() ? " today" : ""}">
    <div class="cap-date"><b>${date.toLocaleDateString(LOCALE, { weekday: "short" })}</b><span>${date.toLocaleDateString(LOCALE, { day: "numeric", month: "short" })}</span></div>
    <div class="cap-load" title="${t("Printers busy {n} %", { n: d.load })}"><div class="bar"><i style="width:${d.load}%"></i></div><span class="hint num">${d.load} %</span></div>
    <div class="cap-made">${d.made.map((m) => `<span class="cap-chip${m.key ? "" : " other"}">${m.key ? esc(m.product) : t("Other prints")}${m.label ? ` <span class="hint">${esc(m.label)}</span>` : ""}
        <b class="num">${m.key ? `${num(m.units)} ${t("pcs")}` : ""}</b> <span class="hint num">${m.plates === 1 ? t("1 plate") : t("{n} plates", { n: m.plates })}</span></span>`).join("")
      || `<span class="hint">${t("Nothing planned")}</span>`}
      ${d.due.map((x) => `<a class="cap-due st-${STATE[x.state][0]}" href="${x.kind === "order" ? `#/business/orders/${x.id}` : "#/business/runs"}">${icon("clock")}${t("Deadline")}: ${esc(x.label)}</a>`).join("")}</div>
  </li>`;
}

async function ask(form) {
  const v = { product_id: +form.product_id.value, qty: +form.qty.value, by: form.by.value || null };
  if (!v.qty) return;
  C.ask = v;
  const out = $("#cap-answer");
  out.innerHTML = `<p class="biz-pad hint"><span class="spinner"></span></p>`;
  let a;
  try {
    a = await api(`/api/business/capacity/ask?product_id=${v.product_id}&qty=${v.qty}${v.by ? `&by=${v.by}` : ""}`);
  } catch (e) {
    out.innerHTML = `<p class="biz-pad biz-warn">${esc(e.message)}</p>`;
    return;
  }
  out.innerHTML = answerHtml(a);
}

function answerHtml(a) {
  const last = a.after_others, first = a.first;
  const when = (x) => x.finish ? `<strong>${fmtWhen(x.finish)}</strong>` : `<strong>${t("not within {n} days", { n: C.last?.horizon_days || 90 })}</strong>`;
  let head;
  if (!a.to_make) head = t("You have them in stock.");
  else if (a.by) head = a.can_make_it ? t("Yes, it can be ready by {day}.", { day: fmtDay(a.by) })
    : a.can_make_it_first ? t("Only if it goes before the other work.") : t("No, not by {day}.", { day: fmtDay(a.by) });
  const lines = [];
  if (a.to_make) {
    lines.push(`<dt>${t("After what's already planned")}</dt><dd>${when(last)}${a.by && last.by_units != null && last.by_units < a.qty ? ` <span class="hint">${t("{n} of {m} by then", { n: num(last.by_units), m: num(a.qty) })}</span>` : ""}</dd>`);
    if (first.finish !== last.finish) {
      lines.push(`<dt>${t("If it goes first")}</dt><dd>${when(first)}${a.by && first.by_units != null && first.by_units < a.qty ? ` <span class="hint">${t("{n} of {m} by then", { n: num(first.by_units), m: num(a.qty) })}</span>` : ""}</dd>`);
    }
    if (first.pushed.length) {
      lines.push(`<dt>${t("Then these would be late")}</dt><dd>${first.pushed.map((p) => `${esc(p.label)} <span class="hint">(${fmtDay(p.due_date)})</span>`).join(", ")}</dd>`);
    }
  }
  const facts = [
    a.from_stock ? t("{n} from stock", { n: num(a.from_stock) }) : "",
    a.to_make ? `${a.plates === 1 ? t("1 plate") : t("{n} plates", { n: num(a.plates) })} ${t("to print")}` : "",
    a.fail_pct ? t("{n} % extra for failed plates", { n: num(a.fail_pct, 1) }) : "",
  ].filter(Boolean).join(" · ");
  return `<div class="cap-answer biz-pad">
    ${head ? `<p class="cap-head ${a.by && !a.can_make_it ? "biz-warn" : ""}">${head}</p>` : ""}
    ${lines.length ? `<dl class="kv">${lines.join("")}</dl>` : ""}
    <p class="hint">${facts}${facts ? ". " : ""}${a.to_make ? t(PACE[a.pace]) : ""}</p></div>`;
}

// ---------------------------------------------------------------- dates on other pages
// The calendar's date for a run, so run cards don't each plan as if they had the printers alone.
export function runDates(c, runs) {
  if (!c) return runs;
  const by = Object.fromEntries(c.demands.filter((d) => d.kind === "run").map((d) => [d.run_id, d]));
  return runs.map((r) => {
    const d = by[r.id];
    return d ? { ...r, eta: d.finish, late: d.state === "risk" || d.state === "late", cal: true } : r;
  });
}

export function orderDate(c, id) {
  return c?.orders.find((o) => o.id === id) || null;
}
