// Boot: load data, register pages, start live updates, show the setup wizard on first run.
import { $, api } from "./ui.js";
import { connectLive, loadAll, store, subscribe } from "./store.js";
import { render, renderNav, go } from "./router.js";
import { closePrinter } from "./printer-ui.js";
import { authGate } from "./auth.js";
import "./pages/index.js";

$("#scrim").onclick = closePrinter;
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("#modal").hidden) closePrinter(); });
window.addEventListener("hashchange", closePrinter);
subscribe(renderNav);

api("/api/info").then((i) => { $("#version").textContent = `v${i.version}`; }).catch(() => {});

authGate()
  .then(loadAll)
  .catch(() => {})
  .finally(() => {
    if (!store.settings["setup.done"] && !location.hash.startsWith("#/setup")) go("setup");
    else render();
    connectLive((ok) => $("#conn").classList.toggle("ok", ok));
  });
