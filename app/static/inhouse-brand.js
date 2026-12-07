// The print room's editor for the request page's look: name, welcome line, company logo and colour, with a live
// preview. Shown under Requests → Request page and in the setup guide. API: /api/inhouse/settings, /api/inhouse/logo.
import { $, $$, act, api, esc, icon, toast } from "./ui.js";
import { t } from "./i18n.js";
import { DEFAULT_WELCOME, SWATCHES, logoColour, portalPreview } from "./request-brand.js";
import { cropLogo } from "./logo-crop.js";

const field = (id, label, input, hint = "") =>
  `<div class="field"><label for="${id}">${label}</label>${input}${hint ? `<span class="hint">${hint}</span>` : ""}</div>`;

/**
 * Draw the editor into el. fallbackName: the name shown when no own name is typed (the app's name).
 * Every change is saved at once; the preview follows while typing.
 */
export async function mountBrandEditor(el, { fallbackName = "" } = {}) {
  const [st, brand] = await Promise.all([api("/api/inhouse/settings"), api("/api/inhouse/brand")]);
  const S = { name: st.portal_name, welcome: st.portal_welcome, accent: st.portal_accent, logo: brand.logo, fromLogo: "" };
  const look = () => ({ name: S.name || fallbackName, welcome: S.welcome, accent: S.accent, logo: S.logo });
  const save = (body) => act(() => api("/api/inhouse/settings", { method: "PUT", body }));

  el.innerHTML = `<div class="ih-brand">
    <div class="form">
      ${field("br-name", t("Name on the page"), `<input id="br-name" maxlength="60" value="${esc(S.name)}" placeholder="${esc(fallbackName || t("Requests"))}">`,
        t("E.g. your company or the print room. Empty: the name of Spoolmill."))}
      ${field("br-welcome", t("Welcome line"), `<input id="br-welcome" maxlength="160" value="${esc(S.welcome)}" placeholder="${esc(t(DEFAULT_WELCOME))}">`,
        t("Under the name on the login page."))}
      <div class="field"><label>${t("Logo")}</label>
        <div class="ih-brand-logo"><span class="ih-logo-box" id="br-logo-box"></span>
          <div class="btn-row"><label class="btn sm">${icon("upload")}<span id="br-up-txt"></span><input type="file" id="br-file" accept="image/png,image/jpeg,image/webp" hidden></label>
          <button type="button" class="btn sm" id="br-fit" hidden>${icon("expand")}${t("Fit")}</button>
          <button type="button" class="btn sm ghost" id="br-del" hidden>${icon("trash")}${t("Remove")}</button></div></div>
        <span class="hint">${t("PNG or JPG. A logo with a transparent background looks best.")}</span></div>
      <div class="field"><label>${t("Colour")}</label><div class="ih-swatches" id="br-sw"></div>
        <span class="hint">${t("Used for buttons and links on the request page.")}</span></div>
    </div>
    <div id="br-preview"></div></div>`;

  const drawPreview = () => { $("#br-preview", el).innerHTML = portalPreview(look()); };
  const drawLogo = () => {
    $("#br-logo-box", el).innerHTML = S.logo ? `<img src="${esc(S.logo)}" alt="${esc(t("Logo"))}">` : icon("building");
    $("#br-logo-box", el).classList.toggle("has", !!S.logo);
    $("#br-up-txt", el).textContent = S.logo ? t("Change logo") : t("Upload logo");
    $("#br-del", el).hidden = !S.logo;
    $("#br-fit", el).hidden = !S.logo;
  };
  const drawSwatches = () => {
    const list = [...SWATCHES];
    if (S.fromLogo && !list.includes(S.fromLogo)) list.splice(1, 0, S.fromLogo);
    const custom = S.accent && !list.includes(S.accent);
    $("#br-sw", el).innerHTML = list.map((c) => `<button type="button" class="ih-swatch ${c ? "" : "default"}" data-c="${c}" style="--sw:${c || "transparent"}"
        aria-pressed="${S.accent === c}" title="${esc(c === "" ? t("Spoolmill's own") : c === S.fromLogo ? t("From your logo") : c)}" aria-label="${esc(c === "" ? t("Spoolmill's own") : c === S.fromLogo ? t("From your logo") : c)}"></button>`).join("")
      + `<label class="ih-swatch-custom"><span class="ih-swatch ih-swatch-any" aria-pressed="${custom}" style="--sw:${custom ? S.accent : "transparent"}">
          <input type="color" id="br-custom" value="${esc(S.accent || "#5146e5")}" aria-label="${esc(t("Other"))}"></span>${t("Other")}</label>`;
    $$("[data-c]", el).forEach((b) => b.onclick = () => setAccent(b.dataset.c));
    const pick = $("#br-custom", el);
    pick.oninput = () => { S.accent = pick.value.toLowerCase(); drawPreview(); };
    pick.onchange = () => setAccent(pick.value.toLowerCase());
  };
  const setAccent = async (c) => {
    S.accent = c;
    drawSwatches(); drawPreview();
    await save({ portal_accent: c });
  };
  const findLogoColour = async () => { S.fromLogo = S.logo ? await logoColour(S.logo) : ""; drawSwatches(); };

  const name = $("#br-name", el), welcome = $("#br-welcome", el);
  name.oninput = () => { S.name = name.value.trim(); drawPreview(); };
  name.onchange = () => save({ portal_name: S.name });
  welcome.oninput = () => { S.welcome = welcome.value.trim(); drawPreview(); };
  welcome.onchange = () => save({ portal_welcome: S.welcome });
  // Every logo goes through the fit dialog first: empty edges are trimmed, and the owner can move the frame.
  const upload = async (source) => {
    let blob;
    try { blob = await cropLogo(source); } catch (err) { toast(err.message, "err"); return; }
    if (!blob) return;
    const fd = new FormData();
    fd.append("file", blob, "logo.png");
    const r = await act(() => api("/api/inhouse/logo", { method: "POST", body: fd }));
    window.dispatchEvent(new Event("pf:brand-refresh"));  // the app logo may come from this one
    if (!r) return;
    S.logo = r.logo;
    drawLogo(); drawPreview();
    await findLogoColour();
    if (S.fromLogo && !S.accent) toast(t("Tip: the round swatch next to the default has your logo's colour."), "ok");
  };
  $("#br-file", el).onchange = (e) => {
    const f = e.target.files[0];
    e.target.value = "";
    if (f) upload(f);
  };
  $("#br-fit", el).onclick = () => S.logo && upload(S.logo);
  $("#br-del", el).onclick = async () => {
    const r = await act(() => api("/api/inhouse/logo", { method: "DELETE" }));
    window.dispatchEvent(new Event("pf:brand-refresh"));  // the app logo may come from this one
    if (!r) return;
    S.logo = ""; S.fromLogo = "";
    drawLogo(); drawSwatches(); drawPreview();
  };
  drawLogo(); drawSwatches(); drawPreview();
  findLogoColour();
  return { setFallbackName(n) { fallbackName = n; name.placeholder = n || t("Requests"); drawPreview(); } };
}
