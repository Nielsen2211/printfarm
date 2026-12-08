// Settings → Access: password, logged-in devices, using Spoolmill away from home (Tailscale) and installing the phone app.
import "../lang/da/auth.js";
import "../lang/da/https.js";
import "../lang/da/settings.js";
import { registerPage } from "../router.js";
import { $, $$, act, api, confirmModal, esc, icon, pageHead, toast } from "../ui.js";
import { LOCALE, t } from "../i18n.js";
import { moduleOn } from "../store.js";
import { auth, logout, passwordFields, pwa, refreshAuth } from "../auth.js";
import { closeModal, openModal } from "../modal.js";
import { qrSvg } from "../qr.js";
import { mountPublicLink } from "../publiclink.js";
import { mountLocalName } from "../localname.js";
import { bindPeople, peopleSection } from "../people.js";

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
  id: "access", owner: true, title: "Access", icon: "shield", nav: false, order: 91,
  match: /^access$/,
  render(main) {
    let alive = true, unmountLink = null, unmountName = null;
    const draw = async () => {
      await refreshAuth().catch(() => {});
      const [sessions, people, remote, https, secrets] = await Promise.all([
        auth.enabled ? api("/api/auth/sessions").catch(() => []) : [],
        auth.enabled ? api("/api/auth/users").catch(() => null) : null,
        api("/api/auth/remote").catch(() => null),
        api("/api/https").catch(() => null),
        api("/api/auth/secrets").catch(() => null),
      ]);
      if (!alive) return;
      main.innerHTML = pageHead(t("Access and security"), t("Who can use Spoolmill, and from where."),
        `<a class="btn ghost" href="#/settings">${icon("back")}${t("Settings")}</a>`) +
        `<div class="stack access" style="max-width:860px">
          ${passwordSection()}
          ${auth.enabled ? peopleSection(auth, people) : ""}
          ${auth.enabled ? sessionsSection(sessions, !!people?.users.length) : ""}
          <section class="card pad-lg" id="publiclink"></section>
          ${installSection(remote)}
          <details class="more access-more"><summary>${t("More: HTTPS, easy address, Tailscale")}</summary><div class="stack">
          ${httpsSection(https, remote)}
          <section class="card pad-lg" id="localname"></section>
          ${awaySection(remote)}
          ${secretsSection(secrets)}
          </div></details>
        </div>`;
      unmountLink?.();
      unmountLink = mountPublicLink($("#publiclink", main));
      unmountName?.();
      unmountName = mountLocalName($("#localname", main));
      bind(remote, https);
      bindPeople(main, auth, people, draw, (why) => { toast(why); $("#chuser", main)?.click(); });
    };

    // ------------------------------------------------------------ password
    const passwordSection = () => auth.enabled
      ? `<section class="card pad-lg"><div class="row" style="flex-wrap:wrap;gap:1rem">
          <span class="big-ico ok">${icon("shield")}</span>
          <div style="flex:1;min-width:220px"><h2>${t("Login is on")}</h2>
          <p class="muted" style="margin:.3rem 0 0">${auth.username
            ? t("You log in as {name}. Only people who know the login can see and control your printers.", { name: `<b>${esc(auth.username)}</b>` })
            : t("Only people who know the password can see and control your printers.")}</p></div>
          <div class="btn-row"><button class="btn" id="chuser">${icon("edit")}${auth.username ? t("Change username") : t("Add a username")}</button>
          <button class="btn" id="chpw">${icon("edit")}${t("Change password")}</button>
          <button class="btn ghost" id="lo">${icon("logout")}${t("Log out")}</button></div></div>
          <p class="hint" style="margin:1rem 0 0">${t("Forgot it? Run {cmd} on the computer Spoolmill runs on.", { cmd: "<code>python run.py --reset-password</code>" })}
          <button class="linkish" id="offpw">${t("Turn login off")}</button></p></section>`
      : `<section class="card pad-lg form"><div class="row" style="gap:1rem;align-items:flex-start">
          <span class="big-ico warn">${icon("lock")}</span>
          <div style="flex:1"><h2>${t("Create your login")}</h2>
          <p class="muted" style="margin:.3rem 0 0">${t("Right now anyone on your Wi-Fi can open Spoolmill and stop a print. With a login, only you can, also from your phone when you are away.")}</p></div></div>
          <div id="newpw" style="margin-top:1rem"></div>
          <div class="btn-row end"><button class="btn primary" id="setpw">${icon("lock")}${t("Turn on login")}</button></div></section>`;

    // ------------------------------------------------------------ devices
    const sessionsSection = (list, others) => `<section class="panel">
        <div class="section-head devices-head"><h2>${t("Logged-in devices")}</h2><span class="spacer"></span>
          ${list.length > 1 ? `<button class="btn sm danger-ghost" id="others">${t("Log out all other devices")}</button>` : ""}</div>
        <div class="devices">${list.map((s) => `<div class="device-row">
          <span class="ti">${icon(/iPhone|Android|iPad/.test(s.device) ? "phone" : "monitor")}</span>
          <div class="txt"><strong>${esc(s.device)}</strong>${s.current ? ` <span class="tag accent">${t("This device")}</span>` : ""}
            <span>${others && s.who ? `${esc(s.who)} · ` : ""}${s.current ? t("Active now") : ago(s.last_seen)}${s.ip ? ` · ${esc(s.ip)}` : ""}</span></div>
          ${s.current ? "" : `<button class="btn sm ghost" data-rev="${s.id}">${t("Log out")}</button>`}</div>`).join("")}</div></section>`;

    // ------------------------------------------------------------ https
    const httpsSection = (h, remote) => {
      if (!h) return "";
      const on = h.mode !== "off";
      const secure = location.protocol === "https:";
      const httpsUrl = `https://${location.hostname}:${h.active_port || h.port}`;
      let status;
      if (on && h.active) {
        status = `<div class="alert ok">${icon("check")}<span>${secure ? t("HTTPS is on, and this page uses it.")
          : t("HTTPS is on at {url}.", { url: `<a href="${esc(httpsUrl)}">${esc(httpsUrl)}</a>` })}</span></div>`;
      } else if (on) {
        status = `<div class="alert warn">${icon("alert")}<span>${t("HTTPS is chosen but not running: {why}", { why: esc(h.problem || t("restart Spoolmill")) })}</span></div>`;
      } else {
        status = `<p class="muted" style="margin:0">${t("Right now Spoolmill uses plain http on your home network. Passwords and API keys can then be read by other devices on the same Wi-Fi.")}</p>`;
      }
      const c = h.cert;
      const certLine = c ? `<p class="hint" style="margin:.6rem 0 0">${c.self_signed ? t("Certificate made by Spoolmill") : esc(c.issuer)}
        ${c.days_left != null ? " · " + t("valid for {n} more days", { n: c.days_left }) : ""}${c.hosts?.length ? " · " + esc(c.hosts.slice(0, 4).join(", ")) : ""}</p>` : "";
      return `<section class="card pad-lg">
        <div class="row" style="gap:1rem;align-items:flex-start"><span class="big-ico ${on && h.active ? "ok" : ""}">${icon("lock")}</span>
          <div style="flex:1"><h2>${t("Encrypted connection (HTTPS)")}</h2>
          <p class="muted" style="margin:.3rem 0 0">${t("With HTTPS, everything between your browser and Spoolmill is encrypted, also at home.")}</p></div></div>
        <div style="margin-top:1rem">${status}${certLine}</div>
        <div class="choices" style="margin-top:1rem">
          ${[["off", "globe", t("Off"), t("Plain http. Fine if only you use your Wi-Fi, or if you use Tailscale.")],
             ["self-signed", "shield", t("Spoolmill's own certificate"), t("One click. Each browser warns once that it doesn't know the certificate; choose to continue.")],
             ["files", "lock", t("My own certificate"), t("Files from e.g. tailscale cert or Let's Encrypt. No warning in the browser.")]]
            .map(([m, ic, title, text]) => `<button class="choice" data-https="${m}" aria-pressed="${h.mode === m}"><span class="check">${icon("check")}</span>
              <span class="choice-icon">${icon(ic)}</span><strong>${title}</strong><p>${text}</p></button>`).join("")}
        </div>
        <details class="steps-box"><summary>${t("Settings")}</summary><div class="form" style="padding-bottom:1rem">
          <div class="two"><div class="field"><label for="h-port">${t("HTTPS port")}</label><input id="h-port" type="number" min="1" max="65535" value="${esc(h.port)}">
            <span class="hint">${t("Plain http stays on port {port}.", { port: esc(remote?.port || location.port || 8080) })}</span></div>
            <label class="toggle-row" style="padding:0;border:0"><div><strong>${t("Send http visitors to https")}</strong><p>${t("Not for this computer itself, so tailscale serve keeps working.")}</p></div>
            <span class="switch"><input type="checkbox" id="h-redirect" ${h.redirect ? "checked" : ""}><span></span></span></label></div>
          <div class="two"><div class="field"><label for="h-cert">${t("Certificate file (.crt or .pem)")}</label><input id="h-cert" value="${esc(h.cert_file)}" placeholder="/home/pi/spoolmill.crt"></div>
            <div class="field"><label for="h-key">${t("Key file (.key)")}</label><input id="h-key" value="${esc(h.key_file)}" placeholder="/home/pi/spoolmill.key"></div></div>
          <p class="hint">${t("A Tailscale certificate: {cmd}", { cmd: "<code>sudo tailscale cert --cert-file spoolmill.crt --key-file spoolmill.key &lt;name&gt;.ts.net</code>" })}</p>
          ${h.mode === "self-signed" ? `<button class="btn sm ghost" id="h-renew">${icon("refresh")}${t("Make a new certificate")}</button>
            <span class="hint">${t("Do this if the computer got a new address.")}</span>` : ""}
          ${!h.openssl ? `<div class="alert warn">${icon("alert")}<span>${t("Spoolmill's own certificate needs the openssl program: {cmd}", { cmd: "<code>sudo apt install openssl</code>" })}</span></div>` : ""}
        </div></details>
        <p class="hint" style="margin:1rem 0 0">${t("Locked out? Run {cmd} on the Spoolmill computer.", { cmd: "<code>python run.py --no-https</code>" })}</p>
      </section>`;
    };

    // ------------------------------------------------------------ stored passwords
    const secretsSection = (s) => !s ? "" : `<section class="card pad-lg"><div class="row" style="gap:1rem;align-items:flex-start">
        <span class="big-ico ${s.unreadable ? "warn" : "ok"}">${icon("shield")}</span>
        <div style="flex:1"><h2>${t("Printer codes are encrypted")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("Access codes, printer passwords and notification tokens are stored encrypted. The key is in the file .secret-key in the data folder, and is never put in a backup.")}</p>
        ${s.unreadable ? `<div class="alert warn" style="margin-top:.8rem">${icon("alert")}<span>${t("{n} printer codes cannot be read, e.g. after a restore on a new computer. Open those printers and type the code again.", { n: s.unreadable })}</span></div>` : ""}
        <p class="hint" style="margin:.6rem 0 0">${t("Moving Spoolmill to a new computer? Copy .secret-key along with the backup, or type the codes again.")}</p></div></div></section>`;

    // ------------------------------------------------------------ away from home
    const awaySection = (r) => {
      const ts = r?.tailscale || {};
      const url = ts.https_url || ts.http_url || "";
      let status;
      if (r?.this.via_tailscale) {
        status = `<div class="alert ok">${icon("check")}<span>${t("You are connected through Tailscale right now. It works!")}</span></div>`;
      } else if (ts.running && url) {
        status = `<div class="away-ready"><div class="qr-box">${qrSvg(url, { label: url })}</div><div>
            <div class="alert ok">${icon("check")}<span>${t("Tailscale is running. Your phone can reach Spoolmill from anywhere.")}</span></div>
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
          <div style="flex:1"><h2>${t("Private instead: only your own devices")}</h2>
          <p class="muted" style="margin:.3rem 0 0">${t("With the Tailscale app on your phone, Spoolmill is not on the internet at all. Only your own devices can reach it.")}</p></div></div>
        ${!auth.enabled ? `<div class="alert warn" style="margin-top:1rem">${icon("lock")}<span>${t("Turn on login first, so a lost phone cannot control your printers.")}</span></div>` : ""}
        <div style="margin-top:1rem">${status}</div>
        <details class="steps-box"><summary>${ts.running ? t("How it is set up") : t("Set it up in 4 steps (about 5 minutes)")}</summary>
        <ol class="steps">
          <li><strong>${t("Install Tailscale on the computer that runs Spoolmill.")}</strong>
            <span>${t("On a Raspberry Pi or other Linux computer, run:")}</span>
            <code class="cmd">curl -fsSL https://tailscale.com/install.sh | sh<br>sudo tailscale up</code>
            <span>${t("It shows a link. Open it and log in (Google, Microsoft, Apple or GitHub). On Windows or Mac, get the app from {link}.", { link: `<a href="https://tailscale.com/download" target="_blank" rel="noopener">tailscale.com/download</a>` })}</span></li>
          <li><strong>${t("Install the Tailscale app on your phone")}</strong>
            <span>${t("From the App Store or Google Play. Log in with the same account. Now your phone can reach Spoolmill, also on 4G/5G.")}</span></li>
          <li><strong>${t("Get a secure https address (recommended)")}</strong>
            <span>${t("Needed to install Spoolmill as an app on your phone. On the Spoolmill computer, run:")}</span>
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
      if (pwa.standalone) how = `<div class="alert ok">${icon("check")}<span>${t("You are using Spoolmill as an app. Nice!")}</span></div>`;
      else if (pwa.prompt) how = `<button class="btn primary lg" id="install">${icon("phone")}${t("Install Spoolmill as an app")}</button>`;
      else how = `<div class="two install-how">
          <div class="${isIOS ? "on" : ""}"><strong>${t("iPhone and iPad")}</strong>
            <span>${t("Open the address in Safari, tap the Share button {i} and choose Add to Home Screen.", { i: "⬆︎" })}</span></div>
          <div class="${isAndroid ? "on" : ""}"><strong>${t("Android")}</strong>
            <span>${t("Open the address in Chrome, tap the menu ⋮ and choose Install app (or Add to home screen).")}</span></div></div>`;
      return `<section class="card pad-lg">
        <div class="row" style="gap:1rem;align-items:flex-start"><span class="big-ico">${icon("phone")}</span>
          <div style="flex:1"><h2>${t("Put Spoolmill on your phone")}</h2>
          <p class="muted" style="margin:.3rem 0 0">${t("An icon on your home screen, like a normal app.")}</p></div></div>
        <div style="margin-top:1rem">${how}</div>
        ${home && !pwa.standalone ? `<div class="away-ready" style="margin-top:1.2rem"><div class="qr-box">${qrSvg(home, { label: home })}</div><div>
          <strong>${t("At home, on your Wi-Fi")}</strong>
          <p style="margin:.3rem 0 .5rem" class="muted">${t("Scan the code with your phone's camera to open Spoolmill, or type the address:")}</p>
          <div class="url-row"><code>${esc(home)}</code><button class="btn sm" data-copy="${esc(home)}">${icon("copy")}${t("Copy")}</button></div></div></div>` : ""}
        ${!secure ? `<p class="hint" style="margin-top:1rem">${t("On a plain http address the phone adds a shortcut instead of a full app. With the secure https address from step 3 above you get the real app.")}</p>` : ""}
      </section>`;
    };

    // ------------------------------------------------------------ actions
    const bind = (remote, https) => {
      const saveHttps = async (body, renew = false) => {
        const what = body.mode === "off" ? t("Turn HTTPS off?") : t("Turn HTTPS on?");
        const text = body.mode === "off" ? t("Spoolmill restarts and is then only on plain http.")
          : t("Spoolmill restarts and opens on the new https address. The first time, your browser may warn about the certificate: choose Advanced and continue.");
        if (!(await confirmModal(what, text, t("Restart Spoolmill")))) return draw();
        const r = await act(() => api("/api/https", { method: "PUT", body: { ...body, renew } }));
        if (!r) return draw();
        main.innerHTML = pageHead(t("Restarting Spoolmill")) + `<div class="card pad-lg"><div class="row" style="gap:1rem">
          <span class="spinner"></span><div><strong>${t("Spoolmill is restarting")}</strong><p class="muted" style="margin:.3rem 0 0">
          ${t("If the page doesn't open by itself, go to {url}", { url: `<a href="${esc(r.url)}">${esc(r.url)}</a>` })}</p></div></div></div>`;
        setTimeout(() => { location.href = r.url; }, 6000);
      };
      const httpsBody = (mode) => ({ mode, port: Number($("#h-port", main)?.value || https?.port || 8443),
        redirect: $("#h-redirect", main)?.checked ?? true, cert_file: $("#h-cert", main)?.value.trim() || "",
        key_file: $("#h-key", main)?.value.trim() || "" });
      $$("[data-https]", main).forEach((b) => b.onclick = () => {
        const mode = b.dataset.https;
        if (mode === "files" && !($("#h-cert", main).value.trim() && $("#h-key", main).value.trim())) {
          $$("[data-https]", main).forEach((x) => x.setAttribute("aria-pressed", x === b));
          $("details.steps-box", main).open = true;
          $("#h-cert", main).focus();
          toast(t("Type where the certificate and key files are, then choose My own certificate again."));
          return;
        }
        saveHttps(httpsBody(mode));
      });
      if ($("#h-renew", main)) $("#h-renew", main).onclick = () => saveHttps(httpsBody("self-signed"), true);
      ["#h-port", "#h-redirect"].forEach((id) => { const el = $(id, main); if (el && https?.mode !== "off") el.onchange = () => saveHttps(httpsBody(https.mode)); });
      const newpw = $("#newpw", main);
      if (newpw) {
        const f = passwordFields(newpw, { username: true });
        $("#setpw", main).onclick = () => act(async () => {
          const pw = f.check();
          await api("/api/auth/password", { method: "POST", body: { new: pw, username: f.username(), remember: true } });
          await draw();
        }, t("Login is on. This device stays logged in."));
      }
      if ($("#chuser", main)) $("#chuser", main).onclick = () => {
        openModal(`<h2>${auth.username ? t("Change username") : t("Add a username")}</h2><form class="form" onsubmit="return false">
            <div class="field"><label for="m-user">${t("Username")}</label>
              <input id="m-user" maxlength="40" autocomplete="username" autocapitalize="off" spellcheck="false" value="${esc(auth.username || "")}" placeholder="${t("E.g. your first name")}"></div>
            <div class="field"><label for="m-cur">${t("Current password")}</label><input id="m-cur" type="password" autocomplete="current-password"></div></form>
          <p class="hint">${t("From now on you log in with the username and the password.")}</p>
          <div class="btn-row end"><button class="btn ghost" data-close>${t("Cancel")}</button><button class="btn primary" id="m-ok">${t("Save")}</button></div>`);
        $("[data-close]").onclick = closeModal;
        $("#m-ok").onclick = () => act(async () => {
          await api("/api/auth/username", { method: "POST", body: { username: $("#m-user").value, current: $("#m-cur").value } });
          closeModal(); await draw();
        }, t("Saved"));
      };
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
        openModal(`<h2>${t("Turn login off?")}</h2><p>${t("Then anyone on your Wi-Fi, and anyone who reaches Spoolmill through Tailscale, can control your printers.")} ${t("A public link is turned off too.")}</p>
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
    return () => { alive = false; unmountLink?.(); unmountName?.(); window.removeEventListener("pf:installable", onInstallable); };
  },
});
