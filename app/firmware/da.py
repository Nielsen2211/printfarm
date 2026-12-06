"""Danish texts for the firmware module (server side). The browser has its own in static/lang/da/firmware.js."""
from ..i18n import add_translations

add_translations("da", {
    "A file is already being copied to this printer": "Der bliver allerede kopieret en fil til denne printer",
    "An update is already running on this printer": "Der kører allerede en opdatering på denne printer",
    "Check the printer.": "Tjek printeren.",
    "Couldn't download the update: {e}": "Kunne ikke hente opdateringen: {e}",
    "PrintFarm can't download this update by itself. Download it from the maker and choose the file.":
        "PrintFarm kan ikke selv hente denne opdatering. Hent den hos producenten, og vælg filen.",
    "PrintFarm stopped during the update. Check the printer.": "PrintFarm stoppede under opdateringen. Tjek printeren.",
    "PrintFarm's printer network isn't on": "PrintFarms printernetværk er ikke tændt",
    "Prusa printers need the .bbf file": "Prusa-printere skal bruge .bbf-filen",
    "That doesn't look like a firmware file": "Det ligner ikke en firmwarefil",
    "That file name can't be used": "Det filnavn kan ikke bruges",
    "The file is too big": "Filen er for stor",
    "The printer can't reach the internet. Let printers on the printer network reach the internet first.":
        "Printeren kan ikke komme på internettet. Giv først printerne på printernetværket adgang til internettet.",
    "The printer finished, but still reports an older version": "Printeren blev færdig, men melder stadig en ældre version",
    "The printer is already updating something. Try again in a few minutes.":
        "Printeren er allerede i gang med at opdatere noget. Prøv igen om et par minutter.",
    "The update took too long. Check the printer.": "Opdateringen tog for lang tid. Tjek printeren.",
    "There is nothing to update": "Der er intet at opdatere",
    "This printer can't receive update files from PrintFarm": "Denne printer kan ikke modtage opdateringsfiler fra PrintFarm",
    "This printer is updated on its own screen, not from PrintFarm": "Denne printer opdateres på sin egen skærm, ikke fra PrintFarm",
    "Update file copied: {file}": "Opdateringsfil kopieret: {file}",
    "{name} is offline": "{name} er offline",
    "{name} is printing. Update when the print is done.": "{name} printer. Opdatér, når printet er færdigt.",
    "{name} is updated": "{name} er opdateret",
    "{name}: firmware update": "{name}: firmwareopdatering",
    "{name}: the update didn't finish": "{name}: opdateringen blev ikke færdig",
    "{what} was updated.": "{what} blev opdateret.",
    "{what} {latest} is out (you have {version}). Open Firmware in PrintFarm to update.":
        "{what} {latest} er ude (du har {version}). Åbn Firmware i PrintFarm for at opdatere.",
    "Printer": "Printer",
    "Updating firmware": "Opdaterer firmware",
    "This printer can't be updated from PrintFarm": "Denne printer kan ikke opdateres fra PrintFarm",
    "This printer can't receive update files from PrintFarm": "Denne printer kan ikke modtage opdateringsfiler fra PrintFarm",
    "The printer didn't say which firmware it has": "Printeren fortalte ikke, hvilken firmware den har",
})
