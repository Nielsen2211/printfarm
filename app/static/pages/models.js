// Find models: search Printables, MakerWorld, Thingiverse, Makeronline and Nexprint at once, look at the licence,
// then put the files in the library or straight in the queue. The sites are model sources on the server
// (app/findmodels/sources.py); this page only lists what the server says it has.
// Before a search the page shows what is popular on each site right now (GET /api/models/popular).
import "../lang/da/models.js";
import { registerPage, go } from "../router.js";
import { t } from "../i18n.js";
import { $, $$, api, esc, icon, pageHead, toast } from "../ui.js";
import { openModal, closeModal } from "../modal.js";
import { brandLogo, logoFile } from "../brand-mark.js";
import { canRun, isOwner } from "../role.js";

const KEY = "spoolmill.models";
const state = { q: "", only: [], res: null, sources: [], pop: null };
const EXAMPLES = ["Benchy", "Gridfinity", "Cable clip", "Phone stand", "Wall hook", "Planter"];
try { Object.assign(state, JSON.parse(sessionStorage.getItem(KEY) || "{}")); } catch { /* fresh start */ }
const remember = () => sessionStorage.setItem(KEY, JSON.stringify({ q: state.q, only: state.only, res: state.res }));
const site = (id) => state.sources.find((s) => s.id === id) || { name: id };
// The box icon sits under every picture; a picture the site won't hand out removes itself (inline, so an error that
// comes before any script could listen is caught too) and the icon shows instead of a broken image.
const img = (url, cls = "") => icon("box", "lg") + (url ? `<img class="${cls}" src="${esc(url)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">` : "");
const note = (cls, text) => `<div class="alert ${cls}">${icon(cls === "ok" ? "check" : cls === "info" ? "info" : "alert")}<span>${esc(text)}</span></div>`;

registerPage({
  id: "models", title: "Find models", icon: "search", order: 23, module: "queue",
  match: /^models$/,
  render(main) {
    main.innerHTML = pageHead(t("Find models"), t("Search the big model sites and print from here."),
      isOwner() ? `<button class="btn" id="fm-sites">${icon("settings")}${t("Sites")}</button>` : "") + `
      <form class="lib-bar" id="fm-form" role="search">
        <label class="lib-search">${icon("search")}<input id="fm-q" type="search" autocomplete="off" spellcheck="false"
          placeholder="${t("Benchy, cable clip, phone stand …")}" value="${esc(state.q)}" aria-label="${t("Search")}"></label>
        <button class="btn primary">${t("Search")}</button>
      </form>
      <div class="lib-chips fm-chips" id="fm-chips"></div>
      <div id="fm-notes"></div>
      <div id="fm-root"></div>`;
    if ($("#fm-sites")) $("#fm-sites").onclick = sitesDialog;
    $("#fm-form").onsubmit = (e) => { e.preventDefault(); search($("#fm-q").value); };
    // emptying the box (or its clear button) goes back to the popular models
    $("#fm-q").oninput = (e) => { if (!e.target.value.trim() && state.q) search(""); };
    loadSources().then(() => { drawChips(); draw(); });
    if (!state.q) setTimeout(() => $("#fm-q")?.focus(), 0);
  },
});

async function loadSources() {
  try { state.sources = (await api("/api/models/sources")).sources; } catch (e) { toast(e.message, "err"); }
}

function drawChips() {
  const el = $("#fm-chips");
  if (!el) return;
  const on = state.sources.filter((s) => s.on);
  el.innerHTML = on.length > 1 ? `<button class="chip" data-s="" aria-pressed="${!state.only.length}">${t("All sites")}</button>` +
    on.map((s) => `<button class="chip" data-s="${s.id}" aria-pressed="${state.only.includes(s.id)}">${esc(s.name)}</button>`).join("") : "";
  $$("[data-s]", el).forEach((b) => b.onclick = () => {
    const id = b.dataset.s;
    state.only = !id ? [] : state.only.includes(id) ? state.only.filter((x) => x !== id) : [...state.only, id];
    drawChips();
    if (state.q) search(state.q); else { state.pop = null; draw(); }
  });
}

let token = 0;
async function search(q) {
  state.q = q.trim();
  if (!state.q) { state.res = null; remember(); draw(); return; }
  const my = ++token;
  $("#fm-root").innerHTML = `<div class="empty"><span class="spinner"></span><p>${t("Searching {n} sites …", { n: state.only.length || state.sources.filter((s) => s.on).length })}</p></div>`;
  $("#fm-notes").innerHTML = "";
  try {
    const res = await api(`/api/models/search?q=${encodeURIComponent(state.q)}&sources=${state.only.join(",")}`);
    if (my !== token) return;
    state.res = res;
    remember();
  } catch (e) {
    if (my === token) $("#fm-root").innerHTML = note("warn", e.message);
    return;
  }
  draw();
}

function draw() {
  const root = $("#fm-root");
  if (!root) return;
  const res = state.res;
  if (!res || !res.query) { drawPopular(root); return; }
  siteNotes(res.sources.filter((s) => !s.ok));
  const more = res.more || [], all = [...res.results, ...more];
  const sug = res.suggest ? `<p class="fm-suggest">${t("Did you mean {q}?", { q: `<button class="linkbtn" id="fm-sug">${esc(res.suggest)}</button>` })}</p>` : "";
  if (!all.length) {
    root.innerHTML = sug + `<div class="empty"><div class="empty-art">${icon("search")}</div><h2>${t("Nothing found")}</h2><p>${t("Try other words, or English words.")}</p></div>`;
  } else if (!res.results.length) {
    root.innerHTML = sug + `<p class="hint">${t("No titles with these words. The sites also gave these:")}</p>` + grid(more, 0);
  } else {
    root.innerHTML = sug + `<p class="lib-count">${t("{n} models", { n: res.results.length })}</p>` + grid(res.results, 0) +
      (more.length ? `<details class="more fm-more"><summary>${t("{n} less close", { n: more.length })}</summary>${grid(more, res.results.length)}</details>` : "");
  }
  if ($("#fm-sug")) $("#fm-sug").onclick = () => { $("#fm-q").value = res.suggest; search(res.suggest); };
  cards(root, all);
}

const grid = (list, from) => `<div class="q-lib-grid fm-grid">${list.map((h, i) => `<div class="q-lib-card" role="button" tabindex="0" data-i="${from + i}">
    <div class="pic">${img(h.thumbnail)}</div>
    <div class="body"><strong title="${esc(h.name)}">${esc(h.name)}</strong>
      <div class="q-meta"><span class="pmodel">${brandLogo(site(h.source).name, "sm")}<span>${esc(site(h.source).name)}</span></span>${h.author ? `<span class="fm-by">${esc(h.author)}</span>` : ""}</div>
      <div class="q-tags">${licTag(h)}</div></div></div>`).join("")}</div>`;

function cards(root, list) {
  $$("[data-i]", root).forEach((c) => {
    const open = () => openModel(list[+c.dataset.i]);
    c.onclick = open;
    c.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } };
  });
}

const loginBtn = (s) => s.login && isOwner() ? `<button class="linkbtn" data-login="${s.id}">${site(s.id).login === "token" ? t("Add key") : t("Sign in")}</button>` : "";

// After a search: one line per site that gave nothing, with why. Before a search the popular list is only a
// starting point, so the sites without one share a single quiet line (the reason is in its tooltip).
function siteNotes(bad, quiet = false) {
  if (quiet) {
    $("#fm-notes").innerHTML = bad.length ? `<p class="fm-quiet">${t("Not shown")}: ${bad.map((s) =>
      `<span title="${esc(s.error)}">${esc(site(s.id).name)}${loginBtn(s) ? ` (${loginBtn(s)})` : ""}</span>`).join(", ")}</p>` : "";
  } else {
    $("#fm-notes").innerHTML = bad.length ? `<div class="fm-notes">${bad.map((s) =>
      `<span>${icon("alert")}<b>${esc(site(s.id).name)}:</b> ${esc(s.error)}${loginBtn(s) ? " " + loginBtn(s) : ""}</span>`).join("")}</div>` : "";
  }
  $$("[data-login]").forEach((b) => b.onclick = () => signIn(b.dataset.login));
}

// ---------------------------------------------------------------- before a search: popular right now
let popToken = 0;
async function drawPopular(root) {
  const key = state.only.join(",");
  if (!state.pop || state.pop.key !== key) {
    const my = ++popToken;
    $("#fm-notes").innerHTML = "";
    root.innerHTML = `<h2 class="fm-pop-h">${t("Popular right now")}</h2><div class="empty"><span class="spinner"></span></div>`;
    let res;
    try { res = await api(`/api/models/popular?sources=${encodeURIComponent(key)}`); }
    catch { res = { results: [], sources: [] }; }
    if (my !== popToken || state.res?.query || !root.isConnected) return;
    state.pop = { key, page: 1, ...res, more: moreSites(res) };
  }
  const pop = state.pop;
  siteNotes(pop.sources.filter((s) => !s.ok), true);
  const sites = state.sources.filter((s) => s.on).map((s) => s.name).join(", ");
  const tryThese = `<p class="fm-try">${t("Try")}: ${EXAMPLES.map((w) => `<button class="chip" data-try="${esc(w)}">${esc(t(w))}</button>`).join("")}</p>`;
  if (!pop.results.length) {
    // no site gave a list (offline, all signed out, or the sites changed): still give the page something to do
    root.innerHTML = `<div class="empty fm-pop-empty"><div class="empty-art">${icon("search")}</div>
      <h2>${t("Search the model sites")}</h2><p>${t("The sites gave no popular models right now. Search for something instead.")}</p>${tryThese}</div>`;
  } else {
    root.innerHTML = `<div class="fm-pop-head"><h2 class="fm-pop-h">${t("Popular right now")}</h2>${tryThese}</div>` +
      grid(pop.results, 0) +
      (pop.more.length ? `<div class="btn-row center lib-morebox"><button class="btn" id="fm-pop-more">${t("Show more")}</button></div>` : "") +
      `<p class="hint fm-lead">${t("Results come from {sites}. The licence is shown on every model.", { sites })}</p>`;
    cards(root, pop.results);
    if ($("#fm-pop-more")) $("#fm-pop-more").onclick = () => popMore(root);
  }
  // the sites are English, so a suggestion searches with the English word whatever the page language is
  $$("[data-try]", root).forEach((b) => b.onclick = () => { $("#fm-q").value = b.dataset.try; search(b.dataset.try); });
}

// The sites whose last page was full: only they are asked for the next one.
const moreSites = (res) => (res.sources || []).filter((s) => s.ok && s.more).map((s) => s.id);

// "Show more" under the popular models: the next page of each site that has more, added under the ones shown.
async function popMore(root) {
  const pop = state.pop, btn = $("#fm-pop-more");
  if (!pop || !btn || btn.disabled) return;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span>${t("Show more")}`;
  const my = popToken;
  let res;
  try { res = await api(`/api/models/popular?sources=${encodeURIComponent(pop.more.join(","))}&page=${pop.page + 1}`); }
  catch (e) {
    toast(e.message || t("Spoolmill cannot reach the sites. Check the internet connection."), "err");
    btn.disabled = false; btn.textContent = t("Show more");
    return;
  }
  if (my !== popToken || state.pop !== pop || state.res?.query || !root.isConnected) return;
  const seen = new Set(pop.results.map((h) => h.source + "/" + h.id));
  pop.results = pop.results.concat(res.results.filter((h) => !seen.has(h.source + "/" + h.id)));
  pop.page += 1;
  pop.more = moreSites(res);
  const y = window.scrollY;
  drawPopular(root);
  window.scrollTo(0, y);
}

function licTag(h) {
  if (!h.license) return `<span class="tag">${t("Licence unknown")}</span>`;
  return `<span class="tag ${h.commercial === false ? "fm-nc" : ""}" title="${esc(h.license)}">${esc(h.license)}</span>`;
}

function licLine(h) {
  const name = h.license ? (h.license_url ? `<a href="${esc(h.license_url)}" target="_blank" rel="noopener">${esc(h.license)}</a>` : esc(h.license)) : t("unknown");
  const what = h.commercial === false ? t("For your own use. Don't sell prints of it.")
    : h.commercial === true ? t("Prints may be sold. Credit the maker.") : t("Read the licence on the site before you sell prints.");
  return `<p class="fm-lic">${t("Licence")}: <strong>${name}</strong>. ${what}</p>`;
}

// More pictures and the description arrive after the window opens; the search picture shows meanwhile.
async function gallery(m, h) {
  let d;
  try { d = await api(`/api/models/${h.source}/${encodeURIComponent(h.id)}/detail`); } catch { return; }
  if (!m.isConnected) return;
  if (d.text) { const p = $("#fm-text", m); p.textContent = d.text; p.classList.add("on"); }
  const pics = d.images.length ? d.images : h.thumbnail ? [h.thumbnail] : [];
  if (!pics.length) return;
  const show = (i) => {
    $("#fm-stage", m).innerHTML = img(pics[i]);
    $$("#fm-strip button", m).forEach((b) => b.setAttribute("aria-pressed", String(+b.dataset.p === i)));
  };
  if (pics.length > 1) {
    $("#fm-strip", m).innerHTML = pics.map((u, i) => `<button type="button" data-p="${i}" aria-label="${t("Picture {n}", { n: i + 1 })}">${img(u)}</button>`).join("");
    $$("#fm-strip button", m).forEach((b) => b.onclick = () => show(+b.dataset.p));
  }
  show(0);
}

// ---------------------------------------------------------------- one model
async function openModel(h) {
  const s = site(h.source);
  const m = openModal(`<div class="fm-model">
      <div class="fm-gallery"><div class="fm-stage" id="fm-stage">${img(h.thumbnail)}</div><div class="fm-strip" id="fm-strip"></div></div>
      <div class="fm-info">
        <h2>${esc(h.name)}</h2>
        <p class="fm-by2">${h.author ? t("By {who} on {site}", { who: esc(h.author), site: esc(s.name) }) : esc(s.name)}</p>
        ${licLine(h)}
        <p class="fm-text" id="fm-text"></p>
        <a class="fm-site-link" href="${esc(h.url)}" target="_blank" rel="noopener">${t("Open on {site}", { site: esc(s.name) })} ↗</a>
      </div></div>
    <div id="fm-files"></div>
    <div class="btn-row fm-acts" id="fm-acts"><button class="btn ghost" data-close>${t("Close")}</button><span class="spacer"></span></div>`, { wide: true });
  m.classList.add("fm-modal");
  $("[data-close]", m).onclick = closeModal;
  gallery(m, h);
  const box = $("#fm-files", m);
  if (!s.can_download) { box.innerHTML = note("info", t("{site} only lets you download on its own site.", { site: s.name })); return; }
  if (!canRun()) return;
  if (s.login && !s.signed_in) {
    box.innerHTML = note("info", t("{site} only gives files to an account.", { site: s.name }));
    if (isOwner()) addBtn(m, t("Sign in to {site}", { site: s.name }), "primary", () => signIn(s.id, () => openModel(h)));
    return;
  }
  box.innerHTML = `<div class="empty"><span class="spinner"></span></div>`;
  let files;
  try { files = await api(`/api/models/${h.source}/${encodeURIComponent(h.id)}/files`); }
  catch (e) { box.innerHTML = note("warn", e.message); return; }
  if (!files.length) { box.innerHTML = note("info", t("No printable files here. Open it on the site.")); return; }
  const many = files.length > 1;
  box.innerHTML = `<h3 class="fm-h">${s.id === "makerworld" ? t("Print profiles") : t("Files")}</h3>
    <div class="fm-files">${files.map((f, i) => `<label class="fm-file"><input type="${s.id === "makerworld" ? "radio" : "checkbox"}" name="fm-f" value="${i}" ${i === 0 || (!many) || s.id !== "makerworld" ? "checked" : ""}>
      <span>${esc(f.name)}</span>${f.size ? `<small>${(f.size / 1048576).toFixed(1)} MB</small>` : ""}</label>`).join("")}</div>
    <div id="fm-msg"></div>`;
  if (s.id === "makerworld") $$("input[name=fm-f]", box).forEach((x, i) => { x.checked = i === 0; });
  const picked = () => $$("input[name=fm-f]:checked", box).map((x) => files[+x.value]);
  const run = async (queue, btn) => {
    const fs = picked();
    if (!fs.length) { toast(t("Pick at least one file."), "err"); return; }
    $$("#fm-acts .btn", m).forEach((b) => { b.disabled = true; });
    btn.innerHTML = `<span class="spinner"></span>${t("Fetching …")}`;
    try {
      const r = await api("/api/models/fetch", { method: "POST", body: { source: h.source, model_id: h.id, name: h.name, files: fs, queue } });
      closeModal();
      const n = r.files.length;
      if (!n) { toast(t("None of the files can be printed here."), "err"); return; }
      toast(queue ? t("{n} in the queue. It is sliced for the printer that gets it.", { n: r.queued.length })
        : t("{n} files in your library.", { n }), "ok");
      if (!queue && n === 1) go("library");
    } catch (e) {
      $("#fm-msg", m).innerHTML = note("warn", e.message);
      $$("#fm-acts .btn", m).forEach((b) => { b.disabled = false; });
      btn.innerHTML = btn.dataset.label;
    }
  };
  const lib = addBtn(m, t("Save to library"), "", () => run(false, lib));
  const q = addBtn(m, t("Add to queue"), "primary", () => run(true, q));
}

function addBtn(m, label, cls, fn) {
  const b = document.createElement("button");
  b.className = `btn ${cls}`;
  b.textContent = label;
  b.dataset.label = label;
  b.onclick = fn;
  $("#fm-acts", m).append(b);
  return b;
}

// ---------------------------------------------------------------- sites and accounts (owner)
async function sitesDialog() {
  await loadSources();
  const row = (s) => `<div class="toggle-row fm-site">
      ${logoFile(s.name) ? brandLogo(s.name, "lg") : `<span class="ti">${icon(s.login ? "shield" : "box")}</span>`}
      <span class="fm-site-t"><strong>${esc(s.name)}</strong><small>${esc(s.site)} · ${esc(siteNote(s))}</small></span>
      ${s.login ? (s.signed_in ? `<button class="btn sm ghost" data-out="${s.id}">${t("Sign out")}</button>` : `<button class="btn sm" data-in="${s.id}">${s.login === "token" ? t("Add key") : t("Sign in")}</button>`) : ""}
      <label class="switch" title="${t("Search this site")}"><input type="checkbox" data-on="${s.id}" ${s.on ? "checked" : ""}><span></span></label></div>`;
  const m = openModal(`<h2>${t("Model sites")}</h2>
    <p class="hint">${t("Spoolmill asks the sites the same things their own pages ask. A site can change that at any time.")}</p>
    <div class="toggle-list panel">${state.sources.map(row).join("")}</div>
    <div class="btn-row" style="margin-top:1rem"><span class="spacer"></span><button class="btn" data-close>${t("Close")}</button></div>`, { wide: true });
  $("[data-close]", m).onclick = closeModal;
  $$("[data-on]", m).forEach((x) => x.onchange = async () => {
    try { state.sources = (await api(`/api/models/sources/${x.dataset.on}`, { method: "PUT", body: { on: x.checked } })).sources; state.pop = null; drawChips(); if (!state.q) draw(); }
    catch (e) { toast(e.message, "err"); }
  });
  $$("[data-in]", m).forEach((b) => b.onclick = () => signIn(b.dataset.in, sitesDialog));
  $$("[data-out]", m).forEach((b) => b.onclick = async () => {
    try { state.sources = (await api(`/api/models/sources/${b.dataset.out}/sign-in`, { method: "DELETE" })).sources; sitesDialog(); }
    catch (e) { toast(e.message, "err"); }
  });
}

function siteNote(s) {
  if (!s.can_download) return t("search only");
  if (!s.login) return t("no account needed");
  if (s.signed_in) return s.email ? t("signed in as {who}", { who: s.email }) : t("key added");
  return s.login_for === "search" ? t("needs a key") : t("account needed to download");
}

async function signIn(id, after) {
  if (!state.sources.length) await loadSources();
  const s = site(id);
  const kind = s.login;
  const m = openModal(`<h2>${kind === "token" ? t("Add your {site} key", { site: esc(s.name) }) : t("Sign in to {site}", { site: esc(s.name) })}</h2>
    <p class="hint">${esc(t(s.login_help || ""))}</p>
    <form class="form" id="fm-in">
      ${kind !== "token" ? `<div class="field"><label for="fm-email">${t("E-mail")}</label><input id="fm-email" type="email" autocomplete="username" required></div>` : ""}
      ${kind === "code" ? `<div class="field" id="fm-code-f" hidden><label for="fm-secret">${t("Code from the e-mail")}</label>
          <input id="fm-secret" inputmode="numeric" autocomplete="one-time-code" maxlength="8"></div>`
      : `<div class="field"><label for="fm-secret">${kind === "token" ? t("Key") : t("Password")}</label>
          <input id="fm-secret" type="password" autocomplete="${kind === "token" ? "off" : "current-password"}" required></div>`}
      <div id="fm-in-msg"></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button>
        <button class="btn primary" id="fm-go">${kind === "code" ? t("Send code") : t("Sign in")}</button></div>
    </form>`);
  $("[data-close]", m).onclick = closeModal;
  let sent = false;
  $("#fm-in", m).onsubmit = async (e) => {
    e.preventDefault();
    const email = $("#fm-email", m)?.value.trim() || "", secret = $("#fm-secret", m).value.trim();
    const btn = $("#fm-go", m);
    btn.disabled = true;
    try {
      if (kind === "code" && !sent) {
        await api(`/api/models/sources/${id}/code`, { method: "POST", body: { email } });
        sent = true;
        $("#fm-code-f", m).hidden = false;
        $("#fm-secret", m).required = true;
        $("#fm-secret", m).focus();
        $("#fm-in-msg", m).innerHTML = note("ok", t("Code sent to {who}. It can take a minute.", { who: email }));
        btn.textContent = t("Sign in");
      } else {
        state.sources = (await api(`/api/models/sources/${id}/sign-in`, { method: "POST", body: { email, secret } })).sources;
        closeModal();
        toast(t("Signed in to {site}.", { site: s.name }), "ok");
        drawChips();
        if (after) after(); else if (state.q) search(state.q);
      }
    } catch (err) { $("#fm-in-msg", m).innerHTML = note("warn", err.message); }
    btn.disabled = false;
  };
}
