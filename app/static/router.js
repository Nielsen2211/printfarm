// Page registry. A feature adds a page with one call, usually in its own file under pages/:
//
//   registerPage({
//     id: "queue", title: "Print queue", icon: "layers", order: 20,
//     match: /^queue(?:\/(\d+))?$/,     // against the hash without "#/"
//     module: "queue",                   // optional: hidden unless that module is switched on
//     nav: true,                         // show in the sidebar (order < 80: everyday pages at the top;
//                                        // order >= 80: the second group under a line, e.g. History, Settings.
//                                        // Rarely used pages, like Firmware or Backup & update, set nav: false and
//                                        // are reached from Settings or the update icon.)
//     when: () => true,                  // optional: in the sidebar only while this returns true
//     owner: true,                       // optional: only for owners, hidden from people with another role
//                                        // (operator, view only; see role.js and app/auth/roles.py)
//     render(main, params) { ... },      // draw into <main>; return an optional cleanup function
//   });
//
// and adds `import "./pages/queue.js";` to pages/index.js.
import { $, icon, esc } from "./ui.js";
import { moduleOn, store } from "./store.js";
import { t } from "./i18n.js";
import { closeModal } from "./modal.js";
import { isOwner } from "./role.js";
import { pageEnter } from "./motion.js";

const pages = [];
let cleanup = null, shownPage = null;

export function registerPage(page) {
  pages.push({ nav: true, order: 100, ...page });
  pages.sort((a, b) => a.order - b.order);
}

export const go = (path) => { location.hash = "#/" + path.replace(/^#?\/?/, ""); };
const visible = (p) => (!p.module || moduleOn(p.module)) && (!p.owner || isOwner());

// Pages from this order on are used less often (history, statistics, settings, ...): they sit in a second group.
const LESS_USED = 80;

export function renderNav() {
  const cp = current()?.page;
  const cur = cp?.navAs || cp?.id;        // a page without its own menu entry lights up the one it belongs to
  const farmName = store.settings.farm_name;
  const shown = pages.filter((p) => p.nav && visible(p) && (!p.when || p.when()));
  const link = (p) => `<a href="#/${p.href ?? p.id}" class="${p.id === cur ? "active" : ""}">${icon(p.icon)}<span>${esc(t(p.title))}</span></a>`;
  const main = shown.filter((p) => p.order < LESS_USED), more = shown.filter((p) => p.order >= LESS_USED);
  $("#nav").innerHTML = main.map(link).join("") + (main.length && more.length ? `<hr class="nav-sep">` : "") + more.map(link).join("");
  const name = farmName || "Spoolmill";
  $("#brand-name").textContent = name;
  $("#brand-name").title = name;
}

function current() {
  const h = decodeURIComponent(location.hash.replace(/^#\/?/, ""));
  for (const page of pages) {
    const m = h.match(page.match);
    if (m && visible(page)) return { page, params: m.slice(1) };
  }
  return null;
}

export function render() {
  if (typeof cleanup === "function") cleanup();
  cleanup = null;
  // "#filament" works like "#/filament": pages check location.hash with the slash
  if (/^#[^/]/.test(location.hash)) history.replaceState(null, "", "#/" + location.hash.slice(1));
  const c = current() || { page: pages.find((p) => p.id === "dashboard"), params: [] };
  if (shownPage && shownPage !== c.page.id) closeModal();  // e.g. the back button while a dialog is open
  shownPage = c.page.id;
  document.body.dataset.page = c.page.id;
  document.body.classList.toggle("bare", !!c.page.bare);  // bare pages (setup wizard) hide the sidebar
  renderNav();
  const main = $("#main");
  main.innerHTML = "";
  cleanup = c.page.render(main, c.params) || null;
  pageEnter(main);
  main.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

window.addEventListener("hashchange", render);
