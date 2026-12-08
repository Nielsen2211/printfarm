// Wi-Fi: put this computer (a Raspberry Pi) on a Wi-Fi network from the browser. Page #/wifi (Settings → Wi-Fi),
// a card on Settings, and while the Pi's own setup Wi-Fi "Spoolmill-Setup" is on (no network found after starting):
// a notice on the dashboard and a first step in the setup wizard. The same things are in the SSH menu
// (spoolmill-setup). Joining runs in the background on the server: the phone is often on the Wi-Fi that changes.
import "./lang/da/wifi.js";
import { registerPage } from "./router.js";
import { registerDashboardSection } from "./extensions.js";
import { registerSetupStep } from "./setup.js";
import { $, $$, act, api, confirmModal, esc, icon, pageHead, toast } from "./ui.js";
import { openModal, closeModal } from "./modal.js";
import { t } from "./i18n.js";

const COUNTRIES = ["DK", "SE", "NO", "FI", "IS", "DE", "NL", "BE", "GB", "IE", "FR", "ES", "IT", "PL", "AT", "CH", "US", "CA", "AU"];
const countryName = (c) => { try { return new Intl.DisplayNames([document.documentElement.lang || "en"], { type: "region" }).of(c); } catch { return c; } };

let cached = null;            // last GET /api/wifi, for the setup step and the dashboard
const load = async () => { try { cached = await api("/api/wifi"); } catch { cached = null; } return cached; };
// At start, before the login status is known: a plain fetch, so a "log in first" answer doesn't open the login screen early.
const ready = fetch("/api/wifi").then((r) => (r.ok ? r.json() : null)).catch(() => null).then((v) => (cached = v));
const hotspotOn = () => !!cached?.status?.hotspot?.active;

function barsHtml(signal) {
  const n = signal <= 0 ? 0 : signal < 35 ? 1 : signal < 55 ? 2 : signal < 75 ? 3 : 4;
  return `<span class="wf-bars b${n}" title="${signal} %" aria-label="${t("Signal {n} of 4", { n })}">${[1, 2, 3, 4].map((i) => `<i class="${i <= n ? "on" : ""}"></i>`).join("")}</span>`;
}
const secText = (n) => n.security === "open" ? t("No password") : n.security === "enterprise" ? t("Company login") : (n.security_text || "WPA");

function homeUrl() { return `http://${location.hostname.endsWith(".local") ? location.hostname : "spoolmill.local"}${location.port && location.port !== "80" ? ":" + location.port : ""}`; }

// ------------------------------------------------------------------ the dialog to join one network
function joinDialog(net, { saved = false, hidden = false } = {}, done) {
  const needPw = hidden || net.security !== "open";
  const box = openModal(`<h2>${icon("wifi")} ${hidden ? t("Hidden network") : t("Join {ssid}", { ssid: esc(net.ssid) })}</h2>
    <div class="form">
      ${hidden ? `<div class="field"><label for="wf-ssid">${t("Network name")}</label><input id="wf-ssid" maxlength="32" autocomplete="off" autocapitalize="off"></div>` : ""}
      ${needPw ? `<div class="field"><label for="wf-pw">${t("Wi-Fi password")}</label>
        <div class="row"><input id="wf-pw" data-peek="own" type="password" maxlength="64" autocomplete="off" autocapitalize="off" spellcheck="false" style="flex:1"
          placeholder="${saved ? esc(t("Saved – leave empty to use it")) : ""}">
        <button class="btn ghost icon-only" id="wf-eye" title="${t("Show password")}">${icon("eye")}</button></div>
        ${hidden ? `<p class="hint">${t("Leave empty for a network without a password.")}</p>` : ""}</div>` : ""}
    </div>
    <div class="btn-row end"><button class="btn ghost" data-close>${t("Cancel")}</button><button class="btn primary" id="wf-go">${icon("wifi")}${t("Join")}</button></div>`);
  $("[data-close]", box).onclick = closeModal;
  const pw = $("#wf-pw", box);
  if ($("#wf-eye", box)) $("#wf-eye", box).onclick = () => { pw.type = pw.type === "password" ? "text" : "password"; };
  const go = () => act(async () => {
    const ssid = hidden ? $("#wf-ssid", box).value.trim() : net.ssid;
    const password = pw ? pw.value : "";
    if (!ssid) throw new Error(t("Type the network name."));
    if (password && (password.length < 8 || password.length > 64)) throw new Error(t("A Wi-Fi password has 8 to 63 characters."));
    if (!password && needPw && !saved && !hidden) throw new Error(t("Type the Wi-Fi password."));
    await api("/api/wifi/connect", { method: "POST", body: { ssid, password, hidden, security: hidden ? (password ? "psk" : "open") : net.security } });
    closeModal();
    done?.(ssid);
  });
  $("#wf-go", box).onclick = go;
  $$("input", box).forEach((i) => i.onkeydown = (e) => { if (e.key === "Enter") go(); });
}

// ------------------------------------------------------------------ page
function render(main, { compact = false, onJoined } = {}) {
  let st = cached, nets = null, scanning = false, alive = true, timer = null, joining = "", via = false, pn = null;
  const refresh = async () => {
    [st, pn] = await Promise.all([load(), api("/api/printernet").catch(() => null)]);
    if (!alive) return;
    if (joining && !st?.joining) {      // finished: the server remembers how it went
      const last = st?.status?.last || {};
      if (last.ssid === joining && last.ok) { toast(t("Connected to {ssid}", { ssid: joining }), "ok"); onJoined?.(joining); }
      joining = "";
      scan();
    }
    draw();
    clearTimeout(timer);
    timer = setTimeout(refresh, st?.joining || joining ? 2000 : 15000);
  };
  const scan = async () => {
    if (!st?.supported) return;
    scanning = true; draw();
    try { nets = (await api("/api/wifi/scan", { method: "POST" })).networks; } catch (e) { toast(e.message, "err"); nets = nets || []; }
    scanning = false;
    if (alive) draw();
  };
  const started = (ssid) => {
    joining = ssid; via = !!st?.via_wifi;
    draw();
    clearTimeout(timer);
    timer = setTimeout(refresh, 2500);
  };
  const draw = () => {
    if (!alive) return;
    const head = compact ? "" : pageHead(t("Wi-Fi"), t("Which Wi-Fi this Spoolmill computer uses. Pick a network nearby and type its password."));
    if (!st) { main.innerHTML = head + `<section class="card pad-lg"><span class="spinner"></span></section>`; return; }
    if (!st.supported) {
      main.innerHTML = head + `<section class="card pad-lg"><h2>${t("Not available here")}</h2><p class="muted">${esc((st.reason_text || "").replace(st.install_cmd || "\u0000", "").replace(/:\s*$/, ":"))}</p>
        ${["no_helper", "no_sudo"].includes(st.reason) ? `<div class="url-row"><code>${esc(st.install_cmd)}</code></div>` : ""}</section>`;
      return;
    }
    const s = st.status, w = s.wifi || {}, eth = s.ethernet;
    let body = "";
    if (joining || st.joining) {
      const name = esc(joining || st.joining);
      body += `<div class="alert info"><span class="spinner"></span><div><strong>${t("Joining {ssid}…", { ssid: name })}</strong>
        ${via ? `<p style="margin:.3rem 0 0">${t("This page loses its connection while the Pi changes network. That is normal. Connect this phone or computer to {ssid}, then open {url}.", { ssid: `<b>${name}</b>`, url: `<b>${esc(homeUrl())}</b>` })}</p>` : ""}</div></div>`;
    } else if (st.last_text) {
      body += `<div class="alert warn">${icon("alert")}<span>${esc(st.last_text)}</span></div>`;
    }
    if (s.hotspot?.active) {
      body += `<div class="alert info">${icon("wifi")}<span>${t("You are on Spoolmill's setup Wi-Fi. Pick your own Wi-Fi below. Afterwards, connect this phone to the same Wi-Fi and open {url}.", { url: `<b>${esc(homeUrl())}</b>` })}</span></div>`;
    }
    if (s.blocked || !s.country) {
      body += `<section class="card pad-lg"><h2>${t("Where are you?")}</h2><p class="muted">${t("Wi-Fi needs to know the country, because the rules for radio channels differ.")}</p>
        <div class="row" style="flex-wrap:wrap"><select id="wf-country">${COUNTRIES.map((c) => `<option value="${c}">${esc(countryName(c))}</option>`).join("")}</select>
        <button class="btn primary" id="wf-country-ok">${t("Save")}</button></div></section>`;
    }
    const conn = w.mode === "client" && w.connected;
    const links = pn?.supported ? pn.links || {} : {};
    const net = (l) => !l ? "" : l.internet ? t("Internet") : t("No internet");
    const routerMode = pn?.mode === "router";
    const stuck = pn && !pn.mode && links.cable?.default && !links.cable?.internet && links.wifi?.internet;
    body += `<section class="card pad-lg wf-now"><div class="wf-line"><span class="wf-ic ${conn ? "ok" : ""}">${icon("wifi")}</span>
        <div><strong>${conn ? t("Connected to {ssid}", { ssid: esc(w.ssid || w.connection) }) : w.mode === "hotspot" ? t("Setup Wi-Fi is on: {ssid}", { ssid: esc(s.hotspot.ssid) })
          : w.mode === "printers" ? t("The Wi-Fi is the printers' own network") : t("Not connected to Wi-Fi")}</strong>
        <span class="muted">${conn ? [(w.addresses || [""])[0].split("/")[0], w.band, net(links.wifi)].filter(Boolean).map(esc).join(" · ") : ""}</span></div>
        ${conn ? barsHtml(w.signal) : ""}</div>
      ${eth ? `<div class="wf-line"><span class="wf-ic ${eth.connected ? "ok" : ""}">${icon("plug")}</span><div><strong>${!eth.connected ? t("Network cable: not plugged in")
          : routerMode ? t("Network cable: the printers' router") : t("Network cable: connected")}</strong>
        <span class="muted">${eth.connected ? [(eth.addresses || [""])[0].split("/")[0], routerMode ? t("only for the printers") : net(links.cable)].filter(Boolean).map(esc).join(" · ") : ""}</span></div></div>` : ""}
      ${stuck ? `<div class="alert warn" style="margin-top:.8rem">${icon("alert")}<span style="flex:1">${t("The Pi sends its internet to the cable, which has none. If the cable goes to the printers' router, fix it under Printer network.")}</span>
        <a class="btn sm" href="#/printer-network">${t("Printer network")}</a></div>` : ""}
    </section>`;
    const saved = new Set((s.saved || []).map((n) => n.ssid));
    body += `<section class="panel wf-list"><div class="wf-head"><h2>${t("Networks nearby")}</h2><span class="wf-actions">
        <button class="btn ghost sm" id="wf-hidden">${t("Hidden network")}</button>
        <button class="btn ghost sm" id="wf-scan" ${scanning ? "disabled" : ""}>${scanning ? `<span class="spinner"></span>` : icon("refresh")}${t("Search again")}</button></span></div>
      ${nets === null || (scanning && !nets?.length) ? `<p class="muted" style="padding:0 1.2rem 1.2rem">${t("Looking for Wi-Fi networks nearby…")}</p>`
        : !nets.length ? `<p class="muted" style="padding:0 1.2rem 1.2rem">${t("No networks found. Move the Pi closer to the router and search again.")}</p>`
        : nets.map((n, i) => `<button class="wf-net ${n.in_use ? "in-use" : ""}" data-i="${i}" ${n.in_use || n.security === "enterprise" || n.security === "wep" ? "disabled" : ""}>
            ${barsHtml(n.signal)}<span class="wf-name">${esc(n.ssid)}</span>
            <span class="wf-meta">${n.in_use ? `<span class="tag accent">${icon("check")}${t("Connected")}</span>` : saved.has(n.ssid) ? `<span class="tag">${t("Saved")}</span>` : ""}
            <span class="tag">${n.security !== "open" ? icon("lock") : ""}${esc(secText(n))}</span><span class="tag band">${esc(n.band)}</span></span>
          </button>`).join("")}
    </section>`;
    if (!compact) {
      if (s.saved?.length) body += `<section class="card pad-lg"><h2>${t("Saved networks")}</h2><p class="muted">${t("The Pi joins these by itself when they are nearby.")}</p>
        <div class="wf-saved">${s.saved.map((n) => `<div class="row"><span style="flex:1">${esc(n.ssid)} ${n.active ? `<span class="tag accent">${t("Connected")}</span>` : ""}</span>
          <button class="btn danger-ghost sm" data-forget="${esc(n.uuid)}" data-name="${esc(n.ssid)}">${t("Forget")}</button></div>`).join("")}</div></section>`;
      body += `<section class="card pad-lg"><label class="toggle-row"><span class="ti">${icon("wifi")}</span>
          <div><strong>${t("Setup Wi-Fi when there is no network")}</strong><p>${t("When the Pi finds no network after starting, it opens its own Wi-Fi {ssid} (password {pw}). Join it with a phone and open {url} to pick your Wi-Fi.",
            { ssid: `<b>${esc(s.hotspot.ssid)}</b>`, pw: `<b>${esc(s.hotspot.password)}</b>`, url: `<b>http://${esc(s.hotspot.address)}</b>` })}</p></div>
          <span class="switch"><input type="checkbox" id="wf-auto" ${s.hotspot.auto ? "checked" : ""}><span></span></span></label>
        <p class="hint" style="margin:.6rem 0 0">${t("The same settings are in the menu you get when you log in to the Pi with ssh (or type spoolmill-setup).")}</p></section>`;
    }
    main.innerHTML = head + `<div class="stack">${body}</div>`;
    $("#wf-scan", main)?.addEventListener("click", scan);
    $("#wf-hidden", main)?.addEventListener("click", () => joinDialog({ ssid: "", security: "psk" }, { hidden: true }, started));
    $$(".wf-net[data-i]", main).forEach((b) => b.onclick = () => { const n = nets[+b.dataset.i]; joinDialog(n, { saved: saved.has(n.ssid) }, started); });
    $$("[data-forget]", main).forEach((b) => b.onclick = async () => {
      if (!await confirmModal(t("Forget {ssid}?", { ssid: b.dataset.name }), t("The Pi will not join it by itself any more."), t("Forget"), true)) return;
      if (await act(() => api("/api/wifi/forget", { method: "POST", body: { uuid: b.dataset.forget } }))) refresh();
    });
    const cs = $("#wf-country", main);
    if (cs) {
      const guess = (navigator.language || "").split("-")[1]?.toUpperCase();
      if (COUNTRIES.includes(guess)) cs.value = guess;
      $("#wf-country-ok", main).onclick = async () => { if (await act(() => api("/api/wifi/country", { method: "POST", body: { country: cs.value } }))) { await refresh(); scan(); } };
    }
    const auto = $("#wf-auto", main);
    if (auto) auto.onchange = () => act(() => api("/api/wifi/auto", { method: "PUT", body: { hotspot: auto.checked } }));
  };
  draw();
  refresh().then(scan);
  return () => { alive = false; clearTimeout(timer); };
}

registerPage({
  id: "wifi", owner: true, title: "Wi-Fi", icon: "wifi", nav: false, order: 93,
  match: /^wifi$/,
  render(main) { return render(main); },
});

// ------------------------------------------------------------------ Settings card, dashboard notice, setup step
/** Fill el with the Settings card (only where it works: Linux with Wi-Fi, NetworkManager and the helper). */
export async function mountWifiCard(el) {
  const st = await load();
  if (!st?.supported) { el.innerHTML = ""; return; }
  const w = st.status?.wifi || {};
  el.innerHTML = `<section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px">
    <h2>${t("Wi-Fi")}</h2><p class="muted" style="margin:.3rem 0 0">${w.mode === "client" && w.connected ? t("Connected to {ssid}", { ssid: `<b>${esc(w.ssid)}</b>` })
      : t("Not connected to Wi-Fi")}</p></div>
    <a class="btn" href="#/wifi">${icon("wifi")}${t("Change Wi-Fi")}</a></div></section>`;
}

registerDashboardSection({
  id: "wifi-setup", owner: true, order: -10,
  render(el) {
    const draw = () => {
      el.innerHTML = hotspotOn() ? `<div class="alert info">${icon("wifi")}<span style="flex:1">${t("Spoolmill has no network yet and opened its setup Wi-Fi. Choose the Wi-Fi it should use.")}</span>
        <a class="btn primary sm" href="#/wifi">${t("Choose Wi-Fi")}</a></div>` : "";
    };
    draw();
    ready.then(draw);
  },
});

registerSetupStep({
  id: "wifi", order: 5, quick: true,
  when: () => hotspotOn(),
  title: "Connect to your Wi-Fi",
  lead: "Spoolmill couldn't find a network, so it opened its own setup Wi-Fi. Pick the Wi-Fi it should use from now on.",
  render(el) {
    const stop = render(el, { compact: true });
    return { canSkip: true, save: async () => { stop?.(); } };
  },
});
