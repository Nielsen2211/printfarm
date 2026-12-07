// Login: the login screen, the gate app.js waits for, log out, the setup-wizard step, the dashboard nudge,
// and the installable phone app (service worker + install prompt). The settings page is pages/access.js.
import "./lang/da/auth.js";
import { $, act, api, esc, icon } from "./ui.js";
import { t } from "./i18n.js";
import { registerSetupStep } from "./setup.js";
import { registerDashboardSection } from "./extensions.js";
import { loadBrand, logoHtml } from "./brand.js";

export const auth = { enabled: false, logged_in: true, session_id: null, min_length: 8, name: "" };

export async function refreshAuth() {
  Object.assign(auth, await api("/api/auth/status"));
  drawSidebarLogout();
  return auth;
}

/** Resolves when the app may load (login is off, or this browser is logged in). Otherwise shows the login screen. */
export async function authGate() {
  try { await refreshAuth(); } catch { return; }  // server unreachable: let the app show its own offline state
  if (auth.enabled && !auth.logged_in) {
    await loadBrand();
    showLogin();
    return new Promise(() => {});  // the page reloads after a successful login
  }
}

window.addEventListener("pf:login-required", () => showLogin(t("You were logged out. Log in again to continue.")));

export async function logout() {
  await act(() => api("/api/auth/logout", { method: "POST" }));
  location.reload();
}

// ---------------------------------------------------------------- login screen
let shown = false;
export function showLogin(note = "") {
  if (shown) return;
  shown = true;
  document.body.classList.add("bare", "locked");
  document.body.dataset.page = "login";
  $("#drawer")?.setAttribute("aria-hidden", "true");
  const main = $("#main");
  const name = auth.name || "PrintFarm";
  main.innerHTML = `<div class="login-wrap"><form class="login card pad-lg form" id="login" autocomplete="on">
      ${logoHtml("app-logo md")}
      <h1>${esc(name)}</h1>
      <p class="muted login-lead">${t("Enter your password to see and control your printers.")}</p>
      ${note ? `<div class="alert info">${icon("info")}<span>${esc(note)}</span></div>` : ""}
      <input type="text" name="username" value="printfarm" autocomplete="username" hidden>
      <div class="field"><label for="pw">${t("Password")}</label>
        <div class="pw-field"><input id="pw" type="password" autocomplete="current-password" required autofocus>
          <button type="button" class="btn ghost icon-only" id="peek" aria-label="${t("Show password")}" aria-pressed="false">${icon("eye")}</button></div></div>
      <label class="check-row"><input type="checkbox" id="remember" checked> <span>${t("Keep me logged in on this device")}</span></label>
      <div class="login-err" id="err" role="alert"></div>
      <button class="btn primary lg login-btn" id="go" type="submit">${t("Log in")}</button>
      <details class="login-help"><summary>${t("Forgot your password?")}</summary>
        <p>${t("Run this on the computer PrintFarm runs on. It turns login off, so you can choose a new password under Settings → Access.")}</p>
        <code class="cmd">python run.py --reset-password</code></details>
    </form></div>`;
  const pw = $("#pw", main);
  $("#peek", main).onclick = (e) => {
    const on = pw.type === "password";
    pw.type = on ? "text" : "password";
    e.currentTarget.setAttribute("aria-pressed", on);
  };
  $("#login", main).onsubmit = async (e) => {
    e.preventDefault();
    const btn = $("#go", main), err = $("#err", main);
    btn.disabled = true; err.textContent = "";
    try {
      await api("/api/auth/login", { method: "POST", body: { password: pw.value, remember: $("#remember", main).checked } });
      location.reload();
    } catch (ex) {
      err.textContent = ex.message;
      btn.disabled = false;
      pw.select();
      $("#login", main).classList.remove("shake"); void main.offsetWidth; $("#login", main).classList.add("shake");
    }
  };
  setTimeout(() => pw.focus(), 50);
}

// ---------------------------------------------------------------- sidebar
function drawSidebarLogout() {
  const foot = $("#foot-account") || $(".sidebar-foot");
  if (!foot) return;
  $("#logout", foot)?.remove();
  if (!auth.enabled || !auth.logged_in) return;
  foot.insertAdjacentHTML("beforeend", `<button id="logout" type="button" class="side-link logout">${icon("logout")}<span>${t("Log out")}</span></button>`);
  $("#logout", foot).onclick = logout;
}

// ---------------------------------------------------------------- password form (wizard + access page)
/** Two password fields + "remember". Returns { value(), check() } where check() throws a friendly Error. */
export function passwordFields(el, { current = false, autofocus = false } = {}) {
  el.innerHTML = `${current ? `<div class="field"><label for="pf-cur">${t("Current password")}</label>
      <input id="pf-cur" type="password" autocomplete="current-password"></div>` : ""}
    <input type="text" name="username" value="printfarm" autocomplete="username" hidden>
    <div class="two"><div class="field"><label for="pf-new">${current ? t("New password") : t("Password")}</label>
        <input id="pf-new" type="password" autocomplete="new-password" minlength="${auth.min_length}" ${autofocus ? "autofocus" : ""}>
        <span class="hint">${t("At least {n} characters. A short sentence is easy to remember and hard to guess.", { n: auth.min_length })}</span></div>
      <div class="field"><label for="pf-rep">${t("Repeat password")}</label>
        <input id="pf-rep" type="password" autocomplete="new-password"></div></div>`;
  return {
    current: () => $("#pf-cur", el)?.value || "",
    value: () => $("#pf-new", el).value,
    empty: () => !$("#pf-new", el).value && !$("#pf-rep", el).value,
    check() {
      const a = $("#pf-new", el).value, b = $("#pf-rep", el).value;
      if (a.length < auth.min_length) throw new Error(t("The password must be at least {n} characters.", { n: auth.min_length }));
      if (a !== b) throw new Error(t("The two passwords are not the same."));
      return a;
    },
  };
}

// ---------------------------------------------------------------- setup wizard
registerSetupStep({
  id: "password", order: 25,
  title: "Protect PrintFarm with a password",
  lead: "Then only you can start and stop prints, also from your phone when you are away from home. Without a password, anyone on your Wi-Fi can.",
  render(el) {
    if (auth.enabled) {
      el.innerHTML = `<div class="alert ok">${icon("shield")}<span>${t("Login is on. Only people who know the password can use PrintFarm.")}</span></div>
        <p class="hint" style="margin-top:1rem">${t("You can change the password or see logged-in devices under Settings → Access.")}</p>`;
      return {};
    }
    el.innerHTML = `<div class="card pad-lg form" id="pf"></div>`;
    const f = passwordFields($("#pf", el), { autofocus: true });
    return {
      canSkip: true,
      async save() {
        if (f.empty()) throw new Error(t("Choose a password, or press Skip to do it later."));
        const pw = f.check();
        await api("/api/auth/password", { method: "POST", body: { new: pw, remember: true } });
        await refreshAuth();
      },
    };
  },
});

// ---------------------------------------------------------------- dashboard nudge
const NUDGE_KEY = "printfarm.secure-nudge";
registerDashboardSection({
  id: "secure", order: 1,
  render(el) {
    if (auth.enabled) return;
    try { if (+localStorage.getItem(NUDGE_KEY) > Date.now()) return; } catch {}
    el.innerHTML = `<div class="nudge card">${icon("lock")}<div class="txt"><strong>${t("Add a password")}</strong>
        <span>${t("Right now anyone on your Wi-Fi can stop a print. It takes 20 seconds.")}</span></div>
      <div class="btn-row"><button class="btn ghost sm" id="later">${t("Not now")}</button>
      <a class="btn primary sm" href="#/access">${icon("shield")}${t("Protect PrintFarm")}</a></div></div>`;
    $("#later", el).onclick = () => {
      try { localStorage.setItem(NUDGE_KEY, Date.now() + 30 * 86400e3); } catch {}
      el.innerHTML = "";
    };
  },
});

// ---------------------------------------------------------------- installable app (PWA)
export const pwa = { prompt: null, standalone: matchMedia("(display-mode: standalone)").matches || navigator.standalone === true };
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  pwa.prompt = e;
  window.dispatchEvent(new Event("pf:installable"));
});
window.addEventListener("appinstalled", () => { pwa.prompt = null; window.dispatchEvent(new Event("pf:installable")); });
if ("serviceWorker" in navigator && window.isSecureContext) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
