"""Bambu Lab error codes explained in plain words, with what to do.

Bambu printers report two kinds of codes over MQTT:

* **HMS** (``print.hms``: ``[{"attr": int, "code": int}]``) shown as ``0700_2000_0002_0001``.
  The first 4 digits are the part (0300 motion/heating, 0500 system, 0700-0707 AMS A-H,
  07FF external spool, 0C00 cameras and AI, 1200 AMS lite, 1800-1807 AMS HT), the third group is the
  level (1 fatal, 2 serious, 3 warning, 4 info).
* **Print errors** (``print.print_error``: int) shown as ``0300_400C``. The 5th digit is the level
  (4 the job stopped, 8 the job is paused, C a notice).

``explain(code)`` returns our own short explanation in every UI language (English and Danish), with
the steps to fix it and a link to Bambu's page. Codes we have not written a text for get a sensible
explanation from the part they come from. If the app has downloaded Bambu's own catalogue (see
``OfficialCatalog``), Bambu's English sentence is added as ``official``.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

LANGS = ("en", "da")
SEVERITY = {"1": "fatal", "2": "serious", "3": "warning", "4": "info"}
ERROR_LEVEL = {"4": "fatal", "8": "serious", "C": "info"}


# ---------------------------------------------------------------- codes
def hms_code(attr: int, code: int) -> str:
    """``{"attr": 0x07002000, "code": 0x00020001}`` -> ``"0700_2000_0002_0001"``."""
    a, c = int(attr) & 0xFFFFFFFF, int(code) & 0xFFFFFFFF
    return f"{a >> 16:04X}_{a & 0xFFFF:04X}_{c >> 16:04X}_{c & 0xFFFF:04X}"


def error_code(value: int) -> str:
    """``50348044`` -> ``"0300_400C"``."""
    v = int(value) & 0xFFFFFFFF
    return f"{v >> 16:04X}_{v & 0xFFFF:04X}"


def _flat(code: str) -> str:
    return re.sub(r"[^0-9A-Fa-f]", "", code or "").upper()


def normalize(code: str) -> str:
    """Accept ``0700_2000_0002_0001``, ``HMS_0700-2000-0002-0001``, ``0700200000020001`` or ``0300400C``."""
    f = _flat(re.sub(r"^\s*HMS[_\s-]*", "", code or "", flags=re.I))
    if len(f) == 16:
        return "_".join(f[i:i + 4] for i in range(0, 16, 4))
    if len(f) == 8:
        return f"{f[:4]}_{f[4:]}"
    raise ValueError("not a Bambu error code")


# ---------------------------------------------------------------- where on the printer
def _letter(unit_hex: str) -> str:
    n = int(unit_hex, 16)
    return chr(ord("A") + n) if 0 <= n < 26 else str(n + 1)


_DEVICE = {"07": ("AMS", "AMS"), "12": ("AMS lite", "AMS lite"), "18": ("AMS HT", "AMS HT")}


def _where(groups: dict) -> dict[str, str]:
    """Plain place names per language, from the named groups a rule matched."""
    dev = groups.get("dev")
    unit = groups.get("unit")
    slot = groups.get("slot")
    if dev and unit is not None:
        if unit in ("FF", "FE"):
            side = {"FF": "", "FE": " (left)"}[unit], {"FF": "", "FE": " (venstre)"}[unit]
            return {"en": f"the external spool holder{side[0]}", "da": f"den eksterne rulleholder{side[1]}"}
        name = _DEVICE.get(dev, ("AMS", "AMS"))
        letter = _letter(unit)
        if slot is not None:
            s = int(slot, 16) + 1
            return {"en": f"{name[0]} {letter}, slot {s}", "da": f"{name[1]} {letter}, plads {s}"}
        return {"en": f"{name[0]} {letter}", "da": f"{name[1]} {letter}"}
    return {"en": "", "da": ""}


# ---------------------------------------------------------------- the texts
@dataclass
class Text:
    title: str
    text: str
    steps: tuple[str, ...] = ()


@dataclass
class Rule:
    kind: str            # "hms" or "error"
    pattern: re.Pattern  # on the flat code (16 or 8 hex digits)
    en: Text
    da: Text
    harmless: bool = False   # a notice, not a fault (e.g. "the print was cancelled")
    severity: str | None = None


RULES: list[Rule] = []


def _unique_groups(pattern: str) -> str:
    """Let a pattern reuse a group name in each alternative (unit, slot ...): the copies get a number."""
    seen: dict[str, int] = {}

    def rename(m):
        name = m.group(1)
        seen[name] = seen.get(name, 0) + 1
        return f"(?P<{name}{seen[name] - 1 if seen[name] > 1 else ''}>"
    return re.sub(r"\(\?P<([a-z]+)>", rename, pattern)


def rule(kind: str, pattern: str, en: tuple, da: tuple, harmless: bool = False, severity: str | None = None):
    RULES.append(Rule(kind, re.compile(f"^(?:{_unique_groups(pattern)})$"), Text(en[0], en[1], tuple(en[2:][0]) if len(en) > 2 else ()),
                      Text(da[0], da[1], tuple(da[2:][0]) if len(da) > 2 else ()), harmless, severity))


AMS = r"(?P<dev>07|12|18)(?P<unit>0[0-7])"
EXT = r"(?P<dev>07)(?P<unit>FF|FE)"
ANY_AMS = r"(?P<dev>07|12|18)(?P<unit>0[0-7]|FF|FE)"

# ---- filament and AMS (the most common ones) -------------------------------------------------
RUNOUT_EN = ("Filament ran out", "{where} is out of filament.",
             ["Put a new spool in {where}.", "Press Resume on the printer (or in Spoolmill) if it doesn't continue by itself."])
RUNOUT_DA = ("Filamentet er sluppet op", "{where} er løbet tør for filament.",
             ["Sæt en ny rulle i {where}.", "Tryk Fortsæt på printeren (eller i Spoolmill), hvis den ikke selv kører videre."])
rule("hms", AMS + r"2(?P<slot>[0-3])000002000[12]", RUNOUT_EN, RUNOUT_DA)
rule("hms", EXT + r"200000020001|" + EXT + r"200000020002", RUNOUT_EN, RUNOUT_DA)
rule("error", ANY_AMS + r"8011", RUNOUT_EN, RUNOUT_DA)
rule("error", r"07FF8030|07FE8030", ("The filament you sliced with is used up",
     "The printer paused because the filament chosen in the slicer has run out.",
     ["Load a new spool of the same filament.", "Press Resume on the printer."]),
     ("Filamentet fra sliceren er brugt op", "Printeren holder pause, fordi det filament, der blev valgt i sliceren, er sluppet op.",
      ["Sæt en ny rulle af samme filament i.", "Tryk Fortsæt på printeren."]))
rule("hms", AMS + r"2(?P<slot>[0-3])0000030001", ("Filament ran out, purging",
     "{where} ran out. The printer is purging the old filament before it goes on.", ["Wait a moment, then refill {where} when it suits you."]),
     ("Filamentet sluppet op, renser", "{where} løb tør. Printeren renser det gamle filament ud, før den fortsætter.",
      ["Vent et øjeblik, og fyld {where} op, når det passer dig."]), harmless=True)
rule("hms", AMS + r"2(?P<slot>[0-3])0000030002", ("Switched to a backup spool",
     "{where} ran out, so the printer switched to another slot with the same filament. Nothing stopped.",
     ["Refill {where} when it suits you."]),
     ("Skiftet til en reserverulle", "{where} løb tør, så printeren skiftede til en anden plads med samme filament. Intet er stoppet.",
      ["Fyld {where} op, når det passer dig."]), harmless=True)
rule("hms", AMS + r"2(?P<slot>[0-3])0000020003", ("Filament broke inside the AMS",
     "The filament from {where} seems to have broken between the AMS and the printer.",
     ["Open the AMS and pull the broken piece out of the slot and the tube.", "Cut the end of the filament straight and load it again.",
      "Old, dry or brittle filament breaks easily. Dry it if it snaps when you bend it."]),
     ("Filamentet er knækket i AMS'en", "Filamentet fra {where} ser ud til at være knækket mellem AMS'en og printeren.",
      ["Åbn AMS'en, og træk det knækkede stykke ud af pladsen og røret.", "Klip enden lige af, og sæt filamentet i igen.",
       "Gammelt, fugtigt eller sprødt filament knækker let. Tør det, hvis det knækker, når du bøjer det."]))
rule("hms", AMS + r"2(?P<slot>[0-3])0000020004|" + EXT + r"200000020004", ("Filament broke in the toolhead",
     "The filament from {where} seems to have broken inside the toolhead.",
     ["Unload the filament on the printer's screen.", "If a piece is stuck, heat the nozzle and pull it out from the top of the toolhead.",
      "Follow Bambu's guide (link below) if it won't come out."]),
     ("Filamentet er knækket i printhovedet", "Filamentet fra {where} ser ud til at være knækket inde i printhovedet.",
      ["Tag filamentet ud via printerens skærm.", "Sidder der et stykke fast, så varm dysen op og træk det ud fra toppen af printhovedet.",
       "Følg Bambus vejledning (link herunder), hvis det ikke vil ud."]))
rule("hms", AMS + r"2(?P<slot>[0-3])0000020005", ("Ran out and the old filament got stuck",
     "{where} ran out, and purging the old filament didn't go as it should.",
     ["Check that no filament is stuck in the tube or the toolhead.", "Load a new spool in {where} and press Resume."]),
     ("Løb tør, og det gamle filament sidder fast", "{where} løb tør, og udrensningen af det gamle filament gik ikke som den skulle.",
      ["Tjek, at der ikke sidder filament fast i røret eller printhovedet.", "Sæt en ny rulle i {where}, og tryk Fortsæt."]))
rule("hms", r"(?P<dev>07)(?P<unit>0[0-7])2[0-3]0000020006", ("Broken tube in the AMS",
     "The AMS found a broken PTFE tube while loading filament.",
     ["Check the tubes inside the AMS and between the AMS and the printer.", "Replace a tube that is cracked or has come loose."]),
     ("Knækket rør i AMS'en", "AMS'en fandt et knækket PTFE-rør, mens den førte filament ind.",
      ["Tjek rørene inde i AMS'en og mellem AMS'en og printeren.", "Skift et rør, der er revnet eller gået løs."]))
CLOG_EN = ("Nozzle clogged or filament stuck", "The extruder can't push filament through. The nozzle may be clogged, or the filament is stuck or too thin.",
           ["Stop the print if the part is ruined.", "Heat the nozzle and push a little filament through by hand. If nothing comes out, do a cold pull or clean the nozzle.",
            "Check that the spool turns freely and the filament isn't tangled."])
CLOG_DA = ("Dysen er stoppet, eller filamentet sidder fast", "Ekstruderen kan ikke skubbe filament igennem. Dysen kan være stoppet, eller filamentet sidder fast eller er for tyndt.",
           ["Stop printet, hvis emnet er ødelagt.", "Varm dysen op og skub lidt filament igennem i hånden. Kommer der intet ud, så lav et cold pull eller rens dysen.",
            "Tjek, at rullen kan dreje frit, og at filamentet ikke er viklet ind i sig selv."])
rule("hms", r"(?P<dev>07|18)(?P<unit>0[0-7])2(?P<slot>[0-3])0000020009|(?P<dev>12)(?P<unit>0[0-7])2(?P<slot>[0-3])0000020006", CLOG_EN, CLOG_DA)
rule("hms", AMS + r"2(?P<slot>[0-3])000002000A", ("Filament stuck in the AMS",
     "The AMS couldn't adjust the filament from {where}. The filament or the buffer may be stuck.",
     ["Check that the spool turns freely.", "Check the buffer behind the printer and the tube to the toolhead."]),
     ("Filamentet sidder fast i AMS'en", "AMS'en kunne ikke justere filamentet fra {where}. Filamentet eller bufferen kan sidde fast.",
      ["Tjek, at rullen kan dreje frit.", "Tjek bufferen bag printeren og røret til printhovedet."]))
TANGLED_EN = ("Spool tangled or stuck", "The motor that pulls filament from {where} is working too hard. The filament is probably tangled or the spool can't turn.",
              ["Take the spool out and check that the filament isn't crossed over itself.", "Make sure the spool turns freely, then load it again and press Resume."])
TANGLED_DA = ("Rullen er viklet ind eller sidder fast", "Motoren, der trækker filament fra {where}, arbejder for hårdt. Filamentet er nok viklet ind i sig selv, eller rullen kan ikke dreje.",
              ["Tag rullen ud, og tjek at filamentet ikke ligger hen over sig selv.", "Sørg for at rullen drejer frit, sæt den i igen, og tryk Fortsæt."])
rule("hms", r"(?P<dev>07|18)(?P<unit>0[0-7])010000020002|(?P<dev>12)(?P<unit>0[0-7])1(?P<slot>[0-3])0000020002|" + EXT + r"600000020001", TANGLED_EN, TANGLED_DA)
rule("error", ANY_AMS + r"8010|" + ANY_AMS + r"8006", TANGLED_EN, TANGLED_DA)
rule("hms", r"(?P<dev>07|12|18)(?P<unit>0[0-7])01000001000[1-5]|(?P<dev>12)(?P<unit>0[0-7])1(?P<slot>[0-3])000001000[13]",
     ("AMS feeder motor problem", "The motor that feeds filament in {where} is slipping or reports a fault.",
      ["Pull the filament out of the AMS hub and restart the AMS (unplug it for 10 seconds).", "If it keeps happening, the feed wheel may be worn: see Bambu's guide."]),
     ("Problem med AMS'ens fremføringsmotor", "Motoren, der fører filament frem i {where}, glider eller melder fejl.",
      ["Træk filamentet ud af AMS-hubben, og genstart AMS'en (tag stikket ud i 10 sekunder).", "Sker det igen, kan fremføringshjulet være slidt: se Bambus vejledning."]))
rule("error", ANY_AMS + r"8004", ("Couldn't pull the filament back",
     "{where} couldn't pull the filament back. The spool may be stuck, or the end of the filament is caught in the path.",
     ["Check that the spool turns freely.", "Pull the filament back by hand if needed, cut the end straight and press Retry."]),
     ("Kunne ikke trække filamentet tilbage", "{where} kunne ikke trække filamentet tilbage. Rullen kan sidde fast, eller enden af filamentet hænger fast undervejs.",
      ["Tjek, at rullen kan dreje frit.", "Træk evt. filamentet tilbage i hånden, klip enden lige og tryk Prøv igen."]))
rule("error", ANY_AMS + r"8005", ("Couldn't feed the filament",
     "{where} couldn't send the filament out.", ["Cut the end of the filament flat and load it again.", "Check that the tubes between the AMS and the printer are connected."]),
     ("Kunne ikke føre filamentet frem", "{where} kunne ikke sende filamentet ud.",
      ["Klip enden af filamentet lige, og sæt det i igen.", "Tjek, at rørene mellem AMS'en og printeren sidder fast."]))
rule("error", ANY_AMS + r"8003", ("Couldn't pull the filament out of the extruder",
     "The filament may be broken inside the extruder, or the extruder is clogged.",
     ["Heat the nozzle and pull the filament out from the top of the toolhead.", "If a piece is stuck inside, follow Bambu's guide (link below)."]),
     ("Kunne ikke trække filamentet ud af ekstruderen", "Filamentet kan være knækket inde i ekstruderen, eller ekstruderen er stoppet.",
      ["Varm dysen op, og træk filamentet ud fra toppen af printhovedet.", "Sidder der et stykke fast, så følg Bambus vejledning (link herunder)."]))
rule("error", ANY_AMS + r"8007|" + ANY_AMS + r"8013|" + ANY_AMS + r"8016", CLOG_EN, CLOG_DA)
CUTTER_EN = ("The filament cutter is stuck", "The printer couldn't cut the filament.",
             ["Check that the cutter lever on the toolhead moves freely and is pushed out.", "Remove any bits of filament around the cutter, then press Retry."])
CUTTER_DA = ("Filamentkniven sidder fast", "Printeren kunne ikke klippe filamentet.",
             ["Tjek, at knivens arm på printhovedet kan bevæge sig frit og står ude.", "Fjern stumper af filament omkring kniven, og tryk Prøv igen."])
rule("error", ANY_AMS + r"800[12]|0300800B", CUTTER_EN, CUTTER_DA)
rule("hms", AMS + r"3(?P<slot>[0-3])0000020002|0500040000020(?:0[1-9A-F]|[1-4][0-9A-F])", ("Spool tag couldn't be read",
     "The RFID tag on a Bambu spool couldn't be read. Printing still works.",
     ["Set the filament type and colour for the slot on the printer or in Bambu Studio."]),
     ("Rullens chip kunne ikke læses", "RFID-chippen på en Bambu-rulle kunne ikke læses. Du kan stadig printe.",
      ["Vælg filamenttype og farve for pladsen på printeren eller i Bambu Studio."]), harmless=True)
rule("hms", AMS + r"35000001000[0-9A-F]", ("AMS humidity sensor problem", "The temperature and humidity sensor in {where} reports a fault.",
     ["Restart the AMS. If it keeps happening, contact Bambu support."]),
     ("Problem med AMS'ens fugtmåler", "Temperatur- og fugtmåleren i {where} melder fejl.",
      ["Genstart AMS'en. Sker det igen, så kontakt Bambus support."]))
rule("error", r"03004008", ("The AMS couldn't change filament", "Changing to the next filament failed.",
     ["Check the AMS and the tube to the toolhead for stuck filament.", "Press Retry, or load the filament again."]),
     ("AMS'en kunne ikke skifte filament", "Skiftet til næste filament mislykkedes.",
      ["Tjek AMS'en og røret til printhovedet for filament, der sidder fast.", "Tryk Prøv igen, eller sæt filamentet i igen."]))
rule("error", r"03004013|" + ANY_AMS + r"8017", ("The AMS is drying", "The printer can't start or change filament while the AMS is drying.",
     ["Stop drying on the printer, or wait until it's done."]),
     ("AMS'en tørrer", "Printeren kan ikke starte eller skifte filament, mens AMS'en tørrer.",
      ["Stop tørringen på printeren, eller vent til den er færdig."]))

# ---- nozzle, extruder, first layer and AI detections ----------------------------------------------
rule("hms", r"030009000002000[1-3]|0C000300000200(?:0E|1C)|0C000300000300(?:0D|10)", CLOG_EN, CLOG_DA)
rule("error", r"03004006|0300800D|03008016|0300801[ACE]|0C008043", CLOG_EN, CLOG_DA)
rule("error", r"03008014", ("Nozzle covered or plate crooked",
     "There is filament stuck around the nozzle, or the build plate isn't lying flat.",
     ["Cancel the print.", "Clean the nozzle (heat it and wipe off the blob), and put the plate back so all four corners line up."]),
     ("Dysen er dækket, eller pladen ligger skævt", "Der sidder filament fast omkring dysen, eller byggepladen ligger ikke fladt.",
      ["Annuller printet.", "Rens dysen (varm den op og tør klumpen af), og læg pladen på igen, så alle fire hjørner passer."]))
rule("hms", r"03001A0000020001|030018000001000[68]|03002D000001000[0-9A-F]", ("Nozzle or plate not as expected",
     "The printer felt something unexpected when it touched the bed: filament on the nozzle, something on the plate, or a crooked plate.",
     ["Clean the nozzle tip and the build plate.", "Check that nothing lies under or on the bed, and that the plate sits flat. Then start again."]),
     ("Dyse eller plade ikke som forventet", "Printeren mærkede noget uventet, da den rørte pladen: filament på dysen, noget på pladen eller en skæv plade.",
      ["Rens dysespidsen og byggepladen.", "Tjek, at intet ligger under eller på pladen, og at pladen ligger fladt. Start så igen."]))
SPAGHETTI_EN = ("Spaghetti detected", "The camera thinks the print has come loose and is turning into a tangle (\"spaghetti\").",
                ["Look at the print (in Spoolmill's camera view or at the printer).", "If it's ruined: stop the print and clear the plate. If it looks fine: press Resume."])
SPAGHETTI_DA = ("Spaghetti fundet", "Kameraet tror, at printet er gået løs og er ved at blive til et virvar (\"spaghetti\").",
                ["Kig på printet (i Spoolmills kameravisning eller ved printeren).", "Er det ødelagt: stop printet og tøm pladen. Ser det fint ud: tryk Fortsæt."])
rule("hms", r"0C00030000030008", SPAGHETTI_EN, SPAGHETTI_DA)
rule("error", r"03008003|0C00C004", SPAGHETTI_EN, SPAGHETTI_DA)
rule("hms", r"0C00030000030007", ("First layer may be bad",
     "The first layer inspection found possible problems.", ["Look at the first layer. If it isn't stuck down well, stop, clean the plate and start again; otherwise press Resume."]),
     ("Første lag ser måske forkert ud", "Kontrollen af første lag fandt mulige fejl.",
      ["Kig på første lag. Sidder det ikke ordentligt fast, så stop, rens pladen og start igen; ellers tryk Fortsæt."]))
CHUTE_EN = ("Waste chute is full", "Purged filament has piled up in the waste chute at the back. The toolhead could hit it.",
            ["Empty the waste chute (behind the printer, where the purged filament comes out).", "Press Resume."])
CHUTE_DA = ("Affaldsskakten er fuld", "Udrenset filament har hobet sig op i affaldsskakten bagpå. Printhovedet kan ramme det.",
            ["Tøm affaldsskakten (bag på printeren, hvor det udrensede filament kommer ud).", "Tryk Fortsæt."])
rule("hms", r"0C00030000030006", CHUTE_EN, CHUTE_DA)
rule("error", r"0300800A|0C008005|0C00C006", CHUTE_EN, CHUTE_DA)
OBJECTS_EN = ("Something is on the build plate", "The camera sees objects on the plate. Usually the last print wasn't taken off.",
              ["Take everything off the build plate.", "Press Resume, or start the print again."])
OBJECTS_DA = ("Der ligger noget på byggepladen", "Kameraet ser genstande på pladen. Som regel er det sidste print ikke taget af.",
              ["Tag alt af byggepladen.", "Tryk Fortsæt, eller start printet igen."])
rule("hms", r"0C00030000020010", OBJECTS_EN, OBJECTS_DA)
rule("error", r"03008017|0500806E|0C00801[57]", OBJECTS_EN, OBJECTS_DA)
PLATE_EN = ("Build plate missing or wrong", "The printer can't find the build plate, it isn't lined up, or it's not the plate the file was sliced for.",
            ["Put the build plate on so all four corners line up with the bed.", "Use the plate type chosen in the slicer, or change it there and send the file again."])
PLATE_DA = ("Byggepladen mangler eller er forkert", "Printeren kan ikke finde byggepladen, den ligger skævt, eller det er ikke den plade, filen er slicet til.",
            ["Læg byggepladen på, så alle fire hjørner passer med sengen.", "Brug den pladetype, der er valgt i sliceren, eller skift den dér og send filen igen."])
rule("hms", r"0C0003000002000C|0C00030000020019", PLATE_EN, PLATE_DA)
rule("error", r"03008019|03008049|05008051|05008062|0500808C|0C008009|0C00800B", PLATE_EN, PLATE_DA)
rule("hms", r"0C0003000002000[245F]|0C000300000200(?:1[2-8])|0C0003000001000[9]|0C000300000300(?:0B|1A)", ("An AI check couldn't run",
     "One of the printer's camera checks (first layer or objects on the plate) didn't work this time. The print goes on.",
     ["Nothing to do now. If it happens often, clean the camera and lidar windows and update the firmware."]),
     ("En AI-kontrol kunne ikke køre", "En af printerens kamerakontroller (første lag eller ting på pladen) virkede ikke denne gang. Printet fortsætter.",
      ["Intet at gøre nu. Sker det tit, så rens kamera- og lidarvinduerne og opdater firmwaren."]), harmless=True)
rule("hms", r"0C00020000020004|0C00020000020006", ("Nozzle height looks wrong",
     "The lidar measured the nozzle too low or too high. It may be worn, tilted or have filament on it.",
     ["Clean the nozzle tip.", "Check that the nozzle is screwed in straight, then run the lidar calibration."]),
     ("Dysehøjden ser forkert ud", "Lidaren målte dysen for lavt eller for højt. Den kan være slidt, skæv eller have filament på sig.",
      ["Rens dysespidsen.", "Tjek, at dysen sidder lige, og kør lidar-kalibreringen."]))
rule("hms", r"0C0001000001000[0-9A-F]|0C0001000002000[0-9A-F]|0C0001000001001[0-9A-F]|0C0001000002001[0-9A-F]",
     ("Camera problem", "A camera in the printer isn't working properly. Printing works, but some checks (like spaghetti detection) are off.",
      ["Clean the camera lens.", "Restart the printer. If it keeps happening, check the camera cable or contact Bambu support."]),
     ("Problem med kameraet", "Et kamera i printeren virker ikke ordentligt. Du kan printe, men nogle kontroller (fx spaghetti) er slået fra.",
      ["Rens kameralinsen.", "Genstart printeren. Sker det igen, så tjek kamerakablet eller kontakt Bambus support."]))

# ---- heating, fans, motion -----------------------------------------------------------------------
rule("hms", r"03000100000[1-3]00[0-9A-F]{2}", ("Heatbed heating problem", "The heatbed's temperature isn't behaving normally.",
     ["Turn the printer off and on again.", "If it comes back, check the heatbed cable and connector under the bed, or contact Bambu support."]),
     ("Problem med varmepladen", "Varmepladens temperatur opfører sig ikke normalt.",
      ["Sluk printeren, og tænd den igen.", "Kommer fejlen igen, så tjek varmepladens kabel og stik under pladen, eller kontakt Bambus support."]))
rule("error", r"03008009|0300A40000010001", ("Heatbed heating problem", "The heatbed's temperature isn't behaving normally.",
     ["Turn the printer off and on again.", "If it comes back, check the heatbed cable and connector under the bed, or contact Bambu support."]),
     ("Problem med varmepladen", "Varmepladens temperatur opfører sig ikke normalt.",
      ["Sluk printeren, og tænd den igen.", "Kommer fejlen igen, så tjek varmepladens kabel og stik under pladen, eller kontakt Bambus support."]))
HOTEND_EN = ("Nozzle heating problem", "The nozzle's temperature isn't behaving normally. The heater or temperature sensor may be loose or faulty.",
             ["Turn the printer off and let it cool down.", "Check that the hotend and its cable are seated properly (see Bambu's guide).",
              "If it keeps happening, the heater or sensor may need replacing."])
HOTEND_DA = ("Problem med dysens opvarmning", "Dysens temperatur opfører sig ikke normalt. Varmelegemet eller temperaturføleren kan sidde løst eller være defekt.",
             ["Sluk printeren, og lad den køle af.", "Tjek, at hotenden og dens kabel sidder ordentligt (se Bambus vejledning).",
              "Sker det igen, skal varmelegeme eller føler måske skiftes."])
rule("hms", r"03000200000[1-3]00[0-9A-F]{2}", HOTEND_EN, HOTEND_DA)
rule("error", r"03008008|03008021|03004020", HOTEND_EN, HOTEND_DA)
FAN_EN = ("A fan is too slow or stopped", "One of the printer's fans isn't spinning as it should. Often a string of filament or dust is caught in it.",
          ["Turn the printer off.", "Look for filament or dust in the fan and remove it. Check that its cable is plugged in.",
           "Turn it on again. If the fan still doesn't spin, it needs replacing."])
FAN_DA = ("En blæser kører for langsomt eller står stille", "En af printerens blæsere snurrer ikke, som den skal. Ofte sidder der en tråd filament eller støv i den.",
          ["Sluk printeren.", "Kig efter filament eller støv i blæseren, og fjern det. Tjek at stikket sidder i.",
           "Tænd igen. Snurrer blæseren stadig ikke, skal den skiftes."])
rule("hms", r"0300(?:03|04|17|31|32|33|35|36)000001000[12]|0300(?:03|04|17|31|32|33|35|36)0000020002", FAN_EN, FAN_DA)
rule("error", r"03004005|03008010", FAN_EN, FAN_DA)
rule("hms", r"030005000001000[0-9A-F]", ("Motor driver too hot", "The motor driver is overheating. Its cooling may be blocked.",
     ["Let the printer cool down, and make sure the vents aren't blocked.", "If it keeps happening, contact Bambu support."]),
     ("Motorstyringen er for varm", "Motorstyringen bliver for varm. Dens køling kan være blokeret.",
      ["Lad printeren køle af, og sørg for at ventilationen ikke er blokeret.", "Sker det igen, så kontakt Bambus support."]))
rule("hms", r"0300(?:06|07|08|09|13|14|15|16|1C|1D)000001000[0-9A-F]|0300180000010001|030018000001000[347C]",
     ("Motor or sensor fault", "A motor or one of its sensors reports an electrical fault.",
      ["Turn the printer off and check that the cables to the toolhead and motors are plugged in firmly.", "If it comes back, contact Bambu support."]),
     ("Fejl på motor eller føler", "En motor eller en af dens følere melder en elektrisk fejl.",
      ["Sluk printeren, og tjek at kablerne til printhovedet og motorerne sidder godt fast.", "Kommer det igen, så kontakt Bambus support."]))
rule("error", r"0300801D|0300400E", ("Motor or sensor fault", "A motor or one of its sensors reports an electrical fault.",
     ["Turn the printer off and check that the cables to the toolhead and motors are plugged in firmly.", "If it comes back, contact Bambu support."]),
     ("Fejl på motor eller føler", "En motor eller en af dens følere melder en elektrisk fejl.",
      ["Sluk printeren, og tjek at kablerne til printhovedet og motorerne sidder godt fast.", "Kommer det igen, så kontakt Bambus support."]))
HOMING_EN = ("The printer couldn't find its starting position", "Homing failed: the toolhead or bed couldn't move to its end position.",
             ["Check that nothing blocks the toolhead or the bed (filament, tools, parts under the bed).", "Move the toolhead by hand (printer off): it should glide easily.",
              "Turn the printer on and try again."])
HOMING_DA = ("Printeren kunne ikke finde sin startposition", "Homing mislykkedes: printhovedet eller pladen kunne ikke køre ud til sin endeposition.",
             ["Tjek, at intet blokerer printhovedet eller pladen (filament, værktøj, ting under pladen).", "Flyt printhovedet i hånden (printeren slukket): det skal glide let.",
              "Tænd printeren, og prøv igen."])
rule("hms", r"030020000001000[0-9A-F]|0300180000010005|03002C0000010001", HOMING_EN, HOMING_DA)
rule("error", r"0300400[09]|03004014|03008022", HOMING_EN, HOMING_DA)
rule("error", r"03004002", ("Bed levelling failed", "Auto bed levelling didn't finish, so the print was stopped.",
     ["Clean the build plate and the nozzle tip.", "Make sure the plate sits flat and nothing is under it, then start again."]),
     ("Sengekalibrering mislykkedes", "Den automatiske kalibrering af pladen blev ikke færdig, så printet blev stoppet.",
      ["Rens byggepladen og dysespidsen.", "Sørg for, at pladen ligger fladt og intet er under den, og start igen."]))
rule("hms", r"0300(?:0A|0B|0C|1B)000001000[0-9A-F]", ("Bed sensor felt something", "A sensor under the bed felt an unexpected force. Something may touch the bed.",
     ["Check that nothing touches the bed or is stuck under it, and that the bed isn't resting on anything.", "Restart the printer."]),
     ("Pladens føler mærkede noget", "En føler under pladen mærkede en uventet kraft. Noget kan røre pladen.",
      ["Tjek, at intet rører pladen eller sidder fast under den.", "Genstart printeren."]))
rule("hms", r"0300(?:10|11)000002000[123]",
     ("Belt may be loose", "The X or Y axis vibrates differently than it should. A belt may be loose or the rails dirty.",
      ["Clean the rails.", "Check belt tension (see Bambu's guide), then run the calibration again."]),
     ("Remmen kan være løs", "X- eller Y-aksen vibrerer anderledes, end den skal. En rem kan være løs, eller skinnerne beskidte.",
      ["Rens skinnerne.", "Tjek remmens stramning (se Bambus vejledning), og kør kalibreringen igen."]))
rule("error", r"0300800C", ("Layer shift fixed", "The printer noticed skipped steps (a layer shift) and corrected itself.",
     ["Look at the print: if the layers are shifted, stop and start again. Otherwise press Resume."]),
     ("Lagforskydning rettet", "Printeren opdagede overspringning af skridt (lagforskydning) og rettede sig selv.",
      ["Kig på printet: er lagene forskudt, så stop og start igen. Ellers tryk Fortsæt."]))

# ---- chamber, door, safety ------------------------------------------------------------------------
DOOR_EN = ("Door or lid is open", "The front door or the top cover is open, so the printer paused.", ["Close the door and the top cover.", "Press Resume."])
DOOR_DA = ("Låge eller låg er åben", "Frontlågen eller topdækslet er åbent, så printeren holder pause.", ["Luk lågen og topdækslet.", "Tryk Fortsæt."])
rule("hms", r"03009[67]0000010001|03009[67]0000030001", DOOR_EN, DOOR_DA)
rule("error", r"0300800F|03008042|0300404B", DOOR_EN, DOOR_DA)
HOT_EN = ("It's too hot inside the printer", "The chamber (or a part of the printer) is too hot.",
          ["Open the top cover and the front door to cool it down.", "Avoid printing PLA in a closed, hot printer; lower the room temperature if you can."])
HOT_DA = ("Der er for varmt i printeren", "Kammeret (eller en del af printeren) er for varmt.",
          ["Åbn topdækslet og frontlågen, så den kan køle af.", "Undgå at printe PLA i en lukket, varm printer; sænk rumtemperaturen, hvis du kan."])
rule("hms", r"0300A[12]0000010001|030094000003000[12]|0300A70000030001|0500040000020007", HOT_EN, HOT_DA)
rule("error", r"0300806[2-5]|03008018", HOT_EN, HOT_DA)
rule("hms", r"0300A400000100(?:0[0-9A-F])", ("Too hot to start", "The nozzle, bed or chamber is still too hot to start this job.",
     ["Wait until the printer has cooled down to room temperature, then start again."]),
     ("For varm til at starte", "Dysen, pladen eller kammeret er stadig for varmt til at starte dette job.",
      ["Vent til printeren er kølet af til stuetemperatur, og start så igen."]))
rule("error", r"0300404D|03004001", ("Too hot to start", "The nozzle, bed or chamber is still too hot to start this job.",
     ["Wait until the printer has cooled down to room temperature, then start again."]),
     ("For varm til at starte", "Dysen, pladen eller kammeret er stadig for varmt til at starte dette job.",
      ["Vent til printeren er kølet af til stuetemperatur, og start så igen."]))
rule("hms", r"03009[0-4]000001000[0-9A-F]|03009[0-4]000001001[0-9A-F]|0300940000020003", ("Chamber heating problem",
     "The chamber heater or one of its sensors isn't working as it should.",
     ["Close the door and top cover fully.", "Restart the printer. If it comes back, contact Bambu support."]),
     ("Problem med kammervarmen", "Kammerets varmelegeme eller en af dets følere virker ikke, som det skal.",
      ["Luk lågen og topdækslet helt.", "Genstart printeren. Kommer det igen, så kontakt Bambus support."]))
FIRE_EN = ("Fire detected", "The printer detected flames inside the chamber.",
           ["Go to the printer now. Turn it off at the power switch if it's safe.", "Don't open the door if there are flames; keep a fire extinguisher at hand."])
FIRE_DA = ("Brand opdaget", "Printeren har opdaget flammer inde i kammeret.",
           ["Gå til printeren nu. Sluk den på kontakten, hvis det er sikkert.", "Åbn ikke lågen, hvis der er flammer; hav en brandslukker klar."])
rule("error", r"03008044|0300C056", FIRE_EN, FIRE_DA, severity="fatal")

# ---- pauses and job events ---------------------------------------------------------------------
rule("error", r"03008013", ("Paused by you", "Someone paused the print.", ["Press Resume when you're ready."]),
     ("Sat på pause af dig", "Nogen har sat printet på pause.", ["Tryk Fortsæt, når du er klar."]), harmless=True)
rule("error", r"03008001", ("Planned pause", "The print file has a pause in it, e.g. to swap colour or insert a magnet.",
     ["Do what the pause was for, then press Resume."]),
     ("Planlagt pause", "Printfilen har en pause indbygget, fx for at skifte farve eller lægge en magnet i.",
      ["Gør det, pausen var til, og tryk Fortsæt."]), harmless=True)
rule("error", r"03008000", ("Paused", "The print was paused for an unknown reason.", ["Check the printer, then press Resume."]),
     ("På pause", "Printet blev sat på pause af ukendt grund.", ["Tjek printeren, og tryk Fortsæt."]))
rule("error", r"0300400C", ("Print cancelled", "The last print was cancelled.", ["Clear the plate before the next print."]),
     ("Print annulleret", "Det sidste print blev annulleret.", ["Tøm pladen før næste print."]), harmless=True)
rule("error", r"03008007|0300400D", ("Power was lost during a print",
     "The printer lost power while printing.", ["If the part is still stuck to the plate, you can try Resume on the printer.", "Otherwise clear the plate and start again."]),
     ("Strømmen gik under et print", "Printeren mistede strømmen, mens den printede.",
      ["Sidder emnet stadig fast på pladen, kan du prøve Fortsæt på printeren.", "Ellers tøm pladen og start igen."]))
rule("hms", r"0300410000010001", ("Power is unstable", "The printer's supply voltage dropped, so power-loss protection kicked in.",
     ["Plug the printer straight into a wall socket (not a long extension cord) and avoid sharing with heaters."]),
     ("Strømmen er ustabil", "Printerens spænding faldt, så beskyttelsen mod strømsvigt slog til.",
      ["Sæt printeren direkte i en stikkontakt (ikke en lang forlængerledning), og del ikke med varmeapparater."]))
FILE_EN = ("Print file problem", "The printer couldn't read or find the print file.",
           ["Send the file again from Spoolmill or the slicer.", "If you use an SD card or USB stick, check that it's inserted and not full."])
FILE_DA = ("Problem med printfilen", "Printeren kunne ikke læse eller finde printfilen.",
           ["Send filen igen fra Spoolmill eller sliceren.", "Bruger du SD-kort eller USB-stik, så tjek at det sidder i og ikke er fuldt."])
rule("hms", r"050004000001000[1-4]", FILE_EN, FILE_DA)
rule("error", r"0300800E|05008013", FILE_EN, FILE_DA)
STORAGE_EN = ("Storage is full", "There isn't enough free space on the printer's SD card or USB stick.",
              ["Delete old files from the card or stick (on the printer's screen or in Bambu Studio).", "Or use a bigger card."])
STORAGE_DA = ("Lageret er fuldt", "Der er ikke plads nok på printerens SD-kort eller USB-stik.",
              ["Slet gamle filer fra kortet eller stikket (på printerens skærm eller i Bambu Studio).", "Eller brug et større kort."])
rule("hms", r"050001000003000[4-7]|0500030000020020", STORAGE_EN, STORAGE_DA)
rule("error", r"05004006", STORAGE_EN, STORAGE_DA)
rule("hms", r"050002000002000[0-9A-F]", ("Printer can't reach the internet",
     "The printer can't connect to Bambu's cloud. In LAN Only Mode (which Spoolmill uses) this is normal and nothing to worry about.",
     ["If you don't use Bambu's cloud or app, you can ignore this."]),
     ("Printeren kan ikke nå internettet", "Printeren kan ikke forbinde til Bambus sky. I LAN Only Mode (som Spoolmill bruger) er det normalt og intet at bekymre sig om.",
      ["Bruger du ikke Bambus sky eller app, kan du se bort fra det."]), harmless=True)
rule("hms", r"050003000001000[0-9A-F]|050003000001002[0-9A-F]", ("Printer system problem", "Part of the printer's system stopped working properly.",
     ["Restart the printer.", "If it keeps happening, update the firmware or contact Bambu support."]),
     ("Problem i printerens system", "En del af printerens system holdt op med at virke ordentligt.",
      ["Genstart printeren.", "Sker det igen, så opdater firmwaren eller kontakt Bambus support."]))
rule("hms", r"05000400000100(?:4[0-9A-F]|5[0-9A-F])|0500030000010025|050003000001000E", ("Firmware update needed",
     "A part (e.g. the AMS) has firmware that doesn't match the printer.", ["Update the firmware on the printer's Firmware page or in Bambu Studio."]),
     ("Firmwareopdatering mangler", "En del (fx AMS'en) har firmware, der ikke passer til printeren.",
      ["Opdater firmwaren på printerens firmware-side eller i Bambu Studio."]))
rule("error", r"05008089", ("Paused for a check", "The printer paused because its presence check failed.", ["Go to the printer, check it, and press Resume."]),
     ("Pause til kontrol", "Printeren holdt pause, fordi dens kontrol af tilstedeværelse fejlede.", ["Gå til printeren, tjek den, og tryk Fortsæt."]))


# ---- fallbacks by part ---------------------------------------------------------------------------
def _fallback(kind: str, flat: str) -> tuple[Text, Text, dict]:
    head = flat[:4]
    groups = {}
    m = re.match(r"(07|12|18)(0[0-7]|FF|FE)", head)
    if m:
        groups = {"dev": m.group(1), "unit": m.group(2)}
        if kind == "hms" and m.group(2) not in ("FF", "FE") and flat[4] == "2" and flat[5] in "0123":
            groups["slot"] = flat[5]
        return (Text("Filament or AMS problem", "{where} reports a problem with the filament or the AMS.",
                     ("Check that the filament isn't tangled or stuck and that the spool turns freely.", "Read Bambu's text below for details.")),
                Text("Problem med filament eller AMS", "{where} melder et problem med filamentet eller AMS'en.",
                     ("Tjek, at filamentet ikke er viklet ind eller sidder fast, og at rullen drejer frit.", "Læs Bambus tekst herunder for detaljer.")),
                groups)
    part = {
        "0300": (("Problem with motion or heating", "The printer reports a problem with its motors, heaters, fans or sensors."),
                 ("Problem med bevægelse eller varme", "Printeren melder et problem med motorer, varmelegemer, blæsere eller følere.")),
        "0500": (("Printer system notice", "The printer's system reports something (storage, network, firmware or a module)."),
                 ("Besked fra printerens system", "Printerens system melder noget (lager, netværk, firmware eller et modul).")),
        "0C00": (("Camera or AI check", "One of the printer's cameras or AI checks reports something."),
                 ("Kamera eller AI-kontrol", "Et af printerens kameraer eller AI-kontroller melder noget.")),
    }.get(head, (("Printer message", "The printer reports a code Spoolmill doesn't have a text for yet."),
                 ("Besked fra printeren", "Printeren melder en kode, som Spoolmill endnu ikke har en tekst til.")))
    return (Text(part[0][0], part[0][1], ("Look at the printer's screen.", "Read Bambu's text below, or open Bambu's page for the code.")),
            Text(part[1][0], part[1][1], ("Kig på printerens skærm.", "Læs Bambus tekst herunder, eller åbn Bambus side for koden.")),
            groups)


# ---------------------------------------------------------------- links
def wiki_series(model: str | None) -> str:
    m = (model or "").upper().replace(" ", "")
    for prefix, series in (("X1", "x1"), ("P1", "p1"), ("A1", "A1"), ("H2S", "h2s"), ("H2", "h2"), ("P2", "p2s")):
        if m.startswith(prefix):
            return series
    return "x1"


def link_for(code: str, model: str | None = None) -> str:
    if len(_flat(code)) == 16:
        return f"https://wiki.bambulab.com/en/{wiki_series(model)}/troubleshooting/hmscode/{normalize(code)}"
    return "https://wiki.bambulab.com/en/hms/error-code"


# ---------------------------------------------------------------- Bambu's own catalogue (optional)
class OfficialCatalog:
    """Bambu's English sentence for every code, downloaded once a week if the app may go online.

    Bambu Studio fetches the same list. It is only used as an extra line under our own explanation.
    """

    URL = "https://e.bambulab.com/query.php?lang=en"
    MAX_AGE_S = 7 * 24 * 3600

    def __init__(self, path: Path | None = None):
        self.path = path
        self.texts: dict[str, str] = {}
        if path and path.exists():
            self._load(path.read_text("utf-8"))

    def _load(self, raw: str) -> int:
        data = json.loads(raw).get("data") or {}
        texts = {}
        for group in ("device_hms", "device_error"):
            for item in (data.get(group) or {}).get("en") or []:
                if item.get("ecode") and item.get("intro"):
                    texts[_flat(item["ecode"])] = " ".join(str(item["intro"]).split())
        self.texts = texts
        return len(texts)

    def get(self, code: str) -> str | None:
        return self.texts.get(_flat(code))

    def stale(self) -> bool:
        return not self.path or not self.path.exists() or time.time() - self.path.stat().st_mtime > self.MAX_AGE_S

    async def refresh(self) -> int:
        import httpx
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(self.URL)
            r.raise_for_status()
            n = self._load(r.text)
        if n and self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(r.text, "utf-8")
        return n


CATALOG = OfficialCatalog()


def set_catalog(catalog: OfficialCatalog) -> None:
    global CATALOG
    CATALOG = catalog


# ---------------------------------------------------------------- explain
def _fill(t: Text, where: str) -> dict:
    w = where or ""
    sub = lambda s: s.replace("{where}", w).replace("  ", " ")  # noqa: E731
    title, text = sub(t.title), sub(t.text)
    if text[:1].islower():
        text = text[0].upper() + text[1:]
    return {"title": title, "text": text, "steps": [sub(s)[0].upper() + sub(s)[1:] for s in t.steps]}


def explain(code: str, model: str | None = None) -> dict:
    """Plain explanation of a Bambu code in every UI language.

    ``{"code", "kind", "severity", "harmless", "link", "official", "en": {title, text, steps}, "da": {...}}``
    """
    norm = normalize(code)
    flat = _flat(norm)
    kind = "hms" if len(flat) == 16 else "error"
    found = None
    for r in RULES:
        if r.kind != kind:
            continue
        m = r.pattern.match(flat)
        if m:
            found = (r, {k.rstrip("0123456789"): v for k, v in m.groupdict().items() if v is not None})
            break
    if found:
        r, groups = found
        texts, harmless = {"en": r.en, "da": r.da}, r.harmless
        sev = r.severity
    else:
        en, da, groups = _fallback(kind, flat)
        texts, harmless, sev = {"en": en, "da": da}, False, None
    if not sev:
        sev = SEVERITY.get(flat[8:12].lstrip("0")[:1] or "", "serious") if kind == "hms" else ERROR_LEVEL.get(flat[4], "serious")
        if harmless and sev in ("fatal", "serious"):
            sev = "info"
    where = _where(groups)
    out = {"code": norm, "kind": kind, "severity": sev, "harmless": harmless, "known": bool(found),
           "link": link_for(norm, model), "official": CATALOG.get(norm)}
    for lang in LANGS:
        out[lang] = _fill(texts[lang], where[lang])
    return out


SEVERITY_ORDER = {"fatal": 0, "serious": 1, "warning": 2, "info": 3}


def explain_report(p: dict, model: str | None = None) -> list[dict]:
    """All codes in a Bambu ``print`` report, worst first."""
    out, seen = [], set()
    pe = p.get("print_error") or 0
    try:
        pe = int(pe)
    except (TypeError, ValueError):
        pe = 0
    if pe:
        c = error_code(pe)
        seen.add(c)
        out.append(explain(c, model))
    for h in p.get("hms") or []:
        try:
            c = hms_code(h.get("attr", 0), h.get("code", 0))
        except (TypeError, ValueError, AttributeError):
            continue
        if c not in seen:
            seen.add(c)
            out.append(explain(c, model))
    out.sort(key=lambda a: (a["harmless"], SEVERITY_ORDER.get(a["severity"], 9)))
    return out
