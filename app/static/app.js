// Boot: load data, register pages, start live updates, show the setup wizard on first run.
import { $, api } from "./ui.js";
import { LANGUAGES, chooseLanguage, lang, langChosen, setLang, t } from "./i18n.js";
import { connectLive, loadAll, onMessage, store, subscribe } from "./store.js";
import { render, renderNav, go } from "./router.js";
import { closePrinter } from "./printer-ui.js";
import { authGate } from "./auth.js";
import "./pw-peek.js";
import { maybeStartTour, startTour } from "./tour.js";
import { initUpdates } from "./updates.js";
import { initMenu } from "./menu.js";
import { loadBrand, setBrand } from "./brand.js";
import { initThemeButton } from "./theme.js";
import "./pages/index.js";

document.documentElement.lang = lang;
$("#conn").title = t("Connection to the server");
$(".sidebar").setAttribute("aria-label", t("Main menu"));
const other = Object.keys(LANGUAGES).find((c) => c !== lang);
$("#lang-btn").textContent = LANGUAGES[other];
$("#lang-btn").title = t("Change language");
$("#lang-btn").onclick = () => chooseLanguage(other);
$("#help-btn").title = t("Show me around");
$("#help-btn").setAttribute("aria-label", t("Show me around"));
$("#help-btn").onclick = () => startTour();
initThemeButton($("#theme-btn"));

initMenu();
$("#scrim").onclick = closePrinter;
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("#modal").hidden) closePrinter(); });
window.addEventListener("hashchange", closePrinter);
subscribe(renderNav);

loadBrand();
onMessage("brand", setBrand);
window.addEventListener("hashchange", () => loadBrand());  // a logo set on the request page or on quotes shows up too
api("/api/info").then((i) => { $("#version").textContent = `v${i.version}`; }).catch(() => {});

authGate()
  .then(loadAll)
  .then(() => { if (!location.hash.startsWith("#/setup")) initUpdates(); })
  .catch(() => {})
  .finally(() => {
    // A browser that never picked a language follows the app-wide setting.
    const appLang = store.settings.language;
    if (!langChosen() && appLang && appLang !== lang && LANGUAGES[appLang]) { setLang(appLang); return; }
    if (!store.settings["setup.done"] && !location.hash.startsWith("#/setup")) go("setup");
    else { render(); maybeStartTour(); }
    connectLive((ok) => $("#conn").classList.toggle("ok", ok));
  });
