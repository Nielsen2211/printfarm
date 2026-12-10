// The update icon: a small button next to the name at the top of the menu. It is always there (it is also the way to
// printer firmware and backups), and stands out with a count when something can be updated (Spoolmill itself, the
// computer's system, printer firmware, ...). Clicking it opens one dialog with everything and a button for each.
//
// A feature adds what it can update with registerUpdateSource():
//
//   import { registerUpdateSource } from "./updates.js";
//   registerUpdateSource({
//     id: "firmware", order: 30, module: "firmware",   // module: only while that module is on (optional)
//     title: () => t("Printer firmware"), icon: "printer",
//     messages: ["firmware.update"],                   // WebSocket message types that make the icon look again
//     check: async () => {},                           // look again now, from "Check for updates" (optional)
//     load: async () => ({
//       count: 2,                                      // things that can be updated (0 = nothing, icon stays away)
//       running: false,                                // an update is running now (icon spins)
//       items: [{ title: "Bambu i stuen: 01.08 → 01.09", detail: "…", list: ["…"], note: "…",
//                 href: "#/firmware", hrefLabel: t("Open"),
//                 action: { label: t("Update"), primary: true, disabled: false, run: async () => {} } }],
//     }),
//   });
//
// A source that throws, or returns count 0 and running false, is left out. Built in: "app" (order 10, Spoolmill
// itself, below) and "system" (order 20, the computer's system updates, osupdate.js).
import "./lang/da/updates.js";
import { $, $$, api, esc, fmtClock, icon, toast } from "./ui.js";
import { openModal, closeModal } from "./modal.js";
import { moduleOn, onMessage } from "./store.js";
import { LOCALE, t } from "./i18n.js";
import { isOwner } from "./role.js";

const sources = [];
const results = new Map();   // id -> {count, running, items}
let started = false, dialogOpen = false;
// "Check for updates" in the dialog: checking now, and what the last check found ({at, error}).
let checking = false, checked = null;
const app = { version: "", checkedAt: 0 };   // filled by the "app" source below
const timers = new Map();

export function registerUpdateSource(src) {
  if (sources.some((s) => s.id === src.id)) return;
  sources.push({ order: 50, messages: [], ...src });
  sources.sort((a, b) => a.order - b.order);
  if (started) listen(src) || refresh(src);
}

// Updates are the owner's job: people with another role (role.js) never see the update icon.
const active = (s) => (!s.module || moduleOn(s.module)) && isOwner();

async function refresh(src) {
  if (!active(src)) { results.delete(src.id); draw(); return; }
  try {
    const r = await src.load();
    if (r && (r.count > 0 || r.running)) results.set(src.id, r); else results.delete(src.id);
  } catch { results.delete(src.id); }
  draw();
}

const refreshAll = () => Promise.all(sources.map(refresh));

function later(src) {
  clearTimeout(timers.get(src.id));
  timers.set(src.id, setTimeout(() => refresh(src), 400));
}

function listen(src) {
  for (const type of src.messages || []) onMessage(type, () => later(src));
}

/** Called once after login: puts the button in the menu and starts looking. */
export function initUpdates() {
  if (started || !isOwner()) return;
  started = true;
  const btn = document.createElement("button");
  btn.id = "upd-btn";
  btn.type = "button";
  btn.className = "upd-btn";
  btn.onclick = openUpdates;
  ($("#upd-slot") || $(".sidebar")).append(btn);
  sources.forEach(listen);
  refreshAll();
  setInterval(refreshAll, 15 * 60 * 1000);
}

export const updateCount = () => [...results.values()].reduce((n, r) => n + (r.count || 0), 0);

function draw() {
  const btn = $("#upd-btn");
  if (!btn) return;
  const n = updateCount(), running = [...results.values()].some((r) => r.running);
  btn.classList.toggle("running", running);
  btn.classList.toggle("has", !!n || running);
  const label = running ? t("An update is running") : !n ? t("Updates and firmware") : n === 1 ? t("1 update ready") : t("{n} updates ready", { n });
  btn.title = label;
  btn.setAttribute("aria-label", label);
  btn.innerHTML = `${icon("update")}<span class="upd-label">${running ? t("Updating…") : t("Update")}</span>${n ? `<span class="upd-dot">${n > 99 ? "99+" : n}</span>` : ""}`;
  if (dialogOpen) renderDialog();
}

// ---------------------------------------------------------------- the dialog
const whenText = (sec) => {
  const d = new Date(sec * 1000);
  return d.toDateString() === new Date().toDateString() ? `${t("at")} ${fmtClock(d)}`
    : d.toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
};
// A slow source (system updates can take minutes) does not keep the dialog waiting; its result comes in later.
const atMost = (p, ms) => Promise.race([p, new Promise((ok) => setTimeout(ok, ms))]);

/** "Check for updates": every source that can look again does it now, then the dialog shows what it found. */
export async function checkNow() {
  if (checking) return;
  checking = true;
  checked = null;
  if (dialogOpen) renderDialog();
  const list = sources.filter((s) => s.check && active(s));
  const res = await Promise.allSettled(list.map((s) => atMost(Promise.resolve().then(() => s.check()), 30000)));
  const failed = res.findIndex((r, i) => r.status === "rejected" && list[i].id === "app");
  await refreshAll();
  checking = false;
  checked = { at: Date.now() / 1000, error: failed >= 0 ? res[failed].reason?.message || String(res[failed].reason) : "" };
  if (dialogOpen) renderDialog();
}

function checkRow(shown) {
  let text;
  if (checking) text = `<span class="spinner sm"></span><span>${t("Checking for updates…")}</span>`;
  else if (checked?.error) text = `${icon("alert")}<span>${t("Could not check: {why}", { why: esc(checked.error) })}</span>`;
  else if (checked && !shown) text = `${icon("check")}<span><strong>${t("You have the newest version.")}</strong> ${
    app.version ? t("Spoolmill {v}, checked just now.", { v: esc(app.version) }) : ""}</span>`;
  else if (checked) text = `${icon("check")}<span>${t("Checked just now.")}</span>`;
  else text = `<span>${app.version ? `${t("You have Spoolmill {v}.", { v: esc(app.version) })} ` : ""}${
    app.checkedAt ? t("Last checked {when}.", { when: esc(whenText(app.checkedAt)) }) : ""}</span>`;
  const cls = checking ? "" : checked?.error ? "err" : checked && !shown ? "ok" : "";
  return `<div class="upd-check ${cls}" aria-live="polite"><div class="upd-check-text">${text}</div>
    <button class="btn sm" data-check ${checking ? "disabled" : ""}>${icon("refresh")}<span>${checking ? t("Checking…") : t("Check for updates")}</span></button></div>`;
}

export function openUpdates() {
  dialogOpen = true;
  if (!checking) checked = null;
  openModal(`<div id="upd-dialog"></div>`, { wide: true, close: () => { dialogOpen = false; } });
  renderDialog();
  refreshAll();
}

function renderDialog() {
  const box = $("#upd-dialog");
  if (!box) { dialogOpen = false; return; }
  const shown = sources.filter((s) => results.has(s.id));
  const actions = [];
  const body = shown.map((s) => {
    const r = results.get(s.id);
    return `<section class="upd-src"><h3>${icon(s.icon || "update")}${esc(typeof s.title === "function" ? s.title() : s.title || s.id)}${
      r.running ? `<span class="spinner sm"></span>` : r.count ? `<span class="upd-count">${r.count}</span>` : ""}</h3>
      ${(r.items || []).map((it) => {
        const i = actions.push(it.action) - 1;
        return `<div class="upd-item"><div class="upd-text"><strong>${esc(it.title)}</strong>
          ${it.detail ? `<p>${esc(it.detail)}</p>` : ""}
          ${it.list?.length ? `<ul>${it.list.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
          ${it.note ? `<p class="upd-note">${icon("info")}<span>${esc(it.note)}</span></p>` : ""}</div>
          <div class="btn-row">${it.href ? `<a class="btn sm ${it.action ? "ghost" : ""}" href="${esc(it.href)}" ${/^https?:/.test(it.href) ? 'target="_blank" rel="noopener"' : "data-close"}>${esc(it.hrefLabel || t("Open"))}</a>` : ""}
          ${it.action ? `<button class="btn sm ${it.action.primary ? "primary" : ""}" data-act="${i}" ${it.action.disabled ? "disabled" : ""}>${esc(it.action.label)}</button>` : ""}</div></div>`;
      }).join("")}</section>`;
  }).join("");
  box.innerHTML = `<div class="upd-head"><span class="upd-logo">${icon("update", "lg")}</span><div><h2>${t("Updates")}</h2>
      <p>${shown.length ? t("Newer versions are ready. Nothing is installed until you press the button.")
        : checked?.error ? t("Spoolmill could not look for new versions right now.") : t("Everything is up to date.")}</p></div>
      <button class="btn ghost icon-only" data-x aria-label="${t("Close")}">${icon("x")}</button></div>${checkRow(shown.length)}${body}
    <div class="upd-links">${moduleOn("firmware") ? `<a class="upd-link" href="#/firmware" data-close>${icon("printer")}<span><strong>${t("Printer firmware")}</strong>
        <small>${t("Versions of every printer, and how to update them")}</small></span>${icon("chevron")}</a>` : ""}
      <a class="upd-link" href="#/system" data-close>${icon("shield")}<span><strong>${t("Backup & update")}</strong>
        <small>${t("Backups, restore and the Spoolmill version")}</small></span>${icon("chevron")}</a></div>`;
  $("[data-x]", box).onclick = closeModal;
  $("[data-check]", box).onclick = checkNow;
  $$("[data-close]", box).forEach((a) => a.addEventListener("click", () => closeModal()));
  $$("[data-act]", box).forEach((b) => b.onclick = async () => {
    const a = actions[+b.dataset.act];
    if (!a?.run) return;
    b.disabled = true;
    try { await a.run(); } catch (e) { toast(e.message, "err"); }
    b.disabled = false;
    refreshAll();
  });
}

// ---------------------------------------------------------------- built in: Spoolmill itself
registerUpdateSource({
  id: "app", order: 10, icon: "sparkles", title: () => t("Spoolmill"),
  messages: ["system.update"],
  check: () => api("/api/system/update/check", { method: "POST" }),
  async load() {
    const n = await api("/api/system/notice");
    Object.assign(app, { version: n.version || "", checkedAt: n.checked_at || 0 });
    const u = n.update;
    if (!u || !u.available) return { count: 0 };
    const title = u.new_version && u.new_version !== n.version ? t("Spoolmill {v} is ready", { v: u.new_version })
      : u.behind === 1 ? t("1 improvement to Spoolmill is ready") : t("{n} improvements to Spoolmill are ready", { n: u.behind });
    const list = (u.changes || []).slice(0, 6).map((c) => c.title);
    const more = (u.changes || []).length - list.length;
    if (more > 0) list.push(t("…and {n} more.", { n: more }));
    const item = { title, list, detail: n.version ? t("You have {v}.", { v: n.version }) : "" };
    if (u.blocked) Object.assign(item, { note: u.blocked, href: "#/system", hrefLabel: t("Open Backup & update") });
    else if (n.one_click) Object.assign(item, {
      note: n.install === "windows"
        ? t("Spoolmill takes a backup, downloads the new installer from GitHub, checks it and installs it. It takes a few minutes, and the printers keep printing.")
        : t("Spoolmill takes a backup first, then restarts. It takes about a minute, and the printers keep printing. If something goes wrong, it stays on the old version."),
      href: "#/system", hrefLabel: t("Read more"),
      action: { label: t("Update now"), primary: true, run: async () => {
        await api("/api/system/update", { method: "POST" });
        closeModal();
        location.hash = "#/system";
      } },
    });
    else if (n.install === "docker") Object.assign(item, {
      note: t("Spoolmill runs in Docker. Update it from the server with one command:") + " ./update.sh", href: "#/system", hrefLabel: t("Show me how") });
    else Object.assign(item, {
      note: t("To update, install the new version over this one. Your printers, files and settings stay."),
      href: u.url || n.releases_url, hrefLabel: t("Download") });
    return { count: 1, items: [item] };
  },
});
