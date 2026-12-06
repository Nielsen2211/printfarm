// "Address on your network" card (Settings → Access): printfarm.local instead of an IP address.
import "./lang/da/getting-started.js";
import { $, act, api, esc, icon } from "./ui.js";
import { t } from "./i18n.js";

export function mountLocalName(el) {
  let alive = true;
  const draw = async () => {
    const [st, remote] = await Promise.all([api("/api/localname").catch(() => null), api("/api/auth/remote").catch(() => null)]);
    if (!alive || !st) return;
    const ip = remote?.lan?.[0];
    let line;
    if (!st.enabled) line = `<p class="muted">${t("Off.")}</p>`;
    else if (st.status === "on" && st.url) line = `<div class="url-row"><code>${esc(st.url)}</code>
        <a class="btn sm" href="${esc(st.url)}" target="_blank" rel="noopener">${icon("globe")}${t("Open")}</a></div>
      ${st.taken ? `<p class="hint">${t("Another device already uses {name}, so PrintFarm took {host}.", { name: `<b>${esc(st.name)}.local</b>`, host: `<b>${esc(st.host)}</b>` })}</p>` : ""}
      ${ip ? `<p class="hint">${t("If a phone cannot open it, use the IP address: {ip}", { ip: `<b>${esc(ip)}</b>` })}</p>` : ""}`;
    else if (st.status === "starting") line = `<p class="muted">${t("Starting …")}</p>`;
    else line = `<div class="alert info">${icon("info")}<span>${t("Not available here: {why}. Use the IP address instead.", { why: esc(st.error || st.status) })}${ip ? ` <b>${esc(ip)}</b>` : ""}</span></div>`;
    el.innerHTML = `<div class="row" style="gap:1rem;align-items:flex-start"><span class="big-ico">${icon("wifi")}</span>
      <div style="flex:1"><h2>${t("Address on your network")}</h2>
      <p class="muted" style="margin:.3rem 0 .8rem">${t("Open PrintFarm with an easy name instead of an IP address. Works on iPhone, Mac, Windows, Linux and most Android phones.")}</p>
      ${line}
      <div class="form" style="margin-top:1rem"><div class="two">
        <div class="field"><label for="ln-name">${t("Name")}</label>
          <div class="row" style="gap:.4rem;align-items:center"><input id="ln-name" value="${esc(st.name)}" maxlength="63" autocomplete="off" spellcheck="false"><span class="muted">.local</span></div></div>
        <label class="toggle-row" style="align-self:end"><span class="switch"><input type="checkbox" id="ln-on" ${st.enabled ? "checked" : ""}><span></span></span>${t("Use the easy address")}</label>
      </div><div class="btn-row"><button class="btn sm" id="ln-save">${t("Save name")}</button></div></div></div></div>`;
    const save = async () => {
      const r = await act(() => api("/api/localname", { method: "PUT", body: { enabled: $("#ln-on", el).checked, name: $("#ln-name", el).value } }));
      if (r) draw();
    };
    $("#ln-save", el).onclick = save;
    $("#ln-on", el).onchange = save;
  };
  draw();
  return () => { alive = false; };
}
