# Printer brand logos

Shown on the type cards under "Add printer → Choose the printer type myself" (`brandMark` in
`static/add-printer.js`; the file name is `logo` on each type in `KIND_INFO`), and as a small tile before a
printer's model (printer list, printer card and window), a spool's brand (Filament) and a model site's name
(Find models), through `brandLogo()` in `static/brand-mark.js`. MakerWorld shows Bambu Lab's logo and
Makeronline Anycubic's, as those sites belong to them. They only identify the
brand Spoolmill can talk to. Every logo is a trademark of its owner; the licence below covers the file,
not the trademark. A line under the cards says so, and links OctoPrint's notice to octoprint.org as its
trademark rules ask.

| File | Brand | Source | Licence of the file | Notes |
|---|---|---|---|---|
| `bambulab.svg` | Bambu Lab | [Simple Icons](https://simpleicons.org) 16.40.0, `icons/bambulab.svg` | CC0-1.0 | Brand colour #00AE42 from Simple Icons. No public logo guidelines from Bambu Lab. |
| `creality.svg` | Creality | Simple Icons 16.40.0, `icons/creality.svg` | CC0-1.0 | Brand colour #000000. View box cropped to the wordmark (Simple Icons only has the wordmark); shown on a wider tile (`wideLogo`). No public logo guidelines. |
| `anycubic.svg` | Anycubic | Simple Icons 16.40.0, `icons/anycubic.svg` | CC0-1.0 | Brand colour #476695. No public logo guidelines. |
| `elegoo.svg` | Elegoo | Simple Icons 16.40.0, `icons/elegoo.svg` | CC0-1.0 | Brand colour #2C3A83. No public logo guidelines. |
| `flashforge.svg` | Flashforge | Simple Icons 16.40.0, `icons/flashforge.svg` | CC0-1.0 | Brand colour #000000. Used for Flashforge filament. No public logo guidelines. |
| `printables.svg` | Printables (Prusa Research's model site) | Simple Icons 16.40.0, `icons/printables.svg` | CC0-1.0 | Brand colour #FA6831. Only on Find models, next to the site's name. |
| `thingiverse.svg` | Thingiverse | Simple Icons 16.40.0, `icons/thingiverse.svg` | CC0-1.0 | Brand colour #248BFB. Only on Find models. |
| `klipper.svg` | Klipper | [Klipper3d/klipper](https://github.com/Klipper3d/klipper) `docs/img/klipper.svg` | GPL-3.0 (the Klipper repository) | Editor metadata and the "Klipper" word removed, view box set around the mark. Colours unchanged. |
| `octoprint.png` | OctoPrint | [OctoPrint/OctoPrint](https://github.com/OctoPrint/OctoPrint) `docs/images/octoprint-logo.png` | AGPL-3.0 (the OctoPrint repository) | Unaltered. [OctoPrint trademark rules](https://octoprint.org/trademark/): use the official logo unaltered (colour, proportions), only to say "works with", with the notice "OctoPrint is a registered trademark" linked to octoprint.org, not more prominent than the product's own name, and only free of charge in free products (Spoolmill is free, AGPL-3.0). |

Prusa has no logo here: it is not in Simple Icons, and Prusa Research publishes no terms that allow
third-party use of its logo (its media kit only states that the marks are registered trademarks). The
card shows a plain letter "P" on an orange tile instead (`mono` in `KIND_INFO`); that is our own monogram, not their logo. Ask Prusa Research for permission
before adding their logo.

Simple Icons' own disclaimer: the icons are CC0, but the brands can still be trademarks; use them only
to refer to the brand, not in a way that suggests the brand endorses Spoolmill.

Brands without a logo here (Prusa, Polymaker, eSun, Sunlu, Prusament and most filament makers) show their name
only. Add a logo only from a source whose licence allows it, and list it in this table and in `LOGOS` in
`static/brand-mark.js`.
