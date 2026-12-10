// Shared UI helpers for every page. Import what you need:
//   import { api, esc, icon, toast, confirmModal, act, fmtDur, fmtClock, emptyState, pageHead } from "../ui.js";
import { lang, t, LOCALE } from "./i18n.js";

export const $ = (sel, el = document) => el.querySelector(sel);
export const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ---------------------------------------------------------------- api
export async function api(path, opts = {}) {
  const isForm = opts.body instanceof FormData;
  const res = await fetch(path, {
    ...opts,
    headers: { "X-Lang": lang, ...(opts.body && !isForm ? { "Content-Type": "application/json" } : {}) },
    body: opts.body && !isForm ? JSON.stringify(opts.body) : opts.body,
  });
  if (!res.ok) {
    // Logged out (session expired or revoked): auth.js shows the login screen.
    if (res.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event("pf:login-required"));
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : (j.detail?.[0]?.msg || JSON.stringify(j.detail));
    } catch {}
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

/** Run an async action; show a toast on success (optional) or error. Returns the result or undefined. */
export async function act(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg, "ok"); return r ?? true; }
  catch (e) { toast(e.message, "err"); }
}

// ---------------------------------------------------------------- icons
// 24x24 stroke icons. icon("printer"), icon("check", "lg"). Add new ones here.
const P = {
  home: '<path class="d" d="M6 9.8V19a1.5 1.5 0 0 0 1.5 1.5h9A1.5 1.5 0 0 0 18 19V9.8L12 4.8z"/><path d="M3.5 11.3 12 4.2l8.5 7.1"/><path d="M6 9.8V19a1.5 1.5 0 0 0 1.5 1.5h9A1.5 1.5 0 0 0 18 19V9.8"/><path d="M10 20.5v-4.5a2 2 0 0 1 4 0v4.5"/>',
  printer: '<rect x="3.5" y="3" width="17" height="18" rx="2.5"/><path d="M3.5 8h17"/><path class="d" d="M9.3 8h5.4v2.8a1 1 0 0 1-1 1h-3.4a1 1 0 0 1-1-1z"/><path d="M9.3 8h5.4v2.8a1 1 0 0 1-1 1h-3.4a1 1 0 0 1-1-1z"/><path d="m11.2 11.8.8 1.4.8-1.4"/><path class="d" d="M9.5 17.5v-1.7a1.3 1.3 0 0 1 1.3-1.3h2.4a1.3 1.3 0 0 1 1.3 1.3v1.7z"/><path d="M6.5 17.5h11"/>',
  history: '<path d="M4.2 12a7.8 7.8 0 1 0 2.3-5.5L4.2 8.8"/><path d="M4.2 4.5v4.3h4.3"/><path d="M12 8v4l2.8 1.8"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  pause: '<rect class="d" x="6.5" y="5" width="3.8" height="14" rx="1.5"/><rect class="d" x="13.7" y="5" width="3.8" height="14" rx="1.5"/><rect x="6.5" y="5" width="3.8" height="14" rx="1.5"/><rect x="13.7" y="5" width="3.8" height="14" rx="1.5"/>',
  play: '<path class="d" d="M7 5.6v12.8a1.2 1.2 0 0 0 1.8 1l10.4-6.4a1.2 1.2 0 0 0 0-2L8.8 4.6A1.2 1.2 0 0 0 7 5.6z"/><path d="M7 5.6v12.8a1.2 1.2 0 0 0 1.8 1l10.4-6.4a1.2 1.2 0 0 0 0-2L8.8 4.6A1.2 1.2 0 0 0 7 5.6z"/>',
  stop: '<rect class="d" x="6" y="6" width="12" height="12" rx="2.5"/><rect x="6" y="6" width="12" height="12" rx="2.5"/>',
  upload: '<path d="M12 15V4.5"/><path d="m7.5 9 4.5-4.5L16.5 9"/><path d="M4 15v3a2.5 2.5 0 0 0 2.5 2.5h11A2.5 2.5 0 0 0 20 18v-3"/>',
  alert: '<path class="d" d="M10.3 4.3 3 17.3a2 2 0 0 0 1.7 3h14.6a2 2 0 0 0 1.7-3L13.7 4.3a2 2 0 0 0-3.4 0z"/><path d="M10.3 4.3 3 17.3a2 2 0 0 0 1.7 3h14.6a2 2 0 0 0 1.7-3L13.7 4.3a2 2 0 0 0-3.4 0z"/><path d="M12 9.5v4"/><circle class="f" cx="12" cy="16.8" r="1"/>',
  offline: '<path d="M2.5 9a14.5 14.5 0 0 1 4-2.6M10.3 5.6A14.5 14.5 0 0 1 21.5 9"/><path d="M5.5 12.5a10 10 0 0 1 3.6-2.2M14.8 10.3a10 10 0 0 1 3.7 2.2"/><path d="M9 16a5 5 0 0 1 6 0"/><path d="m3.5 3.5 17 17"/>',
  thermo: '<path d="M9.5 13.8V5.5a2.5 2.5 0 0 1 5 0v8.3a4.5 4.5 0 1 1-5 0z"/><circle class="f" cx="12" cy="17.2" r="1.7"/><path d="M12 9v7"/>',
  settings: '<path class="d" d="M18.86 10.61 L21.12 10.81 L21.12 13.19 L18.86 13.39 L17.83 15.87 L19.29 17.61 L17.61 19.29 L15.87 17.83 L13.39 18.86 L13.19 21.12 L10.81 21.12 L10.61 18.86 L8.13 17.83 L6.39 19.29 L4.71 17.61 L6.17 15.87 L5.14 13.39 L2.88 13.19 L2.88 10.81 L5.14 10.61 L6.17 8.13 L4.71 6.39 L6.39 4.71 L8.13 6.17 L10.61 5.14 L10.81 2.88 L13.19 2.88 L13.39 5.14 L15.87 6.17 L17.61 4.71 L19.29 6.39 L17.83 8.13z"/><path d="M18.86 10.61 L21.12 10.81 L21.12 13.19 L18.86 13.39 L17.83 15.87 L19.29 17.61 L17.61 19.29 L15.87 17.83 L13.39 18.86 L13.19 21.12 L10.81 21.12 L10.61 18.86 L8.13 17.83 L6.39 19.29 L4.71 17.61 L6.17 15.87 L5.14 13.39 L2.88 13.19 L2.88 10.81 L5.14 10.61 L6.17 8.13 L4.71 6.39 L6.39 4.71 L8.13 6.17 L10.61 5.14 L10.81 2.88 L13.19 2.88 L13.39 5.14 L15.87 6.17 L17.61 4.71 L19.29 6.39 L17.83 8.13z"/><circle cx="12" cy="12" r="2.8"/>',
  search: '<circle class="d" cx="11" cy="11" r="6.5"/><circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.4-4.4"/>',
  x: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
  chevron: '<path d="m9.5 6 6 6-6 6"/>',
  back: '<path d="m14.5 6-6 6 6 6"/>',
  sparkles: '<path class="d" d="M10 3.5c.6 3.6 2.4 5.4 6 6-3.6.6-5.4 2.4-6 6-.6-3.6-2.4-5.4-6-6 3.6-.6 5.4-2.4 6-6z"/><path d="M10 3.5c.6 3.6 2.4 5.4 6 6-3.6.6-5.4 2.4-6 6-.6-3.6-2.4-5.4-6-6 3.6-.6 5.4-2.4 6-6z"/><path d="M18 14.5c.3 1.6 1 2.3 2.5 2.5-1.5.3-2.2 1-2.5 2.5-.3-1.5-1-2.2-2.5-2.5 1.5-.2 2.2-.9 2.5-2.5z"/>',
  spool: '<path class="d" d="M7.5 6h9v12h-9a2.6 6 0 0 1 0-12z"/><path d="M7.5 3.5a3.3 8.5 0 0 0 0 17"/><path d="M7.5 3.5h9M7.5 20.5h9"/><ellipse cx="16.5" cy="12" rx="3.3" ry="8.5"/><ellipse cx="16.5" cy="12" rx="1.1" ry="2.6"/>',
  layers: '<path class="d" d="M12 3.5 20.5 8 12 12.5 3.5 8z"/><path d="M12 3.5 20.5 8 12 12.5 3.5 8z"/><path d="m3.5 12 8.5 4.5 8.5-4.5"/><path d="m3.5 16 8.5 4.5 8.5-4.5"/>',
  pin: '<path class="d" d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.4"/>',
  edit: '<path class="d" d="M14.5 5.5l4 4L9 19H5v-4z"/><path d="M14.5 5.5l1.3-1.3a1.6 1.6 0 0 1 2.3 0l1.7 1.7a1.6 1.6 0 0 1 0 2.3L18.5 9.5 9 19H5v-4z"/><path d="m13 7 4 4"/>',
  inbox: '<path class="d" d="M3.5 13.5h4.5l1.5 2.5h5l1.5-2.5h4.5v5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/><path d="M3.5 13.5h4.5l1.5 2.5h5l1.5-2.5h4.5"/><path d="M6.2 4.5h11.6l2.7 9v5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-5z"/>',
  chat: '<path class="d" d="M4 6.5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-8l-4 3.5v-3.5a2 2 0 0 1-2-2z"/><path d="M4 6.5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-8l-4 3.5v-3.5a2 2 0 0 1-2-2z"/><path d="M8.5 9h7M8.5 12h4"/>',
  ruler: '<rect class="d" x="2.5" y="8" width="19" height="8" rx="2"/><rect x="2.5" y="8" width="19" height="8" rx="2"/><path d="M7 8v3M10.5 8v4.5M14 8v3M17.5 8v4.5"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.8a3.5 3.5 0 0 1 0 6.4M18 14a6.5 6.5 0 0 1 3.5 6"/>',
  qr: '<rect x="3.5" y="3.5" width="7" height="7" rx="2"/><rect x="13.5" y="3.5" width="7" height="7" rx="2"/><rect x="3.5" y="13.5" width="7" height="7" rx="2"/><rect class="f" x="5.8" y="5.8" width="2.4" height="2.4" rx=".6"/><rect class="f" x="15.8" y="5.8" width="2.4" height="2.4" rx=".6"/><rect class="f" x="5.8" y="15.8" width="2.4" height="2.4" rx=".6"/><path d="M13.5 13.5h3v3M20.5 13.5v.01M13.5 20.5h.01M17 20.5h3.5V17"/>',
  building: '<path class="d" d="M4 20.5V6.8l7-3.3v17z"/><path d="M4 20.5V6.8l7-3.3v17"/><path d="M11 9.5h7.5a1.5 1.5 0 0 1 1.5 1.5v9.5"/><path d="M2.5 20.5h19"/><path d="M7.5 9.5v.01M7.5 13v.01M7.5 16.5v.01M14.5 13h2M14.5 16.5h2"/>',
  cart: '<circle class="f" cx="9" cy="19.8" r="1.4"/><circle class="f" cx="17.5" cy="19.8" r="1.4"/><path d="M2.5 3.5h2.2a1 1 0 0 1 1 .8L8 15h10.3l2.2-8H6.6"/>',
  trash: '<path class="d" d="M6.5 7l.8 12a1.5 1.5 0 0 0 1.5 1.4h6.4a1.5 1.5 0 0 0 1.5-1.4l.8-12z"/><path d="M4.5 7h15"/><path d="M9 7V5a1.5 1.5 0 0 1 1.5-1.5h3A1.5 1.5 0 0 1 15 5v2"/><path d="M6.5 7l.8 12a1.5 1.5 0 0 0 1.5 1.4h6.4a1.5 1.5 0 0 0 1.5-1.4l.8-12"/><path d="M10 11v5.5M14 11v5.5"/>',
  clock: '<circle class="d" cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  wifi: '<path d="M2.5 9a14 14 0 0 1 19 0"/><path d="M5.5 12.5a9.5 9.5 0 0 1 13 0"/><path d="M8.7 16a4.8 4.8 0 0 1 6.6 0"/><circle class="f" cx="12" cy="19.3" r="1.1"/>',
  grid: '<rect class="d" x="3.5" y="3.5" width="7" height="7" rx="2"/><rect class="d" x="13.5" y="13.5" width="7" height="7" rx="2"/><rect x="3.5" y="3.5" width="7" height="7" rx="2"/><rect x="13.5" y="3.5" width="7" height="7" rx="2"/><rect x="3.5" y="13.5" width="7" height="7" rx="2"/><rect x="13.5" y="13.5" width="7" height="7" rx="2"/>',
  rows: '<rect class="d" x="3.5" y="4" width="17" height="6.5" rx="2"/><rect x="3.5" y="4" width="17" height="6.5" rx="2"/><rect x="3.5" y="13.5" width="17" height="6.5" rx="2"/>',
  info: '<circle class="d" cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="8.5"/><path d="M12 11v5"/><circle class="f" cx="12" cy="7.9" r="1"/>',
  hand: '<path d="M8 13V5.5a1.5 1.5 0 0 1 3 0V12"/><path d="M11 11V4.5a1.5 1.5 0 0 1 3 0V11"/><path d="M14 11V6a1.5 1.5 0 0 1 3 0v8a7 7 0 0 1-7 7 6 6 0 0 1-5.3-3.2L3 14.5a1.5 1.5 0 0 1 2.6-1.5L8 16"/>',
  chart: '<rect x="4" y="12" width="4" height="8" rx="1.2"/><rect class="d" x="10" y="4.5" width="4" height="15.5" rx="1.2"/><rect x="10" y="4.5" width="4" height="15.5" rx="1.2"/><rect x="16" y="9" width="4" height="11" rx="1.2"/>',
  bell: '<path class="d" d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z"/><path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z"/><path d="M10 21.2h4"/>',
  mail: '<rect class="d" x="3" y="5" width="18" height="14" rx="2.5"/><rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m4 7 8 6 8-6"/>',
  camera: '<path class="d" d="M3 8.5A2.5 2.5 0 0 1 5.5 6h2l1.6-2h5.8l1.6 2h2A2.5 2.5 0 0 1 21 8.5v9a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z"/><path d="M3 8.5A2.5 2.5 0 0 1 5.5 6h2l1.6-2h5.8l1.6 2h2A2.5 2.5 0 0 1 21 8.5v9a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z"/><circle cx="12" cy="12.8" r="3.5"/>',
  expand: '<path d="M4 9V5.5A1.5 1.5 0 0 1 5.5 4H9M20 9V5.5A1.5 1.5 0 0 0 18.5 4H15M4 15v3.5A1.5 1.5 0 0 0 5.5 20H9M20 15v3.5a1.5 1.5 0 0 1-1.5 1.5H15"/>',
  rotate: '<path d="M20 11.5a8 8 0 1 0-2.4 5.7"/><path d="M20 4.5v7h-7"/>',
  box: '<path class="d" d="m12 3 8.5 4.5L12 12 3.5 7.5z"/><path d="m12 3 8.5 4.5v9L12 21l-8.5-4.5v-9z"/><path d="m3.5 7.5 8.5 4.5 8.5-4.5"/><path d="M12 12v9"/>',
  download: '<path d="M12 4.5V15"/><path d="m7.5 10.5 4.5 4.5 4.5-4.5"/><path d="M4 15v3a2.5 2.5 0 0 0 2.5 2.5h11A2.5 2.5 0 0 0 20 18v-3"/>',
  refresh: '<path d="M19.5 11a7.8 7.8 0 0 0-14-4.6L4 8.3"/><path d="M4 3.8v4.5h4.5"/><path d="M4.5 13a7.8 7.8 0 0 0 14 4.6L20 15.7"/><path d="M20 20.2v-4.5h-4.5"/>',
  archive: '<rect class="d" x="3" y="4" width="18" height="5" rx="1.8"/><rect x="3" y="4" width="18" height="5" rx="1.8"/><path d="M5 9v9.5A2.5 2.5 0 0 0 7.5 21h9a2.5 2.5 0 0 0 2.5-2.5V9"/><path d="M10 13h4"/>',
  shield: '<path class="d" d="M12 3 4.5 6v5.5c0 4.6 3.2 8.3 7.5 9.5 4.3-1.2 7.5-4.9 7.5-9.5V6z"/><path d="M12 3 4.5 6v5.5c0 4.6 3.2 8.3 7.5 9.5 4.3-1.2 7.5-4.9 7.5-9.5V6z"/><path d="m8.7 12 2.4 2.4 4.3-4.6"/>',
  router: '<rect class="d" x="3" y="13" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><circle class="f" cx="7.2" cy="16.5" r="1"/><circle class="f" cx="10.8" cy="16.5" r="1"/><path d="M17 13V9"/><path d="M13.6 6.6a4.8 4.8 0 0 1 6.8 0"/>',
  plug: '<path d="M9 3v4.5M15 3v4.5"/><path class="d" d="M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M12 17v4"/>',
  lock: '<rect class="d" x="4.5" y="10.5" width="15" height="10" rx="2.5"/><rect x="4.5" y="10.5" width="15" height="10" rx="2.5"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/><circle class="f" cx="12" cy="15.5" r="1.3"/>',
  logout: '<path d="M14.5 4H18a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3.5"/><path d="M9.5 16.5 5 12l4.5-4.5"/><path d="M5 12h10"/>',
  phone: '<rect class="d" x="6.5" y="2.5" width="11" height="19" rx="2.8"/><rect x="6.5" y="2.5" width="11" height="19" rx="2.8"/><path d="M10.5 18.3h3"/>',
  globe: '<circle cx="12" cy="12" r="8.8"/><path d="M3.5 12h17"/><path d="M12 3.2c2.4 2.6 3.7 5.5 3.7 8.8s-1.3 6.2-3.7 8.8c-2.4-2.6-3.7-5.5-3.7-8.8S9.6 5.8 12 3.2z"/>',
  copy: '<rect class="d" x="8.5" y="8.5" width="12" height="12" rx="2.5"/><rect x="8.5" y="8.5" width="12" height="12" rx="2.5"/><path d="M15.5 8.5V6a2.5 2.5 0 0 0-2.5-2.5H6A2.5 2.5 0 0 0 3.5 6v7A2.5 2.5 0 0 0 6 15.5h2.5"/>',
  sun: '<circle class="d" cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="4"/><path d="M12 2.8v2.2M12 19v2.2M2.8 12H5M19 12h2.2M5.5 5.5l1.6 1.6M16.9 16.9l1.6 1.6M5.5 18.5l1.6-1.6M16.9 7.1l1.6-1.6"/>',
  moon: '<path class="d" d="M19.5 14.6A7.8 7.8 0 0 1 9.4 4.5a7.8 7.8 0 1 0 10.1 10.1z"/><path d="M19.5 14.6A7.8 7.8 0 0 1 9.4 4.5a7.8 7.8 0 1 0 10.1 10.1z"/>',
  monitor: '<rect class="d" x="2.5" y="4" width="19" height="13" rx="2.2"/><rect x="2.5" y="4" width="19" height="13" rx="2.2"/><path d="M8.5 20.5h7M12 17v3.5"/>',
  eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle class="d" cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="3"/>',
  wrench: '<path class="d" d="M14.7 6.3a4 4 0 0 0-5.4 5.2L3.5 17.3a1.8 1.8 0 0 0 2.6 2.6l5.8-5.8a4 4 0 0 0 5.2-5.4l-2.6 2.6-2.2-.4-.4-2.2z"/><path d="M14.7 6.3a4 4 0 0 0-5.4 5.2L3.5 17.3a1.8 1.8 0 0 0 2.6 2.6l5.8-5.8a4 4 0 0 0 5.2-5.4l-2.6 2.6-2.2-.4-.4-2.2z"/>',
  swap: '<rect class="d" x="4" y="13" width="16" height="3" rx="1.2"/><rect x="4" y="13" width="16" height="3" rx="1.2"/><rect x="4" y="18.2" width="16" height="2.6" rx="1.1"/><path d="M7 9.5h10"/><path d="m14 6.5 3 3-3 3"/><path d="M12 3.5H7"/>',
  folder: '<path class="d" d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2.5h7.5A2.5 2.5 0 0 1 21 10v7.5a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z"/><path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2.5h7.5A2.5 2.5 0 0 1 21 10v7.5a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z"/>',
  tag: '<path class="d" d="M3.5 12.6V5a1.5 1.5 0 0 1 1.5-1.5h7.6a1.5 1.5 0 0 1 1 .44l7 7a1.5 1.5 0 0 1 0 2.12l-7.6 7.6a1.5 1.5 0 0 1-2.12 0l-7-7a1.5 1.5 0 0 1-.38-1.06z"/><path d="M3.5 12.6V5a1.5 1.5 0 0 1 1.5-1.5h7.6a1.5 1.5 0 0 1 1 .44l7 7a1.5 1.5 0 0 1 0 2.12l-7.6 7.6a1.5 1.5 0 0 1-2.12 0l-7-7a1.5 1.5 0 0 1-.38-1.06z"/><circle class="f" cx="8.3" cy="8.3" r="1.5"/>',
  filter: '<path class="d" d="M4.5 5h15a.8.8 0 0 1 .6 1.3L14 13v5.5l-4 2V13L3.9 6.3A.8.8 0 0 1 4.5 5z"/><path d="M4.5 5h15a.8.8 0 0 1 .6 1.3L14 13v5.5l-4 2V13L3.9 6.3A.8.8 0 0 1 4.5 5z"/>',
  sort: '<path d="M7 4v16M3.5 16.5 7 20l3.5-3.5"/><path d="M14 6h7M14 11h5M14 16h3"/>',
  update: '<circle class="d" cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="8.5"/><path d="M12 16.5V8"/><path d="m8.3 11.5 3.7-3.7 3.7 3.7"/>',
  chip: '<rect class="d" x="6" y="6" width="12" height="12" rx="2.2"/><rect x="6" y="6" width="12" height="12" rx="2.2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/><path d="M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/>',
};
export function icon(name, cls = "") {
  return `<svg class="i i-${P[name] ? name : "info"} ${cls}" viewBox="0 0 24 24" aria-hidden="true">${P[name] || P.info}</svg>`;
}

// ---------------------------------------------------------------- feedback
export function toast(msg, kind = "") {
  if (kind === true) kind = "err";  // old signature: toast(msg, isError)
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.innerHTML = `${icon(kind === "err" ? "alert" : "check")}<span>${esc(msg)}</span>`;
  $("#toasts").append(el);
  setTimeout(() => el.classList.add("out"), kind === "err" ? 6000 : 2800);
  setTimeout(() => el.remove(), kind === "err" ? 6400 : 3200);
}

/** Promise<boolean>. Never use window.confirm/alert. */
export function confirmModal(title, text, okLabel, danger = false) {
  return new Promise((resolve) => {
    const m = $("#modal");
    m.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="mt">
      <h2 id="mt">${esc(title)}</h2><p>${esc(text)}</p>
      <div class="btn-row end"><button class="btn ghost" data-r="0">${t("Cancel")}</button>
      <button class="btn ${danger ? "danger" : "primary"}" data-r="1">${esc(okLabel)}</button></div></div>`;
    m.hidden = false;
    const done = (v) => { m.hidden = true; m.innerHTML = ""; document.removeEventListener("keydown", key); resolve(v); };
    const key = (e) => e.key === "Escape" && done(false);
    document.addEventListener("keydown", key);
    $$("[data-r]", m).forEach((b) => b.onclick = () => done(b.dataset.r === "1"));
    m.onclick = (e) => e.target === m && done(false);
    $("[data-r='1']", m).focus();
  });
}

// ---------------------------------------------------------------- formatting
export function fmtDur(s) {
  if (s == null) return "";
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  if (h >= 24) return `${Math.floor(h / 24)}${t("d")} ${h % 24}${t("h")}`;
  if (h) return `${h}${t("h")} ${String(m).padStart(2, "0")}m`;
  return m ? `${m} min` : `${s} ${t("sec")}`;
}
export const fmtClock = (d) => d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }).replace(".", ":");
export const fmtTemp = (a, b) => a == null ? "–" : `${Math.round(a)}°` + (b ? `<small> / ${Math.round(b)}°</small>` : "");
/** "at 14:30", "tomorrow at 07:10" or "Fri at 09:00" (Danish: "kl. 14:30", "i morgen kl. 07:10", "fre. kl. 09:00") */
export function fmtWhen(secondsFromNow) {
  const d = new Date(Date.now() + secondsFromNow * 1000), now = new Date();
  const days = Math.round((new Date(d.toDateString()) - new Date(now.toDateString())) / 864e5);
  const time = `${t("at")} ${fmtClock(d)}`;
  if (days === 0) return time;
  if (days === 1) return `${t("tomorrow")} ${time}`;
  return `${d.toLocaleDateString(LOCALE, { weekday: "short" })} ${time}`;
}

// ---------------------------------------------------------------- building blocks
export function pageHead(title, sub = "", actions = "") {
  return `<header class="page-head"><div><h1>${esc(title)}</h1>${sub ? `<p class="sub">${sub}</p>` : ""}</div>
    <div class="btn-row">${actions}</div></header>`;
}

export function emptyState({ art = "printer", title, text = "", actions = "" }) {
  return `<div class="empty"><div class="empty-art">${icon(art)}</div><h2>${esc(title)}</h2>
    ${text ? `<p>${text}</p>` : ""}<div class="btn-row center">${actions}</div></div>`;
}

/** Circular progress ring, value 0..100. */
export function ring(value, size = 56, label = "") {
  const r = 22, c = 2 * Math.PI * r, v = Math.max(0, Math.min(100, value || 0));
  return `<span class="ring" style="--size:${size}px"><svg viewBox="0 0 50 50"><circle class="track" cx="25" cy="25" r="${r}"/>
    <circle class="val" cx="25" cy="25" r="${r}" stroke-dasharray="${c}" stroke-dashoffset="${c * (1 - v / 100)}"/></svg>
    <b>${label || Math.round(v) + "%"}</b></span>`;
}

// ---------------------------------------------------------------- live redraws
// Redrawing while a finger or mouse button is down can swallow the click. Wrap live
// redraw functions: subscribe(deferWhileTouching(draw)).
let touching = false;
const queued = new Set();
document.addEventListener("pointerdown", () => { touching = true; }, true);
document.addEventListener("pointerup", () => setTimeout(() => {
  touching = false;
  const q = [...queued]; queued.clear(); q.forEach((fn) => fn());
}, 120), true);
export const deferWhileTouching = (fn) => () => (touching ? queued.add(fn) : fn());
