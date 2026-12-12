# Handoff: Spoolmill

> **Til Rasmus:** Send linket til denne fil (eller bare filen) til den nye Claude-konto og skriv fx
> "Læs HANDOFF.md i Nielsen2211/printfarm og fortsæt derfra." Alt den skal vide står her.

This file is for a Claude (or a developer) picking up the project with no earlier context.
Read it first, then `ARCHITECTURE.md` (how the code is built and the rules for adding features)
and `DESIGN.md` (the UI components). Status as of 2026-12-12, version 0.5.6 (the new mails #110 and #111 on top of the published v0.5.5; needs a release).

## 1. What Spoolmill is

Spoolmill (called PrintFarm until 2026-12-07) is private, fully local software for running 3D printers:
from one hobby printer at home up to a print farm with many printers. One Python process (FastAPI + SQLite)
talks to every printer on the LAN and serves a plain-JavaScript web app (no build step, no cloud, no account).
It is meant to run on a Raspberry Pi, but also installs on Windows, Mac, Linux and Docker.

Owner: Rasmus (GitHub `Nielsen2211`). Repo: `Nielsen2211/printfarm` (public). License: AGPL-3.0-only (`LICENSE`,
chosen 2026-12-08; three.js in `static/vendor` keeps its MIT license). He started from a YouTube video of a
30-printer Bambu farm run with a home-made web app, and wants something nicer and easier than that, for every brand.

What it does today (all merged to `main`):

- Printers: Bambu Lab LAN, Klipper/Moonraker, OctoPrint, PrusaLink, Elegoo (SDCP/CC2), stock Creality, Anycubic LAN mode,
  and a simulator. Network discovery, one-code adding, connection test, free names and placements (never rack codes).
- "Add printer" starts with "Get the printer ready first": pick the brand and it lists, step by step, what to switch on
  on the printer's own screen (Bambu LAN Only + Developer Mode, PrusaLink, Elegoo CC2 access code, Anycubic LAN Mode,
  Moonraker trusted_clients, OctoPrint key). One source: `steps` (+ optional `note`) on each type in `KIND_INFO`
  (`static/i18n.js`, `static/brands.js`), also shown beside the manual form. Menu paths not yet checked on real printers.
- Dashboard, "waiting for you" list, plate clearing, job history, live cameras, real maker photos per printer model.
- History is a real print list (PR "history-print-list"): search, printer and result filters, paging, and a click opens
  the print itself (`app/static/job-ui.js`, shared with Statistics; `#/history/<id>` opens one). Print time is the
  printer's own: adapters fill `PrinterState.elapsed_s` (Moonraker, OctoPrint, PrusaLink, simulator); for the others the
  start is worked out from progress and time left (`job_elapsed` in `app/models.py`), never "when Spoolmill saw it".
- File library (search, tags, folders), print queue that starts jobs by itself, day planner, automatic plate changers.
  The queue sends a sliced Bambu file to similar models too (`app/queue/compat.py`): P1P <-> P1S, P1 -> X1 series,
  X1/X1C/X1E among themselves. Not X1 -> P1 (lidar in start G-code), and A1, A1 mini, H2D/H2S, P2S only to the same model.
  Other models slice it again (`QueueService._slices`): a sliced .3mf that still holds the 3D model and uses one
  filament is sliced for the printer that gets it, like a 3D model (PR #47). Plain G-code, a .gcode.3mf without
  the model, or a multi-colour file are not; the queue says why. `has_model` is read on upload (old files once, lazily).
  Open: printers' nozzle size is not checked against the file's nozzle yet; reslicing a project on the real
  OrcaSlicer for another printer is untested (it may refuse some moves with exit -15/-16).
- Slicing in the app with the OrcaSlicer CLI, 3D plate view and layer view (PR #43). Slice dialog with Fast / Normal /
  Fine, "More settings" (supports, infill, walls, brim, ~35 OrcaSlicer settings and any other key), saved "My settings",
  and the filament preset picked from the spool in the printer with a plain line saying which and why (PR #45).
  3D models in the queue are sliced for the printer that gets them (PR #47, newest).
  Queue items no printer can ever print (e.g. sliced for a model you don't have) say "Can't be printed" with the
  reason and are left out of the "everything is done" time (`QueueService.blocked`, branch `queue-cannot-print`).
- Filament at Spoolman level: spools, types, makers, places, QR labels, SpoolmanDB, Spoolman-compatible API.
  SpoolmanDB (community list, ~50,000 filaments) fills in maker, material, colour, density, weights and temperatures
  when you add a spool or filament type (`app/filament/externaldb.py`, downloaded on first search, refreshed weekly).
  Removing a spool: each spool in the colour window and the spool detail has "Remove" with one "Are you sure?"
  (Rasmus found a choice between "used up" and "by mistake" needless). `POST /api/filament/spools/{id}/remove`:
  a spool used in prints is kept as empty (statistics and usage stay, "Put back in stock" still works), one never
  used is deleted (`how` "used"/"mistake" still force either). A spool in a printer is taken out (Klipper's active
  spool cleared); while that printer prints with it, it is refused (`in_print` on each spool).
  Spool icon: `sw()` in `static/filament-common.js` draws an SVG spool seen at an angle (Rasmus picked it from three
  proposals on 2026-12-08; the others are in project files `spole-ikoner/`). The filament cylinder gets thinner as
  the spool empties (`percent`); several colours show as stripes or a gradient. Styles `.sw` in `filament.css`.
- Icons: our own set of 64 (Rasmus approved it 2026-12-10; proposal sheets in project files `ikoner/`). All in the `P`
  map in `static/ui.js`: stroke 1.75, rounded, and a soft tint (`class="d"`, 28 % of the text colour) inside the main
  shape; the printer is a real 3D printer and the spool is seen from the side. `icon()` adds `i-<name>` so CSS can
  animate one icon. Small motion only on hover/press of buttons and menu links (chevron nudges, plus turns, gear and
  refresh turn, spool rolls, bell rings) and a pop on toast icons; all inside `prefers-reduced-motion: no-preference`
  (`style.css`, right after `.i`). Rasmus: animations where it makes sense, "but not too much".
- Plan page: "Next time you come by" also lists paused printers (e.g. out of filament) and printers with an error
  under "Check printers" (`attention` on each plan round, `app/queue/service.py` `plan`).
- Cost per print, statistics, maintenance reminders, firmware versions/updates, Bambu error codes explained.
- Statistics also show how long finished printers waited for the plate to be cleared (avg per printer + total) and
  utilisation per printer (printing vs. done-and-waiting, counted from when the printer was added). The clear time is
  stored as `stats_job_notes.cleared_at` (migration 16), set on `plate_cleared`, idle-after-finish or the next print start.
- Notifications: Web Push to the installed Spoolmill phone app (PWA), e-mail (incl. Microsoft 365), Telegram, Pushover,
  Discord, webhook. ntfy was removed on purpose (Rasmus dislikes it).
  Each kind can be turned on/off per recipient; besides prints/errors/filament there are "offline during a print"
  (urgent, `print_offline`), "queue file put on hold" after repeated failures (`queue_item_held`) and "queue is empty"
  (`queue_empty`), all on by default (2026-12-08).
  E-mails (`app/mailer/templates.py`, branch `mail-better`, 2026-12-12; Rasmus: "not spam and very functional"):
  a mail about one print shows the heading once, then a facts table (printer + model, placement (`group_name`),
  spools used with grams left (Rasmus asked for the location too), file, print time, filament from
  `filament_usage` or the file's estimate, "next on this printer" from `QueueService.upcoming`), looked up when the
  mail is sent via `mail_outbox.job_id` (migration 17). In bundles the facts are one quiet line; the daily summary
  leaves "next" out (it would be hours old). Dark mode for Apple Mail/Outlook/Thunderbird (`DARK_CSS`, classes
  `sm-*`; Gmail does its own). Headers: Date, Message-ID on the sender's domain, Auto-Submitted,
  X-Auto-Response-Suppress, text + HTML. No List-Unsubscribe on purpose: Spoolmill is on the LAN, so a one-click
  unsubscribe URL can't be reached by Gmail/Outlook; the footer links to the Notifications page instead.
  Before/after pictures: project files `mail-eksempler/foer` and `mail-eksempler/efter`.
- Login, sessions, open API `/api/v1` with keys, HTTPS, encrypted printer codes, data retention.
- More people with a role (optional, PR #50): Settings → Access → People adds a login as Owner, Operator (prints,
  plates, queue, files, spools) or View only. Rules in `app/auth/roles.py`; new features are owner-only for writes
  until listed there. With nobody added, nothing changes. In-house colleagues on `/request` stay separate.
- Remote access: Tailscale guide, one-click public link (Tailscale Funnel or Cloudflare Tunnel, login always required).
- Business (optional): products, production runs, stock, orders, packing/box maths, labels, price calculator,
  quotes, invoices, credit notes (PDF).
- Capacity calendar (Business → Calendar, `#/business/calendar`; branch `capacity-calendar`, 2026-12-12, Rasmus asked
  for realistic delivery dates across all orders together). `app/business/capacity.py` plays every open production run
  and every open order's missing items forward on the same printers with the queue's own `planner.simulate`, so two
  runs no longer both say "done Friday". It counts only printers that can print now (offline, paused, error, on hold
  are listed under "Not counted"; Business setting `capacity_printers` limits it to some printers, empty = all), uses
  what each one still prints, plates waiting to be cleared, plate changers and the queue's working hours / rounds.
  Order: what is in the print queue first (queue order, also non-business jobs), then everything else earliest
  deadline first. Pace per product: median of its last successful plates (queue runs of its business runs, else
  print jobs matching `file_match`), else the file's estimate, else "minutes per plate", else 2 h. Products that
  failed plates before get that share extra (max 50 %). Paused runs are not planned. Leftover of runs not tied to an
  order covers open orders of the same product (the order is ready when the run has made its units).
  API: `GET /api/business/capacity?days=14` (demands, orders with finish / state ok|risk|late|none|unknown /
  slack_days, days with plates, units, printer load and deadlines, `at_risk`), and
  `GET /api/business/capacity/ask?product_id=&qty=&by=` ("Can we make it?": free stock first, then the date after
  everything else and if it went first, which deliveries that would make late, and how many are ready by `by`).
  The run cards, the overview and the order page now show the calendar's date (link to the calendar), and the
  overview warns when deliveries won't make their deadline. Tests: `tests/test_capacity.py`.
  Not done: holidays/days off (only the queue's weekly rounds), a per-printer "production only" flag beyond
  `capacity_printers` (no UI for it yet), and checking against a real farm's numbers. Screenshots in project files
  `kapacitet/`.
- In-house production (optional profile): colleagues request parts on `/request` with their own accounts,
  the print room approves, usage per department, QR labels.
- Install: Pi image (Raspberry Pi Imager manifest), Windows/Mac/Linux installers, `get.sh`, `install.sh`, Docker,
  `spoolmill.local` via mDNS, SSH menu `spoolmill-setup`, Wi-Fi setup hotspot, printer network on the Pi, one-click
  app update, Pi OS updates, backup/restore, guided tour, getting-started checklist.
- Find models (page "Find models", with the queue module; branch `model-search`): search Printables, MakerWorld,
  Thingiverse, Makeronline and Nexprint at once, see the licence (CC BY-NC etc., "don't sell prints" when it says so),
  then "Save to library" or "Add to queue" (3D models are sliced by the queue). MakerWorld signs in with the 6-digit code
  Bambu mails, Makeronline with the Anycubic password (never stored, only the token, encrypted), Thingiverse with a pasted
  app key; Nexprint is search only. Each site is a small `ModelSource` in `app/findmodels/sites.py`, registered with
  `register_source()`; the sites are unofficial endpoints (as the OrcaSlicer model-search plugin uses), so a site can
  break at any time and then shows a one-line note instead of results.
  Before a search the page shows "Popular right now" (branch `model-popular`, 2026-12-10, Rasmus found the empty page
  dull): up to 12 trending models per enabled site, mixed, plus "Try: Benchy, Gridfinity, ..." chips that search the
  English word. `ModelSource.popular()` (optional; a site without it is listed under a quiet "Not shown" line),
  `GET /api/models/popular?sources=`, good answers kept 30 min (`POPULAR_FOR`). Endpoints, all unverified on the real
  sites (the sandbox can't reach them): Printables GraphQL `morePrints(ordering: "-likes_count_7_days")`, then
  `-popularity`, `-likes_count`; MakerWorld `search-service/select/design/nav?navKey=Trending`, then `design2` with
  `orderBy=hotScore`; Thingiverse official `/popular` (needs the key); Makeronline and Nexprint an empty-keyword search.
  When no site answers, the page shows "Search the model sites" with the same chips.
  "Show more" under the popular models (branch `model-popular-pages`, 2026-12-12, Rasmus wanted to page further without
  searching): `GET /api/models/popular?page=N` (1-10, `POPULAR_PAGES`), 12 per site and page, cached per page. A site
  that gave a full page says `more: true`; the button asks only those sites for the next page and adds the models under
  the ones shown (duplicates dropped). Paging per site, unverified on the real sites: Printables asks `limit = 12 * page`
  and keeps the last 12 (no known page argument on `morePrints`), MakerWorld `offset`, Thingiverse `page`, Makeronline
  `page`, Nexprint `pageNo`. Screenshots in project files `populaere-sider/`.
- Gridfinity generator (page "Gridfinity", with the queue module; branch `gridfinity`, 2026-12-10). Rasmus wanted to make
  Gridfinity bins and baseplates in the app with an existing project, not our own geometry. He picked **Gridfinity Rebuilt**
  (kennetek/gridfinity-rebuilt-openscad, MIT) run by **OpenSCAD** over cq-gridfinity (CadQuery is 1.1-1.7 GB on disk).
  The .scad files are vendored unchanged in `app/gridfinity/vendor/` (commit in its README); `params.py` turns checked
  choices (numbers and true/false only) into `-D` customizer variables. Bin: width/depth in 42 mm units, height in 7 mm
  units, rooms across/front-to-back (0 = solid), label tab, scoop, stacking lip, magnet/screw/refined holes. Baseplate:
  grid size or "Fill a drawer" in mm, thin/weighted/skeleton/screw-together, magnet holes. Rebuilt needs a newer OpenSCAD
  than the stable 2021.01 (it can't parse the files), so `engine.py` installs the newest **development snapshot** from
  files.openscad.org with one click, like OrcaSlicer: picks the newest file for the computer from the folder listing,
  checks it against the `.sha256` file next to it (none = refused), unpacks AppImage/zip/dmg into `<data>/gridfinity/openscad`.
  It also uses a path the owner types or an OpenSCAD on the computer from 2024 or newer, and adds `--backend=manifold`
  and binary STL when `--help` lists them. One part is made at a time (`nice`), kept a day in `<data>/gridfinity/made`
  (the same choices again are instant), shown in 3D with `plateView`, then "Save to library" (folder and tag Gridfinity)
  or "Add to queue". API `/api/gridfinity/...`; operators may make and save, only owners install.
  **Where OpenSCAD comes from (fixed 2026-12-10 after Rasmus got "kode 127"):** files.openscad.org has *no current
  ARM64 snapshot* (only 2021/2023 AppImages), and the x86_64 AppImage is not self-contained (on a plain Debian it
  stops with "libharfbuzz.so.0 ... not found", exit 127). So on **Linux** (Pi, Debian, Ubuntu, both arches) OpenSCAD is
  the apt package **`openscad-nightly`** from OpenSCAD's own repository (openSUSE Build Service `home:t-paul`,
  `Raspbian_12/13`, `Debian_12/13`, `xUbuntu_<ver>`; a Pi falls back to the Debian folder when the Raspbian one is half-synced, and a failed install removes the source again; key in `/etc/apt/keyrings/openscad-nightly.asc`). The root helper
  `printfarm-osupdate openscad` (VERSION 2) adds the repository and installs it (3 tries: the mirrors are sometimes
  mid-sync); install.sh runs it (so the Pi image has it), the Dockerfile does the same with `Debian_13`, and the
  "Install OpenSCAD" button calls it through sudo. Without a new helper: x86_64 falls back to the AppImage download,
  ARM says to run `sudo <folder>/install.sh` once (safe to run again). **Windows** (zip) and **Mac** (dmg) still
  download the snapshot; both checked in CI. Found programs are probed with `--version` (`Engine.problem()`, shown on
  the page and in Make before you press Make), and every failure says why (missing library + apt package, "can't
  start", or OpenSCAD's last line), never just a code. CI: job `gridfinity` (snapshot on Linux x86, Windows, Mac) and
  `gridfinity-apt` (the helper in Debian 12/13, Raspberry Pi OS 12/13 and Ubuntu 24.04 containers, x86 and ARM), both
  render a bin and a baseplate and the Make live tests. Still not tried on Rasmus' real Pi.
- Make (page "Make" / "Lav selv", `#/make`, queue module; branch `generators`, 2026-12-10). More generators on the
  Gridfinity OpenSCAD engine, all from existing open source models: **Label** (name plate, shelf edge, Gridfinity bin
  tab sized 42 x units - 6 mm x 11 mm, or own size; raised/cut-in text, screw/hang holes or a magnet pocket, raised
  edge; `vendor/spoolmill/label.scad`, our own small file, AGPL), **Spool label** and **Filament swatch** (MC Geisler /
  Makkuro's "Customizable Filament Swatch", CC BY 4.0) both with "Fill in from a spool" (brand, material, colour,
  temperatures from `/api/filament/spools`), and **Temperature tower**, **Retraction test**, **Flow tower** (the .scad
  files of AutoTowersGenerator by Brad Kartchner, AGPL-3.0). Sources and licences: `app/generators/vendor/README.md`.
  One generator = one `register(Generator(...))` in `app/generators/catalog.py` (fields -> checked values -> `-D`;
  text is always a quoted OpenSCAD string; the page builds its form from the fields, so no page code is needed).
  OpenSCAD can't measure text before 2025, so `textfit.py` sizes text with Helvetica-Bold widths (Liberation Sans Bold,
  which comes with OpenSCAD, has the same metrics) and `label.scad` gets sizes and baselines from Python.
  The Gridfinity page is now reached from Make (its menu entry is hidden; `navAs: "make"` in the router lights up Make).
  Towers: the model has no per-section setting. Saving one puts `tower` ({kind, base, section, values}) in the
  library file's meta; when Spoolmill slices that file (slice dialog or queue) `app/generators/tune.py` changes the
  G-code: `M104 S` at each section (and the slicer's later M104 in the tower), flow = extrusion E scaled per section,
  retraction = pulled-back E scaled to the section's length and the un-retract pushes back exactly what was pulled.
  Relative and absolute E, plain G-code and Bambu `.gcode.3mf` (plate G-code + new uppercase MD5). Firmware retraction
  (G10) and slicing without retraction are refused with a reason. Downloaded STL sliced elsewhere prints one setting
  (the page says so). Tests: `tests/test_generators.py` (the fake OrcaSlicer now writes `;LAYER_CHANGE`/`;Z:` and a
  retraction per layer); the CI `gridfinity` job also renders every generator with the real snapshot.
  Two colours on labels and spool labels (Rasmus asked, 2026-12-10), field "Colours": "Two colours" renders the
  label twice more with `part="base"` and `part="text"` (the letters fill the cut for cut-in text, so the top is flat)
  and `threemf.py` writes one 3MF object with two components plus `Metadata/model_settings.config` (plate on
  filament 1, letters on filament 2; preview is the whole STL). "One nozzle" adds a `pause` tune at the plate's top:
  `M600`, `PAUSE` (Klipper, `gcode_flavor`) or `M400 U1` (Bambu, `printer_model`). The queue slices with one filament,
  so a two-part 3MF prints in one colour there; the page says to open it in OrcaSlicer/Bambu Studio. Not yet checked
  in a real slicer that the parts come in with the right filaments.
  Not yet checked: a real tower printed from real OrcaSlicer G-code (Bambu and Klipper), and how fast the swatch
  renders on a Pi (24 s on the old 2021 OpenSCAD in the sandbox, should be ~1 s with Manifold). Screenshots in
  project files `generatorer/`.
- Live 3D preview in Make and Gridfinity (branch `live-preview`, 2026-12-12; Rasmus: "live view so you see it change").
  No "Make it" button any more: the page makes the model when it opens and again 0.6 s after each change
  (`static/live-preview.js`, shared by `pages/make.js` and `pages/gridfinity.js`). The last model stays in view with
  an "Updating …" badge, the buttons under it are greyed until the new one is there, and answers for older choices
  are ignored. `POST /api/generators/make` and `/api/gridfinity/make` take `replace: true`: a run still going is
  stopped (task cancelled, OpenSCAD killed, job state `cancelled`) and the new one starts; without it the old
  "one at a time" 400 stands. Each run has its own `<key>.<job id>.part.stl`, so a stopped run can't delete the new
  run's file. `plateView()` got `load(url)` to swap the model without moving the camera.
  **Fix for "3D-visningen kunne ikke åbne"** (Rasmus' screenshot, v0.5.4.x): the STL was fine (checked with
  OpenSCAD 2026.12 nightly binary STL); the browser could not make a WebGL context (hardware acceleration off,
  some Linux drivers/remote desktops) and three.js threw. Reproduced in Chrome with `--disable-webgl`: exactly that
  message. Now `plateView()` falls back to `static/viewer-soft.js`, a plain 2D-canvas renderer (backface culling,
  far-to-near, flat light; drag to turn, wheel/pinch to zoom; view only, `state()` = as made), also used by the
  slice dialog. Screenshots in project files `live-3d/`. Not yet seen on Rasmus' own browser.
- Look: the **Grafit** theme (branch `grafit-theme`, 2026-12-08). Rasmus didn't like the violet gradient look and picked
  Grafit from seven proposals because it feels like slicers/farm managers: graphite, dark sidebar, compact title-bar panels,
  one cyan accent. Tokens in `style.css`, components in `app/static/grafit.css` (loaded last); see DESIGN.md "Look: Grafit".
  Size (2026-12-10): Rasmus found the UI a little too small, so the base font in `:root` (`style.css`) went from 14 px to
  15 px (+7 %; almost everything is in rem, so text, buttons and spacing follow), the sidebar from 236 to 252 px and
  `main` max-width from 1480 to 1560 px. He wanted only a little bigger: don't scale it up further without asking.
  Before/after screenshots in project files `storre-ui/`.
  App icons (`static/pwa/*.png`) were re-rendered from the SVGs with the cyan nozzle. Proposals + preview scripts are in the
  project files folder `designtemaer/` (not in the repo).
  `/static` files are sent with `Cache-Control: no-cache` (+ ETag, so unchanged files are a 304; `FreshStaticFiles` in
  `app/main.py`): before, browsers kept the old violet style.css after the update, even on Ctrl+R.
  Update UI: the update button glows and pulses when there is an update (`updates.css`), and the update runs in a full-screen
  view with steps, a progress bar, a restart timer and an automatic reload (`pages/system.js`, `.upd-screen` in `system.css`).
  Both respect prefers-reduced-motion.
  The Updates dialog has "Check for updates" under its title (PR #86, 2026-12-10, Rasmus asked for it): it shows the
  version and "Last checked", checks now with a spinner, then "You have the newest version" or the update card with its
  button. A source in `registerUpdateSource()` may give `check()` (app: `POST /api/system/update/check`, system:
  `POST /api/osupdate/check`); `GET /api/system/notice` returns `checked_at`. Printer firmware has no check of its own.
- Windows updates itself (branch `windows-self-update`, 2026-12-10, Rasmus asked not to run a new Setup by hand).
  Windows installs now get "Update now" like git installs (`ONE_CLICK` in `app/system/updater.py`, `one_click` in
  `GET /api/system` and `/notice`). `Updater.update_windows`: backup -> download `Spoolmill-Setup-<v>.exe` from the
  latest release (only `https://github.com/`) -> SHA-256 must match the `digest` GitHub keeps for every release asset
  (fallback: the `.exe.sha256` file the release job now uploads; no checksum = refused, the installer is unsigned) ->
  `packaging/windows/update.ps1 -Launch` (copied to `<data>\updates\` first) registers the scheduled task
  "Spoolmill Update" (SYSTEM) and starts it, because the installer kills the Spoolmill process tree. That task runs the
  Setup with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-` (log in `<data>\updates\setup.log`, its own log
  `<data>\update.log`); the installer stops Spoolmill, replaces files and restarts the task. If it fails it writes
  `windows-update-result.json` and starts the old Spoolmill again. On start `Updater.finish_pending()` reads the state
  file (`pending`) and says "Updated from X" or shows the failure; the update page keeps waiting while the old version
  still answers. No rollback button on Windows (the before-update backup is there). New setting "Install them by
  itself at night" (`auto_update`, off by default, git + Windows): between 02:00 and 05:00 when a check found a
  version; a version that failed at night is not retried by itself (`auto_failed`). CI (installers.yml, windows job)
  now runs the real launch path from Spoolmill's own Python and checks Spoolmill comes back. Tests:
  `tests/test_windows_update.py`. The first Windows version with this must be installed by hand once.
- Light/dark switch (branch `theme-toggle`, 2026-12-10, Rasmus asked for an easy way to switch): a sun/moon button in
  the menu bar next to the update icon (desktop sidebar top, phone top bar), one tap flips light <-> dark; Settings → Appearance
  has Light / Dark / Same as device (default). Saved per browser in localStorage `spoolmill.theme`, so a phone and a PC can
  differ. `static/theme-boot.js` (plain script in `<head>` of index.html and request.html, so a dark choice never flashes
  light) sets `<html data-theme="light|dark">`; every former `@media (prefers-color-scheme: dark)` rule is now
  `[data-theme="dark"] …` (style, polish, grafit, pictures, inhouse CSS, request-brand.js). `static/theme.js` has the button
  and picker. Not switched: `pwa/offline.html` and the inhouse "not available" page still follow the device; an open 3D
  view keeps its colours until reopened. Screenshots in project files `tema-knap/`.
- Polish (PR #87, then branch `less-ai-look`, 2026-12-10): Rasmus found the first premium version (glows, coloured
  stripes, running lights, count-up) "nice but too AI", so it was cut back to details that carry information: flat
  surfaces, shadow only on toasts/dialogs/drawer, an accent border on printing cards, tabular numbers, skeleton lines for
  loading (any `.empty` with only a spinner), plain toasts bottom right, a 0.16 s fade on page change (`motion.js`).
  `app/static/polish.css`. DESIGN.md "Polish" lists the AI-design tells to avoid. Also fixed: the action button on printer
  cards no longer sticks out of the card. Screenshots in project files `premium-polish/`.
- Spacing under title bars (branch `printer-spacing`, 2026-12-10, Rasmus: "spaceing"): on the overview the printer
  cards sat right under the "Your printers" bar and out at its edge, because the cards are in `#groups` (one more wrapper)
  so the Grafit rule `.section-head + .pcards` never matched. Now `#groups` is `.pgroups` and gets a panel body (padding
  .85rem, `--bar-bg`); with placements (`.pgroups.multi`) "Your printers" is a bar on its own and each placement is a bar +
  body. Same fix for the camera strip on the overview. A `.section-head` that is the first child of a `.card` or `.panel`
  now fills the card's top edge (Plan "The next hours", Backup & update, API, My login) instead of floating inside the
  padding; inline `style="margin…/padding…"` on those heads was removed (they beat the CSS). Card gap .6 -> .75rem; the
  count on an active filter chip is readable. All in `grafit.css`. Before/after in project files `afstande/`.
- Brand logos on "Add printer → Choose the printer type myself" (branch `brand-logos`, 2026-12-08): Bambu Lab, Elegoo,
  Creality, Anycubic from Simple Icons (CC0), Klipper's own mark (GPL-3.0, from its repo), OctoPrint's official logo
  (AGPL-3.0, its trademark rules followed: unaltered, "registered trademark" line linked to octoprint.org). Prusa has
  no logo we may use (not in Simple Icons, no public terms), so its card shows our own "P" on an orange tile; ask Prusa Research before
  adding theirs. Files, sources and licences: `app/static/brand-logos/README.md`; `logo` / `mono` / `wideLogo` on each
  type in `KIND_INFO`. Logos sit on a light 44 px tile with 7 px padding in both modes (Creality's wordmark on a
  2:1 tile) so their own colours stay readable and nothing touches the edge.
- Printer pictures and brand logos everywhere (branch `printer-pictures-everywhere`, 2026-12-10, Rasmus asked to use
  the makers' own logos and product photos "as much as possible", front view, no "Sale"/award badges, cut close).
  The maker's photo now also shows in the printer list, "Waiting for you" (with the need icon in the corner), the
  queue (pinned printer tag, "printing on" badge, the "Print now" picker), history, statistics, the print detail,
  maintenance and firmware: `printerThumb()` / `printerWithThumb()` in `static/pictures.js` (sizes xs 28 px, sm).
  The maker's logo sits before the model (printer list, card, window) only when that printer shows no photo (Rasmus:
  next to the photo it is too much, the brand is in the model text), and before a spool's brand (Filament) and a model site's
  name (Find models): `brandLogo()` in `static/brand-mark.js`; only brands in `LOGOS` there (files + licences in
  `static/brand-logos/README.md`; new: Flashforge, Printables, Thingiverse from Simple Icons CC0; MakerWorld uses
  Bambu Lab's, Makeronline Anycubic's). Prusa, Polymaker, eSun etc. have no logo we may use and show the name only.
  The catalog (`app/printerpics/catalog.py`) now starts each model with a hand-picked image address (`("image", url)`),
  then the old shop/page sources as fallback. Reason: Bambu's store left Shopify in 2026 (`/products/x.js` is 404,
  us.store redirects to eu.store behind Cloudflare), so Bambu pictures were not downloading at all. Bambu uses the
  clean front shots from bambulab.com's menu (`portal.bblmw.com/nav/product/*.png`, 320-480 px) with the
  bambulab.com product page as fallback. New models: A2L, H2D Pro, X2D, P3C, H3C, CORE One L, K2 Pro, Ender-5 Max,
  Neptune 4 Pro/Plus/Max, Kobra 3 Max. Known compromises: Creality only shows printers at an angle; Prusa's CORE One
  shots all carry a "Sale" badge right now, so CORE One uses the CORE One L front shot; Prusa XL and MK3S+ still use
  the product page og:image (may have a badge). `fetch.trim` cuts tighter (3 % margin) and uses the alpha channel for
  cut-out PNGs. The sandbox can't reach the shops: the addresses were checked in the browser on Rasmus' PC.
  Not verified on a real install: that each pinned address downloads (check Printers on his Pi; a printer stuck on
  "Fetching the picture" means its address moved; pick a new front shot and update the catalog).
  Screenshots in project files `printerbilleder/`.
- Currency (branch `brand-currency`): one app-wide currency, an ISO code in the setting `currency` (`app/currency.py`,
  `static/money.js`). Picked under Settings (Language card) and as a summary line in the setup guide (not a quick step;
  a new install guesses it from the browser region/time zone). Filament settings and Business settings show the same select.
  Every old `currency` field (filament prefs, business settings, stats, price calculator, invoices) now returns the symbol
  via `Prefs` (a feature with `currency` in its defaults gets the global one). Installs from before keep "kr" (DKK);
  an old free-text value is mapped by `currency.from_text`. `$`, `£`, `¥` go before the amount, others after (`withSymbol`).
  PDFs fall back to the code when the symbol isn't in WinAnsi.
- Brand in "Add spools" is a searchable drop-down (`static/combo.js` + `combo.css`, reusable): your brands first with
  stock counts, then every maker in SpoolmanDB (`GET /api/filament/makers`); a new brand can still be typed. Picking one
  fills material, net weight, empty spool weight and diameter from your last spool of that brand, else from SpoolmanDB
  (`GET /api/filament/makers/info`).
  Searching is forgiving (2026-12-08, Rasmus typed "Bambulab" and got nothing): "Find your filament" scores with the
  library's `Matcher` (`app/queue/search.py`) over `search_key()` in `externaldb.py`, which also holds the maker and
  material written together; the brand drop-down uses `matchScore` in `combo.js` (no spaces/dashes/case, small typos).
  The brand list adds well-known brands SpoolmanDB lacks (`app/filament/brands.py`, e.g. 3DXTech), once each.
  Not done: SimplyPrint's Open Filament Database as a second filament source (more brands with data).
- Places inside places (branch `storage-places`): Filament → Places can nest up to three levels (e.g. Garage › Shelf A
  › Top; "New place inside" on a card, "Inside" when renaming moves it). Stored as the whole path with " › "
  (`SEP`, `clean_place` in `app/filament/catalog.py`) in `filament_locations.name` and `filament_spools.location`, so no
  migration, the same name can sit on two shelves, and the Spoolman API just sees a longer location. Renaming or moving a
  place renames everything inside it; deleting one deletes the places inside and moves their spools to the parent.
  A place typed or picked on a spool joins the list (`Catalog.ensure_location`). Placement in Add spools, Move and
  Take out is a drop-down of places (`placeCombo`); the Spools tab filters by place including the places inside, and a
  place's name on the Places tab opens that filter.
  Places are optional (Rasmus, 2026-12-08: "one shared stock" by default): Filament → Settings → Storage places
  (`places` in the filament prefs, `FilamentService.settings()`; unset = on only when places or spool locations already
  exist). Off hides the Places tab, the placement fields, Move and the place filter.
- Off-site backup (optional, off by default, PR #51): each backup also goes to a network folder (SMB), S3-compatible
  cloud storage, WebDAV (Nextcloud) or a USB/mounted folder; card on Backup & update, fetch back and restore from there.
- QR codes on printers (branch `printer-qr`, 2026-12-08): Printers → "QR codes" (or "QR code" in the printer window)
  opens `#/printers/labels[/<ids>]`. Paper labels (50×30, 62×29 Brother, 40×30, squares 50/80 mm, A4 3×8 and 2×3) with
  name, `#id`, model and placement, printed or saved as PDF from the browser's print window; and a 3D-printable tag
  (3MF with a white plate and the code + "Name #id" raised 0.6 mm in black as two parts, or STL; change filament at
  1.2 mm on one-colour printers), built in the browser by `app/static/qr-3d.js` (no dependencies, watertight mesh).
  The code opens `#/printer/<id>` (`app/static/printer-qr.js`; `#/p/<id>` is the dashboard drawer used by
  notifications): a phone page with status, current print, spool, Cleared / Resume / Pause / Stop and "Change spool"
  (spools grouped by place). Login and roles as everywhere (viewer sees, no buttons; the server checks).
  The address in the code is picked from this address, `spoolmill.local` and the LAN/Tailscale addresses
  (never localhost if anything else exists). Tests: `tests/test_printer_qr.py`.
  Made as simple as possible (Rasmus, 2026-12-08, branch `qr-simple-actions`): the phone page leads with big buttons,
  "The plate is cleared" and "I put filament in". The latter shows the filament in stock by colour + material; one tap
  takes a spool from stock (an open one first, the smallest; else the oldest sealed) and loads it, the slot picked from
  what the AMS reports (else the first free one); the result says where it was taken from, with the other spools of that
  kind to switch to in one tap (the wrong guess gets its old state back). "Put another one in" for AMS/multi-tool
  printers; nothing forces filling every slot. Slots: `slot_numbers` in `app/scan/routes.py` (Bambu: external +
  the AMS units the printer reports, new `ams_units` in the Bambu adapter; others: one, or by model name).
  Storage places (optional; one shared stock is the default): `#/place/<id>` (`app/static/place-qr.js`, place id so a
  rename keeps the code) with "Take filament out" (spool, then printer, then slot) and "Put filament in" (spools in
  printers first). Labels for places from the same label page (`#/places/labels`), shown when places exist.
  Read-only helpers in `GET /api/scan/printers/{id}/fill` and `GET /api/scan/places/{id}`; the buttons use the
  filament module's load/move calls, so roles apply unchanged.

## 2. Rasmus' standing preferences (follow these)

- **He chats in Danish. Reply in Danish.** He uses short messages, often with typos; read for intent.
- **App UI: English is the main language, Danish second.** All UI text goes through `t("English")` with Danish in
  `app/static/lang/da/<feature>.js`; server text through `tr()` with Danish in `app/da.py` or `app/<pkg>/da.py`.
  `tests/test_i18n.py` enforces it, including "one Danish text per English text" across all dictionaries.
- **Keep text short on every page.** Page lead is one short line; longer help goes in dialogs or `details.more`.
- **Pages must be light and not look AI-generated**: plain, tool-like, few boxes, few lines, no generic gradients,
  no emoji, no wordy text. Reuse the patterns in `DESIGN.md` (`.set-list`, `.svc-pick`, `.kpis`, `.biz-facts`, ...).
- **One product family**: Hobby, Small business, Print farm and In-house have the same setup, layout and patterns.
  Bigger profiles only add features. Owners never see the word "profile": setup asks two short questions
  ("How many printers do you have?" 1 / 2 to 9 / 10 or more, and "Which fits you best?" Hobby / Self-employed /
  Workplace, in Danish Hobby / Selvstændig / Virksomhed, each with one line of explanation; Rasmus chose these names
  2026-12-08), picks "1" and "Hobby" in advance, and Spoolmill works out the profile itself
  (`profileFor` in `app/static/setup.js`; Self-employed with 10+ printers = farm).
- **Quick setup**: login first, two plain questions, printers, done. Optional things (notifications, filament price,
  remote access, business details) come after setup, on their own pages or the Get started list, not in the wizard.
  Demo printers are a developer option only (`python run.py --demo`).
- Adding a printer must be "ridiculously easy" and feel made for every brand.
- Don't stop at a prototype: he wants work to continue until the product is really good.
- He likes screenshots of new UI (desktop + phone, light/dark, EN/DA) to judge the result.
- **His machines**: runs Spoolmill locally on **CachyOS with the fish shell**, so give fish-safe commands
  (no `export X=y`, use `set -x X y`; no `$(...)` in older fish, use `(...)`). He has a **Raspberry Pi 4** booting from SD:
  its Wi-Fi is on the company network (IT-managed, which hides the Pi from discovery) and its Ethernet goes to a separate
  router (Nokia Beacon 2) that runs the printers' Wi-Fi without internet ("router mode" of the printer network page).
- **Releases need him**: a Claude session cannot push tags or create releases (proxy 403). Version rule: big update ->
  third number (0.5.1), small fix/hotfix -> fourth number (0.5.1.1). Bump `app/__init__.py`
  `__version__` (the release job fails if the tag differs), merge, then give him the link
  `https://github.com/Nielsen2211/printfarm/releases/new?tag=vX.Y.Z&target=main&title=Spoolmill%20X.Y.Z`
  so he presses **Publish release**. The tag push builds the Pi image, installers and the ghcr Docker image (about 6 min).
- **Merging**: he allowed Claude to merge its own PRs once CI is green when he has asked for the work.
  When unsure (or for big changes), ask him first with a short yes/no.

## 3. Code layout (short version, details in ARCHITECTURE.md)

```
run.py                  start the app (--port, --data, --demo, --reset-password, --no-https)
app/main.py             FastAPI app, REST API, WebSocket /ws, static files; each module registers here with one line
app/manager.py          PrinterManager: adapters, farm logic, EventBus, start guards, view extras, live push
app/models.py           PrinterState + Status, the one normalized state every brand maps to
app/adapters/           one file per printer brand (bambu, moonraker, octoprint, prusalink, elegoo, creality, anycubic, simulator)
app/db.py               SQLite + append-only MIGRATIONS (14 so far; never edit or reorder, only append)
app/settings.py         settings, profiles hobby/business/farm/inhouse, MODULES registry
app/<feature>/          one package per feature: queue, filament, stats, notify, mailer, camera, maintenance,
                        plateswap, business, inhouse, auth, publicapi, publiclink, firmware, slicer, printernet,
                        wifi, osupdate, system (backup/update), offsite (off-site backup), retention, brand, printerpics,
                        gettingstarted, localname
app/static/             plain JS: app.js, router.js (registerPage), store.js, ui.js, setup.js, tour.js, extensions.js,
                        pages/ (one file per page), lang/da/ (Danish), style.css
packaging/              linux (.deb/.rpm), windows (Inno Setup), macos (.pkg), raspberrypi (image), setup (SSH menu),
                        root helpers printernet/osupdate/wifi
tests/                  pytest; API tests drive simulator printers end to end; fake_* folders stand in for
                        OrcaSlicer, root helpers, tunnels and Wi-Fi
.github/workflows/      tests.yml (pytest on every PR), installers.yml (installers + Pi image on packaging PRs, release on tag v*)
```

Rules that matter most: a feature is its own module and talks to printers through `manager.events`, not by editing the
manager; database changes are appended migrations; all UI text via `t()` with Danish; tests in `tests/test_<feature>.py`.

## 4. Run and test

```fish
# CachyOS / any Linux, fish or bash
git clone https://github.com/Nielsen2211/printfarm
cd printfarm
python -m venv .venv
source .venv/bin/activate.fish      # bash: source .venv/bin/activate
pip install -r requirements.txt pytest
python run.py --demo                # http://localhost:8080, demo printers on
python -m pytest -q                 # about 500 tests, about 3.5 minutes; must pass before every commit
```

- Data lives in `data/` (database `printfarm.db`, keeps its old name on purpose) unless `--data` is given.
- `?notour` in the address stops the guided tour (useful for screenshots).
- UI QA method used before: a Playwright crawl of all pages at 1440/1100/390/340 px, light/dark, EN/DA, checking
  overflow, console errors and 4xx/5xx. Chromium is preinstalled in Claude's cloud sandbox.
- The real OrcaSlicer binary could not run in the cloud sandbox (blocked); tests use `tests/fake_orca`.

## 5. Branches, PRs, history

- `main` has every PR up to #48 merged, nothing is open (checked 2026-12-08). Two Claude sessions may work in
  parallel, so look at open PRs first anyway.
- One feature per branch, PR to `main`, squash merge. PR history: #1 business, #3 queue/library/planner, #4 redesign,
  #7 cameras, #8 easy add, #9 login/PWA, #10 backup/update, #11 maintenance/plate changers, #12 brands, #13 language +
  Bambu errors, #15 printer photos, #16 API/HTTPS/retention, #17 library search, #18 tour, #19 quotes/invoices,
  #20 in-house, #21 public link, #22 installers/Pi image, #23 printer network, #24 SSH menu, #25 firmware,
  #26 update icon/OS updates, #27 request page branding, #30 colleague sign-up, #31 UI polish, #32 router mode,
  #33 e-mail, #34 Web Push, #35 whole-app audit, #37-#40 walk-through fixes, #38 quick setup, #41 rename,
  #42 Spoolman-level filament, #43 slicing, #44 handoff, #45 slicer settings, #46 setup asks two plain questions
  instead of a type, #47 slicing in the queue, #48 AGPL-3.0 license, #49 handoff, #50 more people with roles, #51 off-site
  backup, #68 remove a spool, spool icon (PR after #68). Read a PR's description for the details of a feature.
- Old name: the sweep script for the rename kept "PrintFarm" in internal state on purpose (database file name,
  localStorage keys, vault labels, root helper names `printfarm-*`, `/usr/lib/printfarm`, launchd/Windows IDs,
  GitHub URLs). Lines marked `legacy-name` are deliberate. `printfarm.local` and `PRINTFARM_*` env still work.
- Queue page on phones: the auto start switch was hidden by `.q-auto span:last-child` in `queue.css` (it also hit the
  switch track). Now `.q-auto > span:last-child`, so only the "Auto start"/"Paused" word is hidden below 560 px.
- 2026-12-08: the setup welcome says "A few short steps" instead of "Three short steps" (the dots showed 6 and
  the count changes with Wi-Fi/login/demo steps), so never put a fixed step count in that text.

## 6. Open and next work (in priority order)

0. **Generators on real hardware** (branch `generators`): print a temperature tower and a retraction test from the
   queue on a Bambu and a Klipper printer and check the G-code has `; Spoolmill tower` lines at the right heights
   and the printer follows them. Ideas: QR code on spool labels (reuse `qr-3d.js`), two-colour labels as a 3MF with
   two parts for AMS, more towers from AutoTowers (fan, speed).

1. **Publish release v0.5.6** (Rasmus asked for it on 2026-12-12, version bumped in PR `release-0.5.6`):
   https://github.com/Nielsen2211/printfarm/releases/new?tag=v0.5.6&target=main&title=Spoolmill%200.5.6
   - Mails: facts at a glance (printer + model, placement, spools used with grams left, file, time, filament, next on
     the printer), heading shown once, dark mode, Date/Message-ID headers (#110, #111). Details in section 1.
   Afterwards check that the release has the Pi image, Windows `.exe`, Mac `.pkg`, Linux `.deb`/`.rpm` and Docker image.
   v0.5.5 (published 2026-12-12): live 3D preview in Make and Gridfinity #109, plus:
   - Find models: "Show more" under "Popular right now" before a search (#107).
   - The 0.5.4.1 hotfix (#105, below).
   - Printer card "Did it finish?": the two answer buttons stuck out of the narrow card (Overview, grafit.css). They now
     get their own row under the temperatures and wrap (`.pcard .foot:has(.btn + .btn)`). Screenshots in project files
     `printerkort-hotfix/`.
   - OpenSCAD "can't start ... 'data/gridfinity/openscad/squashfs-root/AppRun': No such file or directory" in Gridfinity
     and every Make generator. Cause: with the default relative data folder `data` (install.sh service, `python run.py`)
     the own OpenSCAD's path was relative, and `Engine.render` runs it with the model's folder as working folder. The
     `--version` check has no working folder, so #101 missed it. Now `create_app` and both engines (OpenSCAD, OrcaSlicer)
     resolve the data folder to an absolute path. CI's real-OpenSCAD job installs into a relative `data` folder.
     Rule: never pass a path under the data folder to a program run with another `cwd` without making it absolute.
   v0.5.4 (published 2026-12-12): the capacity calendar #103.
   v0.5.3.1 (published 2026-12-11): everything since v0.5.2: Gridfinity #97, Make generators #98, labels in two colours
   #99, Windows updates itself #94, spacing #95, and the OpenSCAD fix #101.
   Older note: **v0.5.2** is published. v0.5.0, v0.5.0.1 and v0.5.1 are published. 0.5.2 is the big update after 0.5.1:
   new icons (#83), popular models in Find models (#84), bigger UI (#85), "Check for updates" button (#86),
   premium polish: depth, live status glow, skeletons, toasts, soft page change (#87). Version bumped in its own PR.
   Rasmus presses Publish at
   https://github.com/Nielsen2211/printfarm/releases/new?tag=v0.5.2&target=main&title=Spoolmill%200.5.2
   Afterwards check that the release has the Pi image (`spoolmill-pi-0.5.2.img.xz` + Imager manifest), Windows `.exe`,
   Mac `.pkg`, Linux `.deb`/`.rpm` and the Docker image. **Version rule (Rasmus):** a big update bumps the third number
   (0.5.2 -> 0.5.3), a small fix or hotfix to it bumps a fourth number (0.5.2.1). Four-part numbers work everywhere
   (update check compares number tuples).
   Update check: git installs (Pi image, install.sh, get.sh) compare against new commits on `main`, other installs against
   the latest GitHub release. The server checks every hour (was 12 h, so a new release could take half a day to show),
   and Backup & update checks again when opened if the last check is over 10 minutes old.
2. **Test slicing with the real OrcaSlicer** (pinned 2.5.3, `app/slicer/engine.py`). Never run against the real binary.
   Linux build needs glibc 2.38 (Pi OS **Trixie** 64-bit, Debian 13, Ubuntu 24.04; not Bookworm). Best done on
   Rasmus' CachyOS machine or a Pi with Trixie. Check presets per printer, the `--arrange 0` placement from the 3D view,
   multi-plate 3MF and the layer view on real G-code.
3. **One upload for everything: done in PR #47, check on real hardware.** A 3D model (or a .3mf without G-code) can go
   straight in the queue; it is sliced for the printer that gets it (that printer's last slice-dialog choices, else the
   best presets and the spool in it) and the result is kept in the library and reused by key (`auto_keys` in the file
   meta), so repeat jobs don't slice again. Check with the real OrcaSlicer on the Pi how long a slice takes while the
   printer waits, and that the Bambu AMS `tray_sub_brands` field picks Bambu's own preset.
4. **First Pi image on real hardware** (thread "Release first Pi image to try"): flash the release image with
   Raspberry Pi Imager on his Pi 4, check first boot, `spoolmill.local`, the setup hotspot and SSH menu, printer
   network router mode, and whether OrcaSlicer installs (needs the Trixie-based image). Imager URL:
   `https://github.com/Nielsen2211/printfarm/releases/latest/download/spoolmill-pi.rpi-imager-manifest`
5. **Real-hardware checks** never done: Bambu adapter + camera (needs LAN Only + Developer Mode), Elegoo, Creality,
   Anycubic adapters, firmware updates, Tailscale/public link on the Pi behind the company network.
   Existing Pis need `sudo install.sh` once to get the newer root helpers; the in-app update does not update them.
6. **Off-site backup on real storage** (PR #51). Tested in the sandbox against a WebDAV server (wsgidav) and an SMB server
   (impacket, which needed a patch for its own bug); S3 signing matches botocore and the AWS example, but no real bucket
   was tried. Check on his Pi: a NAS/Windows share (`\\nas\share`), Backblaze B2 or Cloudflare R2, Nextcloud.
   Ideas: encrypt off-site copies with a password (printer codes already are; the rest of the data is not),
   multipart upload for S3 backups over 5 GB, and saying in the restore flow that printer codes must be typed again
   on a new computer (the vault key is never in a backup).
7. **Windows self-update on a real PC.** CI checks the mechanism on a GitHub Windows runner, but the full flow
   (an old version finds a new release, "Update now", the page reloads on the new version) needs two releases with it.
   After the next release, on Rasmus' Windows PC: press Update now and check that the page goes through the steps and
   comes back, and try "Install them by itself at night". Watch out for antivirus/SmartScreen blocking the unsigned Setup
   when it is run by SYSTEM (code signing would help, see 8).
8. Smaller follow-ups: rename the GitHub repo to `spoolmill` (Rasmus' action; then sweep repo URLs and the ghcr image
   name), code signing for Windows/Mac installers.
9. **QR follow-ups.** Check on a real phone (iPhone + Android camera app) that a code opens the page and returns after
   login, and print a 3D tag on a Bambu with AMS (the 3MF's two parts should get two filaments). Check that a real
   Bambu reports `ams_units` (also AMS Lite and AMS HT) so the slot list is right. Other multi-spool printers are
   guessed from the model name (`MULTI` in `app/scan/routes.py`: MMU, XL, CFS/K2, CANVAS); Moonraker could ask
   Happy Hare/AFC for the real count. When PR 72 adds a "use storage places" setting, show the place tab on the label
   page and the place codes only when it is on (now: only when places exist). Printer ids are SQLite rowids: a
   deleted printer's code shows "Printer not found". Spool labels (`filament-labels.js`) could get the 3D tag too.
10. Ideas not started: carrier shipping APIs for business (only when he starts selling).
   Roles follow-ups (PR #50): operators still see some owner-only buttons (edit printer, camera setup, queue settings)
   and get "Your login can't do this. Ask the owner." when they press them; hide them with `isOwner()` from
   `static/role.js` page by page if Rasmus finds it noisy. Possible later: per-person notifications, a log of who did what.
11. **Find models on the real internet** (branch `model-search`). The cloud sandbox can't reach the sites, so every
   site was only tested against recorded answers (`tests/test_findmodels.py`). On Rasmus' machine: search "benchy",
   fetch a Printables STL into the queue, sign in to MakerWorld with the mailed code and fetch a profile, try Makeronline.
   If a site has changed, fix its class in `app/findmodels/sites.py`. Also open Find models without searching and
   check which sites fill "Popular right now" and that "Show more" gives new models (not page 1 again); for a site under "Not shown", find the request its own front page makes
   (browser dev tools, Network) and put it in that class's `popular()`. Next ideas: Thangs and Cults3D (Cults has an
   official GraphQL API with a key, not checked yet), a "plugins" folder so people can add sources without a PR.
12. **Decided against (don't start these):** Bambu cloud printing without Developer Mode (as the community
   open-bambu-networking plugin does for OrcaSlicer). It signs commands with Bambu Studio's extracted key, needs the
   printers on the internet, and Bambu sent a cease-and-desist to a project doing the same in May 2026. Researched and
   dropped on 2026-12-08; Spoolmill stays on LAN mode.
 AI failure detection on the camera (Obico-style). Rasmus dropped it on
   2026-12-08 to keep the hardware needs low (it is heavy for a Pi).

Done 2026-12-08, no follow-up needed: **"Did it finish?" after offline.** A print that ended while the printer or
Spoolmill was offline and came back idle used to count as stopped, so the queue printed the copy again. Now the
manager asks under "Waiting for you" (`needs == "ask_finished"`, `POST /api/printers/{id}/did-finish` or
`/did-not-finish`, `confirm_finished` in `app/manager.py`); the queue waits meanwhile. Tests: `tests/test_offline_finish.py`.
Check on real hardware that printers that drop to idle after a finished print get the question after a reconnect.

## 7. Working style that worked

- One branch + PR per feature, tests green, screenshots in the PR or shared with Rasmus, short Danish summary to him
  that leads with the result.
- He gives walk-through feedback with screenshots; turn each point into a concrete fix and keep a numbered list.
- Before building something big, give him a short proposal with a recommendation and let him pick.
