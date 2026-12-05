// "Next up" from the print queue on shared screens: a dashboard section, a line on each printer card
// and a section in the printer drawer. Data: GET /api/queue/upcoming (see docs/queue-api.md).
import "./lang/da/queue.js";
import { t } from "./i18n.js";
import { act, api, deferWhileTouching, esc, fmtDur, icon } from "./ui.js";
import { notify, onMessage, store, subscribe } from "./store.js";
import { registerDashboardSection, registerPrinterCardNote, registerPrinterSection } from "./extensions.js";
import { fmtAt, swatches, thumb } from "./queue-common.js";

const cache = { data: null, at: 0, loading: null, key: "", listeners: new Set(), used: false };
const STALE_MS = 15000;

const keyOf = (d) => JSON.stringify([d.auto, d.counts, Object.entries(d.printers).map(([id, p]) =>
  [id, p.auto, p.reason, p.next && [p.next.item_id, Math.round(p.next.start / 60)]]),
  d.starts.map((s) => [s.item_id, s.printer_id, Math.round(s.start / 60)])]);

function refresh() {
  if (cache.loading) return cache.loading;
  cache.loading = api("/api/queue/upcoming").then((d) => {
    cache.data = d; cache.at = Date.now();
    const key = keyOf(d);
    if (key !== cache.key) {
      cache.key = key;
      cache.listeners.forEach((fn) => fn());
      notify();  // printer cards and the drawer redraw from the store
    }
  }).catch(() => {}).finally(() => { cache.loading = null; });
  return cache.loading;
}

/** Cached data; starts a refresh in the background when it is old. */
function data() {
  cache.used = true;
  if (Date.now() - cache.at > STALE_MS) refresh();
  return cache.data;
}

let qt = null;
onMessage("queue.update", () => { if (!cache.used) return; clearTimeout(qt); qt = setTimeout(refresh, 300); });
// printers finishing, plates being cleared: the plan moves. At most every few seconds.
let pt = null;
subscribe(() => {
  if (!cache.used || pt || !(cache.listeners.size || document.querySelector("#drawer.open"))) return;
  pt = setTimeout(() => { pt = null; if (Date.now() - cache.at > 8000) refresh(); }, 8000);
});

/** "starter nu", "when the plate is cleared", "kl. 14:30" … for a planned start on printer p. */
function when(start, p) {
  const soon = start <= Date.now() / 1000 + 120;
  if (p && (p.needs === "clear_plate" || p.needs === "failed") && soon) return t("when the plate is cleared");
  if (soon) return t("starting soon");
  return fmtAt(start);
}

// ---------------------------------------------------------------- printer card line
registerPrinterCardNote({
  id: "queue", order: 10, module: "queue",
  render(p) {
    const n = data()?.printers?.[p.id]?.next;
    if (!n) return "";
    return `<div class="q-cardnext" title="${esc(t("Next print from the queue"))}">${icon("layers")}<span>${t("Next")}: <b>${esc(n.name)}</b> · ${esc(when(n.start, p))}</span></div>`;
  },
});

// ---------------------------------------------------------------- printer drawer
const REASON = {
  "Offline": t("The printer is offline, so it won't get prints from the queue right now."),
  "Printer error": t("The printer has an error. Once it's fixed, it takes prints from the queue again."),
  "Paused": t("The printer is paused. When the print is done and the plate is cleared, it takes the next one from the queue."),
  "Auto start turned off": t("Auto start is off, so the queue won't start prints here by itself."),
  "Nothing in the queue fits the printer": t("Nothing in the queue fits this printer (model, filament or placement)."),
};
registerPrinterSection({
  id: "queue", order: 20, module: "queue",
  render(p) {
    const d = data();
    if (!d) return "";
    const info = d.printers[p.id] || { next: null, reason: null, auto: true };
    const n = info.next;
    const body = n
      ? `<div class="q-next-row">${thumb(n.thumbnail_url, "q-thumb sm")}<div class="txt"><strong>${esc(n.name)}</strong>
          <span>${esc(when(n.start, p))}${n.end > n.start ? ` · ${fmtDur(n.end - n.start)}` : ""}${n.filament_type ? ` · ${swatches(n.colors)}${esc(n.filament_type)}` : ""}</span></div></div>`
      : `<p class="muted" style="margin:0 0 .7rem">${esc(info.reason ? REASON[info.reason] || t(info.reason) : d.counts.items ? t("Nothing planned on this printer right now.") : t("The queue is empty. Add prints to the queue and they start here by themselves."))}</p>`;
    return `<div class="dsec"><h3>${t("Next from the queue")}</h3>${body}
      <label class="toggle-row q-autorow"><span class="txt"><strong>${t("Start automatically from the queue")}</strong>
        <span>${d.auto ? t("When the plate is clear, the next print starts by itself.") : t("Auto start is off for the whole queue.")}</span></span>
        <span class="switch"><input type="checkbox" data-qauto="${p.id}" ${info.auto ? "checked" : ""}><span></span></span></label>
      <div class="btn-row"><a class="btn sm" href="#/queue">${icon("layers")}${t("See the queue")}</a><a class="btn sm ghost" href="#/plan">${icon("clock")}${t("See the plan")}</a></div></div>`;
  },
  bind(el, p) {
    const box = el.querySelector(`[data-qauto="${p.id}"]`);
    if (box) box.onchange = async () => {
      await act(() => api(`/api/queue/printers/${p.id}`, { method: "PUT", body: { auto: box.checked } }),
        box.checked ? t("{name} now takes prints from the queue", { name: p.name }) : t("{name} no longer starts by itself", { name: p.name }));
      refresh();
    };
  },
});

// ---------------------------------------------------------------- dashboard section
registerDashboardSection({
  id: "queue", order: 20, module: "queue",
  render(el) {
    const draw = () => {
      const d = cache.data;
      if (!el.isConnected || !d) return;
      if (!store.printers.size) { el.innerHTML = ""; return; }
      const c = d.counts;
      const head = `<div class="section-head"><h2>${icon("layers")} ${t("Next in the queue")}</h2>
        ${c.copies_left ? `<span class="meta">${c.copies_left === 1 ? t("1 print left") : t("{n} prints left", { n: c.copies_left })}</span>` : ""}
        <span class="spacer"></span><a class="btn sm ghost" href="#/queue">${t("Open the queue")}${icon("chevron")}</a></div>`;
      if (!c.items) {
        el.innerHTML = `${head}<div class="panel todo"><div class="todo-item"><span class="ti">${icon("layers")}</span>
          <div class="txt"><strong>${t("The queue is empty")}</strong><span>${t("Add prints to the queue and they start by themselves when a printer is free.")}</span></div>
          <a class="btn" href="#/library">${icon("plus")}${t("Add to queue")}</a></div></div>`;
        return;
      }
      const rows = [];
      if (!d.auto) rows.push(`<div class="todo-item st-paused"><span class="ti">${icon("pause")}</span>
        <div class="txt"><strong>${t("Auto start is off")}</strong><span>${t("The queue waits until you start prints yourself.")}</span></div>
        <button class="btn primary" data-qon>${icon("play")}${t("Turn on")}</button></div>`);
      if (d.mode === "rounds" && d.next_round) rows.push(`<div class="todo-item"><span class="ti">${icon("hand")}</span>
        <div class="txt"><strong>${t("Next plate change {when}", { when: fmtAt(d.next_round) })}</strong><span>${t("Following your plan for the day")}</span></div>
        <a class="btn" href="#/plan">${t("See the plan")}</a></div>`);
      // one row per printer: its next job (the rest of the plan is on the plan page)
      const next = Object.values(d.printers).map((x) => x.next).filter(Boolean).sort((a, b) => a.start - b.start);
      for (const s of next.slice(0, 5)) {
        const p = store.printers.get(s.printer_id);
        s.printer = p ? p.name : s.printer || "";
        rows.push(`<div class="todo-item q-dashstart">${thumb(s.thumbnail_url, "q-thumb sm")}
          <div class="txt" data-qopen="${s.printer_id}"><strong>${esc(s.name)}</strong>
          <span>${esc(s.printer)} · ${esc(when(s.start, p))}${s.end > s.start ? ` · ${fmtDur(s.end - s.start)}` : ""}</span></div>
          ${s.colors.length ? swatches(s.colors) : ""}</div>`);
      }
      if (d.auto && !next.length) rows.push(`<div class="todo-item st-paused"><span class="ti">${icon("info")}</span>
        <div class="txt"><strong>${c.items === c.held ? t("Everything in the queue is on hold") : t("Nothing in the queue can start right now")}</strong>
        <span>${c.items === c.held ? t("Release a print in the queue so it can start.") : t("Check the queue to see why prints are waiting.")}</span></div>
        <a class="btn" href="#/queue">${t("See the queue")}</a></div>`);
      el.innerHTML = `${head}<div class="panel todo">${rows.join("")}</div>`;
      el.querySelector("[data-qon]")?.addEventListener("click", async () => {
        await act(() => api("/api/queue/settings", { method: "PUT", body: { auto: true } }), t("The queue now starts prints by itself"));
        refresh();
      });
      el.querySelectorAll("[data-qopen]").forEach((x) => x.onclick = () => import("./printer-ui.js").then((m) => m.openPrinter(+x.dataset.qopen)));
    };
    const fn = deferWhileTouching(draw);
    cache.listeners.add(fn);
    cache.used = true;
    refresh().then(fn);
    const timer = setInterval(() => { refresh(); fn(); }, 60000);  // keep "kl. 14:30" style times honest
    return () => { cache.listeners.delete(fn); clearInterval(timer); };
  },
});
