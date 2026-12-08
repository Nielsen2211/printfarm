// Off-site backup: a card on Backup & update (mountOffsite, used by pages/system.js). Off until the owner turns it on;
// then every backup is also copied to a network folder, S3-compatible storage, WebDAV or another folder.
import "./lang/da/offsite.js";
import { $, $$, act, api, esc, icon, toast } from "./ui.js";
import { openModal, closeModal } from "./modal.js";
import { LOCALE, t } from "./i18n.js";

const PLACES = {
  smb: {
    name: t("Network folder"), tag: t("NAS or Windows share"), icon: "wifi",
    fields: [
      { key: "address", label: t("Address of the shared folder"), placeholder: "\\\\nas\\backup\\spoolmill",
        hint: t("The computer's name or IP address, then the shared folder. A folder inside it is made if missing.") },
      { key: "username", label: t("User name"), optional: true },
      { key: "password", label: t("Password"), secret: true, optional: true },
    ],
  },
  s3: {
    name: t("Cloud storage (S3)"), tag: "Backblaze, Amazon, Cloudflare R2, MinIO", icon: "archive",
    fields: [
      { key: "endpoint", label: t("Address (endpoint)"), placeholder: "https://s3.eu-central-003.backblazeb2.com",
        hint: t("Your provider shows it next to the bucket.") },
      { key: "bucket", label: t("Bucket") },
      { key: "access_key", label: t("Access key") },
      { key: "secret_key", label: t("Secret key"), secret: true },
      { key: "folder", label: t("Folder in the bucket"), placeholder: "spoolmill", optional: true, more: true },
      { key: "region", label: t("Region"), placeholder: t("found by itself"), optional: true, more: true },
    ],
  },
  webdav: {
    name: "WebDAV", tag: "Nextcloud, ownCloud, Synology", icon: "upload",
    fields: [
      { key: "url", label: t("WebDAV address of the folder"), placeholder: "https://cloud.example.com/remote.php/dav/files/you/Spoolmill",
        hint: t("In Nextcloud: Files, then Settings at the bottom left. Add a folder name at the end.") },
      { key: "username", label: t("User name") },
      { key: "password", label: t("Password or app password"), secret: true },
    ],
  },
  folder: {
    name: t("Folder on this computer"), tag: t("USB stick or mounted NAS"), icon: "folder",
    fields: [
      { key: "path", label: t("Folder"), placeholder: "/media/usb/spoolmill",
        hint: t("A USB stick, or a NAS folder mounted on this computer (NFS or SMB).") },
    ],
  },
};

const fmtWhen = (s) => {
  const d = Date.now() / 1000 - s;
  if (d < 90) return t("just now");
  if (d < 3600) return t("{n} min ago", { n: Math.round(d / 60) });
  if (d < 86400) return t("{n} hours ago", { n: Math.round(d / 3600) });
  return new Date(s * 1000).toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
};
const fmtSize = (b) => b == null ? "–" : b >= 1e9 ? `${(b / 1e9).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} GB`
  : b >= 1e6 ? `${(b / 1e6).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} MB` : `${Math.max(1, Math.round(b / 1e3))} kB`;

let st = null, host = null, changed = null;

/** Draw the card into el; onChange() is called when the local backup list changes (a backup fetched back). */
export function mountOffsite(el, { onChange } = {}) {
  host = el; changed = onChange;
  load();
  return () => { host = null; };
}

export async function reloadOffsite() { if (host) await load(); }

async function load() {
  const s = await api("/api/offsite").catch(() => null);
  if (!s || !host) return;
  st = s;
  draw();
}

function draw() {
  const p = PLACES[st.kind];
  host.innerHTML = `<section class="card pad-lg off">
    <div class="toggle-list"><label class="toggle-row off-row"><span class="ti">${icon("shield")}</span>
      <div><strong>${t("Keep a copy away from this computer")}</strong>
        <p>${st.enabled ? t("Every backup also goes to {place}.", { place: `<b>${esc(st.label || p?.name || "")}</b>` })
          : t("So the backups survive if this computer or its SD card breaks. On a network folder or in the cloud.")}</p>
        ${st.enabled ? status() : ""}</div>
      <span class="switch"><input type="checkbox" id="off-on" ${st.enabled ? "checked" : ""}><span></span></span></label></div>
    ${st.enabled ? `<div class="btn-row" style="margin-top:.9rem">
      <button class="btn sm" id="off-send" ${st.busy ? "disabled" : ""}>${st.busy ? `<span class="spinner sm"></span>${t("Sending…")}` : `${icon("upload")}${t("Send now")}`}</button>
      <button class="btn sm ghost" id="off-list">${icon("archive")}${t("Backups there")}</button>
      <span class="spacer"></span><button class="btn sm ghost" id="off-edit">${icon("settings")}${t("Change")}</button></div>` : ""}
  </section>`;
  $("#off-on", host).onchange = (e) => {
    if (e.target.checked) { e.target.checked = false; setup(); } else turnOff(e.target);
  };
  $("#off-send", host)?.addEventListener("click", sendNow);
  $("#off-list", host)?.addEventListener("click", listThere);
  $("#off-edit", host)?.addEventListener("click", () => setup(st.kind));
}

function status() {
  if (st.last_error) return `<div class="alert warn" style="margin-top:.6rem">${icon("alert")}<span>${esc(st.last_error)}${st.pending ? ` ${t("Spoolmill tries again every hour.")}` : ""}</span></div>`;
  if (st.last_ok_at) return `<p class="sys-line off-ok"><span class="sys-ok">${icon("check")}${t("Last copy")}: <b>${esc(fmtWhen(st.last_ok_at))}</b></span></p>`;
  return `<p class="hint">${t("The next backup is copied there. Press Send now to copy the newest one right away.")}</p>`;
}

async function turnOff(input) {
  const r = await act(() => api("/api/offsite/off", { method: "POST" }), t("Turned off. The copies already there stay."));
  if (r) { st = r; draw(); } else input.checked = true;
}

async function sendNow(e) {
  const b = e.currentTarget;
  b.disabled = true; b.innerHTML = `<span class="spinner sm"></span>${t("Sending…")}`;
  await act(() => api("/api/offsite/send", { method: "POST" }), t("The newest backup is copied."));
  load();
}

// ---------------------------------------------------------------- setup dialog
function setup(kind = null) {
  if (!kind) {
    const m = openModal(`<h2>${t("Where should the copy go?")}</h2>
      <p class="hint">${t("Pick a place that is not this computer. You can change it later.")}</p>
      <div class="svc-pick off-pick">${Object.entries(PLACES).map(([k, s]) => `<button type="button" class="svc" data-kind="${k}">
        <span class="svc-icon">${icon(s.icon)}</span><span><strong>${esc(s.name)}</strong><small>${esc(s.tag)}</small></span></button>`).join("")}</div>
      <div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${t("Cancel")}</button></div>`, { wide: true });
    m.querySelector("[data-close]").onclick = closeModal;
    $$("[data-kind]", m).forEach((b) => b.onclick = () => setup(b.dataset.kind));
    return;
  }
  const p = PLACES[kind], cfg = st.config[kind] || {};
  const field = (f) => `<div class="field"><label for="of-${f.key}">${f.label}${f.optional ? ` <span class="hint">(${t("optional")})</span>` : ""}</label>
    <input id="of-${f.key}" data-key="${f.key}" autocomplete="off" type="${f.secret ? "password" : "text"}" ${f.optional || (f.secret && cfg[f.key]) ? "" : "required"}
      value="${f.secret ? "" : esc(cfg[f.key] || "")}" placeholder="${esc(f.secret && cfg[f.key] ? t("saved, leave empty to keep") : f.placeholder || "")}">
    ${f.hint ? `<span class="hint">${f.hint}</span>` : ""}</div>`;
  const main = p.fields.filter((f) => !f.more), more = p.fields.filter((f) => f.more);
  const m = openModal(`<h2>${esc(p.name)}</h2>
    <form class="form" id="off-form">
      ${main.map(field).join("")}
      <details class="more"><summary>${t("More")}</summary>${more.map(field).join("")}
        <div class="field"><label for="of-keep">${t("Nightly copies to keep there")}</label>
          <input id="of-keep" type="number" min="1" max="365" value="${st.keep}" style="max-width:7rem"></div></details>
      <div id="off-msg"></div>
      <div class="btn-row"><button type="button" class="btn ghost" id="off-back">${icon("back")}${t("Other place")}</button>
        <span class="spacer"></span><button type="button" class="btn" id="off-test">${t("Test")}</button>
        <button class="btn primary">${st.enabled ? t("Save") : t("Turn on")}</button></div>
    </form>`, { wide: true });
  const read = () => Object.fromEntries($$("[data-key]", m).map((i) => [i.dataset.key, i.value.trim()]));
  const msg = (cls, text) => { $("#off-msg", m).innerHTML = `<div class="alert ${cls}">${icon(cls === "ok" ? "check" : "alert")}<span>${esc(text)}</span></div>`; };
  $("#off-back", m).onclick = () => setup();
  $("#off-test", m).onclick = async (e) => {
    const b = e.currentTarget; b.disabled = true; b.innerHTML = `<span class="spinner sm"></span>${t("Testing…")}`;
    try { await api("/api/offsite/test", { method: "POST", body: { kind, config: read() } }); msg("ok", t("It works. Spoolmill can write there.")); }
    catch (err) { msg("warn", err.message); }
    b.disabled = false; b.textContent = t("Test");
  };
  $("#off-form", m).onsubmit = async (e) => {
    e.preventDefault();
    const b = $("button.primary", m); b.disabled = true; b.innerHTML = `<span class="spinner sm"></span>${t("Testing…")}`;
    try {
      st = await api("/api/offsite", { method: "PUT", body: { kind, config: read(), enabled: true, keep: Number($("#of-keep", m).value) || st.keep } });
      closeModal();
      toast(t("Done. Every backup is now also copied to {place}.", { place: st.label }), "ok");
      if (host) draw();
    } catch (err) {
      msg("warn", err.message);
      b.disabled = false; b.textContent = st.enabled ? t("Save") : t("Turn on");
    }
  };
}

// ---------------------------------------------------------------- backups there
async function listThere() {
  const m = openModal(`<h2>${t("Backups there")}</h2><div id="off-rl"><div class="empty"><span class="spinner"></span></div></div>
    <div class="btn-row" style="margin-top:1rem"><span class="spacer"></span><button class="btn" data-close>${t("Close")}</button></div>`, { wide: true });
  m.querySelector("[data-close]").onclick = closeModal;
  let list;
  try { list = await api("/api/offsite/backups"); }
  catch (err) { $("#off-rl", m).innerHTML = `<div class="alert warn">${icon("alert")}<span>${esc(err.message)}</span></div>`; return; }
  const box = $("#off-rl", m);
  if (!box) return;
  if (!list.length) { box.innerHTML = `<p class="muted">${t("No backups there yet.")}</p>`; return; }
  box.innerHTML = `<p class="hint">${t("Fetch a backup to put it in your list here. Then restore it from the list.")}</p>
    <div class="panel"><div class="table-wrap"><table><tbody>${list.map((b) => `<tr><td><strong>${esc(fmtWhen(b.created_at))}</strong>
      <div class="hint">${esc(b.name.endsWith("-auto.zip") ? t("Nightly") : t("Taken by you"))}</div></td><td>${fmtSize(b.size)}</td>
      <td><div class="btn-row end">${b.here ? `<span class="tag">${t("Also here")}</span>` : `<button class="btn sm" data-fetch="${esc(b.name)}">${icon("download")}${t("Fetch")}</button>`}</div></td></tr>`).join("")}
    </tbody></table></div></div>`;
  $$("[data-fetch]", box).forEach((b) => b.onclick = async () => {
    b.disabled = true; b.innerHTML = `<span class="spinner sm"></span>${t("Fetching…")}`;
    const r = await act(() => api(`/api/offsite/backups/${encodeURIComponent(b.dataset.fetch)}/fetch`, { method: "POST" }),
      t("Fetched. It is in Your backups now, ready to restore."));
    if (r) { b.replaceWith(Object.assign(document.createElement("span"), { className: "tag", textContent: t("Also here") })); changed?.(); }
    else { b.disabled = false; b.innerHTML = `${icon("download")}${t("Fetch")}`; }
  });
}
