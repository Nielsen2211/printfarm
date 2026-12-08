// "Add printer" in as few clicks as possible:
//   1. printers found on the network are listed, each with at most one field (Bambu: Access Code,
//      Prusa: password) or none at all (Klipper), or a button that asks OctoPrint for a key;
//   2. typing just an IP address works out the printer type by itself;
//   3. picking the type by hand is the fallback.
// Every add tests the connection first and fills in name and model from the printer.
//
//   addPrinterFlow(el, { onAdded(printer), onDone(), compact })
import { FOUND_FIELD, FOUND_HELP, foundNote } from "./brands.js";
import { $, $$, act, api, esc, icon } from "./ui.js";
import { KIND_INFO, t } from "./i18n.js";
import { placements, profile, store } from "./store.js";
import { pictureHtml } from "./pictures.js";

const FIELD = {
  access_code: { label: () => t("Access Code"), placeholder: "12345678", type: "password", help: "bambu", maxlength: 8 },
  password: { label: () => t("Password"), type: "password", help: "prusalink" },
  api_key: { label: () => t("API key"), placeholder: "", type: "password", help: "octoprint" },
};

const HELP = {
  bambu: () => t("On the printer's screen: <b>Settings</b> → <b>LAN Only Mode</b> (under <b>WLAN</b> on P1 and A1). Turn on <b>LAN Only Mode</b> and <b>Developer Mode</b>. The Access Code is on the same screen (8 characters)."),
  prusalink: () => t("On the printer's screen: <b>Settings → Network → PrusaLink</b>. The user is <b>maker</b>; the password is right below."),
  octoprint: () => t("Press the button and choose <b>Allow</b> in the OctoPrint window that opens."),
  moonraker: () => t("Klipper printers usually need no code."),
};

/** A friendly unique name: what the printer calls itself, else brand + model, numbered if taken. */
export function uniqueName(base) {
  const names = new Set([...store.printers.values()].map((p) => p.name.toLowerCase()));
  if (!names.has(base.toLowerCase())) return base;
  let n = 2;
  while (names.has(`${base} ${n}`.toLowerCase())) n++;
  return `${base} ${n}`;
}

function niceName(kind, info = {}, found = {}) {
  const raw = (info.name || found.name || "").trim();
  const model = info.model || found.model || "";
  // factory names: Bambu "3DP-…", Creality "K1C-2A3B" (MAC suffix), or just the model name again
  const generic = !raw || /^3DP-/i.test(raw) || /^(octopi|mainsail|fluidd|prusa|localhost|default)$/i.test(raw)
    || /-[0-9a-f]{4,6}$/i.test(raw) || raw.toLowerCase().replace(/^(elegoo|anycubic|creality)\s*/, "") === model.toLowerCase();
  if (!generic) return uniqueName(raw);
  const brand = KIND_INFO[kind]?.brand ?? { bambu: "Bambu", prusalink: "Prusa", moonraker: "", octoprint: "" }[kind] ?? "";
  const base = model && !["Klipper", "OctoPrint", "Prusa"].includes(model) ? `${brand} ${model}`.trim() : (KIND_INFO[kind]?.label || "Printer");
  return uniqueName(base);
}

/** The numbered steps for getting a printer of this type ready, and a "good to know" line. */
function stepsHtml(info) {
  return `<ol class="prep-steps">${info.steps.map((s) => `<li>${s}</li>`).join("")}</ol>
    ${info.note ? `<p class="hint prep-note">${icon("info")}<span>${info.note}</span></p>` : ""}`;
}

export function addPrinterFlow(el, { onAdded, onDone, onCancel, compact = false } = {}) {
  const st = { found: null, scanning: false, rows: new Map(), manual: null, extra: [], pics: new Map() };
  const key = (f) => f.serial || f.host;

  el.innerHTML = `
    <section class="card pad-lg prep" id="prep">
      <h3>${t("Get the printer ready first")}</h3>
      <p class="muted" style="margin:.25rem 0 .8rem">${t("Most printers need a setting switched on before Spoolmill can talk to them. Pick yours:")}</p>
      <div class="prep-chips">${Object.entries(KIND_INFO).filter(([, i]) => i.steps.length).map(([k, i]) =>
        `<button type="button" class="chip" data-prep="${k}" aria-pressed="false">${esc(i.label)}</button>`).join("")}</div>
      <div id="prep-steps"></div>
    </section>
    <section class="card pad-lg scan-card" id="scan-card" style="margin-top:1rem">
      <div class="row" style="align-items:flex-start;gap:1rem">
        <span class="ti-lg scan-ico">${icon("wifi")}</span>
        <div style="flex:1;min-width:0">
          <div class="row" style="flex-wrap:wrap"><h2 style="flex:1">${t("Printers on your network")} <span id="added-count"></span></h2>
            <button class="btn ghost sm" id="rescan">${icon("search")}${t("Search again")}</button></div>
          <p class="muted" style="margin:.25rem 0 1rem">${t("Turn on the printer and put it on the same network as this computer. Then it shows up here.")}</p>
          <div id="found"></div>
          ${profile() !== "hobby" || placements().length ? `<div class="row" style="margin-top:1rem;flex-wrap:wrap">
            <label for="place" class="label" style="white-space:nowrap">${icon("pin")} ${t("Place new printers in")}</label>
            <input id="place" class="input" style="max-width:240px" maxlength="40" list="places" placeholder="${t("E.g. Workshop (optional)")}">
            <datalist id="places">${placements().map((g) => `<option value="${esc(g)}">`).join("")}</datalist></div>` : ""}
        </div></div>
    </section>
    ${compact ? `<details class="card pad-lg more-ways" style="margin-top:1rem"><summary>${t("Printer not on the list?")}</summary>` : ""}
    <section class="${compact ? "" : "card pad-lg"}" style="margin-top:1rem">
      <h3>${t("Do you know the printer's IP address?")}</h3>
      <p class="muted" style="margin:.25rem 0 .8rem">${t("Type it, and we'll work out which printer it is.")}</p>
      <form class="row" id="idform" style="flex-wrap:wrap"><input id="ip" class="input" style="max-width:280px" placeholder="192.168.1.50" autocomplete="off" spellcheck="false" inputmode="decimal">
        <button class="btn" id="idbtn">${icon("search")}${t("Find the printer")}</button></form>
      <div id="idres" style="margin-top:.8rem"></div>
    </section>
    <details class="${compact ? "sub-more" : "card pad-lg"}" style="margin-top:1rem" id="manual-box">
      <summary style="cursor:pointer;font-weight:650">${t("Choose the printer type myself")}</summary>
      <div id="manual" style="margin-top:1rem"></div>
    </details>
    ${compact ? "</details>" : ""}
    <div class="btn-row" style="margin-top:1.2rem">${onCancel && !compact ? `<button class="btn ghost" id="cancel">${t("Cancel")}</button>` : ""}
      <span class="spacer"></span>${onDone && !compact ? `<button class="btn primary" id="done">${t("Finished")}</button>` : ""}</div>`;

  $$("[data-prep]", el).forEach((b) => b.onclick = () => {
    const on = b.getAttribute("aria-pressed") !== "true";
    $$("[data-prep]", el).forEach((x) => x.setAttribute("aria-pressed", String(on && x === b)));
    $("#prep-steps", el).innerHTML = on ? stepsHtml(KIND_INFO[b.dataset.prep]) : "";
  });
  $("#rescan", el).onclick = () => scan(true);
  if ($("#cancel", el)) $("#cancel", el).onclick = onCancel;
  if ($("#done", el)) $("#done", el).onclick = onDone;
  $("#idform", el).onsubmit = (e) => { e.preventDefault(); identifyHost(); };
  drawManualPick();

  // ---------------------------------------------------------------- found list
  async function scan(force = false) {
    st.scanning = true; drawFound();
    try { st.found = await api(force ? "/api/discover" : "/api/discovered?refresh=1"); }
    catch { st.found = []; }
    if (!force && !st.found.length) { try { st.found = await api("/api/discover"); } catch { st.found = []; } }
    st.scanning = false; drawFound();
  }

  function allRows() {
    const seen = new Set();
    return [...st.extra, ...(st.found || [])].filter((f) => !seen.has(key(f)) && seen.add(key(f)));
  }

  function drawFound() {
    const box = $("#found", el);
    if (!box) return;
    const list = allRows();
    $("#scan-card", el)?.classList.toggle("scanning", st.scanning);
    const added = [...st.rows.values()].filter((r) => r.added).length;
    const cnt = $("#added-count", el);
    if (cnt) cnt.innerHTML = added ? `<span class="badge st-success">${icon("check")}${t("{n} added", { n: added })}</span>` : "";
    if (st.scanning && !list.length) {
      box.innerHTML = `<div class="scan-wait"><span class="scan-bar"><i></i></span>
        <span class="muted">${t("Looking for printers… it takes a few seconds.")}</span></div>`;
      return;
    }
    if (!list.length) {
      box.innerHTML = `<div class="alert info">${icon("info")}<span>${t("We haven't found any printers yet. Check that the printer is on and on the same network, and see above what to switch on. Or type its IP address below.")}</span></div>`;
      return;
    }
    const easy = list.filter((f) => !f.known && !f.needs.length && !rowState(f).added && !foundNote(f));
    const act0 = document.activeElement, focusRow = act0?.closest?.("[data-row]")?.dataset.row, caret = act0?.selectionStart;
    box.innerHTML = `<div class="found">${list.map(rowHtml).join("")}</div>
      ${easy.length > 1 ? `<button class="btn sm" id="addall" style="margin-top:.7rem">${icon("plus")}${t("Add all {n} without a code", { n: easy.length })}</button>` : ""}
      ${st.scanning ? `<div class="row muted" style="margin-top:.6rem"><span class="spinner" style="width:16px;height:16px;border-width:2px"></span>${t("Still searching…")}</div>` : ""}`;
    $$("[data-row]", box).forEach((r) => bindRow(r, list.find((f) => key(f) === r.dataset.row)));
    probePics(box);
    if (focusRow && act0?.matches("input")) {
      const again = $(`[data-row="${CSS.escape(focusRow)}"] input`, box);
      if (again) { again.focus(); try { again.setSelectionRange(caret, caret); } catch {} }
    }
    if ($("#addall", box)) $("#addall", box).onclick = async () => { for (const f of easy) await add(f, {}); };
  }

  const rowState = (f) => st.rows.get(key(f)) || {};
  const setRow = (f, patch) => { st.rows.set(key(f), { ...rowState(f), ...patch }); drawFound(); };

  function rowHtml(f) {
    const rs = rowState(f), info = KIND_INFO[f.kind] || {};
    const title = f.name && !/^3DP-/i.test(f.name) ? f.name : [info.label, f.model && f.model !== info.label ? f.model : ""].filter(Boolean).join(" ");
    const sub = [info.label, f.model, f.host].filter((x, i, a) => x && a.indexOf(x) === i).join(" · ");
    let right = "";
    if (f.known) right = `<span class="tag">${t("Already added")}</span>`;
    else if (rs.added) right = `<span class="badge st-success">${icon("check")}${t("Added")}</span>`;
    else if (rs.busy) right = `<span class="row muted"><span class="spinner" style="width:18px;height:18px;border-width:2px"></span>${esc(rs.busy)}</span>`;
    else if (f.kind === "octoprint") right = `<button class="btn primary sm" data-octo>${icon("check")}${t("Approve in OctoPrint")}</button>`;
    else if (foundNote(f) && !rs.error) right = `<button class="btn sm" data-add>${icon("check")}${t("It's on now")}</button>`;
    else if (!f.needs.length) right = `<button class="btn primary sm" data-add>${icon("plus")}${t("Add")}</button>`;
    const field = !f.known && !rs.added && !rs.busy && f.needs.length && f.kind !== "octoprint" ? (FOUND_FIELD[`${f.kind}.${f.needs[0]}`] || FIELD[f.needs[0]]) : null;
    return `<div class="found-row ${rs.added ? "done" : ""}" data-row="${esc(key(f))}">
      <div class="found-main">${foundPic(f, rs, info)}
        <div style="flex:1;min-width:0"><strong>${esc(rs.added ? rs.added : title)}</strong><div class="hint">${esc(sub)}</div></div>${right}</div>
      ${field ? `<form class="found-field" data-form>
        <input class="input" data-k="${f.needs[0]}" type="${field.type}" ${field.maxlength ? `maxlength="${field.maxlength}"` : ""} placeholder="${esc(field.label())}${field.placeholder ? ` · ${esc(field.placeholder)}` : ""}" autocomplete="off" spellcheck="false" aria-label="${esc(field.label())}" value="${esc(rs.value || "")}">
        <button class="btn primary">${icon("plus")}${t("Add")}</button>
        <button type="button" class="btn ghost sm" data-help>${t("Where do I find it?")}</button></form>` : ""}
      ${foundNote(f) && !rs.added && !rs.error && !f.known ? `<div class="alert warn found-help">${icon("alert")}<span>${foundNote(f)}</span></div>` : ""}
      ${rs.help && (FOUND_HELP[f.kind] || HELP[f.kind]) ? `<div class="hint found-help">${(FOUND_HELP[f.kind] || HELP[f.kind])()}</div>` : ""}
      ${rs.octo ? `<div class="alert info found-help">${icon("info")}<span>${t("We opened OctoPrint in a new tab. Press <b>Allow</b> there and the printer is added by itself.")}
        <a href="${esc(rs.octo)}" target="_blank" rel="noopener">${t("Open OctoPrint again")}</a></span></div>` : ""}
      ${rs.error ? `<div class="alert found-help">${icon("alert")}<div>${esc(rs.error)}${(KIND_INFO[f.kind]?.tips || []).length ? `<ul>${KIND_INFO[f.kind].tips.map((x) => `<li>${x}</li>`).join("")}</ul>` : ""}</div></div>` : ""}
    </div>`;
  }

  // The maker's photo of a found printer, before it is added. The server fetches it the first time
  // (a 404 meanwhile), so a missing picture is asked for again a few times.
  const picUrl = (f) => `/api/pictures/model?model=${encodeURIComponent(f.model || f.name || "")}&kind=${encodeURIComponent(f.kind)}`;
  function foundPic(f, rs, info) {
    if (rs.printer && pictureHtml(rs.printer, "sm")) return pictureHtml(rs.printer, "sm");
    const ico = `<span class="ti">${icon(rs.added ? "check" : info.icon || "printer")}</span>`;
    const pic = st.pics.get(picUrl(f));
    if (pic === "ok") return `<span class="ppic ppic-sm"><img src="${esc(picUrl(f))}" alt="" draggable="false"></span>`;
    if (!f.model || (typeof pic === "number" && pic >= 3) || pic === "wait") return ico;
    return ico + `<img class="pic-probe" data-probe="${esc(picUrl(f))}" src="${esc(picUrl(f))}${pic ? `&try=${pic}` : ""}" alt="" hidden>`;
  }
  function probePics(box) {
    $$("[data-probe]", box).forEach((img) => {
      const url = img.dataset.probe;
      img.onload = () => { st.pics.set(url, "ok"); drawFound(); };
      img.onerror = () => {
        const n = (st.pics.get(url) || 0) + 1;
        st.pics.set(url, "wait");
        setTimeout(() => { st.pics.set(url, n); drawFound(); }, 3000);
      };
    });
  }

  function bindRow(r, f) {
    if (!f) return;
    const form = $("[data-form]", r);
    if (form) {
      const inp = $("input", form);
      inp.oninput = () => { st.rows.set(key(f), { ...rowState(f), value: inp.value }); };
      form.onsubmit = (e) => {
        e.preventDefault();
        const v = inp.value.replace(/\s+/g, "");
        if (!v) { inp.focus(); return; }
        add(f, { [inp.dataset.k]: v });
      };
      $("[data-help]", form).onclick = () => setRow(f, { help: !rowState(f).help });
    }
    if ($("[data-add]", r)) $("[data-add]", r).onclick = () => add(f, {});
    if ($("[data-octo]", r)) $("[data-octo]", r).onclick = () => octo(f);
  }

  async function add(f, extra) {
    const config = { host: f.host, ...(f.serial ? { serial: f.serial } : {}), ...extra };
    setRow(f, { busy: t("Connecting…"), error: null });
    let res;
    try { res = await api("/api/printers/test", { method: "POST", body: { kind: f.kind, config } }); }
    catch (e) { res = { ok: false, error: e.message }; }
    if (!res.ok) { setRow(f, { busy: null, error: res.error || t("Couldn't connect") }); return; }
    const info = res.info || {};
    const body = { name: niceName(f.kind, info, f), kind: f.kind, model: info.model || (["Klipper", "OctoPrint", "Prusa"].includes(f.model) ? "" : f.model) || "",
      group: ($("#place", el)?.value || "").trim(), position: store.printers.size, config };
    try {
      const p = await api("/api/printers", { method: "POST", body });
      store.printers.set(p.id, p);
      setRow(f, { busy: null, added: p.name, printer: p });
      onAdded?.(p);
    } catch (e) { setRow(f, { busy: null, error: e.message }); }
  }

  async function octo(f) {
    let s;
    try { s = await api("/api/octoprint/authorize", { method: "POST", body: { host: f.host } }); }
    catch (e) {
      // no one-click support: fall back to typing the API key
      f.needs = ["api_key"];
      f.kind = "octoprint";
      setRow(f, { error: e.message });
      return;
    }
    window.open(s.auth_dialog, "_blank", "noopener");
    setRow(f, { busy: t("Waiting for you to press Allow…"), octo: s.auth_dialog });
    for (let i = 0; i < 200; i++) {
      await new Promise((r) => setTimeout(r, 1000));
      let r;
      try { r = await api(`/api/octoprint/authorize/${s.id}`); } catch { continue; }
      if (r.status === "granted") { setRow(f, { octo: null }); return add(f, { api_key: r.api_key }); }
      if (r.status !== "pending") {
        setRow(f, { busy: null, octo: null, error: r.status === "denied" ? t("OctoPrint said no. Try again and press Allow.") : t("It took too long. Try again.") });
        return;
      }
    }
  }

  // ---------------------------------------------------------------- type an IP
  async function identifyHost() {
    const host = $("#ip", el).value.trim();
    const res = $("#idres", el);
    if (!host) { $("#ip", el).focus(); return; }
    res.innerHTML = `<div class="row muted"><span class="spinner"></span>${t("Checking {host}…", { host: esc(host) })}</div>`;
    $("#idbtn", el).disabled = true;
    try {
      const f = await api("/api/printers/identify", { method: "POST", body: { host } });
      st.extra = [f, ...st.extra.filter((x) => key(x) !== key(f))];
      res.innerHTML = `<div class="alert ok">${icon("check")}<span>${t("Found: {kind}. It's now at the top of the list.", { kind: esc(KIND_INFO[f.kind]?.label || f.kind) })}</span></div>`;
      drawFound();
      $(`[data-row="${CSS.escape(key(f))}"] input`, el)?.focus();
    } catch (e) {
      res.innerHTML = `<div class="alert warn">${icon("alert")}<span>${esc(e.message)} ${t("You can also choose the printer type yourself below.")}</span></div>`;
      $("#manual-box", el).open = true;
    }
    $("#idbtn", el).disabled = false;
  }

  // ---------------------------------------------------------------- manual
  // The brand's own logo (sources and licences in static/brand-logos/README.md), a plain
  // letter when there is no logo we may use, else the type's icon.
  function brandMark(i) {
    if (i.logo) return `<span class="choice-icon brand-logo${i.wideLogo ? " wide" : ""}"><img src="/static/brand-logos/${i.logo}" alt="" loading="lazy"></span>`;
    if (i.mono) return `<span class="choice-icon brand-logo brand-mono" aria-hidden="true">${esc(i.mono)}</span>`;
    return `<span class="choice-icon">${icon(i.icon)}</span>`;
  }

  function drawManualPick() {
    $("#manual", el).innerHTML = `<div class="choices">${Object.entries(KIND_INFO).map(([k, i]) => `
      <button class="choice" data-kind="${k}">${brandMark(i)}<strong>${esc(i.label)}</strong><p>${esc(i.examples)}</p></button>`).join("")}</div>
      <p class="faint brand-tm">${t("The names and logos belong to their owners and only show which printers Spoolmill works with.")}
        <a href="https://octoprint.org" target="_blank" rel="noopener">${t("OctoPrint is a registered trademark.")}</a></p>`;
    $$("[data-kind]", el).forEach((b) => b.onclick = () => drawManual(b.dataset.kind));
  }

  function drawManual(kind) {
    const info = KIND_INFO[kind];
    const box = $("#manual", el);
    box.innerHTML = `<button class="btn ghost sm" id="mback" style="margin-bottom:.8rem">${icon("back")}${t("Other types")}</button>
      <div class="two" style="grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:1.4rem">
      <form class="form" id="mf" novalidate>
        <h3>${esc(info.label)}</h3>
        ${info.fields.map((f) => `<div class="field"><label for="m-${f.key}">${esc(f.label)}${f.required ? "" : ` <span class="faint">(${t("optional")})</span>`}</label>
          <div class="row"><input id="m-${f.key}" data-key="${f.key}" type="${f.secret ? "password" : f.type || "text"}" ${f.required ? "required" : ""} autocomplete="off" spellcheck="false"
            value="${esc(f.default ?? "")}" placeholder="${esc(f.placeholder || "")}">
          ${kind === "octoprint" && f.key === "api_key" ? `<button type="button" class="btn sm" id="m-octo">${t("Fetch automatically")}</button>` : ""}</div>
          ${f.hint ? `<span class="hint">${f.hint}</span>` : ""}</div>`).join("")}
        <div class="field"><label for="m-name">${t("Name")}</label><input id="m-name" maxlength="60" placeholder="${esc(uniqueName(info.label))}">
          <span class="hint">${t("Leave the field empty and we'll use the printer's own name.")}</span></div>
        <div id="mtest"></div>
        <div class="btn-row end"><button class="btn primary">${icon("wifi")}${t("Connect and add")}</button></div>
      </form>
      ${info.steps.length ? `<aside class="card" style="background:var(--bg-2);box-shadow:none"><h3 style="margin-bottom:.7rem">${icon("info")} ${t("Get the printer ready")}</h3>
        ${stepsHtml(info)}</aside>` : "<div></div>"}</div>`;
    $("#mback", box).onclick = drawManualPick;
    const cfg = () => Object.fromEntries($$("[data-key]", box).filter((i) => i.value.trim() !== "").map((i) => [i.dataset.key, i.type === "number" ? Number(i.value) : i.value.trim()]));
    if ($("#m-octo", box)) $("#m-octo", box).onclick = async () => {
      const host = $("#m-host", box).value.trim();
      if (!host) { $("#m-host", box).focus(); return; }
      const s = await act(() => api("/api/octoprint/authorize", { method: "POST", body: { host } }));
      if (!s?.id) return;
      window.open(s.auth_dialog, "_blank", "noopener");
      $("#mtest", box).innerHTML = `<div class="test-box"><span class="spinner"></span>${t("Press Allow in OctoPrint…")}</div>`;
      for (let i = 0; i < 200; i++) {
        await new Promise((r) => setTimeout(r, 1000));
        const r = await api(`/api/octoprint/authorize/${s.id}`).catch(() => null);
        if (r?.status === "granted") { $("#m-api_key", box).value = r.api_key; $("#mtest", box).innerHTML = ""; return; }
        if (r && r.status !== "pending") { $("#mtest", box).innerHTML = `<div class="test-box err">${icon("alert")}${t("Not approved")}</div>`; return; }
      }
    };
    $("#mf", box).onsubmit = async (e) => {
      e.preventDefault();
      if (!e.target.reportValidity()) return;
      const config = cfg();
      const tb = $("#mtest", box);
      tb.innerHTML = `<div class="test-box"><span class="spinner"></span><div>${t("Connecting to the printer…")}<div class="hint">${t("It can take up to 10 seconds.")}</div></div></div>`;
      let r;
      try { r = await api("/api/printers/test", { method: "POST", body: { kind, config } }); } catch (err) { r = { ok: false, error: err.message }; }
      const save = async () => {
        const info2 = r.info || {};
        const body = { name: $("#m-name", box).value.trim() || niceName(kind, info2, {}), kind, model: info2.model || "",
          group: ($("#place", el)?.value || "").trim(), position: store.printers.size, config };
        const p = await act(() => api("/api/printers", { method: "POST", body }), t("{name} was added", { name: body.name }));
        if (p?.id) {
          store.printers.set(p.id, p);
          st.extra.unshift({ kind, host: config.host || p.name, serial: config.serial, name: p.name, model: p.model, needs: [], known: true });
          st.rows.set(config.serial || config.host || p.name, { added: p.name });
          drawFound(); drawManualPick(); $("#manual-box", el).open = false;
          onAdded?.(p);
        }
      };
      if (r.ok) { tb.innerHTML = `<div class="test-box ok">${icon("check")}${t("Connected!")}</div>`; await save(); return; }
      tb.innerHTML = `<div class="test-box err">${icon("alert")}<div>${esc(r.error || t("Couldn't connect"))}
        ${info.tips.length ? `<ul>${info.tips.map((x) => `<li>${x}</li>`).join("")}</ul>` : ""}
        <div class="btn-row" style="margin-top:.7rem"><button type="button" class="btn sm ghost" id="anyway">${t("Add anyway")}</button></div></div></div>`;
      $("#anyway", tb).onclick = save;
    };
  }

  scan(false);
}
