// Places where feature modules can add their own content to shared screens, without editing them.
//
//   import { registerDashboardSection, registerPrinterSection } from "../extensions.js";
//
//   registerDashboardSection({
//     id: "filament", order: 10, module: "filament",   // module: only when that module is on
//     owner: true,                                      // optional, on every kind below: only for owners (role.js)
//     render(el) { ... return cleanup; },               // drawn once when the dashboard opens; keep it fresh yourself
//   });
//
//   registerPrinterSection({
//     id: "filament", order: 10, module: "filament",
//     render(printer) { return "<div class='dsec'>…</div>"; },  // HTML, called on every redraw of the printer drawer: keep it fast and synchronous
//     bind(el, printer) { ... },                                 // optional: wire up buttons after the HTML is in place
//     top: true,                                                 // optional: near the top (right after "needs you"), e.g. the camera
//     slot: "facts" | "actions",                                 // optional: instead of a section of its own, a quiet line in the
//   });                                                          // "Printer" section at the bottom: "facts" returns "<dt>…</dt><dd>…</dd>",
//                                                                // "actions" returns one small button. Use these for things that are
//                                                                // fine as they are (firmware version, picture, "set up camera"), so the
//                                                                // printer window stays short; give a section of its own only when it needs you.
//
//   registerPrinterCardNote({
//     id: "queue", order: 10, module: "queue",
//     render(printer) { return "<div class='…'>…</div>" },  // one short line under the job on a printer card; "" for none
//   });                                                      // only the first non-empty note is shown
//
//   registerSettingsSection({
//     id: "inhouse", order: 10, module: "inhouse",
//     render(el) { ... },                                    // a card on the Settings page, right after "Features"
//   });
import { moduleOn } from "./store.js";
import { isOwner } from "./role.js";

const dash = [], printer = [], cardNotes = [], settingsCards = [];
const on = (s) => (!s.module || moduleOn(s.module)) && (!s.owner || isOwner());
const add = (list, s) => { list.push({ order: 100, ...s }); list.sort((a, b) => a.order - b.order); };

export const registerDashboardSection = (s) => add(dash, s);
export const registerPrinterSection = (s) => add(printer, s);
export const registerPrinterCardNote = (s) => add(cardNotes, s);
export const registerSettingsSection = (s) => add(settingsCards, s);

/** Draw every settings card of the modules that are on into el. */
export function renderSettingsSections(el) {
  el.innerHTML = "";
  settingsCards.filter(on).forEach((s) => {
    const box = document.createElement("div");
    box.dataset.section = s.id;
    box.style.display = "contents";
    el.append(box);
    try { s.render(box); } catch (e) { console.error(e); }
  });
}

/** Draw every dashboard section into el; returns a cleanup function. */
export function renderDashboardSections(el) {
  el.innerHTML = "";
  const cleanups = dash.filter(on).map((s) => {
    const box = document.createElement("div");
    box.dataset.section = s.id;
    el.append(box);
    try { return s.render(box); } catch (e) { console.error(e); return null; }
  });
  return () => cleanups.forEach((c) => typeof c === "function" && c());
}

export const printerSectionsHtml = (p, top = false, slot = undefined) => printer.filter((s) => on(s) && !!s.top === top && s.slot === slot).map((s) => {
  try { return s.render(p) || ""; } catch (e) { console.error(e); return ""; }
}).join("");

export function bindPrinterSections(el, p) {
  printer.filter(on).forEach((s) => { try { s.bind?.(el, p); } catch (e) { console.error(e); } });
}

/** The first non-empty card note for printer p (HTML), or "". */
export function printerCardNote(p) {
  for (const s of cardNotes.filter(on)) {
    try { const html = s.render(p); if (html) return html; } catch (e) { console.error(e); }
  }
  return "";
}
