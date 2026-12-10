// Printer firmware: which version each printer runs, newer versions and updating where it is safe.
// Page #/firmware, a printer window section, a card line, a dashboard notice and a source for the
// top-bar update icon (updates.js, when it is there). API: /api/firmware/...
import "../lang/da/firmware.js";
import { registerPage } from "../router.js";
import { registerDashboardSection, registerPrinterCardNote, registerPrinterSection } from "../extensions.js";
import { LOCALE, t } from "../i18n.js";
import { $, $$, act, api, confirmModal, emptyState, esc, icon, pageHead, toast } from "../ui.js";
import { moduleOn, onMessage, store, subscribe } from "../store.js";
import { EVENT_LABEL } from "./notify.js";
import { closeModal, openModal } from "../modal.js";
import { printerThumb } from "../pictures.js";

EVENT_LABEL.firmware_available = [t("Firmware update available"), t("When a printer has newer firmware.")];
EVENT_LABEL.firmware_updated = [t("Firmware update finished"), t("When Spoolmill has updated a printer, or the update failed.")];

let ov = null;            // last GET /api/firmware
let loading = null;
const listeners = new Set();

function load() {
  if (loading) return loading;
  loading = api("/api/firmware").then((d) => { ov = d; listeners.forEach((fn) => fn()); })
    .catch(() => {}).finally(() => { loading = null; });
  return loading;
}
let lt = null;
onMessage("firmware.update", () => { if (!listeners.size) return; clearTimeout(lt); lt = setTimeout(load, 300); });

const byId = (pid) => ov?.printers.find((p) => p.printer_id === pid);

// ---------------------------------------------------------------- texts
const BRAND = { bambu: "Bambu Lab", moonraker: "Klipper", octoprint: "OctoPrint", prusalink: "Prusa", elegoo: "Elegoo",
  creality: "Creality", anycubic: "Anycubic", simulator: t("Demo printer") };

const SCREEN = {
  elegoo: "On the printer: <b>Settings → About → Check for updates</b>.",
  creality: "On the printer: <b>Settings → System → Update</b>, or in Creality Print.",
  anycubic: "On the printer: <b>Settings → About → Firmware update</b>, or in the Anycubic app.",
};

const ago = (ts) => {
  if (!ts) return t("never");
  const m = Math.round((Date.now() / 1000 - ts) / 60);
  if (m < 1) return t("just now");
  if (m < 60) return t("{n} min ago", { n: m });
  const h = Math.round(m / 60);
  if (h < 24) return t("{n} h ago", { n: h });
  return new Date(ts * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
};

function errorText(p) {
  switch (p.error) {
    case "offline": return t("Offline");
    case "unsupported": return t("Doesn't report its version");
    case "timeout": return t("No answer");
    case "printer": return p.message || t("No answer");
    case "never": return t("Not checked yet");
    default: return "";
  }
}

const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
const busyAny = (p) => p.job?.state === "running" || p.copy?.state === "running";

// ---------------------------------------------------------------- one printer: table rows
function newestCell(c, p) {
  if (c.packages && !c.version) return `<span class="fw-new">${t("{n} packages", { n: c.packages })}</span>`;
  if (c.update && c.latest) return `<span class="fw-new">${esc(c.latest)}</span>`;
  if (c.update) return `<span class="fw-new">${t("Newer version")}</span>`;
  if (c.update === false) return `<span class="faint">${t("Up to date")}</span>`;
  return `<span class="faint">${p.checks_online ? t("Printer checks itself") : "–"}</span>`;
}

function actionCell(p) {
  const ups = p.components.filter((c) => c.update);
  if (p.job?.state === "running") return `<span class="fw-run"><span class="spinner"></span>${t("Updating")}</span>`;
  if (p.copy?.state === "running") return `<span class="fw-run"><span class="spinner"></span>${t("Copying")}</span>`;
  if (p.method === "printfarm") {
    const can = p.components.filter((c) => c.can_install);
    if (!can.length) return "";
    if (p.printing) return `<span class="faint">${t("After the print")}</span>`;
    return `<button class="btn sm primary" data-upd="${p.printer_id}">${t("Update")}</button>`;
  }
  if (p.method === "storage" || p.method === "screen") {
    if (!ups.length && p.method === "storage") return "";
    return `<button class="btn sm${ups.length ? "" : " ghost"}" data-how="${p.printer_id}">${t("How to update")}</button>`;
  }
  return "";
}

function noteRow(p) {
  const j = p.job, c = p.copy, n = [];
  if (j?.state === "running") n.push(t("Don't turn the printer off. It may restart."));
  if (j?.state === "failed") n.push(`<span class="fw-bad">${t("Update failed")}</span>${j.message ? `: ${esc(j.message)}` : ""}`);
  if (j?.state === "done" && Date.now() / 1000 - (j.ended_at || 0) < 3600) n.push(t("Updated at {time}", { time: hhmm(j.ended_at) }));
  if (c?.state === "done" && Date.now() / 1000 - (c.ended_at || 0) < 6 * 3600) {
    n.push(t("{file} is on the printer.", { file: esc(c.file) }) + " " + (p.kind === "prusalink"
      ? t("Restart the printer and choose Yes.") : t("Start it on the printer: Settings → Firmware → Update.")));
  }
  if (c?.state === "failed") n.push(`<span class="fw-bad">${esc(c.message)}</span>`);
  const net = p.internet;
  if (net && !net.on && (p.method === "printfarm" || p.method === "screen")) {
    n.push(`${t("No internet on the printer network.")} <button class="link-btn" data-net="30">${t("Allow for 30 min")}</button>`);
  }
  return n.length ? `<tr class="fw-noterow"><td colspan="4">${n.join(" · ")}</td></tr>` : "";
}

function printerRows(p) {
  const act = actionCell(p);
  const head = `<tr class="fw-ph"><td colspan="3">${printerThumb(p.printer_id)}<strong>${esc(p.name)}</strong>
    <span class="faint">${esc([BRAND[p.kind] || p.kind, p.model].filter(Boolean).join(" · "))}</span>
    ${act ? `<span class="fw-act-m">${act}</span>` : ""}</td>
    <td class="fw-act">${act}</td></tr>`;
  const rows = p.components.length ? p.components.map((c) => `<tr class="fw-c"><td>${esc(t(c.name))}</td>
      <td class="num">${esc(c.version || "–")}</td><td class="num">${newestCell(c, p)}</td><td></td></tr>`).join("")
    : `<tr class="fw-c"><td colspan="4" class="faint">${esc(errorText(p))}</td></tr>`;
  return head + rows + noteRow(p);
}

// ---------------------------------------------------------------- how to update (dialog)
function howHtml(p) {
  const latest = p.latest || {};
  const busy = busyAny(p) || p.printing;
  const fileBtn = (accept = "") => `<label class="btn sm${busy ? " disabled" : ""}">${icon("upload")}${t("Choose file…")}
    <input type="file" ${accept} data-file="${p.printer_id}" hidden${busy ? " disabled" : ""}></label>`;
  let body = "";
  if (p.kind === "bambu") {
    const where = p.links.storage === "usb" ? t("USB stick") : t("SD card");
    body = `<ol class="fw-steps">
      <li>${t("Download the offline update for your model.")} <a href="${esc(p.links.download_url)}" target="_blank" rel="noopener">bambulab.com ↗</a></li>
      <li>${t("Copy it to the printer's {where} (don't unzip it):", { where })}<div style="margin-top:.4rem">${fileBtn()}</div></li>
      <li>${t("On the printer: <b>Settings → Firmware → Update</b>. Takes 10-20 minutes.")}</li></ol>
      <p class="faint">${t("Bambu printers in LAN mode can't update over the network.")}</p>`;
  } else if (p.kind === "prusalink") {
    body = `<ol class="fw-steps">
      <li>${latest.file_url ? `<button class="btn sm primary" data-fetch="${p.printer_id}"${busy ? " disabled" : ""}>${t("Copy {v} to the USB stick", { v: esc(latest.version) })}</button>`
        : `${t("Download the .bbf file.")} <a href="${esc(p.links.notes_url)}" target="_blank" rel="noopener">GitHub ↗</a><div style="margin-top:.4rem">${fileBtn('accept=".bbf"')}</div>`}</li>
      <li>${t("Restart the printer and choose Yes.")}</li></ol>`;
  } else if (p.method === "screen") {
    body = `<p>${t(SCREEN[p.kind] || "Update it on the printer itself.")}</p>`
      + (p.internet && !p.internet.on ? `<p class="faint">${t("The printer needs internet for this.")}</p>` : "");
  }
  return `<h2>${esc(p.name)}</h2>${body}
    <div class="btn-row end" style="margin-top:1rem">
      ${p.method === "storage" && p.components.some((c) => c.update) ? `<button class="btn ghost" data-skip="${p.printer_id}" data-v="${esc((p.components.find((c) => c.update) || {}).latest || "")}">${t("Skip this version")}</button>` : ""}
      <button class="btn" data-close>${t("Close")}</button></div>`;
}

function openHow(pid) {
  const p = byId(pid);
  if (!p) return;
  const m = openModal(howHtml(p));
  bindActions(m);
  $("[data-close]", m).onclick = closeModal;
}

// ---------------------------------------------------------------- actions
async function doUpdate(pid) {
  const p = byId(pid);
  if (!p) return;
  const can = p.components.filter((c) => c.can_install);
  const list = can.map((c) => `${t(c.name)}${c.latest ? ` ${c.latest}` : ""}`).join(", ");
  const ok = await confirmModal(t("Update {name}?", { name: p.name }),
    t("{list}. The printer can't print meanwhile and may restart. Don't turn it off.", { list }), t("Update"));
  if (!ok) return;
  if (await act(() => api(`/api/firmware/printers/${pid}/update`, { method: "POST", body: { ids: can.map((c) => c.id) } }), t("Update started"))) load();
}

async function sendFile(pid, input) {
  const f = input.files?.[0];
  input.value = "";
  if (!f) return;
  closeModal();
  const fd = new FormData();
  fd.append("file", f);
  toast(t("Copying {file}…", { file: f.name }));
  if (await act(() => api(`/api/firmware/printers/${pid}/file`, { method: "POST", body: fd }), t("Copied"))) load();
}

function bindActions(el) {
  $$("[data-upd]", el).forEach((b) => b.onclick = () => doUpdate(+b.dataset.upd));
  $$("[data-how]", el).forEach((b) => b.onclick = () => openHow(+b.dataset.how));
  $$("[data-file]", el).forEach((i) => i.onchange = () => sendFile(+i.dataset.file, i));
  $$("[data-fetch]", el).forEach((b) => b.onclick = async () => {
    b.disabled = true;
    closeModal();
    toast(t("Downloading and copying…"));
    if (await act(() => api(`/api/firmware/printers/${b.dataset.fetch}/fetch-file`, { method: "POST" }), t("Copied"))) load();
  });
  $$("[data-skip]", el).forEach((b) => b.onclick = () => { closeModal(); act(() => api(`/api/firmware/printers/${b.dataset.skip}/dismiss`, { method: "POST", body: { version: b.dataset.v } })).then(load); });
  $$("[data-net]", el).forEach((b) => b.onclick = async () => {
    const ok = await confirmModal(t("Internet for the printers?"),
      t("Printers on the printer network can reach the internet for {n} minutes. They still can't reach your other devices.", { n: b.dataset.net }), t("Allow"));
    if (ok && await act(() => api("/api/firmware/internet", { method: "POST", body: { minutes: +b.dataset.net } }))) load();
  });
  $$("[data-netoff]", el).forEach((b) => b.onclick = () => act(() => api("/api/firmware/internet", { method: "POST", body: { minutes: 0 } })).then(load));
}

// ---------------------------------------------------------------- page
registerPage({
  // Not in the menu: reached from the update icon (always there, with "Printer firmware") and from Settings.
  id: "firmware", owner: true, title: "Firmware", icon: "download", order: 57, module: "firmware", nav: false,
  match: /^firmware$/,
  render(main) {
    main.innerHTML = pageHead(t("Firmware"), t("Never installed without you, never during a print."),
      `<a class="btn ghost" href="#/settings">${icon("back")}${t("Settings")}</a><button class="btn" id="fwcheck">${icon("refresh")}${t("Check now")}</button>`)
      + `<div id="fwbody"><div class="empty"><span class="spinner"></span></div></div>`;
    $("#fwcheck", main).onclick = async (e) => {
      const b = e.currentTarget; b.disabled = true;
      const r = await act(() => api("/api/firmware/check", { method: "POST", body: {} }));
      if (r) { ov = r; draw(); }
      b.disabled = false;
    };
    const draw = () => { if ($("#fwbody")) drawPage($("#fwbody")); };
    listeners.add(draw);
    let last = "";
    const unsub = subscribe(() => {
      const key = JSON.stringify([...store.printers.values()].map((p) => [p.id, p.state?.status, p.firmware?.updating]));
      if (key !== last) { last = key; load(); }
    });
    load();
    return () => { listeners.delete(draw); unsub(); };
  },
});

function drawPage(el) {
  if (!ov) return;
  const ps = ov.printers;
  if (!ps.length) {
    el.innerHTML = emptyState({ art: "download", title: t("No printers yet"),
      actions: `<a class="btn primary" href="#/printers/new">${icon("plus")}${t("Add printer")}</a>` });
    return;
  }
  const net = ov.internet;
  const last = Math.max(0, ...ps.map((p) => p.checked_at || 0));
  const order = [...ps.filter((p) => p.updates), ...ps.filter((p) => !p.updates)];
  el.innerHTML = `
    ${net?.on && net.until ? `<div class="alert info" style="margin-bottom:1rem">${icon("globe")}<span>${t("Printers have internet until {time}.", { time: hhmm(net.until) })}</span>
      <button class="btn sm" data-netoff>${t("Turn off now")}</button></div>` : ""}
    <div class="panel table-wrap"><table class="fw-table"><thead><tr><th>${t("Part")}</th>
      <th class="num">${t("Installed")}</th><th class="num">${t("Newest")}</th><th></th></tr></thead>
      <tbody>${order.map(printerRows).join("")}</tbody></table></div>
    <div class="row fw-foot">
      <span class="faint">${last ? t("Checked {when}", { when: ago(last) }) : ""}</span><span class="spacer"></span>
      <label class="row" style="gap:.5rem"><span class="switch"><input type="checkbox" id="fwauto" ${ov.auto_check ? "checked" : ""}><span></span></span>
        <span>${t("Check every day")}</span></label></div>
    ${ov.log.length ? `<div class="section-head" style="margin-top:2rem"><h2>${t("Log")}</h2></div>
      <div class="panel table-wrap"><table><thead><tr><th>${t("When")}</th><th>${t("Printer")}</th><th>${t("What")}</th><th class="num">${t("Version")}</th><th></th></tr></thead>
      <tbody>${ov.log.map((r) => `<tr><td>${new Date(r.at * 1000).toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</td>
        <td>${esc(r.name)}</td><td>${esc(t(r.what))}</td><td class="num">${esc([r.from, r.to].filter(Boolean).join(" → "))}</td>
        <td>${r.ok ? t("OK") : `<span class="fw-bad" title="${esc(r.message)}">${t("Failed")}</span>`}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  bindActions(el);
  $("#fwauto", el).onchange = (e) => act(() => api("/api/firmware/settings", { method: "PUT", body: { auto_check: e.target.checked } }), t("Saved"));
}

// ---------------------------------------------------------------- printer window, card, dashboard
registerPrinterSection({
  id: "firmware", owner: true, order: 60, module: "firmware",
  render(p) {
    const f = p.firmware;
    if (!f?.updating) return "";
    return `<div class="dsec"><h3>${t("Firmware")}</h3>
      <p style="margin:0"><span class="spinner"></span> ${t("Updating firmware")}. ${t("Don't turn the printer off. It may restart.")}</p></div>`;
  },
});

// the version is one quiet line in the printer window's "Printer" section
registerPrinterSection({
  id: "firmware-fact", order: 60, module: "firmware", slot: "facts",
  render(p) {
    const f = p.firmware;
    if (!f || f.updating) return "";
    return `<dt>${t("Firmware")}</dt><dd><a href="#/firmware" class="fw-fact">${f.version ? esc(f.version) : t("Not checked yet.")}${f.updates
      ? ` · <span class="fw-new">${f.latest ? t("{v} is out", { v: esc(f.latest) }) : t("Newer version")}</span>` : ""}</a></dd>`;
  },
});

registerPrinterCardNote({
  id: "firmware", owner: true, order: 40, module: "firmware",
  render(p) {
    const f = p.firmware;
    if (!f) return "";
    if (f.updating) return `<div class="q-cardnext">${icon("download")}<span><b>${t("Updating firmware")}</b></span></div>`;
    if (f.updates) return `<div class="q-cardnext">${icon("download")}<span>${t("Firmware update")}${f.latest ? `: <b>${esc(f.latest)}</b>` : ""}</span></div>`;
    return "";
  },
});

registerDashboardSection({
  id: "firmware", owner: true, order: 18, module: "firmware",
  render(el) {
    const draw = () => {
      if (!el.isConnected) return;
      const ps = [...store.printers.values()].filter((p) => p.firmware?.updates || p.firmware?.updating);
      if (!ps.length) { el.innerHTML = ""; return; }
      const running = ps.some((p) => p.firmware.updating);
      el.innerHTML = `<div class="panel todo"><div class="todo-item"><span class="ti">${icon("download")}</span>
        <div class="txt"><strong>${running ? t("Updating firmware") : t("Firmware updates")}</strong><span>${esc(ps.map((p) => p.name).join(", "))}</span></div>
        <a class="btn sm" href="#/firmware">${t("Open")}</a></div></div>`;
    };
    let last = "";
    const unsub = subscribe(() => {
      const key = JSON.stringify([...store.printers.values()].map((p) => p.firmware));
      if (key !== last) { last = key; draw(); }
    });
    draw();
    return unsub;
  },
});

// ---------------------------------------------------------------- top-bar update icon (updates.js), when present
import("../updates.js").then(({ registerUpdateSource }) => registerUpdateSource?.({
  id: "firmware", owner: true, order: 30, module: "firmware", messages: ["firmware.update"],
  load: async () => {
    if (!moduleOn("firmware")) return { count: 0, items: [] };
    const s = await api("/api/firmware/summary");
    return {
      count: s.updates,
      items: s.items.map((i) => ({ title: t("{name}: {what} {from} → {to}", { name: i.name, what: t(i.component), from: i.version || "?", to: i.latest }), href: i.href })),
    };
  },
})).catch(() => {});
