// A modal dialog with arbitrary content (forms, details). confirmModal in ui.js covers yes/no questions.
import { $, esc, icon } from "./ui.js";
import { LOCALE } from "./i18n.js";
import { withSymbol } from "./money.js";

let onClose = null, mine = false;

export function openModal(html, { wide = false, close } = {}) {
  const m = $("#modal");
  m.innerHTML = `<div class="modal ${wide ? "wide" : ""}" role="dialog" aria-modal="true">${html}</div>`;
  m.hidden = false;
  onClose = close || null;
  mine = true;
  m.onclick = (e) => { if (e.target === m) closeModal(); };
  const first = m.querySelector("input:not([type=hidden]), select, textarea, button.primary");
  if (first) setTimeout(() => first.focus(), 0);
  return m.firstElementChild;
}

export function closeModal() {
  const m = $("#modal");
  if (m.hidden || !mine) return;
  mine = false;
  m.hidden = true;
  m.innerHTML = "";
  const cb = onClose; onClose = null;
  if (cb) cb();
}

export const modalOpen = () => !$("#modal").hidden;

document.addEventListener("keydown", (e) => { if (e.key === "Escape" && mine) closeModal(); });

// Number formats used on several pages
export const fmtG = (g) => g == null ? "–" : (Math.abs(g) >= 1000 ? `${(g / 1000).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} kg` : `${Math.round(g)} g`);
export const fmtMoney = (v, cur = "kr") => v == null ? "–" : withSymbol(v.toLocaleString(LOCALE, { minimumFractionDigits: v < 100 && v % 1 ? 2 : 0, maximumFractionDigits: v < 100 ? 2 : 0 }), cur);
export const fmtNum = (v, d = 0) => v == null ? "–" : v.toLocaleString(LOCALE, { maximumFractionDigits: d });
window.addEventListener("hashchange", () => closeModal());

// KPI tile in the shared .stats/.stat style, with an optional sub line. attrs: e.g. 'data-go="x"' makes it a button.
export function statTile(st, ic, value, label, sub = "", attrs = "") {
  const tag = attrs ? "button" : "div";
  return `<${tag} class="card stat st-${st}" ${attrs} ${attrs ? "" : 'style="cursor:default"'}><span class="si">${icon(ic)}</span>
    <span><div class="v">${value}</div><div class="l">${esc(label)}</div>${sub ? `<div class="hint">${sub}</div>` : ""}</span></${tag}>`;
}
