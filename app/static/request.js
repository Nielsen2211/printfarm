// The request page for colleagues (/request): log in, ask for a part, a design or a print of their own file,
// follow the status and pick it up. Only /api/inhouse/portal/... is used: colleagues never reach the print room.
import "./inhouse-common.js";
import "./pw-peek.js";
import "./lang/da/mail.js";
import { $, $$, act, api, esc, icon, toast, confirmModal, emptyState } from "./ui.js";
import { LANGUAGES, LOCALE, lang, setLang, t } from "./i18n.js";
import { closeModal, openModal } from "./modal.js";
import { DEFAULT_WELCOME, applyBrand, brandMark } from "./request-brand.js";
import { pushState, pushHelp, subscribePush, currentEndpoint } from "./push.js";
import {
  DESIGN, OPEN, PRIORITY, STATUS, buyList, extrasLabel, fmtDay, fmtEta, fmtSize, kindTag, nextStep, priorityTag,
  statusBadge, timeline, today,
} from "./inhouse-common.js";

const P = "/api/inhouse/portal";
const S = { info: null, me: null, parts: null, view: "", timer: null };
const main = $("#main");
document.documentElement.lang = lang;

// ---------------------------------------------------------------- boot and routing
async function boot() {
  try { S.info = await api(`${P}/info`); } catch (e) { return fatal(e.message); }
  S.me = S.info.me;
  if (!S.info.enabled) return fatal(t("Requests are switched off. Ask the print room to turn them on."));
  S.brand = S.info.brand || { name: S.info.name };
  document.title = `${t("Requests")} · ${S.brand.name || "PrintFarm"}`;
  applyBrand(S.brand);
  window.addEventListener("hashchange", route);
  window.addEventListener("pf:login-required", () => { S.me = null; route(); });
  route();
  S.timer = setInterval(() => {
    if (document.hidden || !S.me || !$("#modal").hidden) return;
    const a = document.activeElement;
    if (a && ["INPUT", "TEXTAREA", "SELECT"].includes(a.tagName)) return;
    if (["", "r", "approve"].includes(S.view)) route(true);
  }, 20000);
}

function fatal(msg) {
  main.innerHTML = `<div class="login-wrap"><div class="card pad-lg login"><div class="login-logo">${icon("inbox")}</div>
    <h1>${esc(S.brand?.name || t("Requests"))}</h1><p class="muted login-lead">${esc(msg)}</p></div></div>`;
}

function route(quiet = false) {
  const h = decodeURIComponent(location.hash.replace(/^#\/?/, ""));
  const [view, arg, extra] = h.split("/");
  S.view = view;
  if (view === "invite" && arg) return invite(arg);
  if (!S.me) {
    if (view === "signup" && S.info.signup) return signup();
    return login();
  }
  chrome(view);
  if (!quiet) { main.innerHTML = `<div class="empty"><span class="spinner"></span></div>`; window.scrollTo(0, 0); }
  const go = {
    "": () => home(), new: () => newRequest(arg || "print", extra), parts: () => parts(), r: () => detail(+arg),
    approve: () => approveList(), me: () => mePage(), scan: () => scan(arg),
  }[view] || (() => home());
  Promise.resolve(go()).catch((e) => { main.innerHTML = `<div class="panel">${emptyState({ art: "alert", title: e.message, actions: `<a class="btn" href="#/">${t("Back")}</a>` })}</div>`; });
}

function chrome(view) {
  const top = $("#rq-top"), tabs = $("#rq-tabs");
  top.hidden = tabs.hidden = false;
  top.innerHTML = `<a class="rq-brand" href="#/">${brandMark(S.brand)}<span>${esc(S.brand.name || t("Requests"))}</span></a>
    <span class="spacer"></span><a class="rq-me" href="#/me">${icon("users")}<span>${esc(S.me.name)}</span></a>`;
  const items = [["", "My requests", "inbox"], ["new", "New", "plus"], ["parts", "Spare parts", "box"]];
  if (S.me.role === "approver") items.push(["approve", "Approve", "check"]);
  items.push(["me", "Me", "settings"]);
  tabs.innerHTML = items.map(([v, l, ic]) => `<a href="#/${v}" class="${(view || "") === v || (v === "" && view === "r") ? "on" : ""} ${v === "new" ? "rq-new" : ""}">${icon(ic)}<span>${t(l)}</span></a>`).join("");
}

// ---------------------------------------------------------------- login, invite, sign-up
function authShell(title, lead, body) {
  $("#rq-top").hidden = $("#rq-tabs").hidden = true;
  main.innerHTML = `<div class="login-wrap"><div class="card pad-lg login rq-login">
    ${brandMark(S.brand, "login-logo")}<h1>${esc(title)}</h1><p class="muted login-lead">${lead}</p>${body}
    <div class="rq-lang">${Object.entries(LANGUAGES).map(([c, n]) => `<button type="button" class="btn ghost sm" data-lang="${c}" ${c === lang ? "aria-pressed=\"true\"" : ""}>${n}</button>`).join("")}</div></div></div>`;
  $$("[data-lang]", main).forEach((b) => b.onclick = () => setLang(b.dataset.lang));
}

function login() {
  authShell(S.brand.name || t("Requests"), esc(S.brand.welcome) || t(DEFAULT_WELCOME), `
    <form class="form" id="rq-login" novalidate>
      <div class="field"><label for="rq-l">${t("Login")}</label><input id="rq-l" autocomplete="username" autocapitalize="off" required placeholder="${esc(t("E-mail or initials"))}"></div>
      <div class="field"><label for="rq-p">${t("Password")}</label><input id="rq-p" type="password" autocomplete="current-password" required></div>
      <div class="login-err" id="rq-err"></div>
      <button class="btn primary lg login-btn" type="submit">${t("Log in")}</button></form>
    ${S.info.signup ? `<p class="login-help">${t("First time here?")} <a href="#/signup">${t("Create an account")}</a></p>` : ""}
    <p class="login-help">${S.info.signup ? t("Forgot your password? Ask the print room for a link.") : t("Forgot your password or no account? Ask the print room for a link.")}
      ${S.info.print_room ? `<br><a href="/#/inhouse">${t("You're logged in to the print room. Open it here.")}</a>` : ""}</p>`);
  $("#rq-login").onsubmit = async (e) => {
    e.preventDefault();
    try {
      S.me = await api(`${P}/login`, { method: "POST", body: { login: $("#rq-l").value, password: $("#rq-p").value } });
      route();
    } catch (err) { $("#rq-err").textContent = err.message; }
  };
}

async function invite(token) {
  let who;
  try { who = await api(`${P}/invite/${encodeURIComponent(token)}`); } catch (e) { return authShell(t("Link expired"), esc(e.message), `<a class="btn" href="#/">${t("Log in")}</a>`); }
  authShell(t("Welcome, {name}", { name: who.name }), t("Choose a password. You log in with <b>{login}</b>.", { login: esc(who.login) }), `
    <form class="form" id="rq-inv"><div class="field"><label for="rq-np">${t("New password")}</label>
      <input id="rq-np" type="password" autocomplete="new-password" minlength="6" required><div class="hint">${t("At least 6 characters.")}</div></div>
      <div class="login-err" id="rq-err"></div><button class="btn primary lg login-btn" type="submit">${t("Start")}</button></form>`);
  $("#rq-inv").onsubmit = async (e) => {
    e.preventDefault();
    try {
      S.me = await api(`${P}/invite`, { method: "POST", body: { token, password: $("#rq-np").value } });
      location.hash = "#/";
      toast(t("You're in! Send your first request."), "ok");
    } catch (err) { $("#rq-err").textContent = err.message; }
  };
}

function signup() {
  const code = S.info.signup_mode === "code";
  authShell(t("Create an account"), code ? t("You need the sign-up code from the print room (it's on the poster).")
    : t("Use your work e-mail. The print room approves new accounts before you can order."), `
    <form class="form" id="rq-su">
      ${code ? `<div class="field"><label for="su-code">${t("Sign-up code")}</label><input id="su-code" required autocomplete="off"></div>` : ""}
      <div class="field"><label for="su-name">${t("Your name")}</label><input id="su-name" required autocomplete="name"></div>
      <div class="field"><label for="su-login">${t("Work e-mail")}</label><input id="su-login" type="email" required autocapitalize="off" autocomplete="email" placeholder="ole@firma.dk">
        <div class="hint">${t("You log in with it.")}</div></div>
      ${S.info.departments.length ? `<div class="field"><label for="su-dept">${t("Department")}</label><select id="su-dept"><option value="">${t("Choose …")}</option>${S.info.departments.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("")}</select></div>` : ""}
      <div class="field"><label for="su-pw">${t("Password")}</label><input id="su-pw" type="password" minlength="6" required autocomplete="new-password"><div class="hint">${t("At least 6 characters.")}</div></div>
      ${code ? "" : `<div class="field"><label for="su-note">${t("Anything the print room should know?")} <span class="faint">(${t("optional")})</span></label>
        <input id="su-note" maxlength="500" placeholder="${esc(t("E.g. I'm new in Maintenance"))}"></div>`}
      <div class="login-err" id="rq-err"></div><button class="btn primary lg login-btn" type="submit">${code ? t("Create account") : t("Ask for an account")}</button></form>
    <p class="login-help"><a href="#/">${t("I already have an account")}</a></p>`);
  $("#rq-su").onsubmit = async (e) => {
    e.preventDefault();
    const btn = $("#rq-su button[type=submit]");
    btn.disabled = true;
    try {
      const r = await api(`${P}/signup`, { method: "POST", body: { code: $("#su-code")?.value || "", name: $("#su-name").value, login: $("#su-login").value,
        password: $("#su-pw").value, department_id: +($("#su-dept")?.value || 0) || null, note: $("#su-note")?.value || "" } });
      if (r.pending) return waiting(r);
      S.me = r;
      location.hash = "#/";
      toast(t("You're in! Send your first request."), "ok");
    } catch (err) { $("#rq-err").textContent = err.message; btn.disabled = false; }
  };
}

function waiting(r) {
  authShell(t("Thanks, {name}", { name: r.name.split(" ")[0] }),
    t("Your account is waiting for the print room to approve it. Then you can log in with <b>{login}</b>.", { login: esc(r.email) }),
    `<p class="muted">${t("You'll usually hear back within a working day. If it's urgent, call or drop by the print room.")}</p>
     <a class="btn lg login-btn" href="#/">${t("Back to log in")}</a>`);
}

// ---------------------------------------------------------------- home: start a request + my requests
const KINDS = [
  ["part", "box", "Order a spare part", "Made before. Quickest."],
  ["print", "printer", "Print something new", "Describe it, add a photo."],
  ["file", "upload", "Print my file or link", "Your own 3D file or a link."],
  ["design", "ruler", "Design request", "A problem but no part? We design it."],
];

async function home() {
  const list = await api(`${P}/requests?status=all`);
  const open = list.filter((r) => OPEN.includes(r.status));
  const ready = open.filter((r) => r.status === "ready");
  const action = open.filter((r) => ["question", "prototype"].includes(r.status));
  const earlier = list.filter((r) => !OPEN.includes(r.status)).slice(0, 15);
  main.innerHTML = `<div class="rq-hello"><h1>${t("Hi {name}", { name: esc(S.me.name.split(" ")[0]) })}</h1>
      <p class="muted">${open.length ? (open.length === 1 ? t("You have 1 open request.") : t("You have {n} open requests.", { n: open.length })) : t("What do you need?")}</p></div>
    ${ready.length ? `<div class="alert ok rq-ready">${icon("box")}<div><strong>${ready.length === 1 ? t("1 part is ready for pickup") : t("{n} parts are ready for pickup", { n: ready.length })}</strong>
      <span>${esc(S.info.pickup || t("Pick it up at the print room."))}</span></div></div>` : ""}
    ${action.length ? `<div class="alert warn">${icon("chat")}<div><strong>${t("The print room needs you")}</strong><span>${action.map((r) => `<a href="#/r/${r.id}">${esc(r.ref)} ${esc(r.title)}</a>`).join(" · ")}</span></div></div>` : ""}
    <div class="rq-kinds">${KINDS.map(([k, ic, title, text]) => `<a class="card hover rq-kind" href="#/${k === "part" ? "parts" : "new/" + k}">
      <span class="rq-kind-ic">${icon(ic)}</span><span><strong>${t(title)}</strong><span class="muted">${t(text)}</span></span></a>`).join("")}</div>
    <h2 class="rq-h2">${t("My requests")}</h2>
    ${open.length ? `<div class="rq-list">${open.map(rqCard).join("")}</div>` : `<p class="muted">${t("No open requests. Pick one of the choices above to start.")}</p>`}
    ${earlier.length ? `<details class="rq-earlier"><summary>${t("Earlier ({n})", { n: earlier.length })}</summary><div class="rq-list">${earlier.map(rqCard).join("")}</div></details>` : ""}`;
  $$("[data-got]", main).forEach((b) => b.onclick = (e) => { e.preventDefault(); collected(+b.dataset.got); });
}

/** The steps of a request, for the little progress line. */
function steps(r) {
  const base = r.kind === "design" ? ["new", "visit", "designing", "prototype", "queued", "printing", "ready", "collected"] : ["new", "queued", "printing", "ready", "collected"];
  const s = r.status === "question" ? "new" : r.status === "approved" ? "queued" : r.status === "printed" ? "printing" : r.status;
  const i = base.indexOf(s);
  return { base, i };
}
function progress(r) {
  if (["rejected", "cancelled"].includes(r.status)) return "";
  const { base, i } = steps(r);
  return `<ol class="rq-steps" aria-hidden="true">${base.map((x, n) => `<li class="${n < i ? "done" : n === i ? "on" : ""}"></li>`).join("")}</ol>`;
}

function rqCard(r) {
  return `<a class="card hover rq-card st-${STATUS[r.status][0]}" href="#/r/${r.id}">
    <div class="ih-card-top">${statusBadge(r.status, true)}${priorityTag(r.priority)}${kindTag(r, S.info)}<span class="spacer"></span><span class="faint">${esc(r.ref)}</span></div>
    <strong class="ih-title">${esc(r.title)}</strong>
    <div class="ih-next">${esc(nextStep(r, true))}</div>
    ${progress(r)}
    ${r.status === "ready" ? `<button class="btn success sm rq-got" data-got="${r.id}">${icon("check")}${t("Picked up")}</button>` : ""}</a>`;
}

async function collected(id) {
  if (await act(() => api(`${P}/requests/${id}/decide`, { method: "POST", body: { action: "collected" } }), t("Thanks! Marked as picked up."))) route(true);
}

// ---------------------------------------------------------------- new request
const field = (id, label, input, hint = "") => `<div class="field"><label for="${id}">${label}</label>${input}${hint ? `<div class="hint">${hint}</div>` : ""}</div>`;
const optional = () => ` <span class="faint">(${t("optional")})</span>`;

function priorityPicker(sel = "normal") {
  return `<div class="rq-prio" role="radiogroup">${["low", "normal", "high", "urgent"].map((k) => `<label class="rq-prio-opt ih-prio-${k}">
    <input type="radio" name="prio" value="${k}" ${k === sel ? "checked" : ""}><b>${t(PRIORITY[k][1])}</b></label>`).join("")}</div>
    <div class="hint" id="f-prio-hint">${t(PRIORITY[sel][2])}</div>`;
}

function newRequest(kind, partId) {
  const k = ["print", "file", "design"].includes(kind) ? kind : "print";
  const head = { print: ["printer", "Print something new", "A photo or a quick sketch helps a lot."],
    file: ["upload", "Print my file or link", "STL, 3MF, STEP or a link. We slice and print it."],
    design: ["ruler", "Design request", "Describe the problem. We come and look, and design a solution."] }[k];
  const depts = S.info.departments;
  const extras = S.info.personal_allowed && k !== "design";
  main.innerHTML = `<a class="btn ghost sm" href="#/">${icon("back")}${t("Back")}</a>
    <div class="rq-form-head"><span class="rq-kind-ic">${icon(head[0])}</span><div><h1>${t(head[1])}</h1><p class="muted">${t(head[2])}</p></div></div>
    <form class="form card pad-lg rq-form" id="rq-nf" novalidate>
      ${field("f-title", k === "design" ? t("What's the problem, in a few words?") : t("What do you need?"),
        `<input id="f-title" maxlength="200" required placeholder="${esc(k === "design" ? t("E.g. the scanner falls off the forklift") : k === "file" ? t("E.g. cable clips for my desk") : t("E.g. guide rail for packing line 2"))}">`)}
      ${k === "file" ? field("f-link", t("Link to the model") + optional(), `<input id="f-link" type="url" maxlength="500" inputmode="url" placeholder="https://makerworld.com/…">`, t("Or add the file below.")) : ""}
      ${field("f-desc", k === "design" ? t("Describe the problem") : t("Details") + optional(),
        `<textarea id="f-desc" rows="${k === "design" ? 5 : 3}" maxlength="4000" ${k === "design" ? "required" : ""} placeholder="${esc(k === "design" ? t("What happens, how often, what have you tried? Measurements if you have them.") : t("Size, material, how strong it must be, where it's used …"))}"></textarea>`)}
      ${k === "design" ? field("f-loc", t("Where is it?"), `<input id="f-loc" maxlength="120" placeholder="${esc(t("E.g. Warehouse, gate 3"))}">`) : ""}
      <div class="field"><label>${k === "file" ? t("Your 3D file") : t("Photos, drawings or files")}${k === "file" ? "" : optional()}</label>
        <label class="drop rq-drop" id="f-drop">${icon("upload")}<span>${k === "file" ? t("Tap to add STL, 3MF or STEP") : t("Tap to take a photo or add files")}</span>
          <input type="file" id="f-files" multiple hidden accept="${k === "file" ? ".stl,.3mf,.step,.stp,.obj,.gcode,.bgcode,.zip" : "image/*,.pdf,.stl,.3mf,.step,.stp,.obj,.dxf,.svg,.zip"}"></label>
        <ul class="rq-files" id="f-list"></ul></div>
      ${field("f-qty", t("How many?"), `<input id="f-qty" type="number" min="1" max="10000" value="1" inputmode="numeric" class="rq-qty">`)}
      <div id="f-work"><div class="field"><label>${t("How urgent is it?")}</label>${priorityPicker()}</div></div>
      <details class="rq-more"><summary>${t("More details")} <span class="faint">(${t("optional")})</span></summary><div class="form">
        <div class="two">${field("f-need", t("Needed by"), `<input id="f-need" type="date" min="${today()}">`)}
          ${k !== "design" ? field("f-colour", t("Colour or material"), `<input id="f-colour" maxlength="60" placeholder="${esc(t("E.g. black PETG"))}">`) : "<div></div>"}</div>
        <div id="f-work2">
        ${depts.length ? field("f-dept", t("Department"), `<select id="f-dept">${depts.map((d) => `<option value="${d.id}" ${d.id === S.me.department_id ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select>`) : ""}
        ${S.info.ask_cost_code ? `<div class="two">${field("f-cc", t("Cost code"), `<input id="f-cc" maxlength="60">`)}${field("f-proj", t("Project"), `<input id="f-proj" maxlength="80">`)}</div>` : ""}
        </div>
        ${extras ? `<label class="rq-extra"><input type="checkbox" id="f-extra"><span><b>${esc(extrasLabel(S.info))}</b><small>${t("Not for work. Printed when there's time, at most {n} pcs.", { n: S.info.personal_max_qty })}</small></span></label>` : ""}
      </div></details>
      <div class="login-err" id="rq-err"></div>
      <button class="btn primary lg rq-send" type="submit">${icon("upload")}${t("Send request")}</button>
    </form>`;
  const files = [];
  const drawFiles = () => { $("#f-list").innerHTML = files.map((f, i) => `<li>${icon("upload")}<span class="grow">${esc(f.name)} <span class="faint">${fmtSize(f.size)}</span></span><button type="button" class="btn ghost sm icon-only" data-rm="${i}" aria-label="${t("Remove")}">${icon("x")}</button></li>`).join("");
    $$("[data-rm]").forEach((b) => b.onclick = () => { files.splice(+b.dataset.rm, 1); drawFiles(); }); };
  $("#f-files").onchange = (e) => { files.push(...e.target.files); e.target.value = ""; drawFiles(); };
  const drop = $("#f-drop");
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); files.push(...e.dataTransfer.files); drawFiles(); };
  if ($("#f-extra")) $("#f-extra").onchange = (e) => { $("#f-work").hidden = $("#f-work2").hidden = e.target.checked; };
  $$("input[name=prio]").forEach((x) => x.onchange = () => { $("#f-prio-hint").textContent = t(PRIORITY[x.value][2]); });
  // A colleague without a department picks one right away; everyone else finds it under "More details".
  if (depts.length && !S.me.department_id) $(".rq-more").open = true;
  $("#rq-nf").onsubmit = async (e) => {
    e.preventDefault();
    const v = (id) => $(`#${id}`)?.value.trim() || "";
    const extra = !!$("#f-extra")?.checked;
    const body = { kind: k, title: v("f-title"), description: v("f-desc"), qty: +v("f-qty") || 1, needed_by: v("f-need") || null,
      priority: extra ? "low" : ($("input[name=prio]:checked")?.value || "normal"), department_id: +v("f-dept") || null,
      cost_code: extra ? "" : v("f-cc"), project: extra ? "" : v("f-proj"), location: v("f-loc"), link: v("f-link"), colour: v("f-colour"), personal: extra };
    const fd = new FormData();
    fd.append("data", JSON.stringify(body));
    files.forEach((f) => fd.append("files", f));
    const btn = $(".rq-send");
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner"></span>${t("Sending …")}`;
    try {
      const r = await api(`${P}/requests`, { method: "POST", body: fd });
      toast(r.status === "queued" ? t("Sent! It went straight to the print queue.") : t("Sent! The print room will look at it."), "ok");
      location.hash = `#/r/${r.id}`;
    } catch (err) {
      $("#rq-err").textContent = err.message;
      btn.disabled = false;
      btn.innerHTML = `${icon("upload")}${t("Send request")}`;
    }
  };
  void partId;
}

// ---------------------------------------------------------------- spare parts
async function parts(q = "") {
  const list = await api(`${P}/parts${q ? `?q=${encodeURIComponent(q)}` : ""}`);
  const straight = (p, qty = p.default_qty) => S.info.approval !== "always" && p.file && qty <= S.info.auto_max_qty;
  main.innerHTML = `<div class="rq-hello"><h1>${t("Spare parts")}</h1><p class="muted">${t("Parts the print room has made before. Tap one to order it.")}</p></div>
    <label class="ih-search rq-search">${icon("search")}<input id="p-q" type="search" value="${esc(q)}" placeholder="${esc(t("Search parts or machines …"))}"></label>
    ${list.length ? `<div class="rq-parts">${list.map((p) => `<button class="card hover rq-part" data-part="${p.id}">
      ${p.file?.has_thumb ? `<img src="${P}/thumb/${p.file.id}" alt="" loading="lazy">` : `<span class="rq-part-empty">${icon("box")}</span>`}
      <span class="rq-part-txt"><strong>${esc(p.name)}</strong><span class="muted">${esc([p.location, p.department].filter(Boolean).join(" · "))}</span>
      ${straight(p) ? `<span class="rq-fast">${icon("sparkles")}${t("Straight to the printer")}</span>` : ""}</span></button>`).join("")}</div>`
      : `<div class="panel">${emptyState({ art: "box", title: q ? t("No parts match") : t("No spare parts yet"),
        text: t("Ask for something new instead, and the print room can save it as a spare part for next time."),
        actions: `<a class="btn primary" href="#/new/print">${icon("plus")}${t("Print something new")}</a>` })}</div>`}`;
  const inp = $("#p-q");
  inp.oninput = () => { clearTimeout(inp._t); inp._t = setTimeout(async () => { await parts(inp.value); const n = $("#p-q"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }, 300); };
  $$("[data-part]", main).forEach((b) => b.onclick = () => orderPart(list.find((p) => p.id === +b.dataset.part), straight));
}

function orderPart(p, straight) {
  const box = openModal(`<h2>${icon("box")} ${esc(p.name)}</h2>
    ${p.description ? `<p class="muted">${esc(p.description)}</p>` : ""}
    <form class="form" id="op">
      <div class="two">${field("op-qty", t("How many?"), `<input id="op-qty" type="number" min="1" max="10000" value="${p.default_qty}" inputmode="numeric">`)}
        ${field("op-need", t("Needed by") + optional(), `<input id="op-need" type="date" min="${today()}">`)}</div>
      <div class="field"><label>${t("How urgent is it?")}</label>${priorityPicker()}</div>
      ${field("op-note", t("Note") + optional(), `<input id="op-note" maxlength="500">`)}
      <p class="hint" id="op-hint"></p>
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn primary" type="submit">${icon("check")}${t("Place order")}</button></div></form>`);
  const hint = () => { $("#op-hint", box).innerHTML = straight(p, +$("#op-qty", box).value || 1) ? `${icon("sparkles")} ${t("Goes straight to the print queue, no waiting for approval.")}` : t("The print room approves it first."); };
  hint();
  $("#op-qty", box).oninput = hint;
  $("[data-x]", box).onclick = closeModal;
  $("#op", box).onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData();
    fd.append("data", JSON.stringify({ part_id: p.id, title: "", qty: +$("#op-qty", box).value || 1, needed_by: $("#op-need", box).value || null,
      priority: $("input[name=prio]:checked", box)?.value || "normal", description: $("#op-note", box).value.trim(), department_id: S.me.department_id }));
    const r = await act(() => api(`${P}/requests`, { method: "POST", body: fd }));
    if (r?.id) { closeModal(); toast(r.status === "queued" ? t("Ordered! It went straight to the print queue.") : t("Ordered! The print room will look at it."), "ok"); location.hash = `#/r/${r.id}`; }
  };
}

// ---------------------------------------------------------------- one request
async function detail(id) {
  const r = await api(`${P}/requests/${id}`);
  const s = r.status;
  const canCancel = r.mine && ["new", "question", ...DESIGN, "approved"].includes(s);
  const imgs = r.attachments.filter((a) => a.image), other = r.attachments.filter((a) => !a.image);
  main.innerHTML = `<a class="btn ghost sm" href="#/${r.mine ? "" : "approve"}">${icon("back")}${t("Back")}</a>
    <div class="rq-detail-head"><div class="ih-card-top">${statusBadge(s, true)}${priorityTag(r.priority)}${kindTag(r, S.info)}<span class="spacer"></span><span class="faint">${esc(r.ref)}</span></div>
      <h1>${esc(r.title)}</h1>${progress(r)}
      <p class="rq-nextbig">${esc(nextStep(r, true))}</p>
      ${s === "ready" && S.info.pickup ? `<p class="muted">${icon("pin")} ${esc(S.info.pickup)}</p>` : ""}
      ${r.eta && ["queued", "printing"].includes(s) ? `<p class="rq-eta">${icon("clock")} ${t("Expected ready {when}", { when: fmtEta(r.eta) })}</p>` : ""}</div>
    <div class="rq-actions">
      ${s === "ready" && r.mine ? `<button class="btn success lg" data-do="collected">${icon("check")}${t("I've picked it up")}</button>` : ""}
      ${s === "prototype" && r.mine ? `<button class="btn success lg" data-do="fits">${icon("check")}${t("It fits!")}</button><button class="btn lg" data-do="changes">${icon("edit")}${t("Needs changes")}</button>` : ""}
      ${r.can_decide ? `<button class="btn success" data-do="approve">${icon("check")}${t("Approve")}</button><button class="btn" data-do="ask">${icon("chat")}${t("Ask a question")}</button><button class="btn danger-ghost" data-do="reject">${icon("x")}${t("Decline")}</button>` : ""}
    </div>
    <section class="card pad-lg"><dl class="kv rq-kv">
      ${r.mine ? "" : `<dt>${t("Requested by")}</dt><dd>${esc(r.requester)}</dd>`}
      <dt>${t("Quantity")}</dt><dd>${r.done_qty && OPEN.includes(s) ? `${r.done_qty} / ` : ""}${r.qty}</dd>
      ${r.needed_by ? `<dt>${t("Needed by")}</dt><dd class="${r.late ? "ih-late" : ""}">${fmtDay(r.needed_by)}</dd>` : ""}
      ${r.department ? `<dt>${t("Department")}</dt><dd>${esc(r.department)}</dd>` : ""}
      ${r.cost_code ? `<dt>${t("Cost code")}</dt><dd>${esc(r.cost_code)}</dd>` : ""}
      ${r.project ? `<dt>${t("Project")}</dt><dd>${esc(r.project)}</dd>` : ""}
      ${r.location ? `<dt>${t("Location")}</dt><dd>${esc(r.location)}</dd>` : ""}
      ${r.colour ? `<dt>${t("Colour")}</dt><dd>${esc(r.colour)}</dd>` : ""}
      ${r.link ? `<dt>${t("Model link")}</dt><dd><a href="${esc(r.link)}" target="_blank" rel="noopener noreferrer">${t("Open")}</a></dd>` : ""}
    </dl>${r.description ? `<p class="ih-desc">${esc(r.description)}</p>` : ""}
    ${imgs.length ? `<div class="rq-imgs">${imgs.map((a) => `<a href="${P}/files/${a.id}?inline=1" target="_blank" rel="noopener"><img src="${P}/files/${a.id}?inline=1" alt="${esc(a.filename)}" loading="lazy"></a>`).join("")}</div>` : ""}
    ${other.length ? `<ul class="rq-files">${other.map((a) => `<li>${icon("upload")}<a class="grow" href="${P}/files/${a.id}">${esc(a.filename)}</a><span class="faint">${fmtSize(a.size)}</span></li>`).join("")}</ul>` : ""}
    ${r.mine && ["new", "question", ...DESIGN, "approved"].includes(s) ? `<label class="btn sm" style="margin-top:.8rem">${icon("upload")}${t("Add photos or files")}<input type="file" multiple hidden id="d-add"></label>` : ""}</section>
    ${r.buy?.length ? `<section class="card pad-lg"><h2>${icon("cart")} ${t("What we buy for it")}</h2>${buyList(r)}</section>` : ""}
    <section class="card pad-lg"><h2>${t("Activity")}</h2>${timeline(r, true)}
      <form class="ih-reply" id="d-msg"><textarea id="d-text" rows="2" maxlength="4000" placeholder="${esc(s === "question" ? t("Write your answer …") : t("Write to the print room …"))}"></textarea>
        <div class="btn-row end"><button class="btn primary sm" type="submit">${icon("chat")}${t("Send")}</button></div></form></section>
    <div class="btn-row rq-bottom">
      ${r.mine && !OPEN.slice(0, 6).includes(s) ? `<button class="btn" data-do="again">${icon("copy")}${t("Order this again")}</button>` : ""}
      ${canCancel ? `<button class="btn danger-ghost" data-do="cancel">${icon("x")}${t("Cancel request")}</button>` : ""}</div>`;
  const decide = (body, msg) => act(() => api(`${P}/requests/${id}/decide`, { method: "POST", body }), msg);
  const ask = (title, label, action, { required = true, danger = false } = {}) => {
    const box = openModal(`<h2>${esc(title)}</h2><form class="form" id="dq">${field("dq-t", label, `<textarea id="dq-t" rows="3" maxlength="4000" ${required ? "required" : ""}></textarea>`)}
      <div class="btn-row end"><button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn ${danger ? "danger" : "primary"}" type="submit">${t("Send")}</button></div></form>`);
    $("[data-x]", box).onclick = closeModal;
    $("#dq", box).onsubmit = async (e) => { e.preventDefault(); if (await decide({ action, text: $("#dq-t", box).value.trim() }, t("Sent"))) { closeModal(); route(true); } };
  };
  $$("[data-do]", main).forEach((b) => b.onclick = async () => {
    const a = b.dataset.do;
    if (a === "collected") return collected(id);
    if (a === "fits") { if (await decide({ action: "fits" }, t("Great! The print room makes the rest."))) route(true); return; }
    if (a === "changes") return ask(t("What should be different?"), t("Tell us what to change"), "changes");
    if (a === "approve") { if (await decide({ action: "approve" }, t("Approved"))) route(true); return; }
    if (a === "ask") return ask(t("Ask a question"), t("Your question"), "ask");
    if (a === "reject") return ask(t("Decline the request"), t("Why? They see this."), "reject", { danger: true });
    if (a === "cancel") {
      if (await confirmModal(t("Cancel the request?"), t("The print room is told. You can always send a new one."), t("Cancel request"), true) && await decide({ action: "cancel" }, t("Cancelled"))) route(true);
      return;
    }
    if (a === "again") {
      const n = await act(() => api(`${P}/requests/${id}/again`, { method: "POST" }), t("Ordered again"));
      if (n?.id) location.hash = `#/r/${n.id}`;
    }
  });
  $("#d-msg").onsubmit = async (e) => {
    e.preventDefault();
    const text = $("#d-text").value.trim();
    if (text && await act(() => api(`${P}/requests/${id}/messages`, { method: "POST", body: { text } }), t("Sent"))) route(true);
  };
  if ($("#d-add")) $("#d-add").onchange = async (e) => {
    const fd = new FormData();
    [...e.target.files].forEach((f) => fd.append("files", f));
    if (await act(() => api(`${P}/requests/${id}/files`, { method: "POST", body: fd }), t("Files added"))) route(true);
  };
}

// ---------------------------------------------------------------- approver
async function approveList() {
  const list = await api(`${P}/approve`);
  const wait = list.filter((r) => ["new", "question"].includes(r.status));
  const rest = list.filter((r) => !["new", "question"].includes(r.status));
  const u = S.me.department_usage;
  main.innerHTML = `<div class="rq-hello"><h1>${t("Approve")}</h1><p class="muted">${S.me.department ? t("Requests from {dept}.", { dept: esc(S.me.department) }) : t("Requests from every department.")}</p></div>
    ${u && u.budget_used != null ? `<section class="card pad-lg"><h2>${t("Budget this month")}</h2>
      <div class="bar ih-bar ${u.over_budget ? "over" : u.budget_used > .8 ? "warn" : ""}"><i style="width:${Math.min(100, u.budget_used * 100)}%"></i></div>
      <p class="muted">${t("{p} % used", { p: Math.round(u.budget_used * 100) })}${u.over_budget ? ` · ${t("Over budget: every request waits for approval.")}` : ""}</p></section>` : ""}
    <h2 class="rq-h2">${t("Waiting for a decision")}</h2>
    ${wait.length ? `<div class="rq-list">${wait.map(rqCard).join("")}</div>` : `<p class="muted">${t("Nothing waits for you.")}</p>`}
    ${rest.length ? `<h2 class="rq-h2">${t("In progress")}</h2><div class="rq-list">${rest.map(rqCard).join("")}</div>` : ""}`;
}

// ---------------------------------------------------------------- me
// Messages on the colleague's own phone (Web Push through /sw.js), turned on with one tap.
async function drawPush(put) {
  const box = $("#m-push-body");
  if (!box) return;
  const st = pushState();
  const here = await currentEndpoint().catch(() => null);
  if (!$("#m-push-body")) return;
  const on = !!S.me.push_endpoint && here === S.me.push_endpoint;
  if (on) {
    box.innerHTML = `<p><span class="badge st-success">${t("On for this phone")}</span></p>
      <div class="btn-row"><button class="btn ghost" id="m-push-off">${t("Turn off")}</button></div>`;
    $("#m-push-off").onclick = async () => { await put({ push_off: true }, t("Messages turned off")); drawPush(put); };
    return;
  }
  box.innerHTML = (S.me.push_endpoint ? `<p class="hint">${t("Messages are on for another phone or browser. Turn them on here to move them to this one.")}</p>` : "")
    + (st === "ok" ? `<button class="btn primary" id="m-push-on">${icon("bell")}${t("Turn on messages")}</button>` : `<p class="hint">${pushHelp(st)}</p>`);
  const b = $("#m-push-on");
  if (b) b.onclick = async () => {
    b.disabled = true;
    const ok = await act(async () => { S.me = await api(`${P}/me`, { method: "PUT", body: { push: await subscribePush(S.me.push_key) } }); }, t("Messages are on"));
    b.disabled = false;
    if (ok !== undefined) drawPush(put);
  };
}

function mePage() {
  const depts = S.info.departments;
  main.innerHTML = `<div class="rq-hello"><h1>${esc(S.me.name)}</h1><p class="muted">${esc(S.me.login)}${S.me.department ? ` · ${esc(S.me.department)}` : ""}</p></div>
    <div id="m-mail"></div>
    <section class="card pad-lg form" id="m-push"><h2>${icon("bell")} ${t("Message on your phone")}</h2>
      <p class="muted">${t("When your part is ready or the print room asks something.")}</p>
      <div id="m-push-body"></div></section>
    <section class="card pad-lg form">
      ${depts.length ? field("m-dept", t("Department"), `<select id="m-dept"><option value="">${t("No department")}</option>${depts.map((d) => `<option value="${d.id}" ${d.id === S.me.department_id ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select>`) : ""}
      <div class="field"><label>${t("Language")}</label><div class="segmented">${Object.entries(LANGUAGES).map(([c, n]) => `<button type="button" data-lang="${c}" aria-pressed="${c === lang}">${n}</button>`).join("")}</div></div>
      <details class="rq-more"><summary>${t("Change password")}</summary>
        <form id="m-pw" class="form">${field("m-cur", t("Current password"), `<input id="m-cur" type="password" autocomplete="current-password" required>`)}
          ${field("m-new", t("New password"), `<input id="m-new" type="password" autocomplete="new-password" minlength="6" required>`)}
          <button class="btn" type="submit">${t("Change password")}</button></form></details></section>
    <p class="hint">${t("Tip: add this page to your phone's home screen, then it opens like an app.")}</p>
    <button class="btn danger-ghost" id="m-out">${icon("logout")}${t("Log out")}</button>`;
  const put = (body, msg) => act(async () => { S.me = await api(`${P}/me`, { method: "PUT", body }); }, msg);
  drawPush(put);
  if ($("#m-dept")) $("#m-dept").onchange = (e) => put({ department_id: +e.target.value || 0 }, t("Saved"));
  $("#m-pw").onsubmit = async (e) => { e.preventDefault(); if (await put({ current: $("#m-cur").value, new: $("#m-new").value }, t("Password changed"))) e.target.reset(); };
  $$("[data-lang]", main).forEach((b) => b.onclick = () => setLang(b.dataset.lang));
  $("#m-out").onclick = async () => { await api(`${P}/logout`, { method: "POST" }).catch(() => {}); S.me = null; location.hash = "#/"; route(); };
  mailCard($("#m-mail"));
}

// "E-mail me when my part is ready": only about your own requests, never about printers.
const MAIL_WHEN = { ready: "your part is ready for pickup", question: "the print room asks you something", rejected: "your request is declined", prototype: "a prototype is ready to try" };

async function mailCard(el, v = null) {
  v = v || await api(`${P}/mail`).catch(() => null);
  if (!v || !v.available || !el?.isConnected || (!v.address && !v.can_edit)) { if (el) el.innerHTML = ""; return; }
  el.innerHTML = `<section class="card pad-lg form"><h2>${icon("mail")} ${t("E-mail to you")}</h2>
    ${v.address ? `<label class="toggle-row" style="padding:0;border:0"><div><strong>${t("Email me about my requests")}</strong></div>
        <span class="switch"><input type="checkbox" id="mm-on" ${v.on ? "checked" : ""}><span></span></span></label>
      <p class="muted">${t("We send a mail to {addr} when:", { addr: `<b>${esc(v.address)}</b>` })}</p>
      <ul class="muted" style="margin:.2rem 0 .4rem 1.1rem;padding:0">${v.events.map((e) => `<li>${t(MAIL_WHEN[e] || e)}</li>`).join("")}</ul>
      <p class="hint">${t("No more than that: never about printers or other people's requests.")}</p>`
    : `<p class="muted">${t("Type your e-mail address to get a mail when your part is ready.")}</p>`}
    ${v.can_edit ? `${field("mm-addr", t("Your e-mail address"), `<input id="mm-addr" type="email" maxlength="200" value="${esc(v.address)}" autocomplete="email" autocapitalize="off">`)}
      <div class="btn-row"><button class="btn" id="mm-save">${t("Save")}</button></div>` : ""}</section>`;
  const put = async (body) => { const r = await act(() => api(`${P}/mail`, { method: "PUT", body }), t("Saved")); if (r) mailCard(el, r); };
  $("#mm-on", el)?.addEventListener("change", (e) => put({ on: e.target.checked }));
  $("#mm-save", el)?.addEventListener("click", () => put({ email: $("#mm-addr", el).value.trim(), on: true }));
}

// ---------------------------------------------------------------- a scanned QR label
async function scan(token) {
  const r = await api(`${P}/scan/${encodeURIComponent(token)}`);
  main.innerHTML = `<div class="rq-hello"><h1>${esc(r.title)}</h1><p class="muted">${esc([r.ref, r.department, r.material].filter(Boolean).join(" · "))}</p></div>
    <section class="card pad-lg">
      <dl class="kv rq-kv"><dt>${t("Made for")}</dt><dd>${esc(r.requester)}</dd>
        ${r.ready_at ? `<dt>${t("Made")}</dt><dd>${new Date(r.ready_at * 1000).toLocaleDateString(LOCALE)}</dd>` : ""}
        ${r.part ? `<dt>${t("Spare part")}</dt><dd>${esc(r.part.name)}</dd>` : ""}</dl>
      ${r.description ? `<p class="ih-desc">${esc(r.description)}</p>` : ""}
      <div class="btn-row" style="margin-top:1rem"><button class="btn primary lg" id="s-again">${icon("plus")}${t("Order this part again")}</button></div></section>`;
  $("#s-again").onclick = async () => {
    const n = await act(() => api(`${P}/scan/${encodeURIComponent(token)}/again`, { method: "POST" }), t("Ordered again"));
    if (n?.id) location.hash = `#/r/${n.id}`;
  };
}

boot();
