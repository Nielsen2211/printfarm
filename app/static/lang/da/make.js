// Danish for the generators page (pages/make.js). Field names and choices come from the server (app/generators/da.py).
import { addTranslations } from "../../i18n.js";

addTranslations("da", {
  "Make": "Lav selv",
  "Labels, filament samples and test prints, made to your measure on this computer.": "Skilte, filamentprøver og testprint, lavet efter dine mål på denne computer.",
  "All generators": "Alle generatorer",
  "Labels": "Skilte",
  "Storage": "Opbevaring",
  "Calibration": "Kalibrering",
  "Choices": "Valg",
  "Start over": "Start forfra",
  "Fill in from a spool": "Udfyld fra en spole",
  "Loading spools …": "Henter spoler …",
  "Choose a spool …": "Vælg en spole …",
  "bed {t} °C": "plade {t} °C",
  "{n} sections, bottom to top: {list}": "{n} sektioner, nedefra og op: {list}",
  "Model: {name} by {by} ({license}).": "Model: {name} af {by} ({license}).",
  "Model made for Spoolmill ({license}).": "Model lavet til Spoolmill ({license}).",
  "Made on this computer with OpenSCAD.": "Lavet på denne computer med OpenSCAD.",
  "It is installed from the Gridfinity page, with one click, and then works for every generator.": "Det installeres med ét klik fra Gridfinity-siden og virker derefter til alle generatorer.",
  "Pick your choices and make it. You see it here in 3D before it goes to the library or the queue.": "Vælg, og lav den. Du ser den her i 3D, før den kommer i biblioteket eller køen.",
  "Print it from Spoolmill: when it is sliced here, each section gets its own setting. Sliced somewhere else, the tower prints with one setting.": "Print den fra Spoolmill: når den slices her, får hver sektion sin egen indstilling. Slicet et andet sted printes hele tårnet med én indstilling.",
  "Saved in the library.": "Gemt i biblioteket.",
  "Print it from Spoolmill: the printer pauses when the letters start, so you can put the other filament in. Sliced somewhere else, add the pause there.": "Print den fra Spoolmill: printeren holder pause, når bogstaverne begynder, så du kan sætte det andet filament i. Slicet et andet sted skal du selv tilføje pausen der.",
  "Open the 3MF in OrcaSlicer or Bambu Studio: the plate is on filament 1 and the letters on filament 2. The print queue prints it in one colour.": "Åbn 3MF-filen i OrcaSlicer eller Bambu Studio: pladen er på filament 1 og bogstaverne på filament 2. Printkøen printer den i én farve.",
  "Download 3MF": "Hent 3MF",
});
