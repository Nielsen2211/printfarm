import { registerPage, go } from "../router.js";
import { $, $$, act, api, confirmModal, esc, icon, pageHead } from "../ui.js";
import { bindLanguagePicker, languagePicker, t } from "../i18n.js";
import { bindThemePicker, themePicker } from "../theme.js";
import { AUDIENCES, audienceOf } from "../setup.js";
import { moduleOn, printersList, reloadSettings, store } from "../store.js";
import { auth } from "../auth.js";
import { startTour } from "../tour.js";
import { mountPrinterNetCard } from "../printernet.js";
import { mountWifiCard } from "../wifi.js";
import { renderSettingsSections } from "../extensions.js";
import { mountLogoField } from "../brand-settings.js";
import { currencySelect } from "../money.js";
import "../lang/da/settings.js";

registerPage({
  id: "settings", owner: true, title: "Settings", icon: "settings", order: 90,
  match: /^settings$/,
  render(main) {
    const s = store.settings;
    const demos = printersList().filter((p) => p.kind === "simulator").length;
    main.innerHTML = pageHead(t("Settings")) + `<div class="stack" style="max-width:820px">
      <section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Language")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("English is the main language. Phone notifications use the language you pick here.")}</p></div>
        ${languagePicker()}</div>
        <div class="row" style="flex-wrap:wrap;margin-top:1.1rem"><div style="flex:1;min-width:220px"><h2>${t("Appearance")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("Light or dark. The sun/moon button at the top switches too. Saved in this browser only.")}</p></div>
        ${themePicker()}</div>
        <div class="row" style="flex-wrap:wrap;margin-top:1.1rem"><div style="flex:1;min-width:220px"><h2><label for="currency">${t("Currency")}</label></h2>
        <p class="muted" style="margin:.3rem 0 0">${t("Every price in Spoolmill: spools, cost per print, statistics, orders and invoices.")}</p></div>
        <div class="field" style="min-width:240px">${currencySelect("currency", s.currency)}</div></div></section>
      <section class="card pad-lg form">
        <h2>${t("Which fits you best?")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("Decides which features are on to begin with. Changing it never deletes anything.")}</p>
        <div class="choices">${Object.entries(AUDIENCES).map(([k, a]) => `
          <button class="choice" data-p="${k}" aria-pressed="${audienceOf(s.profile) === k}"><span class="check">${icon("check")}</span>
          <span class="choice-icon">${icon(a.icon)}</span><strong>${a.label()}</strong><p>${a.text()}</p></button>`).join("")}</div>
        <div class="field"><label for="fname">${t("Name of workshop or business")}</label>
          <input id="fname" maxlength="40" value="${esc(s.farm_name || "")}" placeholder="Spoolmill"></div>
        <div id="logo-field"></div>
      </section>
      <section class="panel"><div style="padding:1.3rem 1.5rem .3rem"><h2>${t("Features")}</h2>
        <p class="muted" style="margin:.3rem 0 .6rem">${t("Turn on the parts you need. The rest is hidden.")}</p></div>
        <div class="toggle-list">${store.modules.map((m) => `<label class="toggle-row"><span class="ti">${icon(m.icon)}</span>
          <div><strong>${esc(t(m.name))}</strong>${m.ready ? "" : ` <span class="tag">${t("Coming soon")}</span>`}<p>${esc(t(m.description))}</p></div>
          <span class="switch"><input type="checkbox" data-m="${m.id}" ${m.enabled ? "checked" : ""}><span></span></span></label>`).join("")}</div></section>
      <div id="ext-settings" style="display:contents"></div>
      <div class="panel set-list">
      <section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Access and security")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${auth.enabled ? t("Password, devices and access from away.")
          : t("Anyone on your Wi-Fi can control your printers.")}</p></div>
        <a class="btn ${auth.enabled ? "" : "primary"}" href="#/access">${icon("shield")}${auth.enabled ? t("Open") : t("Protect Spoolmill")}</a></div></section>
      <div id="wifi-card" style="display:contents"></div>
      <div id="pn-card" style="display:contents"></div>
      <section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Backup & update")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("Backups and the Spoolmill version.")}</p></div>
        <a class="btn" href="#/system">${icon("shield")}${t("Open")}</a></div></section>
      ${moduleOn("firmware") ? `<section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Printer firmware")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("Firmware of every printer.")}</p></div>
        <a class="btn" href="#/firmware">${icon("printer")}${t("Open")}</a></div></section>` : ""}
      <section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Stored data")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("How long history, files and logs are kept.")}</p></div>
        <a class="btn" href="#/data">${icon("archive")}${t("Open")}</a></div></section>
      <section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("API for other programs")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("Connect a webshop or a script.")}</p></div>
        <a class="btn" href="#/api">${icon("grid")}${t("Open")}</a></div></section>
      <section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Setup guide")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("Go through the setup again.")}</p></div>
        <a class="btn" href="#/setup">${icon("sparkles")}${t("Run the guide again")}</a></div></section>
      <section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Guided tour")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("A one-minute walk through the app.")}</p></div>
        <button class="btn" id="tour">${icon("info")}${t("Show me around")}</button></div></section>
      ${demos ? `<section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Demo printers")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("{n} demo printers.", { n: demos })}</p></div>
        <button class="btn danger-ghost" id="nodemo">${icon("trash")}${t("Remove demo printers")}</button></div></section>` : ""}
      </div>
    </div>`;
    bindLanguagePicker(main);
    bindThemePicker(main);
    mountLogoField($("#logo-field", main));
    mountWifiCard($("#wifi-card", main));
    mountPrinterNetCard($("#pn-card", main));
    renderSettingsSections($("#ext-settings", main));
    const save = (values, msg) => act(async () => { await api("/api/settings", { method: "PUT", body: values }); await reloadSettings(); }, msg);
    $$("[data-p]", main).forEach((b) => b.onclick = async () => {
      $$("[data-p]", main).forEach((x) => x.setAttribute("aria-pressed", x === b));
      // Going up (hobby → business → farm), or to in-house, switches on that profile's features.
      // Nothing is ever deleted or turned off, so switching back and forth keeps every request, order and file.
      const rank = { hobby: 0, business: 1, inhouse: 1, farm: 2 };
      if (audienceOf(store.settings.profile) === b.dataset.p) return;   // e.g. a farm stays a farm
      const to = AUDIENCES[b.dataset.p].profile;
      const values = { profile: to };
      const up = to === "inhouse" || rank[to] > rank[store.settings.profile];
      if (up) for (const m of store.modules) if (m.ready && m.default_for.includes(to)) values[`modules.${m.id}`] = true;
      await save(values, up ? t("Profile saved. The new features are on, and everything you had is kept.") : t("Profile saved"));
      if (up) this.render(main);
    });
    $("#tour", main).onclick = () => startTour();
    $("#currency", main).onchange = (e) => save({ currency: e.target.value }, t("Saved"));
    $("#fname", main).onchange = (e) => save({ farm_name: e.target.value.trim() }, t("Saved"));
    $$("[data-m]", main).forEach((i) => i.onchange = async () => {
      await save({ [`modules.${i.dataset.m}`]: i.checked }, i.checked ? t("Turned on") : t("Turned off"));
      renderSettingsSections($("#ext-settings", main));
    });
    if ($("#nodemo", main)) $("#nodemo", main).onclick = async () => {
      if (!(await confirmModal(t("Remove demo printers?"), t("All {n} demo printers and their history will be deleted.", { n: demos }), t("Remove"), true))) return;
      if (await act(() => api("/api/demo", { method: "DELETE" }), t("Demo printers removed"))) {
        printersList().filter((p) => p.kind === "simulator").forEach((p) => store.printers.delete(p.id));
        go("settings");
        this.render(main);
      }
    };
  },
});
