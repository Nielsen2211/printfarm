"""Danish texts for the Gridfinity generator (English is the source)."""
from ..i18n import add_translations

DA = {
    # choices
    "{what} must be a whole number.": "{what} skal være et helt tal.",
    "{what} must be from {lo} to {hi}.": "{what} skal være fra {lo} til {hi}.",
    "Use true or false.": "Brug sand eller falsk.",
    "Unknown choice for {what}.": "Ukendt valg for {what}.",
    "Unknown kind of Gridfinity part.": "Ukendt slags Gridfinity-del.",
    "Width": "Bredde",
    "Depth": "Dybde",
    "Height": "Højde",
    "Rooms across": "Rum på tværs",
    "Rooms front to back": "Rum forfra og bagud",
    "Drawer width": "Skuffens bredde",
    "Drawer depth": "Skuffens dybde",
    "label tab": "etiketkant",
    "holes": "huller",
    "style": "type",
    # OpenSCAD
    "OpenSCAD needs a 64-bit system. On a Raspberry Pi, install the 64-bit Raspberry Pi OS.":
        "OpenSCAD kræver et 64-bit-system. På en Raspberry Pi skal du installere 64-bit Raspberry Pi OS.",
    "OpenSCAD has no version for this computer ({system}).": "OpenSCAD findes ikke til denne computer ({system}).",
    "OpenSCAD is already being installed": "OpenSCAD er ved at blive installeret",
    "OpenSCAD is being installed": "OpenSCAD er ved at blive installeret",
    "Couldn't reach openscad.org (HTTP {code})": "Kunne ikke nå openscad.org (HTTP {code})",
    "openscad.org has no OpenSCAD for this computer right now": "openscad.org har ingen OpenSCAD til denne computer lige nu",
    "openscad.org gave no checksum for the download, so it wasn't installed":
        "openscad.org gav ingen kontrolsum for filen, så den blev ikke installeret",
    "Couldn't download OpenSCAD (HTTP {code})": "Kunne ikke hente OpenSCAD (HTTP {code})",
    "The download was damaged. Try again.": "Filen blev beskadiget under hentningen. Prøv igen.",
    "Couldn't install OpenSCAD: {e}": "Kunne ikke installere OpenSCAD: {e}",
    "The download didn't contain OpenSCAD": "Filen indeholdt ikke OpenSCAD",
    "Unknown download type": "Ukendt filtype",
    "Couldn't unpack OpenSCAD. Install the package squashfs-tools and try again.":
        "Kunne ikke pakke OpenSCAD ud. Installer pakken squashfs-tools, og prøv igen.",
    "OpenSCAD isn't installed yet": "OpenSCAD er ikke installeret endnu",
    "OpenSCAD took too long and was stopped": "OpenSCAD var for længe om det og blev stoppet",
    "OpenSCAD is missing a system library ({lib}).": "OpenSCAD mangler et systembibliotek ({lib}).",
    "OpenSCAD is missing a system library ({lib}). On Raspberry Pi OS, Debian or Ubuntu, run: sudo apt install {pkg}":
        "OpenSCAD mangler et systembibliotek ({lib}). På Raspberry Pi OS, Debian eller Ubuntu skal du køre: sudo apt install {pkg}",
    "This OpenSCAD is too old for Gridfinity Rebuilt. Let Spoolmill install its own copy instead.":
        "Denne OpenSCAD er for gammel til Gridfinity Rebuilt. Lad Spoolmill installere sin egen i stedet.",
    "OpenSCAD stopped: {error}": "OpenSCAD stoppede: {error}",
    "OpenSCAD couldn't make the model (code {code})": "OpenSCAD kunne ikke lave modellen (kode {code})",
    "OpenSCAD couldn't make the model: {e}": "OpenSCAD kunne ikke lave modellen: {e}",
    "OpenSCAD can't start on this computer: {error}": "OpenSCAD kan ikke starte på denne computer: {error}",
    "the program wasn't found": "programmet blev ikke fundet",
    "OpenSCAD couldn't make the model (code {code}): {error}": "OpenSCAD kunne ikke lave modellen (kode {code}): {error}",
    "OpenSCAD isn't offered as a download for this computer. Run this once in a terminal on it, and "
    "Spoolmill's installer adds it: sudo {cmd}":
        "OpenSCAD findes ikke som download til denne computer. Kør dette én gang i en terminal på den, så "
        "tilføjer Spoolmills installer det: sudo {cmd}",
    "OpenSCAD isn't offered as a download for this computer. Install the package openscad-nightly from "
    "OpenSCAD's apt repository (see openscad.org/downloads).":
        "OpenSCAD findes ikke som download til denne computer. Installer pakken openscad-nightly fra "
        "OpenSCADs apt-kilde (se openscad.org/downloads).",
    "There is no program at that path": "Der er intet program på den sti",
    # making and saving
    "A part is being made. Wait for it to finish.": "Der bliver lavet en del. Vent til den er færdig.",
    "The part is gone. Make it again.": "Delen findes ikke længere. Lav den igen.",
    "Turn on the print queue to keep parts in the library.": "Slå printkøen til for at gemme dele i biblioteket.",
    "Turn on the print queue to print from here.": "Slå printkøen til for at printe herfra.",
}

add_translations("da", DA)
