"""Danish texts for system updates (English is the source)."""
from ..i18n import add_translations

add_translations("da", {
    "System updates need a small helper. Run this once on the Spoolmill computer (it asks for your password):":
        "Systemopdateringer kræver et lille hjælpeprogram. Kør dette én gang på Spoolmill-computeren (den spørger om din adgangskode):",
    "Spoolmill is not allowed to run the update helper. Run this once on the Spoolmill computer:":
        "Spoolmill må ikke køre opdateringsprogrammet. Kør dette én gang på Spoolmill-computeren:",
    "This computer's system cannot be updated from Spoolmill (no apt or dnf).":
        "Denne computers system kan ikke opdateres fra Spoolmill (hverken apt eller dnf findes).",
    "A system update is already running.": "Der kører allerede en systemopdatering.",
    "The list of updates could not be downloaded. Check the internet connection and try again.":
        "Listen over opdateringer kunne ikke hentes. Tjek internetforbindelsen og prøv igen.",
    "Looking for system updates failed.": "Det lykkedes ikke at lede efter systemopdateringer.",
    "Installing the system updates failed. Spoolmill tried to repair it; see the log.":
        "Installationen af systemopdateringerne fejlede. Spoolmill har prøvet at rette det; se loggen.",
    "The bootloader firmware could not be updated. The other updates were installed.":
        "Bootloader-firmwaren kunne ikke opdateres. De andre opdateringer blev installeret.",
    "The update could not be started.": "Opdateringen kunne ikke startes.",
    "The computer could not be restarted.": "Computeren kunne ikke genstartes.",
    "The update was interrupted (the power went, or it was stopped). Try again: it continues where it stopped.":
        "Opdateringen blev afbrudt (strømmen gik, eller den blev stoppet). Prøv igen: den fortsætter, hvor den slap.",
    "The helper did not answer in time.": "Hjælpeprogrammet svarede ikke i tide.",
    "Something went wrong.": "Noget gik galt.",
    "Wait until the printers are done: {names} is printing. System updates are never installed during a print.":
        "Vent til printerne er færdige: {names} printer. Systemopdateringer installeres aldrig under et print.",
    "Wait until the printers are done: {names} is printing. The computer is never restarted during a print.":
        "Vent til printerne er færdige: {names} printer. Computeren genstartes aldrig under et print.",
})
