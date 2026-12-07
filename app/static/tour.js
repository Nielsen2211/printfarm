// Guided tour: a short walk through what Spoolmill can do, adapted to the profile (hobby/business/farm)
// and to the features that are switched on. It starts by itself once per browser after setup, can be
// skipped at any moment (button, Esc), and can be taken again from the "?" button or Settings.
//
// A feature adds its own stop with one call (in its own entry file):
//
//   import { registerTourStep } from "../tour.js";
//   registerTourStep({
//     id: "quotes", order: 62,                 // built-in: welcome 0, overview 10-30, pages 40-90, help 95, done 100
//     module: "business",                      // optional: only when that module is on
//     profiles: ["business", "farm"],          // optional: only for these profiles
//     target: '#nav a[href="#/quotes"]',       // optional CSS selector; no target = a card in the middle.
//                                              // A step whose target is not on the page is left out.
//     icon: "box",                             // optional icon in the card
//     title: () => t(...),                     // functions, so t() runs in the browser's language
//     text: (profile) => t(...),
//   });
import "./lang/da/tour.js";
import { $, esc, icon } from "./ui.js";
import { t } from "./i18n.js";
import { narrow, setMenu } from "./menu.js";
import { moduleOn, printersList, profile, store, subscribe } from "./store.js";

const KEY = "printfarm.tour";
const steps = [];

export function registerTourStep(step) {
  steps.push({ order: 50, ...step });
  steps.sort((a, b) => a.order - b.order);
}

export const tourSeen = () => { try { return !!localStorage.getItem(KEY); } catch { return true; } };
const markSeen = (how) => { try { localStorage.setItem(KEY, how); } catch { /* private mode */ } };

const visibleEl = (sel) => {
  if (!sel) return null;
  const el = [...document.querySelectorAll(sel)].find((e) => e.getClientRects().length && getComputedStyle(e).visibility !== "hidden");
  return el || null;
};

function activeSteps() {
  const prof = profile();
  setMenu(true);   // on a phone the menu items are only on the page while the menu is open
  try { return stepsNow(prof); } finally { setMenu(false); }
}

/** On a phone, open the menu for a stop on a menu item and close it for the others. */
const menuFor = (s) => { if (narrow()) setMenu(!!s.target && !!document.querySelector(s.target)?.closest(".sidebar")); };

function stepsNow(prof) {
  return steps.filter((s) => (!s.module || moduleOn(s.module))
    && (!s.profiles || s.profiles.includes(prof))
    && (!s.when || s.when(prof))
    && (!s.target || visibleEl(s.target)));
}

let state = null;   // { list, i, root, onKey, onResize }

/** Start the tour from the first step (goes to the overview first, where most stops are). */
export function startTour() {
  if (state) return;
  const begin = () => {
    state = { list: activeSteps(), i: 0 };
    if (!state.list.length) { state = null; return; }
    const root = document.createElement("div");
    root.className = "tour";
    root.innerHTML = `<div class="tour-hole"></div><div class="tour-card" role="dialog" aria-modal="true" aria-labelledby="tour-title"></div>`;
    document.body.append(root);
    state.root = root;
    state.onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); endTour("skipped"); }
      else if (e.key === "ArrowRight") move(1);
      else if (e.key === "ArrowLeft") move(-1);
    };
    state.onResize = () => place();
    document.addEventListener("keydown", state.onKey, true);
    window.addEventListener("resize", state.onResize);
    window.addEventListener("scroll", state.onResize, true);
    window.addEventListener("hashchange", onLeave);
    state.unsub = subscribe(() => requestAnimationFrame(place));   // live redraws move things around
    show();
  };
  const onDashboard = document.body.dataset.page === "dashboard";
  if (!onDashboard) { location.hash = "#/"; setTimeout(begin, 250); } else begin();
}

/** Start the tour once per browser, on the overview, when nothing else is in the way. */
export function maybeStartTour() {
  if (tourSeen() || state || !store.settings["setup.done"]) return;
  if (new URLSearchParams(location.search).has("notour")) return;
  setTimeout(() => {
    if (tourSeen() || state || document.body.dataset.page !== "dashboard" || !$("#modal").hidden) return;
    if (document.querySelector(".drawer.open")) return;
    startTour();
  }, 700);
}

function onLeave() { if (state) endTour("skipped"); }

export function endTour(how = "done") {
  if (!state) return;
  markSeen(how);
  document.removeEventListener("keydown", state.onKey, true);
  window.removeEventListener("resize", state.onResize);
  window.removeEventListener("scroll", state.onResize, true);
  window.removeEventListener("hashchange", onLeave);
  state.unsub();
  state.root.remove();
  state = null;
  setMenu(false);
}

function move(d) {
  if (!state) return;
  const n = state.i + d;
  if (n < 0) return;
  if (n >= state.list.length) { endTour("done"); return; }
  state.i = n;
  show();
}

function show() {
  const { list, i, root } = state;
  const s = list[i];
  const prof = profile();
  const first = i === 0, last = i === list.length - 1;
  const card = $(".tour-card", root);
  const actions = first
    ? `<button class="btn ghost" data-t="skip">${t("No thanks")}</button>
       <button class="btn primary" data-t="next">${t("Show me around")}${icon("chevron")}</button>`
    : `<button class="btn ghost sm tour-skip" data-t="skip">${t("Skip the tour")}</button>
       <button class="btn icon-only" data-t="back" title="${esc(t("Back"))}" aria-label="${esc(t("Back"))}">${icon("back")}</button>
       <button class="btn primary" data-t="next">${last ? t("Finish") : t("Next")}${last ? icon("check") : icon("chevron")}</button>`;
  card.innerHTML = `
    <button class="tour-x" data-t="skip" title="${esc(t("Skip the tour"))}" aria-label="${esc(t("Skip the tour"))}">${icon("x")}</button>
    ${s.icon ? `<span class="tour-icon">${icon(s.icon)}</span>` : ""}
    <h3 id="tour-title">${s.title(prof)}</h3>
    <p>${s.text(prof)}</p>
    ${first ? "" : `<div class="tour-dots" aria-label="${esc(t("Step {a} of {b}", { a: i + 1, b: list.length }))}">${list.map((_, k) =>
      `<i class="${k === i ? "on" : k < i ? "done" : ""}"></i>`).join("")}<span>${t("{a} of {b}", { a: i + 1, b: list.length })}</span></div>`}
    <div class="tour-actions${first ? " first" : ""}">${actions}</div>`;
  card.querySelectorAll("[data-t]").forEach((b) => b.onclick = () => {
    const a = b.dataset.t;
    if (a === "skip") endTour("skipped"); else move(a === "next" ? 1 : -1);
  });
  menuFor(s);
  const el = visibleEl(s.target);
  if (el) el.scrollIntoView({ block: "nearest", inline: "center" });
  root.classList.toggle("centered", !el);
  place();
  requestAnimationFrame(place);
  $('[data-t="next"]', card).focus({ preventScroll: true });
}

function place() {
  if (!state) return;
  const s = state.list[state.i];
  const hole = $(".tour-hole", state.root), card = $(".tour-card", state.root);
  const el = visibleEl(s.target);
  const vw = window.innerWidth, vh = window.innerHeight, gap = 14, pad = 6;
  if (!el) {
    hole.style.cssText = `left:${vw / 2}px;top:${vh / 2}px;width:0;height:0`;
    card.style.left = `${Math.max(12, (vw - card.offsetWidth) / 2)}px`;
    card.style.top = `${Math.max(12, (vh - card.offsetHeight) / 2)}px`;
    return;
  }
  const r = el.getBoundingClientRect();
  const box = { left: r.left - pad, top: r.top - pad, width: r.width + pad * 2, height: r.height + pad * 2 };
  hole.style.cssText = `left:${box.left}px;top:${box.top}px;width:${box.width}px;height:${box.height}px`;
  const cw = card.offsetWidth, ch = card.offsetHeight;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(v, hi));
  let left, top;
  if (box.left + box.width + gap + cw <= vw - 12) {            // right of the target (sidebar items)
    left = box.left + box.width + gap; top = clamp(box.top + box.height / 2 - ch / 2, 12, vh - ch - 12);
  } else if (box.top + box.height + gap + ch <= vh - 12) {     // below
    top = box.top + box.height + gap; left = clamp(box.left + box.width / 2 - cw / 2, 12, vw - cw - 12);
  } else if (box.top - gap - ch >= 12) {                       // above
    top = box.top - gap - ch; left = clamp(box.left + box.width / 2 - cw / 2, 12, vw - cw - 12);
  } else {                                                     // big target: inside, at the bottom
    top = vh - ch - 12; left = clamp((vw - cw) / 2, 12, vw - cw - 12);
  }
  card.style.left = `${left}px`;
  card.style.top = `${top}px`;
}

// ---- built-in stops -------------------------------------------------------------------------
const nav = (href) => `#nav a[href="#/${href}"]`;
const big = (p) => p === "business" || p === "farm" || p === "inhouse";

registerTourStep({
  id: "welcome", order: 0, icon: "sparkles",
  title: () => t("Welcome to Spoolmill"),
  text: (p) => p === "inhouse"
    ? t("Want a quick tour? In about a minute you'll see how colleagues send requests, how you approve and print them, and how usage is counted per department.")
    : p === "farm"
    ? t("Want a quick tour? In about a minute you'll see how Spoolmill keeps your whole farm running: the queue, the plan, filament and the business side.")
    : p === "business"
      ? t("Want a quick tour? In about a minute you'll see how Spoolmill runs your printers and helps with products, orders and stock.")
      : t("Want a quick tour? In about a minute you'll see what Spoolmill can do for your printers. You can skip it any time."),
});

registerTourStep({
  id: "overview", order: 10, target: nav(""), icon: "home",
  title: () => t("Overview"),
  text: (p) => big(p)
    ? t("Your home screen. Every printer live: what it prints, how far it is and when it's done. Printers are grouped by placement when you have more than one.")
    : t("Your home screen. See what each printer is doing, how far it is and when it's done."),
});

registerTourStep({
  id: "stats-tiles", order: 15, target: "#stats .stats", icon: "chart",
  title: () => t("Everything at a glance"),
  text: () => t("Printing, done, waiting and offline. Tap a number to show only those printers."),
});

registerTourStep({
  id: "todo", order: 20, target: "#todo .todo", icon: "hand",
  title: () => t("Waiting for you"),
  text: () => t("Printers that need you show up here: a plate to clear, a paused print or an error, with what to do about it."),
});

registerTourStep({
  id: "printer-card", order: 25, target: ".pcard, .tile", icon: "printer",
  title: () => t("Open a printer"),
  text: () => t("Tap a printer to see temperatures, the camera and the job. Pause, stop or start a print from here. When a print is done, press <b>Clear the plate</b> so the printer may start the next one."),
});

registerTourStep({
  id: "add-printer", order: 26, target: nav("printers"), icon: "plus",
  when: () => printersList().length === 0,
  title: () => t("Add your printers"),
  text: () => t("No printers yet. Spoolmill searches your network and finds most printers by itself: Bambu Lab, Prusa, Klipper, OctoPrint, Elegoo, Creality and Anycubic."),
});

registerTourStep({
  id: "printers", order: 30, target: nav("printers"), icon: "printer",
  when: () => printersList().length > 0,
  title: () => t("Printers"),
  text: (p) => big(p)
    ? t("Add more printers, rename them and give them a placement like \"Workshop\" or \"Shelf A\" so a big farm stays easy to find your way in.")
    : t("Add more printers and give them names you recognise, like \"Bambu in the living room\"."),
});

registerTourStep({
  id: "queue", order: 40, target: nav("queue"), module: "queue", icon: "layers",
  title: () => t("Print queue"),
  text: (p) => big(p)
    ? t("Line up as many jobs as you like. Spoolmill sends each one to the first free printer that fits, with the right model and filament, as soon as the plate is cleared.")
    : t("Line up your next prints. When you clear the plate, the next one starts by itself."),
});

registerTourStep({
  id: "library", order: 42, target: nav("library"), module: "queue", icon: "folder",
  title: () => t("Library"),
  text: () => t("All your print files in one place, with print time, filament and a picture. Search forgives typos, and tags and folders keep it tidy."),
});

registerTourStep({
  id: "plan", order: 44, target: nav("plan"), module: "queue", icon: "clock",
  title: () => t("Plan"),
  text: (p) => big(p)
    ? t("Tell Spoolmill when someone is there to change plates. It plans the jobs so long prints run at night and short ones finish while you're around.")
    : t("Tell Spoolmill your hours. It picks prints that finish while you are there, so no printer waits all night."),
});

registerTourStep({
  id: "cameras", order: 50, target: nav("cameras"), module: "camera", icon: "camera",
  title: () => t("Cameras"),
  text: () => t("Watch your printers live, also from your phone. Spot spaghetti before it eats a whole spool."),
});

registerTourStep({
  id: "maintenance", order: 82, target: nav("maintenance"), module: "maintenance", icon: "wrench",
  title: () => t("Maintenance"),
  text: () => t("Reminders to lubricate, clean and change parts after a number of print hours, so the printers stay reliable."),
});

registerTourStep({
  id: "filament", order: 60, target: nav("filament"), module: "filament", icon: "spool",
  title: () => t("Filament"),
  text: (p) => big(p)
    ? t("Your spool stock, what each print uses and what it costs. You get a warning before a colour runs out, with a shopping list.")
    : t("Keep track of your spools and see how much is left. Spoolmill warns you before a spool runs out."),
});

registerTourStep({
  id: "business", order: 65, target: nav("business"), module: "business", icon: "box",
  title: () => t("Business"),
  text: () => t("Products, production runs, stock and orders. Press <b>Produce what's missing</b> and the queue gets exactly the plates you need. Print labels and packing slips when you ship."),
});

registerTourStep({
  id: "history", order: 80, target: nav("history"), icon: "history",
  title: () => t("History and statistics"),
  text: (p) => big(p)
    ? t("Every print is saved. Statistics show your success rate, print hours, what failed and why, and what each print costs.")
    : t("Every print is saved, so you can see what went well and what failed."),
});

registerTourStep({
  id: "notify", order: 85, target: nav("notify"), icon: "bell",
  title: () => t("Notifications"),
  text: () => t("Get a message on your phone when a print is done or fails, with quiet hours at night. Straight in the Spoolmill app, or by e-mail, Telegram, Discord and more."),
});

registerTourStep({
  id: "settings", order: 90, target: nav("settings"), icon: "settings",
  title: () => t("Settings"),
  text: () => t("Switch features on or off, change between hobby and business, add a password and use Spoolmill away from home. Backups and updates are here too."),
});

registerTourStep({
  id: "help", order: 95, target: ".tour-help", icon: "info",
  title: () => t("Need help later?"),
  text: () => t("Press <b>?</b> to take this tour again whenever you like."),
});

registerTourStep({
  id: "done", order: 100, icon: "check",
  title: () => t("You're ready!"),
  text: (p) => printersList().length
    ? (big(p) ? t("Happy printing! Start by putting a few jobs in the queue.") : t("Happy printing! Open a printer to start your first print."))
    : t("Happy printing! Start by adding your first printer under <b>Printers</b>."),
});
