// First-run setup wizard. Features add their own steps:
//
//   import { registerSetupStep } from "../setup.js";
//   registerSetupStep({
//     id: "filament", order: 40,              // built-in: welcome 0, profile 10, modules 20, printers 70, done 100
//     when: (draft) => draft.modules.filament, // optional: only show when relevant
//     title: "Dine filamenttyper",
//     render(el, draft) {                     // draw the step body into el
//       ...                                   // keep answers in draft (shared between steps)
//       return { save: async () => {...},     // optional: called on "Næste"; throw Error("…") to stay
//                canSkip: true };             // optional: show "Spring over"
//     },
//   });
import { registerPage, go } from "./router.js";
import { $, $$, act, api, esc, icon } from "./ui.js";
import { KIND_INFO, PROFILES, t } from "./i18n.js";
import { printersList, reloadSettings, store } from "./store.js";
import { addPrinterFlow } from "./printer-ui.js";

const steps = [];
export function registerSetupStep(step) {
  steps.push({ order: 50, when: () => true, ...step });
  steps.sort((a, b) => a.order - b.order);
}

let draft = null;
let index = 0;

function freshDraft() {
  const s = store.settings;
  return {
    profile: s.profile || "hobby",
    farm_name: s.farm_name || "",
    printer_count: s.printer_count || 1,
    modules: Object.fromEntries(store.modules.map((m) => [m.id, !!s[`modules.${m.id}`]])),
    modulesTouched: !!s["setup.done"],
  };
}

const active = () => steps.filter((s) => s.when(draft));

async function saveSetup(done) {
  await api("/api/setup", { method: "POST", body: {
    profile: draft.profile, farm_name: draft.farm_name, printer_count: draft.printer_count, modules: draft.modules, done } });
  await reloadSettings();
}

function draw(main) {
  const list = active();
  index = Math.max(0, Math.min(index, list.length - 1));
  const step = list[index];
  const isFirst = index === 0, isLast = index === list.length - 1;
  main.innerHTML = `<div class="wizard">
    <div class="wz-top"><span class="brand" style="padding:0"><span class="logo">${icon("printer")}</span><span>PrintFarm</span></span>
      <div class="wz-steps" aria-label="${t("Trin {a} af {b}", { a: index + 1, b: list.length })}">${list.map((_, i) => `<i class="${i === index ? "on" : i < index ? "done" : ""}"></i>`).join("")}</div></div>
    <div class="wz-body" id="wz-body"></div>
    ${step.hideFooter ? "<div></div>" : `<div class="wz-foot">
      ${isFirst ? "" : `<button class="btn ghost" id="wz-back">${icon("back")}${t("Tilbage")}</button>`}
      <span class="spacer"></span><span id="wz-extra"></span>
      <button class="btn primary lg" id="wz-next">${isLast ? t("Gå til oversigten") : t("Næste")}${isLast ? "" : icon("chevron")}</button></div>`}
  </div>`;
  const body = $("#wz-body", main);
  if (step.title) body.insertAdjacentHTML("beforeend", `<h1>${esc(t(step.title))}</h1>${step.lead ? `<p class="lead">${t(step.lead)}</p>` : ""}`);
  const holder = document.createElement("div");
  body.append(holder);
  const ctl = step.render(holder, draft, { next: () => next(main), redraw: () => draw(main) }) || {};
  if (ctl.canSkip) {
    $("#wz-extra", main).innerHTML = `<button class="btn ghost" id="wz-skip">${t("Spring over")}</button>`;
    $("#wz-skip", main).onclick = () => { index++; draw(main); };
  }
  if ($("#wz-back", main)) $("#wz-back", main).onclick = () => { index--; draw(main); };
  if ($("#wz-next", main)) $("#wz-next", main).onclick = async () => {
    const btn = $("#wz-next", main);
    btn.disabled = true;
    try { await ctl.save?.(); } catch (e) { act(() => Promise.reject(e)); btn.disabled = false; return; }
    if (isLast) { await act(() => saveSetup(true)); go(""); return; }
    index++; draw(main);
  };
}

function next(main) { index++; draw(main); }

// ---------------------------------------------------------------- built-in steps
registerSetupStep({
  id: "welcome", order: 0, hideFooter: true,
  render(el, d, nav) {
    el.innerHTML = `<div class="wz-welcome"><div class="logo">${icon("printer")}</div>
      <h1>${t("Velkommen til PrintFarm")}</h1>
      <p class="lead" style="max-width:520px">${t("Styr alle dine 3D-printere ét sted. Vi stiller et par spørgsmål og sætter appen op, så den passer til dig. Det tager omkring to minutter.")}</p>
      <div class="btn-row center"><button class="btn primary lg" id="go">${t("Kom i gang")}${icon("chevron")}</button></div>
      ${store.settings["setup.done"] ? `<p style="margin-top:1.2rem"><a href="#/" class="faint">${t("Luk guiden")}</a></p>` : ""}</div>`;
    $("#go", el).onclick = nav.next;
  },
});

registerSetupStep({
  id: "profile", order: 10,
  title: "Hvad skal du bruge PrintFarm til?",
  lead: "Så viser vi det, der er vigtigt for dig, og skjuler resten. Du kan altid ændre det senere.",
  render(el, d) {
    const drawIt = () => {
      el.innerHTML = `<div class="choices">${Object.entries(PROFILES).map(([k, p]) => `
        <button class="choice" data-p="${k}" aria-pressed="${d.profile === k}"><span class="check">${icon("check")}</span>
          <span class="choice-icon">${icon(p.icon)}</span><strong>${p.label}</strong><p>${p.text}</p></button>`).join("")}</div>
        <div class="two" style="margin-top:1.6rem">
          <div class="field"><label>${t("Hvor mange printere har du?")}</label>
            <div class="counter"><button type="button" data-c="-1" aria-label="${t("Færre")}">−</button>
            <input id="count" type="number" min="1" max="999" value="${d.printer_count}" aria-label="${t("Antal printere")}">
            <button type="button" data-c="1" aria-label="${t("Flere")}">+</button></div>
            <span class="hint">${t("Bare et cirka-tal. Det bruges til at vælge den bedste visning.")}</span></div>
          <div class="field"><label for="fname">${d.profile === "hobby" ? t("Hvad skal dit værksted hedde?") : t("Hvad hedder din forretning?")} <span class="faint">(${t("valgfri")})</span></label>
            <input id="fname" maxlength="40" value="${esc(d.farm_name)}" placeholder="${d.profile === "hobby" ? t("Fx Rasmus' værksted") : t("Fx Nordic Prints")}">
            <span class="hint">${t("Vises øverst i appen.")}</span></div></div>`;
      $$("[data-p]", el).forEach((b) => b.onclick = () => {
        d.profile = b.dataset.p;
        if (Object.values(PROFILES).some((x) => x.count === d.printer_count)) d.printer_count = PROFILES[d.profile].count;
        if (!d.modulesTouched) d.modules = Object.fromEntries(store.modules.map((m) => [m.id, m.default_for.includes(d.profile)]));
        drawIt();
      });
      $$("[data-c]", el).forEach((b) => b.onclick = () => { d.printer_count = Math.max(1, (+$("#count", el).value || 1) + +b.dataset.c); $("#count", el).value = d.printer_count; });
      $("#count", el).oninput = (e) => { d.printer_count = Math.max(1, +e.target.value || 1); };
      $("#fname", el).oninput = (e) => { d.farm_name = e.target.value; };
    };
    drawIt();
  },
});

registerSetupStep({
  id: "modules", order: 20,
  title: "Hvilke funktioner vil du bruge?",
  lead: "Vi har valgt dem, der passer til dig. Slå til og fra som du vil. Det kan ændres under Indstillinger.",
  render(el, d) {
    d.modulesTouched = true;
    el.innerHTML = `<div class="panel toggle-list">${store.modules.map((m) => `
      <label class="toggle-row"><span class="ti">${icon(m.icon)}</span>
        <div><strong>${esc(m.name)}</strong>${m.ready ? "" : ` <span class="tag">${t("Kommer snart")}</span>`}<p>${esc(m.description)}</p></div>
        <span class="switch"><input type="checkbox" data-m="${m.id}" ${d.modules[m.id] ? "checked" : ""}><span></span></span></label>`).join("")}
      <div class="toggle-row" style="cursor:default"><span class="ti">${icon("printer")}</span><div><strong>${t("Printerstyring")}</strong>
        <p>${t("Overblik, start, pause og historik. Altid slået til.")}</p></div><span class="tag">${t("Altid")}</span></div></div>`;
    $$("[data-m]", el).forEach((i) => i.onchange = () => { d.modules[i.dataset.m] = i.checked; });
    return { save: () => saveSetup(false) };
  },
});

registerSetupStep({
  id: "printers", order: 70,
  title: "Tilføj dine printere",
  render(el, d, nav) {
    const drawIt = () => {
      const ps = printersList();
      el.innerHTML = `<p class="lead" style="color:var(--ink-2);font-size:1.08rem;margin:0 0 1.4rem">${ps.length
        ? t("Du har {n} printer(e). Tilføj flere, eller gå videre.", { n: ps.length })
        : d.printer_count > 3 ? t("Start med én. Du kan tilføje resten lige bagefter.") : t("Vi finder dem på netværket, hvis vi kan.")}</p>
        ${ps.length ? `<div class="panel" style="margin-bottom:1.2rem">${ps.slice(-8).map((p) => `<div class="todo-item"><span class="ti st-success" style="--sbg:var(--done-bg);--sc:var(--done)">${icon("check")}</span>
          <div class="txt" style="cursor:default"><strong>${esc(p.name)}</strong><span>${esc([KIND_INFO[p.kind]?.label, p.model, p.group].filter(Boolean).join(" · "))}</span></div></div>`).join("")}
          ${ps.length > 8 ? `<div class="todo-item faint">${t("+ {n} flere", { n: ps.length - 8 })}</div>` : ""}</div>` : ""}
        <div id="flow"></div>`;
      if (ps.length) {
        $("#flow", el).innerHTML = `<div class="btn-row"><button class="btn" id="more">${icon("plus")}${t("Tilføj en printer mere")}</button></div>`;
        $("#more", el).onclick = () => addPrinterFlow($("#flow", el), { compact: true, onAdded: drawIt });
      } else {
        addPrinterFlow($("#flow", el), { compact: true, onAdded: drawIt });
      }
    };
    drawIt();
    return { canSkip: printersList().length === 0 };
  },
});

registerSetupStep({
  id: "demo-offer", order: 75,
  when: () => printersList().length === 0,
  title: "Vil du prøve med demo-printere?",
  lead: "Du har ikke tilføjet nogen printere endnu. Med demo-printere kan du se, hvordan det hele virker. Du kan slette dem igen under Indstillinger.",
  render(el, d) {
    const n = d.profile === "farm" ? Math.min(Math.max(d.printer_count, 8), 24) : d.profile === "business" ? Math.min(Math.max(d.printer_count, 3), 8) : 2;
    el.innerHTML = `<div class="choices">
      <button class="choice" id="yes"><span class="choice-icon">${icon("sparkles")}</span><strong>${t("Ja, vis mig {n} demo-printere", { n })}</strong><p>${t("De printer, bliver færdige og fejler helt af sig selv.")}</p></button>
      <button class="choice" id="no"><span class="choice-icon">${icon("x")}</span><strong>${t("Nej tak")}</strong><p>${t("Jeg tilføjer mine egne printere senere.")}</p></button></div>`;
    $("#yes", el).onclick = async () => {
      if (await act(() => api("/api/demo", { method: "POST", body: { count: n } }), t("Demo-printere tilføjet"))) $("#wz-next").click();
    };
    $("#no", el).onclick = () => $("#wz-next").click();
  },
});

registerSetupStep({
  id: "done", order: 100,
  title: "Du er klar!",
  render(el, d) {
    const ps = printersList();
    const on = store.modules.filter((m) => d.modules[m.id]);
    el.innerHTML = `<p class="lead" style="color:var(--ink-2);font-size:1.08rem;margin:0 0 1.4rem">${t("Sådan er PrintFarm sat op til dig:")}</p>
      <div class="panel toggle-list">
        <div class="toggle-row" style="cursor:default"><span class="ti">${icon(PROFILES[d.profile].icon)}</span><div><strong>${PROFILES[d.profile].label}</strong><p>${PROFILES[d.profile].text}</p></div></div>
        <div class="toggle-row" style="cursor:default"><span class="ti">${icon("printer")}</span><div><strong>${ps.length === 1 ? t("1 printer") : t("{n} printere", { n: ps.length })}</strong>
          <p>${ps.length ? esc(ps.slice(0, 5).map((p) => p.name).join(", ")) + (ps.length > 5 ? " …" : "") : t("Tilføj dem under Printere, når du er klar.")}</p></div></div>
        <div class="toggle-row" style="cursor:default"><span class="ti">${icon("sparkles")}</span><div><strong>${t("Funktioner")}</strong>
          <p>${on.length ? esc(on.map((m) => m.name + (m.ready ? "" : ` (${t("kommer snart")})`)).join(", ")) : t("Kun printerstyring")}</p></div></div>
      </div>
      <p class="hint" style="margin-top:1rem">${t("Du kan køre guiden igen under Indstillinger.")}</p>`;
  },
});

registerPage({
  id: "setup", title: "Opsætning", icon: "sparkles", nav: false, bare: true, order: 999,
  match: /^setup$/,
  render(main) {
    draft = freshDraft();
    index = 0;
    draw(main);
  },
});
