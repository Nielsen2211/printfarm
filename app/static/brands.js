// Printer types added on top of the core ones: Elegoo, stock Creality and Anycubic (LAN Mode).
// Adds their form fields, help steps and troubleshooting tips to KIND_INFO, and what the
// "found on your network" rows ask for (FOUND_FIELD) and say (FOUND_HELP).
import "./lang/da/brands.js";
import { KIND_INFO, t } from "./i18n.js";

const ip = { key: "host", label: t("IP address"), required: true, placeholder: "192.168.1.50",
  hint: t("Tip: give the printer a fixed IP address in your router so it does not change.") };

const BRANDS = {
  elegoo: {
    label: "Elegoo",
    brand: "Elegoo",
    examples: t("Centauri Carbon, Centauri Carbon 2 …"),
    icon: "printer",
    logo: "elegoo.svg",
    hint: t("Connects directly over your network. No account or code needed."),
    steps: [
      t("On the printer's screen: open <b>Settings → Network</b> and connect it to your Wi-Fi."),
      t("Note the <b>IP address</b> shown in the same menu. For a Centauri Carbon that is all."),
      t("Centauri Carbon 2: open <b>Settings → LAN Only</b>. If an <b>access code</b> is turned on there, note it too."),
      t("Neptune 4 and OrangeStorm Giga run Klipper: pick <b>Klipper</b> for those."),
    ],
    fields: [
      ip,
      { key: "access_code", label: t("Access code"), secret: true, placeholder: "",
        hint: t("Only for a Centauri Carbon 2 with an access code (Settings → LAN Only).") },
    ],
    tips: [
      t("The printer and this computer must be on the same network."),
      t("Close Elegoo Slicer's device page or the Elegoo app if the printer says too many are connected."),
      t("Centauri Carbon 2: check the access code under Settings → LAN Only."),
    ],
  },
  creality: {
    label: "Creality",
    brand: "Creality",
    examples: t("K1, K1C, K1 Max, K2 Plus, Hi, Ender-3 V3 …"),
    icon: "printer",
    logo: "creality.svg", wideLogo: true,
    hint: t("Works with Creality's own firmware. No root and no account needed."),
    steps: [
      t("On the printer's screen: connect it to your Wi-Fi (the Wi-Fi icon or <b>Settings → Network</b>)."),
      t("Note the <b>IP address</b> shown there. Nothing else to switch on: no code, no root, no account."),
      t("Rooted with Moonraker/Fluidd? Then <b>Klipper</b> works too."),
      t("Older Ender-3 or Ender-5 without network: use <b>OctoPrint</b>."),
    ],
    fields: [ip],
    tips: [
      t("Check that the printer is on and on the same network (Wi-Fi icon on its screen)."),
      t("Creality Print may be open: that is fine, both can be connected."),
    ],
  },
  anycubic: {
    label: "Anycubic",
    brand: "Anycubic",
    examples: t("Kobra 3, Kobra S1, Kobra 3 Max …"),
    icon: "printer",
    logo: "anycubic.svg",
    hint: t("Uses the printer's LAN Mode. No Anycubic account needed."),
    steps: [
      t("On the printer's screen: <b>Settings → Network</b>, and connect it to your Wi-Fi."),
      t("Turn on <b>LAN Mode</b> in the same menu."),
      t("Note the <b>IP address</b> shown there."),
      t("Kobra 2 and older models have no LAN Mode: use <b>OctoPrint</b>, or <b>Klipper</b> with the Rinkhals firmware."),
    ],
    fields: [ip],
    tips: [
      t("Turn on <b>LAN Mode</b> on the printer (Settings → Network). In cloud mode it cannot be reached on your network."),
      t("No LAN Mode in the menu? Update the printer's firmware."),
    ],
  },
};

// Keep the type picker in a sensible order: the big closed brands first, then the open systems, demo last.
const ORDER = ["bambu", "prusalink", "elegoo", "creality", "anycubic", "moonraker", "octoprint", "simulator"];
const all = { ...KIND_INFO, ...BRANDS };
for (const k of Object.keys(KIND_INFO)) delete KIND_INFO[k];
for (const k of [...ORDER, ...Object.keys(all)]) if (all[k] && !KIND_INFO[k]) KIND_INFO[k] = all[k];
if (KIND_INFO.moonraker) KIND_INFO.moonraker.examples = t("Voron, Sovol, Elegoo Neptune 4, rooted Creality …");

/** Field a found printer of this kind asks for, by "<kind>.<need>" (used by add-printer.js). */
export const FOUND_FIELD = {
  "elegoo.access_code": { label: () => t("Access code"), type: "password", help: "elegoo" },
};

/** One-line help under a found printer, by kind. */
export const FOUND_HELP = {
  elegoo: () => t("The access code on the printer's screen (Settings → LAN Only)."),
  creality: () => t("Creality printers need no code."),
  anycubic: () => t("Anycubic printers need no code, only <b>LAN Mode</b> switched on (Settings → Network)."),
};

/** A warning shown on a found printer that cannot be added as it is (html, or "" when all is well). */
export function foundNote(f) {
  if (f.kind === "anycubic" && f.lan_mode === false) {
    return t("<b>LAN Mode is off.</b> On the printer: <b>Settings → Network → LAN Mode</b>. Then press the button again.");
  }
  return "";
}
