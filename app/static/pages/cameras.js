// Cameras: a page with every printer camera, a strip on the dashboard and live view in the printer window.
import "../lang/da/camera.js";
import { registerPage } from "../router.js";
import { $, $$, act, api, deferWhileTouching, emptyState, esc, icon, pageHead } from "../ui.js";
import { t } from "../i18n.js";
import { moduleOn, printersList, store, subscribe } from "../store.js";
import { registerDashboardSection, registerPrinterSection } from "../extensions.js";
import { statusBadge, openPrinter, shown } from "../printer-ui.js";
import { CamView, camOf, cams, loadCams, onCams, openCamFull, openCamSettings } from "../camera.js";

const MODE_KEY = "pf.cam.mode";
const byName = (a, b) => a.name.localeCompare(b.name, "da", { numeric: true });
const busy = (p) => ["printing", "paused", "preparing"].includes(p.state.status);

/** Name, status and progress under a camera picture. */
function caption(p) {
  const st = p.state;
  const bar = busy(p) && st.progress != null;
  return `<div class="cam-cap st-${shown(p)}"><div class="row" style="gap:.5rem;justify-content:space-between">
      <strong class="nm">${esc(p.name)}</strong>${statusBadge(p)}</div>
    <div class="faint sub">${st.job_name && !["ready", "idle", "offline"].includes(shown(p)) ? `${esc(st.job_name)}${busy(p) && st.progress != null ? ` · ${Math.round(st.progress)}%` : ""}` : esc([p.model, p.group].filter(Boolean).join(" · ")) || "&nbsp;"}</div>
    ${bar ? `<div class="bar"><i style="width:${st.progress}%"></i></div>` : ""}</div>`;
}

// ---------------------------------------------------------------- page
function page(main) {
  const views = new Map();  // pid -> CamView, kept across redraws so streams are not restarted
  let layout = "";

  const mode = () => localStorage.getItem(MODE_KEY) || "auto";
  const liveFor = (n) => mode() === "live" || (mode() === "auto" && n <= 4);

  const draw = () => {
    if (!cams.loaded) { main.innerHTML = `<div class="empty"><span class="spinner"></span></div>`; return; }
    const list = printersList().sort(byName);
    const withCam = list.filter((p) => camOf(p.id)?.available);
    const without = list.filter((p) => !camOf(p.id)?.available);
    const live = liveFor(withCam.length);
    const key = `${withCam.map((p) => p.id).join(",")}|${without.map((p) => p.id).join(",")}|${live}`;
    if (key !== layout) {
      layout = key;
      views.forEach((v) => v.destroy());
      views.clear();
      main.innerHTML = pageHead(t("Cameras"),
        withCam.length ? (withCam.length === 1 ? t("1 camera") : t("{n} cameras", { n: withCam.length })) + (live ? ` · ${t("live")}` : ` · ${t("new picture every 2 seconds")}`) : "",
        withCam.length ? `<div class="segmented" role="group" aria-label="${t("View")}">
          ${[["auto", t("Auto")], ["live", t("Live")], ["stills", t("Pictures")]].map(([k, l]) => `<button data-mode="${k}" aria-pressed="${mode() === k}">${l}</button>`).join("")}</div>
          <label class="chip cam-dash-toggle"><input type="checkbox" id="on-dash" ${cams.dashboard ? "checked" : ""}> ${t("Show on the dashboard")}</label>` : "") +
        (withCam.length ? `<div class="cam-grid">${withCam.map((p) => `<article class="card cam-card" data-pid="${p.id}">
            <div class="cam-slot"></div><div class="cap-wrap"></div>
            <div class="cam-card-tools"><button class="btn sm ghost" data-set="${p.id}">${icon("settings")}${t("Set up")}</button>
              <button class="btn sm ghost" data-printer="${p.id}">${icon("printer")}${t("Printer")}</button></div></article>`).join("")}</div>`
          : `<div class="panel">${emptyState({ art: "camera", title: list.length ? t("No cameras found") : t("No printers yet"),
            text: list.length ? t("Bambu Lab, Elegoo and Creality printers have a built-in camera. Klipper and OctoPrint show the webcam you set up there. You can also type the address of another camera.")
              : t("Add a printer and we find its camera by ourselves."),
            actions: list.length ? `<button class="btn primary" data-set="${list[0].id}">${icon("camera")}${t("Set up camera")}</button>` : `<a class="btn primary" href="#/printers/new">${icon("plus")}${t("Add printer")}</a>` })}</div>`) +
        (without.length && withCam.length ? `<div class="section-head" style="margin-top:1.6rem"><h2>${t("Without camera")}</h2><span class="meta">${without.length}</span></div>
          <div class="panel todo">${without.map((p) => `<div class="todo-item"><span class="ti">${icon("camera")}</span>
            <div class="txt"><strong>${esc(p.name)}</strong><span>${camOf(p.id)?.reason || t("No camera found.")}</span></div>
            <button class="btn" data-set="${p.id}">${t("Set up")}</button></div>`).join("")}</div>` : "");
      withCam.forEach((p) => {
        const card = $(`[data-pid="${p.id}"]`, main);
        const v = new CamView(p.id, { live, interval: 2000, onOpen: () => openCamFull(p.id) });
        $(".cam-slot", card).append(v.el);
        v.start();
        views.set(p.id, v);
      });
      $$("[data-mode]", main).forEach((b) => b.onclick = () => { localStorage.setItem(MODE_KEY, b.dataset.mode); draw(); });
      const dash = $("#on-dash", main);
      if (dash) dash.onchange = async () => {
        const r = await act(() => api("/api/camera", { method: "PUT", body: { dashboard: dash.checked } }),
          dash.checked ? t("Cameras are shown on the dashboard") : t("Cameras are hidden on the dashboard"));
        if (r) cams.dashboard = r.dashboard;
      };
      $$("[data-set]", main).forEach((b) => b.onclick = () => openCamSettings(+b.dataset.set, () => { layout = ""; draw(); }));
      $$("[data-printer]", main).forEach((b) => b.onclick = () => openPrinter(+b.dataset.printer));
    }
    withCam.forEach((p) => {
      const w = $(`[data-pid="${p.id}"] .cap-wrap`, main);
      if (w) w.innerHTML = caption(p);
      views.get(p.id)?.apply();
    });
  };

  draw();
  const unsub = subscribe(deferWhileTouching(draw));
  const unCams = onCams(() => { layout = ""; draw(); });
  loadCams();
  return () => { unsub(); unCams(); views.forEach((v) => v.destroy()); };
}

registerPage({
  id: "cameras", title: "Kameraer", icon: "camera", order: 30, module: "camera",
  match: /^cameras$/,
  render: page,
});

// ---------------------------------------------------------------- dashboard strip
registerDashboardSection({
  id: "cameras", order: 25, module: "camera",
  render(el) {
    const views = new Map();
    let layout = "";
    const draw = () => {
      if (!el.isConnected) return;
      const list = printersList().filter((p) => camOf(p.id)?.available).sort(byName);
      // only printers that are doing something or need you: the dashboard stays calm
      const pick = list.filter((p) => busy(p) || p.needs).slice(0, 8);
      if (!cams.dashboard || !pick.length) {
        views.forEach((v) => v.destroy()); views.clear(); layout = ""; el.innerHTML = ""; return;
      }
      const live = pick.length <= 2;
      const key = pick.map((p) => p.id).join(",") + live;
      if (key !== layout) {
        layout = key;
        views.forEach((v) => v.destroy()); views.clear();
        el.innerHTML = `<div class="section-head"><h2>${icon("camera")} ${t("Cameras")}</h2><span class="meta">${pick.length}</span><span class="spacer"></span>
            <a class="btn sm ghost" href="#/cameras">${t("All cameras")}${icon("chevron")}</a></div>
          <div class="cam-strip ${pick.length === 1 ? "one" : ""}">${pick.map((p) => `<div class="cam-mini" data-pid="${p.id}"><div class="cam-slot"></div><div class="cap-wrap"></div></div>`).join("")}</div>`;
        pick.forEach((p) => {
          const v = new CamView(p.id, { live, interval: 4000, tools: false, onOpen: () => openCamFull(p.id) });
          $(`[data-pid="${p.id}"] .cam-slot`, el).append(v.el);
          v.start();
          views.set(p.id, v);
        });
      }
      pick.forEach((p) => {
        const w = $(`[data-pid="${p.id}"] .cap-wrap`, el);
        if (w) w.innerHTML = caption(p);
      });
    };
    const unsub = subscribe(deferWhileTouching(draw));
    const unCams = onCams(() => { layout = ""; draw(); });
    if (cams.loaded) draw(); else loadCams();
    return () => { unsub(); unCams(); views.forEach((v) => v.destroy()); };
  },
});

// ---------------------------------------------------------------- printer window
// The drawer is redrawn on every printer update. The camera view is one element that is moved
// into the fresh HTML each time, so the live stream keeps running instead of reconnecting.
let drawerView = null;

registerPrinterSection({
  id: "camera", order: 1, module: "camera", top: true,
  render(p) {
    if (!cams.loaded) { loadCams(); return ""; }
    if (!camOf(p.id)?.available) return "";
    return `<div class="dsec cam-sec"><div class="row" style="justify-content:space-between;margin-bottom:.6rem">
      <h3 style="margin:0">${t("Camera")}</h3><button class="btn sm ghost" data-camset="${p.id}">${icon("settings")}${t("Set up")}</button></div>
      <div data-cam-slot></div></div>`;
  },
  bind(el, p) {
    const slot = $("[data-cam-slot]", el);
    if (!slot) { drawerView?.destroy(); drawerView = null; }
    else {
      if (drawerView?.pid !== p.id) {
        drawerView?.destroy();
        drawerView = new CamView(p.id, { live: true, onOpen: () => openCamFull(p.id) });
      }
      slot.append(drawerView.el);
      drawerView.apply();
      drawerView.start();
    }
    $$("[data-camset]", el).forEach((b) => b.onclick = () => openCamSettings(p.id));
  },
});

// no camera: a quiet line further down that says why and how to set one up
registerPrinterSection({
  id: "camera-setup", order: 90, module: "camera",
  render(p) {
    const c = camOf(p.id);
    if (!c || c.available) return "";
    const off = c.settings.mode === "off";
    return `<div class="dsec"><h3>${t("Camera")}</h3><div class="row" style="justify-content:space-between;gap:.8rem;align-items:flex-start">
      <span class="muted cam-reason" style="font-size:.92rem">${off ? t("Turned off for this printer.") : c.reason}</span>
      <button class="btn sm" data-camset="${p.id}">${icon("camera")}${off ? t("Turn on") : t("Set up")}</button></div></div>`;
  },
});

// stop the stream when the printer window closes
const drawer = document.getElementById("drawer");
if (drawer) new MutationObserver(() => {
  if (!drawer.classList.contains("open") && drawerView) { drawerView.destroy(); drawerView = null; }
}).observe(drawer, { attributes: true, attributeFilter: ["class"] });

// the drawer only learns about cameras after the first load: redraw it then
onCams(() => { if (document.querySelector("#drawer.open")) import("../store.js").then((m) => m.notify()); });
if (moduleOn("camera")) loadCams();
