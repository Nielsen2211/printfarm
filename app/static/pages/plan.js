// Plan page (#/plan): when to come by, what happens then, a timeline of the coming hours and "Din dag".
import { registerPage } from "../router.js";
import { t } from "../i18n.js";
import { $, act, api, deferWhileTouching, esc, fmtClock, fmtDur, icon, pageHead, toast } from "../ui.js";
import { moduleOn } from "../store.js";
import { dayForm, fmtAt, fmtGrams, isNow, live, swatches } from "../queue-common.js";

let hours = 24;

registerPage({
  id: "plan", title: "Plan", icon: "clock", order: 24, module: "queue",
  match: /^plan$/,
  render(main) {
    main.innerHTML = pageHead(t("Plan"), t("Hvornår du skal forbi printerne, og hvad der sker de næste timer.")) + `
      <div class="card pad-lg q-next" id="pl-next"><span class="spinner"></span></div>
      <div class="card q-tl-card"><div class="section-head" style="margin-top:0"><h2>${t("De næste timer")}</h2><span class="spacer"></span>
        <span class="segmented" id="pl-h">${[12, 24, 48].map((h) => `<button data-h="${h}" aria-pressed="${h === hours}">${h} t</button>`).join("")}</span></div>
        <div class="q-tl" id="pl-tl"></div>
        <div class="q-legend"><span><i class="q-l-now"></i>${t("Printer nu")}</span><span><i class="q-l-plan"></i>${t("Planlagt fra køen")}</span>
          <span><i class="q-l-wait"></i>${t("Færdig, venter på at blive tømt")}</span><span id="pl-legend-extra"></span></div></div>
      <div class="q-layout"><div class="card"><h3 class="q-h3">${t("Kommende besøg ved printerne")}</h3><div id="pl-rounds"></div></div>
        <aside class="q-side"><form class="card" id="pl-day"><h3 class="q-h3">${t("Din dag")}</h3>
          <p class="hint">${t("Køen vælger print, så de bliver færdige, når du er der til at tømme pladen.")}</p>
          <div id="pl-day-form"></div><div class="btn-row end" style="margin-top:1rem"><button class="btn primary" type="submit">${t("Gem")}</button></div></form></aside></div>`;
    main.querySelectorAll("#pl-h button").forEach((b) => b.onclick = () => {
      hours = +b.dataset.h;
      main.querySelectorAll("#pl-h button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      load();
    });
    let dayState = null, form = null;
    const load = deferWhileTouching(async () => {
      let plan, status;
      try { [plan, status] = await Promise.all([api(`/api/queue/plan?hours=${Math.max(hours, 24)}`), api("/api/queue/status")]); }
      catch (e) { return toast(e.message, "err"); }
      if (!$("#pl-tl")) return;
      drawNext(plan);
      drawTimeline(plan, status.schedule);
      drawRounds(plan);
      if (!dayState) {
        dayState = JSON.parse(JSON.stringify(status.schedule));
        form = dayForm($("#pl-day-form"), dayState, { rounds: moduleOn("rounds") });
      }
    });
    $("#pl-day").onsubmit = async (e) => {
      e.preventDefault();
      form.sync();
      if (await act(() => api("/api/queue/settings", { method: "PUT", body: { schedule: dayState } }), t("Gemt. Planen er opdateret."))) load();
    };
    load();
    return live(load, { printersEvery: 15000 });
  },
});

function drawNext(plan) {
  const r = plan.rounds.find((x) => x.plates.length || x.starts.length);
  const el = $("#pl-next");
  const head = `<h3 class="q-h3">${plan.mode === "rounds" ? t("Næste runde") : t("Næste gang du skal forbi")}</h3>`;
  if (!r) {
    el.innerHTML = `${head}<div class="q-when">${t("Intet planlagt")}</div>
      <p class="hint">${t("Når printerne printer, eller der ligger noget i køen, kan du se her, hvornår du skal tømme plader.")}</p>`;
    return;
  }
  const now = isNow(r.at);
  const li = (ic, a, b, c) => `<li>${icon(ic)}<strong>${esc(a)}</strong><span>${esc(b || "")}</span><small>${esc(c)}</small></li>`;
  const plates = r.plates.map((p) => li("check", p.printer, p.job, p.finished_at > plan.now ? `${t("færdig")} ${fmtClock(new Date(p.finished_at * 1000))}` : t("venter"))).join("");
  const starts = r.starts.map((s) => li("play", s.printer, s.name, `${t("til")} ${fmtAt(s.end)}`)).join("");
  const fil = r.filament.filter((f) => f.grams > 0).map((f) => `<li>${swatches([f.color].filter(Boolean))}<strong>${esc(f.type || t("Ukendt"))}</strong><span></span><small>${fmtGrams(f.grams)}</small></li>`).join("");
  el.innerHTML = `${head}<div class="q-when">${now ? t("Nu") : esc(fmtAt(r.at))}${now ? "" : ` <span class="hint">${t("om")} ${fmtDur(r.at - plan.now)}</span>`}</div>
    <div class="q-round-cols">
      <div><h4>${t("Tøm plader")} (${r.plates.length})</h4><ul>${plates || `<li class="hint">${t("Ingen")}</li>`}</ul></div>
      <div><h4>${t("Starter derefter")} (${r.starts.length})</h4><ul>${starts || `<li class="hint">${t("Intet fra køen")}</li>`}</ul></div>
      <div><h4>${t("Filament der bruges")}</h4><ul>${fil || `<li class="hint">–</li>`}</ul></div></div>`;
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
      if (b > t0 && a < t1) overlays.push(`<div class="q-tl-night" style="left:${pos(a)}%;width:${len(a, b)}%" title="${t("Ingen hjemme")}"></div>`);
    }
    $("#pl-legend-extra").innerHTML = `<i class="q-l-night"></i>${t("Ingen hjemme")}`;
  } else {
    plan.rounds.filter((r) => r.at > t0 && r.at < t1).forEach((r) =>
      overlays.push(`<div class="q-tl-mark" style="left:${pos(r.at)}%" title="${t("Runde")} ${fmtClock(new Date(r.at * 1000))}"></div>`));
    $("#pl-legend-extra").innerHTML = `<i class="q-l-round"></i>${t("Runde")}`;
  }
  const bar = (cls, a, b, label, title) => `<div class="q-tl-bar ${cls}" style="left:${pos(a)}%;width:${len(a, b)}%" title="${esc(title || label)}">${esc(label || "")}</div>`;
  const rows = plan.timeline.map((p) => {
    let lane = p.state === "off" ? `<span class="q-tl-off">${esc(p.reason || "")}</span>` : "";
    if (p.current) lane += bar("now", t0, p.current.end, p.current.name || "");
    p.clears.forEach((c) => { if (c.at - c.finished_at > 300 && c.finished_at < t1) lane += bar("wait", c.finished_at, c.at, "", `${t("Venter")} ${fmtDur(c.at - c.finished_at)}`); });
    p.jobs.filter((j) => j.start < t1).forEach((j) => { lane += bar("plan", j.start, j.end, j.name, `${j.name} · ${fmtAt(j.start)} – ${fmtAt(j.end)}`); });
    return `<div class="q-tl-row"><span class="who" title="${esc(p.printer)}">${esc(p.printer)}</span><div class="lane">${lane}</div></div>`;
  }).join("");
  $("#pl-tl").innerHTML = plan.timeline.length ? `<div class="q-tl-inner">
    <div class="q-tl-row q-tl-axis"><span></span><div class="lane">${ticks.map((ts) => `<span style="left:${pos(ts)}%">${fmtClock(new Date(ts * 1000))}</span>`).join("")}</div></div>
    ${rows}<div class="q-tl-row q-tl-over"><span></span><div class="lane">${overlays.join("")}</div></div></div>`
    : `<p class="hint">${t("Tilføj printere for at se planen.")}</p>`;
}

// Without fixed rounds every finish is its own visit; group them per hour so the list stays short.
function groupByHour(plan) {
  const out = new Map();
  for (const r of plan.rounds) {
    let key, at, end = null;
    if (isNow(r.at)) { key = "now"; at = plan.now; }
    else { const d = new Date(r.at * 1000); d.setMinutes(0, 0, 0); key = d.getTime() / 1000; at = Math.max(key, plan.now); end = key + 3600; }
    const g = out.get(key) || { at, end, plates: [], starts: [], filament: [] };
    g.plates.push(...r.plates); g.starts.push(...r.starts); g.filament.push(...r.filament);
    out.set(key, g);
  }
  return [...out.values()].sort((a, b) => a.at - b.at);
}

function drawRounds(plan) {
  const all = plan.mode === "rounds" ? plan.rounds : groupByHour(plan);
  const list = all.filter((r) => r.plates.length || r.starts.length || plan.mode === "rounds").slice(0, 30);
  $("#pl-rounds").innerHTML = (list.length ? list.map((r) => {
    const g = r.filament.reduce((n, f) => n + f.grams, 0);
    const what = [r.plates.length ? `${r.plates.length} ${r.plates.length === 1 ? t("plade") : t("plader")}` : "",
      r.starts.length ? `${r.starts.length} ${t("nye print")}` : ""].filter(Boolean).join(" · ");
    const names = [...new Set(r.plates.map((p) => p.printer))];
    const when = isNow(r.at) && !r.end ? t("Nu") : r.end ? `${fmtAt(r.at)}–${fmtClock(new Date(r.end * 1000))}` : fmtAt(r.at);
    return `<div class="q-round-line"><time>${esc(when)}</time>
      <span>${what || `<span class="hint">${t("Intet at gøre")}</span>`}${names.length ? `<br><span class="hint">${esc(names.slice(0, 8).join(", "))}${names.length > 8 ? " …" : ""}</span>` : ""}</span>
      <span class="hint">${g ? fmtGrams(g) : ""}</span></div>`;
  }).join("") : `<p class="hint">${t("Intet planlagt de næste døgn.")}</p>`)
  + (plan.avg_wait_s ? `<p class="hint" style="margin-top:.8rem">${t("Med denne plan venter et færdigt print i gennemsnit {d}, før det bliver tømt.", { d: fmtDur(plan.avg_wait_s) })}</p>` : "");
}
