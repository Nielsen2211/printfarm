// Settings → Stored data: how long history, print files and logs are kept, with a daily automatic clean-up.
import "../lang/da/data.js";
import { registerPage } from "../router.js";
import { $, $$, act, api, confirmModal, esc, icon, pageHead } from "../ui.js";
import { LOCALE, t } from "../i18n.js";
import { moduleOn } from "../store.js";

const fmtSize = (b) => b >= 1e9 ? `${(b / 1e9).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} GB`
  : b >= 1e6 ? `${(b / 1e6).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} MB` : `${Math.max(0, Math.round(b / 1e3))} kB`;
const fmtDate = (s) => new Date(s * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" });

function choices(days) {
  const label = (d) => d === 0 ? t("Forever") : d % 365 === 0 ? (d === 365 ? t("1 year") : t("{n} years", { n: d / 365 }))
    : d >= 30 && d % 30 === 0 ? (d === 30 ? t("1 month") : t("{n} months", { n: d / 30 })) : t("{n} days", { n: d });
  return days.map((d) => ({ d, label: label(d) }));
}

const ROWS = [
  { key: "history_days", icon: "history", title: "Print history",
    text: "Each print with its time, result, filament use and notes. Statistics only cover what is kept. Maintenance hours are kept either way.",
    days: [0, 1825, 1095, 730, 365, 180, 90] },
  { key: "files_days", icon: "layers", title: "Print files", module: "queue",
    text: "Files in the library that were not printed or added for this long. Files in the queue or used by a product are never deleted.",
    days: [0, 730, 365, 180, 90, 60, 30] },
  { key: "queue_days", icon: "check", title: "Done jobs in the queue", module: "queue",
    text: "Finished and removed jobs in the queue's Done list.",
    days: [0, 365, 180, 90, 30, 14, 7] },
  { key: "notify_days", icon: "bell", title: "Sent notifications", module: "notify",
    text: "The list of messages sent to your phone.",
    days: [0, 365, 180, 90, 30, 7] },
];

function wouldDelete(w) {
  const parts = [];
  if (w.prints) parts.push(t(w.prints === 1 ? "{n} print" : "{n} prints", { n: w.prints }));
  if (w.files) parts.push(t(w.files === 1 ? "{n} file ({size})" : "{n} files ({size})", { n: w.files, size: fmtSize(w.file_bytes) }));
  if (w.queue_jobs) parts.push(t(w.queue_jobs === 1 ? "{n} done job" : "{n} done jobs", { n: w.queue_jobs }));
  if (w.notifications) parts.push(t(w.notifications === 1 ? "{n} notification" : "{n} notifications", { n: w.notifications }));
  return parts;
}

registerPage({
  id: "data", title: "Stored data", icon: "archive", nav: false, order: 93,
  match: /^data$/,
  render(main) {
    let alive = true, data = null;
    const draw = () => {
      if (!alive || !data) return;
      const u = data.usage, s = data.settings, w = wouldDelete(data.would_delete);
      const rows = ROWS.filter((r) => !r.module || moduleOn(r.module));
      main.innerHTML = pageHead(t("Stored data"), t("Choose how long Spoolmill keeps your history and files. Everything stays on this computer."),
        `<a class="btn ghost" href="#/settings">${icon("back")}${t("Settings")}</a>`) +
        `<div class="stack" style="max-width:860px">
        <div class="stats">
          <div class="stat"><span class="si">${icon("history")}</span><div><div class="v">${(u.prints).toLocaleString(LOCALE)}</div>
            <div class="l">${t("prints in the history")}${u.oldest_print ? ` · ${t("since {date}", { date: fmtDate(u.oldest_print) })}` : ""}</div></div></div>
          <div class="stat"><span class="si">${icon("layers")}</span><div><div class="v">${fmtSize(u.files_bytes)}</div>
            <div class="l">${t("{n} print files", { n: u.files })}</div></div></div>
          <div class="stat"><span class="si">${icon("archive")}</span><div><div class="v">${fmtSize(u.database_bytes)}</div><div class="l">${t("database")}</div></div></div>
          <div class="stat"><span class="si">${icon("shield")}</span><div><div class="v">${fmtSize(u.backups_bytes)}</div><div class="l">${t("backups")}</div></div></div>
        </div>
        <section class="panel"><div style="padding:1.3rem 1.5rem .3rem"><h2>${t("Keep for")}</h2>
          <p class="muted" style="margin:.3rem 0 .6rem">${t("Older data is deleted automatically once a day.")}</p></div>
          <div class="toggle-list">${rows.map((r) => `<label class="toggle-row"><span class="ti">${icon(r.icon)}</span>
            <div><strong>${t(r.title)}</strong><p>${t(r.text)}</p></div>
            <select class="input" data-k="${r.key}">${choices(r.days.includes(s[r.key]) ? r.days : [...r.days, s[r.key]]).map((c) =>
              `<option value="${c.d}" ${c.d === s[r.key] ? "selected" : ""}>${esc(c.label)}</option>`).join("")}</select></label>`).join("")}
            <div class="toggle-row"><span class="ti">${icon("camera")}</span>
              <div><strong>${t("Camera pictures")}</strong><p>${t("Never stored. Spoolmill only shows the live picture.")}</p></div><span class="tag">${t("Not stored")}</span></div>
            <div class="toggle-row"><span class="ti">${icon("shield")}</span>
              <div><strong>${t("Backups")}</strong><p>${t("How many backups to keep is set on the Backup page.")}</p></div>
              <a class="btn sm ghost" href="#/system">${t("Open")}</a></div>
          </div></section>
        <section class="card pad-lg"><div class="row" style="flex-wrap:wrap;gap:1rem">
          <div style="flex:1;min-width:240px"><h2>${t("Clean up now")}</h2>
          <p class="muted" style="margin:.3rem 0 0">${w.length ? t("With these choices, this is deleted: {list}.", { list: w.join(", ") }) : t("Nothing is old enough to delete.")}
            ${data.last_run ? `<br><span class="hint">${t("Last clean-up: {date}", { date: new Date(data.last_run * 1000).toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) })}</span>` : ""}</p></div>
          <button class="btn ${w.length ? "danger" : ""}" id="runnow" ${w.length ? "" : "disabled"}>${icon("trash")}${t("Clean up now")}</button></div></section>
        </div>`;
      bind(w);
    };

    const bind = (w) => {
      $$("[data-k]", main).forEach((sel) => sel.onchange = async () => {
        const key = sel.dataset.k, value = Number(sel.value);
        const preview = await act(() => api("/api/retention/preview", { method: "POST", body: { [key]: value } }));
        if (!preview) return;
        const lost = wouldDelete(preview);
        if (lost.length && !(await confirmModal(t("Delete old data?"),
          t("From now on, older data is deleted automatically. Right away this deletes: {list}. A backup taken before is not changed.", { list: lost.join(", ") }),
          t("Save"), true))) { sel.value = String(data.settings[key]); return; }
        const r = await act(() => api("/api/retention", { method: "PUT", body: { [key]: value } }), t("Saved"));
        if (r) { data = r; draw(); }
      });
      $("#runnow", main).onclick = async () => {
        if (!(await confirmModal(t("Clean up now?"), t("This deletes: {list}.", { list: w.join(", ") }), t("Clean up now"), true))) return;
        const r = await act(() => api("/api/retention/run", { method: "POST" }), t("Cleaned up"));
        if (r) { data = r; draw(); }
      };
    };

    main.innerHTML = pageHead(t("Stored data")) + `<div class="spinner"></div>`;
    act(() => api("/api/retention")).then((r) => { data = r; draw(); });
    return () => { alive = false; };
  },
});
