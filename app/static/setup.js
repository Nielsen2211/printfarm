// First-run setup wizard. Features add their own steps:
//
//   import { registerSetupStep } from "../setup.js";
//   registerSetupStep({
//     id: "filament", order: 40,              // built-in: welcome 0, profile 10, modules 20, printers 70, done 100
//     when: (draft) => draft.modules.filament, // optional: only show when relevant
//     title: "Your filament types",
//     render(el, draft) {                     // draw the step body into el
//       ...                                   // keep answers in draft (shared between steps)
//       return { save: async () => {...},     // optional: called on "Next"; throw Error("…") to stay
//                canSkip: true };             // optional: show "Skip"
//     },
//   });
import { registerPage, go } from "./router.js";
import { $, $$, act, api, esc, icon } from "./ui.js";
import { KIND_INFO, PROFILES, bindLanguagePicker, languagePicker, t } from "./i18n.js";
import { printersList, reloadSettings, store } from "./store.js";
import { addPrinterFlow } from "./printer-ui.js";
import { maybeStartTour } from "./tour.js";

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
    <div class="wz-top"><span class="brand" style="padding:0"><span class="logo">${icon("printer")}</span><span>Spoolmill</span></span>
      <div class="wz-steps" aria-label="${t("Step {a} of {b}", { a: index + 1, b: list.length })}">${list.map((_, i) => `<i class="${i === index ? "on" : i < index ? "done" : ""}"></i>`).join("")}</div></div>
    <div class="wz-body" id="wz-body"></div>
    ${step.hideFooter ? "<div></div>" : `<div class="wz-foot">
      ${isFirst ? "" : `<button class="btn ghost" id="wz-back">${icon("back")}${t("Back")}</button>`}
      <span class="spacer"></span><span id="wz-extra"></span>
      <button class="btn primary lg" id="wz-next">${isLast ? t("Go to the overview") : t("Next")}${isLast ? "" : icon("chevron")}</button></div>`}
  </div>`;
  const body = $("#wz-body", main);
  if (step.title) body.insertAdjacentHTML("beforeend", `<h1>${esc(t(step.title))}</h1>${step.lead ? `<p class="lead">${t(step.lead)}</p>` : ""}`);
  const holder = document.createElement("div");
  body.append(holder);
  const ctl = step.render(holder, draft, { next: () => next(main), redraw: () => draw(main) }) || {};
  if (ctl.canSkip) {
    $("#wz-extra", main).innerHTML = `<button class="btn ghost" id="wz-skip">${t("Skip")}</button>`;
    $("#wz-skip", main).onclick = () => { index++; draw(main); };
  }
  if ($("#wz-back", main)) $("#wz-back", main).onclick = () => { index--; draw(main); };
  if ($("#wz-next", main)) $("#wz-next", main).onclick = async () => {
    const btn = $("#wz-next", main);
    btn.disabled = true;
    try { await ctl.save?.(); } catch (e) { act(() => Promise.reject(e)); btn.disabled = false; return; }
    if (isLast) { await act(() => saveSetup(true)); go(""); maybeStartTour(); return; }
    index++; draw(main);
  };
}

function next(main) { index++; draw(main); }

// ---------------------------------------------------------------- built-in steps
registerSetupStep({
  id: "welcome", order: 0, hideFooter: true,
  render(el, d, nav) {
    el.innerHTML = `<div class="wz-welcome"><div class="wz-lang">${languagePicker()}</div><div class="logo">${icon("printer")}</div>
      <h1>${t("Welcome to Spoolmill")}</h1>
      <p class="lead" style="max-width:520px">${t("Control all your 3D printers in one place. We'll ask a few questions and set up the app to suit you. It takes about two minutes.")}</p>
      <div class="btn-row center"><button class="btn primary lg" id="go">${t("Get started")}${icon("chevron")}</button></div>
      ${store.settings["setup.done"] ? `<p style="margin-top:1.2rem"><a href="#/" class="faint">${t("Close the guide")}</a></p>` : ""}</div>`;
    $("#go", el).onclick = nav.next;
    bindLanguagePicker(el);
  },
});

registerSetupStep({
  id: "profile", order: 10,
  title: "What will you use Spoolmill for?",
  lead: "Then we show what matters to you and hide the rest. You can always change it later.",
  render(el, d) {
    const drawIt = () => {
      el.innerHTML = `<div class="choices">${Object.entries(PROFILES).map(([k, p]) => `
        <button class="choice" data-p="${k}" aria-pressed="${d.profile === k}"><span class="check">${icon("check")}</span>
          <span class="choice-icon">${icon(p.icon)}</span><strong>${p.label}</strong><p>${p.text}</p></button>`).join("")}</div>
        <div class="two" style="margin-top:1.6rem">
          <div class="field"><label>${t("How many printers do you have?")}</label>
            <div class="counter"><button type="button" data-c="-1" aria-label="${t("Fewer")}">−</button>
            <input id="count" type="number" min="1" max="999" value="${d.printer_count}" aria-label="${t("Number of printers")}">
            <button type="button" data-c="1" aria-label="${t("More")}">+</button></div>
            <span class="hint">${t("Just a rough number. It's used to pick the best view.")}</span></div>
          <div class="field"><label for="fname">${d.profile === "hobby" ? t("What should your workshop be called?") : d.profile === "inhouse" ? t("What is your company or print room called?") : t("What is your business called?")} <span class="faint">(${t("optional")})</span></label>
            <input id="fname" maxlength="40" value="${esc(d.farm_name)}" placeholder="${d.profile === "hobby" ? t("E.g. Rasmus' workshop") : d.profile === "inhouse" ? t("E.g. Maintenance print room") : t("E.g. Nordic Prints")}">
            <span class="hint">${t("Shown at the top of the app.")}</span></div></div>`;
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
  title: "Which features do you want to use?",
  lead: "We've picked the ones that suit you. Turn them on and off as you like. You can change this under Settings.",
  render(el, d) {
    d.modulesTouched = true;
    el.innerHTML = `<div class="panel toggle-list">${store.modules.map((m) => `
      <label class="toggle-row"><span class="ti">${icon(m.icon)}</span>
        <div><strong>${esc(t(m.name))}</strong>${m.ready ? "" : ` <span class="tag">${t("Coming soon")}</span>`}<p>${esc(t(m.description))}</p></div>
        <span class="switch"><input type="checkbox" data-m="${m.id}" ${d.modules[m.id] ? "checked" : ""}><span></span></span></label>`).join("")}
      <div class="toggle-row" style="cursor:default"><span class="ti">${icon("printer")}</span><div><strong>${t("Printer control")}</strong>
        <p>${t("Overview, start, pause and history. Always on.")}</p></div><span class="tag">${t("Always")}</span></div></div>`;
    $$("[data-m]", el).forEach((i) => i.onchange = () => { d.modules[i.dataset.m] = i.checked; });
    return { save: () => saveSetup(false) };
  },
});

registerSetupStep({
  id: "printers", order: 70,
  title: "Add your printers",
  render(el, d, nav) {
    const ps = printersList();
    el.innerHTML = `<p class="lead" style="color:var(--ink-2);font-size:1.08rem;margin:0 0 1.4rem">${ps.length
      ? t("You already have {n} printer(s). Add more, or continue.", { n: ps.length })
      : t("We're looking for them on your network. Press Add on each printer you want to use.")}</p><div id="flow"></div>`;
    addPrinterFlow($("#flow", el), { compact: true });
    const drawIt = () => {};
    drawIt();
    return { canSkip: printersList().length === 0 };
  },
});

registerSetupStep({
  id: "demo-offer", order: 75,
  when: () => printersList().length === 0,
  title: "Do you want to try with demo printers?",
  lead: "You haven't added any printers yet. With demo printers you can see how everything works. You can delete them again under Settings.",
  render(el, d) {
    const n = d.profile === "farm" ? Math.min(Math.max(d.printer_count, 8), 24) : ["business", "inhouse"].includes(d.profile) ? Math.min(Math.max(d.printer_count, 3), 8) : 2;
    el.innerHTML = `<div class="choices">
      <button class="choice" id="yes"><span class="choice-icon">${icon("sparkles")}</span><strong>${t("Yes, show me {n} demo printers", { n })}</strong><p>${t("They print, finish and fail all by themselves.")}</p></button>
      <button class="choice" id="no"><span class="choice-icon">${icon("x")}</span><strong>${t("No thanks")}</strong><p>${t("I'll add my own printers later.")}</p></button></div>`;
    $("#yes", el).onclick = async () => {
      if (await act(() => api("/api/demo", { method: "POST", body: { count: n } }), t("Demo printers added"))) $("#wz-next").click();
    };
    $("#no", el).onclick = () => $("#wz-next").click();
  },
});

registerSetupStep({
  id: "done", order: 100,
  title: "You're all set!",
  render(el, d) {
    const ps = printersList();
    const on = store.modules.filter((m) => d.modules[m.id]);
    el.innerHTML = `<p class="lead" style="color:var(--ink-2);font-size:1.08rem;margin:0 0 1.4rem">${t("This is how Spoolmill is set up for you:")}</p>
      <div class="panel toggle-list">
        <div class="toggle-row" style="cursor:default"><span class="ti">${icon(PROFILES[d.profile].icon)}</span><div><strong>${PROFILES[d.profile].label}</strong><p>${PROFILES[d.profile].text}</p></div></div>
        <div class="toggle-row" style="cursor:default"><span class="ti">${icon("printer")}</span><div><strong>${ps.length === 1 ? t("1 printer") : t("{n} printers", { n: ps.length })}</strong>
          <p>${ps.length ? esc(ps.slice(0, 5).map((p) => p.name).join(", ")) + (ps.length > 5 ? " …" : "") : t("Add them under Printers when you're ready.")}</p></div></div>
        <div class="toggle-row" style="cursor:default"><span class="ti">${icon("sparkles")}</span><div><strong>${t("Features")}</strong>
          <p>${on.length ? esc(on.map((m) => t(m.name) + (m.ready ? "" : ` (${t("coming soon")})`)).join(", ")) : t("Printer control only")}</p></div></div>
      </div>
      <p class="hint" style="margin-top:1rem">${t("You can run the guide again under Settings.")}</p>`;
  },
});

registerPage({
  id: "setup", title: "Setup", icon: "sparkles", nav: false, bare: true, order: 999,
  match: /^setup$/,
  render(main) {
    draft = freshDraft();
    index = 0;
    draw(main);
  },
});
