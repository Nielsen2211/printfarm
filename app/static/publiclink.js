// Public link: open Spoolmill from anywhere with Tailscale Funnel (recommended) or a Cloudflare Tunnel.
// mountPublicLink(el, {compact}) draws the whole section and keeps it live; used by Settings → Access,
// the setup wizard and a dashboard to-do when the owner still has to log in or allow something.
import "./lang/da/publiclink.js";
import { $, $$, act, api, esc, icon } from "./ui.js";
import { t } from "./i18n.js";
import { moduleOn, onMessage } from "./store.js";
import { registerSetupStep } from "./setup.js";
import { registerDashboardSection } from "./extensions.js";
import { auth } from "./auth.js";
import { qrSvg } from "./qr.js";
import { EVENT_LABEL } from "./pages/notify.js";

EVENT_LABEL.public_link_changed = [t("New public link"), t("When the temporary Cloudflare link changes after a restart.")];

const BUSY = ["installing", "starting", "login", "approve"];

async function copy(text) {
  try { await navigator.clipboard.writeText(text); } catch { /* shown on screen anyway */ }
}

export function mountPublicLink(el, { compact = false } = {}) {
  let st = null, alive = true, picking = null, timer = null;
  const cfDraft = { mode: "domain", hostname: "", token: "" };

  const load = async () => {
    try { st = await api("/api/publiclink"); } catch { st = null; }
    if (!alive) return;
    if (st && picking === null && st.provider === "cloudflare") {
      cfDraft.mode = st.cloudflare.mode;
      cfDraft.hostname = cfDraft.hostname || st.cloudflare.hostname;
    }
    draw();
    clearTimeout(timer);
    if (st && BUSY.includes(st.phase)) timer = setTimeout(load, 3000);  // in case a live message is missed
  };

  const start = (provider, extra = {}) => act(async () => {
    st = await api("/api/publiclink/start", { method: "POST", body: { provider, ...extra } });
    picking = null;
    draw();
    load();
  });

  // ------------------------------------------------------------ the two choices
  const choices = () => {
    const sel = picking || st.provider;
    const card = (id, ic, title, text, tag = "") => `<button class="choice" data-pl="${id}" aria-pressed="${sel === id}" ${st.auth ? "" : "disabled"}>
        <span class="check">${icon("check")}</span><span class="choice-icon">${icon(ic)}</span>
        <strong>${title}${tag ? ` <span class="tag accent">${tag}</span>` : ""}</strong><p>${text}</p></button>`;
    return `<div class="choices pl-choices">
      ${card("tailscale", "globe", "Tailscale Funnel",
        t("Free fixed link like spoolmill.xxx.ts.net. Easiest, and best for most people."), t("Recommended"))}
      ${card("cloudflare", "building", "Cloudflare Tunnel",
        t("Best if you have your own domain, e.g. print.company.com. Without a domain the free link changes when Spoolmill restarts."))}
    </div>`;
  };

  const cfForm = () => {
    const m = cfDraft.mode;
    const opt = (id, title, text) => `<label class="pl-opt"><input type="radio" name="pl-cf" value="${id}" ${m === id ? "checked" : ""}>
      <span><strong>${title}</strong><span class="hint">${text}</span></span></label>`;
    return `<div class="pl-cf form">
      ${opt("domain", t("I have a domain on Cloudflare"), t("You log in to Cloudflare once and pick the domain. Spoolmill does the rest."))}
      ${m === "domain" || m === "token" ? `<div class="field pl-indent"><label for="pl-host">${t("Address for Spoolmill")}</label>
        <input id="pl-host" placeholder="print.company.com" value="${esc(cfDraft.hostname)}" autocomplete="off" spellcheck="false"></div>` : ""}
      ${m === "token" ? `<div class="field pl-indent"><label for="pl-token">${t("Tunnel token")}</label>
        <input id="pl-token" type="password" autocomplete="off" placeholder="${st.cloudflare.has_token ? t("Saved. Paste a new one to change it.") : "eyJhIjoi…"}">
        <span class="hint">${t("In Cloudflare: Zero Trust → Networks → Tunnels → Create a tunnel. Point the public hostname to {origin}.", { origin: `<code>http://localhost:${esc(st.port)}</code>` })}</span></div>` : ""}
      ${opt("quick", t("No domain: a free temporary link"), t("Works right away. The link changes when Spoolmill or the computer restarts."))}
      ${opt("token", t("I already made a tunnel in Cloudflare"), t("Paste its token."))}
      <div class="btn-row end"><button class="btn ghost" id="pl-cancel">${t("Cancel")}</button>
        <button class="btn primary" id="pl-cf-go">${icon("globe")}${t("Start")}</button></div></div>`;
  };

  // ------------------------------------------------------------ status
  const name = () => (st.provider === "cloudflare" ? "Cloudflare" : "Tailscale");
  const status = () => {
    const p = st.phase;
    if (p === "installing") {
      return `<div class="pl-busy"><span class="spinner"></span><div><strong>${t("Installing {name}…", { name: name() })}</strong>
        <div class="pl-bar"><i style="width:${Math.max(4, st.progress)}%"></i></div></div></div>`;
    }
    if (p === "starting") return `<div class="pl-busy"><span class="spinner"></span><strong>${t("Starting {name}…", { name: name() })}</strong></div>`;
    if (p === "login") {
      return `<div class="pl-step"><span class="pl-num">1</span><div>
        <strong>${t("Log in to {name}", { name: name() })}</strong>
        <p class="muted">${st.provider === "cloudflare" ? t("Choose the domain Spoolmill should use. Then come back here.")
          : t("Use Google, Microsoft, Apple or GitHub. It's free. Then come back here.")}</p>
        <a class="btn primary" href="${esc(st.login_url)}" target="_blank" rel="noopener">${icon("logout")}${t("Log in to {name}", { name: name() })}</a>
        <p class="hint">${t("This page updates by itself when you are done.")}</p></div></div>`;
    }
    if (p === "approve") {
      return `<div class="pl-step"><span class="pl-num">2</span><div>
        <strong>${t("Allow public links")}</strong>
        <p class="muted">${t("Tailscale asks once if this computer may have a public link. Press Enable, then come back here.")}</p>
        <a class="btn primary" href="${esc(st.approve_url)}" target="_blank" rel="noopener">${icon("check")}${t("Allow in Tailscale")}</a>
        <p class="hint">${t("This page updates by itself when you are done.")}</p></div></div>`;
    }
    if (p === "error") {
      return `<div class="alert warn">${icon("alert")}<span>${esc(st.error)}</span></div>
        ${st.detail ? `<details class="pl-detail"><summary>${t("Details")}</summary><pre>${esc(st.detail)}</pre></details>` : ""}
        <div class="btn-row" style="margin-top:.8rem"><button class="btn primary" id="pl-retry">${icon("refresh")}${t("Try again")}</button>
        <button class="btn ghost" id="pl-off">${t("Turn off")}</button></div>`;
    }
    if (p === "on") {
      const quick = st.provider === "cloudflare" && st.cloudflare.mode === "quick";
      return `<div class="away-ready">${st.url && !compact ? `<div class="qr-box">${qrSvg(st.url, { label: st.url })}</div>` : ""}<div style="flex:1;min-width:0">
        <div class="alert ok">${icon("check")}<span>${t("Spoolmill is online. Open this link on any phone or computer and log in:")}</span></div>
        ${st.url ? `<div class="url-row" style="margin-top:.8rem"><code>${esc(st.url)}</code>
          <button class="btn sm" data-plcopy="${esc(st.url)}">${icon("copy")}${t("Copy")}</button>
          <a class="btn sm ghost" href="${esc(st.url)}" target="_blank" rel="noopener">${t("Open")}</a></div>`
          : `<p class="muted">${t("Connected. The address is the public hostname you set in Cloudflare.")}</p>`}
        ${quick ? `<p class="hint">${t("This link changes when Spoolmill restarts.")} ${moduleOn("notify") ? t("Your phone notifications then send the new one.") : ""}</p>` : ""}
        <div class="btn-row" style="margin-top:.8rem"><button class="btn ghost sm" id="pl-off">${icon("x")}${t("Turn off the link")}</button></div>
      </div></div>`;
    }
    return "";
  };

  // ------------------------------------------------------------ draw
  function draw() {
    if (!alive) return;
    if (!st) { el.innerHTML = ""; return; }
    const off = st.phase === "off" && !st.provider;
    const locked = !st.auth && off;  // without login: only say so, no choices to look at yet
    const showChoices = (off || picking) && !locked;
    const head = compact ? "" : `<div class="row" style="gap:1rem;align-items:flex-start"><span class="big-ico ${st.phase === "on" ? "ok" : ""}">${icon("globe")}</span>
        <div style="flex:1"><h2>${t("Open Spoolmill from anywhere")}</h2>
        <p class="muted" style="margin:.3rem 0 0">${t("A link that works on any phone. Nothing to set up on your router.")}</p></div></div>`;
    const loginFirst = !st.auth ? `<div class="alert warn" style="margin-top:1rem">${icon("lock")}<span>${t("Turn on login first. Anyone with the link could otherwise control your printers.")}</span></div>` : "";
    const cantInstall = showChoices && !st.can_install && !(st.installed.tailscale || st.installed.cloudflared)
      ? `<p class="hint">${t("Spoolmill installs the programs by itself on Linux, e.g. a Raspberry Pi. On this computer, install Tailscale or cloudflared first.")}</p>` : "";
    const forget = off && (st.tailscale.logged_in || st.cloudflare.logged_in) && !compact
      ? `<p class="hint" style="margin:.8rem 0 0">${t("Want to use another account?")} <button class="linkish" id="pl-forget">${t("Log out of Tailscale and Cloudflare here")}</button></p>` : "";
    el.innerHTML = `${head}${loginFirst}
      <div style="margin-top:${compact ? 0 : 1}rem">${showChoices ? choices() : ""}${picking === "cloudflare" ? cfForm() : ""}${cantInstall}
        ${(!showChoices && !locked) || picking === "tailscale" ? `<div class="pl-status">${status()}</div>` : ""}</div>
      ${!showChoices && !locked && st.phase !== "on" ? `<p class="hint" style="margin-top:.8rem"><button class="linkish" id="pl-change" style="margin:0">${t("Choose another way")}</button></p>` : ""}
      ${st.phase === "on" && !compact ? `<p class="hint" style="margin:.8rem 0 0"><button class="linkish" id="pl-change" style="margin:0">${t("Choose another way")}</button></p>` : ""}
      ${picking === "pick" ? `<p class="hint" style="margin-top:.8rem"><button class="linkish" id="pl-cancel" style="margin:0">${t("Cancel")}</button></p>` : ""}
      ${forget}`;
    bind();
  }

  function bind() {
    $$("[data-pl]", el).forEach((b) => b.onclick = () => {
      const id = b.dataset.pl;
      if (id === "tailscale") { picking = null; start("tailscale"); return; }
      picking = "cloudflare";
      draw();
      $("#pl-host", el)?.focus();
    });
    $$("input[name=pl-cf]", el).forEach((r) => r.onchange = () => {
      cfDraft.hostname = $("#pl-host", el)?.value ?? cfDraft.hostname;
      cfDraft.mode = r.value;
      draw();
    });
    if ($("#pl-host", el)) $("#pl-host", el).oninput = (e) => { cfDraft.hostname = e.target.value; };
    if ($("#pl-cancel", el)) $("#pl-cancel", el).onclick = () => { picking = null; draw(); };
    if ($("#pl-cf-go", el)) $("#pl-cf-go", el).onclick = () => start("cloudflare", {
      mode: cfDraft.mode, hostname: cfDraft.mode === "quick" ? "" : ($("#pl-host", el)?.value || "").trim(),
      token: ($("#pl-token", el)?.value || "").trim() });
    if ($("#pl-retry", el)) $("#pl-retry", el).onclick = () => (st.provider === "cloudflare"
      ? start("cloudflare", { mode: st.cloudflare.mode, hostname: st.cloudflare.hostname }) : start("tailscale"));
    $$("#pl-off", el).forEach((b) => b.onclick = () => act(async () => {
      st = await api("/api/publiclink/stop", { method: "POST" }); picking = null; draw();
    }, t("Spoolmill is no longer on the internet")));
    if ($("#pl-change", el)) $("#pl-change", el).onclick = () => { picking = st.provider || "tailscale"; if (picking === "tailscale") picking = "pick"; draw(); };
    if ($("#pl-forget", el)) $("#pl-forget", el).onclick = () => act(async () => {
      st = await api("/api/publiclink/forget", { method: "POST" }); draw();
    }, t("Logged out"));
    $$("[data-plcopy]", el).forEach((b) => b.onclick = () => act(() => copy(b.dataset.plcopy), t("Copied")));
  }

  const off = onMessage("publiclink.update", () => load());
  el.innerHTML = `<div class="spinner"></div>`;
  load();
  return () => { alive = false; clearTimeout(timer); off(); };
}

// ---------------------------------------------------------------- setup wizard
registerSetupStep({
  id: "publiclink", order: 27,
  when: () => auth.enabled,
  title: "Open Spoolmill from anywhere?",
  lead: "Get a link for your phone, also away from home. Pick one, or skip and do it later under Settings → Access.",
  render(el) {
    el.innerHTML = `<div class="card pad-lg" id="pl-wz"></div>`;
    const stop = mountPublicLink($("#pl-wz", el), { compact: true });
    return { canSkip: true, save: async () => stop() };
  },
});

// ---------------------------------------------------------------- dashboard to-do
registerDashboardSection({
  id: "publiclink", owner: true, order: 2,
  render(el) {
    let alive = true;
    const draw = async () => {
      const st = await api("/api/publiclink").catch(() => null);
      if (!alive) return;
      if (!st || !st.provider || !["login", "approve", "error"].includes(st.phase)) { el.innerHTML = ""; return; }
      const what = st.phase === "error" ? t("Your public link stopped: {why}", { why: esc(st.error) })
        : st.phase === "approve" ? t("Tailscale asks you to allow public links.")
        : t("Log in to {name} to finish your public link.", { name: st.provider === "cloudflare" ? "Cloudflare" : "Tailscale" });
      el.innerHTML = `<div class="nudge card">${icon("globe")}<div class="txt"><strong>${t("Open Spoolmill from anywhere")}</strong>
        <span>${what}</span></div><div class="btn-row"><a class="btn primary sm" href="#/access">${t("Finish setting up")}</a></div></div>`;
    };
    const off = onMessage("publiclink.update", draw);
    draw();
    return () => { alive = false; off(); };
  },
});
