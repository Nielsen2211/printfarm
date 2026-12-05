// File library page (#/library): upload, browse and send files to the queue.
import { t } from "./i18n.js";
import { $, esc, api, act, toast, confirmModal, fmtDur } from "./ui.js";
import { fmtWhen, fmtGrams, facts, swatches, thumb, openModal, onLive } from "./queue-common.js";
import { addDialog, printNowDialog } from "./queue.js";

let gen = 0;
const view = { q: "", folder: null };

export async function render(main) {
  const my = ++gen;
  main.innerHTML = `<div class="page-head"><h1>${t("Bibliotek")}</h1><span class="spacer"></span>
      <label class="btn primary" for="lib-file">⇪ ${t("Upload filer")}</label></div>
    <input type="file" id="lib-file" multiple accept=".gcode,.3mf,.gco,.bgcode" hidden>
    <div id="lib-up"></div>
    <div class="lib-tools"><input class="search" id="lib-q" type="search" placeholder="${t("Søg efter navn eller note…")}" value="${esc(view.q)}">
      <div class="toolbar" id="lib-folders" style="margin:0"></div></div>
    <div id="lib-body"></div>`;
  const isAlive = () => my === gen && document.body.contains($("#lib-body"));
  $("#lib-file").onchange = (e) => { uploadFiles([...e.target.files], load); e.target.value = ""; };
  let timer;
  $("#lib-q").oninput = (e) => { clearTimeout(timer); timer = setTimeout(() => { view.q = e.target.value; load(); }, 200); };
  wirePageDrop(isAlive, load);
  async function load() {
    if (!isAlive()) return;
    const qs = new URLSearchParams();
    if (view.q) qs.set("q", view.q);
    if (view.folder != null) qs.set("folder", view.folder);
    const [files, folders, all] = await Promise.all([api(`/api/library/files?${qs}`), api("/api/library/folders"),
      view.folder != null || view.q ? api("/api/library/files").then((x) => x.length) : null]);
    if (!isAlive()) return;
    $("#lib-folders").innerHTML = folders.length ? [[null, t("Alle")], ...folders.map((f) => [f, f])].map(([v, label]) =>
      `<button class="chip" data-f="${esc(v ?? "")}" data-all="${v == null}" aria-pressed="${view.folder === v}">${esc(label)}</button>`).join("") : "";
    $("#lib-folders").querySelectorAll(".chip").forEach((c) => c.onclick = () => { view.folder = c.dataset.all === "true" ? null : c.dataset.f; load(); });
    const total = all ?? files.length;
    if (!total) {
      $("#lib-body").innerHTML = `<label class="dropzone" for="lib-file"><strong>${t("Træk dine printfiler hertil")}</strong>
        ${t("eller klik for at vælge. PrintFarm tager .gcode og .3mf fra Bambu Studio, OrcaSlicer, PrusaSlicer og Cura og læser selv printtid, filament og billede.")}</label>`;
      return;
    }
    $("#lib-body").innerHTML = files.length ? `<div class="lib-grid">${files.map(card).join("")}</div>`
      : `<div class="panel empty"><p>${t("Ingen filer matcher.")}</p></div>`;
    $("#lib-body").querySelectorAll(".lib-card").forEach((c) => c.onclick = () => fileDialog(+c.dataset.id, load));
  }
  onLive(["queue.update"], load, isAlive, 600);
  await act(load);
}

function card(f) {
  const tags = [];
  if (!f.sliced) tags.push(`<span class="pill p1">${t("Ikke slicet")}</span>`);
  if (f.plates.length > 1) tags.push(`<span class="pill">${f.plates.length} ${t("plader")}</span>`);
  if (f.printer_model) tags.push(`<span class="pill pl">${esc(f.printer_model)}</span>`);
  return `<button class="lib-card" data-id="${f.id}">
    <div class="pic">${f.thumbnail_url ? `<img src="${esc(f.thumbnail_url)}" alt="" loading="lazy">` : "▦"}</div>
    <div class="body"><strong title="${esc(f.name)}">${esc(f.name)}</strong>
      <div class="facts">${facts(f).join("")}</div>
      <div class="facts">${tags.join("")}${f.print_count ? `<span>${t("printet")} ${f.print_count}×</span>` : ""}</div></div></button>`;
}

// ---------------------------------------------------------------- upload
let dropWired = false;
function wirePageDrop(isAlive, reload) {
  // One set of window listeners; they act only while the library page is shown.
  window.__libReload = () => isAlive() && reload();
  if (dropWired) return;
  dropWired = true;
  let depth = 0;
  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  window.addEventListener("dragenter", (e) => { if (!hasFiles(e) || !$("#lib-body")) return; depth++; document.body.classList.add("dragging-file"); });
  window.addEventListener("dragleave", () => { if (--depth <= 0) { depth = 0; document.body.classList.remove("dragging-file"); } });
  window.addEventListener("dragover", (e) => { if (hasFiles(e) && $("#lib-body")) e.preventDefault(); });
  window.addEventListener("drop", (e) => {
    depth = 0; document.body.classList.remove("dragging-file");
    if (!hasFiles(e) || !$("#lib-body")) return;
    e.preventDefault();
    uploadFiles([...e.dataTransfer.files], () => window.__libReload());
  });
}

function uploadFiles(files, done) {
  files = files.filter((f) => /\.(gcode|3mf|gco|bgcode)$/i.test(f.name));
  if (!files.length) return toast(t("Vælg .gcode- eller .3mf-filer"), true);
  const box = $("#lib-up");
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  if (view.folder) fd.append("folder", view.folder);
  box.innerHTML = `<div class="upload-bar card"><span>${t("Uploader {n} fil(er)…", { n: files.length })}</span><div class="bar"><i style="width:0%"></i></div><span id="up-pct">0%</span></div>`;
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/library/files");
  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable) return;
    const p = Math.round((e.loaded / e.total) * 100);
    box.querySelector(".bar i").style.width = p + "%";
    box.querySelector("#up-pct").textContent = p < 100 ? p + "%" : t("Læser filer…");
  };
  xhr.onload = () => {
    box.innerHTML = "";
    let body = null;
    try { body = JSON.parse(xhr.responseText); } catch {}
    if (xhr.status >= 400) return toast(body?.detail || t("Upload fejlede"), true);
    const dup = body.filter((f) => f.duplicate).length;
    toast(dup ? t("{n} fil(er) tilføjet, {d} fandtes allerede", { n: body.length - dup, d: dup }) : t("{n} fil(er) tilføjet", { n: body.length }));
    done && done();
    if (body.length === 1) fileDialog(body[0].id, done);
  };
  xhr.onerror = () => { box.innerHTML = ""; toast(t("Upload fejlede"), true); };
  xhr.send(fd);
}

// ---------------------------------------------------------------- details
async function fileDialog(id, reload) {
  const f = await act(() => api(`/api/library/files/${id}`));
  if (!f) return;
  const plates = f.plates.length > 1 ? `<div class="section"><h3>${t("Plader")}</h3><dl class="kv">${f.plates.map((p) =>
    `<dt>${t("Plade")} ${p.index}</dt><dd>${[p.est_time_s ? fmtDur(p.est_time_s) : "", p.filament_g ? fmtGrams(p.filament_g) : ""].filter(Boolean).join(" · ") || "–"}</dd>`).join("")}</dl></div>` : "";
  const fil = (f.plates[0]?.filaments || []).length ? `<dt>${t("Filament")}</dt><dd>${f.plates[0].filaments.map((x) =>
    `${swatches([x.color].filter(Boolean))} ${esc(x.type)}${x.grams ? ` ${fmtGrams(x.grams)}` : ""}`).join("<br>")}</dd>` : "";
  const { el, close } = openModal(`
    <div class="file-head"><div class="pic">${f.thumbnail_url ? `<img src="${esc(f.thumbnail_url)}" alt="">` : "▦"}</div>
      <div><h2 style="margin-bottom:.3rem">${esc(f.name)}</h2><div class="hint" style="word-break:break-all">${esc(f.filename)}</div>
        ${!f.sliced ? `<div class="alert warn" style="margin-top:.7rem">${t("Filen er ikke slicet. Åbn den i Bambu Studio eller OrcaSlicer, slice den og gem den som .gcode.3mf.")}</div>` : ""}
        <div class="btn-row" style="margin-top:.9rem"><button class="btn primary" id="fd-queue">+ ${t("Læg i kø")}</button>
          <button class="btn" id="fd-now">▶ ${t("Print nu")}</button></div>
        ${f.queued.length ? `<p class="hint" style="margin-top:.6rem">${t("Ligger i køen")}: ${f.queued.map((q) => `${q.remaining} ${t("stk")}`).join(", ")}</p>` : ""}</div></div>
    <div class="section"><h3>${t("Fra slicer-programmet")}</h3><dl class="kv">
      <dt>${t("Printtid")}</dt><dd>${f.est_time_s ? fmtDur(f.est_time_s) : t("ukendt")}</dd>
      <dt>${t("Filament i alt")}</dt><dd>${f.filament_g ? fmtGrams(f.filament_g) : t("ukendt")}</dd>
      ${fil}
      ${f.printer_model ? `<dt>${t("Slicet til")}</dt><dd>${esc(f.printer_model)}${f.nozzle ? ` · ${f.nozzle} mm ${t("dyse")}` : ""}</dd>` : ""}
      ${f.layer_height ? `<dt>${t("Laghøjde")}</dt><dd>${f.layer_height} mm</dd>` : ""}
      ${f.slicer ? `<dt>${t("Program")}</dt><dd>${esc(f.slicer)}</dd>` : ""}
      <dt>${t("Printet")}</dt><dd>${f.print_count ? `${f.print_count}× · ${t("sidst")} ${fmtWhen(f.last_printed_at)}` : t("ikke endnu")}</dd>
    </dl></div>${plates}
    <form class="section form" id="fd-form"><h3>${t("Navn og mappe")}</h3>
      <div class="two"><div class="field"><label for="fd-name">${t("Navn")}</label><input id="fd-name" maxlength="120" value="${esc(f.name)}"></div>
      <div class="field"><label for="fd-folder">${t("Mappe")}</label><input id="fd-folder" maxlength="60" list="fd-folders" value="${esc(f.folder)}" placeholder="${t("Fx Kroge eller Ordrer")}">
        <datalist id="fd-folders"></datalist></div></div>
      <div class="field"><label for="fd-notes">${t("Noter")}</label><input id="fd-notes" maxlength="2000" value="${esc(f.notes)}" placeholder="${t("Fx farve, kunde eller indstillinger")}"></div>
      <div class="btn-row"><button type="button" class="btn danger" id="fd-del">${t("Slet fil")}</button><a class="btn" href="/api/library/files/${f.id}/download">${t("Hent fil")}</a>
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
    if (await act(() => api(`/api/library/files/${f.id}${inQueue ? "?force=true" : ""}`, { method: "DELETE" }).then(() => true), t("Fil slettet"))) reload && reload();
  };
}
