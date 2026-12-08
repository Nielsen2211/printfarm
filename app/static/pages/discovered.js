// Dashboard banner: "we found printers on your network that you haven't added yet".
import { registerDashboardSection } from "../extensions.js";
import { api, esc, icon } from "../ui.js";
import { KIND_INFO, t } from "../i18n.js";

const KEY = "pf.dismissedPrinters";
const dismissed = () => new Set(JSON.parse(localStorage.getItem(KEY) || "[]"));
const id = (f) => f.serial || f.host;

registerDashboardSection({
  id: "discovered", owner: true, order: 0,
  render(el) {
    let alive = true;
    const draw = (list) => {
      if (!alive) return;
      const gone = dismissed();
      const items = list.filter((f) => !gone.has(id(f)));
      if (!items.length) { el.innerHTML = ""; return; }
      const names = items.slice(0, 3).map((f) => f.name && !/^3DP-/i.test(f.name) ? f.name : [KIND_INFO[f.kind]?.label, f.model].filter((x, i, a) => x && a.indexOf(x) === i).join(" "));
      el.innerHTML = `<div class="card discovered" style="margin-bottom:1.2rem">
        <span class="ti-lg">${icon("sparkles")}</span>
        <div style="flex:1 1 220px;min-width:0"><strong>${items.length === 1 ? t("We found a new printer on your network") : t("We found {n} new printers on your network", { n: items.length })}</strong>
          <div class="muted">${esc(names.join(", "))}${items.length > 3 ? " …" : ""}</div></div>
        <div class="btn-row"><button class="btn ghost sm" data-no>${t("Not now")}</button>
          <a class="btn primary" href="#/printers/new">${icon("plus")}${t("Add")}</a></div></div>`;
      el.querySelector("[data-no]").onclick = () => {
        localStorage.setItem(KEY, JSON.stringify([...dismissed(), ...items.map(id)]));
        el.innerHTML = "";
      };
    };
    api("/api/discovered").then(draw).catch(() => {});
    api("/api/discovered?refresh=1").then(draw).catch(() => {});
    return () => { alive = false; };
  },
});
