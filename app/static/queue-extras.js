// "Next up" from the print queue on shared screens: a dashboard section, a line on each printer card
// and a section in the printer drawer. Data: GET /api/queue/upcoming (see docs/queue-api.md).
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

/** "starter nu", "når pladen er tømt", "kl. 14:30" … for a planned start on printer p. */
function when(start, p) {
  const soon = start <= Date.now() / 1000 + 120;
  if (p && (p.needs === "clear_plate" || p.needs === "failed") && soon) return t("når pladen er tømt");
  if (soon) return t("starter om lidt");
  return fmtAt(start);
}

// ---------------------------------------------------------------- printer card line
registerPrinterCardNote({
  id: "queue", order: 10, module: "queue",
  render(p) {
    const n = data()?.printers?.[p.id]?.next;
    if (!n) return "";
    return `<div class="q-cardnext" title="${esc(t("Næste print fra køen"))}">${icon("layers")}<span>${t("Næste")}: <b>${esc(n.name)}</b> · ${esc(when(n.start, p))}</span></div>`;
  },
});

// ---------------------------------------------------------------- printer drawer
const REASON = {
  "Offline": t("Printeren er offline, så den får ikke print fra køen lige nu."),
  "Fejl på printeren": t("Printeren har en fejl. Når den er løst, tager den igen print fra køen."),
  "På pause": t("Printeren er på pause. Når printet er færdigt og pladen tømt, tager den næste fra køen."),
  "Automatisk start slået fra": t("Automatisk start er slået fra, så køen starter ikke print her af sig selv."),
  "Intet i køen passer til printeren": t("Intet i køen passer til denne printer (model, filament eller placering)."),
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
      : `<p class="muted" style="margin:0 0 .7rem">${esc(info.reason ? REASON[info.reason] || t(info.reason) : d.counts.items ? t("Intet planlagt på denne printer lige nu.") : t("Køen er tom. Læg print i køen, så starter de selv her."))}</p>`;
    return `<div class="dsec"><h3>${t("Næste fra køen")}</h3>${body}
      <label class="toggle-row q-autorow"><span class="txt"><strong>${t("Start automatisk fra køen")}</strong>
        <span>${d.auto ? t("Når pladen er tom, starter næste print af sig selv.") : t("Automatisk start er slået fra for hele køen.")}</span></span>
        <span class="switch"><input type="checkbox" data-qauto="${p.id}" ${info.auto ? "checked" : ""}><span></span></span></label>
      <div class="btn-row"><a class="btn sm" href="#/queue">${icon("layers")}${t("Se køen")}</a><a class="btn sm ghost" href="#/plan">${icon("clock")}${t("Se planen")}</a></div></div>`;
  },
  bind(el, p) {
    const box = el.querySelector(`[data-qauto="${p.id}"]`);
    if (box) box.onchange = async () => {
      await act(() => api(`/api/queue/printers/${p.id}`, { method: "PUT", body: { auto: box.checked } }),
        box.checked ? t("{name} tager nu print fra køen", { name: p.name }) : t("{name} starter ikke længere selv", { name: p.name }));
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
      const head = `<div class="section-head"><h2>${icon("layers")} ${t("Næste i køen")}</h2>
        ${c.copies_left ? `<span class="meta">${c.copies_left === 1 ? t("1 print tilbage") : t("{n} print tilbage", { n: c.copies_left })}</span>` : ""}
        <span class="spacer"></span><a class="btn sm ghost" href="#/queue">${t("Åbn køen")}${icon("chevron")}</a></div>`;
      if (!c.items) {
        el.innerHTML = `${head}<div class="panel todo"><div class="todo-item"><span class="ti">${icon("layers")}</span>
          <div class="txt"><strong>${t("Køen er tom")}</strong><span>${t("Læg print i køen, så starter de selv, når en printer bliver ledig.")}</span></div>
          <a class="btn" href="#/library">${icon("plus")}${t("Læg i kø")}</a></div></div>`;
        return;
      }
      const rows = [];
      if (!d.auto) rows.push(`<div class="todo-item st-paused"><span class="ti">${icon("pause")}</span>
        <div class="txt"><strong>${t("Automatisk start er slået fra")}</strong><span>${t("Køen venter, til du starter print selv.")}</span></div>
        <button class="btn primary" data-qon>${icon("play")}${t("Slå til")}</button></div>`);
      if (d.mode === "rounds" && d.next_round) rows.push(`<div class="todo-item"><span class="ti">${icon("hand")}</span>
        <div class="txt"><strong>${t("Næste pladeskift {when}", { when: fmtAt(d.next_round) })}</strong><span>${t("Efter din plan for dagen")}</span></div>
        <a class="btn" href="#/plan">${t("Se planen")}</a></div>`);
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
        <div class="txt"><strong>${c.items === c.held ? t("Alt i køen er sat på pause") : t("Intet i køen kan starte lige nu")}</strong>
        <span>${c.items === c.held ? t("Fortsæt et print i køen, så kan det starte.") : t("Se i køen hvorfor printene venter.")}</span></div>
        <a class="btn" href="#/queue">${t("Se køen")}</a></div>`);
      el.innerHTML = `${head}<div class="panel todo">${rows.join("")}</div>`;
      el.querySelector("[data-qon]")?.addEventListener("click", async () => {
        await act(() => api("/api/queue/settings", { method: "PUT", body: { auto: true } }), t("Køen starter nu print af sig selv"));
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
