// A QR code on a storage place (a shelf, a box, a dry box). Scanning it opens #/place/<id>: the spools there and two
// big buttons, "Take filament out" (into a printer) and "Put filament in". Built on the filament module's own calls
// (load, move), so roles apply as everywhere. Labels come from the same page as the printer labels (printer-qr.js).
import { registerPage } from "./router.js";
import { $, $$, act, api, emptyState, esc, icon } from "./ui.js";
import { t } from "./i18n.js";
import { printersList, store } from "./store.js";
import { statusBadge } from "./printer-ui.js";
import { canRun } from "./role.js";
import { openModal, closeModal, fmtG } from "./modal.js";
import { spoolName, sw } from "./filament-common.js";
import { loadAndConfirm, spoolButton, spoolLine } from "./printer-qr.js";

registerPage({
  id: "place-scan", nav: false, bare: true, order: 27, module: "filament",
  match: /^place\/(\d+)$/,
  render(main, [id]) { return placePage(main, +id); },
});

/** Spools grouped under a small heading each: [[heading, spools], ...] as HTML of tap targets. */
const grouped = (groups) => groups.filter(([, l]) => l.length).map(([h, l]) =>
  `${h ? `<h3>${h}</h3>` : ""}${l.map((s) => spoolButton(s)).join("")}`).join("");

function placePage(main, id) {
  let d = null, failed = "";
  const load = async () => {
    try { d = await api(`/api/scan/places/${id}`); failed = ""; } catch (e) { failed = e.message; }
    draw();
  };
  const draw = () => {
    if (failed) {
      main.innerHTML = `<div class="pq-scan">${emptyState({ art: "search", title: t("Place not found"),
        text: t("The place on this code was deleted. Print a new code from Filament."), actions: `<a class="btn" href="#/">${t("Open Spoolmill")}</a>` })}</div>`;
      return;
    }
    if (!d) { main.innerHTML = `<div class="pq-scan"><span class="spinner"></span></div>`; return; }
    const run = canRun(), name = d.place.name;
    const sub = (s) => s.location.toLowerCase() !== name.toLowerCase() ? s.location.slice(name.length).replace(/^\s*›\s*/, "") : "";
    const inner = [...new Set(d.spools.map(sub))];
    main.innerHTML = `<div class="pq-scan">
      <nav class="pq-top"><a href="#/filament">${icon("back")}${t("Filament")}</a><a href="#/places/labels/${d.place.id}">${icon("qr")}${t("QR code")}</a></nav>
      <header class="pq-head"><span class="ppic ppic-sm ppic-none">${icon("pin")}</span><div class="grow"><h1>${esc(name)}</h1>
        <div class="pq-meta"><span class="faint">${d.spools.length === 1 ? t("1 spool") : t("{n} spools", { n: d.spools.length })} · ${fmtG(d.grams)}</span></div></div></header>
      ${run ? `<div class="pq-big">
        <button class="btn primary xl" id="pq-out" ${d.spools.length ? "" : "disabled"}>${icon("printer")}${t("Take filament out")}</button>
        <button class="btn xl" id="pq-in">${icon("spool")}${t("Put filament in")}</button></div>` : ""}
      <section class="pq-box"><h2>${t("Here now")}</h2>
        ${d.spools.length ? inner.map((k) => `${k ? `<h3 class="pq-sub">${icon("pin")}${esc(k)}</h3>` : ""}` +
          d.spools.filter((s) => sub(s) === k).map((s) => run ? spoolButton(s) : `<div class="pq-spool">${sw(s)}<span class="grow"><strong>${esc(spoolName(s))}</strong>
            <small>${esc(spoolLine(s))}</small></span></div>`).join("")).join("")
          : `<p class="muted">${t("No spools here.")}</p>`}</section>
      ${run ? "" : `<p class="hint pq-note">${t("Your login can look, but not change anything.")}</p>`}
    </div>`;
    $("#pq-out", main)?.addEventListener("click", () => takeOut(d, null, load));
    $("#pq-in", main)?.addEventListener("click", () => putIn(d, load));
    $$("[data-sid]", main).forEach((b) => b.onclick = () => takeOut(d, d.spools.find((s) => s.id === +b.dataset.sid), load));
  };
  draw();
  load();
}

/** Take a spool out of the place and into a printer: which spool (if not tapped already), then which printer. */
function takeOut(d, spool, done) {
  const m = openModal(`<div id="pq-step"></div><div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${t("Cancel")}</button></div>`);
  $("[data-close]", m).onclick = closeModal;
  const step = $("#pq-step", m);
  const pickPrinter = (s) => {
    const ps = printersList();
    step.innerHTML = `<h2>${t("Which printer does {what} go in?", { what: esc(spoolName(s)) })}</h2>
      <div class="pq-pick">${ps.map((p) => `<button class="pq-spool pick" data-pid="${p.id}"><span class="grow"><strong>${esc(p.name)}</strong>
        <small>${esc([p.model, p.group].filter(Boolean).join(" · "))}</small></span>${statusBadge(p)}</button>`).join("")}</div>`;
    $$("[data-pid]", step).forEach((b) => b.onclick = async () => {
      const p = store.printers.get(+b.dataset.pid);
      const f = await act(() => api(`/api/scan/printers/${p.id}/fill`));
      if (!f) return;
      const k = f.kinds.find((x) => [x.pick, ...x.others].some((y) => y.id === s.id));
      const free = f.slots.find((x) => x.slot !== 254 && !x.spool);
      const go = (slot) => loadAndConfirm(m, p, slot, s, [], done, { from: t("Taken from {place}", { place: s.location || d.place.name }) });
      if (f.slots.length <= 1) return go(f.slots[0]?.slot ?? 0);
      // several slots (AMS, tool changer): the one the AMS shows this filament in, else ask
      const guess = k?.slot ?? free?.slot ?? f.slots[0].slot;
      step.innerHTML = `<h2>${t("Which slot in {name}?", { name: esc(p.name) })}</h2><div class="pq-pick">${f.slots.map((x) =>
        `<button class="pq-spool pick${x.slot === guess ? " best" : ""}" data-slot="${x.slot}">${x.spool ? sw(x.spool) : x.ams?.color ? sw(x.ams.color) : sw("transparent")}
          <span class="grow"><strong>${esc(x.label)}</strong><small>${x.spool ? esc(spoolName(x.spool)) : x.ams?.type ? esc(x.ams.type) : t("Empty")}</small></span></button>`).join("")}</div>`;
      $$("[data-slot]", step).forEach((x) => x.onclick = () => go(+x.dataset.slot));
    });
  };
  if (spool) return pickPrinter(spool);
  step.innerHTML = `<h2>${t("Which spool are you taking?")}</h2><div class="pq-pick">${grouped([["", d.spools]])}</div>`;
  $$("[data-sid]", step).forEach((b) => b.onclick = () => pickPrinter(d.spools.find((s) => s.id === +b.dataset.sid)));
}

/** Put a spool here: one from a printer (it comes out of the printer) or from another place. */
function putIn(d, done) {
  const inPrinters = d.elsewhere.filter((s) => s.state === "loaded"), rest = d.elsewhere.filter((s) => s.state !== "loaded");
  const m = openModal(`<h2>${t("Which spool are you putting in {place}?", { place: esc(d.place.name) })}</h2>
    ${d.elsewhere.length > 8 ? `<input id="pq-q" type="search" placeholder="${t("Search colour, material or #number")}" autocomplete="off">` : ""}
    <div class="pq-pick" id="pq-list"></div>
    <div class="btn-row"><span class="spacer"></span><button class="btn" data-close>${t("Cancel")}</button></div>`);
  const draw = (q = "") => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hit = (s) => words.every((w) => `#${s.id} ${spoolName(s)} ${s.brand || ""} ${s.location || ""} ${s.printer_name || ""}`.toLowerCase().includes(w));
    const html = grouped([[t("In a printer"), inPrinters.filter(hit)], [t("Somewhere else"), rest.filter(hit)]]);
    $("#pq-list", m).innerHTML = html || `<p class="muted">${t("No spool matches.")}</p>`;
    $$("[data-sid]", m).forEach((b) => b.onclick = async () => {
      const s = d.elsewhere.find((x) => x.id === +b.dataset.sid);
      const r = await act(() => api("/api/filament/spools/move", { method: "POST", body: { ids: [s.id], location: d.place.name } }));
      if (!r) return;
      m.innerHTML = `<div class="pq-done">${icon("check", "lg")}<h2>${t("{what} is in {place}", { what: esc(spoolName(s)), place: esc(d.place.name) })}</h2>
        <p>${s.state === "loaded" ? t("Taken out of {printer}", { printer: `<b>${esc(s.printer_name)}</b>` }) : s.location ? t("Moved from {place}", { place: `<b>${esc(s.location)}</b>` }) : ""} · #${s.id} · ${fmtG(s.remaining_g)}</p></div>
        <div class="pq-big"><button class="btn primary xl" data-close>${t("Done")}</button></div>`;
      $("[data-close]", m).onclick = closeModal;
      done?.();
    });
  };
  draw();
  $("#pq-q", m)?.addEventListener("input", (e) => draw(e.target.value));
  $("[data-close]", m).onclick = closeModal;
}
