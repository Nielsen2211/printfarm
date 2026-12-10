// Light or dark mode, set before the page paints so a dark choice never flashes light.
// A plain script (not a module) loaded in <head>. The choice is per browser: "light", "dark" or nothing (follow the device).
// The CSS only looks at <html data-theme="light|dark">; static/theme.js has the button and the Settings picker.
(function () {
  var KEY = "spoolmill.theme";
  var mq = window.matchMedia ? matchMedia("(prefers-color-scheme: dark)") : null;
  function choice() {
    try { var v = localStorage.getItem(KEY); return v === "light" || v === "dark" ? v : "auto"; } catch (e) { return "auto"; }
  }
  function apply() {
    var c = choice(), dark = c === "dark" || (c === "auto" && !!mq && mq.matches), root = document.documentElement;
    root.setAttribute("data-theme", dark ? "dark" : "light");
    root.style.colorScheme = dark ? "dark" : "light";
    document.dispatchEvent(new CustomEvent("themechange", { detail: { choice: c, dark: dark } }));
  }
  apply();
  if (mq) { if (mq.addEventListener) mq.addEventListener("change", apply); else if (mq.addListener) mq.addListener(apply); }
  window.addEventListener("storage", function (e) { if (e.key === KEY) apply(); });  // another tab changed it
  window.spoolmillTheme = { KEY: KEY, choice: choice, apply: apply };
})();
