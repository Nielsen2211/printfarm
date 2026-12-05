// File library page (#/library): upload, browse and send files to the queue.
import "../lang/da/queue.js";
import { registerPage } from "../router.js";
import { t } from "../i18n.js";
import { $, act, api, confirmModal, deferWhileTouching, emptyState, esc, fmtDur, icon, pageHead, toast } from "../ui.js";
import { facts, fmtAt, fmtGrams, live, openModal, swatches } from "../queue-common.js";
import { addDialog, printNowDialog } from "./queue.js";

const view = { q: "", folder: null };
const ACCEPT = ".gcode,.3mf,.gco,.bgcode";

registerPage({
  id: "library", title: "Library", icon: "box", order: 22, module: "queue",
  match: /^library$/,
  render(main) {
    main.innerHTML = pageHead(t("Library"), t("Your print files. Drag files in anywhere on the page."),
      `<label class="btn primary" for="lib-file">${icon("upload")}${t("Upload files")}</label>`) + `
      <input type="file" id="lib-file" multiple accept="${ACCEPT}" hidden>
      <div id="lib-up"></div>
      <div class="q-lib-tools"><div class="field"><input id="lib-q" type="search" placeholder="${t("Search by name or note…")}" value="${esc(view.q)}"></div>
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
      $("#lib-folders").innerHTML = folders.length ? [[null, t("All")], ...folders.map((f) => [f, f])].map(([v, label]) =>
        `<button class="chip" data-f="${esc(v ?? "")}" data-all="${v == null}" aria-pressed="${view.folder === v}">${esc(label)}</button>`).join("") : "";
      $("#lib-folders").querySelectorAll(".chip").forEach((c) => c.onclick = () => { view.folder = c.dataset.all === "true" ? null : c.dataset.f; load(); });
      if (!(total ?? files.length)) {
        $("#lib-body").innerHTML = `<label class="drop q-bigdrop" for="lib-file">${icon("upload", "lg")}<strong>${t("Drag your print files here")}</strong>
          <span>${t("or click to choose. PrintFarm takes .gcode and .3mf from Bambu Studio, OrcaSlicer, PrusaSlicer and Cura and reads print time, filament and picture by itself.")}</span></label>`;
        return;
      }
      $("#lib-body").innerHTML = files.length ? `<div class="q-lib-grid">${files.map(card).join("")}</div>`
        : `<div class="panel">${emptyState({ art: "search", title: t("No files match"), actions: `<button class="btn ghost" id="lib-reset">${t("Show all")}</button>` })}</div>`;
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
  if (!f.sliced) tags.push(`<span class="badge st-paused">${t("Not sliced")}</span>`);
  if (f.plates.length > 1) tags.push(`<span class="tag">${f.plates.length} ${t("plates")}</span>`);
  if (f.printer_model) tags.push(`<span class="tag">${esc(f.printer_model)}</span>`);
  if (f.print_count) tags.push(`<span class="tag">${t("printed")} ${f.print_count}×</span>`);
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
  if (!files.length) return toast(t("Choose .gcode or .3mf files"), "err");
  const box = $("#lib-up");
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  if (view.folder) fd.append("folder", view.folder);
  box.innerHTML = `<div class="card q-upload"><span>${t("Uploading {n} file(s)…", { n: files.length })}</span><div class="bar"><i style="width:0%"></i></div><span id="up-pct">0%</span></div>`;
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/library/files");
  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable || !box.isConnected) return;
    const p = Math.round((e.loaded / e.total) * 100);
    box.querySelector(".bar i").style.width = p + "%";
    box.querySelector("#up-pct").textContent = p < 100 ? p + "%" : t("Reading the files…");
  };
  xhr.onload = () => {
    box.innerHTML = "";
    let body = null;
    try { body = JSON.parse(xhr.responseText); } catch {}
    if (xhr.status >= 400) return toast(body?.detail || t("Upload failed"), "err");
    const dup = body.filter((f) => f.duplicate).length;
    toast(dup ? t("{n} file(s) added, {d} already existed", { n: body.length - dup, d: dup }) : t("{n} file(s) added", { n: body.length }), "ok");
    done && done();
    if (body.length === 1) fileDialog(body[0].id, done);
  };
  xhr.onerror = () => { box.innerHTML = ""; toast(t("Upload failed"), "err"); };
  xhr.send(fd);
}

// ---------------------------------------------------------------- details
async function fileDialog(id, reload) {
  const f = await act(() => api(`/api/library/files/${id}`));
  if (!f) return;
  const plates = f.plates.length > 1 ? `<h3 class="q-h3">${t("Plates")}</h3><dl class="kv">${f.plates.map((p) =>
    `<dt>${t("Bed")} ${p.index}</dt><dd>${[p.est_time_s ? fmtDur(p.est_time_s) : "", p.filament_g ? fmtGrams(p.filament_g) : ""].filter(Boolean).join(" · ") || "–"}</dd>`).join("")}</dl>` : "";
  const fil = (f.plates[0]?.filaments || []).length ? `<dt>${t("Filament")}</dt><dd>${f.plates[0].filaments.map((x) =>
    `${swatches([x.color].filter(Boolean))}${esc(x.type)}${x.grams ? ` ${fmtGrams(x.grams)}` : ""}`).join("<br>")}</dd>` : "";
  const { el, close } = openModal(`
    <div class="q-file-head"><div class="pic">${f.thumbnail_url ? `<img src="${esc(f.thumbnail_url)}" alt="">` : icon("box", "lg")}</div>
      <div><h2>${esc(f.name)}</h2><div class="hint" style="word-break:break-all">${esc(f.filename)}</div>
        ${!f.sliced ? `<div class="alert warn" style="margin-top:.7rem">${icon("alert")}<span>${t("The file isn't sliced. Open it in Bambu Studio or OrcaSlicer, slice it and save it as .gcode.3mf.")}</span></div>` : ""}
        <div class="btn-row" style="margin-top:1rem"><button class="btn primary" id="fd-queue">${icon("plus")}${t("Add to queue")}</button>
          <button class="btn" id="fd-now">${icon("play")}${t("Print now")}</button></div>
        ${f.queued.length ? `<p class="hint">${t("In the queue")}: ${f.queued.map((q) => `${q.remaining} ${t("pcs")}`).join(", ")}</p>` : ""}</div></div>
    <h3 class="q-h3">${t("From the slicer")}</h3><dl class="kv">
      <dt>${t("Print time")}</dt><dd>${f.est_time_s ? fmtDur(f.est_time_s) : t("unknown")}</dd>
      <dt>${t("Filament in total")}</dt><dd>${f.filament_g ? fmtGrams(f.filament_g) : t("unknown")}</dd>
      ${fil}
      ${f.printer_model ? `<dt>${t("Sliced for")}</dt><dd>${esc(f.printer_model)}${f.nozzle ? ` · ${f.nozzle} mm ${t("nozzle")}` : ""}</dd>` : ""}
      ${f.layer_height ? `<dt>${t("Layer height")}</dt><dd>${f.layer_height} mm</dd>` : ""}
      ${f.slicer ? `<dt>${t("Program")}</dt><dd>${esc(f.slicer)}</dd>` : ""}
      <dt>${t("Printed")}</dt><dd>${f.print_count ? `${f.print_count}× · ${t("last")} ${esc(fmtAt(f.last_printed_at))}` : t("not yet")}</dd>
    </dl>${plates}
    <form class="form" id="fd-form"><h3 class="q-h3">${t("Name and folder")}</h3>
      <div class="two"><div class="field"><label for="fd-name">${t("Name")}</label><input id="fd-name" maxlength="120" value="${esc(f.name)}"></div>
      <div class="field"><label for="fd-folder">${t("Folder")}</label><input id="fd-folder" maxlength="60" list="fd-folders" value="${esc(f.folder)}" placeholder="${t("E.g. Hooks or Orders")}">
        <datalist id="fd-folders"></datalist></div></div>
      <div class="field"><label for="fd-notes">${t("Notes")}</label><input id="fd-notes" maxlength="2000" value="${esc(f.notes)}" placeholder="${t("E.g. colour, customer or settings")}"></div>
      <div class="btn-row"><button type="button" class="btn danger-ghost" id="fd-del">${icon("trash")}${t("Delete file")}</button>
        <a class="btn ghost" href="/api/library/files/${f.id}/download">${t("Download file")}</a>
        <span class="spacer"></span><button class="btn primary" type="submit">${t("Save")}</button></div></form>`, { wide: true });
  api("/api/library/folders").then((fs) => { const dl = el.querySelector("#fd-folders"); if (dl) dl.innerHTML = fs.map((x) => `<option value="${esc(x)}">`).join(""); }).catch(() => {});
  el.querySelector("#fd-queue").onclick = () => { close(); addDialog(f); };
  el.querySelector("#fd-now").onclick = () => { close(); printNowDialog(null, f); };
  el.querySelector("#fd-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = { name: el.querySelector("#fd-name").value.trim(), folder: el.querySelector("#fd-folder").value.trim(), notes: el.querySelector("#fd-notes").value };
    if (await act(() => api(`/api/library/files/${f.id}`, { method: "PATCH", body }), t("Saved"))) { close(); reload && reload(); }
  };
  el.querySelector("#fd-del").onclick = async () => {
    close();
    const inQueue = f.queued.length;
    if (!(await confirmModal(t("Delete {name}?", { name: f.name }),
      inQueue ? t("The file is in the queue. It will be removed from the queue too.") : t("The file is deleted from the library."), t("Delete"), true))) return;
    if (await act(() => api(`/api/library/files/${f.id}${inQueue ? "?force=true" : ""}`, { method: "DELETE" }).then(() => true), t("The file was deleted"))) reload && reload();
  };
}
