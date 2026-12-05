"""Danish for the filament module's server texts. English -> Danish. See ARCHITECTURE.md, "Language"."""
from ..i18n import add_translations

add_translations("da", {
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
})
