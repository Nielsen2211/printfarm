import "../lang/da/stats.js";
import { registerPage } from "../router.js";
import { $, api, emptyState, esc, fmtDur, icon, pageHead } from "../ui.js";
import { t, LOCALE } from "../i18n.js";
import { openPrinter } from "../printer-ui.js";

const OUT = {
  success: ["success", "check", "Finished"],
  failed: ["failed", "alert", "Failed"],
  cancelled: ["offline", "stop", "Stopped"],
  null: ["printing", "printer", "I gang"],
};

registerPage({
  id: "history", title: "History", icon: "history", order: 80,
  match: /^history$/,
  async render(main) {
    main.innerHTML = pageHead(t("History"), t("All prints, newest first.")) + `<div class="panel" id="hist"><div class="empty"><span class="spinner"></span></div></div>`;
    let rows;
    try { rows = await api("/api/history?limit=500"); } catch (e) { $("#hist").innerHTML = emptyState({ art: "alert", title: e.message }); return; }
    if (!$("#hist")) return;
    const done = rows.filter((r) => r.outcome);
    const ok = done.filter((r) => r.outcome === "success").length;
    const hours = done.reduce((s, r) => s + (r.ended_at - r.started_at), 0) / 3600;
    $("#hist").outerHTML = rows.length ? `
      <div class="stats" style="margin-bottom:1rem">
        ${stat("success", "check", ok, t("prints done"))}
        ${stat("failed", "alert", done.length - ok, t("failed or stopped"))}
        ${stat("printing", "clock", `${Math.round(hours)}<small> ${t("h")}</small>`, t("total print time"))}
        ${stat("ready", "sparkles", done.length ? `${Math.round((ok / done.length) * 100)}<small>%</small>` : "–", t("succeeded"))}
      </div>
      <div class="panel table-wrap"><table><thead><tr><th>${t("Print")}</th><th class="hide-sm">${t("Printer")}</th><th class="hide-sm">${t("Started")}</th><th>${t("Duration")}</th><th>${t("Result")}</th></tr></thead><tbody>
      ${rows.map((r) => {
        const [st, ic, label] = OUT[r.outcome] || OUT.null;
        const when = new Date(r.started_at * 1000).toLocaleString(LOCALE, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
        return `<tr class="link" data-p="${r.printer_id}"><td><strong>${esc(r.name || "–")}</strong><div class="hint"><span class="show-sm">${esc(r.printer_name)} · ${when}</span></div></td><td class="hide-sm">${esc(r.printer_name)}</td>
          <td class="num hide-sm">${when}</td>
          <td class="num">${fmtDur((r.ended_at || Date.now() / 1000) - r.started_at)}</td>
          <td><span class="badge st-${st}">${icon(ic)}${t(label)}</span></td></tr>`;
      }).join("")}</tbody></table></div>`
      : `<div class="panel">${emptyState({ art: "history", title: t("No prints yet"), text: t("The history fills up by itself as your printers print.") })}</div>`;
    main.querySelectorAll("tr.link").forEach((r) => r.onclick = () => openPrinter(+r.dataset.p));
  },
});

const stat = (st, ic, v, l) => `<div class="card stat st-${st}" style="cursor:default"><span class="si">${icon(ic)}</span><span><div class="v">${v}</div><div class="l">${esc(l)}</div></span></div>`;
