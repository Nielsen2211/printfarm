"""Danish for the slicer's server texts. English -> Danish. The browser has its own in static/lang/da/slicer.js."""
from ..i18n import add_translations

add_translations("da", {
    "File not found": "Filen findes ikke",
    "This file is already sliced": "Filen er allerede slicet",
    "This file can't be sliced": "Filen kan ikke slices",
    "Install OrcaSlicer first (Settings → Slicer)": "Installér OrcaSlicer først (Indstillinger → Slicer)",
    "Choose printer, quality and filament": "Vælg printer, kvalitet og filament",
    "Slicing failed: {e}": "Slicing mislykkedes: {e}",
    "OrcaSlicer finished but made no file": "OrcaSlicer blev færdig, men lavede ingen fil",
    "No printer presets found": "Fandt ingen printerprofiler",
    "OrcaSlicer is already being installed": "OrcaSlicer er allerede ved at blive installeret",
    "OrcaSlicer is being installed": "OrcaSlicer er ved at blive installeret",
    "There is no program at that path": "Der er intet program på den sti",
    "Not found": "Findes ikke",
    "OrcaSlicer needs a 64-bit system. On a Raspberry Pi, install the 64-bit Raspberry Pi OS.":
        "OrcaSlicer kræver et 64-bit system. På en Raspberry Pi skal du installere 64-bit Raspberry Pi OS.",
    "OrcaSlicer has no version for this computer ({system}).": "OrcaSlicer findes ikke til denne computer ({system}).",
    "This system is too old for OrcaSlicer {version}. It needs Raspberry Pi OS Trixie, Debian 13 or Ubuntu 24.04 or newer.":
        "Systemet er for gammelt til OrcaSlicer {version}. Det kræver Raspberry Pi OS Trixie, Debian 13 eller Ubuntu 24.04 eller nyere.",
    "Couldn't install OrcaSlicer: {e}": "Kunne ikke installere OrcaSlicer: {e}",
    "Couldn't download OrcaSlicer (HTTP {code})": "Kunne ikke hente OrcaSlicer (HTTP {code})",
    "The download was damaged. Try again.": "Filen blev ødelagt under hentningen. Prøv igen.",
    "The download didn't contain OrcaSlicer": "Den hentede fil indeholdt ikke OrcaSlicer",
    "Unknown download type": "Ukendt filtype",
    "Couldn't unpack OrcaSlicer. Install the package squashfs-tools and try again.":
        "Kunne ikke pakke OrcaSlicer ud. Installér pakken squashfs-tools, og prøv igen.",
    "Slicing took too long and was stopped": "Slicing tog for lang tid og blev stoppet",
    "The download isn't an AppImage": "Den hentede fil er ikke en AppImage",
    "OrcaSlicer is missing a system library ({lib}). See Settings → Slicer.":
        "OrcaSlicer mangler et systembibliotek ({lib}). Se Indstillinger → Slicer.",
    "Slicing failed": "Slicing mislykkedes",
    "Slicing failed (code {code})": "Slicing mislykkedes (kode {code})",
    "The file to slice wasn't found": "Filen, der skulle slices, blev ikke fundet",
    "OrcaSlicer couldn't use the chosen printer, quality or filament":
        "OrcaSlicer kunne ikke bruge den valgte printer, kvalitet eller filament",
    "The model file couldn't be read": "Modelfilen kunne ikke læses",
    "OrcaSlicer ran out of memory. Try a simpler model or a computer with more memory":
        "OrcaSlicer løb tør for hukommelse. Prøv en enklere model eller en computer med mere hukommelse",
    "This project file can't be moved to another printer": "Denne projektfil kan ikke flyttes til en anden printer",
    "This project file doesn't fit the chosen printer": "Denne projektfil passer ikke til den valgte printer",
    "The quality in the project file doesn't fit the chosen printer":
        "Kvaliteten i projektfilen passer ikke til den valgte printer",
    "The chosen printer's plate is smaller than the project's": "Den valgte printers plade er mindre end projektets",
    "The models couldn't be arranged on the plate": "Modellerne kunne ikke placeres på pladen",
    "The project was made with a newer slicer": "Projektet er lavet med en nyere slicer",
    "Nothing to slice: the model is too big for the printer, or the plate is empty":
        "Intet at slice: modellen er for stor til printeren, eller pladen er tom",
    "Part of the model is outside the plate": "En del af modellen er uden for pladen",
    "Slicing took too long": "Slicing tog for lang tid",
    "The model has too many details to slice": "Modellen har for mange detaljer til at blive slicet",
    "The filaments need too different temperatures": "Filamenterne kræver for forskellige temperaturer",
    "Objects on the plate collide": "Objekter på pladen støder sammen",
    "Slicing failed. Open the file in OrcaSlicer to see why": "Slicing mislykkedes. Åbn filen i OrcaSlicer for at se hvorfor",
    "Slicing": "Slicing",
    "Slice 3D models (STL, 3MF, OBJ, STEP) with OrcaSlicer right in the app.":
        "Slice 3D-modeller (STL, 3MF, OBJ, STEP) med OrcaSlicer direkte i appen.",
    "The model doesn't fit on the plate. Make it smaller or turn it.": "Modellen kan ikke være på pladen. Gør den mindre eller drej den.",
    "This file has no G-code to show": "Filen har ingen G-code at vise",
})

add_translations("da", {
    "{label}: write a number": "{label}: skriv et tal",
    "{label}: write a whole number": "{label}: skriv et helt tal",
    "{label}: between {min} and {max}": "{label}: mellem {min} og {max}",
    "{label}: on or off": "{label}: til eller fra",
    "{label}: choose one of the options": "{label}: vælg en af mulighederne",
    "“{key}” isn't an OrcaSlicer setting name": "“{key}” er ikke navnet på en OrcaSlicer-indstilling",
    "The value of {key} is too long": "Værdien af {key} er for lang",
    "Too many settings": "For mange indstillinger",
    "Give the settings a name": "Giv indstillingerne et navn",
    "Unknown choice": "Ukendt valg",
    "Infill must be 0 to 100 %": "Fyld skal være 0 til 100 %",
    "Walls must be 1 to 20": "Vægge skal være 1 til 20",
    "You already have settings called {name}": "Du har allerede indstillinger, der hedder {name}",
    "Too many saved settings. Delete some first.": "For mange gemte indstillinger. Slet nogle først.",
    "supports": "support",
    "infill": "fyld",
    "{n} walls": "{n} vægge",
    "brim": "brim",
    "{n} more": "{n} mere",
    "Install OrcaSlicer to slice in the queue (Settings → Slicer)":
        "Installér OrcaSlicer for at slice i køen (Indstillinger → Slicer)",
    "No OrcaSlicer profile fits this printer": "Ingen OrcaSlicer-profil passer til printeren",
    "The slice was lost. Trying again.": "Slicingen gik tabt. Prøver igen.",
    "Cancelled": "Annulleret",
})


def _setting_labels():
    """The labels of the "More settings" list (tuning.py) are translated once, in static/lang/da/slicer.js;
    server error texts that name a setting use the same Danish."""
    import json
    import re
    from pathlib import Path

    from .tuning import SETTINGS
    js = Path(__file__).resolve().parent.parent / "static" / "lang" / "da" / "slicer.js"
    try:
        entries = dict(re.findall(r'^\s*("(?:[^"\\\n]|\\.)*"):\s*("(?:[^"\\\n]|\\.)*"),\s*$', js.read_text("utf-8"), re.M))
    except OSError:
        return
    labels = {s["label"] for s in SETTINGS}
    add_translations("da", {json.loads(k): json.loads(v) for k, v in entries.items() if json.loads(k) in labels})


_setting_labels()
