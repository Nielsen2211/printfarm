// Helpers shared by the queue, library and plan pages.
import { t } from "./i18n.js";
import { $, esc, api, fmtDur, fmtClock } from "./ui.js";

export const PRIORITY = { 2: t("Haster"), 1: t("Høj"), 0: t("Normal"), "-1": t("Lav") };
export const DAYS = [t("Ma"), t("Ti"), t("On"), t("To"), t("Fr"), t("Lø"), t("Sø")];

// "i dag 14:30", "i morgen 07:30", "fre 5. dec 09:30"
export function fmtWhen(ts) {
  if (ts == null) return "";
  const d = new Date(ts * 1000), now = new Date();
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(d) - day(now)) / 86400000);
  const clock = fmtClock(d);
  if (diff === 0) return `${t("i dag")} ${clock}`;
  if (diff === 1) return `${t("i morgen")} ${clock}`;
  if (diff > 1 && diff < 7) return `${d.toLocaleDateString("da-DK", { weekday: "long" })} ${clock}`;
  return d.toLocaleString("da-DK", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export const fmtGrams = (g) => g == null ? "" : g >= 1000 ? `${(g / 1000).toFixed(2).replace(".", ",")} kg` : `${Math.round(g)} g`;

export function swatches(colors) {
  if (!colors || !colors.length) return "";
  return `<span class="swatches">${colors.slice(0, 6).map((c) => `<i class="swatch" style="background:${esc(c)}"></i>`).join("")}</span>`;
}

export function thumb(url, cls = "thumb") {
  return `<div class="${cls}">${url ? `<img src="${esc(url)}" alt="" loading="lazy">` : "▦"}</div>`;
}

export function facts(f) {
  const out = [];
  if (f.est_time_s) out.push(`<span>⏱ ${fmtDur(f.est_time_s)}</span>`);
  if (f.filament_g) out.push(`<span>${fmtGrams(f.filament_g)}</span>`);
  const types = f.filament_types || [...new Set((f.filaments || []).map((x) => x.type).filter(Boolean))];
  const colors = f.colors || [...new Set((f.filaments || []).map((x) => x.color).filter(Boolean))];
  if (types.length) out.push(`<span>${swatches(colors)} ${esc(types.join(" + "))}</span>`);
  return out;
}

// A modal with arbitrary content. Returns { el, close }. onClose runs once.
export function openModal(html, { wide = false, onClose } = {}) {
  const m = $("#modal");
  m.innerHTML = `<div class="modal ${wide ? "wide" : ""}" role="dialog" aria-modal="true">
    <button class="close" aria-label="${t("Luk")}">×</button>${html}</div>`;
  m.hidden = false;
  const el = m.firstElementChild;
  let closed = false;
  const close = () => {
    if (closed) return; closed = true;
    m.hidden = true; m.innerHTML = ""; document.removeEventListener("keydown", onKey, true);
    onClose && onClose();
  };
  const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  document.addEventListener("keydown", onKey, true);
  el.querySelector(".close").onclick = close;
  m.onclick = (e) => { if (e.target === m) close(); };  // (an arrow returning false would cancel clicks, e.g. form submit)
  return { el, close };
}

export function stepper(id, value = 1, min = 1, max = 10000) {
  return `<span class="stepper" data-stepper="${id}"><button type="button" data-d="-1" aria-label="${t("Færre")}">−</button>
    <input id="${id}" type="number" inputmode="numeric" min="${min}" max="${max}" value="${value}">
    <button type="button" data-d="1" aria-label="${t("Flere")}">+</button></span>`;
}
export function wireSteppers(root) {
  root.querySelectorAll("[data-stepper]").forEach((s) => {
    const input = s.querySelector("input");
    s.querySelectorAll("button").forEach((b) => b.onclick = () => {
      const v = Math.max(+input.min, Math.min(+input.max, (+input.value || 0) + +b.dataset.d));
      input.value = v; input.dispatchEvent(new Event("input"));
    });
  });
}

export const seg = (name, options, current) => `<span class="seg" data-seg="${name}">${options.map(([v, label]) =>
  `<button type="button" data-v="${esc(v)}" aria-pressed="${String(v) === String(current)}">${esc(label)}</button>`).join("")}</span>`;
export function wireSeg(root, name, onChange) {
  const s = root.querySelector(`[data-seg="${name}"]`);
  s.querySelectorAll("button").forEach((b) => b.onclick = () => {
    s.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    onChange && onChange(b.dataset.v);
  });
  return () => s.querySelector("[aria-pressed=true]")?.dataset.v;
}

// Live updates: run fn (debounced) whenever the queue or printers change, while `alive()` is true.
export function onLive(types, fn, alive, wait = 400) {
  let timer = null;
  const handler = (ev) => {
    if (!alive()) return window.removeEventListener("pf:ws", handler);
    if (!types.includes(ev.detail?.type)) return;
    clearTimeout(timer);
    timer = setTimeout(() => alive() && fn(), wait);
  };
  window.addEventListener("pf:ws", handler);
}

export const getPrinters = () => api("/api/printers");
