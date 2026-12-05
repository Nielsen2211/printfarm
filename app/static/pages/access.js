// Settings → Access: password, logged-in devices, using PrintFarm away from home (Tailscale) and installing the phone app.
import "../lang/da/auth.js";
import { registerPage } from "../router.js";
import { $, $$, act, api, confirmModal, esc, icon, pageHead, toast } from "../ui.js";
import { LOCALE, t } from "../i18n.js";
import { moduleOn } from "../store.js";
import { auth, logout, passwordFields, pwa, refreshAuth } from "../auth.js";
import { closeModal, openModal } from "../modal.js";
import { qrSvg } from "../qr.js";

const ago = (ts) => {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 120) return t("Active now");
  if (s < 3600) return t("{n} min ago", { n: Math.round(s / 60) });
  if (s < 86400) return t("{n} hours ago", { n: Math.round(s / 3600) });
  return new Date(ts * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
};

async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast(t("Copied"), "ok"); }
  catch { toast(t("Copy the address by hand: {url}", { url: text }), "err"); }
}

const isIOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const isAndroid = /Android/.test(navigator.userAgent);

registerPage({
  id: "access", title: "Access", icon: "shield", nav: false, order: 91,
  match: /^access$/,
  render(main) {
    let alive = true;
    const draw = async () => {
      await refreshAuth().catch(() => {});
      const [sessions, remote] = await Promise.all([
        auth.enabled ? api("/api/auth/sessions").catch(() => []) : [],
        api("/api/auth/remote").catch(() => null),
      ]);
      if (!alive) return;
      main.innerHTML = pageHead(t("Access and security"), t("Who can use PrintFarm, and how you reach it from your phone."),
        `<a class="btn ghost" href="#/settings">${icon("back")}${t("Settings")}</a>`) +
        `<div class="stack access" style="max-width:860px">
          ${passwordSection()}
          ${auth.enabled ? sessionsSection(sessions) : ""}
          ${awaySection(remote)}
          ${installSection(remote)}
        </div>`;
      bind(remote);
    };

    // ------------------------------------------------------------ password
    const passwordSection = () => auth.enabled
      ? `<section class="card pad-lg"><div class="row" style="flex-wrap:wrap;gap:1rem">
          <span class="big-ico ok">${icon("shield")}</span>
          <div style="flex:1;min-width:220px"><h2>${t("Login is on")}</h2>
          <p class="muted" style="margin:.3rem 0 0">${t("Only people who know the password can see and control your printers.")}</p></div>
          <div class="btn-row"><button class="btn" id="chpw">${icon("edit")}${t("Change password")}</button>
          <button class="btn ghost" id="lo">${icon("logout")}${t("Log out")}</button></div></div>
          <p class="hint" style="margin:1rem 0 0">${t("Forgot it? Run {cmd} on the computer PrintFarm runs on.", { cmd: "<code>python run.py --reset-password</code>" })}
          <button class="linkish" id="offpw">${t("Turn login off")}</button></p></section>`
      : `<section class="card pad-lg form"><div class="row" style="gap:1rem;align-items:flex-start">
          <span class="big-ico warn">${icon("lock")}</span>
          <div style="flex:1"><h2>${t("Protect PrintFarm with a password")}</h2>
          <p class="muted" style="margin:.3rem 0 0">${t("Right now anyone on your Wi-Fi can open PrintFarm and stop a print. With a password, only you can, also from your phone when you are away.")}</p></div></div>
          <div id="newpw" style="margin-top:1rem"></div>
          <div class="btn-row end"><button class="btn primary" id="setpw">${icon("lock")}${t("Turn on login")}</button></div></section>`;

    // ------------------------------------------------------------ devices
    const sessionsSection = (list) => `<section class="panel">
        <div class="section-head devices-head"><h2>${t("Logged-in devices")}</h2><span class="spacer"></span>
          ${list.length > 1 ? `<button class="btn sm danger-ghost" id="others">${t("Log out all other devices")}</button>` : ""}</div>
        <div class="devices">${list.map((s) => `<div class="device-row">
          <span class="ti">${icon(/iPhone|Android|iPad/.test(s.device) ? "phone" : "monitor")}</span>
          <div class="txt"><strong>${esc(s.device)}</strong>${s.current ? ` <span class="tag accent">${t("This device")}</span>` : ""}
            <span>${s.current ? t("Active now") : ago(s.last_seen)}${s.ip ? ` · ${esc(s.ip)}` : ""}</span></div>
          ${s.current ? "" : `<button class="btn sm ghost" data-rev="${s.id}">${t("Log out")}</button>`}</div>`).join("")}</div></section>`;

    // ------------------------------------------------------------ away from home
    const awaySection = (r) => {
      const ts = r?.tailscale || {};
      const url = ts.https_url || ts.http_url || "";
      let status;
      if (r?.this.via_tailscale) {
        status = `<div class="alert ok">${icon("check")}<span>${t("You are connected through Tailscale right now. It works!")}</span></div>`;
      } else if (ts.running && url) {
        status = `<div class="away-ready"><div class="qr-box">${qrSvg(url, { label: url })}</div><div>
            <div class="alert ok">${icon("check")}<span>${t("Tailscale is running. Your phone can reach PrintFarm from anywhere.")}</span></div>
            <p style="margin:.9rem 0 .4rem">${t("Open this address on your phone (with the Tailscale app on), or scan the code:")}</p>
            <div class="url-row"><code>${esc(url)}</code><button class="btn sm" data-copy="${esc(url)}">${icon("copy")}${t("Copy")}</button></div>
            ${ts.https_url ? "" : `<p class="hint">${t("Tip: do step 3 below to get a secure https address, so the app can be installed.")}</p>`}
            ${moduleOn("notify") ? `<button class="btn sm ghost" id="notifyurl" data-url="${esc(url)}" style="margin-top:.6rem">${icon("bell")}${t("Use this address in phone notifications")}</button>` : ""}
          </div></div>`;
      } else if (ts.installed) {
        status = `<div class="alert warn">${icon("alert")}<span>${t("Tailscale is installed on this computer but not connected. Run {cmd} and log in.", { cmd: "<code>sudo tailscale up</code>" })}</span></div>`;
      } else {
        status = "";
      }
      const port = r?.port || location.port || 8080;
      return `<section class="card pad-lg">
        <div class="row" style="gap:1rem;align-items:flex-start"><span class="big-ico">${icon("globe")}</span>
          <div style="flex:1"><h2>${t("Use PrintFarm away from home")}</h2>
          <p class="muted" style="margin:.3rem 0 0">${t("We recommend Tailscale. It is free for personal use and makes a private, encrypted connection between your phone and PrintFarm. Nothing is opened on your router, so strangers on the internet cannot even see PrintFarm.")}</p></div></div>
        ${!auth.enabled ? `<div class="alert warn" style="margin-top:1rem">${icon("lock")}<span>${t("Turn on login first, so a lost phone cannot control your printers.")}</span></div>` : ""}
        <div style="margin-top:1rem">${status}</div>
        <details class="steps-box" ${ts.running ? "" : "open"}><summary>${ts.running ? t("How it is set up") : t("Set it up in 4 steps (about 5 minutes)")}</summary>
        <ol class="steps">
          <li><strong>${t("Install Tailscale on the computer that runs PrintFarm.")}</strong>
            <span>${t("On a Raspberry Pi or other Linux computer, run:")}</span>
            <code class="cmd">curl -fsSL https://tailscale.com/install.sh | sh<br>sudo tailscale up</code>
            <span>${t("It shows a link. Open it and log in (Google, Microsoft, Apple or GitHub). On Windows or Mac, get the app from {link}.", { link: `<a href="https://tailscale.com/download" target="_blank" rel="noopener">tailscale.com/download</a>` })}</span></li>
          <li><strong>${t("Install the Tailscale app on your phone")}</strong>
            <span>${t("From the App Store or Google Play. Log in with the same account. Now your phone can reach PrintFarm, also on 4G/5G.")}</span></li>
          <li><strong>${t("Get a secure https address (recommended)")}</strong>
            <span>${t("Needed to install PrintFarm as an app on your phone. On the PrintFarm computer, run:")}</span>
            <code class="cmd">sudo tailscale serve --bg ${esc(port)}</code>
            <span>${t("The first time, it asks you to turn on HTTPS in the Tailscale admin page. Just follow the link it prints.")}</span></li>
          <li><strong>${t("Open the address on your phone")}</strong>
            <span>${t("Come back to this page: we show the address and a QR code as soon as Tailscale is running. Then add it to your home screen (see below).")}</span></li>
        </ol></details>
        <div class="alert warn" style="margin-top:1rem">${icon("alert")}<span>${t("Do not open a port on your router (port forwarding). Then everyone on the internet can try to guess your password, and printers can be dangerous if they are started by mistake.")}</span></div>
      </section>`;
    };

    // ------------------------------------------------------------ phone app
    const installSection = (r) => {
      const home = r?.lan?.[0];
      const secure = window.isSecureContext;
      let how;
      if (pwa.standalone) how = `<div class="alert ok">${icon("check")}<span>${t("You are using PrintFarm as an app. Nice!")}</span></div>`;
      else if (pwa.prompt) how = `<button class="btn primary lg" id="install">${icon("phone")}${t("Install PrintFarm as an app")}</button>`;
      else how = `<div class="two install-how">
          <div class="${isIOS ? "on" : ""}"><strong>${t("iPhone and iPad")}</strong>
            <span>${t("Open the address in Safari, tap the Share button {i} and choose Add to Home Screen.", { i: "⬆︎" })}</span></div>
          <div class="${isAndroid ? "on" : ""}"><strong>${t("Android")}</strong>
            <span>${t("Open the address in Chrome, tap the menu ⋮ and choose Install app (or Add to home screen).")}</span></div></div>`;
      return `<section class="card pad-lg">
        <div class="row" style="gap:1rem;align-items:flex-start"><span class="big-ico">${icon("phone")}</span>
          <div style="flex:1"><h2>${t("Put PrintFarm on your phone")}</h2>
          <p class="muted" style="margin:.3rem 0 0">${t("Get an icon on your home screen that opens PrintFarm full screen, like a normal app.")}</p></div></div>
        <div style="margin-top:1rem">${how}</div>
        ${home && !pwa.standalone ? `<div class="away-ready" style="margin-top:1.2rem"><div class="qr-box">${qrSvg(home, { label: home })}</div><div>
          <strong>${t("At home, on your Wi-Fi")}</strong>
          <p style="margin:.3rem 0 .5rem" class="muted">${t("Scan the code with your phone's camera to open PrintFarm, or type the address:")}</p>
          <div class="url-row"><code>${esc(home)}</code><button class="btn sm" data-copy="${esc(home)}">${icon("copy")}${t("Copy")}</button></div></div></div>` : ""}
        ${!secure ? `<p class="hint" style="margin-top:1rem">${t("On a plain http address the phone adds a shortcut instead of a full app. With the secure https address from step 3 above you get the real app.")}</p>` : ""}
      </section>`;
    };

    // ------------------------------------------------------------ actions
    const bind = () => {
      const newpw = $("#newpw", main);
      if (newpw) {
        const f = passwordFields(newpw);
        $("#setpw", main).onclick = () => act(async () => {
          const pw = f.check();
          await api("/api/auth/password", { method: "POST", body: { new: pw, remember: true } });
          await draw();
        }, t("Login is on. This device stays logged in."));
      }
      if ($("#chpw", main)) $("#chpw", main).onclick = () => {
        openModal(`<h2>${t("Change password")}</h2><div class="form" id="m-pw"></div>
          <p class="hint">${t("Other devices are logged out and must log in with the new password.")}</p>
          <div class="btn-row end"><button class="btn ghost" data-close>${t("Cancel")}</button><button class="btn primary" id="m-ok">${t("Save password")}</button></div>`);
        const f = passwordFields($("#m-pw"), { current: true });
        $("[data-close]").onclick = closeModal;
        $("#m-ok").onclick = () => act(async () => {
          const pw = f.check();
          await api("/api/auth/password", { method: "POST", body: { new: pw, current: f.current() } });
          closeModal(); await draw();
        }, t("Password changed"));
      };
      if ($("#offpw", main)) $("#offpw", main).onclick = () => {
        openModal(`<h2>${t("Turn login off?")}</h2><p>${t("Then anyone on your Wi-Fi, and anyone who reaches PrintFarm through Tailscale, can control your printers.")}</p>
          <div class="form"><div class="field"><label for="m-cur">${t("Password")}</label><input id="m-cur" type="password" autocomplete="current-password"></div></div>
          <div class="btn-row end"><button class="btn ghost" data-close>${t("Cancel")}</button><button class="btn danger" id="m-ok">${t("Turn login off")}</button></div>`);
        $("[data-close]").onclick = closeModal;
        $("#m-ok").onclick = () => act(async () => {
          await api("/api/auth/password/remove", { method: "POST", body: { current: $("#m-cur").value } });
          closeModal(); await draw();
        }, t("Login is off"));
      };
      if ($("#lo", main)) $("#lo", main).onclick = logout;
      if ($("#others", main)) $("#others", main).onclick = async () => {
        if (!(await confirmModal(t("Log out all other devices?"), t("They must log in again with the password."), t("Log out"), true))) return;
        if (await act(() => api("/api/auth/sessions/revoke-others", { method: "POST" }), t("Other devices are logged out"))) draw();
      };
      $$("[data-rev]", main).forEach((b) => b.onclick = async () => {
        if (await act(() => api(`/api/auth/sessions/${b.dataset.rev}`, { method: "DELETE" }), t("Device logged out"))) draw();
      });
      $$("[data-copy]", main).forEach((b) => b.onclick = () => copy(b.dataset.copy));
      if ($("#notifyurl", main)) $("#notifyurl", main).onclick = (e) =>
        act(() => api("/api/notify/settings", { method: "PUT", body: { app_url: e.currentTarget.dataset.url } }),
          t("Notifications now link to this address"));
      if ($("#install", main)) $("#install", main).onclick = async () => {
        pwa.prompt.prompt();
        await pwa.prompt.userChoice.catch(() => {});
        pwa.prompt = null;
        draw();
      };
    };

    const onInstallable = () => draw();
    window.addEventListener("pf:installable", onInstallable);
    main.innerHTML = pageHead(t("Access and security")) + `<div class="spinner"></div>`;
    draw();
    return () => { alive = false; window.removeEventListener("pf:installable", onInstallable); };
  },
});
