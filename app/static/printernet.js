// Printer network: the Raspberry Pi's Wi-Fi becomes the printers' own network, while the Pi stays on the
// company/home network by cable. Page #/printer-network (Settings → Printer network), a card on Settings and a
// note in the getting-started list. After "Turn on", this browser checks that it still reaches PrintFarm and
// confirms; without that the server turns the printer network off again by itself after two minutes.
import "./lang/da/printernet.js";
import { registerPage } from "./router.js";
import { $, $$, act, api, confirmModal, esc, fmtDur, icon, pageHead, toast } from "./ui.js";
import { t } from "./i18n.js";
import { onMessage } from "./store.js";
import { qrSvg } from "./qr.js";

const COUNTRIES = ["DK", "SE", "NO", "FI", "IS", "DE", "NL", "BE", "GB", "IE", "FR", "ES", "IT", "PL", "AT", "CH", "US", "CA", "AU"];
const countryName = (c) => { try { return new Intl.DisplayNames([document.documentElement.lang || "en"], { type: "region" }).of(c); } catch { return c; } };

// ------------------------------------------------------------------ confirm after turning on (works on any page)
let confirming = null;
export function confirmSoon() {
  if (confirming) return;
  let tries = 0;
  const go = async () => {
    tries += 1;
    try {
      const st = await api("/api/printernet/confirm", { method: "POST" });
      confirming = null;
      if (st.enabled) toast(t("Printer network is on. PrintFarm can still be reached over the cable."), "ok");
      return;
    } catch { /* not reachable (yet): try again */ }
    if (tries < 30) confirming = setTimeout(go, 3000); else confirming = null;
  };
  confirming = setTimeout(go, 2500);  // a fresh request after the Wi-Fi changed proves the way back works
}

// ------------------------------------------------------------------ pieces
function mapHtml(st) {
  const on = st.on;
  return `<div class="pn-map ${on ? "on" : ""}" aria-hidden="true">
    <div class="pn-node"><span class="pn-ic">${icon("building")}</span><strong>${t("Your network")}</strong><span>${t("Colleagues, PCs, phones")}</span></div>
    <div class="pn-link cable"><i></i><span>${t("Cable")}</span></div>
    <div class="pn-node me"><span class="pn-ic">${icon("monitor")}</span><strong>PrintFarm</strong><span>${esc(st.machine?.model?.replace(/ Model B.*| Rev .*/g, "") || "Raspberry Pi")}</span></div>
    <div class="pn-link wifi"><i></i><span>${t("Wi-Fi")}</span></div>
    <div class="pn-node"><span class="pn-ic">${icon("printer")}</span><strong>${t("Printers")}</strong><span>${on ? esc(st.settings.ssid) : t("Their own Wi-Fi")}</span></div>
  </div>`;
}

const check = (ok, text, bad) => `<li class="${ok ? "ok" : "bad"}"><span class="pn-tick">${icon(ok ? "check" : "alert")}</span><span>${ok ? text : bad}</span></li>`;

function checksHtml(st) {
  const c = st.checks || {};
  const eth = st.machine?.ethernet;
  const ip = eth?.addresses?.[0]?.split("/")[0];
  return `<ul class="pn-checks">
    ${check(c.cable, t("Network cable connected ({ip})", { ip: esc(ip || "") }), t("Plug a network cable into the Pi. It keeps the Pi on your normal network."))}
    ${c.cable ? check(c.internet_on_cable, t("The cable has internet (updates, remote access)"), t("The cable has no internet. PrintFarm works, but updates and remote access need internet.")) : ""}
    ${check(c.via_cable, t("You are using PrintFarm over the cable"), t("You are connected over the Pi's Wi-Fi. Open PrintFarm over the cable first, or you lose the connection."))}
    ${check(c.uplink_ok, t("The Wi-Fi is free for the printers"), t("The Pi reaches the internet over Wi-Fi now. Plug in a cable with internet first."))}
  </ul>`;
}

function formHtml(st) {
  const s = st.settings;
  const countries = COUNTRIES.includes(s.country) || !s.country ? COUNTRIES : [s.country, ...COUNTRIES];
  return `<div class="form pn-form">
    <div class="two">
      <div class="field"><label for="pn-ssid">${t("Network name")}</label>
        <input id="pn-ssid" maxlength="32" value="${esc(s.ssid)}" autocomplete="off" spellcheck="false">
        <span class="hint">${t("What the printers will see in their Wi-Fi list.")}</span></div>
      <div class="field"><label for="pn-pw">${t("Password")}</label>
        <div class="url-row"><input id="pn-pw" maxlength="63" value="${esc(s.password)}" autocomplete="off" spellcheck="false" style="flex:1">
        <button type="button" class="btn ghost sm icon-only" id="pn-new" title="${t("Make a new password")}" aria-label="${t("Make a new password")}">${icon("refresh")}</button></div>
        <span class="hint">${t("Easy to type on a printer screen. At least 8 characters.")}</span></div>
    </div>
    <div class="two">
      <div class="field"><label for="pn-country">${t("Country")}</label>
        <select id="pn-country">${s.country ? "" : `<option value="">${t("Choose…")}</option>`}${countries.map((c) => `<option value="${c}" ${c === s.country ? "selected" : ""}>${esc(countryName(c))}</option>`).join("")}</select>
        <span class="hint">${t("Wi-Fi rules differ per country.")}</span></div>
      <div class="field"><label for="pn-ch">${t("Wi-Fi channel")}</label>
        <select id="pn-ch">${[0, 1, 6, 11].map((c) => `<option value="${c}" ${c === s.channel ? "selected" : ""}>${c ? c : t("Automatic")}</option>`).join("")}</select>
        <span class="hint">${t("2.4 GHz, which every printer understands. Change it only if the Wi-Fi is slow.")}</span></div>
    </div>
    <label class="toggle-row pn-toggle"><span class="ti">${icon("globe")}</span>
      <div><strong>${t("Printers may use the internet")}</strong><p>${t("Off: the printers only talk to PrintFarm. On: they can also reach the internet, e.g. for Bambu firmware updates or the Bambu Handy app, but never your network.")}</p></div>
      <span class="switch"><input type="checkbox" id="pn-net" ${s.internet ? "checked" : ""}><span></span></span></label>
  </div>`;
}

function warningsHtml(st) {
  const cap = st.capacity;
  return `<div class="pn-warn">
    ${cap ? `<div class="alert warn">${icon("alert")}<span>${t("The Raspberry Pi's Wi-Fi handles about {n} printers at once. With more printers, use a cable for some of them or a separate access point.", { n: cap })}</span></div>` : ""}
    <div class="alert info">${icon("info")}<span>${t("Printers on your current Wi-Fi must be moved to the new network once (on the printer's screen). PrintFarm finds them again by itself. Printers on a cable are not affected.")}</span></div>
    <div class="alert info">${icon("info")}<span>${t("Slicers on other computers (Bambu Studio, OrcaSlicer, PrusaSlicer) can no longer send straight to the printers. Upload the file to PrintFarm instead.")}</span></div>
  </div>`;
}

const signal = (dbm) => dbm == null ? "" : dbm >= -55 ? t("Strong signal") : dbm >= -70 ? t("Good signal") : t("Weak signal");

function clientsHtml(st) {
  const cl = st.clients || [];
  const cap = st.capacity;
  const head = `<div class="section-head pn-head"><h2>${t("On the printer network")}</h2>
    <span class="meta">${cap ? t("{n} of about {max}", { n: cl.length, max: cap }) : cl.length}</span><span class="spacer"></span>
    <button class="btn ghost sm" id="pn-refresh">${icon("refresh")}${t("Update")}</button></div>`;
  if (!cl.length) return `<section class="panel">${head}<p class="muted" style="padding:0 1.3rem 1.2rem">${t("Nothing yet. Move a printer to {ssid} on its screen, and it shows up here within a minute.", { ssid: `<b>${esc(st.settings.ssid)}</b>` })}</p></section>`;
  const full = cap && cl.length >= cap;
  return `<section class="panel">${head}
    ${full ? `<div class="alert warn" style="margin:0 1.3rem .6rem">${icon("alert")}<span>${t("The Wi-Fi is at its limit. Another printer may not get on, or the connection may get slow.")}</span></div>` : ""}
    <div class="todo">${cl.map((c) => {
      const known = c.printer_id;
      const f = c.found;
      const title = known ? esc(c.printer_name) : f ? esc(f.name || f.model || f.kind) : esc(c.hostname || t("Unknown device"));
      const sub = [c.ip, signal(c.signal), c.connected_s ? t("connected {d}", { d: fmtDur(c.connected_s) }) : ""].filter(Boolean).join(" · ");
      const action = known ? `<span class="tag">${t("In PrintFarm")}</span>`
        : f ? `<a class="btn primary sm" href="#/printers/new">${icon("plus")}${t("Add")}</a>`
        : `<span class="tag">${t("Not a printer we know")}</span>`;
      return `<div class="todo-item ${known ? "st-ready" : f ? "st-printing" : "st-offline"}"><span class="ti">${icon(known || f ? "printer" : "wifi")}</span>
        <div class="txt"><strong>${title}</strong><span>${esc(sub)}</span></div>${action}</div>`;
    }).join("")}</div></section>`;
}

function howToHtml(st) {
  const ssid = `<b>${esc(st.settings.ssid)}</b>`;
  const row = (brand, text) => `<li><strong>${brand}</strong><span>${text}</span></li>`;
  return `<details class="card pad-lg pn-howto"><summary><h2>${t("How to move a printer to the printer network")}</h2></summary>
    <p class="muted">${t("On the printer's screen, open the Wi-Fi settings, pick {ssid} and type the password. Then:", { ssid })}</p>
    <ul class="pn-brands">
      ${row("Bambu Lab", t("Settings → WLAN. LAN-only mode and the access code stay the same."))}
      ${row("Prusa", t("Settings → Network → Wi-Fi, or put the network in prusa_printer_settings.ini on the USB stick."))}
      ${row("Creality, Elegoo, Anycubic", t("Settings → Network (or Wi-Fi) on the touch screen."))}
      ${row("Klipper", t("On the printer's own computer: its screen, or run sudo nmtui on it."))}
    </ul>
    <p class="hint">${t("PrintFarm knows each printer by its hardware address, so it keeps its name, history and queue. You don't have to add it again.")}</p>
  </details>`;
}

function onHtml(st) {
  const s = st.settings;
  const wifiQr = `WIFI:T:WPA;S:${s.ssid.replace(/([\\;,:"])/g, "\\$1")};P:${s.password.replace(/([\\;,:"])/g, "\\$1")};;`;
  return `<section class="card pad-lg"><div class="pn-on">
      <div style="flex:1;min-width:240px">
        <div class="row" style="gap:.6rem;margin-bottom:.6rem"><span class="badge st-ready">${icon("wifi")}${t("On")}</span>
          <h2 style="margin:0">${esc(s.ssid)}</h2></div>
        <dl class="kv">
          <dt>${t("Password")}</dt><dd><span id="pn-pwv">${"•".repeat(10)}</span>
            <button class="btn ghost sm" id="pn-show">${icon("eye")}${t("Show")}</button>
            <button class="btn ghost sm icon-only" id="pn-copy" title="${t("Copy")}" aria-label="${t("Copy")}">${icon("copy")}</button></dd>
          <dt>${t("Printers get addresses")}</dt><dd>${esc(st.subnet.replace(/\.0\/24$/, ".x"))}</dd>
          <dt>${t("PrintFarm on this network")}</dt><dd>${esc(st.address)}</dd>
          <dt>${t("Country")}</dt><dd>${esc(s.country ? countryName(s.country) : "")}</dd>
        </dl>
      </div>
      <div class="qr-box" title="${t("Scan to join with a phone")}">${qrSvg(wifiQr)}</div>
    </div>
    <label class="toggle-row pn-toggle" style="margin-top:1rem"><span class="ti">${icon("globe")}</span>
      <div><strong>${t("Printers may use the internet")}</strong><p>${s.internet ? t("On: printers can reach the internet (e.g. firmware updates), but never your network.")
        : t("Off: the printers only talk to PrintFarm. Turn on for a while to update Bambu firmware.")}</p></div>
      <span class="switch"><input type="checkbox" id="pn-net-live" ${s.internet ? "checked" : ""}><span></span></span></label>
    <p class="hint" style="margin:.8rem 0 0">${t("Your network can't reach the printers, and the printers can't reach your network. Colleagues use PrintFarm over the cable as before, and remote access (Tailscale, public link) keeps working.")}</p>
  </section>`;
}

// ------------------------------------------------------------------ page
registerPage({
  id: "printer-network", title: "Printer network", icon: "wifi", nav: false, order: 94,
  match: /^printer-network$/,
  render(main) {
    let st = null, alive = true, timer = null;
    const load = async () => {
      try { st = await api("/api/printernet"); } catch (e) { st = { error: e.message, supported: false, reason: "", settings: {} }; }
      if (!alive) return;
      draw();
      if (st.confirm_in) confirmSoon();
      clearTimeout(timer);
      timer = setTimeout(load, st.busy || st.confirm_in ? 2000 : 20000);
    };
    const draft = () => ({
      ssid: $("#pn-ssid", main).value.trim(), password: $("#pn-pw", main).value,
      country: $("#pn-country", main).value, channel: Number($("#pn-ch", main).value), internet: $("#pn-net", main).checked,
    });
    const draw = () => {
      if (!alive || !st) return;
      const head = pageHead(t("Printer network"), t("Give the printers their own Wi-Fi from this Raspberry Pi. The Pi stays on your network by cable, so colleagues reach PrintFarm as before, and the printers are hidden behind it."));
      let body = "";
      if (st.error) body += `<div class="alert ${st.on ? "info" : "warn"}">${icon("alert")}<span style="flex:1">${esc(st.error)}</span>
        <button class="btn ghost sm" id="pn-dismiss">${t("OK")}</button></div>`;
      if (!st.supported) {
        body += `<section class="card pad-lg"><h2>${t("Not available here")}</h2><p class="muted">${esc(st.reason_text || "")}</p>
          ${["no_helper", "no_sudo"].includes(st.reason) ? `<div class="url-row"><code>${esc(st.install_cmd)}</code>
            <button class="btn ghost sm" data-copy="${esc(st.install_cmd)}">${icon("copy")}${t("Copy")}</button></div>
            <p class="hint">${t("Then reload this page. New Raspberry Pi images from PrintFarm have it already.")}</p>` : ""}</section>`;
      } else if (st.busy) {
        body += `<section class="card pad-lg"><div class="row"><span class="spinner"></span><strong>${st.busy === "starting" ? t("Starting the printer network…") : t("Turning the printer network off…")}</strong></div>
          <p class="muted">${t("This takes up to a minute.")}</p></section>`;
      } else if (st.on) {
        if (st.confirm_in) body += `<div class="alert info"><span class="spinner"></span><span>${t("Checking that PrintFarm can still be reached… If not, the printer network turns off by itself in {s} seconds.", { s: st.confirm_in })}</span></div>`;
        if (st.moved?.length) body += `<div class="alert ok">${icon("check")}<span style="flex:1">${st.moved.map((m) => t("{name} moved to the printer network ({ip}).", { name: `<b>${esc(m.name)}</b>`, ip: esc(m.new) })).join("<br>")}</span>
          <button class="btn ghost sm" id="pn-dismiss2">${t("OK")}</button></div>`;
        body += onHtml(st) + clientsHtml(st) + howToHtml(st) +
          `<section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px"><h2>${t("Turn off")}</h2>
            <p class="muted" style="margin:.3rem 0 0">${t("The Pi's Wi-Fi goes back to how it was. Printers on the printer network lose their connection until you move them back.")}</p></div>
            <button class="btn danger-ghost" id="pn-off">${icon("x")}${t("Turn off printer network")}</button></div></section>`;
      } else {
        const ready = st.checks?.cable && st.checks?.via_cable && st.checks?.uplink_ok;
        body += `<section class="card pad-lg"><h2>${t("Before you start")}</h2>${checksHtml(st)}</section>
          <section class="card pad-lg"><h2>${t("The printers' Wi-Fi")}</h2>${formHtml(st)}</section>
          ${warningsHtml(st)}
          <div class="btn-row end"><button class="btn primary lg" id="pn-on" ${ready ? "" : "disabled"}>${icon("wifi")}${t("Turn on printer network")}</button></div>
          <p class="hint" style="text-align:right;margin-top:-.3rem">${t("Safe to try: if this browser can't reach PrintFarm afterwards, it turns off again by itself after two minutes.")}</p>`;
      }
      main.innerHTML = head + `<div class="stack" style="max-width:820px">${mapHtml(st)}${body}</div>`;
      bind();
    };
    const bind = () => {
      const on = (sel, fn) => { const el = $(sel, main); if (el) el.onclick = fn; };
      on("#pn-dismiss", async () => { st = await api("/api/printernet/dismiss", { method: "POST" }); draw(); });
      on("#pn-dismiss2", async () => { st = await api("/api/printernet/dismiss", { method: "POST" }); draw(); });
      on("#pn-new", () => {
        const w = ["print", "layer", "nozzle", "spool", "bed", "fila", "orca", "benchy", "brim", "raft", "vase", "infill"];
        const r = (n) => crypto.getRandomValues(new Uint32Array(1))[0] % n;
        $("#pn-pw", main).value = `${w[r(w.length)]}-${w[r(w.length)]}-${1000 + r(9000)}`;
      });
      on("#pn-on", async () => {
        const d = draft();
        if (!d.country) { $("#pn-country", main).focus(); toast(t("Pick the country you are in."), "err"); return; }
        if (d.password.length < 8) { $("#pn-pw", main).focus(); toast(t("The password needs at least 8 characters."), "err"); return; }
        st = { ...st, busy: "starting" }; draw();
        const r = await act(() => api("/api/printernet/on", { method: "POST", body: d }));
        if (r && r !== true) { st = r; draw(); confirmSoon(); }
        load();
      });
      on("#pn-off", async () => {
        if (!(await confirmModal(t("Turn off the printer network?"), t("Printers on {ssid} lose their connection until you move them back to your normal Wi-Fi.", { ssid: st.settings.ssid }), t("Turn off"), true))) return;
        st = { ...st, busy: "stopping" }; draw();
        const r = await act(() => api("/api/printernet/off", { method: "POST" }), t("Printer network turned off"));
        if (r && r !== true) st = r;
        load();
      });
      on("#pn-refresh", async () => { const r = await act(() => api("/api/printernet/refresh", { method: "POST" })); if (r && r !== true) { st = r; draw(); } });
      on("#pn-show", () => {
        const v = $("#pn-pwv", main);
        const shown = v.dataset.shown === "1";
        v.textContent = shown ? "•".repeat(10) : st.settings.password;
        v.dataset.shown = shown ? "0" : "1";
      });
      on("#pn-copy", async () => { try { await navigator.clipboard.writeText(st.settings.password); toast(t("Copied"), "ok"); } catch { /* shown on screen */ } });
      $$("[data-copy]", main).forEach((b) => b.onclick = async () => { try { await navigator.clipboard.writeText(b.dataset.copy); toast(t("Copied"), "ok"); } catch { /* */ } });
      const live = $("#pn-net-live", main);
      if (live) live.onchange = async () => {
        const r = await act(() => api("/api/printernet/internet", { method: "PUT", body: { internet: live.checked } }),
          live.checked ? t("Printers can reach the internet") : t("Printers no longer reach the internet"));
        if (r && r !== true) { st = r; draw(); } else live.checked = !live.checked;
      };
    };
    const off = onMessage("printernet.update", () => { clearTimeout(timer); timer = setTimeout(load, 300); });
    load();
    return () => { alive = false; clearTimeout(timer); off?.(); };
  },
});

// ------------------------------------------------------------------ Settings card and getting-started note
/** Fill el with the Settings card (nothing when this computer can never do it, e.g. Windows or Docker). */
export async function mountPrinterNetCard(el) {
  let st;
  try { st = await api("/api/printernet"); } catch { return; }
  if (["docker", "unsupported_os"].includes(st.reason)) { el.innerHTML = ""; return; }
  el.innerHTML = `<section class="card pad-lg"><div class="row" style="flex-wrap:wrap"><div style="flex:1;min-width:220px">
    <h2>${t("Printer network")} ${st.on ? `<span class="tag accent">${t("On")}</span>` : ""}</h2>
    <p class="muted" style="margin:.3rem 0 0">${st.on ? t("The printers have their own Wi-Fi, {ssid}, hidden from the rest of the network.", { ssid: `<b>${esc(st.settings.ssid)}</b>` })
      : t("Raspberry Pi with a network cable? Give the printers their own Wi-Fi, hidden from the rest of the network.")}</p></div>
    <a class="btn" href="#/printer-network">${icon("wifi")}${st.on ? t("Open") : t("Set up")}</a></div></section>`;
}

/** One line under the getting-started list while the printer network is possible here and off. */
export function printerNetNote(info) {
  if (!info?.available || info.on) return "";
  return `<p class="gs-note">${icon("wifi")}<span>${t("Raspberry Pi with a network cable? You can give the printers their own Wi-Fi, hidden from the rest of the network.")}
    <a href="#/printer-network">${t("Printer network")}</a></span></p>`;
}
