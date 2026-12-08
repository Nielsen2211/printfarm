// Plan page (#/plan): when to come by, what happens then, a timeline of the coming hours and "Working hours".
import "../lang/da/queue.js";
import { registerPage } from "../router.js";
import { t } from "../i18n.js";
import { $, act, api, deferWhileTouching, esc, fmtClock, fmtDur, icon, pageHead, toast } from "../ui.js";
import { moduleOn } from "../store.js";
import { openModal, closeModal } from "../modal.js";
import { dayForm, fmtAt, fmtGrams, isNow, live, swatches } from "../queue-common.js";

let hours = 24;

registerPage({
  id: "plan", title: "Plan", icon: "clock", order: 24, module: "queue",
  match: /^plan$/,
  render(main) {
    main.innerHTML = pageHead(t("Plan"), t("When to come by the printers.")) + `
      <div class="card pad-lg q-next" id="pl-next"><span class="spinner"></span></div>
      <div class="card q-tl-card"><div class="section-head" style="margin-top:0"><h2>${t("The next hours")}</h2><span class="spacer"></span>
        <span class="segmented" id="pl-h">${[12, 24, 48].map((h) => `<button data-h="${h}" aria-pressed="${h === hours}">${t("{n} h", { n: h })}</button>`).join("")}</span></div>
        <div class="q-tl" id="pl-tl"></div>
        <div class="q-legend"><span><i class="q-l-now"></i>${t("Printing now")}</span><span><i class="q-l-plan"></i>${t("Planned from the queue")}</span>
          <span><i class="q-l-wait"></i>${t("Done, waiting to be cleared")}</span><span id="pl-legend-extra"></span>
          <span class="spacer"></span><button type="button" class="q-day-link" id="pl-day"></button></div></div>
      <div class="card pl-visits"><h3 class="q-h3">${t("Upcoming visits to the printers")}</h3><div id="pl-rounds"></div></div>`;
    main.querySelectorAll("#pl-h button").forEach((b) => b.onclick = () => {
      hours = +b.dataset.h;
      main.querySelectorAll("#pl-h button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      load();
    });
    let sched = null;
    const dayLabel = () => sched.mode === "rounds"
      ? t("{n} set times a day", { n: sched.rounds.length })
      : `${t("Working hours")} ${sched.awake_from}–${sched.awake_to}`;
    $("#pl-day").onclick = () => {
      if (!sched) return;
      const state = JSON.parse(JSON.stringify(sched));
      const m = openModal(`<h2>${t("Working hours")}</h2><p class="hint">${t("The queue picks prints so they finish when you're there to clear the plate.")}</p>
        <form id="pl-day-f"><div id="pl-day-form"></div><div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button>
        <button class="btn primary">${t("Save")}</button></div></form>`);
      const form = dayForm($("#pl-day-form", m), state, { rounds: moduleOn("rounds") });
      $("[data-close]", m).onclick = closeModal;
      $("#pl-day-f", m).onsubmit = async (e) => {
        e.preventDefault();
        form.sync();
        if (await act(() => api("/api/queue/settings", { method: "PUT", body: { schedule: state } }), t("Saved. The plan is updated."))) { closeModal(); sched = null; load(); }
      };
    };
    const load = deferWhileTouching(async () => {
      let plan, status;
      try { [plan, status] = await Promise.all([api(`/api/queue/plan?hours=${Math.max(hours, 24)}`), api("/api/queue/status")]); }
      catch (e) { return toast(e.message, "err"); }
      if (!$("#pl-tl")) return;
      drawNext(plan);
      drawTimeline(plan, status.schedule);
      drawRounds(plan);
      sched = status.schedule;
      $("#pl-day").innerHTML = `${icon("clock")}<span>${esc(dayLabel())}</span>`;
    });
    load();
    return live(load, { printersEvery: 15000 });
  },
});

function drawNext(plan) {
  const r = plan.rounds.find((x) => x.plates.length || x.starts.length || x.attention?.length);
  const el = $("#pl-next");
  const head = `<h3 class="q-h3">${plan.mode === "rounds" ? t("Next round") : t("Next time you come by")}</h3>`;
  if (!r) {
    el.innerHTML = `${head}<div class="q-when">${t("Nothing planned")}</div>`;
    return;
  }
  const now = isNow(r.at);
  const li = (ic, a, b, c) => `<li>${icon(ic)}<strong>${esc(a)}</strong><span>${esc(b || "")}</span><small>${esc(c)}</small></li>`;
  const plates = r.plates.map((p) => li("check", p.printer, p.job, p.finished_at > plan.now ? t("done at {time}", { time: fmtClock(new Date(p.finished_at * 1000)) }) : t("waiting"))).join("");
  const checks = (r.attention || []).map((p) => li("alert", p.printer, p.job, p.reason || t(p.status === "paused" ? "Paused" : "Printer error"))).join("");
  const starts = r.starts.map((s) => li("play", s.printer, s.name, `${t("until")} ${fmtAt(s.end)}`)).join("");
  const fil = r.filament.filter((f) => f.grams > 0).map((f) => `<li>${swatches([f.color].filter(Boolean))}<strong>${esc(f.type || t("Unknown"))}</strong><span></span><small>${fmtGrams(f.grams)}</small></li>`).join("");
  el.innerHTML = `${head}<div class="q-when">${now ? t("Now") : esc(fmtAt(r.at))}${now ? "" : ` <span class="hint">${t("in")} ${fmtDur(r.at - plan.now)}</span>`}</div>
    <div class="q-round-cols">
      ${checks ? `<div><h4>${t("Check printers")} (${r.attention.length})</h4><ul>${checks}</ul></div>` : ""}
      ${plates ? `<div><h4>${t("Clear plates")} (${r.plates.length})</h4><ul>${plates}</ul></div>` : ""}
      ${starts ? `<div><h4>${t("Then starts")} (${r.starts.length})</h4><ul>${starts}</ul></div>` : ""}
      ${fil ? `<div><h4>${t("Filament used")}</h4><ul>${fil}</ul></div>` : ""}</div>`;
}

function drawTimeline(plan, sched) {
  const t0 = plan.now, t1 = t0 + hours * 3600, span = t1 - t0;
  const pos = (ts) => (Math.max(0, Math.min(span, ts - t0)) / span) * 100;
  const len = (a, b) => (Math.max(0, Math.min(t1, b) - Math.max(t0, a)) / span) * 100;
  const step = hours <= 12 ? 2 : hours <= 24 ? 3 : 6;
  const ticks = [];
  const d = new Date(t0 * 1000); d.setMinutes(0, 0, 0); d.setHours(Math.ceil((d.getHours() + 1) / step) * step);
  for (let ts = d.getTime() / 1000; ts < t1; ts += step * 3600) ticks.push(ts);
  const overlays = [];
  if (sched.mode === "continuous" && sched.awake_from !== sched.awake_to) {
    const [ah, am] = sched.awake_from.split(":").map(Number), [bh, bm] = sched.awake_to.split(":").map(Number);
    const day = new Date(t0 * 1000); day.setHours(0, 0, 0, 0);
    for (let i = -1; i < 4; i++) {
      const sleep = new Date(day); sleep.setDate(day.getDate() + i); sleep.setHours(bh, bm);
      const wake = new Date(day); wake.setDate(day.getDate() + i); wake.setHours(ah, am);
      if (wake <= sleep) wake.setDate(wake.getDate() + 1);
      const a = sleep / 1000, b = wake / 1000;
      if (b > t0 && a < t1) overlays.push(`<div class="q-tl-night" style="left:${pos(a)}%;width:${len(a, b)}%" title="${t("Nobody there")}"></div>`);
    }
    $("#pl-legend-extra").innerHTML = `<i class="q-l-night"></i>${t("Nobody there")}`;
  } else {
    plan.rounds.filter((r) => r.at > t0 && r.at < t1).forEach((r) =>
      overlays.push(`<div class="q-tl-mark" style="left:${pos(r.at)}%" title="${t("Round")} ${fmtClock(new Date(r.at * 1000))}"></div>`));
    $("#pl-legend-extra").innerHTML = `<i class="q-l-round"></i>${t("Round")}`;
  }
  const bar = (cls, a, b, label, title) => `<div class="q-tl-bar ${cls}" style="left:${pos(a)}%;width:${len(a, b)}%" title="${esc(title || label)}">${esc(label || "")}</div>`;
  const rows = plan.timeline.map((p) => {
    let lane = p.state === "off" ? `<span class="q-tl-off">${esc(p.reason ? t(p.reason) : "")}</span>` : "";
    if (p.current) lane += bar("now", t0, p.current.end, p.current.name || "");
    p.clears.forEach((c) => { if (c.at - c.finished_at > 300 && c.finished_at < t1) lane += bar("wait", c.finished_at, c.at, "", `${t("Waiting")} ${fmtDur(c.at - c.finished_at)}`); });
    p.jobs.filter((j) => j.start < t1).forEach((j) => { lane += bar("plan", j.start, j.end, j.name, `${j.name} · ${fmtAt(j.start)} – ${fmtAt(j.end)}`); });
    return `<div class="q-tl-row"><span class="who" title="${esc(p.printer)}">${esc(p.printer)}</span><div class="lane">${lane}</div></div>`;
  }).join("");
  $("#pl-tl").innerHTML = plan.timeline.length ? `<div class="q-tl-inner">
    <div class="q-tl-row q-tl-axis"><span></span><div class="lane">${ticks.map((ts) => `<span style="left:${pos(ts)}%">${fmtClock(new Date(ts * 1000))}</span>`).join("")}</div></div>
    ${rows}<div class="q-tl-row q-tl-over"><span></span><div class="lane">${overlays.join("")}</div></div></div>`
    : `<p class="hint">${t("Add printers to see the plan.")}</p>`;
}

// Without fixed rounds every finish is its own visit; group them per hour so the list stays short.
function groupByHour(plan) {
  const out = new Map();
  for (const r of plan.rounds) {
    let key, at, end = null;
    if (isNow(r.at)) { key = "now"; at = plan.now; }
    else { const d = new Date(r.at * 1000); d.setMinutes(0, 0, 0); key = d.getTime() / 1000; at = Math.max(key, plan.now); end = key + 3600; }
    const g = out.get(key) || { at, end, plates: [], starts: [], filament: [], attention: [] };
    g.attention.push(...(r.attention || [])); g.plates.push(...r.plates); g.starts.push(...r.starts); g.filament.push(...r.filament);
    out.set(key, g);
  }
  return [...out.values()].sort((a, b) => a.at - b.at);
}

function drawRounds(plan) {
  const all = plan.mode === "rounds" ? plan.rounds : groupByHour(plan);
  const list = all.filter((r) => r.plates.length || r.starts.length || r.attention?.length || plan.mode === "rounds").slice(0, 30);
  $("#pl-rounds").innerHTML = (list.length ? list.map((r) => {
    const g = r.filament.reduce((n, f) => n + f.grams, 0);
    const att = r.attention || [];
    const what = [att.length ? `${att.length} ${att.length === 1 ? t("printer to check") : t("printers to check")}` : "",
      r.plates.length ? `${r.plates.length} ${r.plates.length === 1 ? t("plate") : t("plates")}` : "",
      r.starts.length ? `${r.starts.length} ${t("new prints")}` : ""].filter(Boolean).join(" · ");
    const names = [...new Set([...att, ...r.plates].map((p) => p.printer))];
    const when = isNow(r.at) && !r.end ? t("Now") : r.end ? `${fmtAt(r.at)}–${fmtClock(new Date(r.end * 1000))}` : fmtAt(r.at);
    return `<div class="q-round-line"><time>${esc(when)}</time>
      <span>${what || `<span class="hint">${t("Nothing to do")}</span>`}${names.length ? `<br><span class="hint">${esc(names.slice(0, 8).join(", "))}${names.length > 8 ? " …" : ""}</span>` : ""}</span>
      <span class="hint">${g ? fmtGrams(g) : ""}</span></div>`;
  }).join("") : `<p class="hint">${t("Nothing planned for the next days.")}</p>`)
  + (plan.avg_wait_s ? `<p class="hint" style="margin-top:.8rem">${t("With this plan, a finished print waits {d} on average before it's cleared.", { d: fmtDur(plan.avg_wait_s) })}</p>` : "");
}
