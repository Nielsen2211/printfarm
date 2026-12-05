// Places where feature modules can add their own content to shared screens, without editing them.
//
//   import { registerDashboardSection, registerPrinterSection } from "../extensions.js";
//
//   registerDashboardSection({
//     id: "filament", order: 10, module: "filament",   // module: only when that module is on
//     render(el) { ... return cleanup; },               // drawn once when the dashboard opens; keep it fresh yourself
//   });
//
//   registerPrinterSection({
//     id: "filament", order: 10, module: "filament",
//     render(printer) { return "<div class='dsec'>…</div>"; },  // HTML, called on every redraw of the printer drawer: keep it fast and synchronous
//     bind(el, printer) { ... },                                 // optional: wire up buttons after the HTML is in place
//     top: true,                                                 // optional: near the top (right after "needs you"), e.g. the camera
//   });
import { moduleOn } from "./store.js";

const dash = [], printer = [];
const on = (s) => !s.module || moduleOn(s.module);
const add = (list, s) => { list.push({ order: 100, ...s }); list.sort((a, b) => a.order - b.order); };

export const registerDashboardSection = (s) => add(dash, s);
export const registerPrinterSection = (s) => add(printer, s);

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

export const printerSectionsHtml = (p, top = false) => printer.filter((s) => on(s) && !!s.top === top).map((s) => {
  try { return s.render(p) || ""; } catch (e) { console.error(e); return ""; }
}).join("");

export function bindPrinterSections(el, p) {
  printer.filter(on).forEach((s) => { try { s.bind?.(el, p); } catch (e) { console.error(e); } });
}
