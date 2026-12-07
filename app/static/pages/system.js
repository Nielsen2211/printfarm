// Backup & update: take and restore backups, nightly backups, one-click update and going back.
import "../lang/da/system.js";
import { registerPage } from "../router.js";
import { registerDashboardSection } from "../extensions.js";
import { onMessage } from "../store.js";
import { $, $$, act, api, confirmModal, esc, icon, pageHead, toast } from "../ui.js";
import { openModal, closeModal } from "../modal.js";
import { LOCALE, t } from "../i18n.js";
import { mountOsCard } from "../osupdate.js";

const KIND = {
  manual: t("Taken by you"),
  auto: t("Nightly"),
  "before-update": t("Before update"),
  "before-restore": t("Before restore"),
  uploaded: t("Uploaded"),
};
const STEP = {
  check: t("Looking for the new version"),
  backup: t("Taking a backup of your data"),
  download: t("Downloading the new version"),
  install: t("Installing"),
  verify: t("Checking that it starts"),
  restart: t("Restarting PrintFarm"),
};

const fmtSize = (b) => b == null ? "–" : b >= 1e9 ? `${(b / 1e9).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} GB`
  : b >= 1e6 ? `${(b / 1e6).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} MB` : `${Math.max(1, Math.round(b / 1e3))} kB`;
const fmtDate = (s) => new Date(s * 1000).toLocaleString(LOCALE, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
function fmtAgo(s) {
  const d = Date.now() / 1000 - s;
  if (d < 90) return t("just now");
  if (d < 3600) return t("{n} min ago", { n: Math.round(d / 60) });
  if (d < 86400) return t("{n} hours ago", { n: Math.round(d / 3600) });
  if (d < 2 * 86400) return t("yesterday");
  return t("{n} days ago", { n: Math.round(d / 86400) });
}
const plural = (n, one, many) => t(n === 1 ? one : many, { n });

function contents(b) {
  const c = b.counts || {};
  const parts = [plural(c.printers ?? 0, "{n} printer", "{n} printers"), plural(c.prints ?? 0, "{n} print", "{n} prints")];
  if (c.files) parts.push(plural(c.files, "{n} file", "{n} files"));
  if (c.spools) parts.push(plural(c.spools, "{n} spool", "{n} spools"));
  if (c.orders) parts.push(plural(c.orders, "{n} order", "{n} orders"));
  return parts.join(" · ") + (b.includes_files ? "" : ` · ${t("without print files")}`);
}

let info = null, backups = [], checkError = "", checking = false, root = null, osEl = null;

registerPage({
  id: "system", title: "Backup & update", icon: "shield", order: 95, nav: false,
  match: /^system$/,
  render(main) {
    root = main;
    main.innerHTML = pageHead(t("Backup & update"), t("Your printers, history and files are kept safe, and PrintFarm stays up to date."),
      `<a class="btn ghost" href="#/settings">${icon("back")}${t("Settings")}</a>`)
      + `<div id="sysbody"><div class="empty"><span class="spinner"></span></div></div>`;
    osEl = document.createElement("div");
    const offOs = mountOsCard(osEl);
    load(true);
    const off = onMessage("system.update", (m) => {
      if (m.status) showProgress(m.status);
      if (m.restarting) waitForRestart(m.reason);
      if (m.backups || m.check) load();
    });
    return () => { off(); offOs(); root = null; osEl = null; };
  },
});

async function load(first = false) {
  const [i, b] = await Promise.all([act(() => api("/api/system")), act(() => api("/api/system/backups"))]);
  if (!i || !b || !root) return;
  info = i; backups = b;
  draw();
  if (first && info.install !== "manual" && !info.update && !checking) check(false);
  if (first && info.update_status?.state === "updating") showProgress(info.update_status);
}

async function check(manual = true) {
  checking = true; checkError = "";
  if (root) draw();
  try { info.update = await api("/api/system/update/check", { method: "POST" }); info.update_status = { state: "idle" }; }
  catch (e) {
    checkError = e.message; if (manual) toast(e.message, "err");
    const i = await api("/api/system").catch(() => null);
    if (i) info.login_needed = i.login_needed;
  }
  checking = false;
  if (root) draw();
}

// ---------------------------------------------------------------- drawing
function draw() {
  const body = $("#sysbody", root);
  if (!body) return;
  body.innerHTML = `<div class="stack sys">${info.restored ? `<div class="alert ok">${icon("check")}<span>${t("The backup from {date} is restored. Welcome back!", { date: esc(fmtDate(info.restored.created_at || info.restored.restored_at)) })}</span></div>` : ""}
    ${versionCard()}<div id="os-slot"></div>${backupCard()}${backupList()}${moveCard()}</div>`;
  if (osEl) $("#os-slot", body).replaceWith(osEl);
  bind(body);
}

function versionCard() {
  const u = info.update, st = info.update_status || {};
  const ver = `<div class="sys-ver"><span class="sys-logo">${icon("refresh", "lg")}</span><div><h2>PrintFarm ${esc(info.version)}</h2>
    <p class="muted">${info.commit ? `${t("Build")} <code>${esc(info.commit)}</code>` : ""}${info.committed_at ? ` · ${esc(fmtDate(info.committed_at))}` : ""}</p></div></div>`;
  let body = "";
  if (info.install === "docker") {
    body = `${newRelease(u)}<div class="alert info">${icon("info")}<span>${t("PrintFarm runs in Docker. Update it from the server with one command:")}
      <pre class="sys-cmd">cd printfarm && ./update.sh</pre>${t("It takes a backup, downloads the new version and restarts the container. Your data stays in the data folder.")}</span></div>`;
  } else if (["package", "windows", "macos"].includes(info.install)) {
    const how = info.install === "windows" ? t("Download the newest <b>PrintFarm-Setup.exe</b> and run it.")
      : info.install === "macos" ? t("Download the newest <b>PrintFarm .pkg</b> for your Mac and open it.")
      : t("Download the newest <b>.deb</b> (Debian, Ubuntu, Raspberry Pi OS) or <b>.rpm</b> (Fedora) and open it, or run:")
        + `<pre class="sys-cmd">sudo apt install ./printfarm_*.deb     # ${t("or")}: sudo dnf install ./printfarm-*.rpm</pre>`;
    body = `${newRelease(u)}<div class="alert info">${icon("info")}<span>${t("To update, install the new version over this one. Your printers, files and settings stay.")}<br>${how}</span></div>
      <div class="btn-row"><a class="btn ${u?.available ? "primary" : ""}" href="${esc(u?.url || info.releases_url)}" target="_blank" rel="noopener">${icon("download")}${t("Get the newest version")}</a></div>`;
  } else if (info.install !== "git") {
    body = `<div class="alert info">${icon("info")}<span>${t("Install PrintFarm with <b>install.sh</b> (or git clone) to get updates with one click. See the guide in README.")}</span></div>`;
  } else if (st.state === "failed") {
    body = `<div class="alert">${icon("alert")}<span>${t("The update did not go through: {error}", { error: esc(st.error) })}<br>${t("PrintFarm is still on the old version, and nothing was lost.")}</span></div>
      <div class="btn-row"><button class="btn" data-check>${icon("refresh")}${t("Try again")}</button></div>`;
  } else if (checking) {
    body = `<p class="muted"><span class="spinner sm"></span> ${t("Looking for a new version…")}</p>`;
  } else if (checkError && info.login_needed) {
    body = `<div class="alert warn">${icon("lock")}<span>${esc(checkError)}</span></div>
      <form class="form" id="gh-login" style="margin-top:.8rem" autocomplete="off"><div class="two">
        <div class="field"><label for="gh-user">${t("GitHub user name")}</label><input id="gh-user" autocomplete="off" spellcheck="false" required></div>
        <div class="field"><label for="gh-token">${t("Token")}</label><input id="gh-token" type="password" autocomplete="off" required>
          <div class="hint">${t("Make one on github.com: Settings → Developer settings → Personal access tokens, with read access to the repository.")}</div></div></div>
        <div class="btn-row"><button class="btn primary" type="submit">${icon("check")}${t("Save and look for updates")}</button></div></form>`;
  } else if (checkError) {
    body = `<div class="alert warn">${icon("alert")}<span>${esc(checkError)}</span></div>
      <div class="btn-row"><button class="btn" data-check>${icon("refresh")}${t("Try again")}</button></div>`;
  } else if (u && u.available) {
    const shown = u.changes.slice(0, 8);
    body = `<div class="sys-new"><div class="row"><span class="badge st-printing">${icon("sparkles")}${t("New version")}</span>
        <strong>${u.new_version !== info.version ? `PrintFarm ${esc(u.new_version)}` : plural(u.behind, "{n} improvement", "{n} improvements")}</strong></div>
      ${shown.length ? `<p class="muted" style="margin:.7rem 0 .3rem">${t("What's new:")}</p><ul class="sys-changes">${shown.map((c) => `<li>${esc(c.title)}</li>`).join("")}</ul>
        ${u.changes.length > shown.length ? `<p class="hint">${t("…and {n} more.", { n: u.changes.length - shown.length })}</p>` : ""}` : ""}
      ${u.blocked ? `<div class="alert warn" style="margin-top:.8rem">${icon("alert")}<span>${esc(u.blocked)}</span></div>` : `
      <div class="btn-row" style="margin-top:1rem"><button class="btn primary lg" data-update>${icon("download")}${t("Update now")}</button></div>
      <p class="hint">${t("PrintFarm takes a backup first, then restarts. It takes about a minute, and the printers keep printing. If something goes wrong, it stays on the old version.")}</p>`}</div>`;
  } else if (u) {
    body = `<div class="alert ok">${icon("check")}<span>${t("You have the newest version.")} <span style="font-weight:500">${t("Checked {when}.", { when: fmtAgo(u.checked_at) })}</span></span></div>
      <div class="btn-row"><button class="btn ghost sm" data-check>${icon("refresh")}${t("Check again")}</button></div>`;
  } else {
    body = `<div class="btn-row"><button class="btn" data-check>${icon("refresh")}${t("Check for updates")}</button></div>`;
  }
  const rollback = info.can_rollback && info.previous_version ? `<div class="sys-rollback"><span class="muted">${t("Updated {when}. Something not working?", { when: fmtAgo(info.updated_at) })}</span>
    <button class="btn ghost sm" data-rollback>${icon("back")}${t("Go back to {v}", { v: esc(info.previous_version) })}</button></div>` : "";
  const auto = info.install !== "manual" ? `<label class="sys-inline"><span class="switch"><input type="checkbox" data-pref="check_updates" ${info.settings.check_updates ? "checked" : ""}><span></span></span>
    ${t("Look for new versions by itself")}</label>` : "";
  return `<section class="card pad-lg"><div class="section-head" style="margin:0 0 1rem"><h2>${t("Version")}</h2><span class="spacer"></span>${auto}</div>${ver}${body}${rollback}</section>`;
}

function newRelease(u) {
  if (!u?.available) return "";
  const notes = (u.changes || []).slice(0, 8);
  return `<div class="sys-new" style="margin-bottom:1rem"><div class="row"><span class="badge st-printing">${icon("sparkles")}${t("New version")}</span>
    <strong>PrintFarm ${esc(u.new_version)}</strong></div>
    ${notes.length ? `<ul class="sys-changes" style="margin-top:.6rem">${notes.map((c) => `<li>${esc(c.title)}</li>`).join("")}</ul>` : ""}</div>`;
}

function backupCard() {
  const s = info.settings, last = info.last_backup;
  const stale = !last || Date.now() / 1000 - last.created_at > 8 * 86400;
  return `<section class="card pad-lg">
    <div class="section-head" style="margin:0 0 1rem"><h2>${t("Backup")}</h2><span class="spacer"></span>
      <div class="btn-row"><button class="btn ghost" data-upload>${icon("upload")}${t("Restore from a file")}</button>
      <button class="btn primary" data-backup>${icon("archive")}${t("Back up now")}</button></div></div>
    ${info.last_error ? `<div class="alert warn" style="margin-bottom:1rem">${icon("alert")}<span>${t("The last automatic backup had a problem: {error}", { error: esc(info.last_error) })}</span></div>` : ""}
    <div class="stats sys-stats">
      <div class="card stat ${stale ? "st-paused" : "st-success"}" style="cursor:default"><span class="si">${icon(stale ? "alert" : "check")}</span>
        <span><div class="v">${last ? esc(fmtAgo(last.created_at)) : t("Never")}</div><div class="l">${t("Last backup")}</div></span></div>
      <div class="card stat st-idle" style="cursor:default"><span class="si">${icon("archive")}</span>
        <span><div class="v">${info.backup_count}</div><div class="l">${t("Backups · {size}", { size: fmtSize(info.backups_bytes) })}</div></span></div>
      <div class="card stat st-idle" style="cursor:default"><span class="si">${icon("box")}</span>
        <span><div class="v">${fmtSize(info.disk_free)}</div><div class="l">${t("Free space on the server")}</div></span></div>
    </div>
    <div class="toggle-list sys-prefs">
      <label class="toggle-row"><span class="ti">${icon("clock")}</span>
        <div><strong>${t("Automatic backup every night")}</strong><p>${t("Taken at {time}. The newest {n} are kept; older ones are removed.", { time: esc(s.time), n: s.keep })}</p>
        ${s.auto ? `<div class="sys-fields"><label>${t("Time of day")} <input type="time" class="input" data-pref="time" value="${esc(s.time)}"></label>
          <label>${t("Keep")} <input type="number" class="input" min="1" max="365" data-pref="keep" value="${s.keep}"></label></div>` : ""}</div>
        <span class="switch"><input type="checkbox" data-pref="auto" ${s.auto ? "checked" : ""}><span></span></span></label>
      <label class="toggle-row"><span class="ti">${icon("layers")}</span>
        <div><strong>${t("Include print files")}</strong><p>${t("The files in your library. Turn off if the backups get too big; printers, queue, filament and history are always included.")}</p></div>
        <span class="switch"><input type="checkbox" data-pref="include_files" ${s.include_files ? "checked" : ""}><span></span></span></label>
      <div class="toggle-row" style="cursor:default"><span class="ti">${icon("download")}</span>
        <div><strong>${t("Also save a copy somewhere else")}</strong><p>${t("A folder on a USB stick or a network drive, so a broken SD card does not take the backups with it. Leave empty to skip.")}</p>
        <div class="sys-fields"><input class="input" style="flex:1" data-pref="copy_to" value="${esc(s.copy_to)}" placeholder="/media/usb/printfarm"></div></div></div>
    </div>
    <input type="file" id="sysfile" accept=".zip,application/zip" hidden>
  </section>`;
}

function backupList() {
  if (!backups.length) return "";
  return `<section class="panel"><div class="section-head" style="padding:1.2rem 1.4rem .2rem"><h2>${t("Your backups")}</h2>
      <span class="meta">${esc(info.data_dir)}/backups</span></div>
    <div class="table-wrap"><table><thead><tr><th>${t("When")}</th><th class="hide-sm">${t("Type")}</th><th class="hide-sm">${t("Contents")}</th><th>${t("Size")}</th><th></th></tr></thead><tbody>
    ${backups.map((b) => `<tr><td><strong>${esc(fmtDate(b.created_at))}</strong><div class="hint">${esc(fmtAgo(b.created_at))}${b.version ? ` · v${esc(b.version)}` : ""}<span class="show-sm"> · ${esc(KIND[b.kind] || b.kind)}</span></div></td>
      <td class="hide-sm"><span class="tag">${esc(KIND[b.kind] || b.kind)}</span></td>
      <td class="hide-sm muted">${b.broken ? `<span class="badge st-failed">${t("Damaged")}</span>` : esc(contents(b))}</td>
      <td>${fmtSize(b.size)}</td>
      <td><div class="btn-row end" style="flex-wrap:nowrap">
        <a class="btn sm ghost icon-only" href="/api/system/backups/${encodeURIComponent(b.name)}" download title="${t("Download")}" aria-label="${t("Download")}">${icon("download")}</a>
        ${b.broken ? "" : `<button class="btn sm" data-restore="${esc(b.name)}">${t("Restore")}</button>`}
        <button class="btn sm danger-ghost icon-only" data-del="${esc(b.name)}" title="${t("Delete")}" aria-label="${t("Delete")}">${icon("trash")}</button></div></td></tr>`).join("")}
    </tbody></table></div></section>`;
}

function moveCard() {
  return `<section class="card pad-lg"><h2>${t("Moving to a new computer?")}</h2>
    <ol class="sys-steps">
      <li>${t("Press <b>Back up now</b> and download the backup (the arrow in the list).")}</li>
      <li>${t("Install PrintFarm on the new computer, for example a Raspberry Pi with <b>./install.sh</b>, or Docker.")}</li>
      <li>${t("Open <b>Backup & update</b> there, press <b>Restore from a file</b> and pick the backup. Everything comes back: printers, queue, files, filament and history.")}</li>
    </ol></section>`;
}

// ---------------------------------------------------------------- actions
function bind(el) {
  $$("[data-check]", el).forEach((b) => b.onclick = () => check(true));
  $("[data-update]", el)?.addEventListener("click", startUpdate);
  $("[data-rollback]", el)?.addEventListener("click", rollback);
  const gh = $("#gh-login", el);
  if (gh) gh.onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api("/api/system/github-login", { method: "POST",
      body: { username: $("#gh-user", el).value, token: $("#gh-token", el).value } }), t("Login saved. Updates work now."));
    if (r) { info.update = r; info.login_needed = false; checkError = ""; draw(); }
  };
  $("[data-backup]", el).onclick = async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true; btn.innerHTML = `<span class="spinner sm"></span>${t("Backing up…")}`;
    const r = await act(() => api("/api/system/backups", { method: "POST", body: {} }));
    if (r) toast(r.copy_error ? r.copy_error : t("Backup saved ({size})", { size: fmtSize(r.size) }), r.copy_error ? "err" : "ok");
    load();
  };
  $("[data-upload]", el).onclick = () => $("#sysfile", el).click();
  $("#sysfile", el).onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    toast(t("Checking the backup…"));
    const b = await act(() => api("/api/system/backups/upload", { method: "POST", body: fd }));
    e.target.value = "";
    if (!b) return;
    await load();
    restore(b);
  };
  $$("[data-restore]", el).forEach((b) => b.onclick = () => restore(backups.find((x) => x.name === b.dataset.restore)));
  $$("[data-del]", el).forEach((b) => b.onclick = async () => {
    const bk = backups.find((x) => x.name === b.dataset.del);
    if (!(await confirmModal(t("Delete this backup?"), t("The backup from {date} is deleted for good.", { date: fmtDate(bk.created_at) }), t("Delete"), true))) return;
    if (await act(() => api(`/api/system/backups/${encodeURIComponent(bk.name)}`, { method: "DELETE" }), t("Backup deleted"))) load();
  });
  $$("[data-pref]", el).forEach((i) => i.onchange = async () => {
    const v = i.type === "checkbox" ? i.checked : i.type === "number" ? Number(i.value) : i.value.trim();
    const r = await act(() => api("/api/system/settings", { method: "PUT", body: { [i.dataset.pref]: v } }), t("Saved"));
    if (r) { info = { ...info, ...r }; draw(); } else if (i.type !== "checkbox") i.value = info.settings[i.dataset.pref];
  });
}

async function restore(b) {
  if (!b) return;
  const ok = await confirmModal(t("Restore this backup?"),
    t("PrintFarm goes back to how it was on {date}: {contents}. What you have now is saved as a backup first, so you can come back to it. PrintFarm restarts; the printers keep printing.",
      { date: fmtDate(b.created_at), contents: contents(b) }), t("Restore"), true);
  if (!ok) return;
  const r = await act(() => api(`/api/system/backups/${encodeURIComponent(b.name)}/restore`, { method: "POST" }));
  if (r) waitForRestart("restore");
}

async function startUpdate() {
  const r = await act(() => api("/api/system/update", { method: "POST" }));
  if (r) showProgress({ state: "updating", step: "check", steps: ["backup", "download", "install", "verify", "restart"] });
}

async function rollback() {
  const ok = await confirmModal(t("Go back to version {v}?", { v: info.previous_version }),
    t("PrintFarm goes back to the version you had before the last update and restarts. Your data stays as it is now."), t("Go back"));
  if (!ok) return;
  if (await act(() => api("/api/system/update/rollback", { method: "POST" }))) waitForRestart("rollback");
}

// ---------------------------------------------------------------- progress + restart
let progressOpen = false, waiting = false;

function showProgress(st) {
  if (st.state === "failed") {
    if (progressOpen) closeModal();
    progressOpen = false;
    toast(st.error, "err");
    load();
    return;
  }
  const steps = st.steps?.length ? st.steps : ["backup", "download", "install", "verify", "restart"];
  const cur = st.step === "check" ? -1 : steps.indexOf(st.step);
  const html = `<div class="sys-progress"><h2>${t("Updating PrintFarm")}</h2>
    <p class="muted">${t("You can keep this page open. It reloads by itself when the new version is ready.")}</p>
    <div class="todo">${steps.map((s, i) => {
      const state = i < cur ? "success" : i === cur ? "printing" : "idle";
      return `<div class="todo-item st-${state}"><span class="ti">${i < cur ? icon("check") : i === cur ? '<span class="spinner sm"></span>' : icon("clock")}</span>
        <div class="txt"><strong>${STEP[s] || s}</strong></div></div>`;
    }).join("")}</div></div>`;
  if (!progressOpen || !$("#modal .sys-progress")) { openModal(html, { close: () => { progressOpen = false; } }); progressOpen = true; }
  else $("#modal .modal").innerHTML = html;
}

async function waitForRestart(reason) {
  if (waiting) return;
  waiting = true;
  const text = { restore: t("Restoring the backup…"), update: t("Starting the new version…"), rollback: t("Going back to the earlier version…") }[reason]
    || t("Restarting PrintFarm…");
  const html = `<div class="sys-progress center"><span class="spinner lg"></span><h2>${text}</h2>
    <p class="muted">${t("This takes a moment. The page reloads by itself.")}</p></div>`;
  if (progressOpen && $("#modal .modal")) $("#modal .modal").innerHTML = html; else openModal(html);
  progressOpen = true;
  await new Promise((r) => setTimeout(r, 2500));
  const until = Date.now() + 5 * 60 * 1000;
  while (Date.now() < until) {
    try { const r = await fetch("/api/info", { cache: "no-store" }); if (r.ok) { location.hash = "#/system"; location.reload(); return; } } catch {}
    await new Promise((r) => setTimeout(r, 1500));
  }
  $("#modal .modal").innerHTML = `<div class="sys-progress center"><h2>${t("PrintFarm has not come back yet")}</h2>
    <p class="muted">${t("Check that the server is on. If it keeps failing, restart it (sudo systemctl restart printfarm).")}</p>
    <div class="btn-row center"><button class="btn primary" onclick="location.reload()">${t("Try again")}</button></div></div>`;
}

// ---------------------------------------------------------------- dashboard notice
let dismissed = (() => { try { return localStorage.getItem("printfarm.update.dismissed") || ""; } catch { return ""; } })();

registerDashboardSection({
  id: "system", order: 1,
  render(el) {
    const draw = async () => {
      const n = await api("/api/system/notice").catch(() => null);
      if (!n || !el.isConnected) return;
      const parts = [];
      if (n.backup_error) parts.push(`<div class="alert warn sys-notice">${icon("alert")}<span>${t("The nightly backup had a problem: {error}", { error: esc(n.backup_error) })}</span>
        <a class="btn sm" href="#/system">${t("Open backup")}</a></div>`);
      const key = n.update ? (n.update.changes[0]?.commit || n.update.new_version) : "";
      if (n.update && key !== dismissed && !n.update.blocked) parts.push(`<div class="alert info sys-notice">${icon("sparkles")}<span>${t("A new version of PrintFarm is ready")}${
        n.update.changes[0] ? `: <span style="font-weight:500">${esc(n.update.changes[0].title)}${n.update.changes.length > 1 ? ` ${t("and {n} more", { n: n.update.changes.length - 1 })}` : ""}</span>` : ""}</span>
        <a class="btn sm primary" href="#/system">${t("See and update")}</a><button class="btn sm ghost icon-only" data-dismiss="${esc(key)}" aria-label="${t("Hide")}">${icon("x")}</button></div>`);
      el.innerHTML = parts.join("");
      $("[data-dismiss]", el)?.addEventListener("click", (e) => {
        dismissed = e.currentTarget.dataset.dismiss;
        try { localStorage.setItem("printfarm.update.dismissed", dismissed); } catch {}
        draw();
      });
    };
    draw();
    return onMessage("system.update", (m) => { if (m.check || m.backups) draw(); });
  },
});
