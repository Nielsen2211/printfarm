// Printer firmware: which version each printer runs, newer versions and updating where it is safe.
// Page #/firmware, a printer window section, a card line, a dashboard notice and a source for the
// top-bar update icon (updates.js, when it is there). API: /api/firmware/...
import "../lang/da/firmware.js";
import { registerPage } from "../router.js";
import { registerDashboardSection, registerPrinterCardNote, registerPrinterSection } from "../extensions.js";
import { LOCALE, t } from "../i18n.js";
import { $, $$, act, api, confirmModal, emptyState, esc, icon, pageHead, toast } from "../ui.js";
import { moduleOn, onMessage, profile, store, subscribe } from "../store.js";
import { EVENT_LABEL } from "./notify.js";

EVENT_LABEL.firmware_available = [t("Firmware update available"), t("When a printer has newer firmware.")];
EVENT_LABEL.firmware_updated = [t("Firmware update finished"), t("When PrintFarm has updated a printer, or the update failed.")];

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
const anyUpdates = () => [...store.printers.values()].some((p) => p.firmware?.updates);

// ---------------------------------------------------------------- texts per brand
const BRAND = { bambu: "Bambu Lab", moonraker: "Klipper", octoprint: "OctoPrint", prusalink: "Prusa", elegoo: "Elegoo",
  creality: "Creality", anycubic: "Anycubic", simulator: t("Demo printer") };

function screenSteps(kind) {
  if (kind === "elegoo") return t("On the printer's screen: <b>Settings → About → Check for updates</b>. It downloads and installs the update itself.");
  if (kind === "creality") return t("On the printer's screen: <b>Settings → About/System → Update</b> (or in Creality Print / the Creality Cloud app). It downloads the update itself.");
  if (kind === "anycubic") return t("On the printer's screen: <b>Settings → About → Firmware update</b>, or in the Anycubic app. It downloads the update itself.");
  return t("Update it on the printer's own screen or web page.");
}

function verText(c) {
  if (!c.version && c.packages) return `<b>${t("{n} packages to update", { n: c.packages })}</b>`;
  if (!c.version) return "–";
  if (c.update && c.latest) return `${esc(c.version)} → <b>${esc(c.latest)}</b>`;
  if (c.update) return `${esc(c.version)} · <b>${t("Update")}</b>`;
  return esc(c.version);
}

const compMark = (c) => c.update === false ? `<span class="ok" title="${esc(t("Up to date"))}">${icon("check")}</span>` : "";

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
    case "offline": return t("The printer is offline. PrintFarm checks again when it is back.");
    case "unsupported": return t("This printer doesn't tell which firmware it has.");
    case "timeout": return t("The printer didn't answer in time.");
    case "printer": return t("The printer couldn't tell: {msg}", { msg: p.message || "?" });
    case "never": return t("Not checked yet.");
    default: return "";
  }
}

// ---------------------------------------------------------------- one printer
function internetNote(p) {
  const net = p.internet;
  if (!net || !(p.checks_online || p.method === "printfarm" || p.method === "screen")) return "";
  if (net.on) return `<div class="alert ok fw-note">${icon("globe")}<span>${net.until
    ? t("Printers on the printer network can reach the internet until {time}.", { time: new Date(net.until * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }) })
    : t("Printers on the printer network can reach the internet.")}</span></div>`;
  return `<div class="alert warn fw-note">${icon("globe")}<span>${t("This printer is on PrintFarm's printer network without internet, so it can't download updates.")}</span>
    <button class="btn sm" data-net="30">${t("Allow internet for 30 minutes")}</button></div>`;
}

function jobNote(p) {
  const j = p.job;
  if (j?.state === "running") return `<div class="alert info fw-note"><span class="spinner"></span><span><b>${t("Updating {what}…", { what: esc(j.names.map((n) => t(n)).join(", ")) })}</b>
    ${t("Don't turn the printer off. It takes a few minutes and the printer may restart.")}</span></div>`;
  if (j?.state === "done" && Date.now() / 1000 - (j.ended_at || 0) < 3600) return `<div class="alert ok fw-note">${icon("check")}<span>${t("Updated: {what}", { what: esc(j.names.map((n) => t(n)).join(", ")) })}</span></div>`;
  if (j?.state === "failed") return `<div class="alert warn fw-note">${icon("alert")}<span><b>${t("The update didn't finish.")}</b> ${esc(j.message || "")}</span></div>`;
  const c = p.copy;
  if (c?.state === "running") return `<div class="alert info fw-note"><span class="spinner"></span><span>${t("Copying {file} to the printer…", { file: esc(c.file) })}</span></div>`;
  if (c?.state === "done" && Date.now() / 1000 - (c.ended_at || 0) < 6 * 3600) return `<div class="alert ok fw-note">${icon("check")}<span>
    <b>${c.where === "usb" ? t("{file} is on the printer's USB stick.", { file: esc(c.file) }) : t("{file} is on the printer's SD card.", { file: esc(c.file) })}</b>
    ${p.kind === "prusalink" ? t("Restart the printer. It asks if you want to update: choose Yes.") : t("Now start it on the printer: <b>Settings → Firmware → Update from SD card / USB</b> (the name differs a little per model).")}</span></div>`;
  if (c?.state === "failed") return `<div class="alert warn fw-note">${icon("alert")}<span>${esc(c.message)}</span></div>`;
  return "";
}

function howTo(p) {
  const main = p.components.find((c) => c.id === "ota" || c.id === "firmware");
  const latest = p.latest || {};
  const busy = p.job?.state === "running" || p.copy?.state === "running";
  const printing = p.printing ? ` disabled title="${esc(t("Wait until the print is done"))}"` : "";
  if (p.method === "printfarm") {
    const can = p.components.filter((c) => c.can_install);
    if (!can.length) return "";
    return `<div class="btn-row"><button class="btn sm primary" data-upd="${p.printer_id}"${printing || (busy ? " disabled" : "")}>${icon("download")}${can.length > 1 ? t("Update all ({n})", { n: can.length }) : t("Update")}</button>
      ${p.printing ? `<span class="faint">${t("Wait until the print is done")}</span>` : ""}</div>`;
  }
  if (p.method === "storage" && p.kind === "bambu") {
    const where = p.links.storage === "usb" ? t("USB stick") : t("SD card");
    if (!main?.update && !p.components.length) return "";
    return `<details class="fw-how" ${main?.update ? "open" : ""}><summary>${t("How to update in LAN mode")}</summary><ol>
      <li>${t("Download the offline update for your model from Bambu Lab.")} <a href="${esc(p.links.download_url)}" target="_blank" rel="noopener">${t("Firmware download")} ↗</a>
        ${latest.version ? `<span class="faint">(${esc(latest.version)})</span>` : ""}</li>
      <li>${t("Put the file on the printer's {where}. Don't unzip or rename it.", { where })}
        <span class="btn-row" style="margin-top:.4rem"><label class="btn sm"${printing || (busy ? " disabled" : "")}>${icon("upload")}${t("Copy a file to the printer")}
          <input type="file" data-file="${p.printer_id}" hidden${p.printing || busy ? " disabled" : ""}></label></span>
        <span class="faint">${t("PrintFarm copies it over the network, or put it on the card yourself.")}</span></li>
      <li>${t("On the printer: <b>Settings → Firmware → Update from SD card / USB</b>. Keep it on for 10-20 minutes.")}</li></ol>
      <p class="faint">${t("LAN mode and Developer mode stay on after the update.")} <a href="${esc(p.links.notes_url)}" target="_blank" rel="noopener">${t("What's new")} ↗</a></p></details>`;
  }
  if (p.method === "storage" && p.kind === "prusalink") {
    if (!main) return "";
    return `<details class="fw-how" ${main.update ? "open" : ""}><summary>${t("How to update")}</summary><ol>
      <li>${latest.file_url ? `<button class="btn sm primary" data-fetch="${p.printer_id}"${printing || (busy ? " disabled" : "")}>${icon("download")}${t("Put {file} on the USB stick", { file: esc(latest.file_name) })}</button>`
        : `${t("Download the .bbf file for your printer from Prusa.")} <a href="${esc(p.links.notes_url)}" target="_blank" rel="noopener">${t("Prusa firmware")} ↗</a>
           <span class="btn-row" style="margin-top:.4rem"><label class="btn sm">${icon("upload")}${t("Copy a file to the printer")}<input type="file" accept=".bbf" data-file="${p.printer_id}" hidden></label></span>`}</li>
      <li>${t("Restart the printer. It finds the file and asks if you want to update: choose Yes.")}</li></ol>
      <p class="faint"><a href="${esc(p.links.help_url || p.links.notes_url)}" target="_blank" rel="noopener">${t("Prusa's guide")} ↗</a></p></details>`;
  }
  if (p.method === "screen") return `<p class="muted fw-small">${screenSteps(p.kind)}</p>`;
  return "";
}

function printerBlock(p) {
  const ups = p.components.filter((c) => c.update);
  const main = p.components.find((c) => c.id === "ota" || c.id === "firmware");
  const unknownLatest = p.components.length && p.components.every((c) => c.update == null);
  const state = p.job?.state === "running" ? "printing" : ups.length ? "paused" : p.components.length && !unknownLatest ? "success" : "idle";
  const label = p.job?.state === "running" ? t("Updating") : ups.length ? (ups.length === 1 ? t("1 update") : t("{n} updates", { n: ups.length }))
    : p.components.length ? t("Up to date") : t("Unknown");
  return `<article class="card fw-card st-${state}" data-pid="${p.printer_id}">
    <div class="fw-head"><div style="min-width:0"><strong class="pname">${esc(p.name)}</strong>
      <div class="faint">${esc([BRAND[p.kind] || p.kind, p.model].filter(Boolean).join(" · "))} · ${t("checked {when}", { when: ago(p.checked_at) })}</div></div>
      <span class="spacer"></span>${unknownLatest && !ups.length ? "" : `<span class="badge st-${state}">${icon(ups.length ? "download" : "check")}${esc(label)}</span>`}
      <button class="btn sm ghost icon-only" data-check="${p.printer_id}" title="${esc(t("Check now"))}">${icon("refresh")}</button></div>
    ${jobNote(p)}
    ${p.components.length ? `<div class="fw-list">${p.components.map((c) => `<div class="fw-row${c.update ? " up" : ""}">
        <span class="fw-name">${esc(t(c.name))}</span><span class="fw-ver">${verText(c)}${compMark(c)}</span>
        ${c.note === "changed" ? `<span class="tag" title="${esc(t("Changed by hand on the printer, so it can't be updated automatically"))}">${t("changed")}</span>` : ""}
        ${c.note === "broken" ? `<span class="tag">${t("needs repair")}</span>` : ""}
        ${c.note === "not_possible" ? `<span class="tag">${t("update in OctoPrint")}</span>` : ""}</div>`).join("")}</div>`
      : `<p class="muted fw-small">${esc(errorText(p)) || t("Not checked yet.")}</p>`}
    ${unknownLatest && p.method === "screen" ? `<p class="faint fw-small">${t("This printer looks for updates itself; PrintFarm can't see if there is a newer version.")}</p>` : ""}
    ${p.error && p.components.length ? `<p class="faint fw-small">${esc(errorText(p))}</p>` : ""}
    ${internetNote(p)}
    ${howTo(p)}
    ${main?.update && p.method === "storage" ? `<button class="btn sm ghost fw-skip" data-skip="${p.printer_id}" data-v="${esc(main.latest)}">${t("Skip this version")}</button>` : ""}
    ${p.dismissed && !main?.update ? `<button class="btn sm ghost fw-skip" data-unskip="${p.printer_id}">${t("Show skipped version {v} again", { v: esc(p.dismissed) })}</button>` : ""}
  </article>`;
}

// ---------------------------------------------------------------- actions
async function doUpdate(pid) {
  const p = byId(pid);
  if (!p) return;
  const can = p.components.filter((c) => c.can_install);
  const list = can.map((c) => `${t(c.name)}${c.latest ? ` ${c.latest}` : ""}`).join(", ");
  const ok = await confirmModal(t("Update {name}?", { name: p.name }),
    t("PrintFarm installs: {list}. The printer can't print while it updates (usually a few minutes) and may restart. Don't turn it off.", { list }),
    t("Update now"));
  if (!ok) return;
  if (await act(() => api(`/api/firmware/printers/${pid}/update`, { method: "POST", body: { ids: can.map((c) => c.id) } }), t("Update started"))) load();
}

async function sendFile(pid, input) {
  const f = input.files?.[0];
  if (!f) return;
  const p = byId(pid);
  const ok = await confirmModal(t("Copy {file} to {name}?", { file: f.name, name: p?.name || "" }),
    t("The file goes onto the printer's storage. Nothing is installed until you start it on the printer."), t("Copy"));
  input.value = "";
  if (!ok) return;
  const fd = new FormData();
  fd.append("file", f);
  toast(t("Copying {file} to the printer…", { file: f.name }));
  if (await act(() => api(`/api/firmware/printers/${pid}/file`, { method: "POST", body: fd }), t("The file is on the printer"))) load();
}

function bindActions(el) {
  $$("[data-check]", el).forEach((b) => b.onclick = async () => {
    b.disabled = true; b.classList.add("spin");
    await act(() => api("/api/firmware/check", { method: "POST", body: { printer_id: +b.dataset.check } }));
    load();
  });
  $$("[data-upd]", el).forEach((b) => b.onclick = () => doUpdate(+b.dataset.upd));
  $$("[data-file]", el).forEach((i) => i.onchange = () => sendFile(+i.dataset.file, i));
  $$("[data-fetch]", el).forEach((b) => b.onclick = async () => {
    b.disabled = true;
    toast(t("Downloading the update and copying it to the printer…"));
    if (await act(() => api(`/api/firmware/printers/${b.dataset.fetch}/fetch-file`, { method: "POST" }), t("The file is on the printer"))) load();
    b.disabled = false;
  });
  $$("[data-skip]", el).forEach((b) => b.onclick = () => act(() => api(`/api/firmware/printers/${b.dataset.skip}/dismiss`, { method: "POST", body: { version: b.dataset.v } })).then(load));
  $$("[data-unskip]", el).forEach((b) => b.onclick = () => act(() => api(`/api/firmware/printers/${b.dataset.unskip}/dismiss`, { method: "POST", body: { version: null } })).then(load));
  $$("[data-net]", el).forEach((b) => b.onclick = async () => {
    const ok = await confirmModal(t("Let the printers reach the internet?"),
      t("Printers on the printer network can reach the internet for {n} minutes, so they can download updates. They still can't reach your other devices. PrintFarm turns it off again by itself.", { n: b.dataset.net }),
      t("Allow for {n} minutes", { n: b.dataset.net }));
    if (ok && await act(() => api("/api/firmware/internet", { method: "POST", body: { minutes: +b.dataset.net } }), t("Printers can reach the internet"))) load();
  });
  $$("[data-netoff]", el).forEach((b) => b.onclick = () => act(() => api("/api/firmware/internet", { method: "POST", body: { minutes: 0 } }), t("Internet for printers is off again")).then(load));
}

// ---------------------------------------------------------------- page
registerPage({
  id: "firmware", title: "Firmware", icon: "download", order: 57, module: "firmware",
  when: () => profile() !== "hobby" || anyUpdates(),
  match: /^firmware$/,
  render(main) {
    main.innerHTML = pageHead(t("Printer firmware"), t("Which software your printers run, and newer versions from the makers. Nothing is installed without you pressing the button, and never while a printer prints."),
      `<button class="btn" id="fwcheck">${icon("refresh")}${t("Check all now")}</button>`)
      + `<div id="fwbody"><div class="empty"><span class="spinner"></span></div></div>`;
    $("#fwcheck", main).onclick = async (e) => {
      const b = e.currentTarget; b.disabled = true;
      toast(t("Checking every printer. This can take a minute."));
      const r = await act(() => api("/api/firmware/check", { method: "POST", body: {} }));
      if (r) { ov = r; draw(); }
      b.disabled = false;
    };
    const draw = () => { if ($("#fwbody")) drawPage($("#fwbody")); };
    listeners.add(draw);
    // printers going on/offline or starting a print change what can be done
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
    el.innerHTML = emptyState({ art: "download", title: t("No printers yet"), text: t("Add a printer, and PrintFarm shows which firmware it runs."),
      actions: `<a class="btn primary" href="#/printers/new">${icon("plus")}${t("Add printer")}</a>` });
    return;
  }
  const withUp = ps.filter((p) => p.updates);
  const net = ov.internet;
  const checked = ps.some((p) => p.checked_at);
  el.innerHTML = `
    ${net ? `<div class="alert ${net.on ? "ok" : "info"}" style="margin-bottom:1rem">${icon("globe")}<span>${net.on
      ? (net.until ? t("Printers on the printer network can reach the internet until {time}.", { time: new Date(net.until * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }) })
        : t("Printers on the printer network can reach the internet."))
      : t("Printers on PrintFarm's printer network have no internet. Klipper, OctoPrint and printers that update from their screen need it for a while to download updates.")}</span>
      ${net.on ? (net.until ? `<button class="btn sm" data-netoff>${t("Turn off now")}</button>` : "") : `<button class="btn sm" data-net="30">${t("Allow internet for 30 minutes")}</button>`}</div>` : ""}
    ${withUp.length ? `<div class="alert warn" style="margin-bottom:1rem">${icon("download")}<span>${withUp.length === 1
      ? t("<b>{name}</b> has an update.", { name: esc(withUp[0].name) }) : t("<b>{n} printers</b> have updates.", { n: withUp.length })}</span></div>`
      : checked ? `<div class="alert ok" style="margin-bottom:1rem">${icon("check")}<span>${t("No updates PrintFarm knows of.")}</span></div>` : ""}
    <div class="fw-grid">${[...withUp, ...ps.filter((p) => !p.updates)].map(printerBlock).join("")}</div>
    <div class="section-head" style="margin-top:2rem"><h2>${t("Settings")}</h2></div>
    <div class="panel toggle-list">
      <label class="toggle-row"><span class="ti">${icon("refresh")}</span><div><strong>${t("Look for new firmware every day")}</strong>
        <p>${t("PrintFarm asks the printers and the makers once a day and tells you (also on your phone, if notifications are set up). It never installs anything by itself.")}</p></div>
        <span class="switch"><input type="checkbox" id="fwauto" ${ov.auto_check ? "checked" : ""}><span></span></span></label></div>
    <p class="hint" style="margin-top:.8rem">${t("Newest versions come from Bambu Lab's release notes and Prusa's releases. Klipper, OctoPrint, Elegoo, Creality and Anycubic printers look for updates themselves.")}</p>
    ${ov.log.length ? `<div class="section-head" style="margin-top:2rem"><h2>${t("Done lately")}</h2></div>
      <div class="panel"><div class="table-wrap"><table><thead><tr><th>${t("When")}</th><th>${t("Printer")}</th><th>${t("What")}</th><th>${t("Version")}</th><th></th></tr></thead>
      <tbody>${ov.log.map((r) => `<tr><td>${new Date(r.at * 1000).toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</td>
        <td>${esc(r.name)}</td><td>${esc(t(r.what))}</td><td class="muted">${esc([r.from, r.to].filter(Boolean).join(" → "))}</td>
        <td>${r.ok ? `<span class="badge st-success">${icon("check")}${t("Done")}</span>` : `<span class="badge st-failed" title="${esc(r.message)}">${icon("alert")}${t("Failed")}</span>`}</td></tr>`).join("")}</tbody></table></div></div>` : ""}`;
  bindActions(el);
  $("#fwauto", el).onchange = (e) => act(() => api("/api/firmware/settings", { method: "PUT", body: { auto_check: e.target.checked } }), t("Saved"));
}

// ---------------------------------------------------------------- printer window, card, dashboard
registerPrinterSection({
  id: "firmware", order: 60, module: "firmware",
  render(p) {
    const f = p.firmware;
    if (!f) return "";
    return `<div class="dsec"><h3>${t("Firmware")}</h3>
      ${f.updating ? `<div class="alert info" style="margin-bottom:.7rem"><span class="spinner"></span><span>${t("Updating firmware")}. ${t("Don't turn the printer off. It takes a few minutes and the printer may restart.")}</span></div>` : ""}
      <p style="margin:0 0 .7rem">${f.version ? `${esc(t(f.main || "Printer"))}: <b>${esc(f.version)}</b>` : `<span class="muted">${t("Not checked yet.")}</span>`}
        ${f.updates ? ` · <span class="badge st-paused">${icon("download")}${f.latest ? t("{v} is out", { v: esc(f.latest) }) : t("Update")}</span>` : ""}</p>
      <div class="btn-row"><a class="btn sm ${f.updates ? "primary" : "ghost"}" href="#/firmware">${f.updates ? t("See how to update") : t("Firmware")}${icon("chevron")}</a></div></div>`;
  },
});

registerPrinterCardNote({
  id: "firmware", order: 40, module: "firmware",
  render(p) {
    const f = p.firmware;
    if (!f) return "";
    if (f.updating) return `<div class="q-cardnext">${icon("download")}<span><b>${t("Updating firmware")}</b></span></div>`;
    if (f.updates) return `<div class="q-cardnext">${icon("download")}<span>${t("Firmware update")}${f.latest ? `: <b>${esc(f.latest)}</b>` : ""}</span></div>`;
    return "";
  },
});

registerDashboardSection({
  id: "firmware", order: 18, module: "firmware",
  render(el) {
    const draw = () => {
      if (!el.isConnected) return;
      const ps = [...store.printers.values()].filter((p) => p.firmware?.updates || p.firmware?.updating);
      if (!ps.length) { el.innerHTML = ""; return; }
      el.innerHTML = `<div class="section-head"><h2>${icon("download")} ${t("Firmware updates")}</h2><span class="meta">${ps.length}</span><span class="spacer"></span>
        <a class="btn sm ghost" href="#/firmware">${t("Open firmware")}${icon("chevron")}</a></div>
        <div class="panel todo">${ps.slice(0, 4).map((p) => `<div class="todo-item st-${p.firmware.updating ? "printing" : "paused"}"><span class="ti">${icon("download")}</span>
          <div class="txt"><strong>${esc(p.name)}</strong><span>${p.firmware.updating ? t("Updating firmware") : esc(p.firmware.names.map((n) => t(n)).join(", "))}${p.firmware.latest ? ` · ${esc(p.firmware.latest)}` : ""}</span></div>
          <a class="btn sm" href="#/firmware">${t("Show")}</a></div>`).join("")}</div>`;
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
  id: "firmware", order: 30, module: "firmware", messages: ["firmware.update"],
  load: async () => {
    if (!moduleOn("firmware")) return { count: 0, items: [] };
    const s = await api("/api/firmware/summary");
    return {
      count: s.updates,
      items: s.items.map((i) => ({ title: t("{name}: {what} {from} → {to}", { name: i.name, what: t(i.component), from: i.version || "?", to: i.latest }), href: i.href })),
    };
  },
})).catch(() => {});
