// File library page (#/library): upload, browse and send files to the queue.
import { registerPage } from "../router.js";
import { t } from "../i18n.js";
import { $, act, api, confirmModal, deferWhileTouching, emptyState, esc, fmtDur, icon, pageHead, toast } from "../ui.js";
import { facts, fmtAt, fmtGrams, live, openModal, swatches } from "../queue-common.js";
import { addDialog, printNowDialog } from "./queue.js";

const view = { q: "", folder: null };
const ACCEPT = ".gcode,.3mf,.gco,.bgcode";

registerPage({
  id: "library", title: "Bibliotek", icon: "box", order: 22, module: "queue",
  match: /^library$/,
  render(main) {
    main.innerHTML = pageHead(t("Bibliotek"), t("Dine printfiler. Træk filer ind hvor som helst på siden."),
      `<label class="btn primary" for="lib-file">${icon("upload")}${t("Upload filer")}</label>`) + `
      <input type="file" id="lib-file" multiple accept="${ACCEPT}" hidden>
      <div id="lib-up"></div>
      <div class="q-lib-tools"><div class="field"><input id="lib-q" type="search" placeholder="${t("Søg efter navn eller note…")}" value="${esc(view.q)}"></div>
        <div class="btn-row" id="lib-folders"></div></div>
      <div id="lib-body"><div class="empty"><span class="spinner"></span></div></div>`;
    const load = deferWhileTouching(async () => {
      const qs = new URLSearchParams();
      if (view.q) qs.set("q", view.q);
      if (view.folder != null) qs.set("folder", view.folder);
      let files, folders, total;
      try {
        [files, folders, total] = await Promise.all([api(`/api/library/files?${qs}`), api("/api/library/folders"),
          view.folder != null || view.q ? api("/api/library/files").then((x) => x.length) : null]);
      } catch (e) { return toast(e.message, "err"); }
      if (!$("#lib-body")) return;
      $("#lib-folders").innerHTML = folders.length ? [[null, t("Alle")], ...folders.map((f) => [f, f])].map(([v, label]) =>
        `<button class="chip" data-f="${esc(v ?? "")}" data-all="${v == null}" aria-pressed="${view.folder === v}">${esc(label)}</button>`).join("") : "";
      $("#lib-folders").querySelectorAll(".chip").forEach((c) => c.onclick = () => { view.folder = c.dataset.all === "true" ? null : c.dataset.f; load(); });
      if (!(total ?? files.length)) {
        $("#lib-body").innerHTML = `<label class="drop q-bigdrop" for="lib-file">${icon("upload", "lg")}<strong>${t("Træk dine printfiler hertil")}</strong>
          <span>${t("eller klik for at vælge. PrintFarm tager .gcode og .3mf fra Bambu Studio, OrcaSlicer, PrusaSlicer og Cura og læser selv printtid, filament og billede.")}</span></label>`;
        return;
      }
      $("#lib-body").innerHTML = files.length ? `<div class="q-lib-grid">${files.map(card).join("")}</div>`
        : `<div class="panel">${emptyState({ art: "search", title: t("Ingen filer matcher"), actions: `<button class="btn ghost" id="lib-reset">${t("Vis alle")}</button>` })}</div>`;
      $("#lib-reset")?.addEventListener("click", () => { view.q = ""; view.folder = null; $("#lib-q").value = ""; load(); });
      $("#lib-body").querySelectorAll(".q-lib-card").forEach((c) => c.onclick = () => fileDialog(+c.dataset.id, load));
    });
    $("#lib-file").onchange = (e) => { uploadFiles([...e.target.files], load); e.target.value = ""; };
    let timer;
    $("#lib-q").oninput = (e) => { clearTimeout(timer); timer = setTimeout(() => { view.q = e.target.value; load(); }, 200); };
    const offDrop = pageDrop((files) => uploadFiles(files, load));
    load();
    const offLive = live(load, { printersEvery: 60000 });
    return () => { offDrop(); offLive(); };
  },
});

function card(f) {
  const tags = [];
  if (!f.sliced) tags.push(`<span class="badge st-paused">${t("Ikke slicet")}</span>`);
  if (f.plates.length > 1) tags.push(`<span class="tag">${f.plates.length} ${t("plader")}</span>`);
  if (f.printer_model) tags.push(`<span class="tag">${esc(f.printer_model)}</span>`);
  if (f.print_count) tags.push(`<span class="tag">${t("printet")} ${f.print_count}×</span>`);
  return `<button class="q-lib-card" data-id="${f.id}">
    <div class="pic">${f.thumbnail_url ? `<img src="${esc(f.thumbnail_url)}" alt="" loading="lazy">` : icon("box", "lg")}</div>
    <div class="body"><strong title="${esc(f.name)}">${esc(f.name)}</strong>
      <div class="q-meta">${facts(f).join("")}</div><div class="q-tags">${tags.join("")}</div></div></button>`;
}

// ---------------------------------------------------------------- upload
function pageDrop(onFiles) {
  let depth = 0;
  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  const enter = (e) => { if (!hasFiles(e)) return; depth++; document.body.classList.add("q-dragging"); };
  const leave = () => { if (--depth <= 0) { depth = 0; document.body.classList.remove("q-dragging"); } };
  const over = (e) => { if (hasFiles(e)) e.preventDefault(); };
  const drop = (e) => {
    depth = 0; document.body.classList.remove("q-dragging");
    if (!hasFiles(e)) return;
    e.preventDefault();
    onFiles([...e.dataTransfer.files]);
  };
  window.addEventListener("dragenter", enter); window.addEventListener("dragleave", leave);
  window.addEventListener("dragover", over); window.addEventListener("drop", drop);
  return () => {
    window.removeEventListener("dragenter", enter); window.removeEventListener("dragleave", leave);
    window.removeEventListener("dragover", over); window.removeEventListener("drop", drop);
    document.body.classList.remove("q-dragging");
  };
}

function uploadFiles(files, done) {
  files = files.filter((f) => /\.(gcode|3mf|gco|bgcode)$/i.test(f.name));
  if (!files.length) return toast(t("Vælg .gcode- eller .3mf-filer"), "err");
  const box = $("#lib-up");
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  if (view.folder) fd.append("folder", view.folder);
  box.innerHTML = `<div class="card q-upload"><span>${t("Uploader {n} fil(er)…", { n: files.length })}</span><div class="bar"><i style="width:0%"></i></div><span id="up-pct">0%</span></div>`;
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/library/files");
  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable || !box.isConnected) return;
    const p = Math.round((e.loaded / e.total) * 100);
    box.querySelector(".bar i").style.width = p + "%";
    box.querySelector("#up-pct").textContent = p < 100 ? p + "%" : t("Læser filerne…");
  };
  xhr.onload = () => {
    box.innerHTML = "";
    let body = null;
    try { body = JSON.parse(xhr.responseText); } catch {}
    if (xhr.status >= 400) return toast(body?.detail || t("Upload fejlede"), "err");
    const dup = body.filter((f) => f.duplicate).length;
    toast(dup ? t("{n} fil(er) tilføjet, {d} fandtes allerede", { n: body.length - dup, d: dup }) : t("{n} fil(er) tilføjet", { n: body.length }), "ok");
    done && done();
    if (body.length === 1) fileDialog(body[0].id, done);
  };
  xhr.onerror = () => { box.innerHTML = ""; toast(t("Upload fejlede"), "err"); };
  xhr.send(fd);
}

// ---------------------------------------------------------------- details
async function fileDialog(id, reload) {
  const f = await act(() => api(`/api/library/files/${id}`));
  if (!f) return;
  const plates = f.plates.length > 1 ? `<h3 class="q-h3">${t("Plader")}</h3><dl class="kv">${f.plates.map((p) =>
    `<dt>${t("Plade")} ${p.index}</dt><dd>${[p.est_time_s ? fmtDur(p.est_time_s) : "", p.filament_g ? fmtGrams(p.filament_g) : ""].filter(Boolean).join(" · ") || "–"}</dd>`).join("")}</dl>` : "";
  const fil = (f.plates[0]?.filaments || []).length ? `<dt>${t("Filament")}</dt><dd>${f.plates[0].filaments.map((x) =>
    `${swatches([x.color].filter(Boolean))}${esc(x.type)}${x.grams ? ` ${fmtGrams(x.grams)}` : ""}`).join("<br>")}</dd>` : "";
  const { el, close } = openModal(`
    <div class="q-file-head"><div class="pic">${f.thumbnail_url ? `<img src="${esc(f.thumbnail_url)}" alt="">` : icon("box", "lg")}</div>
      <div><h2>${esc(f.name)}</h2><div class="hint" style="word-break:break-all">${esc(f.filename)}</div>
        ${!f.sliced ? `<div class="alert warn" style="margin-top:.7rem">${icon("alert")}<span>${t("Filen er ikke slicet. Åbn den i Bambu Studio eller OrcaSlicer, slice den og gem den som .gcode.3mf.")}</span></div>` : ""}
        <div class="btn-row" style="margin-top:1rem"><button class="btn primary" id="fd-queue">${icon("plus")}${t("Læg i kø")}</button>
          <button class="btn" id="fd-now">${icon("play")}${t("Print nu")}</button></div>
        ${f.queued.length ? `<p class="hint">${t("Ligger i køen")}: ${f.queued.map((q) => `${q.remaining} ${t("stk")}`).join(", ")}</p>` : ""}</div></div>
    <h3 class="q-h3">${t("Fra slicer-programmet")}</h3><dl class="kv">
      <dt>${t("Printtid")}</dt><dd>${f.est_time_s ? fmtDur(f.est_time_s) : t("ukendt")}</dd>
      <dt>${t("Filament i alt")}</dt><dd>${f.filament_g ? fmtGrams(f.filament_g) : t("ukendt")}</dd>
      ${fil}
      ${f.printer_model ? `<dt>${t("Slicet til")}</dt><dd>${esc(f.printer_model)}${f.nozzle ? ` · ${f.nozzle} mm ${t("dyse")}` : ""}</dd>` : ""}
      ${f.layer_height ? `<dt>${t("Laghøjde")}</dt><dd>${f.layer_height} mm</dd>` : ""}
      ${f.slicer ? `<dt>${t("Program")}</dt><dd>${esc(f.slicer)}</dd>` : ""}
      <dt>${t("Printet")}</dt><dd>${f.print_count ? `${f.print_count}× · ${t("sidst")} ${esc(fmtAt(f.last_printed_at))}` : t("ikke endnu")}</dd>
    </dl>${plates}
    <form class="form" id="fd-form"><h3 class="q-h3">${t("Navn og mappe")}</h3>
      <div class="two"><div class="field"><label for="fd-name">${t("Navn")}</label><input id="fd-name" maxlength="120" value="${esc(f.name)}"></div>
      <div class="field"><label for="fd-folder">${t("Mappe")}</label><input id="fd-folder" maxlength="60" list="fd-folders" value="${esc(f.folder)}" placeholder="${t("Fx Kroge eller Ordrer")}">
        <datalist id="fd-folders"></datalist></div></div>
      <div class="field"><label for="fd-notes">${t("Noter")}</label><input id="fd-notes" maxlength="2000" value="${esc(f.notes)}" placeholder="${t("Fx farve, kunde eller indstillinger")}"></div>
      <div class="btn-row"><button type="button" class="btn danger-ghost" id="fd-del">${icon("trash")}${t("Slet fil")}</button>
        <a class="btn ghost" href="/api/library/files/${f.id}/download">${t("Hent fil")}</a>
        <span class="spacer"></span><button class="btn primary" type="submit">${t("Gem")}</button></div></form>`, { wide: true });
  api("/api/library/folders").then((fs) => { const dl = el.querySelector("#fd-folders"); if (dl) dl.innerHTML = fs.map((x) => `<option value="${esc(x)}">`).join(""); }).catch(() => {});
  el.querySelector("#fd-queue").onclick = () => { close(); addDialog(f); };
  el.querySelector("#fd-now").onclick = () => { close(); printNowDialog(null, f); };
  el.querySelector("#fd-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { name: el.querySelector("#fd-name").value.trim(), folder: el.querySelector("#fd-folder").value.trim(), notes: el.querySelector("#fd-notes").value };
    if (await act(() => api(`/api/library/files/${f.id}`, { method: "PATCH", body }), t("Gemt"))) { close(); reload && reload(); }
  };
  el.querySelector("#fd-del").onclick = async () => {
    close();
    const inQueue = f.queued.length;
    if (!(await confirmModal(t("Slet {name}?", { name: f.name }),
      inQueue ? t("Filen ligger i køen. Den bliver også fjernet fra køen.") : t("Filen slettes fra biblioteket."), t("Slet"), true))) return;
    if (await act(() => api(`/api/library/files/${f.id}${inQueue ? "?force=true" : ""}`, { method: "DELETE" }).then(() => true), t("Filen er slettet"))) reload && reload();
  };
}
