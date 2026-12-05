import { registerPage, go } from "../router.js";
import { $, $$, act, api, confirmModal, esc, icon, pageHead } from "../ui.js";
import { PROFILES, t } from "../i18n.js";
import { printersList, reloadSettings, store } from "../store.js";
import { auth } from "../auth.js";

registerPage({
  id: "settings", title: "Indstillinger", icon: "settings", order: 90,
  match: /^settings$/,
  render(main) {
    const s = store.settings;
    const demos = printersList().filter((p) => p.kind === "simulator").length;
    main.innerHTML = pageHead(t("Indstillinger")) + `<div class="stack" style="max-width:820px">
      <section class="card pad-lg form">
        <h2>${t("Profil")}</h2>
        <div class="choices">${Object.entries(PROFILES).map(([k, p]) => `
          <button class="choice" data-p="${k}" aria-pressed="${s.profile === k}"><span class="check">${icon("check")}</span>
          <span class="choice-icon">${icon(p.icon)}</span><strong>${p.label}</strong><p>${p.text}</p></button>`).join("")}</div>
        <div class="field"><label for="fname">${t("Navn på værksted eller forretning")}</label>
          <input id="fname" maxlength="40" value="${esc(s.farm_name || "")}" placeholder="PrintFarm"></div>
      </section>
      <section class="panel"><div style="padding:1.3rem 1.5rem .3rem"><h2>${t("Funktioner")}</h2>
        <p class="muted" style="margin:.3rem 0 .6rem">${t("Slå de dele til, du har brug for. Resten bliver skjult.")}</p></div>
        <div class="toggle-list">${store.modules.map((m) => `<label class="toggle-row"><span class="ti">${icon(m.icon)}</span>
          <div><strong>${esc(m.name)}</strong>${m.ready ? "" : ` <span class="tag">${t("Kommer snart")}</span>`}<p>${esc(m.description)}</p></div>
          <span class="switch"><input type="checkbox" data-m="${m.id}" ${m.enabled ? "checked" : ""}><span></span></span></label>`).join("")}</div></section>
      <section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Access and security")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${auth.enabled ? t("Login is on. Change the password, see logged-in devices, and use PrintFarm from your phone away from home.")
          : t("Anyone on your Wi-Fi can control your printers. Add a password, and use PrintFarm from your phone away from home.")}</p></div>
        <a class="btn ${auth.enabled ? "" : "primary"}" href="#/access">${icon("shield")}${auth.enabled ? t("Open") : t("Protect PrintFarm")}</a></div></section>
      <section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Opsætningsguide")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("Gå guiden igennem igen, fx hvis du er gået fra hobby til forretning.")}</p></div>
        <a class="btn" href="#/setup">${icon("sparkles")}${t("Kør guiden igen")}</a></div></section>
      ${demos ? `<section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Demo-printere")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("Du har {n} demo-printere. Fjern dem, når du er klar til at bruge dine egne.", { n: demos })}</p></div>
        <button class="btn danger-ghost" id="nodemo">${icon("trash")}${t("Fjern demo-printere")}</button></div></section>` : ""}
    </div>`;
    const save = (values, msg) => act(async () => { await api("/api/settings", { method: "PUT", body: values }); await reloadSettings(); }, msg);
    $$("[data-p]", main).forEach((b) => b.onclick = async () => {
      $$("[data-p]", main).forEach((x) => x.setAttribute("aria-pressed", x === b));
      await save({ profile: b.dataset.p }, t("Profil gemt"));
    });
    $("#fname", main).onchange = (e) => save({ farm_name: e.target.value.trim() }, t("Gemt"));
    $$("[data-m]", main).forEach((i) => i.onchange = () => save({ [`modules.${i.dataset.m}`]: i.checked }, i.checked ? t("Slået til") : t("Slået fra")));
    if ($("#nodemo", main)) $("#nodemo", main).onclick = async () => {
      if (!(await confirmModal(t("Fjern demo-printere?"), t("Alle {n} demo-printere og deres historik slettes.", { n: demos }), t("Fjern"), true))) return;
      if (await act(() => api("/api/demo", { method: "DELETE" }), t("Demo-printere fjernet"))) {
        printersList().filter((p) => p.kind === "simulator").forEach((p) => store.printers.delete(p.id));
        go("settings");
        this.render(main);
      }
    };
  },
});
