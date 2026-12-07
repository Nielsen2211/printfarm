// Statistics page: how many prints succeed, what they cost, and why they fail.
import "../lang/da/stats.js";
import { registerPage } from "../router.js";
import { t, LOCALE } from "../i18n.js";
import { $, esc, api, act, fmtDur, icon, pageHead, emptyState } from "../ui.js";
import { onMessage } from "../store.js";
import { openModal, closeModal, fmtG, fmtMoney, fmtNum } from "../modal.js";

export const REASON_LABEL = {
  adhesion: t("Came loose from the plate"), spaghetti: t("Spaghetti / broke"), clog: t("Clogged nozzle"),
  filament: t("Filament ran out / got stuck"), layer_shift: t("Layer shift"), warping: t("Warping / lifted"),
  stopped: t("Stopped by me"), power: t("Power or network"), other: t("Other"), unknown: t("Not given"),
};
const PERIODS = [[7, t("7 days")], [30, t("30 days")], [90, t("90 days")], [365, t("1 year")]];
const OUTCOME = { success: ["success", t("Finished")], failed: ["failed", t("Failed")], cancelled: ["offline", t("Stopped")] };

let days = 30, sum = null, jobs = [], jobFilter = "all", showAll = false;
const SHORT_LIST = 10;

/** One number in the strip at the top: value, label and an optional short line under it. */
const kpi = (v, l, sub = "", tone = "") => `<div class="kpi ${tone}"><div class="v">${v}</div><div class="l">${esc(l)}</div>${sub ? `<div class="s">${sub}</div>` : ""}</div>`;
const cur = () => sum?.currency || "kr";

registerPage({
  id: "stats", title: "Statistics", icon: "chart", order: 85,
  match: /^stats$/,
  render(main) {
    render(main);
    let timer;
    // a print that ends changes the numbers; refresh quietly
    const off = onMessage("filament.update", () => { clearTimeout(timer); timer = setTimeout(() => { if ($("#sbody") && $("#modal").hidden) load(); }, 1500); });
    return () => { off(); clearTimeout(timer); };
  },
});

async function render(main) {
  main.innerHTML = pageHead(t("Statistics"), t("Success, cost and why prints fail."),
    `<div class="segmented" role="group" aria-label="${t("Period")}">${PERIODS.map(([d, l]) => `<button data-d="${d}" aria-pressed="${d === days}">${l}</button>`).join("")}</div>`)
    + `<div id="sbody"><div class="empty"><span class="spinner"></span></div></div>`;
  main.querySelectorAll("[data-d]").forEach((b) => b.onclick = () => { days = +b.dataset.d; showAll = false; render(main); });
  await load();
}

async function load() {
  const [s, j] = await Promise.all([act(() => api(`/api/stats/summary?days=${days}`)), act(() => api(`/api/stats/jobs?days=${days}&limit=300`))]);
  if (!s || !j) return;
  sum = s; jobs = j;
  if ($("#sbody")) draw();
}


function draw() {
  const T = sum.totals, body = $("#sbody");
  if (!T.jobs) {
    body.innerHTML = `<div class="panel">${emptyState({ art: "chart", title: t("No prints in this period"),
      text: t("The statistics fill up by themselves as your printers print: how many succeed, what they cost and why they fail."),
      actions: `<a class="btn primary" href="#/">${t("To the overview")}</a>` })}</div>`;
    return;
  }
  const rate = T.success_rate;
  body.innerHTML = `
    <section class="kpis">
      ${kpi(fmtNum(T.jobs), t("prints"), [T.failed ? `${T.failed} ${t("failed")}` : "", T.cancelled ? `${T.cancelled} ${t("stopped")}` : ""].filter(Boolean).join(" · "))}
      ${kpi(rate == null ? "–" : `${fmtNum(rate, 1)}<small>%</small>`, t("succeed"), "", rate == null ? "" : rate >= 90 ? "good" : rate >= 75 ? "warn" : "bad")}
      ${kpi(`${fmtNum(T.hours, 0)}<small> ${t("h")}</small>`, t("print time"), `${fmtNum(T.kwh, 0)} kWh`)}
      ${kpi(fmtG(T.grams), t("filament used"), T.waste_grams ? `${fmtG(T.waste_grams)} ${t("wasted on failures")}` : "")}
      ${kpi(fmtMoney(T.cost, cur()), t("cost"), T.avg_cost_success == null ? "" : `${fmtMoney(T.avg_cost_success, cur())} ${t("per finished print")}`)}
    </section>
    <section class="card" style="margin-bottom:1.2rem"><div class="card-head"><h2>${t("Prints per day")}</h2></div>
      ${dayChart(sum.per_day)}
      <div class="legend"><span><i style="background:var(--done)"></i>${t("Finished")}</span><span><i style="background:var(--failed)"></i>${t("Failed")}</span><span><i style="background:var(--offline)"></i>${t("Stopped")}</span></div></section>
    <div class="cols wide">
      <section class="card"><div class="card-head"><h2>${t("Why do prints fail?")}</h2></div>${reasons()}</section>
      <section class="panel table-wrap"><div class="card-head" style="padding:1rem 1rem 0"><h2>${t("Printers")}</h2></div>${printers()}</section>
    </div>
    <section class="panel table-wrap" style="margin-bottom:1.2rem"><div class="card-head" style="padding:1rem 1rem 0"><h2>${t("What does printing cost?")}</h2>
      <span class="spacer"></span><span class="hint">${t("Average for finished prints")}</span></div>${items()}</section>
    ${sum.materials.length ? `<section class="card" style="margin-bottom:1.2rem"><div class="card-head"><h2>${t("Filament used per colour")}</h2></div>${materials()}</section>` : ""}
    <section class="panel table-wrap"><div class="card-head" style="padding:1rem 1rem 0"><h2>${t("Recent prints")}</h2><span class="spacer"></span>
      <div class="segmented" id="jf">${[["all", t("All")], ["failed", t("Failed")], ["success", t("Finished")]].map(([k, l]) => `<button data-k="${k}" aria-pressed="${jobFilter === k}">${l}</button>`).join("")}</div></div>
      <div id="jobs">${jobTable()}</div></section>`;
  body.querySelector("[data-allrows]")?.addEventListener("click", () => { showAll = true; draw(); });
  wireChart(body);
  body.querySelectorAll("#jf [data-k]").forEach((b) => b.onclick = () => { jobFilter = b.dataset.k; showAll = false; draw(); });
  wireJobs(body);
}

// ---- stacked bars per day (success / failed / cancelled), hover shows the numbers
function dayChart(perDay) {
  // drawn at the real width, so the labels keep their size on a phone ("none" below stretches the drawing)
  const W = Math.round(Math.min(1400, Math.max(280, (document.getElementById("main")?.clientWidth || 940) - 80))), H = 180, pad = { l: 28, r: 6, t: 8, b: 22 };
  const max = Math.max(1, ...perDay.map((d) => d.success + d.failed + d.cancelled));
  const step = niceStep(max), top = Math.ceil(max / step) * step;
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b, bw = iw / perDay.length, gap = Math.min(4, bw * 0.25);
  const y = (v) => pad.t + ih - (v / top) * ih;
  let grid = "";
  for (let v = 0; v <= top; v += step) grid += `<line x1="${pad.l}" x2="${W - pad.r}" y1="${y(v)}" y2="${y(v)}"/><text x="${pad.l - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  const every = Math.ceil(perDay.length / Math.max(3, Math.min(10, Math.floor(W / 75))));
  const bars = perDay.map((d, i) => {
    const x = pad.l + i * bw + gap / 2, w = Math.max(1, bw - gap);
    let acc = 0, segs = "";
    [["success", "var(--done)"], ["failed", "var(--failed)"], ["cancelled", "var(--offline)"]].forEach(([k, c]) => {
      if (!d[k]) return;
      const y0 = y(acc), y1 = y(acc + d[k]);
      segs += `<rect x="${x}" y="${y1 + (acc ? 1 : 0)}" width="${w}" height="${Math.max(1, y0 - y1 - (acc ? 1 : 0))}" rx="${Math.min(3, w / 3)}" fill="${c}"/>`;
      acc += d[k];
    });
    const label = i % every === 0 ? `<text x="${x + w / 2}" y="${H - 6}" text-anchor="middle">${fmtDay(d.date, perDay.length)}</text>` : "";
    return `<g class="day" data-i="${i}">${segs}<rect x="${pad.l + i * bw}" y="${pad.t}" width="${bw}" height="${ih}" fill="transparent"/>${label}</g>`;
  }).join("");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${t("Prints per day")}"><g class="grid">${grid}</g>${bars}</svg>`;
}

function niceStep(max) {
  const raw = max / 4, mag = 10 ** Math.floor(Math.log10(raw)), n = raw / mag;
  return Math.max(1, (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * mag);
}
const fmtDay = (iso, n) => new Date(iso + "T12:00").toLocaleDateString(LOCALE, n > 60 ? { month: "short" } : { day: "numeric", month: "numeric" });

function wireChart(body) {
  let tip = document.querySelector(".tip");
  if (!tip) { tip = document.createElement("div"); tip.className = "tip"; tip.hidden = true; document.body.append(tip); }
  body.querySelectorAll(".chart .day").forEach((g) => {
    g.onmousemove = (e) => {
      const d = sum.per_day[+g.dataset.i];
      tip.innerHTML = `<strong>${new Date(d.date + "T12:00").toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "long" })}</strong><br>
        ${d.success} ${t("done")} · ${d.failed} ${t("failed")}${d.cancelled ? ` · ${d.cancelled} ${t("stopped")}` : ""} · ${fmtNum(d.hours, 1)} ${t("h")}`;
      tip.hidden = false;
      tip.style.left = Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8) + "px";
      tip.style.top = e.clientY + 14 + "px";
    };
    g.onmouseleave = () => tip.hidden = true;
  });
}

function reasons() {
  const r = sum.fail_reasons;
  if (!r.length) return `<div class="all-good">${t("No failed prints in this period.")}</div>`;
  const max = Math.max(...r.map((x) => x.count));
  const unknown = r.find((x) => x.reason === "unknown");
  return r.map((x) => `<div class="hbar"><span>${REASON_LABEL[x.reason] || esc(x.reason)}</span><span class="track"><i style="width:${100 * x.count / max}%;${x.reason === "unknown" ? "background:var(--offline)" : ""}"></i></span><span class="n">${x.count}</span></div>`).join("")
    + (unknown ? `<p class="hint" style="margin:.6rem 0 0">${t("Pick a reason on the failed prints below.")}</p>` : "");
}

function printers() {
  const rows = sum.per_printer.filter((p) => p.jobs);
  if (!rows.length) return `<p class="hint">–</p>`;
  return `<table><thead><tr><th>${t("Printer")}</th><th>${t("Print")}</th><th>${t("Success")}</th><th class="hide-sm">${t("Hours")}</th><th class="hide-sm">${t("Utilisation")}</th></tr></thead><tbody>
    ${rows.map((p) => `<tr><td><strong>${esc(p.name)}</strong></td><td class="num">${p.jobs}${p.failed ? ` <span class="badge st-failed">${p.failed === 1 ? t("1 failure") : t("{n} failures", { n: p.failed })}</span>` : ""}</td>
      <td class="num">${p.success_rate == null ? "–" : fmtNum(p.success_rate, 0) + "%"}</td><td class="num hide-sm">${fmtNum(p.hours, 0)}</td>
      <td class="hide-sm" style="min-width:90px"><div class="bar"><i style="width:${p.utilization}%"></i></div><span class="hint">${fmtNum(p.utilization, 0)}%</span></td></tr>`).join("")}</tbody></table>`;
}

function items() {
  const rows = sum.items;
  return `<table><thead><tr><th>${t("Print")}</th><th>${t("Quantity")}</th><th class="hide-sm">${t("Success")}</th><th class="hide-sm">${t("Duration")}</th><th class="hide-sm">${t("Filament")}</th><th>${t("Price")}</th></tr></thead><tbody>
    ${rows.map((x) => `<tr><td><strong>${esc(x.name)}</strong></td><td class="num">${x.jobs}</td><td class="num hide-sm">${x.success_rate == null ? "–" : fmtNum(x.success_rate, 0) + "%"}</td>
      <td class="num hide-sm">${x.avg_hours == null ? "–" : fmtDur(x.avg_hours * 3600)}</td><td class="num hide-sm">${x.avg_grams ? fmtG(x.avg_grams) : "–"}</td>
      <td class="num"><strong>${x.avg_cost == null ? "–" : fmtMoney(x.avg_cost, cur())}</strong></td></tr>`).join("")}</tbody></table>`;
}

function materials() {
  const max = Math.max(...sum.materials.map((m) => m.grams));
  return sum.materials.map((m) => `<div class="hbar"><span style="display:flex;gap:.5rem;align-items:center"><span class="sw sm" style="--c:${esc(m.color_hex || "#888")}"></span>${esc(m.color_name || "")} ${esc(m.material || t("Unknown"))}</span>
    <span class="track"><i style="width:${100 * m.grams / max}%;background:var(--accent)"></i></span><span class="n">${fmtG(m.grams)}</span></div>`).join("");
}

function jobTable() {
  const all = jobs.filter((j) => j.outcome && (jobFilter === "all" || j.outcome === jobFilter));
  const list = all.slice(0, showAll ? 100 : SHORT_LIST);
  if (!list.length) return `<div class="empty"><p>${t("No prints.")}</p></div>`;
  const more = all.length > list.length ? `<div class="more-row">${showAll
    ? `<a class="btn sm ghost" href="#/history">${t("See all in History")}${icon("chevron")}</a>`
    : `<button class="btn sm ghost" data-allrows>${t("Show more")} (${all.length - list.length})</button>`}</div>` : "";
  return `<table><thead><tr><th>${t("Print")}</th><th class="hide-sm">${t("Printer")}</th><th class="hide-sm">${t("Started")}</th><th class="hide-sm">${t("Duration")}</th><th class="hide-sm">${t("Filament")}</th><th>${t("Price")}</th><th>${t("Result")}</th></tr></thead><tbody>
    ${list.map((j) => {
      const o = OUTCOME[j.outcome];
      const when = new Date(j.started_at * 1000).toLocaleString(LOCALE, { dateStyle: "short", timeStyle: "short" });
      return `<tr class="link" data-job="${j.id}"><td><strong>${esc(j.name || "–")}</strong><div class="hint"><span class="show-sm">${esc(j.printer_name)} · ${when}</span></div>${j.note ? `<div class="hint">${esc(j.note)}</div>` : ""}</td><td class="hide-sm">${esc(j.printer_name)}</td>
        <td class="num hide-sm">${when}</td>
        <td class="num hide-sm">${fmtDur(j.hours * 3600)}</td><td class="num hide-sm">${j.usage_known ? fmtG(j.grams) : `<span class="hint">${t("unknown")}</span>`}</td>
        <td class="num">${fmtMoney(j.cost, cur())}</td>
        <td><span class="badge st-${o[0]}">${o[1]}${j.outcome === "failed" && j.progress ? ` ${t("at {p}%", { p: Math.round(j.progress) })}` : ""}</span>
          ${j.outcome === "failed" ? `<select data-reason="${j.id}" aria-label="${t("Reason")}"><option value="">${t("Reason?")}</option>${Object.entries(REASON_LABEL).filter(([k]) => k !== "unknown").map(([k, l]) => `<option value="${k}" ${j.reason === k ? "selected" : ""}>${l}</option>`).join("")}</select>` : ""}</td></tr>`;
    }).join("")}</tbody></table>${more}`;
}

function wireJobs(body) {
  body.querySelectorAll("[data-reason]").forEach((s) => {
    s.onclick = (e) => e.stopPropagation();
    s.onchange = async () => {
      const j = jobs.find((x) => x.id === +s.dataset.reason);
      if (await act(() => api(`/api/stats/jobs/${j.id}/note`, { method: "PUT", body: { reason: s.value || null, note: j.note } }), t("Reason saved"))) {
        j.reason = s.value || null;
        await load();
      }
    };
  });
  body.querySelectorAll("tr[data-job]").forEach((r) => r.onclick = () => jobModal(jobs.find((x) => x.id === +r.dataset.job)));
}

async function jobModal(j) {
  const [u, spools] = await Promise.all([act(() => api(`/api/filament/jobs/${j.id}/usage`)), act(() => api("/api/filament/spools?include_empty=true"))]);
  if (!u) return;
  const items = u.usage.length ? u.usage : [{ spool_id: null, grams: u.meta?.est_grams?.reduce((a, b) => a + b, 0) || 0 }];
  const o = OUTCOME[j.outcome] || ["", ""];
  const spoolOpts = (sel) => `<option value="">${t("No specific spool (default price)")}</option>` + (spools || []).map((s) =>
    `<option value="${s.id}" ${s.id === sel ? "selected" : ""}>#${s.id} ${esc([s.color_name, s.material].filter(Boolean).join(" "))}${s.brand ? ` (${esc(s.brand)})` : ""}</option>`).join("");
  const m = openModal(`<h2>${esc(j.name || t("Print"))}</h2>
    <p><span class="badge st-${o[0]}">${o[1]}</span> ${esc(j.printer_name)} · ${new Date(j.started_at * 1000).toLocaleString(LOCALE, { dateStyle: "medium", timeStyle: "short" })} · ${fmtDur(j.hours * 3600)}</p>
    ${j.error ? `<div class="alert">${esc(t(j.error))}</div>` : ""}
    <dl class="kv"><dt>${t("Filament")}</dt><dd>${fmtMoney(j.filament_cost, cur())}</dd><dt>${t("Power")} (${fmtNum(j.kwh, 2)} kWh)</dt><dd>${fmtMoney(j.energy_cost, cur())}</dd>
      <dt><strong>${t("Total")}</strong></dt><dd><strong>${fmtMoney(j.cost, cur())}</strong></dd>
      ${u.meta?.est_time_s ? `<dt>${t("Slicer's time estimate")}</dt><dd>${fmtDur(u.meta.est_time_s)}</dd>` : ""}</dl>
    <form class="form" id="uf" style="margin-top:1rem"><h3 style="margin:0;font-size:.95rem">${t("Filament use")}</h3>
      <p class="hint" style="margin:0">${u.usage.length ? (u.usage[0].source === "manual" ? t("Corrected by you.") : u.usage[0].source === "ams" ? t("Measured by the printer's AMS.") : t("Read from the sliced file.")) : t("Unknown: the file had no details. Enter the usage if you know it (the slicer shows it).")} ${t("If you correct the number, the spool is corrected too.")}</p>
      <div id="rows">${items.map((it, i) => `<div class="two" data-row="${i}"><div class="field"><select data-s>${spoolOpts(it.spool_id)}</select></div>
        <div class="field"><div class="row"><input data-g type="number" min="0" step="0.1" value="${Math.round((it.grams || 0) * 10) / 10}"> <span class="hint">g</span></div></div></div>`).join("")}</div>
      ${j.outcome === "failed" ? `<div class="field"><label for="reason">${t("Why did it fail?")}</label><select id="reason"><option value="">${t("Don't know")}</option>
        ${Object.entries(REASON_LABEL).filter(([k]) => k !== "unknown").map(([k, l]) => `<option value="${k}" ${j.reason === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>` : ""}
      <div class="field"><label for="note">${t("Note")}</label><input id="note" value="${esc(j.note || "")}" maxlength="1000"></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Close")}</button><button class="btn primary">${t("Save")}</button></div></form>`, { wide: true });
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#uf").onsubmit = async (e) => {
    e.preventDefault();
    const rows = [...m.querySelectorAll("[data-row]")].map((r) => ({ spool_id: +r.querySelector("[data-s]").value || null, grams: +r.querySelector("[data-g]").value || 0 }));
    const changed = JSON.stringify(rows) !== JSON.stringify(items.map((it) => ({ spool_id: it.spool_id ?? null, grams: Math.round((it.grams || 0) * 10) / 10 })));
    if (changed && !(await act(() => api(`/api/filament/jobs/${j.id}/usage`, { method: "PUT", body: { items: rows } })))) return;
    const reason = m.querySelector("#reason")?.value ?? j.reason;
    if (!(await act(() => api(`/api/stats/jobs/${j.id}/note`, { method: "PUT", body: { reason: reason || null, note: m.querySelector("#note").value } }), t("Saved")))) return;
    closeModal();
    load();
  };
}
