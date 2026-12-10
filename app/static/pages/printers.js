import { registerPage, go } from "../router.js";
import { $, $$, deferWhileTouching, emptyState, esc, icon, pageHead } from "../ui.js";
import { KIND_INFO, t } from "../i18n.js";
import { printersList, store, subscribe } from "../store.js";
import { addPrinterFlow, editPrinterForm, openPrinter, statusBadge } from "../printer-ui.js";
import { printerBrand, printerThumb } from "../pictures.js";

function list(main) {
  const draw = () => {
    const ps = printersList();
    main.innerHTML = pageHead(t("Printers"), ps.length ? t("{n} printers in total", { n: ps.length }) : "",
      (ps.length ? `<a class="btn" href="#/printers/labels">${icon("qr")}${t("QR codes")}</a>` : "") +
      `<a class="btn primary" href="#/printers/new">${icon("plus")}${t("Add printer")}</a>`) +
      `<div class="panel">${ps.length ? `<div class="table-wrap"><table><thead><tr><th>${t("Name")}</th><th class="hide-sm">${t("Placement")}</th><th class="hide-sm">${t("Type")}</th><th>${t("Status")}</th><th class="hide-sm"></th></tr></thead><tbody>
      ${ps.map((p) => `<tr class="link" data-id="${p.id}"><td><span class="pwith">${printerThumb(p, "sm")}<span><strong>${esc(p.name)}</strong>${p.model ? `<span class="pmodel">${printerBrand(p)}<span>${esc(p.model)}</span></span>` : ""}</span></span></td>
        <td class="hide-sm">${p.group ? esc(p.group) : `<span class="faint">–</span>`}</td>
        <td class="hide-sm">${esc(KIND_INFO[p.kind]?.label || p.kind)}</td><td>${statusBadge(p)}</td>
        <td class="hide-sm" style="text-align:right"><a class="btn sm ghost" href="#/printers/${p.id}" aria-label="${t("Edit")}">${icon("edit")}</a></td></tr>`).join("")}
      </tbody></table></div>` : emptyState({ title: t("No printers yet"), text: t("Add your first printer. We can find it automatically on the network."),
        actions: `<a class="btn primary" href="#/printers/new">${icon("plus")}${t("Add printer")}</a>` })}</div>`;
    $$("tr.link", main).forEach((r) => r.onclick = (e) => { if (!e.target.closest("a")) openPrinter(+r.dataset.id); });
  };
  draw();
  return subscribe(deferWhileTouching(draw));
}

function add(main) {
  main.innerHTML = pageHead(t("Add printer"), t("We're looking for printers on your network. Press Add and you're done.")) + `<div id="flow" style="max-width:880px"></div>`;
  addPrinterFlow($("#flow", main), { onDone: () => go("printers"), onCancel: () => go("printers") });
}

function edit(main, id) {
  const p = store.printers.get(+id);
  if (!p) { main.innerHTML = emptyState({ art: "search", title: t("Printer not found"), actions: `<a class="btn" href="#/printers">${t("Back")}</a>` }); return; }
  main.innerHTML = `<a class="btn ghost sm" href="#/printers" style="margin-bottom:.6rem">${icon("back")}${t("Printers")}</a>` +
    pageHead(p.name, esc(KIND_INFO[p.kind]?.label || p.kind)) + `<div id="form"></div>`;
  editPrinterForm($("#form", main), p, { onDone: () => go("printers") });
}

registerPage({
  id: "printers", title: "Printers", icon: "printer", order: 26,
  match: /^printers(?:\/(new|\d+))?$/,
  render(main, [sub]) {
    if (sub === "new") return add(main);
    if (sub) return edit(main, sub);
    return list(main);
  },
});

