// E-mail: the mail server card on the Notifications page, its set-up dialog, and the extra fields of an
// e-mail recipient (how often, which language). The server side is app/mailer.
import "./lang/da/mail.js";
import { t } from "./i18n.js";
import { $, act, api, esc, icon } from "./ui.js";
import { openModal, closeModal } from "./modal.js";
import { moduleOn } from "./store.js";

export let mailState = null;

export async function loadMail() {
  mailState = await api("/api/mail/settings").catch(() => null);
  return mailState;
}

const KINDS = {
  microsoft365: {
    icon: "building", name: () => t("Microsoft 365"), badge: () => t("Work mail"),
    blurb: () => t("Outlook at work. Uses an app login, which keeps working when Microsoft turns off password login for SMTP."),
  },
  gmail: {
    icon: "mail", name: () => t("Gmail or Google Workspace"),
    blurb: () => t("Needs an app password from your Google account (2-step verification must be on)."),
  },
  relay: {
    icon: "settings", name: () => t("Company mail server"),
    blurb: () => t("A mail server or relay your IT department gives you an address for."),
  },
  other: {
    icon: "globe", name: () => t("Other mail server"),
    blurb: () => t("Any provider with SMTP: type the server, port and login."),
  },
};

const STEPS = {
  microsoft365: () => [
    t("Open <b>entra.microsoft.com</b> → App registrations → <b>New registration</b>. Name it Spoolmill and press Register."),
    t("API permissions → Add a permission → Microsoft Graph → <b>Application permissions</b> → <b>Mail.Send</b>. Then press <b>Grant admin consent</b>."),
    t("Certificates & secrets → <b>New client secret</b>. Copy the <b>Value</b> (it is only shown once)."),
    t("From the Overview page, copy the <b>Application (client) ID</b> and <b>Directory (tenant) ID</b> into the fields below."),
  ],
  gmail: () => [
    t("Turn on 2-step verification on the Google account that should send the mails."),
    t("Open <b>myaccount.google.com/apppasswords</b>, make an app password called Spoolmill and copy the 16 letters."),
  ],
};

const FIELDS = {
  graph: [
    { key: "from_addr", label: () => t("Send from (mailbox)"), placeholder: "print@company.com", hint: () => t("A real mailbox or shared mailbox in your Microsoft 365, e.g. print@company.com.") },
    { key: "tenant", label: () => t("Directory (tenant) ID"), placeholder: "company.onmicrosoft.com", hint: () => t("Your company's domain also works.") },
    { key: "client_id", label: () => t("Application (client) ID"), placeholder: "00000000-0000-0000-0000-000000000000" },
    { key: "client_secret", label: () => t("Client secret"), secret: true, hint: () => t("Tip: ask IT to limit the app to this one mailbox.") },
  ],
  gmail: [
    { key: "username", label: () => t("Gmail address"), placeholder: "printroom@gmail.com" },
    { key: "password", label: () => t("App password"), secret: true, placeholder: "abcd efgh ijkl mnop", hint: () => t("Not your normal password.") },
  ],
  smtp: [
    { key: "host", label: () => t("Server"), placeholder: "smtp.company.com" },
    { key: "port", label: () => t("Port"), type: "number", short: true },
    { key: "security", label: () => t("Security"), select: [["starttls", "STARTTLS"], ["ssl", "SSL/TLS"], ["none", () => t("None (only inside your network)")]], short: true },
    { key: "username", label: () => t("Login"), optional: true, hint: () => t("Leave empty if the server lets Spoolmill send without login.") },
    { key: "password", label: () => t("Password"), secret: true, optional: true },
    { key: "from_addr", label: () => t("Send from"), placeholder: "print@company.com" },
  ],
};

function methodOf(preset) {
  return preset === "microsoft365" ? "graph" : "smtp";
}

function fieldHtml(f, cfg) {
  const v = cfg[f.key] ?? "";
  const lab = `<label for="ms-${f.key}">${f.label()}${f.optional ? ` <span class="hint">(${t("optional")})</span>` : ""}</label>`;
  const input = f.select
    ? `<select id="ms-${f.key}" data-k="${f.key}">${f.select.map(([k, l]) => `<option value="${k}" ${k === v ? "selected" : ""}>${typeof l === "function" ? l() : l}</option>`).join("")}</select>`
    : `<input id="ms-${f.key}" data-k="${f.key}" type="${f.secret ? "password" : f.type || "text"}" autocomplete="off" value="${esc(v)}" placeholder="${esc(f.placeholder || "")}" ${f.optional ? "" : "required"}>`;
  return `<div class="field">${lab}${input}${f.hint ? `<span class="hint">${f.hint()}</span>` : ""}</div>`;
}

/** The dialog: pick a provider, fill in the few fields, save and send a test mail. */
export async function openMailServer(onDone) {
  const st = mailState || await loadMail();
  if (!st) return;
  let preset = st.preset || "";
  const draft = { ...st };
  const draw = () => {
    const m = openModal(`<h2>${t("Send e-mail")}</h2>
      ${preset ? "" : `<p class="hint" style="margin-top:0">${t("Which mail do you use? Spoolmill sends from one address, e.g. print@company.com.")}</p>`}
      ${preset ? `<form class="form" id="ms-form"></form>` : `<div class="choices" id="ms-kinds">${Object.entries(KINDS).map(([k, s]) => `<button class="choice" data-p="${k}">
        <span class="choice-icon">${icon(s.icon)}</span><strong>${s.name()} ${s.badge ? `<span class="badge">${s.badge()}</span>` : ""}</strong><p>${s.blurb()}</p></button>`).join("")}</div>
        <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button></div>`}`, { wide: true });
    m.querySelectorAll("[data-p]").forEach((b) => b.onclick = () => { pick(b.dataset.p); draw(); });
    m.querySelector(".choices ~ .btn-row [data-close]")?.addEventListener("click", closeModal);
    if (preset) form(m);
  };
  const pick = (p) => {
    preset = p;
    const pr = st.presets[p] || {};
    Object.assign(draft, { method: pr.method, ...(pr.host !== undefined ? { host: pr.host || (p === st.preset ? st.host : "") } : {}),
      ...(pr.port ? { port: pr.port } : {}), ...(pr.security ? { security: pr.security } : {}) });
  };
  const form = (m) => {
    const isGmail = preset === "gmail", m365smtp = preset === "microsoft365_smtp";
    const fields = preset === "microsoft365" ? FIELDS.graph : isGmail ? FIELDS.gmail : m365smtp
      ? [{ ...FIELDS.smtp[3], optional: false, label: () => t("Microsoft 365 login") }, { ...FIELDS.smtp[4], optional: false }]
      : FIELDS.smtp;
    const steps = STEPS[preset]?.() || [];
    const f = m.querySelector("#ms-form");
    f.innerHTML = `<div class="section-head" style="margin:0"><strong>${icon(KINDS[preset]?.icon || "building")} ${KINDS[preset]?.name() || t("Microsoft 365 with SMTP login")}</strong><span class="spacer"></span>
        <button type="button" class="btn sm ghost" id="ms-back">${t("Change")}</button></div>
      ${m365smtp ? `<div class="alert warn">${t("Microsoft turns SMTP login off by default at the end of December 2026. Use this only if your IT has turned it on for this mailbox.")}</div>` : ""}
      ${steps.length ? `<ol class="steps">${steps.map((x) => `<li>${x}</li>`).join("")}</ol>` : ""}
      ${fields.map((x) => fieldHtml(x, draft)).join("")}
      <div class="field"><label for="ms-from_name">${t("Sender name")}</label><input id="ms-from_name" data-k="from_name" value="${esc(draft.from_name || "")}" placeholder="${esc(t("Print room"))}">
        <span class="hint">${t("Shown as the sender. The company name and logo from the request page are used in the mail.")}</span></div>
      ${preset === "microsoft365" ? `<p class="hint"><a href="javascript:void 0" id="ms-smtp">${t("Use SMTP with a password instead")}</a></p>` : ""}
      <div class="field"><label for="ms-to">${t("Send a test mail to")}</label><input id="ms-to" type="email" required value="${esc(draft._test || "")}" placeholder="you@company.com"></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button>
        <button class="btn primary">${icon("mail")}${t("Save and send test mail")}</button></div>
      <p class="hint" id="ms-res" role="status"></p>`;
    f.querySelector("[data-close]").onclick = closeModal;
    f.querySelector("#ms-back").onclick = () => { read(f); preset = ""; draw(); };
    f.querySelector("#ms-smtp")?.addEventListener("click", () => { read(f); pick("microsoft365_smtp"); draw(); });
    f.onsubmit = async (e) => {
      e.preventDefault();
      read(f);
      const body = { ...pickKeys(draft), preset, method: methodOf(preset) };
      if (isGmail || m365smtp) Object.assign(body, { from_addr: draft.username });
      const res = f.querySelector("#ms-res");
      const btn = f.querySelector("button.primary");
      btn.disabled = true;
      res.textContent = t("Sending…");
      const saved = await act(() => api("/api/mail/settings", { method: "PUT", body }));
      if (saved) {
        mailState = saved;
        const ok = await act(() => api("/api/mail/test", { method: "POST", body: { to: draft._test } }), t("Test mail sent. Check the inbox."));
        res.textContent = ok ? t("Sent. If it isn't in the inbox in a minute, look in the spam folder.") : "";
        if (ok) { closeModal(); onDone?.(); }
      } else res.textContent = "";
      btn.disabled = false;
    };
  };
  const read = (f) => {
    f.querySelectorAll("[data-k]").forEach((i) => { draft[i.dataset.k] = i.type === "number" ? +i.value : i.value.trim(); });
    draft._test = f.querySelector("#ms-to")?.value.trim() || draft._test;
  };
  draw();
}

const SEND_KEYS = ["host", "port", "security", "username", "password", "tenant", "client_id", "client_secret", "from_addr", "from_name"];
const pickKeys = (d) => Object.fromEntries(SEND_KEYS.filter((k) => d[k] !== undefined).map((k) => [k, d[k]]));

const COLLEAGUE = [
  ["ready", () => t("Part ready for pickup")],
  ["question", () => t("The print room asks a question")],
  ["rejected", () => t("Request declined")],
  ["prototype", () => t("Prototype ready to try")],
];

/** The E-mail card on the Notifications page. */
export async function mountMailCard(el, onChange) {
  const st = await loadMail();
  if (!st || !el.isConnected) return;
  const how = st.method === "graph" ? t("Microsoft 365") : (KINDS[st.preset]?.name() || t("SMTP"));
  const inhouse = moduleOn("inhouse");
  el.innerHTML = `<section class="card" style="margin-bottom:1.2rem"><div class="card-head"><h2>${icon("mail")} ${t("E-mail")}</h2><span class="spacer"></span>
      ${st.configured ? `<button class="btn sm" id="mc-test">${t("Send test mail")}</button>` : ""}
      <button class="btn sm ${st.configured ? "" : "primary"}" id="mc-setup">${st.configured ? t("Change") : t("Set up e-mail")}</button></div>
    ${st.configured
      ? `<p class="hint" style="margin-top:0">${t("Sending from <b>{from}</b> with {how}.", { from: esc(st.from_addr), how: esc(how) })}
          ${t("Add a recipient of the type E-mail for each person in the print room. Each person picks what they get and how often.")}</p>`
      : `<p class="hint" style="margin-top:0">${t("Get notifications as e-mail, e.g. in your work mail. Set up the sending address once, then add each person who wants mails.")}</p>`}
    ${st.configured ? `<div class="panel toggle-list">
      <div class="toggle-row"><div><strong>${t("At most this many mails a day per person")}</strong>
        <p>${t("Above this, the rest waits for that person's daily summary. Errors always get through.")}</p></div>
        <input id="mc-cap" class="input" type="number" min="1" max="500" value="${st.daily_cap}" style="width:6rem" aria-label="${t("At most this many mails a day per person")}"></div>
      ${inhouse ? `<label class="toggle-row"><div><strong>${t("E-mail colleagues about their own requests")}</strong>
        <p>${t("Colleagues only get a mail about the parts they asked for, never about printers. They can turn it off on the request page.")}</p></div>
        <span class="switch"><input type="checkbox" id="mc-col" ${st.colleagues ? "checked" : ""}><span></span></span></label>
      <div class="toggle-row" id="mc-colev" ${st.colleagues ? "" : "hidden"}><div class="btn-row" style="margin:0">${COLLEAGUE.map(([k, l]) => `<button type="button" class="chip" data-ce="${k}" aria-pressed="${st.colleague_events.includes(k)}">${l()}</button>`).join("")}</div></div>` : ""}
    </div>` : ""}
  </section>`;
  const save = async (body) => { const r = await act(() => api("/api/mail/settings", { method: "PUT", body }), t("Saved")); if (r) mailState = r; return r; };
  el.querySelector("#mc-setup").onclick = () => openMailServer(() => { mountMailCard(el, onChange); onChange?.(); });
  el.querySelector("#mc-test")?.addEventListener("click", () => testDialog());
  el.querySelector("#mc-cap")?.addEventListener("change", (e) => save({ daily_cap: +e.target.value || 20 }));
  el.querySelector("#mc-col")?.addEventListener("change", async (e) => { await save({ colleagues: e.target.checked }); el.querySelector("#mc-colev").hidden = !e.target.checked; });
  el.querySelectorAll("[data-ce]").forEach((b) => b.onclick = async () => {
    b.setAttribute("aria-pressed", String(b.getAttribute("aria-pressed") !== "true"));
    await save({ colleague_events: [...el.querySelectorAll("[data-ce][aria-pressed=true]")].map((x) => x.dataset.ce) });
  });
}

function testDialog() {
  const m = openModal(`<h2>${t("Send test mail")}</h2><form class="form" id="td"><div class="field"><label for="td-to">${t("To")}</label>
      <input id="td-to" type="email" required placeholder="you@company.com"></div>
      <div class="btn-row"><span class="spacer"></span><button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary">${t("Send")}</button></div></form>`);
  m.querySelector("[data-close]").onclick = closeModal;
  m.querySelector("#td").onsubmit = async (e) => {
    e.preventDefault();
    if (await act(() => api("/api/mail/test", { method: "POST", body: { to: $("#td-to").value.trim() } }), t("Test mail sent. Check the inbox."))) closeModal();
  };
}

// ---------------------------------------------------------------- an e-mail recipient's own choices
export const DELIVERY = [
  ["instant", () => t("Right away"), () => t("Messages that come within two minutes are put in one mail.")],
  ["important", () => t("Problems right away, the rest once a day"), () => t("Errors and failed prints at once. Finished prints, filament and maintenance in one summary mail.")],
  ["digest", () => t("Once a day"), () => t("One summary mail a day with everything.")],
];

export function emailExtra(cfg) {
  const d = cfg.delivery || "instant";
  return `<div class="field"><label>${t("How often")}</label><div class="panel toggle-list">${DELIVERY.map(([k, l, h]) => `<label class="toggle-row">
      <div><strong>${l()}</strong><p>${h()}</p></div><input type="radio" name="em-del" value="${k}" ${k === d ? "checked" : ""}></label>`).join("")}</div></div>
    <div class="two"><div class="field" id="em-at-f" ${d === "instant" ? "hidden" : ""}><label for="em-at">${t("Summary at")}</label><input id="em-at" type="time" value="${esc(cfg.digest_at || "16:00")}"></div>
      <div class="field"><label for="em-lang">${t("Language of the mails")}</label><select id="em-lang">
        <option value="" ${!cfg.lang ? "selected" : ""}>${t("Same as Spoolmill")}</option><option value="en" ${cfg.lang === "en" ? "selected" : ""}>English</option>
        <option value="da" ${cfg.lang === "da" ? "selected" : ""}>Dansk</option></select></div></div>`;
}

export function bindEmailExtra(m) {
  m.querySelectorAll("[name=em-del]").forEach((r) => r.onchange = () => { m.querySelector("#em-at-f").hidden = r.value === "instant" && r.checked; });
}

export function readEmailExtra(m) {
  const delivery = m.querySelector("[name=em-del]:checked")?.value || "instant";
  const out = { delivery, lang: m.querySelector("#em-lang").value };
  if (delivery !== "instant") out.digest_at = m.querySelector("#em-at").value || "16:00";
  return out;
}

// Events that count as a problem (the "Only problems" quick pick).
export const PROBLEM_EVENTS = ["print_failed", "printer_error", "printer_paused", "printer_offline", "plate_swap_failed", "inhouse_urgent"];
