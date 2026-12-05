// Notifications page: get a message on your phone when a print is done or fails.
import { t } from "./i18n.js";
import { $, esc, api, act, confirmModal } from "./ui.js";
import { openModal, closeModal } from "./modal.js";

export const EVENT_LABEL = {
  print_done: [t("Print færdigt"), t("Så du kan tage det af pladen og starte det næste.")],
  print_failed: [t("Print fejlede"), t("Sendes altid, også i stille timer.")],
  printer_error: [t("Printeren melder fejl"), t("Fx tilstoppet dyse eller manglende filament. Sendes også i stille timer.")],
  printer_paused: [t("Printeren er sat på pause"), t("Fx når filamentet løber tør, eller den venter på dig.")],
  filament_low: [t("Filament snart tomt"), t("En rulle i en printer har under din grænse tilbage.")],
  drying_done: [t("Tørring færdig"), t("En rulle er færdig i tørreren.")],
  print_stopped: [t("Print stoppet"), t("Når et print bliver afbrudt uden at fejle.")],
  printer_offline: [t("Printer offline"), t("Når PrintFarm mister forbindelsen til en printer.")],
};

const SERVICES = {
  ntfy: {
    name: "ntfy", badge: t("Anbefalet"), blurb: t("Gratis app til iPhone og Android. Ingen konto, klar på 1 minut."),
    fields: [
      { key: "topic", label: t("Emne (dit hemmelige kanalnavn)"), hint: t("Alle der kender navnet kan læse beskederne, så brug et svært navn. Vi har lavet et til dig.") },
      { key: "server", label: t("Server"), optional: true, placeholder: "https://ntfy.sh", hint: t("Lad stå tom for den gratis ntfy.sh. Har du din egen ntfy-server, skriv adressen her.") },
      { key: "token", label: t("Adgangstoken"), optional: true, secret: true, hint: t("Kun hvis din ntfy-server kræver login.") },
    ],
    steps: (c) => [
      t("Hent appen <b>ntfy</b> i App Store eller Google Play."),
      t("Tryk + i appen og abonnér på emnet <code class=\"copy\">{topic}</code>", { topic: esc(c.topic || "") }),
      t("Tryk <b>Gem og send test</b> herunder. Der skulle komme en besked på telefonen med det samme."),
    ],
  },
  telegram: {
    name: "Telegram", blurb: t("Få beskederne i en Telegram-chat. Kræver en lille bot, som du laver på 2 minutter."),
    fields: [
      { key: "bot_token", label: t("Bot-token"), secret: true, placeholder: "123456789:AA…", hint: t("Skriv til @BotFather i Telegram, send /newbot og kopiér det token, du får.") },
      { key: "chat_id", label: t("Chat-id"), placeholder: "123456789", hint: t("Skriv til @userinfobot for at få dit id. Send derefter en besked til din nye bot, så den må skrive til dig.") },
    ],
  },
  pushover: {
    name: "Pushover", blurb: t("Pålidelig push-app (engangskøb ca. 40 kr). Kan bryde igennem 'Forstyr ikke' ved fejl."),
    fields: [
      { key: "user_key", label: t("User key"), secret: true, hint: t("Står øverst på pushover.net, når du er logget ind.") },
      { key: "app_token", label: t("App-token"), secret: true, hint: t("Opret en app på pushover.net (Create an Application) og kopiér dens token.") },
    ],
  },
  discord: {
    name: "Discord", blurb: t("Beskeder i en Discord-kanal, fx hvis I er flere om printerne."),
    fields: [{ key: "webhook_url", label: t("Webhook-adresse"), secret: true, placeholder: "https://discord.com/api/webhooks/…", hint: t("Kanalindstillinger → Integrationer → Webhooks → Ny webhook → Kopiér URL.") }],
  },
  webhook: {
    name: t("Webhook"), blurb: t("Til Home Assistant, Node-RED og lignende. Vi sender JSON med titel, tekst og hændelse."),
    fields: [{ key: "url", label: t("Adresse"), placeholder: "http://homeassistant.local:8123/api/webhook/printfarm" }],
  },
};

let info = null, chans = [], log = [];

export async function render(main) {
  main.innerHTML = `<div class="page-head"><h1>${t("Beskeder")}</h1></div>
    <p class="lead">${t("Få besked på telefonen, når et print er færdigt eller fejler, så du ikke skal gå og kigge til printerne.")}</p>
    <div id="nbody"><div class="panel empty"><p>${t("Henter…")}</p></div></div>`;
  await load();
}

async function load() {
  const [i, c, l] = await Promise.all([act(() => api("/api/notify/info")), act(() => api("/api/notify/channels")), act(() => api("/api/notify/log?limit=20"))]);
  if (!i || !c) return;
  info = i; chans = c; log = l || [];
  if ($("#nbody")) draw();
}

function serviceCards() {
  return `<div class="service-grid">${Object.entries(SERVICES).map(([k, s]) => `<button class="service" data-new="${k}">
    ${s.badge ? `<span class="pill good">${s.badge}</span>` : ""}<strong>${esc(s.name)}</strong><span>${s.blurb}</span></button>`).join("")}</div>`;
}

function draw() {
  const body = $("#nbody"), st = info.settings;
  body.innerHTML = `
    ${chans.length ? `<section class="panel pad" style="margin-bottom:1.2rem"><div class="panel-head"><h2>${t("Dine modtagere")}</h2><span class="spacer"></span>
      <button class="btn small" id="add">+ ${t("Tilføj")}</button></div>
      ${chans.map((c) => `<div class="todo"><div class="main"><div class="title">${esc(c.name)} <span class="pill">${esc(SERVICES[c.kind]?.name || c.kind)}</span>
        ${c.enabled ? "" : `<span class="pill warn">${t("slået fra")}</span>`}</div>
        <div class="meta">${c.events.map((e) => EVENT_LABEL[e]?.[0] || e).join(" · ") || t("ingen hændelser valgt")}</div></div>
        <button class="btn small" data-test="${c.id}">${t("Send test")}</button><button class="btn small" data-edit="${c.id}">${t("Rediger")}</button></div>`).join("")}</section>`
    : `<section class="panel pad" style="margin-bottom:1.2rem"><div class="panel-head"><h2>${t("Hvor vil du have beskederne?")}</h2></div>
      <p class="hint" style="margin-top:0">${t("Vælg en tjeneste. Er du i tvivl, så tag ntfy: den er gratis og kræver ingen konto.")}</p>${serviceCards()}</section>`}
    <div class="cols">
      <form class="panel pad form" id="ns"><div class="panel-head"><h2>${t("Stille timer")}</h2></div>
        <label class="check"><input type="checkbox" id="qe" ${st.quiet_enabled ? "checked" : ""}><span>${t("Kun fejl om natten")}<small>${t("I det tidsrum sendes kun beskeder om fejlede print og printerfejl.")}</small></span></label>
        <div class="two"><div class="field"><label for="qs">${t("Fra")}</label><input id="qs" type="time" value="${esc(st.quiet_start)}"></div>
          <div class="field"><label for="qend">${t("Til")}</label><input id="qend" type="time" value="${esc(st.quiet_end)}"></div></div>
        <div class="field"><label for="url">${t("PrintFarms adresse")} <span class="hint">(${t("valgfri")})</span></label>
          <input id="url" value="${esc(st.app_url)}" placeholder="${esc(location.origin)}">
          <span class="hint">${t("Så kan du trykke på beskeden og komme direkte til printeren.")} <a href="javascript:void 0" id="use-here">${t("Brug denne adresse")}</a></span></div>
        <div class="btn-row"><span class="spacer"></span><button class="btn primary">${t("Gem")}</button></div></form>
      <section class="panel pad"><div class="panel-head"><h2>${t("Seneste beskeder")}</h2></div>
        ${log.length ? log.map((l) => `<div class="todo"><div class="main"><div class="title">${esc(l.title)}</div>
          <div class="meta">${new Date(l.at * 1000).toLocaleString("da-DK", { dateStyle: "short", timeStyle: "short" })} · ${esc(l.channel_name || "")}
          ${l.ok ? `<span class="pill good">${t("sendt")}</span>` : `<span class="pill bad" title="${esc(l.error || "")}">${t("fejl")}</span> ${esc(l.error || "")}`}</div></div></div>`).join("")
        : `<p class="hint">${t("Ingen beskeder sendt endnu.")}</p>`}</section>
    </div>`;
  body.querySelectorAll("[data-new]").forEach((b) => b.onclick = () => channelForm(b.dataset.new));
  body.querySelector("#add")?.addEventListener("click", () => {
    const m = openModal(`<h2>${t("Tilføj modtager")}</h2>${serviceCards()}<div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${t("Annuller")}</button></div>`, { wide: true });
    m.querySelector("[data-close]").onclick = closeModal;
    m.querySelectorAll("[data-new]").forEach((b) => b.onclick = () => channelForm(b.dataset.new));
  });
  body.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => { const c = chans.find((x) => x.id === +b.dataset.edit); channelForm(c.kind, c); });
  body.querySelectorAll("[data-test]").forEach((b) => b.onclick = async () => {
    b.disabled = true;
    await act(() => api(`/api/notify/channels/${b.dataset.test}/test`, { method: "POST" }), t("Testbesked sendt. Tjek telefonen."));
    b.disabled = false;
    load();
  });
  $("#use-here").onclick = () => $("#url").value = location.origin;
  $("#ns").onsubmit = async (e) => {
    e.preventDefault();
    const r = await act(() => api("/api/notify/settings", { method: "PUT", body: {
      quiet_enabled: $("#qe").checked, quiet_start: $("#qs").value || "22:00", quiet_end: $("#qend").value || "07:00", app_url: $("#url").value.trim() } }), t("Gemt"));
    if (r) load();
  };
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
  const m = openModal(`<h2>${ch ? t("Rediger {name}", { name: ch.name }) : esc(s.name)}</h2>
    ${s.steps ? `<ol class="steps" id="steps">${s.steps(cfg).map((x) => `<li>${x}</li>`).join("")}</ol>` : `<p class="hint">${s.blurb}</p>`}
    <form class="form" id="cf">
      ${s.fields.map((f) => {
        const body = `<div class="field"><label for="f-${f.key}">${f.label}${f.optional ? ` <span class="hint">(${t("valgfri")})</span>` : ""}</label>
          <input id="f-${f.key}" data-key="${f.key}" ${f.optional ? "" : "required"} autocomplete="off" type="${f.secret ? "password" : "text"}" value="${esc(cfg[f.key] || "")}" placeholder="${esc(f.placeholder || "")}">
          ${f.hint ? `<span class="hint">${f.hint}</span>` : ""}</div>`;
        return f.optional && kind === "ntfy" ? "" : body;
      }).join("")}
      ${kind === "ntfy" ? `<details class="more"><summary>${t("Egen ntfy-server")}</summary><div class="form" style="margin-top:.5rem">${s.fields.filter((f) => f.optional).map((f) => `<div class="field"><label for="f-${f.key}">${f.label}</label>
        <input id="f-${f.key}" data-key="${f.key}" autocomplete="off" type="${f.secret ? "password" : "text"}" value="${esc(cfg[f.key] || "")}" placeholder="${esc(f.placeholder || "")}"><span class="hint">${f.hint}</span></div>`).join("")}</div></details>` : ""}
      <div class="field"><label for="cname">${t("Navn")}</label><input id="cname" maxlength="60" value="${esc(ch?.name || (kind === "ntfy" ? t("Min telefon") : s.name))}"></div>
      <div class="field"><label>${t("Send besked når…")}</label>
        ${info.events.map((e) => `<label class="check"><input type="checkbox" data-ev="${e.key}" ${events.has(e.key) ? "checked" : ""}><span>${EVENT_LABEL[e.key]?.[0] || e.key}<small>${EVENT_LABEL[e.key]?.[1] || ""}</small></span></label>`).join("")}</div>
      ${ch ? `<label class="check"><input type="checkbox" id="en" ${ch.enabled ? "checked" : ""}><span>${t("Slået til")}</span></label>` : ""}
      <div class="btn-row">${ch ? `<button type="button" class="btn danger" id="del">${t("Slet")}</button>` : ""}<span class="spacer"></span>
        <button type="button" class="btn" data-close>${t("Annuller")}</button><button class="btn primary">${t("Gem og send test")}</button></div>
    </form>`, { wide: true });
  m.querySelector("[data-close]").onclick = closeModal;
  const topic = m.querySelector("#f-topic");
  if (topic) topic.oninput = () => { m.querySelector("#steps").innerHTML = s.steps({ topic: topic.value }).map((x) => `<li>${x}</li>`).join(""); };
  if (ch) m.querySelector("#del").onclick = async () => {
    closeModal();
    if (await confirmModal(t("Slet {name}?", { name: ch.name }), t("Du får ikke flere beskeder her."), t("Slet"), true)) {
      await act(() => api(`/api/notify/channels/${ch.id}`, { method: "DELETE" }), t("Slettet"));
      load();
    }
  };
  m.querySelector("#cf").onsubmit = async (e) => {
    e.preventDefault();
    const config = {};
    m.querySelectorAll("[data-key]").forEach((i) => { if (i.value.trim()) config[i.dataset.key] = i.value.trim(); });
    const body = { kind, name: m.querySelector("#cname").value.trim(), config,
      events: [...m.querySelectorAll("[data-ev]")].filter((i) => i.checked).map((i) => i.dataset.ev),
      enabled: ch ? m.querySelector("#en").checked : true };
    const r = await act(() => api(ch ? `/api/notify/channels/${ch.id}` : "/api/notify/channels", { method: ch ? "PUT" : "POST", body }));
    if (!r) return;
    closeModal();
    await act(() => api(`/api/notify/channels/${r.id}/test`, { method: "POST" }), t("Gemt. Testbesked sendt, tjek telefonen."));
    load();
  };
}
