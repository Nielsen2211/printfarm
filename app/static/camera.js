// Live printer cameras: shared view component, full-screen viewer and the camera settings dialog.
//
//   import { CamView, cams, loadCams, openCamFull, openCamSettings } from "./camera.js";
//   const v = new CamView(printerId, { live: true });   // live MJPEG, or { live: false, interval: 3000 } for stills
//   el.append(v.el); v.start();  ...  v.destroy();
//
// The server keeps one connection per camera however many views are open (app/camera/hub.py).
import "./lang/da/camera.js";
import { $, $$, act, api, esc, fmtDur, icon, toast } from "./ui.js";
import { LOCALE, t } from "./i18n.js";
import { notify, onMessage, store, subscribe } from "./store.js";
import { closeModal, openModal } from "./modal.js";

const BLANK = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";

// ---------------------------------------------------------------- camera info cache
export const cams = { info: new Map(), dashboard: true, loaded: false };
const listeners = new Set();
let loading = null;

export function loadCams() {
  loading ??= api("/api/camera").then((r) => {
    cams.info = new Map(r.cameras.map((c) => [c.printer_id, c]));
    cams.dashboard = r.dashboard;
    cams.loaded = true;
    listeners.forEach((fn) => { try { fn(); } catch (e) { console.error(e); } });
  }).catch(() => {}).finally(() => { loading = null; });
  return loading;
}
export const onCams = (fn) => (listeners.add(fn), () => listeners.delete(fn));
export const camOf = (pid) => cams.info.get(pid);
export const hasCam = (pid) => !!cams.info.get(pid)?.available;

onMessage("camera.update", () => loadCams());
// a printer was added or removed: look for its camera
let known = "";
subscribe(() => {
  const ids = [...store.printers.keys()].sort().join(",");
  if (cams.loaded && ids !== known) loadCams();
  known = ids;
});

// ---------------------------------------------------------------- the view
const active = new Set();
document.addEventListener("visibilitychange", () => active.forEach((v) => document.hidden ? v._pause() : v._resume()));

/** CSS transform for the camera's rotation/mirroring. 90/270 are scaled to fit the 16:9 frame. */
export function camTransform(c) {
  if (!c) return "";
  const parts = [];
  if (c.rotate) parts.push(`rotate(${c.rotate}deg)`);
  if (c.rotate === 90 || c.rotate === 270) parts.push("scale(.5625)");
  if (c.flip_h) parts.push("scaleX(-1)");
  if (c.flip_v) parts.push("scaleY(-1)");
  return parts.join(" ");
}

export class CamView {
  constructor(pid, { live = true, interval = 3000, tools = true, onOpen = null } = {}) {
    this.pid = pid;
    this.live = live;
    this.interval = interval;
    this.running = false;
    this.el = document.createElement("div");
    this.el.className = "cam";
    this.el.dataset.state = "loading";
    this.el.innerHTML = `<img alt="${esc(t("Camera"))}" draggable="false">
      <div class="cam-msg"><span class="spinner"></span><span class="txt"></span></div>
      ${live ? `<span class="cam-live">${t("Live")}</span>` : `<span class="cam-age"></span>`}
      ${tools ? `<div class="cam-tools"><button class="btn sm icon-only" data-cam="full" title="${t("Full screen")}" aria-label="${t("Full screen")}">${icon("expand")}</button></div>` : ""}`;
    this.img = $("img", this.el);
    this.img.onload = () => { if (this.img.src !== BLANK) { this._set("ok"); this.lastFrame = Date.now(); } };
    this.img.onerror = () => { if (this.running && this.img.src !== BLANK) this._failed(); };
    const full = $("[data-cam=full]", this.el);
    if (full) full.onclick = (e) => { e.stopPropagation(); openCamFull(pid); };
    if (onOpen) { this.el.classList.add("clickable"); this.el.onclick = onOpen; }
    this.apply();
  }

  apply() {
    const c = camOf(this.pid);
    this.img.style.transform = camTransform(c);
    if (c && !c.available) this._set("off", c.reason);
  }

  start() {
    if (this.running) return;
    this.running = true;
    active.add(this);
    if (!document.hidden) this._resume();
  }

  stop() {
    this.running = false;
    active.delete(this);
    this._pause();
  }

  destroy() { this.stop(); this.el.remove(); }

  _resume() {
    if (!this.running) return;
    const c = camOf(this.pid);
    if (c && !c.available) { this._set("off", c.reason); return; }
    if (this.el.dataset.state !== "ok") this._set("loading");
    clearTimeout(this.retry); clearInterval(this.timer);
    if (this.live) {
      this.img.src = `/api/camera/${this.pid}/stream?v=${Date.now()}`;
      this.misses = 0;
      this.timer = setInterval(() => this._watch(), 8000);
    } else {
      this._snap();
      this.timer = setInterval(() => this._snap(), this.interval);
    }
  }

  _pause() {
    clearTimeout(this.retry); clearInterval(this.timer);
    if (this.live) this.img.src = BLANK;  // closes the stream
    this.snapBusy = false;
  }

  async _snap() {
    if (this.snapBusy) return;
    this.snapBusy = true;
    try {
      const r = await fetch(`/api/camera/${this.pid}/snapshot?v=${Date.now()}`, { cache: "no-store" });
      if (!this.running) return;
      if (!r.ok) {
        let msg = t("The camera does not answer.");
        try { msg = (await r.json()).detail || msg; } catch { /* not json */ }
        this._set(r.status === 409 ? "off" : "error", msg);
        return;
      }
      const url = URL.createObjectURL(await r.blob());
      const old = this.objUrl;
      this.objUrl = url;
      this.img.src = url;
      if (old) setTimeout(() => URL.revokeObjectURL(old), 1000);
      const age = $(".cam-age", this.el);
      if (age) age.textContent = new Date().toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit", second: "2-digit" }).replaceAll(".", ":");
    } catch {
      if (this.running) this._set("error", t("No connection to PrintFarm."));
    } finally { this.snapBusy = false; }
  }

  async _watch() {
    // a live stream gives no "ended" event: ask the server whether we are still being fed
    if (!this.running || document.hidden) return;
    try {
      const c = await api(`/api/camera/${this.pid}`);
      cams.info.set(this.pid, c);
      if (!c.available) { this._pause(); this._set("off", c.reason); return; }
      if (c.error) this._set("error", c.error);
      this.misses = c.viewers ? 0 : (this.misses || 0) + 1;
      if (this.misses >= 2 || (c.error && this.el.dataset.state === "error")) this._restart(4000);
    } catch { /* server away: the app shows that already */ }
  }

  async _failed() {
    this._pause();
    let msg = t("The camera does not answer.");
    try {
      const c = await api(`/api/camera/${this.pid}`);
      cams.info.set(this.pid, c);
      if (!c.available) { this._set("off", c.reason); return; }
      msg = c.error || msg;
    } catch { /* keep the default text */ }
    this._set("error", msg);
    this._restart(6000);
  }

  _restart(ms) {
    clearTimeout(this.retry);
    this.retry = setTimeout(() => { if (this.running && !document.hidden) { this._pause(); this._resume(); } }, ms);
  }

  _set(state, msg = "") {
    this.el.dataset.state = state;
    const box = $(".cam-msg", this.el);
    const txt = $(".txt", box);
    if (state === "loading") txt.textContent = t("Connecting to the camera…");
    else if (state === "error") txt.innerHTML = `${icon("alert")}<span>${esc(msg)}</span><small>${t("Trying again in a moment…")}</small>`;
    else if (state === "off") txt.innerHTML = `${icon("camera")}<span>${msg}</span>`;  // reasons are our own Danish text with <b>
    else txt.textContent = "";
  }
}

// ---------------------------------------------------------------- full screen
let full = null;

export function openCamFull(pid) {
  closeCamFull();
  const wrap = document.createElement("div");
  wrap.className = "cam-full";
  wrap.setAttribute("role", "dialog");
  wrap.setAttribute("aria-modal", "true");
  wrap.innerHTML = `<div class="cam-full-bar"><div class="who"></div><span class="spacer"></span>
      <button class="btn sm ghost" data-x="settings">${icon("settings")}<span class="hide-sm">${t("Camera settings")}</span></button>
      <button class="btn sm ghost icon-only" data-x="close" aria-label="${t("Close")}">${icon("x")}</button></div>
    <div class="cam-full-body"></div>`;
  document.body.append(wrap);
  const view = new CamView(pid, { live: true, tools: false });
  $(".cam-full-body", wrap).append(view.el);
  view.start();
  const who = () => {
    const p = store.printers.get(pid);
    if (!p) return closeCamFull();
    const st = p.state;
    const busy = ["printing", "paused", "preparing"].includes(st.status);
    $(".who", wrap).innerHTML = `<strong>${esc(p.name)}</strong>
      <span class="faint">${busy && st.job_name ? esc(st.job_name) : ""}${busy && st.progress != null ? ` · ${Math.round(st.progress)}%` : ""}${busy && st.remaining_s != null ? ` · ${fmtDur(st.remaining_s)} ${t("left")}` : ""}</span>`;
  };
  who();
  const unsub = subscribe(who);
  const key = (e) => { if (e.key === "Escape" && $("#modal").hidden) closeCamFull(); };
  document.addEventListener("keydown", key);
  $("[data-x=close]", wrap).onclick = closeCamFull;
  $("[data-x=settings]", wrap).onclick = () => openCamSettings(pid, () => view.apply());
  wrap.onclick = (e) => { if (e.target === wrap || e.target.classList.contains("cam-full-body")) closeCamFull(); };
  full = { wrap, view, unsub, key };
  $("[data-x=close]", wrap).focus();
}

export function closeCamFull() {
  if (!full) return;
  full.view.destroy();
  full.unsub();
  document.removeEventListener("keydown", full.key);
  full.wrap.remove();
  full = null;
}
window.addEventListener("hashchange", closeCamFull);

// ---------------------------------------------------------------- settings dialog
const ROTATIONS = [0, 90, 180, 270];

export async function openCamSettings(pid, onSaved) {
  const p = store.printers.get(pid);
  let c;
  try { c = await api(`/api/camera/${pid}`); } catch (e) { toast(e.message, "err"); return; }
  const s = { ...c.settings };
  const autoName = { bambu: t("The printer's built-in camera"), moonraker: t("Webcam from Klipper (Mainsail/Fluidd)"),
    octoprint: t("Webcam from OctoPrint"), simulator: t("Demo camera") }[p?.kind] || t("The printer's own camera");
  const m = openModal(`<h2>${icon("camera")} ${t("Camera")} · ${esc(p?.name || "")}</h2>
    <form class="form" id="camf">
      <div class="choices cam-modes">
        ${[["auto", "sparkles", t("Automatic"), autoName], ["url", "wifi", t("Own address"), t("Another camera, e.g. an IP camera or webcam")], ["off", "x", t("No camera"), t("Don't show a camera for this printer")]]
          .map(([k, ic, title, text]) => `<button type="button" class="choice" data-mode="${k}" aria-pressed="${s.mode === k}"><span class="choice-icon">${icon(ic)}</span><strong>${title}</strong><p>${esc(text)}</p><span class="check">${icon("check")}</span></button>`).join("")}
      </div>
      <div id="auto-note"></div>
      <div class="field" id="url-field"><label for="cam-url">${t("Camera address")}</label>
        <div class="row"><input id="cam-url" value="${esc(s.url)}" placeholder="http://192.168.1.70:8080/?action=stream" autocomplete="off" spellcheck="false" style="flex:1">
          <button type="button" class="btn" id="cam-test">${t("Test")}</button></div>
        <span class="hint">${t("MJPEG stream, still image (.jpg) or rtsp://. If the camera needs a login: http://user:password@…")}</span>
        <div id="test-out"></div></div>
      <div class="field"><span class="label">${t("Rotate the picture")}</span>
        <div class="segmented" role="group" style="justify-self:start">${ROTATIONS.map((r) => `<button type="button" data-rot="${r}" aria-pressed="${+s.rotate === r}">${r}°</button>`).join("")}</div></div>
      <div class="toggle-list cam-flips">
        <label class="toggle-row"><div><strong>${t("Flip horizontally")}</strong></div><span class="switch"><input type="checkbox" id="fh" ${s.flip_h ? "checked" : ""}><span></span></span></label>
        <label class="toggle-row"><div><strong>${t("Flip vertically")}</strong></div><span class="switch"><input type="checkbox" id="fv" ${s.flip_v ? "checked" : ""}><span></span></span></label>
      </div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn ghost" data-close>${t("Cancel")}</button>
        <button class="btn primary">${t("Save")}</button></div>
    </form>`, { wide: true });
  const draw = () => {
    $$("[data-mode]", m).forEach((b) => b.setAttribute("aria-pressed", b.dataset.mode === s.mode));
    $$("[data-rot]", m).forEach((b) => b.setAttribute("aria-pressed", +b.dataset.rot === +s.rotate));
    $("#url-field", m).style.display = s.mode === "url" ? "" : "none";
    $("#auto-note", m).innerHTML = s.mode === "auto" && c.settings.mode === "auto"
      ? (c.available ? `<div class="alert ok">${icon("check")}<span>${esc(t("Found: {name}", { name: t(c.label) }))}</span></div>`
        : `<div class="alert warn">${icon("info")}<span>${c.reason}</span></div>`) : "";
  };
  $$("[data-mode]", m).forEach((b) => b.onclick = () => { s.mode = b.dataset.mode; draw(); if (s.mode === "url") $("#cam-url", m).focus(); });
  $$("[data-rot]", m).forEach((b) => b.onclick = () => { s.rotate = +b.dataset.rot; draw(); });
  $("[data-close]", m).onclick = closeModal;
  $("#cam-test", m).onclick = async () => {
    const out = $("#test-out", m);
    out.innerHTML = `<div class="row" style="margin-top:.5rem"><span class="spinner"></span><span class="muted">${t("Getting a picture…")}</span></div>`;
    const r = await act(() => api("/api/camera/test", { method: "POST", body: { url: $("#cam-url", m).value, printer_id: pid } }));
    out.innerHTML = r ? `<div class="alert ${r.ok ? "ok" : "warn"}" style="margin-top:.5rem">${icon(r.ok ? "check" : "alert")}<span>${esc(r.message)}</span></div>` : "";
  };
  $("#camf", m).onsubmit = async (e) => {
    e.preventDefault();
    const body = { mode: s.mode, rotate: s.rotate, flip_h: $("#fh", m).checked, flip_v: $("#fv", m).checked };
    if (s.mode === "url") body.url = $("#cam-url", m).value.trim();
    const r = await act(() => api(`/api/camera/${pid}`, { method: "PUT", body }), t("Camera saved"));
    if (!r) return;
    cams.info.set(pid, r);
    closeModal();
    listeners.forEach((fn) => fn());
    notify();
    onSaved?.(r);
  };
  draw();
}
