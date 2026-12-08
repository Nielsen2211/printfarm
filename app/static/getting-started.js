// "Get started" checklist on the dashboard: add your printer, add your filament, send your first print, open
// Spoolmill on your phone. Ticks itself as you go (the server checks), and hides when everything is done or when
// the owner hides it. Also shown under the "add your first printer" screen on an empty dashboard.
import "./lang/da/getting-started.js";
import { $, api, esc, icon } from "./ui.js";
import { t } from "./i18n.js";
import { moduleOn, onMessage, store, subscribe } from "./store.js";
import { registerDashboardSection } from "./extensions.js";
import { qrSvg } from "./qr.js";
import { printerNetNote } from "./printernet.js";

// Optional extras under the list: not counted, never in the way. Tick themselves when set up.
const OPTIONAL = {
  remote: {
    icon: "globe", title: () => t("Use Spoolmill away from home"),
    text: () => t("Through Tailscale or a Cloudflare link. A few minutes, whenever you like."),
    href: "#/access",
  },
  notify: {
    icon: "bell", title: () => t("Messages on your phone"),
    text: () => t("Know when a print is done or fails, without opening Spoolmill."),
    href: "#/notify",
  },
};

const STEP = {
  printer: {
    icon: "printer", title: () => t("Add your printer"),
    text: () => t("Spoolmill finds it on your network. You type at most one code."),
    action: () => `<a class="btn sm" href="#/printers/new">${icon("plus")}${t("Add printer")}</a>`,
  },
  filament: {
    icon: "spool", title: () => t("Add your filament"),
    text: () => t("Tell Spoolmill which spools you have, so it can warn you before one runs out."),
    action: () => `<a class="btn sm" href="#/filament">${icon("plus")}${t("Add filament")}</a>`,
  },
  print: {
    icon: "play", title: () => t("Send your first print"),
    text: () => moduleOn("queue")
      ? t("Upload a sliced file (.gcode or .3mf) to the library and start it on a printer.")
      : t("Open a printer and choose Start print with a sliced file (.gcode or .3mf)."),
    action: () => moduleOn("queue") ? `<a class="btn sm" href="#/library">${icon("upload")}${t("Upload a file")}</a>`
      : `<a class="btn sm" href="#/printers">${icon("printer")}${t("Open a printer")}</a>`,
  },
  phone: {
    icon: "phone", title: () => t("Open Spoolmill on your phone"),
    text: (st) => st.local_url
      ? t("Scan the code, or type {url} on any device on your Wi-Fi.", { url: `<b>${esc(st.local_url.replace(/^https?:\/\//, ""))}</b>` })
      : t("Scan the code with your phone's camera while it is on the same Wi-Fi."),
    action: () => `<button class="btn sm" data-qr>${icon("qr")}${t("Show code")}</button>
      <button class="btn ghost sm" data-done="phone">${t("I did it")}</button>`,
  },
};

/** Draw the checklist into el. Returns a cleanup function. `always`: show it even when the dashboard has no printers. */
export function mountGettingStarted(el) {
  let alive = true, st = null, qrOpen = false, home = null;
  const draw = () => {
    if (!alive) return;
    if (!st || st.hidden || st.complete || store.settings["setup.done"] === false) { el.innerHTML = ""; return; }
    const left = st.steps.filter((s) => !s.done).length;
    const done = st.steps.length - left;
    const next = st.steps.find((s) => !s.done)?.id;   // the one to do now gets the big button
    el.innerHTML = `<section class="card gs" aria-label="${t("Get started")}">
      <div class="gs-head"><div><h2>${t("Get started")}</h2>
        <p class="muted">${t("{done} of {n} done. A few minutes and you are printing.", { done, n: st.steps.length })}</p></div>
        <div class="gs-bar" aria-hidden="true"><i style="width:${Math.round(100 * done / st.steps.length)}%"></i></div>
        <button class="btn ghost sm icon-only" id="gs-hide" title="${t("Hide this list")}" aria-label="${t("Hide this list")}">${icon("x")}</button></div>
      <ol class="gs-steps">${st.steps.map((s) => {
        const d = STEP[s.id];
        const extra = s.id === "printer" && st.demo ? `<span class="tag">${t("Using demo printers")}</span>` : "";
        return `<li class="${s.done ? "done" : s.id === next ? "now" : ""}" data-step="${s.id}">
          <span class="gs-tick">${s.done ? icon("check") : icon(d.icon)}</span>
          <div class="txt"><strong>${d.title()} ${extra}</strong>${s.done ? "" : `<span>${d.text(st)}</span>`}</div>
          ${s.done ? "" : `<div class="btn-row">${d.action(st)}</div>`}
        </li>`;
      }).join("")}</ol>
      ${st.optional?.length ? `<div class="gs-opt"><h3>${t("Optional")}</h3><div class="gs-opt-grid">${st.optional.map((o) => {
        const d = OPTIONAL[o.id];
        return d ? `<a class="gs-opt-card${o.done ? " done" : ""}" href="${d.href}">
          <span class="gs-tick">${o.done ? icon("check") : icon(d.icon)}</span>
          <span class="txt"><strong>${d.title()}</strong><span>${o.done ? t("This is set up.") : d.text()}</span></span>
          ${o.done ? "" : `<span class="gs-go">${icon("chevron")}</span>`}</a>` : "";
      }).join("")}</div></div>` : ""}
      ${printerNetNote(st.printer_network)}
      ${qrOpen && home ? `<div class="away-ready gs-qr"><div class="qr-box">${qrSvg(home, { label: home })}</div><div>
        <strong>${t("At home, on your Wi-Fi")}</strong>
        <p class="muted" style="margin:.3rem 0 .5rem">${t("Point your phone's camera at the code and tap the link.")}</p>
        <div class="url-row"><code>${esc(home)}</code></div>
        ${st.local_url ? `<p class="hint" style="margin-top:.5rem">${t("Easy to remember: {url}", { url: `<b>${esc(st.local_url)}</b>` })}</p>` : ""}
        <p class="hint">${t("Want it as an app with an icon? See Settings → Access.")}</p></div></div>` : ""}
    </section>`;
    $("#gs-hide", el).onclick = async () => { st = await api("/api/gettingstarted/hidden", { method: "PUT", body: { done: true } }); draw(); };
    el.querySelectorAll("[data-done]").forEach((b) => b.onclick = async () => {
      st = await api(`/api/gettingstarted/steps/${b.dataset.done}`, { method: "PUT", body: { done: true } });
      qrOpen = false; draw();
    });
    const q = el.querySelector("[data-qr]");
    if (q) q.onclick = async () => {
      if (!home) {
        const r = await api("/api/auth/remote").catch(() => null);
        home = r?.lan?.[0] || st.local_url || location.origin;
      }
      qrOpen = !qrOpen; draw();
    };
  };
  const load = async () => {
    const r = await api("/api/gettingstarted").catch(() => null);
    if (!alive || !r) return;
    const before = JSON.stringify(st);
    st = r;
    if (JSON.stringify(st) !== before) draw();
  };
  // Re-check when something that can tick a step happens (printer added, print finished, spool added).
  let timer = null;
  const soon = () => { clearTimeout(timer); timer = setTimeout(load, 800); };
  const offs = [subscribe(() => { if (st && !st.complete && !st.hidden) soon(); }),
    onMessage("filament.update", soon)];
  load();
  return () => { alive = false; clearTimeout(timer); offs.forEach((f) => f?.()); };
}

registerDashboardSection({ id: "gettingstarted", owner: true, order: 0, render: (el) => mountGettingStarted(el) });
