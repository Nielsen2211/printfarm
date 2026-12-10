// One print from the history: what, where, when, how long, result, filament and cost, plus a reason and note.
// Used by the History and Statistics pages: openJob(id, { onSaved }).
import "./lang/da/stats.js";
import { t, LOCALE } from "./i18n.js";
import { esc, api, act, fmtDur, icon } from "./ui.js";
import { openModal, closeModal, fmtG, fmtMoney, fmtNum } from "./modal.js";
import { openPrinter } from "./printer-ui.js";
import { canRun } from "./role.js";
import { printerThumb } from "./pictures.js";

export const REASON_LABEL = {
  adhesion: t("Came loose from the plate"), spaghetti: t("Spaghetti / broke"), clog: t("Clogged nozzle"),
  filament: t("Filament ran out / got stuck"), layer_shift: t("Layer shift"), warping: t("Warping / lifted"),
  stopped: t("Stopped by me"), power: t("Power or network"), other: t("Other"), unknown: t("Not given"),
};

// outcome -> [status class, icon, label]; null = still printing
export const OUTCOME = {
  success: ["success", "check", t("Finished")],
  failed: ["failed", "alert", t("Failed")],
  cancelled: ["offline", "stop", t("Stopped")],
  null: ["printing", "printer", t("Printing")],
};
export const outcomeOf = (j) => OUTCOME[j.outcome] || OUTCOME.null;

/** Duration of a print in seconds (a running print counts up to now). */
export const jobSeconds = (j) => (j.ended_at || Date.now() / 1000) - j.started_at;

const when = (s) => new Date(s * 1000).toLocaleString(LOCALE, { dateStyle: "medium", timeStyle: "short" });

export async function openJob(id, { onSaved } = {}) {
  const [j, u, spools] = await Promise.all([act(() => api(`/api/stats/jobs/${id}`)), act(() => api(`/api/filament/jobs/${id}/usage`)),
    act(() => api("/api/filament/spools?include_empty=true"))]);
  if (!j || !u) return;
  const cur = j.currency || "kr";
  const running = !j.outcome;
  const readOnly = running || !canRun();  // view-only people see the print but cannot change it
  const [st, ic, label] = outcomeOf(j);
  const items = u.usage.length ? u.usage : [{ spool_id: null, grams: u.meta?.est_grams?.reduce((a, b) => a + b, 0) || 0 }];
  const spoolOpts = (sel) => `<option value="">${t("No specific spool (default price)")}</option>` + (spools || []).map((s) =>
    `<option value="${s.id}" ${s.id === sel ? "selected" : ""}>#${s.id} ${esc([s.color_name, s.material].filter(Boolean).join(" "))}${s.brand ? ` (${esc(s.brand)})` : ""}</option>`).join("");
  const est = u.meta?.est_time_s;
  const file = u.meta?.filename || j.filename;
  const m = openModal(`<h2>${esc(j.name || t("Print"))}</h2>
    <p><span class="badge st-${st}">${icon(ic)}${label}${j.outcome === "failed" && j.progress ? ` ${t("at {p}%", { p: Math.round(j.progress) })}` : ""}</span></p>
    ${j.error && !running ? `<div class="alert" style="margin-bottom:.8rem">${esc(t(j.error))}</div>` : ""}
    <dl class="kv">
      <dt>${t("Printer")}</dt><dd><button type="button" class="btn sm ghost" data-printer>${printerThumb(j.printer_id)}${esc(j.printer_name)}${icon("chevron")}</button></dd>
      <dt>${t("Started")}</dt><dd>${when(j.started_at)}</dd>
      ${j.ended_at ? `<dt>${t("Ended")}</dt><dd>${when(j.ended_at)}</dd>` : ""}
      <dt>${running ? t("Running for") : t("Print time")}</dt><dd>${fmtDur(jobSeconds(j))}</dd>
      ${est ? `<dt>${t("Slicer's time estimate")}</dt><dd>${fmtDur(est)}</dd>` : ""}
      ${file ? `<dt>${t("File")}</dt><dd style="overflow-wrap:anywhere">${esc(file)}</dd>` : ""}
      ${running ? "" : `<dt>${t("Filament")}</dt><dd>${j.usage_known ? `${fmtG(j.grams)} · ` : ""}${fmtMoney(j.filament_cost, cur)}</dd>
      <dt>${t("Power")} (${fmtNum(j.kwh, 2)} kWh)</dt><dd>${fmtMoney(j.energy_cost, cur)}</dd>
      <dt><strong>${t("Total")}</strong></dt><dd><strong>${fmtMoney(j.cost, cur)}</strong></dd>`}
    </dl>
    ${readOnly ? `${j.note ? `<p class="hint" style="margin:.8rem 0 0">${esc(j.note)}</p>` : ""}<div class="btn-row" style="margin-top:1rem"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Close")}</button></div>` : `
    <form class="form" id="uf" style="margin-top:1rem"><h3 style="margin:0;font-size:.95rem">${t("Filament use")}</h3>
      <p class="hint" style="margin:0">${u.usage.length ? (u.usage[0].source === "manual" ? t("Corrected by you.") : u.usage[0].source === "ams" ? t("Measured by the printer's AMS.") : t("Read from the sliced file.")) : t("Unknown: the file had no details. Enter the usage if you know it (the slicer shows it).")} ${t("If you correct the number, the spool is corrected too.")}</p>
      <div id="rows">${items.map((it, i) => `<div class="two" data-row="${i}"><div class="field"><select data-s aria-label="${t("Spool")}">${spoolOpts(it.spool_id)}</select></div>
        <div class="field"><div class="row"><input data-g type="number" min="0" step="0.1" aria-label="${t("Grams")}" value="${Math.round((it.grams || 0) * 10) / 10}"> <span class="hint">g</span></div></div></div>`).join("")}</div>
      ${j.outcome === "failed" ? `<div class="field"><label for="reason">${t("Why did it fail?")}</label><select id="reason"><option value="">${t("Don't know")}</option>
        ${Object.entries(REASON_LABEL).filter(([k]) => k !== "unknown").map(([k, l]) => `<option value="${k}" ${j.reason === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>` : ""}
      <div class="field"><label for="note">${t("Note")}</label><input id="note" value="${esc(j.note || "")}" maxlength="1000"></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Close")}</button><button class="btn primary">${t("Save")}</button></div></form>`}`, { wide: true });
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("[data-printer]").onclick = () => { closeModal(); openPrinter(j.printer_id); };
  const form = m.querySelector("#uf");
  if (!form) return;
  form.onsubmit = async (e) => {
    e.preventDefault();
    const rows = [...m.querySelectorAll("[data-row]")].map((r) => ({ spool_id: +r.querySelector("[data-s]").value || null, grams: +r.querySelector("[data-g]").value || 0 }));
    const changed = JSON.stringify(rows) !== JSON.stringify(items.map((it) => ({ spool_id: it.spool_id ?? null, grams: Math.round((it.grams || 0) * 10) / 10 })));
    if (changed && !(await act(() => api(`/api/filament/jobs/${j.id}/usage`, { method: "PUT", body: { items: rows } })))) return;
    const reason = m.querySelector("#reason")?.value ?? j.reason;
    if (!(await act(() => api(`/api/stats/jobs/${j.id}/note`, { method: "PUT", body: { reason: reason || null, note: m.querySelector("#note").value } }), t("Saved")))) return;
    closeModal();
    onSaved?.();
  };
}
