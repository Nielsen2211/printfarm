"""Danish texts for the maintenance module (server side). The browser has its own copy in static/lang/da/maintenance.js."""
from ..i18n import add_translations

TASKS_DA = {
    "Wash the build plate": "Vask printpladen",
    "Warm water and dish soap, rinse and let it dry. Fingerprints are the most common reason prints come loose.":
        "Varmt vand og opvaskemiddel, skyl og lad den tørre. Fingeraftryk er den mest almindelige grund til, at print slipper.",
    "Check the nozzle and hotend": "Tjek dysen og hotenden",
    "Look for filament leaking around the nozzle, a worn tip or a partial clog. Hardened nozzles last longer with CF/GF filament.":
        "Kig efter filament, der siver ud om dysen, en slidt spids eller en begyndende tilstopning. Hærdede dyser holder længere med CF/GF-filament.",
    "Check the nozzle wiper": "Tjek dyseviskeren",
    "Remove filament bits from the wiper and check that it sits flat. Replace it when it is torn.":
        "Fjern filamentrester fra viskeren, og tjek at den sidder plant. Skift den, når den er flænset.",
    "Clean the X-axis carbon rods": "Rens kulfiberstængerne på X-aksen",
    "Wipe with a dry, lint-free cloth (or a little isopropyl alcohol). Never put oil or grease on carbon rods.":
        "Tør af med en tør, fnugfri klud (eller lidt isopropylalkohol). Kom aldrig olie eller fedt på kulfiberstænger.",
    "Clean and oil the Y and Z rods": "Rens og olier Y- og Z-stængerne",
    "Wipe off dust, then add a thin layer of the oil from the accessory box to protect against rust.":
        "Tør støv af, og giv dem et tyndt lag af olien fra tilbehørsæsken, så de ikke ruster.",
    "Clean and grease the Z lead screws": "Rens og smør Z-spindlerne",
    "Wipe off old grease and dust, then add a little fresh grease and move the bed up and down.":
        "Tør gammelt fedt og støv af, kom lidt nyt fedt på, og kør pladen op og ned.",
    "Clean the extruder gears": "Rens tandhjulene i ekstruderen",
    "Brush filament dust out of the extruder gears. More often with CF/GF or soft filament.":
        "Børst filamentstøv ud af ekstruderens tandhjul. Oftere med CF/GF eller blødt filament.",
    "Clean the fans": "Rens blæserne",
    "Blow dust out of the hotend, part-cooling and chamber fans, and check that they spin freely.":
        "Blæs støv ud af hotend-, køle- og kammerblæserne, og tjek at de drejer frit.",
    "Check the filament cutter": "Tjek filamentkniven",
    "Check the blade after 3-5 spools. Replace it if filament changes start to fail.":
        "Tjek kniven efter 3-5 ruller. Skift den, hvis filamentskift begynder at fejle.",
    "Replace the carbon air filter": "Skift kulfilteret",
    "Bambu suggests every 3 months when printing about 8 hours a day, monthly for production.":
        "Bambu anbefaler hver 3. måned ved cirka 8 timers print om dagen, og hver måned ved produktion.",
    "Clean and lubricate the linear rails": "Rens og smør de lineære skinner",
    "Wipe the rails and add a few drops of light oil or grease to the carriages.":
        "Tør skinnerne af, og kom et par dråber tynd olie eller fedt på vognene.",
    "Clean and lubricate the smooth rods": "Rens og smør de glatte stænger",
    "Wipe the rods and add a thin layer of grease to the bearings.": "Tør stængerne af, og kom et tyndt lag fedt på lejerne.",
    "Check belt tension": "Tjek remmenes stramning",
    "Pluck the belts: both sides should sound the same and not flap. Re-tension if prints show ringing or layer shifts.":
        "Knips på remmene: begge sider skal lyde ens og må ikke blafre. Stram dem, hvis printene får ringninger eller forskudte lag.",
    "Check screws, cables and frame": "Tjek skruer, kabler og ramme",
    "Tighten loose screws and check that no cable rubs or is pinched where it moves.":
        "Spænd løse skruer, og tjek at ingen kabler gnider eller bliver klemt, hvor de bevæger sig.",
    "Check the PTFE tube": "Tjek PTFE-slangen",
    "Look for a worn or burned end and gaps at the fittings. Cut a clean end or replace it.":
        "Kig efter en slidt eller brændt ende og huller ved fittings. Skær en ren ende, eller skift den.",
}

add_translations("da", {
    **TASKS_DA,
    "Printer not found": "Printeren findes ikke",
    "Task not found": "Opgaven findes ikke",
    "Give the task a name": "Giv opgaven et navn",
    "Set at least one interval: print hours, prints or days": "Vælg mindst ét interval: printtimer, print eller dage",
    "In maintenance": "I vedligehold",
    "Maintenance is overdue": "Vedligehold er forfaldent",
    "Maintenance": "Vedligehold",
    "Reminders to clean, oil and check your printers after a number of print hours, prints or days.":
        "Påmindelser om at rense, smøre og tjekke dine printere efter et antal printtimer, print eller dage.",
    "{name}: maintenance due": "{name}: tid til vedligehold",
    "Time to: {task}. Mark it as done in PrintFarm when you have done it.":
        "Tid til: {task}. Markér den som udført i PrintFarm, når du har gjort det.",
})
