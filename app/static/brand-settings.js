// Settings → Profile: the company logo. Shown in the menu, on the welcome and login screens and as the browser tab
// icon instead of Spoolmill's mark. Every logo goes through the fit dialog (logo-crop.js) first. API: /api/brand.
import "./lang/da/brand.js";
import { $, act, api, icon, toast } from "./ui.js";
import { t } from "./i18n.js";
import { cropLogo } from "./logo-crop.js";
import { MARK, setBrand } from "./brand.js";

const SOURCE = {
  request: "Taken from the request page. Upload one here to use another logo in the app.",
  quotes: "Taken from your quotes and invoices. Upload one here to use another logo in the app.",
};

export async function mountLogoField(el) {
  let st = { logo: "", source: "" };
  el.innerHTML = `<div class="field"><label>${t("Logo")}</label>
    <div class="brand-logo-row"><span class="brand-logo-box" id="lg-box"></span>
      <div class="btn-row"><label class="btn sm">${icon("upload")}<span id="lg-up"></span><input type="file" id="lg-file" accept="image/png,image/jpeg,image/webp" hidden></label>
      <button type="button" class="btn sm ghost" id="lg-del" hidden>${icon("trash")}${t("Remove")}</button></div></div>
    <span class="hint" id="lg-hint"></span></div>`;
  const draw = () => {
    const box = $("#lg-box", el);
    box.classList.toggle("has", !!st.logo);
    box.innerHTML = st.logo ? `<img src="${st.logo}" alt="${t("Logo")}">` : MARK;
    $("#lg-up", el).textContent = st.source === "own" ? t("Change logo") : t("Upload logo");
    $("#lg-del", el).hidden = st.source !== "own";
    $("#lg-hint", el).textContent = SOURCE[st.source] ? t(SOURCE[st.source])
      : t("Your company logo replaces Spoolmill's in the menu, on the login screen and in the browser tab. PNG or JPG.");
  };
  const changed = (r) => { if (!r) return; st = r; setBrand(r); draw(); };
  $("#lg-file", el).onchange = async (e) => {
    const f = e.target.files[0];
    e.target.value = "";
    if (!f) return;
    let blob;
    try { blob = await cropLogo(f); } catch (err) { toast(err.message, "err"); return; }
    if (!blob) return;
    const fd = new FormData();
    fd.append("file", blob, "logo.png");
    changed(await act(() => api("/api/brand/logo", { method: "POST", body: fd }), t("Logo saved")));
  };
  $("#lg-del", el).onclick = async () => changed(await act(() => api("/api/brand/logo", { method: "DELETE" }), t("Logo removed")));
  draw();
  try { st = await api("/api/brand"); } catch { /* keep the empty field */ }
  draw();
}
