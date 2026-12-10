// Pictures of the printers: the maker's product photo (downloaded and cached by the server) or the owner's photo.
// pictureHtml(p, size) is used by the printer card and the printer window; the drawer section changes the picture.
import "./lang/da/pictures.js";
import { $, $$, act, api, esc, icon, toast } from "./ui.js";
import { t } from "./i18n.js";
import { registerPrinterSection } from "./extensions.js";
import { openModal, closeModal } from "./modal.js";
import { store } from "./store.js";
import { brandLogo } from "./brand-mark.js";

/** The picture of printer p, or a calm placeholder icon. size: "sm" (card) | "lg" (printer window). */
export function pictureHtml(p, size = "sm") {
  const pic = p.picture;
  if (pic?.status === "off" && pic.choice === "off") return "";
  if (pic?.url) return `<span class="ppic ppic-${size}"><img src="${esc(pic.url)}" alt="${esc(t("Picture of {name}", { name: p.name }))}" loading="lazy" draggable="false"></span>`;
  return `<span class="ppic ppic-${size} ppic-none${pic?.status === "loading" ? " loading" : ""}">${icon("printer")}</span>`;
}

/** A small picture for lists (printer list, queue, history, ...): p is a printer view or a printer id.
 *  The name is always written next to it, so the picture itself has no alt text. "" when the owner
 *  turned pictures off for that printer; the printer icon on a calm tile when there is no picture. */
export function printerThumb(pOrId, size = "xs") {
  const p = pOrId && typeof pOrId === "object" ? pOrId : store.printers.get(+pOrId);
  const pic = p?.picture;
  if (pic?.status === "off" && pic.choice === "off") return "";
  if (pic?.url) return `<span class="ppic ppic-${size}" aria-hidden="true"><img src="${esc(pic.url)}" alt="" loading="lazy" draggable="false"></span>`;
  return `<span class="ppic ppic-${size} ppic-none" aria-hidden="true">${icon("printer")}</span>`;
}

/** Thumbnail + name, for a printer named in a list or a tag. */
export function printerWithThumb(pOrId, name) {
  const p = pOrId && typeof pOrId === "object" ? pOrId : store.printers.get(+pOrId);
  return `<span class="pwith">${printerThumb(p || pOrId)}<span>${esc(name ?? p?.name ?? "")}</span></span>`;
}

/** The maker's logo next to the model name, only when no photo of the printer is shown (brands we may show: brand-logos/README.md). */
const KIND_BRAND = { bambu: "Bambu Lab", elegoo: "Elegoo", creality: "Creality", anycubic: "Anycubic" };
export function printerBrand(p) {
  // Rasmus (2026-12-10): next to the printer's own photo the logo is too much (the brand is in the model text)
  if (p?.picture?.url) return "";
  return brandLogo(p?.picture?.brand || KIND_BRAND[p?.kind]);
}

function sourceText(pic) {
  if (!pic) return "";
  if (pic.choice === "off") return t("No picture for this printer");
  if (pic.source === "own") return t("Your own photo");
  if (pic.source === "url") return t("Picture from a web address");
  if (pic.source === "maker") return pic.brand ? t("From {brand}'s web shop", { brand: pic.brand }) : t("From the maker's web shop");
  if (pic.status === "loading") return t("Fetching the picture from the maker…");
  if (pic.status === "failed") return t("The maker's web shop did not answer. We try again later.");
  if (pic.status === "off") return t("Pictures from the makers are off");
  return t("We don't know this model yet. Choose it below, or upload your own photo.");
}

registerPrinterSection({
  id: "picture", order: 95, slot: "actions",
  render(p) {
    if (!p.picture) return "";
    return `<button class="btn sm ghost" data-picset="${p.id}">${icon("edit")}${t("Change picture")}</button>`;
  },
  bind(el, p) {
    const b = $(`[data-picset="${p.id}"]`, el);
    if (b) b.onclick = () => openPictureDialog(p);
  },
});

let models = null;

async function openPictureDialog(p) {
  models = models || await act(() => api("/api/pictures/models"));
  if (!models) return;
  let pic = await act(() => api(`/api/pictures/${p.id}`));
  if (!pic) return;
  const brands = [...new Set(models.models.map((m) => m.brand))];

  const draw = () => {
    const m = models.models.find((x) => x.key === pic.model);
    const el = openModal(`<h2>${t("Picture")} · ${esc(p.name)}</h2>
      <div class="pic-dialog">
        <div class="pic-big">${pictureHtml({ ...p, picture: pic }, "lg") || `<span class="ppic ppic-lg ppic-none">${icon("printer")}</span>`}
          <div class="faint" style="text-align:center;font-size:.85rem;margin-top:.4rem">${esc(sourceText(pic))}</div></div>
        <div class="pic-opts">
          <div class="field"><label for="pic-model">${t("Which printer is it?")}</label>
            <select id="pic-model"><option value="auto">${t("Find it from the model name")}${pic.choice === "auto" && m ? ` (${esc(m.brand)} ${esc(m.name)})` : ""}</option>
              ${brands.map((b) => `<optgroup label="${esc(b)}">${models.models.filter((x) => x.brand === b).map((x) =>
                `<option value="${x.key}" ${pic.choice === x.key ? "selected" : ""}>${esc(b)} ${esc(x.name)}</option>`).join("")}</optgroup>`).join("")}
            </select></div>
          ${m?.combo ? `<label class="row pic-switch"><span class="switch"><input type="checkbox" id="pic-combo" ${pic.combo ? "checked" : ""}><span></span></span>
            <span><strong>${t("With AMS / combo")}</strong><br><span class="faint" style="font-size:.85rem">${t("Shows the version with the colour unit. Found by itself when the printer reports one.")}</span></span></label>` : ""}
          <div class="btn-row">
            ${m && models.official ? `<button class="btn sm" id="pic-more">${icon("grid")}${t("Choose another of the maker's pictures")}</button>` : ""}
            ${pic.status === "failed" ? `<button class="btn sm" id="pic-retry">${icon("refresh")}${t("Try again")}</button>` : ""}
          </div>
          <div id="pic-choices"></div>
          <label class="btn sm pic-upload">${icon("upload")}${t("Upload your own photo")}<input type="file" id="pic-file" accept="image/jpeg,image/png,image/webp" hidden></label>
          <div class="field"><label for="pic-url">${t("Use a picture from a web address")}</label>
            <div class="row" style="gap:.5rem"><input id="pic-url" placeholder="https://…" class="grow" aria-describedby="pic-url-h"><button class="btn sm" id="pic-url-go">${t("Use")}</button></div>
            <span class="hint" id="pic-url-h">${t("Paste the address of a picture or of a product page")}</span></div>
          <div class="btn-row">
            ${["own", "url"].includes(pic.source) ? `<button class="btn sm danger-ghost" id="pic-del">${icon("trash")}${t("Remove my photo")}</button>` : ""}
            ${pic.choice === "off" ? `<button class="btn sm" id="pic-on">${icon("eye")}${t("Show a picture again")}</button>`
              : `<button class="btn sm ghost" id="pic-off">${t("Show no picture")}</button>`}
          </div>
          <label class="row pic-switch" style="border-top:1px solid var(--line);padding-top:.9rem"><span class="switch"><input type="checkbox" id="pic-official" ${models.official ? "checked" : ""}><span></span></span>
            <span><strong>${t("Download pictures from the makers' web shops")}</strong><br><span class="faint" style="font-size:.85rem">${t("Each printer shows its maker's own product photo. It is downloaded once to this computer and only shown here.")}</span></span></label>
        </div>
      </div>
      <div class="btn-row" style="justify-content:flex-end;margin-top:1rem"><button class="btn primary" id="pic-done">${t("Done")}</button></div>`, { wide: true });

    const save = async (fn) => { const r = await act(fn); if (r && r !== true) { pic = r; draw(); } };
    $("#pic-done", el).onclick = closeModal;
    $("#pic-model", el).onchange = (e) => save(() => api(`/api/pictures/${p.id}`, { method: "PUT", body: { choice: e.target.value } }));
    const combo = $("#pic-combo", el);
    if (combo) combo.onchange = () => save(() => api(`/api/pictures/${p.id}`, { method: "PUT", body: { combo: combo.checked } }));
    $("#pic-retry", el)?.addEventListener("click", () => save(() => api(`/api/pictures/${p.id}/retry`, { method: "POST" })));
    $("#pic-off", el)?.addEventListener("click", () => save(() => api(`/api/pictures/${p.id}`, { method: "PUT", body: { choice: "off" } })));
    $("#pic-on", el)?.addEventListener("click", () => save(() => api(`/api/pictures/${p.id}`, { method: "PUT", body: { choice: "auto" } })));
    $("#pic-del", el)?.addEventListener("click", () => save(() => api(`/api/pictures/${p.id}/photo`, { method: "DELETE" })));
    $("#pic-official", el).onchange = async (e) => {
      if (await act(() => api("/api/pictures/settings", { method: "PUT", body: { official: e.target.checked } }))) {
        models.official = e.target.checked;
        pic = await act(() => api(`/api/pictures/${p.id}`)) || pic;
        draw();
      }
    };
    $("#pic-file", el).onchange = (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      save(() => api(`/api/pictures/${p.id}/photo`, { method: "POST", body: fd }));
    };
    const useUrl = () => {
      const url = $("#pic-url", el).value.trim();
      if (url) save(() => api(`/api/pictures/${p.id}/from-url`, { method: "POST", body: { url } }));
    };
    $("#pic-url-go", el).onclick = useUrl;
    $("#pic-url", el).onkeydown = (e) => { if (e.key === "Enter") useUrl(); };
    $("#pic-more", el)?.addEventListener("click", async () => {
      const box = $("#pic-choices", el);
      box.innerHTML = `<p class="faint">${t("Looking in the maker's web shop…")}</p>`;
      const r = await act(() => api(`/api/pictures/${p.id}/choices`));
      if (!r) { box.innerHTML = ""; return; }
      if (!r.images.length) { box.innerHTML = `<p class="faint">${t("The maker's web shop gave no pictures.")}</p>`; return; }
      box.innerHTML = `<p class="hint" style="margin:.2rem 0 .5rem">${t("Click the picture you want. It is used for every {name} printer.", { name: esc(m ? `${m.brand} ${pic.combo ? m.combo : m.name}` : "") })}</p>
        <div class="pic-grid">${r.images.map((u, i) => `<button class="pic-choice" data-i="${i}"><img src="${esc(u)}" alt="" loading="lazy" referrerpolicy="no-referrer"></button>`).join("")}</div>`;
      $$(".pic-choice", box).forEach((b) => b.onclick = async () => {
        await save(() => api(`/api/pictures/${p.id}/pick`, { method: "POST", body: { url: r.images[+b.dataset.i] } }));
        toast(t("Picture saved"), "ok");
      });
    });
  };
  draw();
}
