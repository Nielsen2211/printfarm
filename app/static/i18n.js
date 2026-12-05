// Texts. The UI is written in Danish; t() is the single place to add other languages later.
const LANG = {};  // e.g. { en: { "Har brug for dig": "Needs you", ... } }
const lang = (navigator.language || "da").slice(0, 2);

export function t(s, vars = {}) {
  const out = (LANG[lang] && LANG[lang][s]) || s;
  return out.replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? "");
}

export const STATUS_LABEL = {
  offline: t("Offline"),
  idle: t("Klar"),
  ready: t("Klar"),
  preparing: t("Forbereder"),
  printing: t("Printer"),
  paused: t("Pause"),
  finished: t("Færdig"),
  failed: t("Fejlede"),
  error: t("Fejl"),
};

export const NEEDS_LABEL = {
  clear_plate: t("Ryd plade"),
  failed: t("Fejlet print"),
  paused: t("På pause"),
  error: t("Fejl"),
};

const ip = { key: "host", label: t("IP-adresse"), required: true, placeholder: "192.168.1.50",
  hint: t("Giv gerne printeren en fast IP-adresse i din router, så den ikke skifter.") };

export const KIND_INFO = {
  bambu: {
    label: "Bambu Lab",
    hint: t("Forbinder direkte over dit lokale netværk, uden Bambu-skyen. På printeren: slå <b>LAN Only Mode</b> og <b>Developer Mode</b> til under Indstillinger → Netværk."),
    fields: [
      ip,
      { key: "serial", label: t("Serienummer"), required: true, placeholder: "01P00A123456789",
        hint: t("Står på printerens skærm under Indstillinger → Enhed, eller i Bambu Studio.") },
      { key: "access_code", label: t("Adgangskode (Access Code)"), required: true, secret: true, placeholder: "12345678",
        hint: t("8 tegn. Står på printerens skærm under Indstillinger → Netværk.") },
    ],
  },
  moonraker: {
    label: "Klipper (Moonraker / Mainsail / Fluidd)",
    hint: t("For printere med Klipper, fx Voron, Creality K1/K2 med Klipper, Sovol, Elegoo med Klipper."),
    fields: [
      { ...ip, label: t("Adresse"), placeholder: "192.168.1.60 eller voron.local",
        hint: t("Samme adresse som du bruger til Mainsail/Fluidd. Port 7125 bruges, hvis du ikke skriver en.") },
      { key: "api_key", label: t("API-nøgle"), secret: true, hint: t("Kun hvis du har slået login til i Moonraker.") },
    ],
  },
  octoprint: {
    label: "OctoPrint",
    hint: t("For printere der styres af OctoPrint, fx Prusa, Creality Ender eller andre Marlin-printere over USB."),
    fields: [
      { ...ip, label: t("Adresse"), placeholder: "octopi.local", hint: t("Adressen du åbner OctoPrint på.") },
      { key: "api_key", label: t("API-nøgle"), required: true, secret: true,
        hint: t("Opret den i OctoPrint under Indstillinger → Application Keys.") },
    ],
  },
  simulator: {
    label: t("Simulator (test uden printer)"),
    hint: t("En opdigtet printer, så du kan prøve programmet uden rigtig hardware."),
    fields: [
      { key: "speed", label: t("Hastighed"), type: "number", default: 60,
        hint: t("Hvor mange sekunder der går i simulatoren pr. rigtigt sekund. 60 betyder at en time tager et minut.") },
    ],
  },
};
