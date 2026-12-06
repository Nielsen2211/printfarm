// Shared by the print room pages (pages/inhouse.js) and the colleagues' request page (request.js):
// statuses, priorities, formatting and the activity list of a request.
import "./lang/da/inhouse.js";
import { esc, icon } from "./ui.js";
import { LOCALE, t } from "./i18n.js";

// status -> [colour class, print room label, requester label, icon]
export const STATUS = {
  new: ["clear_plate", "Waiting for approval", "Received", "inbox"],
  question: ["paused", "Question asked", "Question for you", "chat"],
  visit: ["preparing", "Visit planned", "Visit planned", "pin"],
  designing: ["preparing", "Designing", "Being designed", "ruler"],
  prototype: ["ready", "Prototype to try", "Try the prototype", "sparkles"],
  approved: ["idle", "Needs a print file", "Approved", "check"],
  queued: ["idle", "In the queue", "In the queue", "layers"],
  printing: ["printing", "Printing", "Printing", "printer"],
  printed: ["finished", "Printed: check and release", "Printed, being checked", "check"],
  ready: ["success", "Ready for pickup", "Ready for pickup", "box"],
  collected: ["offline", "Picked up", "Picked up", "check"],
  rejected: ["failed", "Declined", "Declined", "x"],
  cancelled: ["cancelled", "Cancelled", "Cancelled", "x"],
};
export const OPEN = ["new", "question", "visit", "designing", "prototype", "approved", "queued", "printing", "printed", "ready"];
export const DESIGN = ["visit", "designing", "prototype"];

export const PRIORITY = {
  urgent: ["failed", "Urgent", "A machine or line is standing still"],
  high: ["paused", "High", "Needed soon, it's holding up work"],
  normal: ["idle", "Normal", "Normal, when there's time"],
  low: ["offline", "Low", "Nice to have, no rush"],
};

export const statusBadge = (s, portal = false) => {
  const [cls, a, b, ic] = STATUS[s] || STATUS.new;
  return `<span class="badge st-${cls}">${icon(ic)}${esc(t(portal ? b : a))}</span>`;
};
export const priorityTag = (p) => p && p !== "normal"
  ? `<span class="ih-prio ih-prio-${p}">${p === "urgent" ? icon("alert") : ""}${esc(t(PRIORITY[p][1]))}</span>` : "";
/** The name of the "Non-production" category (the print room can rename it). */
export const extrasLabel = (s) => (s && s.personal_label) || t("Non-production");
export const kindTag = (r, s) => (r.kind === "design" ? `<span class="tag ih-design">${icon("ruler")}${t("Design")}</span>`
  : r.kind === "file" ? `<span class="tag ih-file">${icon("upload")}${t("Own file")}</span>` : "")
  + (r.personal ? `<span class="tag ih-extra">${icon("sparkles")}${esc(extrasLabel(s))}</span>` : "");

export const fmtDate = (ts) => ts ? new Date(ts * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short" }) : "";
export const fmtDateTime = (ts) => ts ? new Date(ts * 1000).toLocaleString(LOCALE, { dateStyle: "medium", timeStyle: "short" }) : "";
export const fmtDay = (s) => s ? new Date(s.length > 10 ? s : s + "T12:00").toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" }) : "";
export const fmtVisit = (s) => s ? new Date(s).toLocaleString(LOCALE, { weekday: "long", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
export const fmtSize = (b) => b >= 1048576 ? `${(b / 1048576).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} MB` : `${Math.max(1, Math.round(b / 1024))} KB`;
export const today = () => new Date().toISOString().slice(0, 10);

/** "Today 14:30", "Tomorrow 08:00", "Thursday 10:15" or a date, for an expected-ready time. */
export function fmtEta(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), now = new Date();
  const days = Math.round((new Date(d.toDateString()) - new Date(now.toDateString())) / 86400000);
  const clock = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  if (days <= 0) return t("today at {time}", { time: clock });
  if (days === 1) return t("tomorrow at {time}", { time: clock });
  if (days < 7) return `${d.toLocaleDateString(LOCALE, { weekday: "long" })} ${clock}`;
  return d.toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
}

/** One line under a request: what happens next, in plain words. */
export function nextStep(r, portal = false) {
  const s = r.status;
  if (s === "new") return portal ? t("The print room will look at it soon.") : (r.kind === "design" ? t("Plan a visit, ask a question or start designing.") : t("Approve it, ask a question or decline."));
  if (s === "question") return portal ? t("Answer the question below.") : t("Waiting for an answer.");
  if (s === "visit") return r.visit_kind === "dropoff"
    ? (portal ? t("Bring the part or components to the print room{when}.", { when: r.visit_at ? " " + t("by {date}", { date: fmtVisit(r.visit_at) }) : "" }) : t("They bring the part to you{when}.", { when: r.visit_at ? " " + t("by {date}", { date: fmtVisit(r.visit_at) }) : "" }))
    : (r.visit_at ? t("Visit to measure: {date}", { date: fmtVisit(r.visit_at) }) : t("A visit to measure will be planned."));
  if (s === "designing") return portal ? t("The print room is designing a solution.") : t("Print a prototype when the design is ready.");
  if (s === "prototype") return portal ? t("Try the prototype and tell us if it fits.") : t("Waiting for them to try the prototype.");
  if (s === "approved") return portal ? t("Approved. It goes in the print queue soon.") : t("Choose a print file to send it to the queue.");
  if (s === "queued") return r.eta ? t("Expected ready {when}", { when: fmtEta(r.eta) }) : t("Waiting for a free printer.");
  if (s === "printing") return r.eta ? t("Expected ready {when}", { when: fmtEta(r.eta) }) : t("Printing now.");
  if (s === "printed") return portal ? t("Printed. The print room checks it before you can pick it up.") : t("Check the parts, then release them for pickup.");
  if (s === "ready") return portal ? t("Ready! Pick it up and press \"Picked up\".") : t("Waiting to be picked up.");
  return "";
}

const EVENT_TEXT = {  // fixed texts the server stores in English
  "Approved automatically": () => t("Approved automatically"),
  "Opened again": () => t("Opened again"),
  "Prototype sent to the queue": () => t("Prototype sent to the queue"),
};
const who = (w) => ({ "Print room": t("Print room"), Automatic: t("Automatic") }[w] || w);

/** The activity list of a request: status changes, messages and (print room only) notes. */
export function timeline(r, portal = false) {
  const items = (r.events || []).map((e) => {
    let text = EVENT_TEXT[e.text] ? EVENT_TEXT[e.text]() : e.text;
    if (text.startsWith("Prototype printing on ")) text = t("Prototype printing on {name}", { name: text.slice(22) });
    if (text.startsWith("It fits!")) text = t("It fits!") + text.slice(8);
    if (e.kind === "status") {
      const label = STATUS[e.status] ? t(portal ? STATUS[e.status][2] : STATUS[e.status][1]) : e.status;
      const extra = e.status === "printing" && text ? t("on {name}", { name: text }) : text;
      return `<li class="ih-ev st-${(STATUS[e.status] || STATUS.new)[0]}"><span class="ih-dot"></span><div>
        <div class="ih-ev-head"><strong>${esc(label)}</strong><span class="faint">${esc(who(e.who))} · ${fmtDateTime(e.at)}</span></div>
        ${extra ? `<p>${esc(extra)}</p>` : ""}</div></li>`;
    }
    if (e.kind === "misprint") {
      const why = text === "failed" ? t("The print failed. It is printed again automatically.")
        : text === "cancelled" ? t("The print was stopped before it finished. It is printed again automatically.")
          : text ? t("Found bad when checked: {why}. It is printed again.", { why: text }) : t("Found bad when checked. It is printed again.");
      return `<li class="ih-ev st-failed"><span class="ih-dot"></span><div>
        <div class="ih-ev-head"><strong>${t("Misprint")}</strong><span class="faint">${esc(who(e.who))} · ${fmtDateTime(e.at)}</span></div><p>${esc(why)}</p></div></li>`;
    }
    const mine = e.kind === "note";
    return `<li class="ih-ev ih-msg ${mine ? "ih-note" : ""}"><span class="ih-dot">${icon(mine ? "lock" : "chat")}</span><div>
      <div class="ih-ev-head"><strong>${esc(who(e.who))}</strong>${mine ? `<span class="tag">${t("Only the print room sees this")}</span>` : ""}<span class="faint">${fmtDateTime(e.at)}</span></div>
      <p>${esc(text)}</p></div></li>`;
  });
  return `<ol class="ih-timeline">${items.join("")}</ol>`;
}

/** Things to buy for a design request. */
export function buyList(r, editable = false) {
  if (!r.buy?.length && !editable) return "";
  return `<ul class="ih-buy">${(r.buy || []).map((b) => `<li class="${b.done ? "done" : ""}">
    ${editable ? `<input type="checkbox" data-buy="${b.id}" ${b.done ? "checked" : ""} aria-label="${t("Bought")}">` : `<span class="ih-check">${b.done ? icon("check") : ""}</span>`}
    <span class="grow">${b.qty !== 1 ? `<b>${b.qty.toLocaleString(LOCALE)} ×</b> ` : ""}${esc(b.text)}
      ${b.link ? ` <a href="${esc(b.link)}" target="_blank" rel="noopener noreferrer">${t("link")}</a>` : ""}</span>
    ${editable ? `<button type="button" class="btn ghost sm icon-only" data-buy-del="${b.id}" aria-label="${t("Remove")}">${icon("x")}</button>` : ""}</li>`).join("")}</ul>`;
}
