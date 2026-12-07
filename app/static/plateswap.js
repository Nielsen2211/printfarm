// Automatic plate changers (SwapMod, PlateCycler, 3D-Printomat, push-off, Klipper macro): set-up dialog and status in the
// printer drawer, a line on the printer card and a dashboard to-do when a changer runs out of plates. API: /api/plateswap/...
import "./lang/da/plateswap.js";
import { t } from "./i18n.js";
import { $, $$, act, api, confirmModal, esc, icon } from "./ui.js";
import { store, subscribe } from "./store.js";
import { registerDashboardSection, registerPrinterCardNote, registerPrinterSection } from "./extensions.js";
import { closeModal, openModal } from "./modal.js";
import { EVENT_LABEL } from "./pages/notify.js";

EVENT_LABEL.plates_empty = [t("Plate changer is empty"), t("When a plate changer has used all its plates and the printer waits.")];
EVENT_LABEL.plate_swap_failed = [t("Plate swap failed"), t("When the plate changer did not run. Also sent in quiet hours.")];

const ABOUT = {
  swapmod: t("Swaps the build plate from a stack. The swap code goes in the slicer's end G-code."),
  platecycler: t("Chitu's plate cycler. Uses its own end G-code in Bambu Studio or OrcaSlicer."),
  printomat: t("Pushes the print off and takes a fresh bed. Uses its own end G-code."),
  autofarm3d: t("Pushes finished parts off the plate. The same plate is used again."),
  pushoff: t("End G-code that pushes the part off with the print head. The same plate is used again."),
  klipper_macro: t("A Klipper macro that runs your changer. PrintFarm sends it after each good print."),
  other: t("Any other changer whose swap code is in the print file."),
};

let devices = null;
const loadDevices = async () => (devices ||= await api("/api/plateswap/devices"));

/** Little stack of plates: filled = empty plates waiting, grey = used. */
function stack(sw) {
  if (!sw.capacity) return "";
  const n = Math.min(sw.capacity, 12);
  const left = Math.min(sw.plates_left ?? 0, n);
  return `<span class="ps-stack" aria-hidden="true">${Array.from({ length: n }, (_, i) => `<i class="${i < n - left ? "used" : ""}"></i>`).reverse().join("")}</span>`;
}

const platesText = (sw) => !sw.capacity ? t("No plate limit: the plate is used again")
  : sw.plates_left === 1 ? t("1 of {n} empty plates left", { n: sw.capacity }) : t("{left} of {n} empty plates left", { left: sw.plates_left, n: sw.capacity });

async function refill(pid, name) {
  if (await act(() => api(`/api/plateswap/printers/${pid}/refill`, { method: "POST", body: {} }), t("{name} has fresh plates", { name }))) {
    // the printer view updates live; nothing else to do
  }
}

// ---------------------------------------------------------------- set-up dialog
export async function setupChanger(p) {
  const devs = await act(loadDevices);
  if (!devs) return;
  const cur = p.plate_swap ? await api(`/api/plateswap/printers/${p.id}`).catch(() => null) : null;
  const canGcode = p.capabilities.includes("gcode");
  let dev = cur?.device || (p.kind === "moonraker" ? "klipper_macro" : "swapmod");
  const box = openModal(`<h2>${icon("swap")} ${t("Plate changer on {name}", { name: esc(p.name) })}</h2>
    <p class="muted">${t("With a plate changer the queue does not wait for you: after a good print the plate is swapped and the next print starts, all night.")}</p>
    <div class="choices ps-devices" id="devs">${devs.map((d) => `<button type="button" class="choice" data-dev="${d.key}" aria-pressed="${d.key === dev}">
      <span class="choice-icon">${icon("swap")}</span><strong>${esc(t(d.label))}</strong><p>${esc(ABOUT[d.key] || "")}${d.printers ? `<br><span class="faint">${esc(t(d.printers))}</span>` : ""}</p>
      <span class="check">${icon("check")}</span></button>`).join("")}</div>
    <form class="form" id="psf" style="margin-top:1rem" novalidate><div id="psfields"></div>
      <div class="btn-row">${cur ? `<button type="button" class="btn danger-ghost" id="psdel">${icon("trash")}${t("Remove")}</button>` : ""}<span class="spacer"></span>
        <button type="button" class="btn ghost" data-x>${t("Cancel")}</button><button class="btn primary" type="submit">${t("Save")}</button></div></form>`, { wide: true });
  const fields = () => {
    const d = devs.find((x) => x.key === dev);
    const same = cur && cur.device === dev;
    const cap = same ? cur.capacity : d.capacity;
    const command = d.method === "command";
    $("#psfields", box).innerHTML = `
      <ol class="ps-steps">${command ? `
        <li>${t("Make a macro in Klipper that runs the changer, for example <code>[gcode_macro SWAP_PLATE]</code>.")}</li>
        <li>${t("Type its name below. PrintFarm runs it after every good print and waits until it is done.")}</li>`
      : `<li>${t("Put the changer's end G-code in the printer profile in your slicer, as the maker describes.")}</li>
        <li>${t("Slice and add files to the queue as usual.")}</li>
        <li>${t("When a print finishes well, PrintFarm marks the plate as clear and starts the next one.")}</li>`}
        <li>${t("After a failed print it stops and waits for you, so nothing is printed on top of a mess.")}</li></ol>
      ${command && !canGcode ? `<div class="alert warn">${icon("alert")}<span>${t("This printer can not receive commands from PrintFarm. Choose a changer that uses end G-code.")}</span></div>` : ""}
      ${command ? `<div class="field"><label for="pscmd">${t("Macro or G-code")}</label><textarea id="pscmd" rows="2" class="ps-code">${esc(same && cur.command ? cur.command : d.command || "")}</textarea></div>` : ""}
      <div class="two">
        <div class="field"><label for="pscap">${t("Empty plates in the changer")}</label><input id="pscap" type="number" min="0" max="500" value="${cap}">
          <span class="hint">${t("Not counting the one on the printer. 0 means no limit: the same plate is used again.")}</span></div>
        <div class="field"><label for="pswait">${t("Wait after the swap (seconds)")}</label><input id="pswait" type="number" min="0" max="3600" value="${same ? cur.wait_s : d.wait_s}">
          <span class="hint">${t("A short pause before the next print starts.")}</span></div></div>
      ${cur ? `<label class="row" style="cursor:pointer"><span class="switch"><input type="checkbox" id="pson" ${cur.enabled ? "checked" : ""}><span></span></span>${t("Swap plates automatically")}</label>` : ""}`;
  };
  fields();
  $$("[data-dev]", box).forEach((b) => b.onclick = () => {
    dev = b.dataset.dev;
    $$("[data-dev]", box).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    fields();
  });
  $("[data-x]", box).onclick = closeModal;
  $("#psdel", box)?.addEventListener("click", async () => {
    if (!(await confirmModal(t("Remove the plate changer?"), t("{name} goes back to waiting for you to clear the plate after each print.", { name: p.name }), t("Remove"), true))) return;
    if (await act(() => api(`/api/plateswap/printers/${p.id}`, { method: "DELETE" }), t("Removed"))) closeModal();
  });
  $("#psf", box).onsubmit = async (e) => {
    e.preventDefault();
    const body = { device: dev, capacity: Number($("#pscap", box).value || 0), wait_s: Number($("#pswait", box).value || 0),
      command: $("#pscmd", box)?.value || "", enabled: $("#pson", box) ? $("#pson", box).checked : true };
    if (await act(() => api(`/api/plateswap/printers/${p.id}`, { method: "PUT", body }), t("Saved"))) closeModal();
  };
}

// ---------------------------------------------------------------- printer drawer
registerPrinterSection({
  id: "plateswap", order: 25, module: "plateswap",
  render(p) {
    const sw = p.plate_swap;
    if (!sw) return "";
    const empty = sw.capacity && sw.plates_left === 0;
    return `<div class="dsec"><h3>${t("Plate changer")} · ${esc(t(sw.device_label))}</h3>
      ${sw.last_error ? `<div class="alert" style="margin-bottom:.7rem">${icon("alert")}<span>${t("The last swap failed: {error}", { error: esc(sw.last_error) })}</span></div>` : ""}
      ${empty ? `<div class="alert warn" style="margin-bottom:.7rem">${icon("alert")}<span>${t("Out of empty plates. Take the finished plates out, load clean ones and press Refilled.")}</span></div>` : ""}
      ${sw.swapping ? `<p class="row" style="margin:0 0 .7rem"><span class="spinner" style="width:16px;height:16px;border-width:2px"></span>${t("Swapping the plate…")}</p>` : ""}
      <div class="row" style="gap:.8rem;margin-bottom:.8rem">${stack(sw)}<span class="muted">${esc(platesText(sw))}</span></div>
      ${sw.swaps_total ? `<p class="faint" style="margin:0 0 .7rem">${sw.swaps_total === 1 ? t("1 plate swapped so far") : t("{n} plates swapped so far", { n: sw.swaps_total })}</p>` : ""}
      <div class="btn-row">${sw.capacity ? `<button class="btn sm ${empty ? "success" : ""}" data-ps-refill>${icon("check")}${t("Refilled")}</button>` : ""}
        <button class="btn sm ghost" data-ps-setup>${icon("settings")}${t("Settings")}</button></div></div>`;
  },
  bind(el, p) {
    $("[data-ps-setup]", el)?.addEventListener("click", () => setupChanger(p));
    $("[data-ps-refill]", el)?.addEventListener("click", () => refill(p.id, p.name));
  },
});

// no plate changer yet: one small button in the "Printer" section
registerPrinterSection({
  id: "plateswap-setup", order: 25, module: "plateswap", slot: "actions",
  render(p) {
    if (p.plate_swap || !p.capabilities.includes("print")) return "";
    return `<button class="btn sm ghost" data-ps-new title="${esc(t("Has this printer got an automatic plate changer, like SwapMod or PlateCycler? Then the queue can keep printing all night."))}">${icon("swap")}${t("Plate changer")}</button>`;
  },
  bind(el, p) { $("[data-ps-new]", el)?.addEventListener("click", () => setupChanger(p)); },
});

// ---------------------------------------------------------------- printer card
registerPrinterCardNote({
  id: "plateswap", order: 3, module: "plateswap",
  render(p) {
    const sw = p.plate_swap;
    if (!sw) return "";
    if (sw.last_error) return `<div class="q-cardnext m-note err">${icon("swap")}<span><b>${t("Plate swap failed")}</b></span></div>`;
    if (sw.capacity && sw.plates_left === 0) return `<div class="q-cardnext m-note warn">${icon("swap")}<span><b>${t("Out of empty plates")}</b> · ${t("refill the changer")}</span></div>`;
    if (sw.swapping) return `<div class="q-cardnext m-note">${icon("swap")}<span>${t("Swapping the plate…")}</span></div>`;
    return "";
  },
});

// ---------------------------------------------------------------- dashboard
registerDashboardSection({
  id: "plateswap", order: 16, module: "plateswap",
  render(el) {
    let last = "";
    const draw = () => {
      if (!el.isConnected) return;
      const ps = [...store.printers.values()].filter((p) => p.plate_swap && (p.plate_swap.last_error || (p.plate_swap.capacity && p.plate_swap.plates_left === 0)));
      const key = JSON.stringify(ps.map((p) => [p.id, p.plate_swap.last_error, p.plate_swap.plates_left]));
      if (key === last) return;
      last = key;
      if (!ps.length) { el.innerHTML = ""; return; }
      el.innerHTML = `<div class="section-head"><h2>${icon("swap")} ${t("Plate changers")}</h2><span class="meta">${ps.length}</span></div>
        <div class="panel todo">${ps.map((p) => p.plate_swap.last_error
          ? `<div class="todo-item st-failed"><span class="ti">${icon("alert")}</span><div class="txt" data-open-p="${p.id}"><strong>${t("Plate swap failed on {name}", { name: esc(p.name) })}</strong>
              <span>${esc(p.plate_swap.last_error)}</span></div><button class="btn sm" data-open-p="${p.id}">${t("Open")}</button></div>`
          : `<div class="todo-item st-paused"><span class="ti">${icon("swap")}</span><div class="txt" data-open-p="${p.id}"><strong>${t("Load clean plates in {name}", { name: esc(p.name) })}</strong>
              <span>${t("The changer is empty, so the printer waits.")}</span></div><button class="btn sm success" data-refill="${p.id}">${icon("check")}${t("Refilled")}</button></div>`).join("")}</div>`;
      $$("[data-refill]", el).forEach((b) => b.onclick = () => refill(+b.dataset.refill, store.printers.get(+b.dataset.refill)?.name || ""));
      $$("[data-open-p]", el).forEach((b) => b.onclick = () => import("./printer-ui.js").then((m) => m.openPrinter(+b.dataset.openP)));
    };
    draw();
    return subscribe(draw);
  },
});
