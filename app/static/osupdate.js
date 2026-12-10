// System updates for the computer Spoolmill runs on (Raspberry Pi OS + the Pi's bootloader firmware, Debian, Ubuntu,
// Fedora): a source for the update icon (updates.js) and a card on Backup & update (mountOsCard, used by pages/system.js).
import "./lang/da/updates.js";
import { registerUpdateSource } from "./updates.js";
import { onMessage } from "./store.js";
import { $, act, api, confirmModal, esc, icon } from "./ui.js";
import { LOCALE, t } from "./i18n.js";

const STEP = {
  start: t("Starting"),
  refresh: t("Downloading the list of updates"),
  install: t("Installing updates"),
  repair: t("Repairing"),
  clean: t("Cleaning up"),
  firmware: t("Updating the bootloader firmware"),
  done: t("Done"),
};

const machine = (s) => s.raspberry_pi ? t("Raspberry Pi") : t("This computer");
const fmtDate = (s) => new Date(s * 1000).toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function summary(s) {
  const parts = [];
  if (s.package_count) parts.push(s.package_count === 1 ? t("1 package") : t("{n} packages", { n: s.package_count }));
  if (s.security_count) parts.push(s.security_count === 1 ? t("1 security update") : t("{n} security updates", { n: s.security_count }));
  if (s.eeprom?.available) parts.push(t("new bootloader firmware"));
  return parts.join(" · ");
}

const busyText = (s) => t("Wait until the printers are done: {names} is printing. System updates are never installed during a print.", { names: s.busy.join(", ") });

async function install(s) {
  const ok = await confirmModal(t("Install system updates?"),
    t("{machine} installs {what}. Spoolmill keeps running while it happens, and it can take 5 to 30 minutes. Do not turn the power off.",
      { machine: machine(s), what: summary(s) }), t("Install"));
  if (!ok) return null;
  return api("/api/osupdate/install", { method: "POST", body: { eeprom: true } });
}

async function reboot(s) {
  const ok = await confirmModal(t("Restart the {machine} now?", { machine: machine(s) }),
    t("Spoolmill is away for about a minute while the computer restarts, then it comes back by itself. The printers are not touched."), t("Restart now"));
  if (!ok) return null;
  const r = await api("/api/osupdate/reboot", { method: "POST" });
  waitForReboot();
  return r;
}

function waitForReboot() {
  const until = Date.now() + 10 * 60 * 1000;
  const tick = async () => {
    try { const r = await fetch("/api/info", { cache: "no-store" }); if (r.ok && Date.now() > until - 9.5 * 60 * 1000) { location.reload(); return; } } catch {}
    if (Date.now() < until) setTimeout(tick, 3000);
  };
  setTimeout(tick, 8000);
}

// ---------------------------------------------------------------- the update icon
let osSupported = false;
registerUpdateSource({
  id: "system", order: 20, icon: "chip",
  title: () => t("System updates"),
  messages: ["osupdate.update"],
  // "Check for updates" in the dialog: only where system updates work here (Linux with the helper)
  check: async () => { if (osSupported) await api("/api/osupdate/check", { method: "POST" }); },
  async load() {
    const s = await api("/api/osupdate");
    osSupported = !!s.supported;
    if (!s.supported) return { count: 0 };
    const items = [];
    if (s.running) {
      items.push({ title: t("Installing system updates…"), detail: STEP[s.progress?.step] || "", href: "#/system", hrefLabel: t("Follow along") });
      return { count: 0, running: true, items };
    }
    if (s.count) items.push({
      title: t("Updates for the {machine}", { machine: machine(s) }), detail: summary(s),
      note: s.busy.length ? busyText(s) : t("Installed while Spoolmill keeps running. Never during a print."),
      href: "#/system", hrefLabel: t("See the list"),
      action: { label: t("Install"), primary: true, disabled: !!s.busy.length, run: () => install(s) },
    });
    if (s.reboot_required) items.push({
      title: t("Restart the {machine} to finish", { machine: machine(s) }),
      detail: t("Some updates (for example the system core or firmware) only take effect after a restart."),
      note: s.busy.length ? t("Wait until the printers are done: {names} is printing. The computer is never restarted during a print.", { names: s.busy.join(", ") }) : "",
      action: { label: t("Restart now"), disabled: !!s.busy.length, run: () => reboot(s) },
    });
    return { count: s.count + (s.reboot_required ? 1 : 0), items };
  },
});

// ---------------------------------------------------------------- card on Backup & update
/** Draws the card into el (kept by the page across redraws) and keeps it live. Returns a cleanup function. */
export function mountOsCard(el) {
  let s = null;
  const load = async () => {
    const r = await api("/api/osupdate").catch(() => null);
    if (!r) return;
    s = r; draw();
  };
  const off = onMessage("osupdate.update", load);
  load();

  function draw() {
    if (!s || s.reason === "not_linux" || s.reason === "docker") { el.innerHTML = ""; return; }
    const head = `<div class="os-head"><span class="os-logo">${icon("chip", "lg")}</span><div><h2>${esc(s.model || machine(s))}</h2>
      <p class="muted">${s.os ? esc(s.os) : t("The computer Spoolmill runs on")}</p></div></div>`;
    let body = "";
    if (!s.supported) {
      body = `<div class="alert info">${icon("info")}<span>${esc(s.reason_text)}${s.install_cmd ? `<pre class="sys-cmd">${esc(s.install_cmd)}</pre>` : ""}</span></div>`;
    } else if (s.running) {
      const log = s.progress?.log || [];
      body = `<div class="os-summary"><div class="row"><span class="spinner sm"></span><strong>${esc(STEP[s.progress?.step] || t("Installing updates"))}</strong></div>
        <p class="hint" style="margin:0">${t("You can close this page; it keeps going. Do not turn the power off.")}</p>
        ${log.length ? `<pre class="os-log">${esc(log.slice(-14).join("\n"))}</pre>` : ""}</div>`;
    } else {
      const parts = [];
      if (s.progress_error) parts.push(`<div class="alert">${icon("alert")}<span>${esc(s.progress_error)}</span></div>
        ${s.progress?.log?.length ? `<details class="os-pkgs"><summary>${t("Show the log")}</summary><pre class="os-log">${esc(s.progress.log.join("\n"))}</pre></details>` : ""}`);
      else if (s.progress?.ok) parts.push(`<div class="alert ok">${icon("check")}<span>${s.progress.changed_count
        ? t("{n} packages were updated.", { n: s.progress.changed_count }) : t("System updates installed.")}</span></div>`);
      if (s.reboot_required) parts.push(`<div class="alert warn">${icon("refresh")}<span>${t("Restart the {machine} to finish", { machine: machine(s) })}.
        <span style="font-weight:500">${t("Some updates (for example the system core or firmware) only take effect after a restart.")}</span></span></div>
        <div class="btn-row"><button class="btn" data-os-reboot ${s.busy.length ? "disabled" : ""}>${icon("refresh")}${t("Restart now")}</button></div>`);
      if (s.checking) parts.push(`<p class="muted"><span class="spinner sm"></span> ${t("Looking for system updates… this can take a minute.")}</p>`);
      else if (s.check_error) parts.push(`<div class="alert warn">${icon("alert")}<span>${esc(s.check_error)}</span></div>
        <div class="btn-row"><button class="btn" data-os-check>${icon("refresh")}${t("Try again")}</button></div>`);
      else if (s.count) {
        const pk = s.packages.slice().sort((a, b) => (b.security - a.security) || a.name.localeCompare(b.name));
        parts.push(`<div class="os-summary"><div class="row"><span class="badge st-printing">${icon("update")}${t("Updates ready")}</span><strong>${esc(summary(s))}</strong></div>
          ${s.eeprom?.available ? `<p class="muted" style="margin:0">${t("Bootloader firmware: {from} → {to}", { from: esc(s.eeprom.current?.text || "?"), to: esc(s.eeprom.latest?.text || "?") })}</p>` : ""}
          ${pk.length ? `<details class="os-pkgs"><summary>${t("Show the packages")}</summary><ul>${pk.map((p) => `<li><code>${esc(p.name)}</code> ${esc(p.to)}${p.security ? ` <span class="sec">${t("security")}</span>` : ""}</li>`).join("")}
            ${s.package_count > pk.length ? `<li>${t("…and {n} more.", { n: s.package_count - pk.length })}</li>` : ""}</ul></details>` : ""}
          ${s.busy.length ? `<div class="alert warn">${icon("clock")}<span>${esc(busyText(s))}</span></div>` : ""}
          <div class="btn-row"><button class="btn primary" data-os-install ${s.busy.length ? "disabled" : ""}>${icon("download")}${t("Install")}</button>
            <button class="btn ghost sm" data-os-check>${icon("refresh")}${t("Check again")}</button></div>
          <p class="hint" style="margin:0">${t("Installed while Spoolmill keeps running. Never during a print.")}</p></div>`);
      } else if (s.checked_at) parts.push(`<div class="alert ok">${icon("check")}<span>${t("The system is up to date.")} <span style="font-weight:500">${t("Checked {when}.", { when: esc(fmtDate(s.checked_at)) })}</span></span></div>
        <div class="btn-row"><button class="btn ghost sm" data-os-check>${icon("refresh")}${t("Check again")}</button></div>`);
      else parts.push(`<div class="btn-row"><button class="btn" data-os-check>${icon("refresh")}${t("Check for system updates")}</button></div>`);
      body = parts.join("");
    }
    const auto = s.supported ? `<label class="sys-inline"><span class="switch"><input type="checkbox" data-os-auto ${s.auto_check ? "checked" : ""}><span></span></span>
      ${t("Look every day")}</label>` : "";
    el.innerHTML = `<section class="card pad-lg"><div class="section-head" style="margin:0 0 1rem"><h2>${t("System updates")}</h2><span class="spacer"></span>${auto}</div>${head}${body}</section>`;
    bind();
  }

  return off;

  function bind() {
    el.querySelectorAll("[data-os-check]").forEach((b) => b.onclick = async () => {
      s.checking = true; draw();
      const r = await act(() => api("/api/osupdate/check", { method: "POST" }));
      if (r) s = r; else s.checking = false;
      draw();
    });
    $("[data-os-install]", el)?.addEventListener("click", async () => {
      const r = await act(() => install(s));
      if (r) { s = r; draw(); }
    });
    $("[data-os-reboot]", el)?.addEventListener("click", () => act(() => reboot(s)));
    $("[data-os-auto]", el)?.addEventListener("change", async (e) => {
      const r = await act(() => api("/api/osupdate/settings", { method: "PUT", body: { auto_check: e.target.checked } }), t("Saved"));
      if (r) { s = r; draw(); }
    });
  }
}
