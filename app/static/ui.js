// Shared UI helpers for every page module (dashboard, queue, library, filament, business, ...).
import { t } from "./i18n.js";

export const $ = (sel, el = document) => el.querySelector(sel);
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// JSON API call; throws Error(detail) with the server's Danish message on failure.
export async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {},
    ...opts,
    body: opts.body && !(opts.body instanceof FormData) ? JSON.stringify(opts.body) : opts.body,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

export function toast(msg, err = false) {
  const el = document.createElement("div");
  el.className = "toast" + (err ? " err" : "");
  el.textContent = msg;
  $("#toasts").append(el);
  setTimeout(() => el.remove(), err ? 6000 : 3000);
}

// Run fn, show okMsg on success or the error as a red toast. Returns fn's result or undefined.
export async function act(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg); return r; }
  catch (e) { toast(e.message, true); }
}

export function fmtDur(s) {
  if (s == null) return "";
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  if (h >= 24) return `${Math.floor(h / 24)}d ${h % 24}t`;
  if (h) return `${h}t ${m}m`;
  return m ? `${m}m` : `${s}s`;
}
export const fmtClock = (d) => d.toLocaleTimeString("da-DK", { hour: "2-digit", minute: "2-digit" });

export function confirmModal(title, text, okLabel, danger = false) {
  return new Promise((resolve) => {
    const m = $("#modal");
    m.innerHTML = `<div class="modal" role="dialog" aria-modal="true"><h2>${esc(title)}</h2><p>${esc(text)}</p>
      <div class="btn-row"><button class="btn" data-r="0">${t("Annuller")}</button>
      <button class="btn ${danger ? "danger solid" : "primary"}" data-r="1">${esc(okLabel)}</button></div></div>`;
    m.hidden = false;
    const done = (v) => { m.hidden = true; m.innerHTML = ""; resolve(v); };
    m.querySelectorAll("[data-r]").forEach((b) => b.onclick = () => done(b.dataset.r === "1"));
    m.onclick = (e) => e.target === m && done(false);
    m.querySelector("[data-r='1']").focus();
  });
}
