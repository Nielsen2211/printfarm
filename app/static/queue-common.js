// Helpers shared by the queue, library and plan pages (pages/queue.js, pages/library.js, pages/plan.js).
import "./lang/da/queue.js";
import { t, LOCALE } from "./i18n.js";
import { $, esc, fmtDur, fmtWhen, icon } from "./ui.js";
import { onMessage, subscribe } from "./store.js";

export const PRIORITY = { 2: t("Urgent"), 1: t("High"), 0: t("Normal"), "-1": t("Low") };
export const DAYS = [t("Mo"), t("Tu"), t("We"), t("Th"), t("Fr"), t("Sa"), t("Su")];

/** Unix seconds -> "at 14:30", "tomorrow at 07:10", "Fri at 09:00" (same style as the rest of the app). */
export const fmtAt = (ts) => ts == null ? "" : fmtWhen(ts - Date.now() / 1000);
export const isNow = (ts) => ts <= Date.now() / 1000 + 60;

export const fmtGrams = (g) => g == null ? "" : g >= 1000 ? `${(g / 1000).toLocaleString(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} kg` : `${Math.round(g)} g`;

export function swatches(colors) {
  if (!colors || !colors.length) return "";
  return `<span class="q-swatches">${colors.slice(0, 6).map((c) => `<i style="background:${esc(c)}"></i>`).join("")}</span>`;
}

export function thumb(url, cls = "q-thumb") {
  return `<div class="${cls}">${url ? `<img src="${esc(url)}" alt="" loading="lazy">` : icon("box")}</div>`;
}

/** Short facts about a file or queue item: time, grams, filament. Each is a <span>. */
export function facts(f) {
  const out = [];
  if (f.est_time_s) out.push(`<span>${icon("clock")}${fmtDur(f.est_time_s)}</span>`);
  if (f.filament_g) out.push(`<span>${fmtGrams(f.filament_g)}</span>`);
  const types = f.filament_types || [...new Set((f.filaments || []).map((x) => x.type).filter(Boolean))];
  const colors = f.colors || [...new Set((f.filaments || []).map((x) => x.color).filter(Boolean))];
  if (types.length) out.push(`<span>${swatches(colors)}${esc(types.join(" + "))}</span>`);
  return out;
}

/** A modal with arbitrary content. Returns { el, close }. */
export function openModal(html, { wide = false, onClose } = {}) {
  const m = $("#modal");
  m.innerHTML = `<div class="modal q-modal ${wide ? "wide" : ""}" role="dialog" aria-modal="true">
    <button class="btn ghost icon-only q-close" aria-label="${t("Close")}">${icon("x")}</button>${html}</div>`;
  m.hidden = false;
  const el = m.firstElementChild;
  let closed = false;
  const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  const close = () => {
    if (closed) return;
    closed = true;
    m.hidden = true; m.innerHTML = ""; document.removeEventListener("keydown", onKey, true);
    onClose && onClose();
  };
  document.addEventListener("keydown", onKey, true);
  el.querySelector(".q-close").onclick = close;
  m.onclick = (e) => { if (e.target === m) close(); };  // a handler returning false would cancel every click inside
  return { el, close };
}

export const counter = (id, value = 1, min = 1, max = 10000) => `<span class="counter" data-counter>
  <button type="button" data-d="-1" aria-label="${t("Fewer")}">−</button>
  <input id="${id}" type="number" inputmode="numeric" min="${min}" max="${max}" value="${value}">
  <button type="button" data-d="1" aria-label="${t("More")}">+</button></span>`;
export function wireCounters(root) {
  root.querySelectorAll("[data-counter]").forEach((s) => {
    const input = s.querySelector("input");
    s.querySelectorAll("button").forEach((b) => b.onclick = () => {
      input.value = Math.max(+input.min, Math.min(+input.max, (+input.value || 0) + +b.dataset.d));
      input.dispatchEvent(new Event("input"));
    });
  });
}

export const segmented = (name, options, current) => `<span class="segmented" data-seg="${name}">${options.map(([v, label]) =>
  `<button type="button" data-v="${esc(v)}" aria-pressed="${String(v) === String(current)}">${esc(label)}</button>`).join("")}</span>`;
export function wireSegmented(root, name, onChange) {
  const s = root.querySelector(`[data-seg="${name}"]`);
  s.querySelectorAll("button").forEach((b) => b.onclick = () => {
    s.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    onChange && onChange(b.dataset.v);
  });
  return () => s.querySelector("[aria-pressed=true]")?.dataset.v;
}

/** Reload on queue changes (fast) and printer changes (slower). Returns a cleanup for the router. */
export function live(load, { printersEvery = 3000 } = {}) {
  let qt = null, pt = null;
  const offQ = onMessage("queue.update", () => { clearTimeout(qt); qt = setTimeout(load, 250); });
  const offP = subscribe(() => { if (!pt) pt = setTimeout(() => { pt = null; load(); }, printersEvery); });
  return () => { offQ(); offP(); clearTimeout(qt); clearTimeout(pt); };
}

/** "Your day" form: when is someone there to clear plates. Shared by the plan page and the setup wizard.
 *  state = {mode, awake_from, awake_to, rounds:[{time, days}]} is edited in place. */
export function dayForm(el, state, { rounds = true } = {}) {
  const sync = () => {
    const f = el.querySelector("#d-from");
    if (f) { state.awake_from = f.value || state.awake_from; state.awake_to = el.querySelector("#d-to").value || state.awake_to; }
  };
  const draw = () => {
    const choice = (mode, ic, title, text) => `<button type="button" class="choice" data-mode="${mode}" aria-pressed="${state.mode === mode}">
      <span class="check">${icon("check")}</span><span class="choice-icon">${icon(ic)}</span><strong>${title}</strong><p>${text}</p></button>`;
    el.innerHTML = `<div class="choices q-day-choices">
        ${choice("continuous", "home", t("Someone is there during working hours"), t("The plate is cleared when a print finishes. Long prints are planned to finish within working hours."))}
        ${rounds || state.mode === "rounds" ? choice("rounds", "clock", t("Someone comes by at set times"), t("E.g. at the start of the day, at lunch and before closing. Good for a print farm.")) : ""}
      </div>
      ${state.mode === "continuous" ? `<div class="two q-times">
        <div class="field"><label for="d-from">${t("Working hours start")}</label><input type="time" id="d-from" value="${esc(state.awake_from)}"></div>
        <div class="field"><label for="d-to">${t("Working hours end")}</label><input type="time" id="d-to" value="${esc(state.awake_to)}"></div></div>`
      : `<div class="q-rounds">${state.rounds.map((r, i) => `<div class="q-round-row" data-i="${i}">
          <input type="time" value="${esc(r.time)}" aria-label="${t("Time of day")}">
          <span class="q-days">${DAYS.map((d, k) => `<button type="button" data-k="${k}" aria-pressed="${r.days.includes(k)}">${d}</button>`).join("")}</span>
          <button type="button" class="btn ghost icon-only sm" data-rm aria-label="${t("Remove time")}">${icon("trash")}</button></div>`).join("")}
        <button type="button" class="btn sm ghost" id="d-add">${icon("plus")}${t("Add time")}</button></div>`}`;
    el.querySelectorAll("[data-mode]").forEach((b) => b.onclick = () => { sync(); state.mode = b.dataset.mode; draw(); });
    el.querySelectorAll(".q-round-row").forEach((row) => {
      const r = state.rounds[+row.dataset.i];
      row.querySelector("input").onchange = (e) => { r.time = e.target.value; };
      row.querySelectorAll(".q-days button").forEach((b) => b.onclick = () => {
        const k = +b.dataset.k;
        r.days = r.days.includes(k) ? r.days.filter((x) => x !== k) : [...r.days, k].sort();
        b.setAttribute("aria-pressed", String(r.days.includes(k)));
      });
      row.querySelector("[data-rm]").onclick = () => { state.rounds.splice(+row.dataset.i, 1); draw(); };
    });
    const add = el.querySelector("#d-add");
    if (add) add.onclick = () => { state.rounds.push({ time: "12:00", days: [0, 1, 2, 3, 4, 5, 6] }); draw(); };
  };
  draw();
  return { sync };
}
