// The app's logo: PrintFarm's mark (a nozzle laying the top layer), or the company's own logo once one is set
// (Settings → Logo, else the request page's or the quotes' logo; the server picks, see app/brand/routes.py).
//
//   import { logoHtml } from "./brand.js";
//   el.innerHTML = logoHtml("app-logo lg");   // a <span data-brand> that follows the logo from then on
//
// Every [data-brand] element, the browser tab icon and the home-screen icon are updated when the logo changes.
import { api } from "./ui.js";

export const MARK = `<svg class="pf-mark" viewBox="0 0 32 32" aria-hidden="true" focusable="false">`
  + `<rect class="m-bg" width="32" height="32" rx="8"/>`
  + `<path class="m-nz" d="M15 5h8v2.6a1 1 0 0 1-.3.7L20.2 11h-2.4l-2.5-2.7a1 1 0 0 1-.3-.7z"/>`
  + `<g class="m-fg"><rect x="7" y="13" width="12" height="3.2" rx="1.6"/><rect x="7" y="18" width="18" height="3.2" rx="1.6"/>`
  + `<rect x="7" y="23" width="18" height="3.2" rx="1.6"/></g></svg>`;

export const brand = { logo: "", source: "" };
const ORIGINAL_ICON = document.querySelector('link[rel="icon"]')?.href || "";
const ORIGINAL_TOUCH = document.querySelector('link[rel="apple-touch-icon"]')?.href || "";

const inner = () => (brand.logo ? `<img src="${brand.logo}" alt="" data-brand-img>` : MARK);

/** The logo as HTML; cls is e.g. "app-logo" (32 px), "app-logo lg" (welcome) or "app-logo md" (login). */
export function logoHtml(cls = "app-logo") {
  return `<span class="${cls}${brand.logo ? " has-img" : ""}" data-brand>${inner()}</span>`;
}

function paint() {
  document.querySelectorAll("[data-brand]").forEach((el) => {
    el.classList.toggle("has-img", !!brand.logo);
    el.classList.remove("wide");
    el.innerHTML = inner();
  });
  document.documentElement.classList.toggle("has-company-logo", !!brand.logo);
  tabIcon();
}

// A wide logo usually has the company's name in it: then the menu shows the logo without the name next to it.
document.addEventListener("load", (e) => {
  const img = e.target;
  if (img instanceof HTMLImageElement && img.hasAttribute("data-brand-img")) {
    img.parentElement.classList.toggle("wide", img.naturalWidth > img.naturalHeight * 1.8);
  }
}, true);

/** The tab icon and home-screen icon: the logo centred on a square, so a wide logo is not squeezed. */
function tabIcon() {
  const link = document.querySelector('link[rel="icon"]'), touch = document.querySelector('link[rel="apple-touch-icon"]');
  if (!brand.logo) {
    if (link) link.href = ORIGINAL_ICON;
    if (touch) touch.href = ORIGINAL_TOUCH;
    return;
  }
  const img = new Image();
  img.onload = () => {
    const square = (n, pad, bg) => {
      const c = document.createElement("canvas");
      c.width = c.height = n;
      const g = c.getContext("2d");
      if (bg) { g.fillStyle = bg; g.fillRect(0, 0, n, n); }
      const k = Math.min((n - 2 * pad) / img.naturalWidth, (n - 2 * pad) / img.naturalHeight);
      const w = img.naturalWidth * k, h = img.naturalHeight * k;
      g.drawImage(img, (n - w) / 2, (n - h) / 2, w, h);
      return c.toDataURL("image/png");
    };
    try {
      if (link) { link.removeAttribute("type"); link.href = square(64, 0, ""); }
      if (touch) touch.href = square(180, 18, "#ffffff");
    } catch { /* a picture the canvas may not read: keep PrintFarm's icon */ }
  };
  img.src = brand.logo;
}

let loaded = "";
/** Ask the server which logo to show (public: also used on the login screen). Safe to call often. */
export async function loadBrand() {
  try { Object.assign(brand, await api("/api/brand/public")); } catch { return brand; }
  if (brand.logo !== loaded) { loaded = brand.logo; paint(); }
  return brand;
}

/** The server said the logo changed (upload here, on the request page or on quotes). */
export function setBrand(b) {
  Object.assign(brand, { logo: b.logo || "", source: b.source || "" });
  if (brand.logo !== loaded) { loaded = brand.logo; paint(); }
}

window.addEventListener("pf:brand-refresh", () => loadBrand());
