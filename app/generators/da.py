"""Danish texts for the generators (English is the source)."""
from ..i18n import add_translations

DA = {
    # generators
    "Label": "Skilt",
    "Name plates, shelf labels and labels for Gridfinity bins, with raised or cut-in text.":
        "Navneskilte, hyldeskilte og skilte til Gridfinity-kasser med hævet eller skåret tekst.",
    "Spool label": "Spoleskilt",
    "A label for the side of a spool with brand, material, colour and temperatures from your stock.":
        "Et skilt til siden af en spole med mærke, materiale, farve og temperaturer fra dit lager.",
    "Filament swatch": "Filamentprøve",
    "A small sample card that shows colour, layer heights and how the filament bridges and overhangs.":
        "Et lille prøvekort, der viser farven, lagtykkelser, og hvordan filamentet klarer broer og udhæng.",
    "Temperature tower": "Temperaturtårn",
    "Each section prints at its own nozzle temperature. Pick the one with the cleanest bridges and least stringing.":
        "Hver sektion printes ved sin egen dysetemperatur. Vælg den med de pæneste broer og færrest tråde.",
    "Retraction test": "Retraction-test",
    "Each section pulls the filament back a different length between the two columns. Pick the one with the least strings.":
        "Hver sektion trækker filamentet en anden længde tilbage mellem de to søjler. Vælg den med færrest tråde.",
    "Flow tower": "Flowtårn",
    "Each section pushes a different amount of filament. Pick the one with closed top surfaces and no blobs.":
        "Hver sektion skubber en anden mængde filament ud. Vælg den med lukkede topflader og ingen klatter.",
    # fields
    "Made for": "Til",
    "Name plate (door, machine, box)": "Navneskilt (dør, maskine, kasse)",
    "Shelf edge": "Hyldekant",
    "Gridfinity bin tab": "Kanten på en Gridfinity-kasse",
    "My own size": "Min egen størrelse",
    "Text": "Tekst",
    "Letters": "Bogstaver",
    "Second line": "Linje 2",
    "Third line": "Linje 3",
    "Bin width": "Kassens bredde",
    "The label fits the tab of a Gridfinity Rebuilt bin.": "Skiltet passer på kanten af en Gridfinity Rebuilt-kasse.",
    "units of 42 mm": "felter à 42 mm",
    "Width": "Bredde",
    "Height": "Højde",
    "Raised": "Hævet",
    "Cut in": "Skåret ind",
    "Mounting": "Ophæng",
    "As usual for this use": "Som det plejer til det",
    "None (glue or tape)": "Intet (lim eller tape)",
    "Screw holes at the sides": "Skruehuller i siderne",
    "Hole at the top": "Hul foroven",
    "Magnet pocket in the back (6 × 2 mm)": "Plads til magnet bagpå (6 × 2 mm)",
    "Raised edge": "Hævet kant",
    "Text alignment": "Tekstens placering",
    "Centred": "Midt på",
    "Left": "Venstre",
    "Brand and material": "Mærke og materiale",
    "Colour": "Farve",
    "Temperatures": "Temperaturer",
    "Size": "Størrelse",
    "70 × 24 mm (side of the spool)": "70 × 24 mm (siden af spolen)",
    "50 × 20 mm (small spools)": "50 × 20 mm (små spoler)",
    "90 × 30 mm (big spools, boxes)": "90 × 30 mm (store spoler, kasser)",
    "Bottom left": "Nederst til venstre",
    "Often the temperature you print it at.": "Tit den temperatur, du printer den ved.",
    "Bottom right": "Nederst til højre",
    "On the top edge": "På den øverste kant",
    "Short, so you find it in a box.": "Kort, så du finder den i en kasse.",
    "Test shapes on the edges (holes, overhang, bridge)": "Testformer på kanterne (huller, udhæng, bro)",
    "Pin hole": "Hul til nål",
    "None": "Ingen",
    "At the top": "Foroven",
    "At the right": "Til højre",
    "Both": "Begge",
    "Start (bottom)": "Start (nederst)",
    "End (top)": "Slut (øverst)",
    "Step": "Trin",
    "Text on the side": "Tekst på siden",
    "Direct drive: about 0.2 to 2 mm. Bowden: about 2 to 7 mm.": "Direct drive: ca. 0,2 til 2 mm. Bowden: ca. 2 til 7 mm.",
    # file names
    "Swatch": "Prøve",
    "Retraction tower": "Retraction-tårn",
    # folders
    "Labels": "Skilte",
    "Filament samples": "Filamentprøver",
    "Calibration": "Kalibrering",
    "Made": "Lavet",
    # errors
    "{what}: write some text.": "{what}: skriv noget tekst.",
    "{what} can be at most {n} characters.": "{what} må højst være {n} tegn.",
    "{what} must be a number.": "{what} skal være et tal.",
    "Write the text for the label.": "Skriv teksten til skiltet.",
    "Screw holes need a label at least 40 mm wide.": "Skruehuller kræver et skilt på mindst 40 mm i bredden.",
    "Pick a spool or write the text for the label.": "Vælg en spole, eller skriv teksten til skiltet.",
    "The step must be more than 0.": "Trinnet skal være mere end 0.",
    "Pick a start and an end that differ.": "Vælg en start og en slutning, der er forskellige.",
    "That makes {n} sections. Use a bigger step (at most {max} sections).":
        "Det giver {n} sektioner. Brug et større trin (højst {max} sektioner).",
    "Unknown generator.": "Ukendt generator.",
    "A model is being made. Wait for it to finish.": "Der bliver lavet en model. Vent til den er færdig.",
    "Turn on the print queue to keep models in the library.": "Slå printkøen til for at gemme modeller i biblioteket.",
    "The model is gone. Make it again.": "Modellen er væk. Lav den igen.",
    "Turn on retraction in the slicer settings: the retraction tower needs it.":
        "Slå retraction til i slicer-indstillingerne: retraction-testen skal bruge det.",
    "This printer uses firmware retraction (G10). Set the length on the printer instead.":
        "Printeren bruger firmware-retraction (G10). Indstil længden på printeren i stedet.",
    "The tower's sections weren't found in the G-code.": "Tårnets sektioner blev ikke fundet i G-koden.",
}

add_translations("da", DA)
