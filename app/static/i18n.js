// Translations. English is the source language: write every user-facing text in English inside t(),
// and put the Danish version in a dictionary under static/lang/da/ (see ARCHITECTURE.md, "Language").
//   t("Clear the plate")                 -> "Clear the plate" when the user picked Danish
//   t("{n} printers", { n: 3 })          -> placeholders in {curly} braces, same names in every language
// A text with no translation is shown in English, so a missing entry never breaks the page.
import DA_CORE from "./lang/da/core.js";

export const LANGUAGES = { en: "English", da: "Dansk" };
export const DEFAULT_LANG = "en";
const KEY = "printfarm.lang";
const DICT = { en: {}, da: { ...DA_CORE } };

function stored() { try { return localStorage.getItem(KEY); } catch { return null; } }
/** The language this browser shows: the user's choice, or English. */
export const lang = LANGUAGES[stored()] ? stored() : DEFAULT_LANG;
/** True when this browser has never picked a language (then the server's setting is adopted once). */
export const langChosen = () => !!LANGUAGES[stored()];

/** Add translations for one language: addTranslations("da", { "English text": "Dansk tekst" }). */
export function addTranslations(code, dict) { Object.assign((DICT[code] ||= {}), dict); }

/** Switch language for this browser. The page must reload, because labels are built at load time. */
export function setLang(code, { reload = true } = {}) {
  if (!LANGUAGES[code]) return;
  try { localStorage.setItem(KEY, code); } catch {}
  if (reload) location.reload();
}

/** Pick a language: for this browser, and as the app-wide language (phone notifications, new browsers). Reloads. */
export async function chooseLanguage(code) {
  if (!LANGUAGES[code]) return;
  try {
    await fetch("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json", "X-Lang": code },
      body: JSON.stringify({ language: code }) });
  } catch {}
  setLang(code);
}

/** Segmented English / Dansk switch. Bind it with bindLanguagePicker(el). */
export function languagePicker() {
  return `<div class="segmented lang-pick" role="group" aria-label="Language / Sprog">${Object.entries(LANGUAGES).map(([c, name]) =>
    `<button type="button" data-lang="${c}" aria-pressed="${c === lang}" lang="${c}">${name}</button>`).join("")}</div>`;
}
export function bindLanguagePicker(el) {
  el.querySelectorAll("[data-lang]").forEach((b) => b.onclick = () => { if (b.dataset.lang !== lang) chooseLanguage(b.dataset.lang); });
}

export function t(s, vars = {}) {
  const out = (lang !== "en" && DICT[lang][s]) || s;
  return out.replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? "");
}

/** Locale for numbers and dates: use toLocaleString(LOCALE, ...) and localeCompare(x, LOCALE), never a fixed "da-DK". */
export const LOCALE = lang === "da" ? "da-DK" : "en-GB";

// Short labels for a printer's status (display_status from the server).
export const STATUS_LABEL = {
  offline: t("Offline"),
  idle: t("Ready"),
  ready: t("Ready"),
  preparing: t("Preparing"),
  printing: t("Printing"),
  paused: t("Paused"),
  finished: t("Finished"),
  failed: t("Failed"),
  error: t("Error"),
};

// Why a printer needs you ("needs" from the server): label, explanation and icon.
export const NEEDS = {
  clear_plate: { label: t("Clear the plate"), help: t("The print is done. Take it off the plate and press Cleared."), icon: "hand" },
  failed: { label: t("Print failed"), help: t("Remove what's left on the plate and press Cleared."), icon: "alert" },
  paused: { label: t("Paused"), help: t("The print is waiting. Check the printer and press Resume."), icon: "pause" },
  ask_finished: { label: t("Did it finish?"), help: t("The print ended while the printer was offline. Did it finish?"), icon: "hand" },
  error: { label: t("Error"), help: t("The printer reports an error. Check it."), icon: "alert" },
};
export const NEEDS_LABEL = Object.fromEntries(Object.entries(NEEDS).map(([k, v]) => [k, v.label]));

export const STATUS_ICON = {
  offline: "offline", idle: "check", ready: "check", preparing: "thermo", printing: "printer",
  paused: "pause", finished: "check", failed: "alert", error: "alert", clear_plate: "hand",
};

export const PROFILES = {
  hobby: { label: t("Hobby"), icon: "home", count: 1,
    text: t("1–3 printers at home. Simple and clear.") },
  business: { label: t("Small business"), icon: "box", count: 4,
    text: t("You sell prints and have a few printers running.") },
  farm: { label: t("Print farm"), icon: "grid", count: 20,
    text: t("Many printers and batch production. Full overview.") },
  inhouse: { label: t("In-house production"), icon: "building", count: 3,
    text: t("You print parts and tools for your own company. Colleagues send requests.") },
};

const ip = { key: "host", label: t("IP address"), required: true, placeholder: "192.168.1.50",
  hint: t("Give the printer a fixed IP address in your router so it doesn't change.") };

// Printer types: form fields, help and troubleshooting tips shown when a connection test fails.
export const KIND_INFO = {
  bambu: {
    label: "Bambu Lab",
    examples: "X1, P1S, A1, H2D …",
    icon: "printer",
    logo: "bambulab.svg",
    hint: t("Connects directly over your network, without the Bambu cloud."),
    steps: [
      t("Connect the printer to your Wi-Fi, the same network as Spoolmill."),
      t("On the printer's screen: open <b>Settings</b> and find <b>LAN Only Mode</b>. On P1 and A1 it is under <b>WLAN</b>; on X1, H2D and P2S it has its own line."),
      t("Turn on <b>LAN Only Mode</b>, then <b>Developer Mode</b> right below it. No Developer Mode? Update the printer's firmware first."),
      t("Note the <b>IP address</b> and the 8-character <b>Access Code</b> on the same screen."),
      t("The <b>serial number</b> is under <b>Settings → Device</b> and on the sticker on the back. A printer Spoolmill finds by itself needs only the Access Code."),
    ],
    note: t("In LAN Only Mode the Bambu Handy app and cloud printing stop working. Bambu Studio still prints over your network."),
    fields: [
      ip,
      { key: "serial", label: t("Serial number"), required: true, placeholder: "01P00A123456789",
        hint: t("Found under Settings → Device, on the sticker on the back of the printer, or in Bambu Studio.") },
      { key: "access_code", label: t("Access Code"), required: true, secret: true, placeholder: "12345678",
        hint: t("8 characters, on the printer's screen next to LAN Only Mode.") },
    ],
    tips: [
      t("Check that <b>LAN Only Mode</b> and <b>Developer Mode</b> are on."),
      t("The Access Code changes when LAN mode is turned off and on. Copy it again."),
      t("The printer and this computer must be on the same network."),
    ],
  },
  prusalink: {
    label: "Prusa",
    examples: "MK4, CORE One, XL, MINI (PrusaLink)",
    icon: "printer",
    mono: "P",
    hint: t("Connects via PrusaLink, built into newer Prusa printers."),
    steps: [
      t("On the printer's screen: <b>Settings → Network</b>. Connect to Wi-Fi or plug in a network cable."),
      t("Open <b>PrusaLink</b> in the same menu and turn it on if it is off."),
      t("Note the <b>IP address</b> and the <b>password</b> shown there. The user name is <b>maker</b>."),
      t("An older MK3S or MINI without PrusaLink: use <b>OctoPrint</b>."),
    ],
    fields: [
      ip,
      { key: "password", label: t("Password"), required: true, secret: true, placeholder: "",
        hint: t("Found under Settings → Network → PrusaLink. The user is \"maker\".") },
      { key: "username", label: t("Username"), placeholder: "maker", hint: t("Only if you changed it.") },
    ],
    tips: [
      t("Check the password under Settings → Network → PrusaLink."),
      t("Try opening the IP address in a browser. If PrusaLink answers there, the address is right."),
    ],
  },
  moonraker: {
    label: "Klipper",
    examples: "Voron, Creality K1/K2, Sovol, Elegoo …",
    icon: "printer",
    logo: "klipper.svg",
    hint: t("For printers with Klipper and Mainsail or Fluidd."),
    steps: [
      t("Use the same address you open Mainsail or Fluidd with, e.g. 192.168.1.60 or voron.local."),
      t("Nothing to switch on: Moonraker answers on port 7125 by itself."),
      t("Turned on login in Moonraker? Copy the <b>API key</b> from the settings in Mainsail or Fluidd."),
      t("Spoolmill can't connect? Add Spoolmill's network (e.g. 192.168.1.0/24) under <b>trusted_clients</b> in moonraker.conf."),
    ],
    fields: [
      { ...ip, label: t("Address"), placeholder: t("192.168.1.60 or voron.local"),
        hint: t("Port 7125 is used automatically if you don't type one.") },
      { key: "api_key", label: t("API key"), secret: true, hint: t("Only if you turned on login in Moonraker.") },
    ],
    tips: [t("Open the address in a browser and check that Mainsail/Fluidd answers."), t("If you turned on login, the API key must be filled in.")],
  },
  octoprint: {
    label: "OctoPrint",
    examples: t("Prusa, Ender and others via USB"),
    icon: "printer",
    logo: "octoprint.png",
    hint: t("For printers run by OctoPrint, e.g. on a Raspberry Pi."),
    steps: [
      t("In OctoPrint, check that the printer is connected (<b>Connection → Connect</b>)."),
      t("Easiest: when Spoolmill finds OctoPrint, press <b>Approve in OctoPrint</b> and then <b>Allow</b> in the window that opens."),
      t("Or by hand: OctoPrint → Settings (the wrench) → <b>Application Keys</b>. Make a key called Spoolmill and copy it."),
    ],
    fields: [
      { ...ip, label: t("Address"), placeholder: "octopi.local", hint: t("The address you open OctoPrint with.") },
      { key: "api_key", label: t("API key"), required: true, secret: true, hint: t("From Settings → Application Keys.") },
    ],
    tips: [t("Check that the whole API key was copied."), t("The printer must be connected in OctoPrint (the Connect button).")],
  },
  simulator: {
    label: t("Demo printer"),
    examples: t("Try without a real printer"),
    icon: "sparkles",
    hint: t("A made-up printer, so you can try everything without hardware."),
    steps: [],
    fields: [
      { key: "speed", label: t("Speed"), type: "number", default: 60,
        hint: t("60 means an hour-long print takes one minute.") },
    ],
    tips: [],
  },
};
