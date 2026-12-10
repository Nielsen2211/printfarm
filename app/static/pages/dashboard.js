import { registerPage, go } from "../router.js";
import { $, $$, api, act, deferWhileTouching, emptyState, esc, fmtClock, icon } from "../ui.js";
import { NEEDS, t, LOCALE } from "../i18n.js";
import { printersList, profile, store, subscribe } from "../store.js";
import { renderDashboardSections } from "../extensions.js";
import { mountGettingStarted } from "../getting-started.js";
import { bindPrinterActions, canClear, clearBtn, errorText, finishedBtns, printerCard, printerTile, shown } from "../printer-ui.js";
import { canRun, isOwner } from "../role.js";
import { printerThumb } from "../pictures.js";

const FILTERS = [
  ["all", "All", () => true],
  ["needs", "Waiting for you", (p) => !!p.needs],
  ["printing", "Printing", (p) => ["printing", "preparing"].includes(p.display_status) && !p.needs],
  ["ready", "Ready", (p) => ["ready", "idle"].includes(p.display_status)],
  ["offline", "Offline", (p) => p.display_status === "offline"],
];
const NEEDS_ORDER = { error: 0, failed: 1, paused: 2, ask_finished: 3, clear_plate: 4 };

let filter = "all";
const viewKey = "pf.view";
const view = () => localStorage.getItem(viewKey) || (printersList().length > 8 || profile() === "farm" ? "tiles" : "cards");

function greeting() {
  const h = new Date().getHours();
  return h < 5 ? t("Good night") : h < 10 ? t("Good morning") : h < 18 ? t("Good day") : t("Good evening");
}

function summary(list) {
  const printing = list.filter((p) => p.state.status === "printing").length;
  const waiting = list.filter((p) => p.needs).length;
  const parts = [];
  if (!printing && !waiting) return t("All printers are ready. Time to print something?");
  if (printing) parts.push(printing === 1 ? t("1 printer is busy") : t("{n} printers are busy", { n: printing }));
  if (waiting) parts.push(waiting === 1 ? t("1 is waiting for you") : t("{n} are waiting for you", { n: waiting }));
  else parts.push(t("nothing is waiting for you"));
  return parts.join(t(", and ")) + ".";
}

let sections = null;   // cleanup of the dashboard sections (or the getting-started list on the empty screen)
const swapSections = (fn) => { sections?.(); sections = fn(); };

function render(main) {
  const list = printersList();
  if (!list.length) {
    if (!isOwner()) { main.innerHTML = emptyState({ title: t("No printers yet"), text: t("The owner adds the printers.") }); return; }
    if ($(".gs-empty", main)) return;  // the empty screen is already up
    // First thing after the setup guide: a greeting and the "Get started" list, whose first step adds the printer.
    const name = store.settings.farm_name;
    main.innerHTML = `<div class="first-run"><section class="hero"><div>
        <h1>${esc(name ? `${greeting()} · ${name}` : greeting())}</h1>
        <p>${t("Add your first printer, and you are ready to print. Spoolmill finds most printers on your network by itself.")}</p></div>
        ${store.settings["dev.demo"] ? `<button class="btn lg" id="demo">${icon("sparkles")}${t("Try with demo printers")}</button>` : ""}</section></div>`;
    if ($("#demo")) $("#demo").onclick = async () => { await act(() => api("/api/demo", { method: "POST", body: { count: profile() === "farm" ? 18 : ["business", "inhouse"].includes(profile()) ? 6 : 2 } })); };
    const gs = document.createElement("div");
    gs.className = "gs-empty";
    $(".first-run", main).append(gs);
    swapSections(() => mountGettingStarted(gs));
    return;
  }
  if (!$("#dash", main)) {
    main.innerHTML = `<div id="dash">
      <section class="hero"><div><h1 id="greet"></h1><p id="summary"></p></div>
        <div class="clock"><b id="time"></b><span id="date"></span></div></section>
      <section id="stats"></section>
      <section id="todo"></section>
      <section id="extras"></section>
      <div class="section-head"><h2>${t("Your printers")}</h2><span class="spacer"></span>
        <div id="filters" class="btn-row"></div>
        <div class="segmented" role="group" aria-label="${t("View")}">
          <button data-view="cards" title="${t("Large cards")}">${icon("rows")}</button>
          <button data-view="tiles" title="${t("Compact")}">${icon("grid")}</button></div></div>
      <div id="groups" class="pgroups"></div></div>`;
    $$("[data-view]", main).forEach((b) => b.onclick = () => { localStorage.setItem(viewKey, b.dataset.view); draw(); });
    // feature modules (filament, queue, ...) add their own sections below "Waiting for you"
    swapSections(() => renderDashboardSections($("#extras", main)));
  }
  draw();
}

function tick() {
  const d = new Date();
  if (!$("#time")) return;
  $("#time").textContent = fmtClock(d);
  $("#date").textContent = d.toLocaleDateString(LOCALE, { weekday: "long", day: "numeric", month: "long" });
}

function draw() {
  const main = $("#main");
  const list = printersList();
  if (!list.length || !$("#dash", main)) return render(main);
  const farm = profile() !== "hobby" || list.length > 3;
  const name = store.settings.farm_name;
  $("#greet").textContent = name ? `${greeting()} · ${name}` : greeting();
  $("#summary").textContent = summary(list);
  tick();

  // stats (only worth it with more than a few printers)
  const next = list.filter((p) => p.state.status === "printing" && p.state.remaining_s != null).sort((a, b) => a.state.remaining_s - b.state.remaining_s)[0];
  const count = (k) => list.filter(FILTERS.find(([x]) => x === k)[2]).length;
  $("#stats").innerHTML = farm ? `<div class="stats">
    ${stat("printing", "printer", `${count("printing")}<small> / ${list.length}</small>`, t("printing right now"))}
    ${stat("ready", "check", count("ready"), t("ready for a new print"))}
    ${stat("clear_plate", "clock", next ? fmtClock(new Date(Date.now() + next.state.remaining_s * 1000)) : "–", next ? t("next done · {name}", { name: next.name }) : t("none running"))}
    ${stat("offline", "offline", count("offline"), t("offline"))}</div>` : "";
  $$("[data-stat]", $("#stats")).forEach((b) => b.onclick = () => { filter = b.dataset.stat; draw(); });

  // to-do list
  const todo = list.filter((p) => p.needs).sort((a, b) => NEEDS_ORDER[a.needs] - NEEDS_ORDER[b.needs]);
  $("#todo").innerHTML = todo.length ? `<div class="section-head"><h2>${icon("hand")} ${t("Waiting for you")}</h2>
      <span class="meta">${todo.length}</span><span class="spacer"></span>
      ${todo.filter(canClear).length > 1 ? `<button class="btn sm" id="clear-all">${icon("check")}${t("All plates are cleared")}</button>` : ""}</div>
    <div class="panel todo">${todo.slice(0, farm ? 12 : 6).map((p) => `<div class="todo-item st-${shown(p)}">
      ${p.picture?.url ? `<span class="todo-pic">${printerThumb(p, "sm")}<span class="ti">${icon(NEEDS[p.needs].icon)}</span></span>` : `<span class="ti">${icon(NEEDS[p.needs].icon)}</span>`}
      <div class="txt" data-open="${p.id}" tabindex="0"><strong>${esc(p.name)} · ${esc(NEEDS[p.needs].label)}</strong>
        <span>${esc(p.state.job_name ? `${p.state.job_name} · ` : "")}${esc(p.state.error && (p.needs === "error" || p.needs === "paused") ? errorText(p.state) : NEEDS[p.needs].help)}</span></div>
      ${canClear(p) ? clearBtn(p, "") : p.needs === "ask_finished" && canRun() ? `<div class="btn-row">${finishedBtns(p, "")}</div>` : p.needs === "paused" && canRun() ? `<button class="btn primary" data-resume="${p.id}">${icon("play")}${t("Resume")}</button>`
        : `<button class="btn" data-open="${p.id}">${t("See more")}</button>`}</div>`).join("")}
      ${todo.length > (farm ? 12 : 6) ? `<div class="todo-item"><button class="btn ghost" id="show-needs">${t("Show all {n}", { n: todo.length })}</button></div>` : ""}</div>` : "";
  if ($("#clear-all")) $("#clear-all").onclick = async () => {
    const ids = todo.filter(canClear).map((p) => p.id);
    await act(() => Promise.all(ids.map((id) => api(`/api/printers/${id}/clear-plate`, { method: "POST" }))), t("{n} printers are ready again", { n: ids.length }));
  };
  if ($("#show-needs")) $("#show-needs").onclick = () => { filter = "needs"; draw(); };

  // filters (only when there are enough printers to need them)
  $("#filters").innerHTML = list.length > 4 ? FILTERS.map(([k, label, f]) =>
    `<button class="chip" data-k="${k}" aria-pressed="${filter === k}">${t(label)}<span class="n">${list.filter(f).length}</span></button>`).join("") : "";
  $$("[data-k]", $("#filters")).forEach((c) => c.onclick = () => { filter = c.dataset.k; draw(); });

  const v = view();
  $$("[data-view]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.view === v));
  const f = (FILTERS.find(([k]) => k === filter) || FILTERS[0])[2];
  const shownList = list.filter(f);
  const groups = new Map();
  shownList.forEach((p) => {
    const g = p.group || "";
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(p);
  });
  const multi = groups.size > 1 || (groups.size === 1 && [...groups.keys()][0] !== "");
  const item = v === "tiles" ? printerTile : printerCard;
  const wrap = v === "tiles" ? "tiles" : "pcards";
  $("#groups").classList.toggle("multi", multi);
  $("#groups").innerHTML = shownList.length ? [...groups.entries()].sort(([a], [b]) => (a === "") - (b === "") || a.localeCompare(b, LOCALE)).map(([g, ps]) => {
    const n = ps.filter((p) => p.needs).length;
    return `<section class="pgroup">${multi ? `<div class="section-head"><h3>${icon("pin")} ${esc(g || t("No placement"))}</h3>
      <span class="meta">${ps.length} ${ps.length === 1 ? t("printer") : t("printers")}${n ? ` · ${n} ${t("waiting")}` : ""}</span></div>` : ""}
      <div class="${wrap}">${ps.sort(byName).map(item).join("")}</div></section>`;
  }).join("") : `<div class="panel">${emptyState({ art: "search", title: t("No printers here"), actions: `<button class="btn" id="reset">${t("Show all")}</button>` })}</div>`;
  if ($("#reset")) $("#reset").onclick = () => { filter = "all"; draw(); };
  bindPrinterActions($("#dash"));
}

const byName = (a, b) => a.name.localeCompare(b.name, LOCALE, { numeric: true });
const stat = (st, ic, value, label) => `<button class="card stat st-${st}" data-stat="${st === "clear_plate" ? "printing" : st}">
  <span class="si">${icon(ic)}</span><span><div class="v">${value}</div><div class="l">${esc(label)}</div></span></button>`;

registerPage({
  id: "dashboard", title: "Overview", icon: "home", order: 0, href: "",
  match: /^(?:dashboard)?$|^p\/(\d+)$/,
  render(main, [openId]) {
    render(main);
    const unsub = subscribe(deferWhileTouching(draw));
    const timer = setInterval(tick, 1000);
    if (openId) import("../printer-ui.js").then((m) => store.printers.has(+openId) && m.openPrinter(+openId));
    return () => { unsub(); clearInterval(timer); swapSections(() => null); };
  },
});

export { go };
