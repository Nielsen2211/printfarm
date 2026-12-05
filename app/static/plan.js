// Plan page (#/plan): "your day" settings, the next visit, and a timeline of the coming hours.
import { t } from "./i18n.js";
import { $, esc, api, act, fmtDur, fmtClock } from "./ui.js";
import { DAYS, fmtWhen, fmtGrams, swatches, onLive } from "./queue-common.js";

let gen = 0;
let hours = 24;

export async function render(main) {
  const my = ++gen;
  main.innerHTML = `<div class="page-head"><h1>${t("Plan")}</h1><span class="spacer"></span></div>
    <div class="card next-round" id="pl-next" style="margin-bottom:1.1rem"></div>
    <div class="card" style="margin-bottom:1.1rem"><div class="page-head" style="margin-bottom:.6rem"><h3 style="margin:0">${t("De næste timer")}</h3><span class="spacer"></span>
      <span class="seg" id="pl-h"><button data-h="12">12 t</button><button data-h="24">24 t</button><button data-h="48">48 t</button></span></div>
      <div class="tl" id="pl-tl"></div>
      <div class="legend"><span><i style="background:var(--printing)"></i>${t("Printer nu")}</span><span><i style="background:color-mix(in srgb,var(--printing) 55%,var(--panel))"></i>${t("Planlagt fra køen")}</span>
        <span><i class="tl-bar wait" style="position:static;display:inline-block"></i>${t("Færdig, venter på at blive tømt")}</span><span id="pl-legend-extra"></span></div></div>
    <div class="q-layout"><div class="card"><h3>${t("Kommende besøg ved printerne")}</h3><div class="round-list" id="pl-rounds"></div></div>
      <aside class="q-side"><form class="card form" id="pl-day"></form></aside></div>`;
  const isAlive = () => my === gen && document.body.contains($("#pl-tl"));
  main.querySelectorAll("#pl-h button").forEach((b) => {
    b.setAttribute("aria-pressed", String(+b.dataset.h === hours));
    b.onclick = () => { hours = +b.dataset.h; main.querySelectorAll("#pl-h button").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); load(); };
  });
  let settings = null;
  async function load() {
    if (!isAlive()) return;
    const [plan, status] = await Promise.all([api(`/api/queue/plan?hours=${Math.max(hours, 24)}`), api("/api/queue/status")]);
    if (!isAlive()) return;
    drawNext(plan);
    drawTimeline(plan, status.schedule);
    drawRounds(plan);
    if (!settings) { settings = status.schedule; drawDay(settings, load); }
  }
  onLive(["queue.update"], load, isAlive, 400);
  onLive(["update"], load, isAlive, 15000);
  await act(load);
}

function drawNext(plan) {
  const now = plan.now;
  const r = plan.rounds.find((x) => x.plates.length || x.starts.length);
  const el = $("#pl-next");
  if (!r) {
    el.innerHTML = `<h3 style="margin:0">${t("Næste gang du skal forbi")}</h3><div class="when">${t("Intet planlagt")}</div>
      <p class="hint" style="margin:0">${t("Når printerne printer, eller der ligger noget i køen, kan du se her, hvornår du skal tømme plader.")}</p>`;
    return;
  }
  const at = Math.max(r.at, now);
  const nowish = r.at <= now + 60;
  const plates = r.plates.map((p) => `<li>▣ <strong>${esc(p.printer)}</strong> ${esc(p.job || "")}<small>${p.finished_at > now ? `${t("færdig")} ${fmtClock(new Date(p.finished_at * 1000))}` : t("venter")}</small></li>`).join("");
  const starts = r.starts.map((s) => `<li>▶ <strong>${esc(s.printer)}</strong> ${esc(s.name)}<small>${t("til")} ${fmtWhen(s.end)}</small></li>`).join("");
  const fil = r.filament.filter((f) => f.grams > 0).map((f) => `<li>${swatches([f.color].filter(Boolean))} ${esc(f.type || t("Ukendt"))}<small>${fmtGrams(f.grams)}</small></li>`).join("");
  el.innerHTML = `<h3 style="margin:0">${plan.mode === "rounds" ? t("Næste runde") : t("Næste gang du skal forbi")}</h3>
    <div class="when">${nowish ? t("Nu") : fmtWhen(at)}${!nowish ? ` <span class="hint" style="font-size:1rem;font-weight:600">${t("om")} ${fmtDur(at - now)}</span>` : ""}</div>
    <div class="round-cols">
      <div><h3>${t("Tøm plader")} (${r.plates.length})</h3><ul>${plates || `<li class="hint">${t("Ingen")}</li>`}</ul></div>
      <div><h3>${t("Starter derefter")} (${r.starts.length})</h3><ul>${starts || `<li class="hint">${t("Intet fra køen")}</li>`}</ul></div>
      <div><h3>${t("Filament der bruges")}</h3><ul>${fil || `<li class="hint">–</li>`}</ul></div>
    </div>`;
}

function drawTimeline(plan, sched) {
  const t0 = plan.now, t1 = t0 + hours * 3600, span = t1 - t0;
  const x = (ts) => `${(Math.max(0, Math.min(span, ts - t0)) / span) * 100}%`;
  const w = (a, b) => `${(Math.max(0, Math.min(t1, b) - Math.max(t0, a)) / span) * 100}%`;
  const step = hours <= 12 ? 2 : hours <= 24 ? 3 : 6;
  const ticks = [];
  const d = new Date(t0 * 1000); d.setMinutes(0, 0, 0); d.setHours(Math.ceil((d.getHours() + 1) / step) * step);
  for (let ts = d.getTime() / 1000; ts < t1; ts += step * 3600) ticks.push(ts);
  // shaded "nobody there" spans and round markers
  const overlays = [];
  if (sched.mode === "continuous" && sched.awake_from !== sched.awake_to) {
    const [ah, am] = sched.awake_from.split(":").map(Number), [bh, bm] = sched.awake_to.split(":").map(Number);
    const day = new Date(t0 * 1000); day.setHours(0, 0, 0, 0);
    for (let i = -1; i < 4; i++) {
      const base = new Date(day); base.setDate(day.getDate() + i);
      const sleep = new Date(base); sleep.setHours(bh, bm);
      const wake = new Date(base); wake.setHours(ah, am);
      if (wake <= sleep) wake.setDate(wake.getDate() + 1);
      const a = sleep / 1000, b = wake / 1000;
      if (b > t0 && a < t1) overlays.push(`<div class="tl-night" style="left:calc(120px + (100% - 120px) * ${parseFloat(x(a)) / 100});width:calc((100% - 120px) * ${parseFloat(w(a, b)) / 100})" title="${t("Du sover / er ikke hjemme")}"></div>`);
    }
    $("#pl-legend-extra").innerHTML = `<i style="background:color-mix(in srgb,var(--ink) 10%,transparent)"></i>${t("Ingen hjemme")}`;
  } else {
    plan.rounds.filter((r) => r.at > t0 && r.at < t1).forEach((r) =>
      overlays.push(`<div class="tl-mark" style="left:calc(120px + (100% - 120px) * ${parseFloat(x(r.at)) / 100})" title="${t("Runde")} ${fmtClock(new Date(r.at * 1000))}"></div>`));
    $("#pl-legend-extra").innerHTML = `<i style="border-left:2px dashed var(--clear);border-radius:0;width:2px"></i>${t("Runde")}`;
  }
  const rows = plan.timeline.map((p) => {
    let lane = "";
    if (p.state === "off") lane = `<span class="tl-off">${esc(p.reason || "")}</span>`;
    if (p.current) lane += `<div class="tl-bar" style="left:0;width:${w(t0, p.current.end)}" title="${esc(p.current.name || "")}">${esc(p.current.name || "")}</div>`;
    p.clears.forEach((c) => { if (c.at - c.finished_at > 300 && c.finished_at < t1) lane += `<div class="tl-bar wait" style="left:${x(c.finished_at)};width:${w(c.finished_at, c.at)}" title="${t("Venter")} ${fmtDur(c.at - c.finished_at)}"></div>`; });
    p.jobs.filter((j) => j.start < t1).forEach((j) => { lane += `<div class="tl-bar planned" style="left:${x(j.start)};width:${w(j.start, j.end)}" title="${esc(j.name)} · ${fmtWhen(j.start)} – ${fmtWhen(j.end)}">${esc(j.name)}</div>`; });
    return `<div class="tl-row"><span class="who" title="${esc(p.printer)}">${esc(p.printer)}</span><div class="lane">${lane}</div></div>`;
  }).join("");
  $("#pl-tl").innerHTML = plan.timeline.length ? `<div class="tl-inner">
    <div class="tl-axis"><div></div><div class="ticks">${ticks.map((ts) => `<span style="left:${x(ts)}">${fmtClock(new Date(ts * 1000))}</span>`).join("")}</div></div>
    ${rows}${overlays.join("")}</div>` : `<p class="hint">${t("Tilføj printere for at se planen.")}</p>`;
}

// Without fixed rounds every finish is its own "visit"; group them per hour so the list stays short.
function groupByHour(plan) {
  const out = new Map();
  for (const r of plan.rounds) {
    let key, at, end = null;
    if (r.at <= plan.now + 60) { key = "now"; at = plan.now; }
    else {
      const d = new Date(r.at * 1000); d.setMinutes(0, 0, 0);
      key = d.getTime() / 1000; at = Math.max(key, plan.now); end = key + 3600;
    }
    const g = out.get(key) || { at, end, plates: [], starts: [], filament: [] };
    g.plates.push(...r.plates); g.starts.push(...r.starts); g.filament.push(...r.filament);
    out.set(key, g);
  }
  return [...out.values()].sort((a, b) => a.at - b.at);
}

function drawRounds(plan) {
  const all = plan.mode === "rounds" ? plan.rounds : groupByHour(plan);
  const list = all.filter((r) => r.plates.length || r.starts.length || plan.mode === "rounds").slice(0, 30);
  $("#pl-rounds").innerHTML = list.length ? list.map((r) => {
    const g = r.filament.reduce((n, f) => n + f.grams, 0);
    const what = [r.plates.length ? `${r.plates.length} ${r.plates.length === 1 ? t("plade") : t("plader")}` : "",
      r.starts.length ? `${r.starts.length} ${t("nye print")}` : ""].filter(Boolean).join(" · ");
    const names = [...new Set(r.plates.map((p) => p.printer))].slice(0, 8).join(", ");
    const when = r.at <= plan.now + 60 && !r.end ? t("Nu") : r.end ? `${fmtWhen(r.at)}–${fmtClock(new Date(r.end * 1000))}` : fmtWhen(r.at);
    return `<div class="round-line"><time>${when}</time>
      <span>${what || `<span class="muted">${t("Intet at gøre")}</span>`}${names ? `<br><span class="muted">${esc(names)}${r.plates.length > 8 ? " …" : ""}</span>` : ""}</span>
      <span class="muted">${g ? fmtGrams(g) : ""}</span></div>`;
  }).join("") : `<p class="hint">${t("Intet planlagt i de næste døgn.")}</p>`;
  if (plan.avg_wait_s) $("#pl-rounds").insertAdjacentHTML("beforeend",
    `<p class="hint" style="margin-top:.8rem">${t("Med denne plan venter et færdigt print i gennemsnit {d}, før det bliver tømt.", { d: fmtDur(plan.avg_wait_s) })}</p>`);
}

function drawDay(s, reload) {
  const form = $("#pl-day");
  const state = JSON.parse(JSON.stringify(s));
  const draw = () => {
    form.innerHTML = `<h3>${t("Din dag")}</h3>
      <p class="hint" style="margin:0">${t("PrintFarm vælger print, så de bliver færdige, når du er der til at tømme pladen. Fx et langt print om aftenen, der er færdigt når du står op.")}</p>
      <div class="day-choice" style="grid-template-columns:1fr">
        <label><input type="radio" name="mode" value="continuous" ${state.mode === "continuous" ? "checked" : ""}><strong>${t("Jeg er der det meste af dagen")}</strong>
          <span>${t("Pladen tømmes, når et print bliver færdigt, bare ikke om natten.")}</span></label>
        <label><input type="radio" name="mode" value="rounds" ${state.mode === "rounds" ? "checked" : ""}><strong>${t("Jeg kommer forbi på faste tider")}</strong>
          <span>${t("Fx før arbejde, i frokostpausen og om aftenen. Godt til en print-farm.")}</span></label>
      </div>
      ${state.mode === "continuous" ? `<div class="times-row">
        <div class="field"><label for="d-from">${t("Står op")}</label><input type="time" id="d-from" value="${esc(state.awake_from)}"></div>
        <div class="field"><label for="d-to">${t("Går i seng")}</label><input type="time" id="d-to" value="${esc(state.awake_to)}"></div></div>`
      : `<div id="d-rounds">${state.rounds.map((r, i) => `<div class="round-row" data-i="${i}"><input type="time" value="${esc(r.time)}" aria-label="${t("Tidspunkt")}">
          <span class="days">${DAYS.map((d, k) => `<button type="button" data-k="${k}" aria-pressed="${r.days.includes(k)}">${d}</button>`).join("")}</span>
          <button type="button" class="btn small danger" data-rm aria-label="${t("Fjern")}">×</button></div>`).join("")}</div>
        <button type="button" class="btn small" id="d-add">+ ${t("Tilføj tidspunkt")}</button>`}
      <div class="btn-row"><span class="spacer"></span><button class="btn primary" type="submit">${t("Gem")}</button></div>`;
    form.querySelectorAll("input[name=mode]").forEach((r) => r.onchange = () => { sync(); state.mode = r.value; draw(); });
    form.querySelectorAll(".round-row").forEach((row) => {
      const r = state.rounds[+row.dataset.i];
      row.querySelector("input").onchange = (e) => { r.time = e.target.value; };
      row.querySelectorAll(".days button").forEach((b) => b.onclick = () => {
        const k = +b.dataset.k;
        r.days = r.days.includes(k) ? r.days.filter((x) => x !== k) : [...r.days, k].sort();
        b.setAttribute("aria-pressed", String(r.days.includes(k)));
      });
      row.querySelector("[data-rm]").onclick = () => { sync(); state.rounds.splice(+row.dataset.i, 1); draw(); };
    });
    const add = form.querySelector("#d-add");
    if (add) add.onclick = () => { sync(); state.rounds.push({ time: "12:00", days: [0, 1, 2, 3, 4, 5, 6] }); draw(); };
  };
  const sync = () => {
    if (form.querySelector("#d-from")) { state.awake_from = form.querySelector("#d-from").value; state.awake_to = form.querySelector("#d-to").value; }
  };
  form.onsubmit = async (e) => {
    e.preventDefault(); sync();
    if (await act(() => api("/api/queue/settings", { method: "PUT", body: { schedule: state } }), t("Din dag er gemt. Planen er opdateret."))) reload();
  };
  draw();
}
