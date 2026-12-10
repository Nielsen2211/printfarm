// History: every print, newest first, with filters on printer and result and a search.
// A click opens the print itself (job-ui.js). #/history/<id> opens one print directly.
import "../lang/da/stats.js";
import { registerPage } from "../router.js";
import { $, api, esc, fmtDur, icon, pageHead, emptyState } from "../ui.js";
import { t, LOCALE } from "../i18n.js";
import { modalOpen } from "../modal.js";
import { openJob, outcomeOf, jobSeconds } from "../job-ui.js";
import { printerWithThumb } from "../pictures.js";

const PAGE = 100;
const RESULTS = [["", t("All")], ["success", t("Finished")], ["failed", t("Failed")], ["cancelled", t("Stopped")], ["running", t("Still printing")]];

// Kept while the app is open, so going back to History shows the same filter.
const view = { printer: "", outcome: "", q: "" };
let rows = [], more = false, seq = 0;

registerPage({
  id: "history", title: "History", icon: "history", order: 80,
  match: /^history(?:\/(\d+))?$/,
  render(main, [jobId]) {
    main.innerHTML = pageHead(t("History"), t("All prints, newest first.")) + `
      <div class="hist-filters">
        <label class="lib-search">${icon("search")}<input id="hq" type="search" autocomplete="off" spellcheck="false"
          placeholder="${t("Search prints")}" aria-label="${t("Search prints")}" value="${esc(view.q)}"></label>
        <select id="hp" aria-label="${t("Printer")}"><option value="">${t("All printers")}</option></select>
        <div class="hist-chips" role="group" aria-label="${t("Result")}">${RESULTS.map(([v, l]) =>
          `<button class="chip" data-o="${v}" aria-pressed="${view.outcome === v}">${l}</button>`).join("")}</div>
      </div>
      <div id="hist"><div class="empty"><span class="spinner"></span></div></div>`;
    api("/api/printers").then((ps) => {
      const sel = $("#hp");
      if (!sel) return;
      sel.insertAdjacentHTML("beforeend", ps.map((p) => `<option value="${p.id}" ${String(p.id) === view.printer ? "selected" : ""}>${esc(p.name)}</option>`).join(""));
    }).catch(() => {});
    $("#hp").onchange = (e) => { view.printer = e.target.value; load(); };
    main.querySelectorAll("[data-o]").forEach((b) => b.onclick = () => {
      view.outcome = b.dataset.o;
      main.querySelectorAll("[data-o]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      load();
    });
    let typing;
    $("#hq").oninput = (e) => { clearTimeout(typing); typing = setTimeout(() => { view.q = e.target.value; load(); }, 250); };
    load();
    if (jobId) openJob(+jobId, { onSaved: load });
    // running prints count up and new prints appear; refresh quietly while no dialog is open
    const timer = setInterval(() => { if (!modalOpen() && $("#hist") && !document.hidden) load(true); }, 30000);
    return () => { clearInterval(timer); clearTimeout(typing); };
  },
});

function query(limit, before) {
  const p = new URLSearchParams({ days: "0", limit: String(limit + 1) });
  if (view.printer) p.set("printer_id", view.printer);
  if (view.outcome) p.set("outcome", view.outcome);
  if (view.q.trim()) p.set("q", view.q.trim());
  if (before != null) p.set("before", String(before));
  return `/api/stats/jobs?${p}`;
}

async function load(quiet = false) {
  const my = ++seq;
  // a quiet refresh keeps the pages already shown
  const n = quiet ? Math.max(rows.length, PAGE) : PAGE;
  let got;
  try { got = await api(query(n)); }
  catch (e) { if (!quiet && $("#hist")) $("#hist").innerHTML = `<div class="panel">${emptyState({ art: "alert", title: e.message })}</div>`; return; }
  if (my !== seq || !$("#hist")) return;
  more = got.length > n;
  rows = got.slice(0, n);
  draw();
}

async function loadMore(btn) {
  btn.disabled = true;
  const my = ++seq;
  let got;
  try { got = await api(query(PAGE, rows[rows.length - 1].started_at)); } catch { btn.disabled = false; return; }
  if (my !== seq || !$("#hist")) return;
  more = got.length > PAGE;
  rows = rows.concat(got.slice(0, PAGE));
  draw();
}

const filtered = () => view.printer || view.outcome || view.q.trim();

function draw() {
  const box = $("#hist");
  if (!rows.length) {
    box.innerHTML = `<div class="panel">${filtered()
      ? emptyState({ art: "search", title: t("No prints match"), actions: `<button class="btn" data-reset>${t("Show all prints")}</button>` })
      : emptyState({ art: "history", title: t("No prints yet"), text: t("The history fills up by itself as your printers print."),
        actions: `<a class="btn primary" href="#/">${t("To the overview")}</a>` })}</div>`;
    box.querySelector("[data-reset]")?.addEventListener("click", () => {
      Object.assign(view, { printer: "", outcome: "", q: "" });
      $("#hq").value = ""; $("#hp").value = "";
      document.querySelectorAll("[data-o]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.o === "")));
      load();
    });
    return;
  }
  box.innerHTML = `${summary()}
    <div class="panel table-wrap"><table><thead><tr><th>${t("Print")}</th><th class="hide-sm">${t("Printer")}</th><th class="hide-sm">${t("Started")}</th><th>${t("Print time")}</th><th>${t("Result")}</th></tr></thead><tbody>
    ${rows.map((r) => {
      const [st, ic, label] = outcomeOf(r);
      const when = new Date(r.started_at * 1000).toLocaleString(LOCALE, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
      return `<tr class="link" data-job="${r.id}" tabindex="0"><td><strong>${esc(r.name || "–")}</strong><div class="hint"><span class="show-sm">${esc(r.printer_name)} · ${when}</span></div>${r.note ? `<div class="hint">${esc(r.note)}</div>` : ""}</td>
        <td class="hide-sm">${printerWithThumb(r.printer_id, r.printer_name)}</td>
        <td class="num hide-sm">${when}</td>
        <td class="num">${fmtDur(jobSeconds(r))}</td>
        <td><span class="badge st-${st}">${icon(ic)}${label}${r.outcome === "failed" && r.progress ? `<span class="hide-sm">${t("at {p}%", { p: Math.round(r.progress) })}</span>` : ""}</span></td></tr>`;
    }).join("")}</tbody></table>
    ${more ? `<div class="more-row"><button class="btn sm ghost" data-more>${t("Show more")}</button></div>` : ""}</div>`;
  box.querySelectorAll("tr[data-job]").forEach((tr) => {
    tr.onclick = () => openJob(+tr.dataset.job, { onSaved: load });
    tr.onkeydown = (e) => { if (e.key === "Enter") tr.onclick(); };
  });
  box.querySelector("[data-more]")?.addEventListener("click", (e) => loadMore(e.currentTarget));
}

/** One short line over the table: count, success rate and print time of what is shown. */
function summary() {
  const done = rows.filter((r) => r.outcome);
  if (!done.length) return "";
  const ok = done.filter((r) => r.outcome === "success").length, judged = done.filter((r) => r.outcome !== "cancelled").length;
  const secs = done.reduce((s, r) => s + jobSeconds(r), 0);
  const n = more ? t("Newest {n} prints", { n: rows.length }) : t("{n} prints", { n: done.length });
  return `<p class="hist-sum hint">${[n, judged ? `${Math.round((ok / judged) * 100)}% ${t("succeeded")}` : "", `${fmtDur(secs)} ${t("print time")}`].filter(Boolean).join(" · ")}</p>`;
}
