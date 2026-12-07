// In-house production, the print room's side: requests from colleagues, design requests, spare parts,
// departments and people, usage per department, and the request page's link/poster. API: /api/inhouse/...
// Colleagues use their own page, /request (static/request.js), and never see this.
import "../inhouse-common.js";
import { registerPage } from "../router.js";
import { registerDashboardSection, registerPrinterCardNote, registerSettingsSection } from "../extensions.js";
import { registerTourStep } from "../tour.js";
import { registerSetupStep } from "../setup.js";
import { LOCALE, t } from "../i18n.js";
import { $, $$, act, api, confirmModal, emptyState, esc, icon, pageHead, toast, deferWhileTouching } from "../ui.js";
import { moduleOn, onMessage, reloadSettings, store } from "../store.js";
import { closeModal, fmtG, openModal, statTile } from "../modal.js";
import { qrSvg } from "../qr.js";
import { mountBrandEditor } from "../inhouse-brand.js";
import { EVENT_LABEL } from "./notify.js";
import {
  DESIGN, OPEN, PRIORITY, STATUS, buyList, extrasLabel, fmtDate, fmtDay, fmtEta, fmtSize, fmtVisit, kindTag, nextStep,
  priorityTag, statusBadge, timeline, today,
} from "../inhouse-common.js";

EVENT_LABEL.inhouse_request = [t("New request"), t("When a colleague sends a request on the request page.")];
EVENT_LABEL.inhouse_urgent = [t("Urgent request"), t("When a request is marked urgent: a machine or line is standing still.")];
EVENT_LABEL.inhouse_reply = [t("Answer from a colleague"), t("When someone answers a question, tries a prototype or cancels.")];
EVENT_LABEL.inhouse_signup = [t("New account to approve"), t("When a colleague creates an account on the request page and waits for you.")];

const S = { el: null, path: "", filter: "open", q: "", dept: "", hold: false, files: null, settings: null, accounts: 0 };
const TABS = [
  ["", "Requests", "inbox"],
  ["parts", "Spare parts", "box"],
  ["people", "Departments & people", "users"],
  ["stats", "Statistics", "chart"],
  ["usage", "Usage", "spool"],
  ["share", "Request page", "qr"],
];
const num = (v, d = 0) => Number(v || 0).toLocaleString(LOCALE, { maximumFractionDigits: d });
const hours = (s) => num((s || 0) / 3600, 1);
export const portalUrl = () => (store.settings["notify.app_url"] || location.origin).replace(/\/$/, "") + "/request";
/** The request page for colleagues is open (the print room can switch it off and keep the rest). */
export const portalOn = () => store.settings["inhouse.portal"] !== false;

// ---------------------------------------------------------------- page shell
let refreshTimer;
function scheduleRefresh() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    if (!S.el?.isConnected || !$("#modal").hidden || S.hold) return;
    const a = document.activeElement;
    if (a && S.el.contains(a) && ["INPUT", "SELECT", "TEXTAREA"].includes(a.tagName)) return;
    draw(S.path, true);
  }, 400);
}

registerPage({
  id: "inhouse-print", nav: false, bare: true, order: 14, module: "inhouse",
  match: /^inhouse\/print\/(label|poster)(?:\/(\d+))?$/,
  render(main, [kind, id]) { renderPrint(main, kind, id && +id); },
});

registerPage({
  id: "inhouse", title: "Requests", icon: "inbox", order: 15, module: "inhouse",
  match: /^inhouse(?:\/(.*))?$/,
  render(main, [path]) {
    main.innerHTML = `<nav class="segmented ih-tabs" aria-label="${t("Requests")}"></nav><div id="ih-page"></div>`;
    S.el = $("#ih-page", main);
    draw(path || "");
    const off = onMessage("inhouse.update", deferWhileTouching(scheduleRefresh));
    const offQ = onMessage("queue.update", deferWhileTouching(scheduleRefresh));
    return () => { off(); offQ(); S.el = null; };
  },
});

function drawTabs() {
  const nav = $(".ih-tabs");
  if (!nav) return;
  const sub = S.path.split("/")[0];
  const cur = sub === "r" || sub === "new" ? "" : sub;
  nav.innerHTML = TABS.map(([p, label, ic]) => `<button type="button" data-p="${p}" aria-pressed="${cur === p}">${icon(ic)}<span>${t(label)}</span>${
    p === "people" && S.accounts ? `<span class="ih-count" title="${esc(t("Accounts waiting for approval"))}">${S.accounts}</span>` : ""}</button>`).join("");
  $$("button", nav).forEach((b) => b.onclick = () => { location.hash = `#/inhouse${b.dataset.p ? "/" + b.dataset.p : ""}`; });
}
/** Keep the tab's count of accounts waiting for approval up to date (cheap: one number). */
async function loadAccounts() {
  const n = await api("/api/inhouse/overview").then((o) => o.counts.accounts || 0).catch(() => S.accounts);
  if (n !== S.accounts) { S.accounts = n; drawTabs(); }
}

async function draw(path = "", quiet = false) {
  S.path = path;
  const el = S.el;
  if (!el) return;
  drawTabs();
  loadAccounts();
  if (!quiet) el.innerHTML = `<div class="empty"><span class="spinner"></span></div>`;
  const [page, id] = path.split("/");
  try {
    S.hold = false;
    if (page === "r" && id) await renderRequest(el, +id);
    else if (page === "parts") await renderParts(el);
    else if (page === "people") await renderPeople(el);
    else if (page === "usage") await renderUsage(el, id);
    else if (page === "stats") await renderStats(el, id);
    else if (page === "share") await renderShare(el);
    else await renderList(el);
  } catch (e) {
    el.innerHTML = `<div class="panel">${emptyState({ art: "alert", title: e.message, actions: `<a class="btn" href="#/inhouse">${t("To the requests")}</a>` })}</div>`;
  }
}
const refresh = () => draw(S.path, true);

async function libraryFiles(force = false) {
  if (!moduleOn("queue")) return [];
  if (!S.files || force) S.files = await api("/api/library/files?sort=recent").catch(() => []);
  return S.files;
}

// ---------------------------------------------------------------- list
const FILTERS = [
  ["open", "Open"], ["decide", "Waiting for you"], ["design", "Design"], ["making", "In production"],
  ["ready", "Ready for pickup"], ["closed", "Closed"],
];
function matches(r, f) {
  if (f === "decide") return ["new", "approved", "printed"].includes(r.status);
  if (f === "design") return r.kind === "design" && OPEN.includes(r.status);
  if (f === "making") return ["queued", "printing"].includes(r.status) || r.status === "designing";
  if (f === "ready") return r.status === "ready";
  return true;
}

async function renderList(el) {
  const closed = S.filter === "closed";
  const [ov, list, shop] = await Promise.all([
    api("/api/inhouse/overview"),
    api(`/api/inhouse/requests?status=${closed ? "closed" : "open"}&limit=300${S.dept ? `&department_id=${S.dept}` : ""}`),
    api("/api/inhouse/shopping"),
  ]);
  const c = ov.counts;
  S.settings = ov.settings;
  const shown = list.filter((r) => matches(r, S.filter)).filter((r) => {
    const q = S.q.trim().toLowerCase().replace(/^#/, "");
    return !q || `${r.number} ${r.title} ${r.requester} ${r.department} ${r.cost_code} ${r.project} ${r.location}`.toLowerCase().includes(q);
  });
  const portal = portalUrl();
  const open = portalOn();
  el.innerHTML = pageHead(t("Requests"), open ? t("Parts and tools your colleagues ask for. Approve them and they go in the print queue.")
    : t("Parts and tools the print room makes. Add requests yourself; approve them and they go in the print queue."),
    `${open ? `<a class="btn" href="/request" target="_blank" rel="noopener">${icon("globe")}${t("Open the request page")}</a>` : ""}
     <button class="btn primary" id="ih-new">${icon("plus")}${t("New request")}</button>`) + `
    <div class="stats ih-stats">
      ${statTile(c.to_decide ? "clear_plate" : "idle", "inbox", num(c.to_decide), t("Waiting for you"), c.urgent ? `<b class="ih-urgent-text">${t("{n} urgent", { n: c.urgent })}</b>` : "", 'data-f="decide"')}
      ${statTile("preparing", "ruler", num(c.design), t("Design requests"), "", 'data-f="design"')}
      ${statTile("printing", "printer", num(c.queued + c.printing), t("In production"), "", 'data-f="making"')}
      ${statTile("success", "box", num(c.ready), t("Ready for pickup"), "", 'data-f="ready"')}
      ${statTile(c.late ? "failed" : "offline", "clock", num(c.late), t("Past the date"), "", 'data-f="open"')}
    </div>
    ${!ov.departments.length && !list.length ? `<div class="alert info ih-start">${icon("sparkles")}<div><strong>${t("Get started in three steps")}</strong>
      <ol><li>${t("Add your departments and the colleagues who may order, under <b>Departments & people</b>.")}</li>
      <li>${t("Put parts you print often in <b>Spare parts</b>, so they can be ordered again with one tap.")}</li>
      ${open ? `<li>${t("Share the request page: print the poster with a QR code, or send the link.")}</li>` : `<li>${t("Add requests with <b>New request</b> when someone calls or comes by.")}</li>`}</ol>
      <div class="btn-row"><a class="btn sm primary" href="#/inhouse/people">${icon("users")}${t("Add departments")}</a>
      ${open ? `<a class="btn sm" href="#/inhouse/share">${icon("qr")}${t("Share the request page")}</a>` : ""}</div></div></div>` : ""}
    ${c.accounts ? `<div class="alert info">${icon("users")}<div><strong>${c.accounts === 1 ? t("1 colleague waits for an account") : t("{n} colleagues wait for an account", { n: c.accounts })}</strong>
      <span>${t("They signed up on the request page. Approve them before they can order.")}</span></div><a class="btn sm" href="#/inhouse/people">${t("Review")}</a></div>` : ""}
    ${shop.length ? `<div class="alert warn">${icon("cart")}<div><strong>${t("To buy for design requests")}</strong>
      <span>${shop.slice(0, 6).map((b) => `${esc(b.ref)} ${b.qty !== 1 ? num(b.qty) + " × " : ""}${esc(b.text)}`).join(" · ")}${shop.length > 6 ? " …" : ""}</span></div></div>` : ""}
    <div class="ih-filters">
      <div class="chips">${FILTERS.map(([k, label]) => {
        const n = k === "closed" ? "" : list.filter((r) => matches(r, k)).length;
        return `<button class="chip" data-f="${k}" aria-pressed="${S.filter === k}">${t(label)}${n !== "" && !closed ? ` <span class="n">${n}</span>` : ""}</button>`;
      }).join("")}</div>
      <span class="spacer"></span>
      ${ov.departments.length > 1 ? `<select id="ih-dept" aria-label="${t("Department")}"><option value="">${t("All departments")}</option>
        ${ov.departments.map((d) => `<option value="${d.id}" ${+S.dept === d.id ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select>` : ""}
      <label class="search ih-search">${icon("search")}<input id="ih-q" type="search" value="${esc(S.q)}" placeholder="${esc(t("Search number, name, project …"))}"></label>
    </div>
    <div class="ih-list">${shown.map(card).join("") || `<div class="panel">${emptyState({ art: "inbox",
      title: S.filter === "decide" ? t("Nothing waits for you") : t("No requests here"),
      text: list.length ? t("Try another filter.") : open ? t("When colleagues send requests on the request page, they show up here.") : t("Requests you add show up here."),
      actions: open ? `<button class="btn" data-share>${icon("qr")}${t("Share the request page")}</button>` : "" })}</div>`}</div>`;
  $$("[data-f]", el).forEach((b) => b.onclick = () => {
    const f = b.dataset.f;
    const reload = (f === "closed") !== (S.filter === "closed");
    S.filter = f;
    reload ? draw("", true) : renderList(el);
  });
  if ($("#ih-dept", el)) $("#ih-dept", el).onchange = (e) => { S.dept = e.target.value; renderList(el); };
  const q = $("#ih-q", el);
  q.oninput = () => { S.q = q.value; clearTimeout(q._t); q._t = setTimeout(() => { renderList(el).then(() => { const n = $("#ih-q", el); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }); }, 250); };
  $("#ih-new", el).onclick = () => newRequestModal(ov.departments);
  $$("[data-share]", el).forEach((b) => b.onclick = () => { location.hash = "#/inhouse/share"; });
  $$("[data-release]", el).forEach((b) => b.onclick = async (e) => {
    e.preventDefault();
    if (await act(() => api(`/api/inhouse/requests/${b.dataset.release}/decide`, { method: "POST", body: { action: "release" } }), t("Released. They've been told it's ready."))) refresh();
  });
  $$("[data-quick]", el).forEach((b) => b.onclick = async (e) => {
    e.preventDefault();
    const r = list.find((x) => x.id === +b.dataset.quick);
    if (await act(() => api(`/api/inhouse/requests/${r.id}/decide`, { method: "POST", body: { action: "approve" } }), t("Approved. It's in the print queue."))) refresh();
  });
  void portal;
}

function card(r) {
  const canQuick = r.status === "new" && r.kind !== "design" && r.file;
  const canRelease = r.status === "printed";
  const left = r.status === "printing" || r.status === "queued" ? `${num(r.done_qty)}/${num(r.qty)}` : `${num(r.qty)} ${t("pcs")}`;
  return `<a class="card hover ih-card ${r.priority === "urgent" && OPEN.includes(r.status) ? "ih-card-urgent" : ""}" href="#/inhouse/r/${r.id}">
    <div class="ih-card-top">${statusBadge(r.status)}${priorityTag(r.priority)}${kindTag(r, S.settings)}<span class="spacer"></span><span class="faint ih-ref">${esc(r.ref)}</span></div>
    <div class="ih-card-main">
      ${r.file?.has_thumb ? `<img class="ih-thumb" src="/api/library/files/${r.file.id}/thumbnail" alt="" loading="lazy">` : `<span class="ih-thumb ih-thumb-empty">${icon(r.kind === "design" ? "ruler" : r.attachments.length ? "upload" : "box")}</span>`}
      <div class="grow"><strong class="ih-title">${esc(r.title)}</strong>
        <div class="muted ih-meta">${[esc(r.requester), esc(r.department), r.location ? `${icon("pin")}${esc(r.location)}` : "", r.project ? esc(r.project) : ""].filter(Boolean).join(" · ")}</div>
        <div class="ih-next">${esc(nextStep(r))}</div></div>
      <div class="ih-side"><b>${left}</b>
        ${r.needed_by ? `<span class="${r.late ? "ih-late" : "faint"}">${icon("clock")}${fmtDay(r.needed_by)}</span>` : ""}
        ${canQuick ? `<button class="btn sm success" data-quick="${r.id}">${icon("check")}${t("Approve")}</button>` : ""}
        ${canRelease ? `<button class="btn sm success" data-release="${r.id}">${icon("box")}${t("Release")}</button>` : ""}</div>
    </div></a>`;
}

// ---------------------------------------------------------------- forms
function field(id, label, input, hint = "") {
  return `<div class="field"><label for="${id}">${label}</label>${input}${hint ? `<div class="hint">${hint}</div>` : ""}</div>`;
}
const optional = () => ` <span class="faint">(${t("optional")})</span>`;
const deptOptions = (depts, sel, none = t("No department")) => `<option value="">${esc(none)}</option>` +
  depts.filter((d) => !d.archived || d.id === sel).map((d) => `<option value="${d.id}" ${d.id === sel ? "selected" : ""}>${esc(d.name)}</option>`).join("");
const prioOptions = (sel = "normal") => Object.entries(PRIORITY).reverse().map(([k, [, label, text]]) =>
  `<option value="${k}" ${k === sel ? "selected" : ""}>${esc(t(label))} – ${esc(t(text))}</option>`).join("");

function fileSelect(files, sel, id = "ih-file") {
  return `<div class="ih-filepick"><select id="${id}"><option value="">${t("Choose a print file …")}</option>
    ${files.map((f) => `<option value="${f.id}" ${f.id === sel ? "selected" : ""}>${esc(f.name)}${f.folder ? ` · ${esc(f.folder)}` : ""}</option>`).join("")}</select>
    <label class="btn sm">${icon("upload")}${t("Upload")}<input type="file" accept=".gcode,.bgcode,.3mf,.gco,.g" hidden data-upload="${id}"></label></div>`;
}
function bindFileUpload(box) {
  $$("[data-upload]", box).forEach((inp) => inp.onchange = async () => {
    const f = inp.files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("files", f);
    fd.append("folder", t("Requests"));
    const res = await act(() => api("/api/library/files", { method: "POST", body: fd }), t("Added to the library"));
    if (res?.[0]) {
      const files = await libraryFiles(true);
      const sel = $(`#${inp.dataset.upload}`, box);
      sel.innerHTML = `<option value="">${t("Choose a print file …")}</option>` + files.map((x) => `<option value="${x.id}">${esc(x.name)}</option>`).join("");
      sel.value = res[0].id;
    }
  });
}

async function newRequestModal(depts) {
  const [files, parts] = await Promise.all([libraryFiles(), api("/api/inhouse/parts")]);
  const box = openModal(`<h2>${icon("plus")} ${t("New request")}</h2>
    <p class="muted">${t("For when someone calls or comes by. Colleagues can also send requests themselves on the request page.")}</p>
    <form class="form" id="ih-nf">
      <div class="segmented" id="ih-kind"><button type="button" data-k="print" aria-pressed="true">${icon("printer")}${t("Print a part")}</button>
        <button type="button" data-k="design" aria-pressed="false">${icon("ruler")}${t("Design something")}</button>
        <button type="button" data-k="file" aria-pressed="false">${icon("upload")}${t("Their file or link")}</button></div>
      ${parts.length ? field("ih-part", t("Spare part") + optional(), `<select id="ih-part"><option value="">${t("Something new")}</option>${parts.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select>`) : ""}
      ${field("ih-title", t("What is needed?"), `<input id="ih-title" maxlength="200" required placeholder="${esc(t("E.g. guide rail for packing line 2"))}">`)}
      ${field("ih-desc", t("Description") + optional(), `<textarea id="ih-desc" rows="3" maxlength="4000"></textarea>`)}
      <div class="two">${field("ih-who", t("Requested by"), `<input id="ih-who" maxlength="80" placeholder="${esc(t("Name"))}">`)}
        ${field("ih-dept", t("Department"), `<select id="ih-dept">${deptOptions(depts, null)}</select>`)}</div>
      <div class="two">${field("ih-qty", t("Quantity"), `<input id="ih-qty" type="number" min="1" max="10000" value="1">`)}
        ${field("ih-need", t("Needed by") + optional(), `<input id="ih-need" type="date" min="${today()}">`)}</div>
      ${field("ih-prio", t("Priority"), `<select id="ih-prio">${prioOptions()}</select>`)}
      <div class="two">${field("ih-cc", t("Cost code") + optional(), `<input id="ih-cc" maxlength="60">`)}
        ${field("ih-proj", t("Project") + optional(), `<input id="ih-proj" maxlength="80">`)}</div>
      <div id="ih-link-wrap" hidden>${field("ih-link", t("Link to the model") + optional(), `<input id="ih-link" type="url" maxlength="500" placeholder="https://makerworld.com/…">`)}</div>
      <label class="ih-inline"><input type="checkbox" id="ih-personal"> ${esc(extrasLabel(S.settings))} – ${t("not for work")}</label>
      <div id="ih-loc-wrap" hidden>${field("ih-loc", t("Where is the problem?"), `<input id="ih-loc" maxlength="120" placeholder="${esc(t("E.g. Warehouse, gate 3"))}">`)}</div>
      ${files.length ? field("ih-file", t("Print file") + optional(), fileSelect(files, null)) : ""}
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button>
        <button class="btn primary" type="submit">${icon("check")}${t("Create request")}</button></div></form>`, { wide: true });
  let kind = "print";
  $$("#ih-kind button", box).forEach((b) => b.onclick = () => {
    kind = b.dataset.k;
    $$("#ih-kind button", box).forEach((x) => x.setAttribute("aria-pressed", x === b));
    $("#ih-loc-wrap", box).hidden = kind !== "design";
    $("#ih-link-wrap", box).hidden = kind !== "file";
  });
  if ($("#ih-part", box)) $("#ih-part", box).onchange = (e) => {
    const p = parts.find((x) => x.id === +e.target.value);
    if (p) { $("#ih-title", box).value = p.name; $("#ih-qty", box).value = p.default_qty; if ($("#ih-file", box) && p.file) $("#ih-file", box).value = p.file.id; }
  };
  bindFileUpload(box);
  $("[data-x]", box).onclick = closeModal;
  $("#ih-nf", box).onsubmit = async (e) => {
    e.preventDefault();
    const v = (id) => $(`#${id}`, box)?.value.trim() || "";
    const body = { kind, title: v("ih-title"), description: v("ih-desc"), requester: v("ih-who"), qty: +v("ih-qty") || 1,
      department_id: +v("ih-dept") || null, needed_by: v("ih-need") || null, priority: v("ih-prio"), cost_code: v("ih-cc"),
      project: v("ih-proj"), location: v("ih-loc"), link: v("ih-link"), personal: $("#ih-personal", box).checked, part_id: +v("ih-part") || null, file_id: +v("ih-file") || null };
    const r = await act(() => api("/api/inhouse/requests", { method: "POST", body }), t("Request created"));
    if (r?.id) { closeModal(); location.hash = `#/inhouse/r/${r.id}`; }
  };
}

// ---------------------------------------------------------------- one request
async function renderRequest(el, id) {
  const [r, depts, st] = await Promise.all([api(`/api/inhouse/requests/${id}`), api("/api/inhouse/departments?archived=true"),
    S.settings ? Promise.resolve(S.settings) : api("/api/inhouse/settings")]);
  S.settings = st;
  const files = await libraryFiles();
  const s = r.status;
  const before = ["new", "question", ...DESIGN, "approved"].includes(s);
  const design = r.kind === "design";
  const fileId = r.file?.id || null;
  const att = r.attachments.map((a) => `<li class="ih-att">
      ${a.image ? `<a href="/api/inhouse/files/${a.id}?inline=1" target="_blank" rel="noopener"><img src="/api/inhouse/files/${a.id}?inline=1" alt="" loading="lazy"></a>` : `<span class="ih-att-ic">${icon(a.sliced ? "layers" : "upload")}</span>`}
      <div class="grow"><a href="/api/inhouse/files/${a.id}">${esc(a.filename)}</a><div class="faint">${fmtSize(a.size)}${a.internal ? ` · ${icon("lock")}${t("Only the print room")}` : ""}</div></div>
      ${a.sliced && moduleOn("queue") ? `<button class="btn sm" data-lib="${a.id}">${icon("folder")}${t("Use as print file")}</button>` : ""}
      <button class="btn sm ghost icon-only" data-delatt="${a.id}" aria-label="${t("Remove")}">${icon("trash")}</button></li>`).join("");

  const actions = [];
  if (before) {
    if (fileId || !moduleOn("queue")) actions.push(`<button class="btn success" data-a="approve">${icon("check")}${design ? t("Make it: print {n} pcs", { n: r.qty }) : t("Approve and print")}</button>`);
    else actions.push(`<button class="btn success" data-a="approve-nofile">${icon("check")}${s === "approved" ? t("Send to the queue") : t("Approve")}</button>`);
    if (design || s === "new") {
      if (!["visit"].includes(s)) actions.push(`<button class="btn" data-a="visit">${icon("pin")}${t("Plan a visit or drop-off")}</button>`);
      if (s !== "designing") actions.push(`<button class="btn" data-a="design">${icon("ruler")}${t("Start designing")}</button>`);
      if (design && moduleOn("queue")) actions.push(`<button class="btn" data-a="prototype">${icon("sparkles")}${t("Print a prototype")}</button>`);
    }
    actions.push(`<button class="btn" data-a="ask">${icon("chat")}${t("Ask a question")}</button>`);
    actions.push(`<button class="btn danger-ghost" data-a="reject">${icon("x")}${t("Decline")}</button>`);
  }
  if (s === "printed") {
    actions.push(`<button class="btn success" data-a="release">${icon("box")}${t("Release for pickup")}</button>`);
    actions.push(`<button class="btn danger-ghost" data-a="misprint">${icon("alert")}${t("Misprint: print again")}</button>`);
  }
  if (s === "ready") actions.push(`<button class="btn danger-ghost" data-a="misprint">${icon("alert")}${t("Misprint: print again")}</button>`);
  if (["queued", "printing"].includes(s) || before) actions.push(`<button class="btn" data-a="ready">${icon("box")}${t("Mark as ready")}</button>`);
  if (s === "ready") actions.push(`<button class="btn success" data-a="collected">${icon("check")}${t("Picked up")}</button>`);
  if (OPEN.includes(s) && !before) actions.push(`<button class="btn danger-ghost" data-a="cancel">${icon("x")}${t("Cancel")}</button>`);
  if (["rejected", "cancelled", "collected", "ready"].includes(s)) actions.push(`<button class="btn" data-a="reopen">${icon("refresh")}${t("Open again")}</button>`);

  const qi = r.queue_items || [];
  const active = qi.filter((x) => x.status === "queued" || x.printing);
  el.innerHTML = `<div class="ih-detail-head">
      <a class="btn ghost sm" href="#/inhouse">${icon("back")}${t("Requests")}</a>
      <div class="grow"><div class="ih-card-top">${statusBadge(s)}${priorityTag(r.priority)}${kindTag(r, st)}<span class="faint">${esc(r.ref)}</span></div>
        <h1>${esc(r.title)}</h1><p class="muted">${esc(nextStep(r))}</p></div>
      <div class="btn-row"><a class="btn" href="#/inhouse/print/label/${r.id}" target="_blank" rel="noopener">${icon("qr")}${t("QR label")}</a>
        <button class="btn" id="ih-again">${icon("copy")}${t("Order again")}</button>
        ${fileId && !r.part ? `<button class="btn" id="ih-savepart">${icon("box")}${t("Save as spare part")}</button>` : ""}</div></div>
    <div class="ih-cols">
      <div class="stack">
        ${actions.length ? `<section class="card pad-lg ih-actions"><h2>${t("What now?")}</h2><div class="btn-row">${actions.join("")}</div>
          ${active.length ? `<p class="muted">${icon("layers")} ${t("In the queue: {done} of {n} printed", { done: r.done_qty, n: r.qty })}${r.eta ? ` · ${t("expected ready {when}", { when: fmtEta(r.eta) })}` : ""}</p>` : ""}
          ${r.failed_qty ? `<p class="muted">${icon("alert")} ${r.failed_qty === 1 ? t("1 misprint so far") : t("{n} misprints so far", { n: r.failed_qty })}</p>` : ""}</section>` : ""}
        ${design || r.buy.length ? `<section class="card pad-lg"><div class="section-head"><h2>${icon("cart")} ${t("To buy")}</h2></div>
          ${buyList(r, true)}
          <form class="ih-buy-add" id="ih-buy"><input id="ih-buy-qty" type="number" min="0" step="any" value="1" aria-label="${t("Quantity")}">
            <input id="ih-buy-text" maxlength="200" placeholder="${esc(t("E.g. M5×20 screws, 10 mm magnets"))}" aria-label="${t("What to buy")}">
            <input id="ih-buy-link" maxlength="500" placeholder="${esc(t("Link (optional)"))}" aria-label="${t("Link")}">
            <button class="btn sm" type="submit">${icon("plus")}${t("Add")}</button></form></section>` : ""}
        <section class="card pad-lg"><h2>${t("Activity")}</h2>${timeline(r)}
          <form class="ih-reply" id="ih-msg"><textarea id="ih-msg-text" rows="2" maxlength="4000" placeholder="${esc(t("Write to {name} …", { name: r.requester }))}"></textarea>
            <div class="btn-row"><label class="ih-inline"><input type="checkbox" id="ih-internal"> ${icon("lock")}${t("Note for the print room only")}</label><span class="spacer"></span>
            <button class="btn primary sm" type="submit">${icon("chat")}${t("Send")}</button></div></form></section>
      </div>
      <div class="stack">
        <section class="card pad-lg"><h2>${t("Details")}</h2>
          <dl class="kv ih-kv">
            <dt>${t("Requested by")}</dt><dd>${esc(r.requester)}</dd>
            <dt>${t("Department")}</dt><dd><select id="ih-d-dept">${deptOptions(depts, r.department_id)}</select></dd>
            ${r.cost_centre ? `<dt>${t("Cost centre")}</dt><dd>${esc(r.cost_centre)}</dd>` : ""}
            <dt>${t("Cost code")}</dt><dd><input id="ih-d-cc" value="${esc(r.cost_code)}" maxlength="60"></dd>
            <dt>${t("Project")}</dt><dd><input id="ih-d-proj" value="${esc(r.project)}" maxlength="80"></dd>
            <dt>${t("Quantity")}</dt><dd><input id="ih-d-qty" type="number" min="1" max="10000" value="${r.qty}" ${["queued", "printing"].includes(s) ? "disabled" : ""}></dd>
            <dt>${t("Needed by")}</dt><dd><input id="ih-d-need" type="date" value="${esc(r.needed_by || "")}" class="${r.late ? "ih-late" : ""}"></dd>
            <dt>${t("Priority")}</dt><dd><select id="ih-d-prio">${Object.entries(PRIORITY).reverse().map(([k, [, l]]) => `<option value="${k}" ${k === r.priority ? "selected" : ""}>${esc(t(l))}</option>`).join("")}</select></dd>
            ${r.link ? `<dt>${t("Model link")}</dt><dd><a href="${esc(r.link)}" target="_blank" rel="noopener noreferrer">${esc(hostOf(r.link))}</a></dd>` : ""}
            ${r.colour ? `<dt>${t("Colour")}</dt><dd>${esc(r.colour)}</dd>` : ""}
            ${design || r.location ? `<dt>${t("Location")}</dt><dd><input id="ih-d-loc" value="${esc(r.location)}" maxlength="120"></dd>` : ""}
            ${r.visit_at ? `<dt>${r.visit_kind === "dropoff" ? t("Drop-off") : t("Visit")}</dt><dd>${esc(fmtVisit(r.visit_at))}</dd>` : ""}
            ${r.part ? `<dt>${t("Spare part")}</dt><dd><a href="#/inhouse/parts">${esc(r.part.name)}</a></dd>` : ""}
            <dt>${t("Sent")}</dt><dd>${fmtDate(r.created_at)}</dd>
            ${r.grams || r.seconds ? `<dt>${t("Used")}</dt><dd>${fmtG(r.grams)} · ${t("{h} h", { h: hours(r.seconds) })}</dd>` : ""}
          </dl>
          ${r.description ? `<p class="ih-desc">${esc(r.description)}</p>` : ""}</section>
        ${moduleOn("queue") ? `<section class="card pad-lg"><h2>${t("Print file")}</h2>
          ${r.file?.has_thumb ? `<img class="ih-file-thumb" src="/api/library/files/${r.file.id}/thumbnail" alt="">` : ""}
          ${fileSelect(files, fileId, "ih-d-file")}
          ${r.file ? `<p class="faint">${r.file.est_time_s ? t("{h} h per piece", { h: hours(r.file.est_time_s) }) : ""}${r.file.filament_g ? ` · ${fmtG(r.file.filament_g)}` : ""}</p>` : `<p class="faint">${t("Choose the sliced file to print. Attached 3D models must be sliced first.")}</p>`}</section>` : ""}
        <section class="card pad-lg"><div class="section-head"><h2>${t("Files")}</h2><span class="spacer"></span>
          <label class="btn sm">${icon("upload")}${t("Add files")}<input type="file" multiple hidden id="ih-att-add"></label></div>
          ${att ? `<ul class="ih-atts">${att}</ul>` : `<p class="faint">${t("No files yet. Add photos, drawings, measurements or CAD.")}</p>`}
          <label class="ih-inline"><input type="checkbox" id="ih-att-internal" ${design ? "checked" : ""}> ${t("New files are for the print room only")}</label></section>
        <section class="card pad-lg ih-danger"><button class="btn danger-ghost sm" id="ih-del">${icon("trash")}${t("Delete request")}</button></section>
      </div>
    </div>`;

  const post = (body, msg) => act(() => api(`/api/inhouse/requests/${id}/decide`, { method: "POST", body }), msg);
  const patch = (body) => act(() => api(`/api/inhouse/requests/${id}`, { method: "PATCH", body }), t("Saved"));
  const textModal = (title, label, okLabel, action, { required = false, danger = false, placeholder = "" } = {}) => {
    const box = openModal(`<h2>${esc(title)}</h2><form class="form" id="ih-tm">${field("ih-tm-text", label, `<textarea id="ih-tm-text" rows="3" maxlength="4000" ${required ? "required" : ""} placeholder="${esc(placeholder)}"></textarea>`)}
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn ${danger ? "danger" : "primary"}" type="submit">${esc(okLabel)}</button></div></form>`);
    $("[data-x]", box).onclick = closeModal;
    $("#ih-tm", box).onsubmit = async (e) => {
      e.preventDefault();
      if (await post({ action, text: $("#ih-tm-text", box).value.trim() }, t("Saved"))) { closeModal(); refresh(); }
    };
  };
  $$("[data-a]", el).forEach((b) => b.onclick = async () => {
    const a = b.dataset.a;
    if (a === "approve") { if (await post({ action: "approve", file_id: fileId }, moduleOn("queue") ? t("Approved. It's in the print queue.") : t("Approved"))) refresh(); }
    else if (a === "approve-nofile") {
      if (await post({ action: "approve" }, t("Approved. Choose a print file to send it to the queue."))) { refresh(); setTimeout(() => $("#ih-d-file")?.focus(), 300); }
    } else if (a === "ask") textModal(t("Ask a question"), t("Your question to {name}", { name: r.requester }), t("Send question"), "ask", { required: true, placeholder: t("E.g. which colour, and how many do you need?") });
    else if (a === "reject") textModal(t("Decline the request"), t("Why? They see this."), t("Decline"), "reject", { required: true, danger: true, placeholder: t("E.g. it's cheaper to buy, here's a link") });
    else if (a === "cancel") textModal(t("Cancel the request"), t("Why?") + optional(), t("Cancel request"), "cancel", { danger: true });
    else if (a === "design") { if (await post({ action: "design" }, t("Saved"))) refresh(); }
    else if (a === "visit") visitModal(r, post);
    else if (a === "prototype") prototypeModal(r, files, post);
    else if (a === "ready") readyModal(r, post);
    else if (a === "release") { if (await post({ action: "release" }, t("Released. They've been told it's ready."))) refresh(); }
    else if (a === "misprint") misprintModal(r, post);
    else if (a === "collected") { if (await post({ action: "collected" }, t("Marked as picked up"))) refresh(); }
    else if (a === "reopen") { if (await post({ action: "reopen" }, t("Opened again"))) refresh(); }
  });
  $("#ih-d-dept", el).onchange = async (e) => { await patch({ department_id: +e.target.value || 0 }); refresh(); };
  $("#ih-d-cc", el).onchange = (e) => patch({ cost_code: e.target.value.trim() });
  $("#ih-d-proj", el).onchange = (e) => patch({ project: e.target.value.trim() });
  $("#ih-d-qty", el).onchange = (e) => patch({ qty: +e.target.value || 1 });
  $("#ih-d-need", el).onchange = (e) => patch({ needed_by: e.target.value || "" });
  if ($("#ih-d-loc", el)) $("#ih-d-loc", el).onchange = (e) => patch({ location: e.target.value.trim() });
  $("#ih-d-prio", el).onchange = async (e) => {
    if (await act(() => api(`/api/inhouse/requests/${id}/priority`, { method: "POST", body: { priority: e.target.value } }), t("Priority changed"))) refresh();
  };
  if ($("#ih-d-file", el)) {
    $("#ih-d-file", el).onchange = async (e) => { await patch({ file_id: +e.target.value || 0 }); refresh(); };
    bindFileUpload(el);
    $$("[data-upload]", el).forEach((inp) => { const old = inp.onchange; inp.onchange = async () => { await old(); const v = +$("#ih-d-file", el).value; if (v) { await patch({ file_id: v }); refresh(); } }; });
  }
  $("#ih-msg", el).onsubmit = async (e) => {
    e.preventDefault();
    const text = $("#ih-msg-text", el).value.trim();
    if (!text) return;
    if (await act(() => api(`/api/inhouse/requests/${id}/messages`, { method: "POST", body: { text, internal: $("#ih-internal", el).checked } }), t("Sent"))) refresh();
  };
  if ($("#ih-buy", el)) {
    $("#ih-buy", el).onsubmit = async (e) => {
      e.preventDefault();
      const text = $("#ih-buy-text", el).value.trim();
      if (!text) return;
      if (await act(() => api(`/api/inhouse/requests/${id}/buy`, { method: "POST", body: { text, qty: +$("#ih-buy-qty", el).value || 1, link: $("#ih-buy-link", el).value.trim() } }))) refresh();
    };
    $$("[data-buy]", el).forEach((c) => c.onchange = async () => { await act(() => api(`/api/inhouse/buy/${c.dataset.buy}`, { method: "PATCH", body: { done: c.checked } })); refresh(); });
    $$("[data-buy-del]", el).forEach((b) => b.onclick = async () => { await act(() => api(`/api/inhouse/buy/${b.dataset.buyDel}`, { method: "DELETE" })); refresh(); });
  }
  $("#ih-att-add", el).onchange = async (e) => {
    const fd = new FormData();
    [...e.target.files].forEach((f) => fd.append("files", f));
    fd.append("internal", $("#ih-att-internal", el).checked ? "true" : "false");
    if (await act(() => api(`/api/inhouse/requests/${id}/files`, { method: "POST", body: fd }), t("Files added"))) refresh();
  };
  $$("[data-lib]", el).forEach((b) => b.onclick = async () => {
    if (await act(() => api(`/api/inhouse/files/${b.dataset.lib}/library`, { method: "POST" }), t("Added to the library and chosen as print file"))) { await libraryFiles(true); refresh(); }
  });
  $$("[data-delatt]", el).forEach((b) => b.onclick = async () => {
    if (await confirmModal(t("Remove the file?"), "", t("Remove"), true) && await act(() => api(`/api/inhouse/files/${b.dataset.delatt}`, { method: "DELETE" }))) refresh();
  });
  $("#ih-again", el).onclick = async () => {
    const n = await act(() => api(`/api/inhouse/requests/${id}/again`, { method: "POST" }), t("New request made"));
    if (n?.id) location.hash = `#/inhouse/r/${n.id}`;
  };
  if ($("#ih-savepart", el)) $("#ih-savepart", el).onclick = async () => {
    if (await act(() => api(`/api/inhouse/requests/${id}/save-part`, { method: "POST" }), t("Saved as spare part. Colleagues can now order it with one tap."))) refresh();
  };
  $("#ih-del", el).onclick = async () => {
    if (!(await confirmModal(t("Delete {ref}?", { ref: r.ref }), t("The request, its files and messages are deleted. Usage already counted stays in the statistics."), t("Delete"), true))) return;
    if (await act(() => api(`/api/inhouse/requests/${id}`, { method: "DELETE" }), t("Deleted"))) location.hash = "#/inhouse";
  };
}

const hostOf = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return u; } };

function misprintModal(r, post) {
  const max = Math.max(1, r.done_qty || r.qty);
  const box = openModal(`<h2>${icon("alert")} ${t("Misprint")}</h2>
    <p class="muted">${t("The bad pieces are counted as waste and printed again. {name} sees that it takes a bit longer.", { name: esc(r.requester) })}</p>
    <form class="form" id="ih-mp"><div class="two">${field("ih-mpq", t("How many are bad?"), `<input id="ih-mpq" type="number" min="1" max="${max}" value="${max}">`)}
      ${field("ih-mpt", t("What was wrong?") + optional(), `<input id="ih-mpt" maxlength="300" placeholder="${esc(t("E.g. warped, layer shift, stringing"))}">`)}</div>
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn danger" type="submit">${icon("refresh")}${t("Print again")}</button></div></form>`);
  $("[data-x]", box).onclick = closeModal;
  $("#ih-mp", box).onsubmit = async (e) => {
    e.preventDefault();
    if (await post({ action: "misprint", qty: +$("#ih-mpq", box).value || max, text: $("#ih-mpt", box).value.trim() }, t("It will be printed again"))) { closeModal(); refresh(); }
  };
}

function visitModal(r, post) {
  const box = openModal(`<h2>${icon("pin")} ${t("Plan a visit or drop-off")}</h2>
    <form class="form" id="ih-vm">
      <div class="choices ih-choices2">
        <button type="button" class="choice" data-v="visit" aria-pressed="true"><span class="check">${icon("check")}</span><span class="choice-icon">${icon("ruler")}</span><strong>${t("We come by and measure")}</strong><p>${esc(r.location || t("At their place"))}</p></button>
        <button type="button" class="choice" data-v="dropoff" aria-pressed="false"><span class="check">${icon("check")}</span><span class="choice-icon">${icon("box")}</span><strong>${t("They bring it to us")}</strong><p>${t("The broken part, the components or a sample")}</p></button></div>
      ${field("ih-vat", t("When?") + optional(), `<input id="ih-vat" type="datetime-local">`)}
      ${field("ih-vtext", t("Message to {name}", { name: r.requester }) + optional(), `<textarea id="ih-vtext" rows="2" maxlength="2000" placeholder="${esc(t("E.g. I'll come by Thursday morning. Leave the old holder on the desk."))}"></textarea>`)}
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn primary" type="submit">${t("Save and tell them")}</button></div></form>`);
  let kind = "visit";
  $$("[data-v]", box).forEach((b) => b.onclick = () => { kind = b.dataset.v; $$("[data-v]", box).forEach((x) => x.setAttribute("aria-pressed", x === b)); });
  $("[data-x]", box).onclick = closeModal;
  $("#ih-vm", box).onsubmit = async (e) => {
    e.preventDefault();
    if (await post({ action: "visit", visit_kind: kind, at: $("#ih-vat", box).value || null, text: $("#ih-vtext", box).value.trim() }, t("Saved"))) { closeModal(); refresh(); }
  };
}

function prototypeModal(r, files, post) {
  const box = openModal(`<h2>${icon("sparkles")} ${t("Print a prototype")}</h2>
    <p class="muted">${t("One piece goes to the front of the queue. When it's done, {name} is asked to try it.", { name: esc(r.requester) })}</p>
    <form class="form" id="ih-pm">${field("ih-pfile", t("Print file"), fileSelect(files, r.file?.id || null, "ih-pfile"))}
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn primary" type="submit">${icon("printer")}${t("Print prototype")}</button></div></form>`);
  bindFileUpload(box);
  $("[data-x]", box).onclick = closeModal;
  $("#ih-pm", box).onsubmit = async (e) => {
    e.preventDefault();
    const fid = +$("#ih-pfile", box).value;
    if (!fid) return toast(t("Choose a print file first"), "err");
    if (await post({ action: "prototype", file_id: fid }, t("The prototype is in the queue"))) { closeModal(); refresh(); }
  };
}

function readyModal(r, post) {
  const queued = ["queued", "printing"].includes(r.status);
  const box = openModal(`<h2>${icon("box")} ${t("Mark as ready")}</h2>
    <p class="muted">${queued ? t("Copies still in the queue are taken out.") : t("For parts you made outside the queue.")} ${t("{name} gets told it's ready.", { name: esc(r.requester) })}</p>
    <form class="form" id="ih-rm"><div class="two">${field("ih-rg", t("Filament used (g)") + optional(), `<input id="ih-rg" type="number" min="0" step="any">`)}
      ${field("ih-rmin", t("Print time (minutes)") + optional(), `<input id="ih-rmin" type="number" min="0" step="any">`)}</div>
      ${field("ih-rtext", t("Message") + optional(), `<input id="ih-rtext" maxlength="500" placeholder="${esc(t("E.g. it's on the shelf by the door"))}">`)}
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn success" type="submit">${icon("check")}${t("It's ready")}</button></div></form>`);
  $("[data-x]", box).onclick = closeModal;
  $("#ih-rm", box).onsubmit = async (e) => {
    e.preventDefault();
    if (await post({ action: "ready", grams: +$("#ih-rg", box).value || 0, minutes: +$("#ih-rmin", box).value || 0, text: $("#ih-rtext", box).value.trim() }, t("Marked as ready"))) { closeModal(); refresh(); }
  };
}

// ---------------------------------------------------------------- spare parts
async function renderParts(el) {
  const [parts, depts] = await Promise.all([api("/api/inhouse/parts?archived=true"), api("/api/inhouse/departments")]);
  const live = parts.filter((p) => !p.archived);
  el.innerHTML = pageHead(t("Spare parts"), t("Parts you print again and again. Colleagues order them with one tap, and with a print file they go straight to the queue."),
    `<button class="btn primary" id="ih-addpart">${icon("plus")}${t("Add spare part")}</button>`) +
    (live.length ? `<div class="ih-parts">${live.map((p) => `<div class="card ih-part">
      ${p.file?.has_thumb ? `<img src="/api/library/files/${p.file.id}/thumbnail" alt="" loading="lazy">` : `<span class="ih-part-empty">${icon("box")}</span>`}
      <div class="ih-part-body"><strong>${esc(p.name)}</strong>
        <div class="muted">${[p.location && `${icon("pin")}${esc(p.location)}`, p.department && esc(p.department)].filter(Boolean).join(" · ")}</div>
        ${p.description ? `<p>${esc(p.description)}</p>` : ""}
        <div class="faint">${p.file ? `${icon("layers")}${esc(p.file.name)}` : `<span class="ih-late">${t("No print file: requests wait for you")}</span>`}
          · ${p.times_ordered === 1 ? t("ordered once") : t("ordered {n} times", { n: p.times_ordered })}</div></div>
      <div class="btn-row"><button class="btn sm" data-edit="${p.id}">${icon("edit")}${t("Edit")}</button>
        <button class="btn sm ghost" data-order="${p.id}">${icon("plus")}${t("Place order")}</button></div></div>`).join("")}</div>`
      : `<div class="panel">${emptyState({ art: "box", title: t("No spare parts yet"),
        text: t("Add the parts you print often, or press \"Save as spare part\" on a finished request."),
        actions: `<button class="btn primary" data-first>${icon("plus")}${t("Add spare part")}</button>` })}</div>`) +
    (parts.length > live.length ? `<p class="faint" style="margin-top:1rem">${t("{n} archived spare parts are hidden from colleagues.", { n: parts.length - live.length })}
      ${parts.filter((p) => p.archived).map((p) => `<button class="btn ghost sm" data-edit="${p.id}">${esc(p.name)}</button>`).join("")}</p>` : "");
  const open = (p) => partModal(p, depts);
  $("#ih-addpart", el).onclick = () => open(null);
  if ($("[data-first]", el)) $("[data-first]", el).onclick = () => open(null);
  $$("[data-edit]", el).forEach((b) => b.onclick = () => open(parts.find((x) => x.id === +b.dataset.edit)));
  $$("[data-order]", el).forEach((b) => b.onclick = async () => {
    const p = parts.find((x) => x.id === +b.dataset.order);
    const r = await act(() => api("/api/inhouse/requests", { method: "POST", body: { part_id: p.id, qty: p.default_qty, title: "", department_id: p.department_id } }), t("Request created"));
    if (r?.id) location.hash = `#/inhouse/r/${r.id}`;
  });
}

async function partModal(p, depts) {
  const files = await libraryFiles();
  const box = openModal(`<h2>${icon("box")} ${p ? t("Edit spare part") : t("Add spare part")}</h2>
    <form class="form" id="ih-pf">
      ${field("pp-name", t("Name"), `<input id="pp-name" maxlength="120" required value="${esc(p?.name || "")}" placeholder="${esc(t("E.g. chain guard, conveyor 4"))}">`)}
      ${field("pp-desc", t("Description") + optional(), `<textarea id="pp-desc" rows="2" maxlength="2000">${esc(p?.description || "")}</textarea>`)}
      <div class="two">${field("pp-loc", t("Used where?") + optional(), `<input id="pp-loc" maxlength="120" value="${esc(p?.location || "")}" placeholder="${esc(t("E.g. Packing line 2"))}">`)}
        ${field("pp-dept", t("Department"), `<select id="pp-dept">${deptOptions(depts, p?.department_id ?? null, t("All departments"))}</select>`)}</div>
      ${moduleOn("queue") ? field("pp-file", t("Print file"), fileSelect(files, p?.file?.id || null, "pp-file"), t("With a print file, orders can go straight to the queue (see Request page → Approval).")) : ""}
      <div class="two">${field("pp-mat", t("Material") + optional(), `<input id="pp-mat" maxlength="60" value="${esc(p?.material || "")}" placeholder="PETG">`)}
        ${field("pp-qty", t("Usual quantity"), `<input id="pp-qty" type="number" min="1" max="10000" value="${p?.default_qty || 1}">`)}</div>
      ${p ? `<label class="ih-inline"><input type="checkbox" id="pp-arch" ${p.archived ? "checked" : ""}> ${t("Archived (hidden from colleagues)")}</label>` : ""}
      <div class="btn-row">${p ? `<button type="button" class="btn danger-ghost" id="pp-del">${icon("trash")}${t("Delete")}</button>` : ""}<span class="spacer"></span>
        <button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn primary" type="submit">${t("Save")}</button></div></form>`, { wide: true });
  bindFileUpload(box);
  $("[data-x]", box).onclick = closeModal;
  if ($("#pp-del", box)) $("#pp-del", box).onclick = async () => {
    if (await act(() => api(`/api/inhouse/parts/${p.id}`, { method: "DELETE" }), t("Deleted"))) { closeModal(); refresh(); }
  };
  $("#ih-pf", box).onsubmit = async (e) => {
    e.preventDefault();
    const v = (id) => $(`#${id}`, box)?.value.trim() || "";
    const body = { name: v("pp-name"), description: v("pp-desc"), location: v("pp-loc"), department_id: +v("pp-dept") || null,
      file_id: +v("pp-file") || null, material: v("pp-mat"), default_qty: +v("pp-qty") || 1, archived: !!$("#pp-arch", box)?.checked };
    if (await act(() => api(p ? `/api/inhouse/parts/${p.id}` : "/api/inhouse/parts", { method: p ? "PUT" : "POST", body }), t("Saved"))) { closeModal(); refresh(); }
  };
}

// ---------------------------------------------------------------- departments and people
const roleLabel = (r) => r === "approver" ? t("Can approve") : t("Can order");

async function renderPeople(el) {
  const [depts, everyone, st] = await Promise.all([api("/api/inhouse/departments?archived=true"), api("/api/inhouse/people"), api("/api/inhouse/settings")]);
  const live = depts.filter((d) => !d.archived);
  const people = everyone.filter((p) => p.approval === "approved");
  const pending = everyone.filter((p) => p.approval === "pending");
  const declined = everyone.filter((p) => p.approval === "rejected");
  const bar = (d) => d.budget_used == null ? `<span class="faint">${t("No budget")}</span>`
    : `<div class="bar ih-bar ${d.over_budget ? "over" : d.budget_used > .8 ? "warn" : ""}"><i style="width:${Math.min(100, d.budget_used * 100)}%"></i></div>
       <span class="faint">${[d.budget_g ? `${fmtG(d.month_g)} / ${fmtG(d.budget_g)}` : "", d.budget_h ? `${hours(d.month_s)} / ${num(d.budget_h)} h` : ""].filter(Boolean).join(" · ")}</span>`;
  el.innerHTML = pageHead(t("Departments & people"), t("Who may order, and which department their usage counts on.")) + `
    ${pending.length ? pendingHtml(pending, live) : ""}
    <section class="panel"><div class="section-head ih-pad"><h2>${icon("building")} ${t("Departments")}</h2><span class="meta">${live.length}</span><span class="spacer"></span>
      <button class="btn sm primary" id="ih-adddept">${icon("plus")}${t("Add department")}</button></div>
      ${live.length ? `<div class="table-wrap"><table><thead><tr><th>${t("Department")}</th><th>${t("Cost centre")}</th><th>${t("People")}</th><th>${t("Open")}</th><th>${t("This month")}</th><th></th></tr></thead>
        <tbody>${live.map((d) => `<tr><td><strong>${esc(d.name)}</strong></td><td>${esc(d.cost_centre) || "–"}</td><td>${d.people}</td><td>${d.open_requests}</td>
          <td class="ih-budget">${bar(d)}</td><td class="r"><button class="btn sm ghost" data-dept="${d.id}">${icon("edit")}${t("Edit")}</button></td></tr>`).join("")}</tbody></table></div>`
        : `<div class="ih-pad">${emptyState({ art: "building", title: t("No departments yet"), text: t("E.g. Maintenance, Production, Warehouse, R&D."), actions: `<button class="btn primary" data-firstdept>${icon("plus")}${t("Add department")}</button>` })}</div>`}
    </section>
    <section class="panel" style="margin-top:1.2rem"><div class="section-head ih-pad"><h2>${icon("users")} ${t("People who can order")}</h2><span class="meta">${people.length}</span><span class="spacer"></span>
      <button class="btn sm primary" id="ih-addperson">${icon("plus")}${t("Add person")}</button></div>
      ${people.length ? `<div class="table-wrap"><table><thead><tr><th>${t("Name")}</th><th>${t("Login")}</th><th>${t("Department")}</th><th>${t("Role")}</th><th>${t("Last seen")}</th><th></th></tr></thead>
        <tbody>${people.map((p) => `<tr class="${p.active ? "" : "faint"}"><td><strong>${esc(p.name)}</strong>${p.active ? "" : ` <span class="tag">${t("Can't log in")}</span>`}</td>
          <td>${esc(p.login)}</td><td>${esc(p.department) || "–"}</td><td>${roleLabel(p.role)}</td>
          <td>${p.has_password ? (p.last_seen ? fmtDate(p.last_seen) : t("Never")) : `<span class="tag">${t("Invited")}</span>`}</td>
          <td class="r">${portalOn() ? `<button class="btn sm ghost" data-invite="${p.id}">${icon("qr")}${p.has_password ? t("New password link") : t("Invite link")}</button>` : ""}
            <button class="btn sm ghost" data-person="${p.id}">${icon("edit")}${t("Edit")}</button></td></tr>`).join("")}</tbody></table></div>`
        : `<div class="ih-pad"><p class="muted">${t("Add colleagues one by one and send them a link, or let them create an account themselves (see Request page).")}</p></div>`}
      ${portalOn() ? `<div class="ih-pad"><p class="hint">${icon("info")} ${signupHint(st)} <a href="#/inhouse/share">${t("Change")}</a></p></div>` : ""}
      ${portalOn() ? "" : `<div class="ih-pad"><p class="hint">${icon("info")} ${t("The request page is off, so nobody can log in. People are kept for when you turn it on, and you can still pick them on requests you add.")}</p></div>`}
    </section>
    ${declined.length ? `<details class="panel ih-declined" style="margin-top:1.2rem"><summary class="ih-pad">${t("Declined accounts")} <span class="meta">${declined.length}</span></summary>
      <div class="table-wrap"><table><tbody>${declined.map((p) => `<tr><td><strong>${esc(p.name)}</strong></td><td>${esc(p.email || p.login)}</td>
        <td class="faint">${p.decided_at ? fmtDate(p.decided_at) : ""}</td>
        <td class="r"><button class="btn sm ghost" data-acc-ok="${p.id}">${icon("check")}${t("Approve after all")}</button>
        <button class="btn sm ghost" data-acc-del="${p.id}">${icon("trash")}${t("Remove")}</button></td></tr>`).join("")}</tbody></table></div>
      <p class="hint ih-pad">${t("Declined people can't log in or sign up again with the same e-mail. Remove them to let them try again.")}</p></details>` : ""}
    ${depts.length > live.length ? `<p class="faint" style="margin-top:1rem">${t("Archived")}: ${depts.filter((d) => d.archived).map((d) => `<button class="btn ghost sm" data-dept="${d.id}">${esc(d.name)}</button>`).join("")}</p>` : ""}`;
  $("#ih-adddept", el).onclick = () => deptModal(null);
  if ($("[data-firstdept]", el)) $("[data-firstdept]", el).onclick = () => deptModal(null);
  $$("[data-dept]", el).forEach((b) => b.onclick = () => deptModal(depts.find((d) => d.id === +b.dataset.dept)));
  $("#ih-addperson", el).onclick = () => personModal(null, live);
  $$("[data-person]", el).forEach((b) => b.onclick = () => personModal(people.find((p) => p.id === +b.dataset.person), live));
  $$("[data-acc-ok]", el).forEach((b) => b.onclick = async () => {
    const id = +b.dataset.accOk;
    const row = b.closest("[data-acc]");
    const body = row ? { department_id: +$("[data-acc-dept]", row).value || 0, role: $("[data-acc-role]", row).value } : {};
    if (await act(() => api(`/api/inhouse/people/${id}/approve`, { method: "POST", body }), t("Approved. They can log in now."))) refresh();
  });
  $$("[data-acc-no]", el).forEach((b) => b.onclick = () => declineModal(everyone.find((p) => p.id === +b.dataset.accNo)));
  $$("[data-acc-del]", el).forEach((b) => b.onclick = async () => {
    if (await act(() => api(`/api/inhouse/people/${b.dataset.accDel}`, { method: "DELETE" }), t("Removed"))) refresh();
  });
  $$("[data-invite]", el).forEach((b) => b.onclick = async () => {
    const p = people.find((x) => x.id === +b.dataset.invite);
    const r = await act(() => api(`/api/inhouse/people/${p.id}/invite`, { method: "POST" }));
    if (r?.invite) inviteModal(p, r.invite);
  });
}

const SIGNUP_HINT = {
  invite: "Only people you add here can log in.",
  approve: "Colleagues can create an account on the request page. You approve each one here.",
  code: "Colleagues with the sign-up code can create an account on the request page.",
};
function signupHint(st) {
  const doms = st.signup_mode === "approve" && st.signup_domains
    ? " " + t("E-mails on {domains} are approved at once.", { domains: esc(st.signup_domains) }) : "";
  return t(SIGNUP_HINT[st.signup_mode] || SIGNUP_HINT.invite) + doms;
}

function pendingHtml(pending, depts) {
  return `<section class="panel ih-pending" style="margin-bottom:1.2rem"><div class="section-head ih-pad"><h2>${icon("users")} ${t("Waiting for approval")}</h2>
      <span class="meta">${pending.length}</span></div>
    <p class="muted ih-pad" style="margin-top:0">${t("These colleagues created an account on the request page. They can't log in until you approve them.")}</p>
    <div class="table-wrap"><table><thead><tr><th>${t("Name")}</th><th>${t("E-mail")}</th><th>${t("Department")}</th><th>${t("Role")}</th><th>${t("Signed up")}</th><th></th></tr></thead>
    <tbody>${pending.map((p) => `<tr data-acc="${p.id}"><td><strong>${esc(p.name)}</strong>${p.signup_note ? `<div class="faint ih-note">“${esc(p.signup_note)}”</div>` : ""}</td>
      <td>${esc(p.email || p.login)}</td>
      <td><select data-acc-dept aria-label="${esc(t("Department"))}">${deptOptions(depts, p.department_id)}</select></td>
      <td><select data-acc-role aria-label="${esc(t("Role"))}"><option value="requester">${t("Can order")}</option><option value="approver">${t("Can order and approve for the department")}</option></select></td>
      <td class="faint">${fmtDate(p.created_at)}</td>
      <td class="r nowrap"><button class="btn sm success" data-acc-ok="${p.id}">${icon("check")}${t("Approve")}</button>
        <button class="btn sm ghost" data-acc-no="${p.id}">${icon("x")}${t("Decline")}</button></td></tr>`).join("")}</tbody></table></div></section>`;
}

function declineModal(p) {
  const box = openModal(`<h2>${t("Decline {name}?", { name: esc(p.name) })}</h2>
    <p class="muted">${t("They can't log in. If PrintFarm can send e-mail, they get a short message.")}</p>
    <form class="form" id="ih-dec">${field("dec-why", t("Reason") + optional(), `<textarea id="dec-why" rows="3" maxlength="1000" placeholder="${esc(t("E.g. Only for employees at the factory."))}"></textarea>`)}
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn danger" type="submit">${t("Decline")}</button></div></form>`);
  $("[data-x]", box).onclick = closeModal;
  $("#ih-dec", box).onsubmit = async (e) => {
    e.preventDefault();
    if (await act(() => api(`/api/inhouse/people/${p.id}/reject`, { method: "POST", body: { text: $("#dec-why", box).value.trim() } }), t("Account declined"))) { closeModal(); refresh(); }
  };
}

function deptModal(d) {
  const box = openModal(`<h2>${icon("building")} ${d ? t("Edit department") : t("Add department")}</h2>
    <form class="form" id="ih-df">
      ${field("dd-name", t("Name"), `<input id="dd-name" maxlength="80" required value="${esc(d?.name || "")}" placeholder="${esc(t("E.g. Maintenance"))}">`)}
      ${field("dd-cc", t("Cost centre") + optional(), `<input id="dd-cc" maxlength="60" value="${esc(d?.cost_centre || "")}" placeholder="4410">`, t("Goes on the usage report, so finance knows where to book it."))}
      <div class="two">${field("dd-g", t("Filament budget per month (g)") + optional(), `<input id="dd-g" type="number" min="0" step="any" value="${d?.budget_g || ""}" placeholder="0 = ${esc(t("no budget"))}">`)}
        ${field("dd-h", t("Print hours per month") + optional(), `<input id="dd-h" type="number" min="0" step="any" value="${d?.budget_h || ""}">`)}</div>
      <p class="hint">${t("Over budget, even spare parts wait for approval.")}</p>
      <div class="btn-row">${d ? `<button type="button" class="btn danger-ghost" id="dd-del">${icon("trash")}${d.archived ? t("Delete") : t("Delete or archive")}</button>` : ""}
        ${d?.archived ? `<button type="button" class="btn" id="dd-unarch">${t("Bring back")}</button>` : ""}<span class="spacer"></span>
        <button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn primary" type="submit">${t("Save")}</button></div></form>`);
  $("[data-x]", box).onclick = closeModal;
  const body = (extra = {}) => ({ name: $("#dd-name", box).value.trim(), cost_centre: $("#dd-cc", box).value.trim(),
    budget_g: +$("#dd-g", box).value || 0, budget_h: +$("#dd-h", box).value || 0, archived: !!d?.archived, ...extra });
  if ($("#dd-del", box)) $("#dd-del", box).onclick = async () => {
    const r = await act(() => api(`/api/inhouse/departments/${d.id}`, { method: "DELETE" }));
    if (r) { toast(r.archived ? t("The department has requests, so it was archived. The history stays.") : t("Deleted"), "ok"); closeModal(); refresh(); }
  };
  if ($("#dd-unarch", box)) $("#dd-unarch", box).onclick = async () => {
    if (await act(() => api(`/api/inhouse/departments/${d.id}`, { method: "PUT", body: body({ archived: false }) }), t("Saved"))) { closeModal(); refresh(); }
  };
  $("#ih-df", box).onsubmit = async (e) => {
    e.preventDefault();
    if (await act(() => api(d ? `/api/inhouse/departments/${d.id}` : "/api/inhouse/departments", { method: d ? "PUT" : "POST", body: body() }), t("Saved"))) { closeModal(); refresh(); }
  };
}

function personModal(p, depts) {
  const box = openModal(`<h2>${icon("users")} ${p ? t("Edit {name}", { name: esc(p.name) }) : t("Add person")}</h2>
    <form class="form" id="ih-pe">
      <div class="two">${field("pe-name", t("Name"), `<input id="pe-name" maxlength="80" required value="${esc(p?.name || "")}">`)}
        ${field("pe-login", t("Login"), `<input id="pe-login" maxlength="80" required value="${esc(p?.login || "")}" placeholder="${esc(t("E-mail or initials"))}" autocapitalize="off">`)}</div>
      ${field("pe-email", t("E-mail") + optional(), `<input id="pe-email" type="email" maxlength="120" value="${esc(p?.email || "")}" placeholder="ole@firma.dk" autocapitalize="off">`, t("Only needed when the login isn't an e-mail."))}
      <div class="two">${field("pe-dept", t("Department"), `<select id="pe-dept">${deptOptions(depts, p?.department_id ?? null)}</select>`)}
        ${field("pe-role", t("Role"), `<select id="pe-role"><option value="requester">${t("Can order")}</option>
          <option value="approver" ${p?.role === "approver" ? "selected" : ""}>${t("Can order and approve for the department")}</option></select>`)}</div>
      ${field("pe-pw", (p ? t("New password") : t("Password")) + optional(), `<input id="pe-pw" type="text" minlength="6" maxlength="200" autocomplete="new-password">`,
        p ? t("Leave empty to keep it.") : t("Leave empty and you get a link they use to choose their own password."))}
      ${field("pe-ntfy", t("Phone messages (ntfy topic)") + optional(), `<input id="pe-ntfy" maxlength="200" value="${esc(p?.ntfy_topic || "")}" placeholder="firma-ole-4821">`,
        t("They get a message when their part is ready. They can also set it themselves on the request page."))}
      ${p ? `<label class="ih-inline"><input type="checkbox" id="pe-active" ${p.active ? "checked" : ""}> ${t("Can log in")}</label>` : ""}
      <div class="btn-row">${p ? `<button type="button" class="btn danger-ghost" id="pe-del">${icon("trash")}${t("Remove")}</button>` : ""}<span class="spacer"></span>
        <button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn primary" type="submit">${t("Save")}</button></div></form>`, { wide: true });
  $("[data-x]", box).onclick = closeModal;
  if ($("#pe-del", box)) $("#pe-del", box).onclick = async () => {
    if (!(await confirmModal(t("Remove {name}?", { name: p.name }), t("They can't log in any more. Their requests stay."), t("Remove"), true))) return;
    if (await act(() => api(`/api/inhouse/people/${p.id}`, { method: "DELETE" }), t("Removed"))) refresh();
  };
  $("#ih-pe", box).onsubmit = async (e) => {
    e.preventDefault();
    const v = (id) => $(`#${id}`, box)?.value.trim() || "";
    const body = { name: v("pe-name"), login: v("pe-login"), email: v("pe-email"), department_id: +v("pe-dept") || null, role: v("pe-role"),
      password: $("#pe-pw", box).value, ntfy_topic: v("pe-ntfy"), active: p ? $("#pe-active", box).checked : true };
    const r = await act(() => api(p ? `/api/inhouse/people/${p.id}` : "/api/inhouse/people", { method: p ? "PUT" : "POST", body }), t("Saved"));
    if (!r) return;
    closeModal();
    if (r.invite) inviteModal(r, r.invite);
    refresh();
  };
}

function inviteModal(p, token) {
  const url = `${portalUrl()}#/invite/${token}`;
  const box = openModal(`<h2>${icon("qr")} ${t("Link for {name}", { name: esc(p.name) })}</h2>
    <p class="muted">${t("Send this link to {name}, or let them scan the code. They choose their own password. The link works once, for 14 days.", { name: esc(p.name) })}</p>
    <div class="ih-invite">${qrSvg(url, { label: t("QR code") })}<div class="grow">
      <div class="field"><label>${t("Login")}</label><input readonly value="${esc(p.login)}"></div>
      <div class="field"><label>${t("Link")}</label><input readonly value="${esc(url)}" id="ih-inv-url"></div>
      <div class="btn-row"><button class="btn primary" id="ih-copy">${icon("copy")}${t("Copy link")}</button>
        <a class="btn" href="mailto:?subject=${encodeURIComponent(t("Order 3D prints"))}&body=${encodeURIComponent(t("Hi {name}, you can now order 3D printed parts here: {url}", { name: p.name, url }))}">${icon("upload")}${t("E-mail it")}</a></div></div></div>
    <div class="btn-row end" style="margin-top:1rem"><button class="btn ghost" data-x>${t("Close")}</button></div>`, { wide: true });
  $("[data-x]", box).onclick = closeModal;
  $("#ih-copy", box).onclick = async () => {
    try { await navigator.clipboard.writeText(url); toast(t("Copied"), "ok"); } catch { $("#ih-inv-url", box).select(); }
  };
}

// ---------------------------------------------------------------- usage
async function renderUsage(el, month) {
  const [u, st] = await Promise.all([api(`/api/inhouse/usage${month ? `?month=${month}` : ""}`), api("/api/inhouse/settings")]);
  S.settings = st;
  const maxG = Math.max(1, ...u.months.map((m) => m.grams));
  const mName = (m) => new Date(m + "-15").toLocaleDateString(LOCALE, { month: "short" });
  el.innerHTML = pageHead(t("Usage"), t("What each department and project used: filament and print hours, no prices."),
    `<input type="month" id="ih-month" value="${u.month}" aria-label="${t("Month")}">
     <a class="btn" href="/api/inhouse/usage.csv?month=${u.month}" download>${icon("download")}${t("Export for finance (CSV)")}</a>`) + `
    <div class="stats ih-stats">
      ${statTile("printing", "spool", fmtG(u.total.grams), t("Filament"))}
      ${statTile("preparing", "clock", t("{h} h", { h: num(u.total.hours, 1) }), t("Print hours"))}
      ${statTile("success", "box", num(u.total.parts), t("Parts made"))}
      ${statTile(u.total.waste_g ? "failed" : "offline", "alert", fmtG(u.total.waste_g), t("Misprints (waste)"))}
      ${u.total.personal_g ? statTile("ready", "sparkles", fmtG(u.total.personal_g), extrasLabel(S.settings), t("{n} pcs, included above", { n: num(u.total.personal_parts) })) : ""}
    </div>
    <div class="ih-cols">
      <section class="panel"><div class="section-head ih-pad"><h2>${icon("building")} ${t("Per department")}</h2></div>
        ${u.departments.length ? `<div class="table-wrap"><table><thead><tr><th>${t("Department")}</th><th>${t("Cost centre")}</th><th class="r">${t("Parts")}</th><th class="r">${t("Filament")}</th><th class="r">${t("Hours")}</th><th class="r">${esc(extrasLabel(S.settings))}</th><th>${t("Budget")}</th></tr></thead>
          <tbody>${u.departments.map((d) => {
            const used = Math.max(d.budget_g ? d.grams / d.budget_g : 0, d.budget_h ? d.hours / d.budget_h : 0);
            return `<tr><td><strong>${esc(d.name || t("No department"))}</strong></td><td>${esc(d.cost_centre) || "–"}</td><td class="r">${num(d.parts)}</td>
              <td class="r">${fmtG(d.grams)}</td><td class="r">${num(d.hours, 1)}</td><td class="r">${d.personal_g ? fmtG(d.personal_g) : "–"}</td>
              <td class="ih-budget">${d.budget_g || d.budget_h ? `<div class="bar ih-bar ${used >= 1 ? "over" : used > .8 ? "warn" : ""}"><i style="width:${Math.min(100, used * 100)}%"></i></div><span class="faint">${num(used * 100)} %</span>` : "<span class='faint'>–</span>"}</td></tr>`;
          }).join("")}</tbody></table></div>` : `<div class="ih-pad"><p class="muted">${t("Nothing printed for requests this month yet.")}</p></div>`}
      </section>
      <section class="card pad-lg"><h2>${t("Last 6 months")}</h2>
        <div class="ih-months">${u.months.map((m) => `<a href="#/inhouse/usage/${m.month}" class="ih-mbar ${m.month === u.month ? "on" : ""}" title="${fmtG(m.grams)} · ${num(m.hours, 1)} h">
          <i style="height:${Math.max(2, m.grams / maxG * 100)}%"></i><span>${mName(m.month)}</span></a>`).join("")}</div>
        <p class="faint">${t("Filament per month. Tap a month to see it.")}</p></section>
    </div>
    ${u.codes.length ? `<section class="panel" style="margin-top:1.2rem"><div class="section-head ih-pad"><h2>${t("Per cost code and project")}</h2></div>
      <div class="table-wrap"><table><thead><tr><th>${t("Cost code")}</th><th>${t("Project")}</th><th class="r">${t("Requests")}</th><th class="r">${t("Parts")}</th><th class="r">${t("Filament")}</th><th class="r">${t("Hours")}</th></tr></thead>
      <tbody>${u.codes.map((c) => `<tr><td>${esc(c.cost_code) || "–"}</td><td>${esc(c.project) || "–"}</td><td class="r">${c.requests}</td><td class="r">${num(c.parts)}</td><td class="r">${fmtG(c.grams)}</td><td class="r">${num(c.hours, 1)}</td></tr>`).join("")}</tbody></table></div></section>` : ""}`;
  $("#ih-month", el).onchange = (e) => { if (e.target.value) location.hash = `#/inhouse/usage/${e.target.value}`; };
}

// ---------------------------------------------------------------- statistics
const money = (v, cur) => `${Number(v || 0).toLocaleString(LOCALE, { maximumFractionDigits: v >= 100 ? 0 : 2 })} ${esc(cur)}`;

/** One-series column chart (single hue, no legend: the title names it). Hover shows the value. */
function columns(items, { value, label, tip, every = 1 }) {
  const max = Math.max(1, ...items.map(value));
  return `<div class="ih-cols-chart" role="img">${items.map((x, i) => `<div class="ih-col" tabindex="0" data-tip="${esc(tip(x))}">
      <i style="height:${value(x) ? Math.max(3, value(x) / max * 100) : 0}%"></i>
      <span>${i % every === 0 ? esc(label(x)) : ""}</span></div>`).join("")}</div>`;
}

async function renderStats(el, daysArg) {
  const days = +daysArg || 30;
  const [st, set] = await Promise.all([api(`/api/inhouse/stats?days=${days}`), api("/api/inhouse/settings")]);
  S.settings = set;
  const m = st.month_total, cur = st.rates.currency;
  const dayLabel = (d) => new Date(d + "T12:00").toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
  const kinds = [["print", "Print a part"], ["file", "Own file or link"], ["design", "Design"]];
  const rate = m.misprint_rate == null ? "–" : `${num(m.misprint_rate * 100, 1)} %`;
  const dmax = Math.max(1, ...st.departments.map((d) => d.cost));
  el.innerHTML = pageHead(t("Statistics"), t("How much the print room makes for the company, and what it costs. Costs are estimates for filament, power and machine wear."),
    `<div class="segmented">${[14, 30, 90].map((d) => `<button type="button" data-days="${d}" aria-pressed="${d === days}">${t("{n} days", { n: d })}</button>`).join("")}</div>`) + `
    <h2 class="ih-h2">${t("This month")}</h2>
    <div class="stats ih-stats ih-stats-wide">
      ${statTile("clear_plate", "inbox", num(m.requests), t("Requests in"), t("{n} a day on average", { n: num(m.per_day, 1) }))}
      ${statTile("success", "box", num(m.parts), t("Parts made"), t("{n} requests finished", { n: num(m.finished) }))}
      ${statTile("printing", "spool", fmtG(m.grams), t("Filament"), t("{h} print hours", { h: num(m.hours, 1) }))}
      ${statTile("preparing", "chart", money(m.cost.total, cur), t("Estimated cost"), `${money(m.cost.filament, cur)} ${t("filament")} · ${money(m.cost.power + m.cost.machine, cur)} ${t("power and wear")}`)}
      ${statTile(m.misprint_rate > .1 ? "failed" : "offline", "alert", rate, t("Misprints"), t("{n} pcs", { n: num(m.misprints) }))}
      ${statTile("idle", "clock", m.avg_turnaround_h == null ? "–" : t("{h} h", { h: num(m.avg_turnaround_h, 1) }), t("Request to ready"),
        m.avg_decision_h == null ? "" : t("{h} h to a decision", { h: num(m.avg_decision_h, 1) }))}
    </div>
    <div class="ih-cols">
      <section class="card pad-lg"><h2>${t("Requests per day")}</h2>
        ${columns(st.series, { value: (x) => x.requests, label: (x) => dayLabel(x.day), every: Math.ceil(st.series.length / 7),
          tip: (x) => `${dayLabel(x.day)}: ${x.requests === 1 ? t("1 request") : t("{n} requests", { n: x.requests })}, ${t("{n} parts made", { n: x.parts })}` })}
        <details class="ih-table-view"><summary>${t("Show as table")}</summary><div class="table-wrap"><table><thead><tr><th>${t("Day")}</th><th class="r">${t("Requests")}</th><th class="r">${t("Parts")}</th><th class="r">${t("Filament")}</th></tr></thead>
          <tbody>${st.series.slice().reverse().filter((x) => x.requests || x.parts).map((x) => `<tr><td>${dayLabel(x.day)}</td><td class="r">${x.requests}</td><td class="r">${x.parts}</td><td class="r">${fmtG(x.grams)}</td></tr>`).join("") || `<tr><td colspan="4" class="faint">${t("Nothing yet")}</td></tr>`}</tbody></table></div></details></section>
      <section class="card pad-lg"><h2>${t("Filament per day")}</h2>
        ${columns(st.series, { value: (x) => x.grams, label: (x) => dayLabel(x.day), every: Math.ceil(st.series.length / 7),
          tip: (x) => `${dayLabel(x.day)}: ${fmtG(x.grams)}` })}</section>
    </div>
    <div class="ih-cols" style="margin-top:1.2rem">
      <section class="card pad-lg"><h2>${t("Work and {extra}", { extra: esc(extrasLabel(set)) })}</h2>
        <div class="ih-split">${[["work", t("Work")], ["extra", extrasLabel(set)]].map(([k, l]) => {
          const x = st.split[k];
          return `<div class="ih-split-col"><strong>${esc(l)}</strong><div class="ih-big">${money(x.cost.total, cur)}</div>
            <dl class="kv"><dt>${t("Parts")}</dt><dd>${num(x.parts)}</dd><dt>${t("Filament")}</dt><dd>${fmtG(x.grams)}</dd><dt>${t("Print hours")}</dt><dd>${num(x.hours, 1)}</dd></dl></div>`;
        }).join("")}</div>
        <p class="faint">${t("Kinds of requests this month")}: ${kinds.map(([k, l]) => `${t(l)} <b>${num(st.kinds[k] || 0)}</b>`).join(" · ")}</p></section>
      <section class="card pad-lg"><h2>${t("Estimated cost per department")}</h2>
        ${st.departments.length ? `<ul class="ih-hbars">${st.departments.map((d) => `<li data-tip="${esc(`${fmtG(d.grams)} · ${num(d.hours, 1)} h · ${num(d.parts)} ${t("pcs")}`)}" tabindex="0">
          <span class="ih-hb-name">${esc(d.name || t("No department"))}</span><span class="ih-hb-bar"><i style="width:${Math.max(1, d.cost / dmax * 100)}%"></i></span><b>${money(d.cost, cur)}</b></li>`).join("")}</ul>`
          : `<p class="faint">${t("Nothing printed for requests this month yet.")}</p>`}
        ${st.top.length ? `<h3>${t("Ordered most often")}</h3><ol class="ih-top">${st.top.map((x) => `<li><span>${esc(x.name)}</span><span class="faint">${x.requests === 1 ? t("1 request") : t("{n} requests", { n: x.requests })} · ${num(x.qty)} ${t("pcs")}</span></li>`).join("")}</ol>` : ""}</section>
    </div>
    <p class="hint" style="margin-top:1rem">${icon("info")} ${t("Cost per kg {kg}, power {kwh} per kWh at {w} W, machine wear {mh} per hour. Change them under Filament and the price settings.",
      { kg: money(st.rates.price_per_kg, cur), kwh: money(st.rates.kwh_price, cur), w: num(st.rates.printer_watts), mh: money(st.rates.machine_per_hour, cur) })}</p>`;
  $$("[data-days]", el).forEach((b) => b.onclick = () => { location.hash = `#/inhouse/stats/${b.dataset.days}`; });
  bindTips(el);
}

function bindTips(el) {
  let tip = $(".ih-tip");
  if (!tip) { tip = document.createElement("div"); tip.className = "ih-tip"; tip.hidden = true; document.body.append(tip); }
  const show = (e) => {
    const t_ = e.currentTarget, r = t_.getBoundingClientRect();
    tip.textContent = t_.dataset.tip;
    tip.hidden = false;
    tip.style.left = `${Math.min(window.innerWidth - tip.offsetWidth - 8, Math.max(8, r.left + r.width / 2 - tip.offsetWidth / 2))}px`;
    tip.style.top = `${r.top + window.scrollY - tip.offsetHeight - 8}px`;
  };
  const hide = () => { tip.hidden = true; };
  $$("[data-tip]", el).forEach((x) => { x.onmouseenter = show; x.onfocus = show; x.onmouseleave = hide; x.onblur = hide; });
}

// ---------------------------------------------------------------- share the request page + rules
/** On/off switch for the request page (used here and under Settings). */
export function portalSwitchHtml(on, id = "ih-portal") {
  return `<div class="ih-switch-card"><div><h2>${t("Request page for colleagues")}</h2>
      <p class="muted">${on ? t("On. Colleagues log in on their own page and send requests. They never see the printers or settings.")
        : t("Off. Only the print room uses PrintFarm. You add requests yourself, and the request page and its links are closed.")}</p></div>
    <label class="switch" title="${esc(on ? t("Turn off") : t("Turn on"))}"><input type="checkbox" id="${id}" ${on ? "checked" : ""} aria-label="${esc(t("Request page for colleagues"))}"><span></span></label></div>`;
}
export async function setPortal(on) {
  const r = await act(() => api("/api/inhouse/settings", { method: "PUT", body: { portal: on } }),
    on ? t("The request page is on") : t("The request page is off"));
  if (r) await reloadSettings();
  return !!r;
}

async function renderShare(el) {
  const st = await api("/api/inhouse/settings");
  const url = portalUrl();
  const local = /^(localhost|127\.)/.test(new URL(url).hostname);
  const on = st.portal;
  el.innerHTML = pageHead(t("Request page"), t("Your colleagues' own page. They only see their requests and the spare parts, never the printers or settings.")) + `
    <section class="card pad-lg">${portalSwitchHtml(on)}</section>
    ${on ? `<div class="ih-cols" style="margin-top:1.2rem">
      <section class="card pad-lg ih-share"><h2>${icon("qr")} ${t("Share it")}</h2>
        <div class="ih-invite">${qrSvg(url, { label: t("QR code") })}<div class="grow">
          <div class="field"><label>${t("Address")}</label><input readonly value="${esc(url)}" id="ih-url"></div>
          ${local ? `<div class="alert warn">${icon("alert")}<span>${t("This address only works on this computer. Open PrintFarm with its network address, or set the address under Notifications → Link in messages.")}</span></div>` : ""}
          <div class="btn-row"><button class="btn" id="ih-copyurl">${icon("copy")}${t("Copy link")}</button>
            <a class="btn primary" href="#/inhouse/print/poster" target="_blank" rel="noopener">${icon("download")}${t("Print poster")}</a>
            <a class="btn" href="/request" target="_blank" rel="noopener">${icon("globe")}${t("Open")}</a></div>
          <p class="hint">${t("Hang the poster in the canteen or by the machines. On a phone the page can be added to the home screen like an app.")}</p></div></div></section>
      <section class="card pad-lg form"><h2>${icon("shield")} ${t("Approval")}</h2>
        <div class="choices ih-choices3">${[
          ["always", "Approve everything", "Every request waits for you or a department approver."],
          ["parts", "Spare parts go straight through", "Known spare parts with a print file go to the queue by themselves. New things wait for approval."],
          ["never", "No approval", "Everything is approved at once. Parts with a print file go straight to the queue."],
        ].map(([k, a, b]) => `<button type="button" class="choice" data-ap="${k}" aria-pressed="${st.approval === k}"><span class="check">${icon("check")}</span><strong>${t(a)}</strong><p>${t(b)}</p></button>`).join("")}</div>
        ${field("ih-max", t("Most pieces without approval"), `<input id="ih-max" type="number" min="0" max="10000" value="${st.auto_max_qty}">`, t("Larger orders of a spare part wait for approval."))}
        <p class="hint">${t("Design requests always go through you.")}</p></section>
    </div>
    <section class="card pad-lg form" style="margin-top:1.2rem" id="ih-signup"><h2>${icon("users")} ${t("Who can get an account")}</h2>
      <div class="choices ih-choices3">${[
        ["approve", "Anyone asks, you approve", "Colleagues create an account themselves. You get a message and approve or decline it."],
        ["code", "Anyone with the code", "Colleagues with the sign-up code get in at once. Put it on the poster or the intranet."],
        ["invite", "Only people you add", "No sign-up. You add colleagues under Departments & people and send them a link."],
      ].map(([k, a, b]) => `<button type="button" class="choice" data-su="${k}" aria-pressed="${st.signup_mode === k}"><span class="check">${icon("check")}</span><strong>${t(a)}</strong><p>${t(b)}</p></button>`).join("")}</div>
      ${st.signup_mode === "approve" ? field("ih-doms", t("Approve these work e-mails at once") + optional(), `<input id="ih-doms" maxlength="300" value="${esc(st.signup_domains)}" placeholder="firma.dk" autocapitalize="off" autocomplete="off">`,
        t("E-mail domains, separated by commas. Everyone else waits for you.")) : ""}
      ${st.signup_mode === "code" ? field("ih-code", t("Sign-up code"), `<input id="ih-code" maxlength="60" value="${esc(st.signup_code)}" autocomplete="off">`, t("At least 4 characters.")) : ""}
    </section>
    <section class="card pad-lg" style="margin-top:1.2rem"><h2>${icon("sparkles")} ${t("How it looks")}</h2>
      <p class="muted" style="margin:.3rem 0 1rem">${t("Your logo, name and colour on the request page. The preview shows what colleagues see on their phone.")}</p>
      <div id="ih-brand"></div></section>` : ""}
    <section class="card pad-lg form" style="margin-top:1.2rem"><h2>${icon("settings")} ${t("Settings")}</h2>
      ${on ? `<div class="two">${field("ih-pickup", t("Where are finished parts picked up?"), `<input id="ih-pickup" maxlength="200" value="${esc(st.pickup)}" placeholder="${esc(t("E.g. the shelf by the print room door"))}">`, t("Shown when a part is ready."))}
        <div></div></div>` : ""}
      <div class="two">${field("ih-xlabel", t("Name of the non-work category"), `<input id="ih-xlabel" maxlength="40" value="${esc(st.personal_label)}" placeholder="${esc(t("Non-production"))}">`, t("For things that aren't for work, like Christmas decorations. Low priority, counted apart from work."))}
        <div class="field"><label>${esc(extrasLabel(st))}</label>
          <label class="ih-inline"><input type="checkbox" id="ih-xon" ${st.personal_allowed ? "checked" : ""}> ${t("Colleagues may ask for it")}</label>
          <label class="ih-inline">${t("At most")} <input id="ih-xmax" type="number" min="1" max="10000" value="${st.personal_max_qty}" style="width:5.5rem"> ${t("pcs per request")}</label></div></div>
      <div class="two">${field("ih-next", t("Next request number"), `<input id="ih-next" type="number" min="1" value="${st.next_number}">`)}
        <div class="field"><label>${t("Request form")}</label>
          <label class="ih-inline"><input type="checkbox" id="ih-askcc" ${st.ask_cost_code ? "checked" : ""}> ${t("Ask for cost code and project")}</label>
          ${on ? `<label class="ih-inline"><input type="checkbox" id="ih-notif" ${st.notify_requesters ? "checked" : ""}> ${t("Send phone messages to colleagues who set up ntfy")}</label>` : ""}
          <label class="ih-inline"><input type="checkbox" id="ih-autorel" ${st.auto_release ? "checked" : ""}> ${t("Ready for pickup as soon as it's printed (skip the check)")}</label></div></div>
      <p class="hint">${icon("bell")} ${t("You get new requests as phone messages too. Set it up under <a href=\"#/notify\">Notifications</a>.")}</p></section>`;
  $("#ih-portal", el).onchange = async (e) => {
    if (await setPortal(e.target.checked)) renderShare(el); else e.target.checked = !e.target.checked;
  };
  if (!on) {
    const save = (body) => act(() => api("/api/inhouse/settings", { method: "PUT", body }), t("Saved"));
    $("#ih-next", el).onchange = (e) => save({ next_number: +e.target.value || 1 });
    $("#ih-askcc", el).onchange = (e) => save({ ask_cost_code: e.target.checked });
    $("#ih-autorel", el).onchange = (e) => save({ auto_release: e.target.checked });
    $("#ih-xlabel", el).onchange = (e) => save({ personal_label: e.target.value.trim() });
    $("#ih-xon", el).onchange = (e) => save({ personal_allowed: e.target.checked });
    $("#ih-xmax", el).onchange = (e) => save({ personal_max_qty: +e.target.value || 1 });
    return;
  }
  mountBrandEditor($("#ih-brand", el), { fallbackName: store.settings.farm_name || "" });
  const save = (body) => act(() => api("/api/inhouse/settings", { method: "PUT", body }), t("Saved"));
  $("#ih-copyurl", el).onclick = async () => { try { await navigator.clipboard.writeText(url); toast(t("Copied"), "ok"); } catch { $("#ih-url", el).select(); } };
  $$("[data-ap]", el).forEach((b) => b.onclick = async () => { $$("[data-ap]", el).forEach((x) => x.setAttribute("aria-pressed", x === b)); await save({ approval: b.dataset.ap }); });
  $("#ih-max", el).onchange = (e) => save({ auto_max_qty: +e.target.value || 0 });
  $("#ih-pickup", el).onchange = (e) => save({ pickup: e.target.value.trim() });
  $$("[data-su]", el).forEach((b) => b.onclick = async () => {
    const mode = b.dataset.su;
    let body = { signup: mode };
    if (mode === "code" && !st.signup_code) {
      // The code rule needs a code: suggest one they can change.
      body = { ...body, signup_code: Math.random().toString(36).slice(2, 8) };
    }
    if (await save(body)) renderShare(el);
  });
  if ($("#ih-doms", el)) $("#ih-doms", el).onchange = async (e) => { const r = await save({ signup_domains: e.target.value }); if (r) e.target.value = r.signup_domains; };
  if ($("#ih-code", el)) $("#ih-code", el).onchange = (e) => save({ signup_code: e.target.value.trim() });
  $("#ih-next", el).onchange = (e) => save({ next_number: +e.target.value || 1 });
  $("#ih-askcc", el).onchange = (e) => save({ ask_cost_code: e.target.checked });
  $("#ih-notif", el).onchange = (e) => save({ notify_requesters: e.target.checked });
  $("#ih-autorel", el).onchange = (e) => save({ auto_release: e.target.checked });
  $("#ih-xlabel", el).onchange = (e) => save({ personal_label: e.target.value.trim() });
  $("#ih-xon", el).onchange = (e) => save({ personal_allowed: e.target.checked });
  $("#ih-xmax", el).onchange = (e) => save({ personal_max_qty: +e.target.value || 1 });
}

// ---------------------------------------------------------------- printable label and poster
async function renderPrint(main, kind, id) {
  let sheet = "", page = "";
  const name = store.settings.farm_name || "PrintFarm";
  if (kind === "label") {
    const r = await api(`/api/inhouse/requests/${id}`);
    const url = `${portalUrl()}#/scan/${r.token}`;
    sheet = `<div class="ih-label">${qrSvg(url, { label: r.ref })}<div class="ih-label-txt">
      <b class="ih-label-ref">${esc(r.ref)}</b><strong>${esc(r.title)}</strong>
      <span>${esc([r.department, r.requester].filter(Boolean).join(" · "))}</span>
      <span>${esc(fmtDate(r.ready_at || r.created_at))}${r.material ? ` · ${esc(r.material)}` : ""}${r.cost_code ? ` · ${esc(r.cost_code)}` : ""}</span>
      <small>${t("Scan to order again")}</small></div></div>`;
    page = "@page { size: 62mm 40mm; margin: 0; }";
  } else {
    const st = await api("/api/inhouse/settings");
    const url = portalUrl();
    sheet = `<div class="ih-poster"><div class="ih-poster-brand">${esc(name)}</div>
      <h1>${t("Need a part printed?")}</h1>
      <p class="ih-poster-lead">${t("Spare parts, holders, jigs and tools. Scan the code and send a request. We'll tell you when it's ready.")}</p>
      <div class="ih-poster-qr">${qrSvg(url, { label: t("QR code") })}</div>
      <div class="ih-poster-url">${esc(url)}</div>
      <ol class="ih-poster-steps"><li><b>${t("Scan")}</b>${t("with your phone camera")}</li><li><b>${t("Describe")}</b>${t("what you need, add a photo")}</li><li><b>${t("Pick up")}</b>${esc(st.pickup || t("when you get the message"))}</li></ol>
      ${st.signup_mode === "code" && st.signup_code ? `<div class="ih-poster-code">${t("First time? Sign up with the code")} <b>${esc(st.signup_code)}</b></div>`
        : st.signup_mode === "approve" ? `<div class="ih-poster-code">${t("First time? Create an account on the page.")}</div>` : ""}
      <p class="ih-poster-design">${t("Got a problem but no part? Send a design request, and we'll come and have a look.")}</p></div>`;
    page = "@page { size: A4; margin: 12mm; }";
  }
  main.innerHTML = `<div class="biz-print-bar"><button class="btn primary" id="do-print">${icon("download")}${t("Print")}</button>
    <span class="hint">${kind === "label" ? t("Label 62 × 40 mm (e.g. Brother DK). Stick it on the part or its bag.") : t("A4 poster.")}</span>
    <span class="spacer"></span><button class="btn" id="back">${t("Close")}</button></div><div class="ih-sheet">${sheet}</div>`;
  $("#do-print").onclick = () => window.print();
  $("#back").onclick = () => { if (window.opener) window.close(); else history.back(); };
  let style = document.getElementById("ih-page-size");
  if (!style) { style = document.createElement("style"); style.id = "ih-page-size"; document.head.append(style); }
  style.textContent = page;
}

// ---------------------------------------------------------------- dashboard, printer card
let ovCache = null;
registerDashboardSection({
  id: "inhouse", order: 12, module: "inhouse",
  render(el) {
    let alive = true;
    const load = async () => {
      const [ov, list] = await Promise.all([api("/api/inhouse/overview"), api("/api/inhouse/requests?status=open&limit=60")]).catch(() => [null, []]);
      if (!alive || !el.isConnected || !ov) return;
      ovCache = ov;
      const wait = list.filter((r) => ["new", "approved", "printed"].includes(r.status));
      const ready = list.filter((r) => r.status === "ready");
      const accounts = ov.counts.accounts || 0;
      if (!wait.length && !ready.length && !accounts) { el.innerHTML = ""; return; }
      const MAX = 4;
      el.innerHTML = `<div class="section-head"><h2>${icon("inbox")} ${t("Requests")}</h2><span class="meta">${wait.length}</span><span class="spacer"></span>
        <a class="btn sm ghost" href="#/inhouse">${t("Open requests")}${icon("chevron")}</a></div>
        <div class="panel todo">${accounts ? `<div class="todo-item st-paused"><span class="ti">${icon("users")}</span><div class="txt"><strong>${accounts === 1 ? t("1 colleague waits for an account") : t("{n} colleagues wait for an account", { n: accounts })}</strong>
          <span>${t("They signed up on the request page.")}</span></div><a class="btn sm" href="#/inhouse/people">${t("Review")}</a></div>` : ""}${wait.slice(0, MAX).map((r) => `<div class="todo-item st-${r.priority === "urgent" ? "failed" : STATUS[r.status][0]}"><span class="ti">${icon(r.kind === "design" ? "ruler" : "inbox")}</span>
          <div class="txt"><strong>${esc(r.ref)} ${esc(r.title)}${r.priority === "urgent" ? ` · ${t("Urgent")}` : ""}</strong><span>${esc([r.requester, r.department, t(STATUS[r.status][1])].filter(Boolean).join(" · "))}</span></div>
          ${r.status === "new" && r.file && r.kind !== "design" ? `<button class="btn sm success" data-ok="${r.id}">${icon("check")}${t("Approve")}</button>`
            : r.status === "printed" ? `<a class="btn sm success" href="#/inhouse/r/${r.id}">${icon("check")}${t("Check")}</a>` : `<a class="btn sm" href="#/inhouse/r/${r.id}">${t("Open")}</a>`}</div>`).join("")}
        ${wait.length > MAX ? `<div class="todo-item"><div class="txt"><span>${t("{n} more", { n: wait.length - MAX })}</span></div><a class="btn sm" href="#/inhouse">${t("See all")}</a></div>` : ""}
        ${ready.length ? `<div class="todo-item st-success"><span class="ti">${icon("box")}</span><div class="txt"><strong>${ready.length === 1 ? t("1 part waits to be picked up") : t("{n} parts wait to be picked up", { n: ready.length })}</strong>
          <span>${esc(ready.slice(0, 3).map((r) => `${r.ref} ${r.requester}`).join(" · "))}</span></div><a class="btn sm" href="#/inhouse">${t("Show")}</a></div>` : ""}</div>`;
      $$("[data-ok]", el).forEach((b) => b.onclick = async () => {
        if (await act(() => api(`/api/inhouse/requests/${b.dataset.ok}/decide`, { method: "POST", body: { action: "approve" } }), t("Approved. It's in the print queue."))) load();
      });
    };
    load();
    const off = onMessage("inhouse.update", () => { clearTimeout(el._t); el._t = setTimeout(load, 300); });
    return () => { alive = false; off(); };
  },
});

registerPrinterCardNote({
  id: "inhouse", order: 1, module: "inhouse",
  render(p) {
    const x = p.inhouse;
    if (!x) return "";
    return `<div class="q-cardnext ih-cardnote">${icon("inbox")}<span>${t("For")} <b>${esc(x.department || x.requester)}</b> · ${esc(x.ref)}${x.priority === "urgent" ? ` · <b class="ih-urgent-text">${t("Urgent")}</b>` : ""}</span></div>`;
  },
});
void ovCache;

// ---------------------------------------------------------------- Settings page: the request page's switch
registerSettingsSection({
  id: "inhouse-portal", order: 10, module: "inhouse",
  render(el) {
    const draw = () => {
      const on = portalOn();
      el.innerHTML = `<section class="card pad-lg">${portalSwitchHtml(on, "set-portal")}
        ${on ? `<div class="btn-row" style="margin-top:.9rem"><a class="btn sm" href="#/inhouse/share">${icon("sparkles")}${t("Logo, name and colour")}</a>
          <a class="btn sm ghost" href="/request" target="_blank" rel="noopener">${icon("globe")}${t("Open the request page")}</a></div>` : ""}</section>`;
      $("#set-portal", el).onchange = async (e) => { await setPortal(e.target.checked); draw(); };
    };
    draw();
  },
});

// ---------------------------------------------------------------- setup wizard and tour
registerSetupStep({
  id: "inhouse", order: 45,
  when: (draft) => draft.modules.inhouse,
  title: "Your departments",
  lead: "Who orders parts from you? Type the departments, one per line. Usage is counted per department. You can change this later.",
  render(el) {
    el.innerHTML = `<div class="form" style="max-width:560px">
      <div class="field"><label for="w-depts">${t("Departments")}</label>
        <textarea id="w-depts" rows="5" placeholder="${esc(t("Maintenance\nProduction\nWarehouse\nR&D"))}"></textarea></div>
      <div class="field"><label>${t("Approval")}</label>
        <label class="ih-inline"><input type="checkbox" id="w-auto" checked> ${t("Known spare parts go straight to the queue; new things wait for my approval")}</label></div></div>`;
    api("/api/inhouse/departments").then((ds) => { if (ds.length && !$("#w-depts", el).value) $("#w-depts", el).value = ds.map((d) => d.name).join("\n"); }).catch(() => {});
    return {
      canSkip: true,
      save: async () => {
        const have = new Set((await api("/api/inhouse/departments")).map((d) => d.name.toLowerCase()));
        for (const name of $("#w-depts", el).value.split("\n").map((s) => s.trim()).filter(Boolean)) {
          if (!have.has(name.toLowerCase())) await api("/api/inhouse/departments", { method: "POST", body: { name } });
          have.add(name.toLowerCase());
        }
        await api("/api/inhouse/settings", { method: "PUT", body: { approval: $("#w-auto", el).checked ? "parts" : "always" } });
      },
    };
  },
});

registerSetupStep({
  id: "inhouse-portal", order: 46,
  when: (draft) => draft.modules.inhouse,
  title: "A request page for your colleagues?",
  lead: "Colleagues can order parts on their own simple page, from their phone. Or keep PrintFarm for the print room only. You can change this any time under Settings.",
  render(el, draft) {
    if (draft.portal === undefined) draft.portal = portalOn();
    const drawIt = () => {
      el.innerHTML = `<div class="choices ih-choices2">${[
        [true, "inbox", "Yes, colleagues order themselves", "They get their own login and see only their requests and the spare parts. You approve and print."],
        [false, "printer", "No, only the print room", "No page for colleagues. You add requests yourself when someone calls or comes by."],
      ].map(([v, ic, a, b]) => `<button type="button" class="choice" data-pt="${v}" aria-pressed="${draft.portal === v}"><span class="check">${icon("check")}</span>
        <span class="choice-icon">${icon(ic)}</span><strong>${t(a)}</strong><p>${t(b)}</p></button>`).join("")}</div>
        ${draft.portal ? `<div class="card pad-lg" style="margin-top:1.4rem"><h2 style="margin-top:0">${t("Make it yours")}</h2>
          <p class="muted" style="margin:.3rem 0 1rem">${t("Add your logo and colour. The preview shows what colleagues see on their phone.")}</p><div id="w-brand"></div></div>` : ""}`;
      $$("[data-pt]", el).forEach((b) => b.onclick = () => { draft.portal = b.dataset.pt === "true"; drawIt(); });
      if (draft.portal) mountBrandEditor($("#w-brand", el), { fallbackName: draft.farm_name }).catch((e) => console.error(e));
    };
    drawIt();
    return {
      save: async () => {
        await api("/api/inhouse/settings", { method: "PUT", body: { portal: !!draft.portal } });
      },
    };
  },
});

registerTourStep({
  id: "inhouse", order: 38, module: "inhouse", target: '#nav a[href="#/inhouse"]', icon: "inbox",
  title: () => t("Requests from colleagues"),
  text: () => t("Colleagues send requests here: a part, a tool or a design for a problem. Approve with one tap and it goes in the print queue. They see the status and get a message when it's ready."),
});
registerTourStep({
  id: "inhouse-portal", order: 39, module: "inhouse", target: '#nav a[href="#/inhouse"]', icon: "qr", when: () => portalOn(),
  title: () => t("Two sides: theirs and yours"),
  text: () => t("Colleagues use their own simple request page with their own login. They never see the printers or settings. Under <b>Requests → Request page</b> you print a poster with a QR code to hang up."),
});
