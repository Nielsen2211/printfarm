// Notifications page: get a message on your phone when a print is done or fails.
import "../lang/da/notify.js";
import { registerPage } from "../router.js";
import { registerSetupStep } from "../setup.js";
import { t, LOCALE } from "../i18n.js";
import { $, esc, api, act, confirmModal, icon, pageHead } from "../ui.js";
import { openModal, closeModal } from "../modal.js";
import { mailState, loadMail, mountMailCard, openMailServer, emailExtra, bindEmailExtra, readEmailExtra, PROBLEM_EVENTS } from "../mail.js";

export const EVENT_LABEL = {
  print_done: [t("Print finished"), t("So you can take it off the plate and start the next one.")],
  print_failed: [t("Print failed"), t("Always sent, also in quiet hours.")],
  printer_error: [t("Printer reports an error"), t("E.g. clogged nozzle or missing filament. Also sent in quiet hours.")],
  printer_paused: [t("Printer was paused"), t("E.g. when the filament runs out or it's waiting for you.")],
  filament_low: [t("Filament almost empty"), t("A spool in a printer has less than your limit left.")],
  drying_done: [t("Drying done"), t("A spool is done in the dryer.")],
  print_stopped: [t("Print stopped"), t("When a print is stopped without failing.")],
  printer_offline: [t("Printer offline"), t("When PrintFarm loses the connection to a printer.")],
  filament_reorder: [t("Time to order filament"), t("When you have fewer spare spools of a filament than you wanted (Filament → stock).")],
};

const SERVICES = {
  ntfy: {
    name: "ntfy", badge: t("Recommended"), blurb: t("Free app for iPhone and Android. No account, ready in 1 minute."),
    fields: [
      { key: "topic", label: t("Topic (your secret channel name)"), hint: t("Anyone who knows the name can read the messages, so use a hard one. We made one for you.") },
      { key: "server", label: t("Server"), optional: true, placeholder: "https://ntfy.sh", hint: t("Leave empty for the free ntfy.sh. If you have your own ntfy server, type its address here.") },
      { key: "token", label: t("Access token"), optional: true, secret: true, hint: t("Only if your ntfy server requires login.") },
    ],
    steps: (c) => [
      t("Get the <b>ntfy</b> app from the App Store or Google Play."),
      t("Tap + in the app and subscribe to the topic <code class=\"copy\">{topic}</code>", { topic: esc(c.topic || "") }),
      t("Press <b>Save and send test</b> below. A message should arrive on your phone right away."),
    ],
  },
  telegram: {
    name: "Telegram", blurb: t("Get the messages in a Telegram chat. Needs a small bot that you make in 2 minutes."),
    fields: [
      { key: "bot_token", label: t("Bot token"), secret: true, placeholder: "123456789:AA…", hint: t("Write to @BotFather in Telegram, send /newbot and copy the token you get.") },
      { key: "chat_id", label: t("Chat ID"), placeholder: "123456789", hint: t("Write to @userinfobot to get your ID. Then send a message to your new bot so it may write to you.") },
    ],
  },
  pushover: {
    name: "Pushover", blurb: t("Reliable push app (one-off purchase, about $5). Can break through 'Do Not Disturb' on errors."),
    fields: [
      { key: "user_key", label: t("User key"), secret: true, hint: t("Shown at the top of pushover.net when you're logged in.") },
      { key: "app_token", label: t("App token"), secret: true, hint: t("Create an app on pushover.net (Create an Application) and copy its token.") },
    ],
  },
  discord: {
    name: "Discord", blurb: t("Messages in a Discord channel, e.g. if several of you share the printers."),
    fields: [{ key: "webhook_url", label: t("Webhook address"), secret: true, placeholder: "https://discord.com/api/webhooks/…", hint: t("Channel settings → Integrations → Webhooks → New webhook → Copy URL.") }],
  },
  email: {
    name: t("E-mail"), blurb: t("Mails to your work mail or Gmail. Each person picks what they get, right away or once a day."),
    fields: [{ key: "to", label: t("E-mail address"), placeholder: "name@company.com",
      hint: t("One person per recipient, so each can choose. A shared mailbox works too.") }],
  },
  webhook: {
    name: t("Webhook"), blurb: t("For Home Assistant, Node-RED and the like. We send JSON with title, text and event."),
    fields: [{ key: "url", label: t("Address"), placeholder: "http://homeassistant.local:8123/api/webhook/printfarm" }],
  },
};

let info = null, chans = [], log = [];

const SERVICE_ICON = { ntfy: "bell", telegram: "upload", pushover: "alert", discord: "hand", email: "mail", webhook: "settings" };

// E-mail needs the sending address set up first.
function newChannel(kind) {
  if (kind === "email" && !mailState?.configured) openMailServer(() => { load(); channelForm("email"); });
  else channelForm(kind);
}

registerPage({
  id: "notify", title: "Notifications", icon: "bell", order: 88,
  match: /^notify$/,
  render(main) {
    main.innerHTML = pageHead(t("Notifications"), t("Get a message on your phone or by e-mail when a print is done or fails, so you don't have to go and check the printers."))
      + `<div id="nbody"><div class="empty"><span class="spinner"></span></div></div>`;
    load();
  },
});

async function load() {
  const [i, c, l] = await Promise.all([act(() => api("/api/notify/info")), act(() => api("/api/notify/channels")), act(() => api("/api/notify/log?limit=20")), loadMail()]);
  if (!i || !c) return;
  info = i; chans = c; log = l || [];
  if ($("#nbody")) draw();
}

function serviceCards() {
  return `<div class="choices">${Object.entries(SERVICES).map(([k, s]) => `<button class="choice" data-new="${k}">
    <span class="choice-icon">${icon(SERVICE_ICON[k])}</span><strong>${esc(s.name)} ${s.badge ? `<span class="badge st-success">${s.badge}</span>` : ""}</strong><p>${s.blurb}</p></button>`).join("")}</div>`;
}

function draw() {
  const body = $("#nbody"), st = info.settings;
  body.innerHTML = `
    ${chans.length ? `<section class="card" style="margin-bottom:1.2rem"><div class="card-head"><h2>${t("Your recipients")}</h2><span class="spacer"></span>
      <button class="btn sm" id="add">${icon("plus")}${t("Add")}</button></div>
      ${chans.map((c) => `<div class="frow"><div class="main"><div class="title">${esc(c.name)} <span class="badge">${esc(SERVICES[c.kind]?.name || c.kind)}</span>
        ${c.enabled ? "" : `<span class="badge st-paused">${t("turned off")}</span>`}</div>
        <div class="meta">${c.kind === "email" ? `${esc(c.config.to)} · ${deliveryLabel(c.config)} · ` : ""}${eventsLabel(c)}</div></div>
        <button class="btn sm" data-test="${c.id}">${t("Send test")}</button><button class="btn sm" data-edit="${c.id}">${t("Edit")}</button></div>`).join("")}</section>`
    : `<section class="card" style="margin-bottom:1.2rem"><div class="card-head"><h2>${t("Where do you want the messages?")}</h2></div>
      <p class="hint" style="margin-top:0">${t("Choose a service. If in doubt, take ntfy: it's free and needs no account.")}</p>${serviceCards()}</section>`}
    <div id="mailcard"></div>
    <div class="cols">
      <form class="card form" id="ns"><div class="card-head"><h2>${t("Quiet hours")}</h2></div>
        <label class="toggle-row" style="padding:0 0 .4rem;border:0"><div><strong>${t("Only errors at night")}</strong><p>${t("In this time span, only messages about failed prints and printer errors are sent.")}</p></div>
          <span class="switch"><input type="checkbox" id="qe" ${st.quiet_enabled ? "checked" : ""}><span></span></span></label>
        <div class="two"><div class="field"><label for="qs">${t("From")}</label><input id="qs" type="time" value="${esc(st.quiet_start)}"></div>
          <div class="field"><label for="qend">${t("To")}</label><input id="qend" type="time" value="${esc(st.quiet_end)}"></div></div>
        <div class="field"><label for="url">${t("PrintFarm's address")} <span class="hint">(${t("optional")})</span></label>
          <input id="url" value="${esc(st.app_url)}" placeholder="${esc(location.origin)}">
          <span class="hint">${t("Then you can tap the message and go straight to the printer.")} <a href="javascript:void 0" id="use-here">${t("Use this address")}</a></span></div>
        <div class="btn-row"><span class="spacer"></span><button class="btn primary">${t("Save")}</button></div></form>
      <section class="card"><div class="card-head"><h2>${t("Recent messages")}</h2></div>
        ${log.length ? log.map((l) => `<div class="frow"><div class="main"><div class="title">${esc(l.title)}</div>
          <div class="meta">${new Date(l.at * 1000).toLocaleString(LOCALE, { dateStyle: "short", timeStyle: "short" })} · ${esc(l.channel_name || "")}
          ${l.ok ? `<span class="badge st-success">${t("sent")}</span>` : `<span class="badge st-failed" title="${esc(l.error || "")}">${t("failures")}</span> ${esc(l.error || "")}`}</div></div></div>`).join("")
        : `<p class="hint">${t("No messages sent yet.")}</p>`}</section>
    </div>`;
  body.querySelectorAll("[data-new]").forEach((b) => b.onclick = () => newChannel(b.dataset.new));
  if (mailState?.configured || chans.some((c) => c.kind === "email") || !chans.length) mountMailCard($("#mailcard"), load);
  else $("#mailcard").innerHTML = "";
  body.querySelector("#add")?.addEventListener("click", () => {
    const m = openModal(`<h2>${t("Add recipient")}</h2>${serviceCards()}<div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${t("Cancel")}</button></div>`, { wide: true });
    m.querySelector("[data-close]").onclick = closeModal;
    m.querySelectorAll("[data-new]").forEach((b) => b.onclick = () => newChannel(b.dataset.new));
  });
  body.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => { const c = chans.find((x) => x.id === +b.dataset.edit); channelForm(c.kind, c); });
  body.querySelectorAll("[data-test]").forEach((b) => b.onclick = async () => {
    b.disabled = true;
    const isMail = chans.find((x) => x.id === +b.dataset.test)?.kind === "email";
    await act(() => api(`/api/notify/channels/${b.dataset.test}/test`, { method: "POST" }), isMail ? t("Test mail sent. Check the inbox.") : t("Test message sent. Check your phone."));
    b.disabled = false;
    load();
  });
  $("#use-here").onclick = () => $("#url").value = location.origin;
  $("#ns").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api("/api/notify/settings", { method: "PUT", body: {
      quiet_enabled: $("#qe").checked, quiet_start: $("#qs").value || "22:00", quiet_end: $("#qend").value || "07:00", app_url: $("#url").value.trim() } }), t("Saved"));
    if (r) load();
  };
}

function eventsLabel(c) {
  if (!c.events.length) return t("no events chosen");
  if (c.events.length > 6) return t("{n} kinds of messages", { n: c.events.length });
  return c.events.map((e) => EVENT_LABEL[e]?.[0] || e).join(" · ");
}

function deliveryLabel(cfg) {
  if (cfg.delivery === "digest") return t("once a day at {time}", { time: cfg.digest_at || "16:00" });
  if (cfg.delivery === "important") return t("problems right away, summary at {time}", { time: cfg.digest_at || "16:00" });
  return t("right away");
}

function randomTopic() {
  const a = "abcdefghijkmnpqrstuvwxyz23456789";
  return "printfarm-" + Array.from(crypto.getRandomValues(new Uint8Array(10)), (x) => a[x % a.length]).join("");
}

function channelForm(kind, ch = null) {
  const s = SERVICES[kind];
  const cfg = { ...(ch?.config || {}) };
  if (kind === "ntfy" && !cfg.topic) cfg.topic = randomTopic();
  const events = new Set(ch ? ch.events : info.events.filter((e) => e.default).map((e) => e.key));
  const m = openModal(`<h2>${ch ? t("Edit {name}", { name: ch.name }) : esc(s.name)}</h2>
    ${s.steps ? `<ol class="steps" id="steps">${s.steps(cfg).map((x) => `<li>${x}</li>`).join("")}</ol>` : `<p class="hint">${s.blurb}</p>`}
    <form class="form" id="cf">
      ${s.fields.map((f) => {
        const body = `<div class="field"><label for="f-${f.key}">${f.label}${f.optional ? ` <span class="hint">(${t("optional")})</span>` : ""}</label>
          <input id="f-${f.key}" data-key="${f.key}" ${f.optional ? "" : "required"} autocomplete="off" type="${f.secret ? "password" : "text"}" value="${esc(cfg[f.key] || "")}" placeholder="${esc(f.placeholder || "")}">
          ${f.hint ? `<span class="hint">${f.hint}</span>` : ""}</div>`;
        return f.optional && kind === "ntfy" ? "" : body;
      }).join("")}
      ${kind === "email" ? emailExtra(cfg) : ""}
      ${kind === "ntfy" ? `<details class="more"><summary>${t("Own ntfy server")}</summary><div class="form" style="margin-top:.5rem">${s.fields.filter((f) => f.optional).map((f) => `<div class="field"><label for="f-${f.key}">${f.label}</label>
        <input id="f-${f.key}" data-key="${f.key}" autocomplete="off" type="${f.secret ? "password" : "text"}" value="${esc(cfg[f.key] || "")}" placeholder="${esc(f.placeholder || "")}"><span class="hint">${f.hint}</span></div>`).join("")}</div></details>` : ""}
      <div class="field"><label for="cname">${t("Name")}</label><input id="cname" maxlength="60" value="${esc(ch?.name || (kind === "ntfy" ? t("My phone") : s.name))}"></div>
      <div class="field"><label>${t("Send a message when…")}${kind === "email" ? ` <span class="hint"><a href="javascript:void 0" data-pick="all">${t("Everything")}</a> · <a href="javascript:void 0" data-pick="problems">${t("Only problems")}</a></span>` : ""}</label>
        <div class="panel toggle-list">${info.events.map((e) => `<label class="toggle-row"><div><strong>${EVENT_LABEL[e.key]?.[0] || e.key}</strong><p>${EVENT_LABEL[e.key]?.[1] || ""}</p></div>
          <span class="switch"><input type="checkbox" data-ev="${e.key}" ${events.has(e.key) ? "checked" : ""}><span></span></span></label>`).join("")}</div></div>
      ${ch ? `<label class="toggle-row" style="padding:0"><div><strong>${t("Turned on")}</strong></div><span class="switch"><input type="checkbox" id="en" ${ch.enabled ? "checked" : ""}><span></span></span></label>` : ""}
      <div class="btn-row">${ch ? `<button type="button" class="btn danger-ghost" id="del">${t("Delete")}</button>` : ""}<span class="spacer"></span>
        <button type="button" class="btn" data-close>${t("Cancel")}</button><button class="btn primary">${t("Save and send test")}</button></div>
    </form>`, { wide: true });
  m.querySelector("[data-close]").onclick = closeModal;
  if (kind === "email") {
    bindEmailExtra(m);
    m.querySelectorAll("[data-pick]").forEach((a) => a.onclick = () => m.querySelectorAll("[data-ev]").forEach((i) => {
      i.checked = a.dataset.pick === "all" || PROBLEM_EVENTS.includes(i.dataset.ev);
    }));
  }
  const topic = m.querySelector("#f-topic");
  if (topic) topic.oninput = () => { m.querySelector("#steps").innerHTML = s.steps({ topic: topic.value }).map((x) => `<li>${x}</li>`).join(""); };
  if (ch) m.querySelector("#del").onclick = async () => {
    closeModal();
    if (await confirmModal(t("Delete {name}?", { name: ch.name }), t("You won't get more messages here."), t("Delete"), true)) {
      await act(() => api(`/api/notify/channels/${ch.id}`, { method: "DELETE" }), t("Deleted"));
      load();
    }
  };
  m.querySelector("#cf").onsubmit = async (e) => {
    e.preventDefault();
    const config = {};
    m.querySelectorAll("[data-key]").forEach((i) => { if (i.value.trim()) config[i.dataset.key] = i.value.trim(); });
    if (kind === "email") Object.assign(config, readEmailExtra(m));
    const body = { kind, name: m.querySelector("#cname").value.trim(), config,
      events: [...m.querySelectorAll("[data-ev]")].filter((i) => i.checked).map((i) => i.dataset.ev),
      enabled: ch ? m.querySelector("#en").checked : true };
    const r = await act(() => api(ch ? `/api/notify/channels/${ch.id}` : "/api/notify/channels", { method: ch ? "PUT" : "POST", body }));
    if (!r) return;
    closeModal();
    await act(() => api(`/api/notify/channels/${r.id}/test`, { method: "POST" }),
      kind === "email" ? t("Saved. Test mail sent, check the inbox.") : t("Saved. Test message sent, check your phone."));
    load();
  };
}

// ---------------------------------------------------------------- setup wizard step
registerSetupStep({
  id: "notify", order: 60,
  title: "Do you want messages on your phone?",
  lead: "When a print is done or fails, you get a message. It takes a minute with the free ntfy app.",
  render(el, d) {
    d.ntfyTopic = d.ntfyTopic || randomTopic();
    const steps = SERVICES.ntfy.steps({ topic: d.ntfyTopic });
    el.innerHTML = `<div class="choices" style="margin-bottom:1.2rem">
        <button class="choice" data-n="1" aria-pressed="${d.ntfy === true}"><span class="check">${icon("check")}</span><span class="choice-icon">${icon("bell")}</span>
          <strong>${t("Yes, send messages to my phone")}</strong><p>${t("Free, no account.")}</p></button>
        <button class="choice" data-n="0" aria-pressed="${d.ntfy === false}"><span class="check">${icon("check")}</span><span class="choice-icon">${icon("x")}</span>
          <strong>${t("Not now")}</strong><p>${t("You can turn it on under Notifications.")}</p></button></div>
      <div class="card pad-lg" id="wz-ntfy" ${d.ntfy ? "" : "hidden"}><ol class="steps">${steps.slice(0, 2).map((x) => `<li>${x}</li>`).join("")}
        <li>${t("Press the button here. A message should arrive right away.")}</li></ol>
        <button class="btn primary" id="wz-test">${icon("bell")}${t("Send test message")}</button> <span class="hint" id="wz-res"></span></div>`;
    el.querySelectorAll("[data-n]").forEach((b) => b.onclick = () => {
      d.ntfy = b.dataset.n === "1";
      el.querySelectorAll("[data-n]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      el.querySelector("#wz-ntfy").hidden = !d.ntfy;
    });
    const ensure = async () => {
      if (d.ntfyChannel) return d.ntfyChannel;
      const ch = await api("/api/notify/channels", { method: "POST", body: { kind: "ntfy", name: t("My phone"), config: { topic: d.ntfyTopic } } });
      d.ntfyChannel = ch.id;
      await api("/api/notify/settings", { method: "PUT", body: { app_url: location.origin } }).catch(() => {});
      return ch.id;
    };
    el.querySelector("#wz-test").onclick = async () => {
      const id = await act(ensure);
      if (!id) return;
      const ok = await act(() => api(`/api/notify/channels/${id}/test`, { method: "POST" }), t("Test message sent"));
      el.querySelector("#wz-res").textContent = ok ? t("Sent. Did it arrive on your phone?") : "";
    };
    return { canSkip: true, save: async () => { if (d.ntfy) await ensure(); } };
  },
});
