// The maker's own logo next to a printer, a filament brand or a model site. Files and their licences are in
// static/brand-logos/README.md: only brands with a logo we may use are listed; any other brand shows nothing.
// Logos only say which brand something is (never that the brand endorses Spoolmill).
import { esc } from "./ui.js";

const LOGOS = {
  "bambu lab": "bambulab.svg", bambulab: "bambulab.svg", bambu: "bambulab.svg",
  creality: "creality.svg", elegoo: "elegoo.svg", anycubic: "anycubic.svg",
  flashforge: "flashforge.svg",
  klipper: "klipper.svg", octoprint: "octoprint.png",
  printables: "printables.svg", thingiverse: "thingiverse.svg",
  // model sites run by a printer maker carry that maker's logo
  makerworld: "bambulab.svg", makeronline: "anycubic.svg",
};
const WIDE = new Set(["creality.svg"]);

const key = (name) => String(name || "").trim().toLowerCase().replace(/\s+/g, " ");

/** The logo file for a brand name ("Bambu Lab", "bambulab", "Creality"), or "". */
export function logoFile(name) {
  const k = key(name);
  return LOGOS[k] || LOGOS[k.replace(/ (3d|filament|official)$/, "")] || "";
}

/** A small logo tile for a brand, or "" when we have none. cls: extra classes (e.g. "lg"). */
export function brandLogo(name, cls = "") {
  const f = logoFile(name);
  if (!f) return "";
  return `<span class="blogo${WIDE.has(f) ? " wide" : ""}${cls ? ` ${cls}` : ""}" title="${esc(name)}"><img src="/static/brand-logos/${f}" alt="${esc(name)}" draggable="false"></span>`;
}
