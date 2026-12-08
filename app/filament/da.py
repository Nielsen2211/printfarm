"""Danish for the filament module's server texts. English -> Danish. See ARCHITECTURE.md, "Language"."""
from ..i18n import add_translations

add_translations("da", {
    "Choose why the spool goes": "Vælg hvorfor rullen skal væk",
    "The printer is printing with this spool. Remove it when the print is done.":
        "Printeren printer med denne rulle. Fjern den, når printet er færdigt.",
    "Unknown state": "Ukendt tilstand",
    "Spool not found": "Rullen findes ikke",
    "Tool {n}": "Værktøj {n}",
    "Choose which printer the spool is in": "Vælg hvilken printer rullen sidder i",
    "Printer not found": "Printeren findes ikke",
    "The spool is empty": "Rullen er tom",
    "The printer doesn't have {what} loaded": "Printeren har ikke {what} i",
    "the right filament": "det rigtige filament",
    "Not enough filament: {left} g left, the print needs {need} g": "For lidt filament: {left} g tilbage, printet skal bruge {need} g",
    "Print not found": "Printet findes ikke",
    "Choose a material": "Vælg et materiale",
    "Could not read Spoolman at {url}. Check the address, e.g. http://192.168.1.20:7912":
        "Kunne ikke læse Spoolman på {url}. Tjek adressen, fx http://192.168.1.20:7912",
    "Filament type not found": "Filamenttypen findes ikke",
    "Give the maker a name": "Giv producenten et navn",
    "Give the place a name": "Giv placeringen et navn",
    "Maker not found": "Producenten findes ikke",
    "Not available": "Ikke tilgængelig",
    "Send grams or meters": "Send gram eller meter",
    "Send use_weight or use_length": "Send use_weight eller use_length",
    "Spool sync (Klipper, OctoPrint)": "Rulle-synk (Klipper, OctoPrint)",
    "{name} is already there": "{name} findes allerede",
    "A place can't go inside itself": "Et sted kan ikke ligge i sig selv",
    "Places can be at most three levels deep": "Steder kan højst være tre niveauer dybe",
    "{name} must be a number": "{name} skal være et tal",
    "{name}: choose one of the options": "{name}: vælg en af mulighederne",
})
