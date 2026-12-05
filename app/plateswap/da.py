"""Danish texts for the plate changer module (server side). Browser texts: static/lang/da/plateswap.js."""
from ..i18n import add_translations

add_translations("da", {
    "Automatic plate swap": "Automatisk pladeskift",
    "Printers with a plate changer (SwapMod, PlateCycler, 3D-Printomat …) keep printing from the queue all night.":
        "Printere med pladeskifter (SwapMod, PlateCycler, 3D-Printomat …) bliver ved med at printe fra køen hele natten.",
    "Printer not found": "Printeren findes ikke",
    "Unknown plate changer": "Ukendt pladeskifter",
    "Unknown method": "Ukendt metode",
    "Type the G-code or macro that runs the plate changer": "Skriv den G-code eller makro, der kører pladeskifteren",
    "This printer can not receive G-code from PrintFarm. Put the swap code in the slicer's end G-code instead.":
        "Printeren kan ikke modtage G-code fra PrintFarm. Læg i stedet skiftekoden i slicerens slut-G-code.",
    "This printer can not receive G-code from PrintFarm": "Printeren kan ikke modtage G-code fra PrintFarm",
    "This printer has no plate changer": "Printeren har ingen pladeskifter",
    "There is no finished plate to swap": "Der er ingen færdig plade at skifte",
    "This plate changer swaps at the end of each print file. Clear the plate by hand instead.":
        "Denne pladeskifter skifter i slutningen af hver printfil. Tøm pladen i hånden i stedet.",
    "Swapping the plate": "Skifter plade",
    "No empty plates left in the plate changer": "Ikke flere tomme plader i pladeskifteren",
    "{name}: out of empty plates": "{name}: ikke flere tomme plader",
    "The plate changer has used all its plates. Empty the finished plates, load clean ones and press Refilled.":
        "Pladeskifteren har brugt alle sine plader. Tag de færdige plader ud, læg rene i, og tryk Fyldt op.",
    "{name}: plate swap failed": "{name}: pladeskift fejlede",
    "The plate changer did not run ({error}). Check the printer and clear the plate by hand.":
        "Pladeskifteren kørte ikke ({error}). Tjek printeren, og tøm pladen i hånden.",
})
