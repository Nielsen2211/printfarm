// First-run setup wizard. The first run is short: only steps marked `quick: true` (welcome, login, who you print
// for, printers). "Run the guide again" under Settings shows every step. Features add their own steps:
//
//   import { registerSetupStep } from "../setup.js";
//   registerSetupStep({
//     id: "filament", order: 40,              // built-in: welcome 0, login 7, audience 10, modules 20, printers 70, done 100
//     when: (draft) => draft.modules.filament, // optional: only show when relevant
//     quick: false,                           // default: only in the full guide. Keep the first run short.
//     title: "Your filament types",
//     render(el, draft) {                     // draw the step body into el
//       ...                                   // keep answers in draft (shared between steps)
//       return { save: async () => {...},     // optional: called on "Next"; throw Error("...") to stay
//                canSkip: true };             // optional: show "Skip"
//     },
//   });
import { registerPage, go } from "./router.js";
import { $, $$, act, api, esc, icon } from "./ui.js";
import { bindLanguagePicker, languagePicker, lang, t } from "./i18n.js";
import { currencyLabel as curLabel, currencySelect, guessCurrency } from "./money.js";
import { printersList, reloadSettings, store } from "./store.js";
import { addPrinterFlow } from "./printer-ui.js";
import { maybeStartTour } from "./tour.js";
import { logoHtml } from "./brand.js";
import { auth } from "./auth.js";

const steps = [];
export function registerSetupStep(step) {
  steps.push({ order: 50, when: () => true, quick: false, ...step });
  steps.sort((a, b) => a.order - b.order);
}

let draft = null;
let index = 0;

// No profiles and no jargon: two plain questions about facts people know (how many printers, and who the prints
// are for). Spoolmill works out the profile itself, with a likely answer picked in advance.
export const AUDIENCES = {
  me: { profile: "hobby", icon: "home", label: () => t("No, only for myself"),
    text: () => t("Selling a print to a friend now and then still counts as no.") },
  customers: { profile: "business", icon: "box", label: () => t("Yes, I sell prints"),
    text: () => t("Adds orders, stock, quotes and invoices.") },
  colleagues: { profile: "inhouse", icon: "building", label: () => t("Yes, for colleagues at work"),
    text: () => t("Colleagues send you requests for parts and tools.") },
};
export const audienceOf = (profile) => profile === "inhouse" ? "colleagues" : ["business", "farm"].includes(profile) ? "customers" : "me";
const FARM_FROM = 10;  // printers
// Answers to "How many printers do you have?", stored as a typical printer_count.
const COUNTS = [{ n: 1, label: () => "1" }, { n: 2, label: () => t("2 to 9") }, { n: FARM_FROM, label: () => t("10 or more") }];
const countOf = (n) => n >= FARM_FROM ? FARM_FROM : n >= 2 ? 2 : 1;
// Selling with 10 or more printers is a print farm.
export const profileFor = (audience, count) => {
  const p = AUDIENCES[audience].profile;
  return p === "business" && count >= FARM_FROM ? "farm" : p;
};
const defaultModules = (profile) => Object.fromEntries(store.modules.map((m) => [m.id, m.default_for.includes(profile)]));

function freshDraft() {
  const s = store.settings;
  return {
    profile: s.profile || "hobby",
    farm_name: s.farm_name || "",
    printer_count: s.printer_count || 1,
    // a new install guesses from the browser's region; one that is set up keeps what it has
    currency: s.currency_set || s["setup.done"] ? s.currency : guessCurrency(navigator, undefined, lang),
    modules: Object.fromEntries(store.modules.map((m) => [m.id, !!s[`modules.${m.id}`]])),
    modulesTouched: !!s["setup.done"],
    full: !!s["setup.done"],   // run again from Settings: every step; first run: only the quick ones
    extra: new Set(),          // steps opened from the summary ("Features" in a first run)
    back: null,                // after a step opened from the summary, go back to it
  };
}

const active = () => steps.filter((s) => (draft.full || s.quick || draft.extra.has(s.id)) && s.when(draft));

async function saveSetup(done) {
  const n = printersList().length;
  if (done && n) draft.printer_count = n;
  if (done && draft.profile === "business" && n >= FARM_FROM) {
    draft.profile = "farm";
    if (!draft.modulesTouched) draft.modules = defaultModules("farm");
  }
  await api("/api/setup", { method: "POST", body: {
    profile: draft.profile, farm_name: draft.farm_name, printer_count: draft.printer_count, modules: draft.modules, done } });
  if (draft.currency && (done || store.settings.currency_set)) await api("/api/settings", { method: "PUT", body: { currency: draft.currency } });
  await reloadSettings();
}

async function finish() {
  await act(() => saveSetup(true));
  go("");
  maybeStartTour();
}

function draw(main) {
  const list = active();
  index = Math.max(0, Math.min(index, list.length - 1));
  const step = list[index];
  const isFirst = index === 0, isLast = index === list.length - 1;
  main.innerHTML = `<div class="wizard">
    <div class="wz-top"><span class="brand" style="padding:0">${logoHtml()}<span>Spoolmill</span></span>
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
  const goto = (id) => {
    draft.extra.add(id);
    draft.back = step.id;
    const i = active().findIndex((x) => x.id === id);
    if (i >= 0) { index = i; draw(main); }
  };
  const ctl = step.render(holder, draft, { next: () => next(main), redraw: () => draw(main), goto }) || {};
  if (ctl.canSkip) {
    $("#wz-extra", main).innerHTML = `<button class="btn ghost" id="wz-skip">${t("Skip")}</button>`;
    $("#wz-skip", main).onclick = () => { index++; draw(main); };
  }
  if ($("#wz-back", main)) $("#wz-back", main).onclick = () => { index--; draw(main); };
  if ($("#wz-next", main)) $("#wz-next", main).onclick = async () => {
    const btn = $("#wz-next", main);
    btn.disabled = true;
    try { await ctl.save?.(); } catch (e) { act(() => Promise.reject(e)); btn.disabled = false; return; }
    // Steps can come and go (adding a printer hides the demo offer), so look again at what is left.
    const now = active(), pos = now.indexOf(step);
    if (draft.back && draft.back !== step.id) {   // changed something from the summary: straight back to it
      const i = now.findIndex((x) => x.id === draft.back);
      draft.back = null;
      if (i >= 0) { index = i; draw(main); return; }
    }
    if (isLast || pos === now.length - 1) { await finish(); return; }
    index = pos >= 0 ? pos + 1 : index + 1; draw(main);
  };
}

function next(main) { index++; draw(main); }

// ---------------------------------------------------------------- built-in steps
registerSetupStep({
  id: "welcome", order: 0, hideFooter: true, quick: true,
  render(el, d, nav) {
    el.innerHTML = `<div class="wz-welcome"><div class="wz-lang">${languagePicker()}</div>${logoHtml("app-logo lg")}
      <h1>${t("Welcome to Spoolmill")}</h1>
      <p class="lead" style="max-width:520px">${d.full ? t("Go through every setting again. Change what you like, skip the rest.")
        : t("Control all your 3D printers in one place. A few short steps and you are ready. Everything else can wait.")}</p>
      <div class="btn-row center"><button class="btn primary lg" id="go">${t("Get started")}${icon("chevron")}</button></div>
      ${store.settings["setup.done"] ? `<p style="margin-top:1.2rem"><a href="#/" class="faint">${t("Close the guide")}</a></p>` : ""}</div>`;
    $("#go", el).onclick = nav.next;
    bindLanguagePicker(el);
  },
});

registerSetupStep({
  id: "profile", order: 10, quick: true,
  title: "Two quick questions",
  lead: "Spoolmill sets itself up from your answers. Not sure? Keep what is picked. You can always change it later under Settings.",
  render(el, d) {
    const apply = (aud, count) => {
      d.printer_count = count;
      d.profile = profileFor(aud, count);
      if (!d.modulesTouched) {
        d.modules = defaultModules(d.profile);
        // Many printers just for yourself: plate change rounds help there too.
        if (count >= FARM_FROM && "rounds" in d.modules) d.modules.rounds = true;
      }
    };
    const drawIt = () => {
      const cur = audienceOf(d.profile), cnt = countOf(d.printer_count);
      el.innerHTML = `<div class="field"><label>${t("How many printers do you have?")}</label>
          <div class="segmented wz-count" style="justify-self:start" role="group" aria-label="${t("How many printers do you have?")}">${COUNTS.map((c) =>
            `<button type="button" data-n="${c.n}" aria-pressed="${cnt === c.n}">${c.label()}</button>`).join("")}</div></div>
        <div class="field" style="margin:1.6rem 0 .6rem"><label>${t("Do you print for other people?")}</label></div>
        <div class="choices">${Object.entries(AUDIENCES).map(([k, a]) => `
        <button class="choice" data-a="${k}" aria-pressed="${cur === k}"><span class="check">${icon("check")}</span>
          <span class="choice-icon">${icon(a.icon)}</span><strong>${a.label()}</strong><p>${a.text()}</p></button>`).join("")}</div>
        ${d.full ? `<div class="field" style="margin-top:1.6rem;max-width:420px"><label for="fname">${cur === "me" ? t("What should your workshop be called?")
            : cur === "colleagues" ? t("What is your company or print room called?") : t("What is your business called?")} <span class="faint">(${t("optional")})</span></label>
          <input id="fname" maxlength="40" value="${esc(d.farm_name)}" placeholder="${cur === "me" ? t("E.g. Rasmus' workshop") : cur === "colleagues" ? t("E.g. Maintenance print room") : t("E.g. Nordic Prints")}">
          <span class="hint">${t("Shown at the top of the app.")}</span></div>` : ""}`;
      $$("[data-n]", el).forEach((b) => b.onclick = () => { apply(audienceOf(d.profile), +b.dataset.n); drawIt(); });
      $$("[data-a]", el).forEach((b) => b.onclick = () => { apply(b.dataset.a, countOf(d.printer_count)); drawIt(); });
      $("#fname", el)?.addEventListener("input", (e) => { d.farm_name = e.target.value; });
    };
    drawIt();
    return { save: () => saveSetup(false) };
  },
});

registerSetupStep({
  id: "currency", order: 15,
  title: "Which currency do you use?",
  lead: "For every price in Spoolmill: spools, cost per print, statistics and invoices.",
  render(el, d) {
    el.innerHTML = `<div class="field" style="max-width:420px"><label for="wz-cur">${t("Currency")}</label>${currencySelect("wz-cur", d.currency)}</div>`;
    $("#wz-cur", el).onchange = (e) => { d.currency = e.target.value; };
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
  id: "printers", order: 70, quick: true,
  title: "Add your printers",
  render(el, d, nav) {
    const ps = printersList();
    el.innerHTML = `<p class="lead" style="color:var(--ink-2);font-size:1.08rem;margin:0 0 1.4rem">${ps.length
      ? t("You already have {n} printer(s). Add more, or continue.", { n: ps.length })
      : t("We're looking for them on your network. Press Add on each printer you want to use.")}</p><div id="flow"></div>`;
    addPrinterFlow($("#flow", el), { compact: true });
    return { canSkip: printersList().length === 0 };
  },
});

registerSetupStep({
  id: "demo-offer", order: 75, quick: true,
  when: () => printersList().length === 0 && !!store.settings["dev.demo"],   // developers only (run.py --demo)
  title: "Do you want to try with demo printers?",
  lead: "You haven't added any printers yet. With demo printers you can see how everything works. You can delete them again under Settings.",
  render(el, d) {
    const n = d.profile === "farm" ? 12 : ["business", "inhouse"].includes(d.profile) ? 6 : 2;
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
  id: "done", order: 100, quick: true,
  title: "You're all set!",
  render(el, d, nav) {
    const ps = printersList();
    const on = store.modules.filter((m) => d.modules[m.id]);
    const aud = AUDIENCES[audienceOf(d.profile)];
    const row = (id, ic, title, text) => `<button type="button" class="toggle-row wz-sum" data-goto="${id}">
        <span class="ti">${icon(ic)}</span><div><strong>${title}</strong><p>${text}</p></div>
        <span class="wz-change">${t("Change")}${icon("chevron")}</span></button>`;
    el.innerHTML = `<p class="lead" style="color:var(--ink-2);font-size:1.08rem;margin:0 0 1.4rem">${t("This is how Spoolmill is set up for you. Press a line to change it.")}</p>
      <div class="panel toggle-list">
        ${row("password", auth.enabled ? "shield" : "lock", t("Login"), auth.enabled
          ? (auth.username ? t("You log in as {name}.", { name: `<b>${esc(auth.username)}</b>` }) : t("Login with password is on."))
          : t("Not set up. Anyone on your Wi-Fi can use Spoolmill."))}
        ${row("profile", aud.icon, t("Do you print for other people?"), `${aud.label()}. ${aud.text()}`)}
        ${row("printers", "printer", ps.length === 1 ? t("1 printer") : t("{n} printers", { n: ps.length }),
          ps.length ? esc(ps.slice(0, 5).map((p) => p.name).join(", ")) + (ps.length > 5 ? " …" : "") : t("Add them under Printers when you're ready."))}
        ${row("currency", "tag", t("Currency"), esc(curLabel(d.currency)))}
        ${row("modules", "sparkles", t("Features"),
          on.length ? esc(on.map((m) => t(m.name) + (m.ready ? "" : ` (${t("coming soon")})`)).join(", ")) : t("Printer control only"))}
      </div>
      <p class="hint" style="margin-top:1rem">${t("You can change all of it later under Settings.")}</p>`;
    el.querySelectorAll("[data-goto]").forEach((b) => b.onclick = () => nav.goto(b.dataset.goto));
  },
});

registerPage({
  id: "setup", owner: true, title: "Setup", icon: "sparkles", nav: false, bare: true, order: 999,
  match: /^setup$/,
  render(main) {
    draft = freshDraft();
    index = 0;
    draw(main);
  },
});
