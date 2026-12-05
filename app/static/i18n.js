// Translations. English is the source language: write every user-facing text in English inside t(),
// and put the Danish version in a dictionary under static/lang/da/ (see ARCHITECTURE.md, "Language").
//   t("Clear the plate")                 -> "Tøm pladen" when the user picked Danish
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

export function t(s, vars = {}) {
  const out = (lang !== "en" && DICT[lang][s]) || s;
  return out.replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? "");
}

/** Locale for numbers and dates: use toLocaleString(LOCALE, ...) and localeCompare(x, LOCALE), never a fixed "da-DK". */
export const LOCALE = lang === "da" ? "da-DK" : "en-GB";

// Short labels for a printer's status (display_status from the server).
export const STATUS_LABEL = {
  offline: t("Offline"),
  idle: t("Klar"),
  ready: t("Klar"),
  preparing: t("Gør klar"),
  printing: t("Printer"),
  paused: t("På pause"),
  finished: t("Færdig"),
  failed: t("Fejlede"),
  error: t("Fejl"),
};

// Why a printer needs you ("needs" from the server): label, explanation and icon.
export const NEEDS = {
  clear_plate: { label: t("Tøm pladen"), help: t("Printet er færdigt. Tag det af pladen og tryk Tømt."), icon: "hand" },
  failed: { label: t("Print fejlede"), help: t("Fjern resterne fra pladen og tryk Tømt."), icon: "alert" },
  paused: { label: t("På pause"), help: t("Printet venter. Tjek printeren og tryk Fortsæt."), icon: "pause" },
  error: { label: t("Fejl"), help: t("Printeren melder en fejl. Tjek den."), icon: "alert" },
};
export const NEEDS_LABEL = Object.fromEntries(Object.entries(NEEDS).map(([k, v]) => [k, v.label]));

export const STATUS_ICON = {
  offline: "offline", idle: "check", ready: "check", preparing: "thermo", printing: "printer",
  paused: "pause", finished: "check", failed: "alert", error: "alert", clear_plate: "hand",
};

export const PROFILES = {
  hobby: { label: t("Hobby"), icon: "home", count: 1,
    text: t("1–3 printere derhjemme. Enkelt og overskueligt.") },
  business: { label: t("Lille forretning"), icon: "box", count: 4,
    text: t("Du sælger print og har et par printere kørende.") },
  farm: { label: t("Print farm"), icon: "grid", count: 20,
    text: t("Mange printere og produktion i serier. Fuldt overblik.") },
};

const ip = { key: "host", label: t("IP-adresse"), required: true, placeholder: "192.168.1.50",
  hint: t("Giv gerne printeren en fast IP-adresse i din router, så den ikke skifter.") };

// Printer types: form fields, help and troubleshooting tips shown when a connection test fails.
export const KIND_INFO = {
  bambu: {
    label: "Bambu Lab",
    examples: "X1, P1S, A1, H2D …",
    icon: "printer",
    hint: t("Forbinder direkte over dit netværk, uden Bambu-skyen."),
    steps: [
      t("På printerens skærm: åbn <b>Indstillinger → Netværk</b>."),
      t("Slå <b>LAN Only Mode</b> til, og derefter <b>Developer Mode</b>."),
      t("Skriv <b>IP-adressen</b> og <b>Access Code</b> af fra samme skærm."),
    ],
    fields: [
      ip,
      { key: "serial", label: t("Serienummer"), required: true, placeholder: "01P00A123456789",
        hint: t("Står under Indstillinger → Enhed, på klistermærket bag på printeren eller i Bambu Studio.") },
      { key: "access_code", label: t("Access Code"), required: true, secret: true, placeholder: "12345678",
        hint: t("8 tegn. Står under Indstillinger → Netværk.") },
    ],
    tips: [
      t("Tjek at <b>LAN Only Mode</b> og <b>Developer Mode</b> er slået til."),
      t("Access Code skifter, når LAN-tilstand slås fra og til. Skriv den af igen."),
      t("Printeren og denne computer skal være på samme netværk."),
    ],
  },
  prusalink: {
    label: "Prusa",
    examples: "MK4, CORE One, XL, MINI (PrusaLink)",
    icon: "printer",
    hint: t("Forbinder via PrusaLink, der er indbygget i nyere Prusa-printere."),
    steps: [
      t("På printerens skærm: <b>Indstillinger → Netværk</b>, og tjek at den er på dit Wi-Fi eller kabel."),
      t("Åbn <b>PrusaLink</b> i samme menu. Her står <b>IP-adressen</b> og <b>adgangskoden</b>."),
    ],
    fields: [
      ip,
      { key: "password", label: t("Adgangskode"), required: true, secret: true, placeholder: "",
        hint: t("Står under Indstillinger → Netværk → PrusaLink. Brugeren er \"maker\".") },
      { key: "username", label: t("Brugernavn"), placeholder: "maker", hint: t("Kun hvis du har ændret det.") },
    ],
    tips: [
      t("Tjek adgangskoden under Indstillinger → Netværk → PrusaLink."),
      t("Prøv at åbne IP-adressen i en browser. Svarer PrusaLink dér, er adressen rigtig."),
    ],
  },
  moonraker: {
    label: "Klipper",
    examples: "Voron, Creality K1/K2, Sovol, Elegoo …",
    icon: "printer",
    hint: t("For printere med Klipper og Mainsail eller Fluidd."),
    steps: [t("Brug samme adresse, som du åbner Mainsail eller Fluidd på.")],
    fields: [
      { ...ip, label: t("Adresse"), placeholder: "192.168.1.60 eller voron.local",
        hint: t("Port 7125 bruges automatisk, hvis du ikke skriver en.") },
      { key: "api_key", label: t("API-nøgle"), secret: true, hint: t("Kun hvis du har slået login til i Moonraker.") },
    ],
    tips: [t("Åbn adressen i en browser og tjek, at Mainsail/Fluidd svarer."), t("Har du slået login til, skal API-nøglen udfyldes.")],
  },
  octoprint: {
    label: "OctoPrint",
    examples: "Prusa, Ender og andre via USB",
    icon: "printer",
    hint: t("For printere der styres af OctoPrint, fx på en Raspberry Pi."),
    steps: [t("Åbn OctoPrint → Indstillinger → <b>Application Keys</b>, og lav en nøgle til PrintFarm.")],
    fields: [
      { ...ip, label: t("Adresse"), placeholder: "octopi.local", hint: t("Adressen du åbner OctoPrint på.") },
      { key: "api_key", label: t("API-nøgle"), required: true, secret: true, hint: t("Fra Indstillinger → Application Keys.") },
    ],
    tips: [t("Tjek at API-nøglen er kopieret helt."), t("Printeren skal være forbundet i OctoPrint (knappen Connect).")],
  },
  simulator: {
    label: t("Demo-printer"),
    examples: t("Prøv uden en rigtig printer"),
    icon: "sparkles",
    hint: t("En opdigtet printer, så du kan prøve alt uden hardware."),
    steps: [],
    fields: [
      { key: "speed", label: t("Hastighed"), type: "number", default: 60,
        hint: t("60 betyder, at en times print tager et minut.") },
    ],
    tips: [],
  },
};
