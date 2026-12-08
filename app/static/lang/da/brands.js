// Danish for the Elegoo, Creality and Anycubic printer types (static/brands.js).
import { addTranslations } from "../../i18n.js";

addTranslations("da", {
  "IP address": "IP-adresse",
  "Tip: give the printer a fixed IP address in your router so it does not change.": "Giv gerne printeren en fast IP-adresse i din router, så den ikke skifter.",
  "Access code": "Adgangskode",

  // Elegoo
  "Centauri Carbon, Centauri Carbon 2 …": "Centauri Carbon, Centauri Carbon 2 …",
  "Connects directly over your network. No account or code needed.": "Forbinder direkte over dit netværk. Ingen konto eller kode.",
  "On the printer's screen: open <b>Settings → Network</b> and connect it to your Wi-Fi.": "På printerens skærm: åbn <b>Indstillinger → Netværk</b>, og forbind den til dit Wi-Fi.",
  "Neptune 4 and OrangeStorm Giga run Klipper: pick <b>Klipper</b> for those.": "Neptune 4 og OrangeStorm Giga kører Klipper: vælg <b>Klipper</b> til dem.",
  "The printer and this computer must be on the same network.": "Printeren og denne computer skal være på samme netværk.",
  "Close Elegoo Slicer's device page or the Elegoo app if the printer says too many are connected.": "Luk enhedssiden i Elegoo Slicer eller Elegoo-appen, hvis printeren siger, at for mange er forbundet.",

  // Creality
  "K1, K1C, K1 Max, K2 Plus, Hi, Ender-3 V3 …": "K1, K1C, K1 Max, K2 Plus, Hi, Ender-3 V3 …",
  "Works with Creality's own firmware. No root and no account needed.": "Virker med Crealitys egen firmware. Ingen root og ingen konto.",
  "On the printer's screen: connect it to your Wi-Fi (the Wi-Fi icon or <b>Settings → Network</b>).": "På printerens skærm: forbind den til dit Wi-Fi (Wi-Fi-ikonet eller <b>Indstillinger → Netværk</b>).",
  "Rooted with Moonraker/Fluidd? Then <b>Klipper</b> works too.": "Rootet med Moonraker/Fluidd? Så virker <b>Klipper</b> også.",
  "Older Ender-3 or Ender-5 without network: use <b>OctoPrint</b>.": "Ældre Ender-3 eller Ender-5 uden netværk: brug <b>OctoPrint</b>.",
  "Creality printers need no code.": "Creality-printere kræver ingen kode.",
  "Check that the printer is on and on the same network (Wi-Fi icon on its screen).": "Tjek at printeren er tændt og på samme netværk (Wi-Fi-ikonet på dens skærm).",
  "Creality Print may be open: that is fine, both can be connected.": "Creality Print må gerne være åben: begge kan være forbundet.",

  // Anycubic
  "Kobra 3, Kobra S1, Kobra 3 Max …": "Kobra 3, Kobra S1, Kobra 3 Max …",
  "Uses the printer's LAN Mode. No Anycubic account needed.": "Bruger printerens LAN-tilstand. Ingen Anycubic-konto.",
  "On the printer's screen: <b>Settings → Network</b>, and connect it to your Wi-Fi.": "På printerens skærm: <b>Indstillinger → Netværk</b>, og forbind den til dit Wi-Fi.",
  "Turn on <b>LAN Mode</b> in the same menu.": "Slå <b>LAN-tilstand</b> (LAN Mode) til i samme menu.",
  "Kobra 2 and older models have no LAN Mode: use <b>OctoPrint</b>, or <b>Klipper</b> with the Rinkhals firmware.": "Kobra 2 og ældre modeller har ingen LAN-tilstand: brug <b>OctoPrint</b>, eller <b>Klipper</b> med Rinkhals-firmwaren.",
  "Turn on <b>LAN Mode</b> on the printer (Settings → Network). In cloud mode it cannot be reached on your network.": "Slå <b>LAN-tilstand</b> til på printeren (Indstillinger → Netværk). I sky-tilstand kan den ikke nås på dit netværk.",
  "No LAN Mode in the menu? Update the printer's firmware.": "Ingen LAN-tilstand i menuen? Opdatér printerens firmware.",
  "Anycubic printers need no code, only <b>LAN Mode</b> switched on (Settings → Network).": "Anycubic-printere kræver ingen kode, kun at <b>LAN-tilstand</b> er slået til (Indstillinger → Netværk).",
  "<b>LAN Mode is off.</b> On the printer: <b>Settings → Network → LAN Mode</b>. Then press the button again.":
    "<b>LAN-tilstand er slået fra.</b> På printeren: <b>Indstillinger → Netværk → LAN-tilstand</b>. Tryk så på knappen igen.",
  "It's on now": "Den er slået til nu",

  // Klipper example list, now that stock Creality has its own type
  "Voron, Sovol, Elegoo Neptune 4, rooted Creality …": "Voron, Sovol, Elegoo Neptune 4, rootet Creality …",
  // Add printer: get the printer ready first
  "Note the <b>IP address</b> shown in the same menu. For a Centauri Carbon that is all.": "Skriv <b>IP-adressen</b> ned, der står i samme menu. For en Centauri Carbon er det alt.",
  "Centauri Carbon 2: open <b>Settings → LAN Only</b>. If an <b>access code</b> is turned on there, note it too.": "Centauri Carbon 2: åbn <b>Indstillinger → LAN Only</b>. Er der slået en <b>adgangskode</b> til dér, så skriv den også ned.",
  "Only for a Centauri Carbon 2 with an access code (Settings → LAN Only).": "Kun til en Centauri Carbon 2 med adgangskode (Indstillinger → LAN Only).",
  "Centauri Carbon 2: check the access code under Settings → LAN Only.": "Centauri Carbon 2: tjek adgangskoden under Indstillinger → LAN Only.",
  "The access code on the printer's screen (Settings → LAN Only).": "Adgangskoden på printerens skærm (Indstillinger → LAN Only).",
  "Note the <b>IP address</b> shown there. Nothing else to switch on: no code, no root, no account.": "Skriv <b>IP-adressen</b> ned, der står dér. Intet andet at slå til: ingen kode, ingen root, ingen konto.",
  "Note the <b>IP address</b> shown there.": "Skriv <b>IP-adressen</b> ned, der står dér.",
});
