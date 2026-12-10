# Architecture

Spoolmill is a single Python process (FastAPI + SQLite) that keeps a live connection to every printer and serves a plain-JavaScript dashboard. No build step, no cloud, no external services. It must stay installable with `pip install -r requirements.txt` on a Raspberry Pi.

```
app/
  models.py          PrinterState + Status: the one normalized printer state every brand maps to
  adapters/          one file per printer brand
    base.py          PrinterAdapter: start/stop/pause/resume/cancel/start_print, emit(state)
    bambu.py         Bambu Lab LAN: MQTT (8883, TLS) for status/commands, implicit FTPS (990) for files
    bambu_errors.py  Bambu HMS and print-error codes explained in plain English/Danish, with what to do
    moonraker.py     Klipper via Moonraker HTTP (polling)
    octoprint.py     OctoPrint HTTP (polling) + OctoPrintAuthorizer (one-click Application Keys)
    prusalink.py     Prusa PrusaLink /api/v1 (polling, digest auth)
    polling.py       shared HTTP polling base
    elegoo.py        Elegoo: SDCP WebSocket (3030, Centauri Carbon/resin) or CC2 MQTT (1883); picked from what answers
    creality.py      stock Creality OS (K1/K2/Hi/Ender-3 V3): WebSocket push on 9999, upload POST /upload/<name> on 80
    anycubic.py      Anycubic LAN Mode: /info + signed /ctrl on 18910 gives MQTT (TLS 9883) login; aes.py decrypts it
    wsbase.py        shared WebSocket push base (reconnect, offline after failures)
    simulator.py     fake printer for demos and tests
  manager.py         PrinterManager: runs adapters, farm logic (plate clearing, job history), EventBus, live push
  db.py              SQLite + append-only MIGRATIONS list
  main.py            REST API, WebSocket /ws, static files
  i18n.py            tr(): server-side texts in the request's language
  settings.py        Settings (key/value), profiles hobby/business/farm, MODULES registry
  discovery.py       find printers on the LAN (Bambu SSDP, Moonraker, PrusaLink, OctoPrint), identify(host) for a typed IP, DiscoveryCache
  static/
    app.js           boot: load data, start live updates, first-run → setup wizard
    router.js        registerPage(): pages, sidebar and routes (order < 80: everyday pages; order >= 80: second group, history/stats/settings)
    menu.js          the phone menu: on narrow screens the sidebar is a top bar with a menu button (setMenu(open))
    store.js         live printers/settings/modules + subscribe()/onMessage()
    ui.js            shared helpers (api, toast, icons, modal, formatting) — see DESIGN.md
    printer-ui.js    printer card/tile/drawer and the add-printer flow
    setup.js         first-run wizard + registerSetupStep()
    tour.js          guided tour (spotlight on menu items/sections) + registerTourStep(); tour.css, lang/da/tour.js
    extensions.js    registerDashboardSection() / registerPrinterSection() / registerPrinterCardNote()
    pages/           one file per page; pages/index.js imports them
    i18n.js          t(), language switch, statuses, profiles, printer types
    lang/da/         Danish dictionaries: core.js + one file per feature
    style.css        design system — see DESIGN.md
tests/               pytest; API tests drive simulated printers end to end
```

## Core concepts

- **Status** (`models.Status`): offline, idle, preparing, printing, paused, finished, failed, error. Adapters only map brand-specific data into this; farm logic never looks at brand data.
- **Plate clearing**: when a job ends (finished or failed) the manager sets `printers.plate_clear_pending`. A printer with a pending plate cannot start a new job (`PrinterManager.can_start`). The user clears it from the UI (`POST /api/printers/{id}/clear-plate`).
- **needs** (in the printer view): why a printer needs a human: `error`, `failed`, `paused`, `clear_plate`, or null.
- **Naming**: printers have a free name ("Bambu i stuen") and an optional **placement** (`group` in the API/DB, "Placering" in the UI, e.g. "Værksted", "Hylde A"). The dashboard groups by placement only when there is more than one. Never invent rack codes like R1-01 in the UI.
- **Alerts**: `PrinterState.alerts` is a list of explained printer codes, worst first: `{code, kind, severity, harmless, link, official, en: {title, text, steps}, da: {...}}`. Bambu fills it from `print_error` and `hms` via `bambu_errors.explain_report()`; `error` is then the worst non-harmless title. Harmless notices (print cancelled, no cloud in LAN mode) never put a printer in `error`. The printer window shows them (`printer-ui.js` `printerAlerts()`/`errorText()`), notifications add the first step. Another brand can fill `alerts` with the same shape. `GET /api/bambu/explain/{code}` explains any code; Bambu's own English sentence is downloaded weekly (only with Bambu printers, best effort) into `data/bambu_codes_en.json` and shown as `official`.
- **display_status**: the status shown in the UI; `finished`/`failed` with the plate cleared shows as `ready`.
- **Job history**: `print_jobs` rows are opened when a printer becomes active and closed with `success`/`failed`/`cancelled`.

## How to build a feature on top (queue, filament, business, ...)

1. **New module, not edits to core.** Put a feature in its own package, e.g. `app/queue/` with `routes.py` (an `APIRouter`), `service.py` and its own tables. Register the router in `main.create_app` with one line.
2. **React to printers through events**, not by editing the manager:
   ```python
   manager.events.subscribe(handler)  # handler(event, printer_id, data); may be async
   ```
   Events: `state_changed` {old,new}, `job_started` {job_id,name}, `job_finished` {job_id,outcome,name}, `plate_cleared` {auto} (auto: a plate changer did it), `printer_added`, `printer_removed`, `print_sent` {path,filename,options} (right after a file was handed to a printer; read the file synchronously, it is deleted afterwards).
   Feature events on the same bus: `filament_low` {spool_id,label,remaining_g,slot_label}, `drying_done` {spool_id,label} (printer_id 0).
   Example: the queue listens for `plate_cleared` and calls `manager.start_print(...)` when `manager.can_start(pid)` is true.
   Two more hooks let a module take part in farm decisions without editing the manager:
   `manager.add_start_guard(fn)` with `fn(printer_id) -> reason | None` keeps a printer from starting new prints (the queue,
   "Start print" and the plan all respect it; the reason is in the view as `hold_reason`, a fixed English text the browser
   translates with `t()`), and `manager.add_view_extra(key, fn)` adds `fn(printer_id)` to every printer view under `key`,
   pushed live to the browsers (keep it cheap: cache, and call `manager.touch(pid)` when it changes).
   Adapters that can run G-code or macros list `"gcode"` in `capabilities` and implement `send_gcode(script)`
   (`manager.send_gcode(pid, script)`).
3. **Database changes**: append a new SQL string to `db.MIGRATIONS`. Never edit or reorder existing entries. Prefix your tables with the feature (`queue_items`, `filament_spools`, ...). Reference printers with `REFERENCES printers(id) ON DELETE CASCADE`.
4. **API**: JSON under `/api/<feature>/...`. Errors as `HTTPException` with `detail=tr("English message")` (shown to the user as-is, in their language). Raise `AdapterError` for printer problems.
5. **UI**: one file per page in `app/static/pages/<feature>.js` that calls `registerPage({...})` (see the comment at the top of `router.js`), plus one import line in `pages/index.js`. Set `module: "<id>"` so the page only appears when the module is on. Build with the components in [DESIGN.md](DESIGN.md); all text via `t("English")` with Danish in `lang/da/<feature>.js` (see Language below). Use `store` / `subscribe()` from `store.js` for live printer data and `deferWhileTouching(draw)` for live redraws.
6. **Live data**: if the UI needs push updates, call `manager.broadcast({"type": "<feature>.update", ...})`; `app.js` receives every message on the WebSocket.
7. **Tests**: add `tests/test_<feature>.py`; use the `client` fixture pattern from `tests/test_api.py` with simulator printers (`speed` makes jobs finish fast). `python -m pytest -q` must pass before merging.
8. **Modules (switchable features)**: `queue`, `filament`, `rounds` and `business` are pre-declared in `app/settings.py` with `ready=False` so the setup wizard can offer them. When your feature lands, set `ready=True` there (or call `register_module(Module(...))` with the same id). Check `is_enabled(db, "<id>")` on the server and `moduleOn("<id>")` in the browser. Read and write your own settings with `app.state.settings.get/set("<feature>.<key>")`.
9. **Setup wizard**: a feature can add a step with `registerSetupStep({id, order, when, quick, title, lead, render})` from `static/setup.js` (comment at the top shows the shape). The first run is short and the same for every profile: only `quick: true` steps (welcome 0, Wi-Fi 5 when the setup hotspot is on, login 7, "Who do you print for?" 10, printers 70, summary 100). Feature steps (default `quick: false`) only show when the owner runs the guide again from Settings; put feature setup in the feature's own page or the Get started list instead. Use order 30–60 and `when: (draft) => draft.modules.<id>`. The summary's lines open their step and come back. Demo printers are a developer tool: `python run.py --demo` / `SPOOLMILL_DEMO=1` (setting `dev.demo`).
10. **Dashboard and printer window**: a module can add a section to the dashboard with `registerDashboardSection({id, order, module, render(el) → cleanup})` and to the printer drawer with `registerPrinterSection({id, order, module, render(p) → html, bind(el, p)})` from `static/extensions.js`. `registerPrinterCardNote({id, order, module, render(p) → html})` adds one short line under the job on a printer card (only the first non-empty note is shown). `registerSettingsSection({id, order, module, render(el)})` adds a card to the Settings page after "Features". Render nothing (empty string / empty element) when there is nothing to show, so the dashboard stays calm.
11. **Guided tour**: the tour (`static/tour.js`) shows what Spoolmill can do. It starts by itself once per browser
   (localStorage `printfarm.tour`, after setup), can be skipped at any step (button, ✕, Esc) and is started again from the
   `?` button in the sidebar or Settings → Guided tour (`startTour()`). A feature adds its own stop with
   `registerTourStep({id, order, module, profiles, target, icon, title: () => t("…"), text: (profile) => t("…")})`;
   `target` is a CSS selector (usually its menu item `#nav a[href="#/<id>"]`), and a stop whose target is not on the page
   is left out. Built-in order: welcome 0, overview 10–30, pages 40–90, help 95, done 100. Tailor the text to
   `profile` (hobby short, business/farm about scale). `?notour` in the address keeps it from starting (screenshots).
12. **Profiles**: `hobby`, `business`, `farm`, `inhouse` (`store.settings.profile`). Owners never see the word: they answer "Who do you print for?" (`AUDIENCES` in `static/setup.js`: For myself → hobby, For customers → business, For colleagues → inhouse; business with 10+ printers becomes farm when the guide ends). Profiles only decide which features are on to begin with; every profile has the same setup and the same layout. Keep hobby simple: hide farm-only details unless the profile or the number of printers calls for them.

## Feature modules

- `app/filament/`: spools (`filament_spools`), reorder targets, filament use per print (`filament_usage`, `filament_job_meta`). `filemeta.py` reads grams/time/colours from sliced G-code and 3MF. When a job ends the grams are taken off the spools loaded in that printer (`printer_id`, `slot`; Bambu slot = AMS unit*4 + tray, 254 = external). Without file data, Bambu AMS remain % is used. `app.state.filament.match(printer_view, file)` is registered as a queue matcher.
- Filament catalog (migration 14, Spoolman-level): `catalog.py` keeps makers (`filament_vendors`), filament types
  (`filament_products`, colour/multi-colour, density, temps, weights), places (`filament_locations`) and the owner's own
  fields (setting `filament.fields`, values in `extra` JSON). A spool keeps its own brand/material/colour and points to its
  type (`filament_id`); typing a spool by hand finds or makes the type, editing a type updates its spools.
  `externaldb.py` searches the community SpoolmanDB list (downloaded on first search into `<data>/filament_db/`, weekly,
  memory let go when idle). `spoolman_api.py` serves Spoolman's API v1 shapes at `/spoolman/<api key>/api/v1` (key in the
  address, for Moonraker/OctoPrint/Home Assistant; websocket included) and at `/api/v1/spool|filament|vendor...` (key in the
  header). `svc.use()` takes usage reported live; during a print it replaces the file estimate for that spool (source
  `live`). `klipper.py` tells Moonraker the active spool, only when its `[spoolman] server` points at us.
  `transfer.py`: CSV/JSON export, import from a Spoolman server. UI: `static/filament-common.js`, `filament-catalog.js`
  (types, makers, places with drag and drop, finder, own fields, connect/import), `filament-labels.js` (QR labels page
  `#/filament/labels/<ids>`).
- `app/stats/`: success rate, hours, cost (filament + electricity), failure reasons (`stats_job_notes`).
- `app/notify/`: phone notifications (`push` = Web Push straight to the Spoolmill app, `webpush.py` with VAPID keys in settings `push.vapid`; Telegram, Pushover, Discord, webhook; e-mail through `app/mailer`) driven by the event bus; quiet hours let only urgent events through. Other modules add their own notification kinds with `app.state.notify.register_event(key, urgent, default, render=fn)`; a new default-on kind is switched on for channels that already exist. The browser side is `static/push.js` (`pushState()`, `subscribePush(key)`) and the `push`/`notificationclick` handlers in `static/pwa/sw.js`; push needs an https address and, on iPhone, the app on the home screen. Colleagues on `/request` turn on their own phone (stored as `push:` JSON in `inhouse_people.ntfy_topic`). ntfy is no longer offered; old ntfy channels are switched off at start.
- `app/gridfinity/` (page with the `queue` module): Gridfinity bins/baseplates from the vendored Gridfinity Rebuilt
  .scad files, rendered by OpenSCAD (`engine.py`: find, one-click install of the newest snapshot with SHA-256 check,
  `render()`), `params.py` (choices -> `-D` numbers/booleans, names, sizes), `service.py` (one job at a time, STL kept a
  day, `save()` to library/queue). UI `static/pages/gridfinity.js` + `gridfinity.css`, Danish in `lang/da/gridfinity.js`
  and `app/gridfinity/da.py`.
- `app/maintenance/` (module `maintenance`): reminders per printer after print hours, prints or days (`maint_tasks`,
  whichever interval comes first), recommended tasks per printer family in `presets.py` (Bambu X1/P1, P2/H2, A1, Prusa,
  Klipper/Voron, other) added by themselves to new printers, a log (`maint_log`) and maintenance mode (`maint_printers.mode`).
  Print hours come from `print_jobs` (cancelled prints don't count) plus `hours_offset` for hours before Spoolmill.
  A start guard keeps a printer in maintenance mode (and, if the setting `maintenance.block_overdue` is on, one with an
  overdue task) out of the queue. Event `maintenance_due` {task_id, name} once per task; view extra `maintenance`.
  UI: `static/pages/maintenance.js` (page, dashboard section, drawer section, card line), Danish in `lang/da/maintenance.js`.
- `app/plateswap/` (module `plateswap`): automatic plate changers. Per printer (`plateswap_printers`): device (SwapMod,
  Chitu PlateCycler, 3D-Printomat, AutoFarm3D, push-off end G-code, Klipper macro, other), method `in_file` (the swap
  code is in the slicer's end G-code; we only free the printer) or `command` (we send a macro/G-code after the print),
  plates in the stack (`capacity`, 0 = plate reused) and a wait. After a *successful* print it calls
  `manager.clear_plate(pid, auto=True)`, so the queue starts the next job; failed prints keep "Clear the plate". With no
  empty plates left a start guard stops new prints until "Refilled". A minute loop recovers swaps missed by a restart
  (`in_file` only). View extra `plate_swap` is read by the planner (`planner.swaps_left`): such printers don't wait for
  the owner's day, until the stack runs out. Events `plate_swapped`, `plates_empty`, `plate_swap_failed`. UI:
  `static/plateswap.js` (drawer section with set-up dialog, card line, dashboard to-do), Danish in `lang/da/plateswap.js`.
- `app/brand/`: the app's logo. Spoolmill's flat mark (`static/brand.js` `MARK`, also `static/pwa/icon*.png`) until a company logo is set: Settings → Profile → Logo (`<data>/brand/`), else the request page's logo, else the quotes' logo. `GET /api/brand/public` and `/api/brand/image` are public (login screen). In the browser use `logoHtml(cls)`; every `[data-brand]` element and the tab icon follow changes.
- `app/prefs.py`: `Prefs(db, "<feature>", defaults)` for typed settings in the `settings` table.
- Pages with forms in dialogs use `static/modal.js` (`openModal`, `closeModal`, `fmtG`, `fmtMoney`, `statTile`). Filament (module `filament`) adds setup step order 40, notifications order 60.

## Camera module (`app/camera/`)

Module id `camera` (on by default). `GET /api/camera` lists every printer's camera (`available`, `kind`, `reason` in Danish, rotation/mirroring, settings with the password masked); `GET /api/camera/{id}/stream` is multipart MJPEG for a plain `<img>`, `/snapshot` one image, `PUT /api/camera/{id}` the per-printer settings (`mode` auto | url | off, `url`, `rotate`, `flip_h`, `flip_v`), `POST /api/camera/test` tries an address.

- `sources.py`: `HttpSource` (MJPEG or a still image fetched again), `BambuJpegSource` (P1/A1: TLS port 6000, 80-byte login, 16-byte header + JPEG per frame), `FfmpegSource` (RTSP(S), e.g. X1/H2/P2S on `rtsps://bblp:<code>@<ip>:322/streaming/live/1`; needs `ffmpeg` on the PATH), `DemoSource` (drawn PNG for simulator printers).
- `hub.py`: `CameraHub`, one upstream connection per camera shared by every viewer; opened on demand, closed `IDLE_GRACE_S` after the last viewer, reconnects with backoff.
- `service.py`: finds the camera per brand. Bambu decides by `state.extra["rtsp_url"]` (from the printer's `ipcam` report) and the model; Klipper reads `/server/webcams/list` (URLs relative to port 80); OctoPrint reads `/api/settings` (classic webcam). Settings live in settings key `camera.printers` (via `Prefs`), so there is no migration.
- UI: `static/camera.js` (`CamView`, full screen, settings dialog), `static/pages/cameras.js` (page `#/cameras`, dashboard strip of busy printers, printer window section) and `static/camera.css`. The printer window moves one persistent `CamView` element into each redraw so the live stream is not restarted. Streams pause while the tab is hidden.


## Printer pictures (`app/printerpics/`)

Core feature (no module switch; the setting `pictures.official` turns maker photos off). View extra `picture`
`{url, source: maker|own|url|null, status: ok|loading|failed|unknown|off, model, combo, name, brand, choice}`.

- `catalog.py` (pure): model text → catalog `Model` (`match(model, kind)`), combo from the name or a reported AMS
  (`state.extra["ams"]`), and per model the *sources* of the maker's photo: a Shopify product (`/products/<h>.js`),
  a Shopify search (`/search/suggest.json`) or a page's `og:image`. Add a printer model here.
- `fetch.py`: downloads, prefers clean product shots (file names/alt texts like "best … 2025", "sale", "vs" are skipped),
  checks the bytes are an image, and `trim()` cuts the empty background (only when Pillow is installed).
- `service.py`: the photos are **never shipped with Spoolmill**; each install downloads them once into
  `<data>/printer_pictures/models/` (shared by printers of the same model; a failed shop is asked again after 6 h).
  The owner's photo or a picture from an address goes to `printer_pictures/own/<id>`. Per-printer choice (auto, a model
  key, own, off) in `pictures.printers`. Tests set `SPOOLMILL_NO_PICTURE_DOWNLOADS` (no network).
- UI: `static/pictures.js` (`pictureHtml(p, size)` on the card and in the printer window, drawer section + "Change
  picture" dialog with "Choose another of the maker's pictures"), `pictures.css`, Danish in `lang/da/pictures.js`.

## Business module (`app/business/`, optional)

Module id `business` (`ready=True` set in `business/routes.py`); on by default for the business/farm profiles. Its own settings are the JSON value of settings key `business`. `routes.register(app, db, manager)` adds `/api/business/...` and `app.state.business`; printer/queue events are ignored while the module is off.

- **Products**: units per plate, plate time, filament, price, packed size/weight (for box math), `file_match` (normalized print-job name) and optional `file_id` (queue library).
- **Production runs** (e.g. 470/500): counted from `queue_item_finished` events tagged `business_run:<id>` when the run was sent to the queue, otherwise from core `job_finished` by matching the job name to `file_match`, or registered by hand. Good units go on stock.
- **Stock** is a ledger (`business_stock_moves`); on hand = sum. Open orders reserve stock oldest/earliest-due first; an order is `waiting` or `ready` from that allocation.
- **Orders**: open → packed (stock moves out, packages recorded) → shipped. "Produce missing" creates runs rounded up to whole plates.
- **Box math** (`packing.py`, pure): exact grid count for one product per box, 80 % volume rule for mixed boxes, weight limits, cheapest box that fits.
- **UI**: `static/pages/business.js` (one sidebar entry with tabs: overview, products, runs, stock, orders, shipping; a setup-wizard step for the sender address) + `static/business.css`. Labels (100×150 mm, Code 128 barcode) and packing slips are a bare page under `#/business/print/...`. Live redraws on `business.update`.
- **Price calculator, quotes, invoices** (`pricing.py` pure maths, `sales.py` service, `sales_routes.py`, `docpdf.py` layout,
  `pdf.py` a small stdlib PDF writer with Helvetica metrics in `pdffonts.py`; migration 10 `business_docs`/`business_doc_lines`).
  Rates in settings `pricing.*` (electricity and printer watts are shared with `filament.*`), documents' details in `sales.*`,
  the logo in `<data>/business/`. Quote: draft -> sent -> accepted/declined (accepting can make an order, turning
  calculator lines into products, and a draft invoice). Invoice: draft -> issued (gets the next number, locked) -> paid;
  only drafts can be deleted, an issued invoice is cancelled with a credit note in the same number series. Prices are
  stored excl. VAT; `private` shows them incl. VAT. `POST /api/business/price` with `simple: true` is the hobby page
  `pages/price.js` ("What should it cost?", in the sidebar while the business module is off); it saves prices as draft
  quotes without VAT, so they are there when the owner turns business on. UI: `static/business-sales.js`, Danish in
  `lang/da/business-sales.js`, server Danish in `sales_da.py`.
- Uses the queue only through `app.state.queue` (`add_item`, `cancel_by_tag`, `items(tag=)`) and `app.state.library` (`get`), and works without them.

## In-house production (`app/inhouse/`, profile `inhouse`)

For companies that print for themselves: colleagues request parts, the print room approves and prints them. Module id
`inhouse` (on by default for the `inhouse` profile, with queue, filament, maintenance and camera). Migration 11 adds the
`inhouse_*` tables. Service `InhouseService` in `service.py`, routes in `routes.py`, server Danish in `da.py`.

- **Two sides.** The print room uses the normal app (`static/pages/inhouse.js`, tabs: requests, spare parts, departments
  & people, statistics, usage, request page). Colleagues use `/request` (`static/request.html/.js/.css`, mobile first),
  which only talks to `/api/inhouse/portal/...`. Colleagues have their own accounts (`inhouse_people`, scrypt passwords,
  invite links, optional sign-up code) and their own cookie `pf_request`; `auth/routes.py` leaves `/request` and the
  portal API public, and every portal call checks that session. A colleague session never opens the owner API.
  Roles: `requester`, `approver` (can approve requests from their department in the portal).
- **Kinds**: `print` (describe a part or pick a spare part), `file` (own STL/3MF/STEP or a MakerWorld/Printables/
  Thingiverse link, colour), `design` (visit/drop-off -> designing -> prototype -> fits/changes, with a to-buy list).
  `personal` = "Non-production" (label renamable in settings `inhouse.personal_label`): low priority, capped, can be
  turned off, kept apart in usage and never on a work cost code.
- **Status is automatic where the app can know it**: approve with a file -> queue item tagged `inhouse:<id>`;
  `queue_item_started` -> printing, `queue_item_finished` -> usage row (+ misprint if failed/cancelled, requeued),
  `queue_item_done` -> printed. The print room checks and releases (printed -> ready) by hand unless
  `auto_release`; a misprint found on inspection is `decide action=misprint` (waste row, requeued at the top).
  ETA comes from the queue plan. Spare parts with a file within `auto_max_qty` can be auto-approved (rule `approval`).
- **Usage and statistics**: `inhouse_usage` is a ledger (grams, seconds, parts, outcome); `usage(month)` per department
  and cost code, `usage.csv` for the monthly report, `stats(days)` adds costs from `filament.*` and `pricing.*` rates.
- **QR**: each request has a token; the 62x40 mm label and the A4 poster are bare pages under `#/inhouse/print/...`;
  `/request#/scan/<token>` shows the part and can order it again.
- Notifications: events `inhouse_request`, `inhouse_urgent`, `inhouse_reply`; colleagues turn on messages on their own phone on the request page (Web Push).
- Switching profiles never deletes in-house data.
- **Request page on/off and its look** (`inhouse.portal*` settings): `portal: false` closes `/request` (a plain 404 page,
  no name), the portal API and colleagues' phone messages; the print room keeps working and adds requests itself
  (`portalOn()` in `pages/inhouse.js` hides the links). Switch on Requests → Request page, on Settings
  (`registerSettingsSection` in `extensions.js`) and in a setup-guide step (order 46). Look: `portal_name`,
  `portal_welcome`, `portal_accent` (`#rrggbb`), logo in `<data>/inhouse/brand/` (so backups have it) via
  `POST/DELETE /api/inhouse/logo`, served to colleagues at `/api/inhouse/portal/logo`. `static/request-brand.js` turns
  the colour into readable accent variables (light and dark) and draws the live preview with the request page's own
  look; `static/inhouse-brand.js` is the editor.
- **Sign-up and account approval** (migration 13: `inhouse_people.email`, `approval` pending|approved|rejected,
  `signup_note`, `decided_at`). Setting `inhouse.signup`: `approve` (default: anyone signs up with a work e-mail and
  waits; `signup_domains` are approved at once), `code` (the sign-up code lets them in at once), `invite` (no sign-up).
  `""` = `code` when a code is set, else `approve`; `settings()` adds `signup_mode`. A pending or rejected person gets
  no session (login answers 403 with a reason); `POST /api/inhouse/people/{id}/approve|reject`; `counts.accounts` is
  the badge on Departments & people. Notify event `inhouse_signup`; colleagues are e-mailed on approve/reject through
  `app.state.mail.send(to, subject, body)` when it exists (best effort).

## E-mail notifications (`app/mailer/`, `static/mail.js`)

- **One sending address** for the whole Spoolmill, settings `mail.*` (in `PROTECTED`, so never in `/api/settings`;
  `password`/`client_secret` sealed with the vault). `transport.py`: `smtp` (Gmail app password, company server/relay,
  Microsoft 365 SMTP AUTH while a tenant still allows it) or `graph` (Microsoft 365 app registration with Mail.Send,
  client credentials, `POST /users/{from}/sendMail`). Microsoft turns SMTP AUTH off by default at the end of
  December 2026, so Graph is the recommended Microsoft 365 choice. `PUT /api/mail/settings`, `POST /api/mail/test`.
- **Print-room people** are notify channels of kind `email` (`config.to`, `delivery` instant | important | digest,
  `digest_at`, `lang`). `NotifyService.add_handler(kind, handler)` lets the mailer take that kind: instead of sending,
  `enqueue()` puts the message in `mail_outbox` (migration 12) and a 20 s loop `flush()`es one mail per person with
  everything waiting. Bundling: non-urgent waits `BATCH_S` (2 min); urgent goes at once and takes the rest along.
  Throttle: the same non-job message (event + printer + title) at most every 6 h. `daily_cap` mails per person per day,
  the rest moves to that person's summary. Quiet hours hold mail until they end (phones still drop it). Each mail is
  one `notify_log` row (`event` mail | mail_batch | mail_digest).
- **Colleagues** (in-house request page) get mail only about their own request, for the statuses in
  `mail.colleague_events` (ready, question, rejected, prototype), via `InhouseService._tell_requester` ->
  `mail.tell_colleague()`. Address: `inhouse_people.email` if that column exists and is set, else the login when it is
  an address. Opt-out per person in `mail_colleague_prefs`, from the request page's Me tab (`/api/inhouse/portal/mail`).
- **Look** (`templates.py`): table layout with inline styles + a plain-text part; logo (`cid:logo`), name and accent
  colour from the request page's look (`inhouse.portal_*`), else the farm name.
- Other modules: `await app.state.mail.send(to, subject, body) -> bool` (never raises) and `app.state.mail.configured`.
- The mailer also says when a filament needs ordering: event `filament_reorder` (once per material+colour that drops
  below its target in Filament → stock), for every channel kind.

## Print queue and file library

`app/queue/` (see `docs/queue-api.md`): file library with slicer metadata, print queue with automatic start on free printers,
and a planner that fits jobs to the owner's day (`Schedule`: awake hours or fixed plate-change rounds). Modules `queue`
(pages Printkø, Bibliotek, Plan) and `rounds` (offers fixed rounds in "Din dag"). Front end: `pages/queue.js`, `pages/library.js`,
`pages/plan.js`, shared bits in `queue-common.js`, wizard step in `queue-setup.js`, styles in `queue.css`.
Library search (`queue/search.py`, pure): forgiving word search (typos, any order, `-word`), plus filters on folder
(`/` = subfolder), tags (`library_tags`), filament type/colour, printer model, print time; sorting and paging via
`GET /api/library/search`, filter choices from `/api/library/facets`, bulk edit `POST /api/library/bulk`. Call
`library.reindex(id)` after changing a file's row directly. Danish for the page in `lang/da/library.js`. Other modules use
`app.state.queue` / `app.state.library` and the `queue_item_*` events; filament-aware matching plugs in with `queue.add_matcher(fn)`.

## Find models (`app/findmodels/`, `static/pages/models.js`)

Page "Find models" (module `queue`, Danish in `lang/da/models.js`, styles under `/* find models */` in `queue.css`).
`sources.py` holds the plug-in point: `ModelSource` (search, files, link, optional sign-in: `login` = "code", "password"
or "token") and `register_source()`; `sites.py` registers Printables, MakerWorld, Thingiverse, Makeronline and Nexprint
(search only). `service.py` (`app.state.models`) searches every switched-on site in parallel (one failing site only adds a
note), keeps accounts encrypted in settings `models.accounts` (prefix `models.` is protected), and `fetch()` downloads the
picked files (https and public addresses only, 500 MB cap, zips unpacked to their .stl/.3mf/.obj/.step), adds them to the
library with the site as a tag and `origin` in the meta, and optionally queues one item per plate. API under
`/api/models/...`. `ranking.py` orders all sites' results as one list by how well the title fits (the library's forgiving `Matcher`), puts the rest under "less close", and offers "Did you mean …?" (`suggest`). A site whose pictures need its own referrer sets `thumb_referer` and they go through `/api/models/thumb` (Makeronline). Operators may fetch, only owners sign in or switch sites. Tests use `httpx.MockTransport`
(`ModelFinder.transport`) and never call the sites.

## Backup, restore and update (`app/system/`)

Core feature, not a switchable module. Page `static/pages/system.js` ("Backup & update", Danish in `lang/da/system.js`, styles in `system.css`) plus a dashboard notice for a new version or a failed nightly backup.

- **Backup** (`backup.py`): one zip in `<data>/backups` with `manifest.json`, a consistent copy of the database (SQLite online backup, safe while printing) and, optionally, every other file in the data folder under `files/`. A feature that stores files should keep them inside the data folder so they are backed up; names starting with `backups`, `restore-`, `tmp` or `.` are skipped. Nightly backups and retention are settings `backup.*` (`Prefs`). `SystemService.after_backup` (fn(entry) after each backup) and `SystemService.notices` (fn() -> problem text for the dashboard notice) let another module hook in.
- **Off-site backup** (`app/offsite/`, card from `static/offsite.js` on the Backup page, Danish in `lang/da/offsite.js` and `offsite/da.py`): off by default. When on, each `manual` and `auto` backup is sent in the background to one place: `smb` (NAS/Windows share straight over SMB 2/3 with the pure-Python `smbprotocol`, no mounting or root), `folder` (USB stick or a mounted NFS/SMB folder), `s3` (any S3-compatible storage; SigV4 signing in `targets.sigv4_headers`, path-style except `*.amazonaws.com`, one PUT so max 5 GB) or `webdav` (Nextcloud and the like; makes the folder). Targets only touch files whose name matches `NAME_RE`, keep the newest `offsite.keep` nightly copies, and a failed copy is retried hourly (`offsite.pending`). Secrets are vault-encrypted and never sent to the browser (`true` = saved). Turning it on runs a write/list/delete test first. "Backups there" fetches a copy back into the local list (`add_upload`), from where the normal restore runs, also on a fresh install. The old `backup.copy_to` folder is moved to an off-site `folder` target on start.
- **Restore** never swaps the database under the running app: the backup is checked (integrity, not from a newer schema, no path tricks), a `before-restore` backup is taken, the zip is unpacked to `<data>/restore-pending` and the process restarts. `apply_pending_restore()` runs in `create_app` before the database opens. Older backups are migrated by the normal `MIGRATIONS`, so keep migrations append-only.
- **Update** (`updater.py`) for git installs: `git fetch`, list new commits, then backup → `git merge --ff-only @{u}` → `pip install` if requirements.txt changed → import check of the new code in a fresh Python → restart. Any failure resets to the old commit. `update-state.json` remembers the previous commit for "Go back". Docker installs update from the host with `./update.sh`.
- **Restart** is `os.execv` of the same command line (same PID, works under systemd and as Docker PID 1). Tests replace `app.state.system.restart`. Live progress is pushed as `system.update` messages.
- Install: `install.sh` (venv + systemd service `printfarm`, stores the git login for updates), `Dockerfile` + `compose.yaml` (host network for discovery, data in `./data`), `update.sh`.
  A private repository's login can also be typed in the app (`POST /api/system/github-login`, shown when
  `login_needed`); it goes into git's credential store for the service user. Packaged installs (`SPOOLMILL_INSTALL`
  `package`, `windows`, `macos`) update by installing the newer package; the page links to the latest release.

## Update icon and system updates (`static/updates.js`, `app/osupdate/`)

- **Update icon** (`static/updates.js`, `updates.css`, Danish in `lang/da/updates.js`): a small round button at the top of
  the menu, shown only when something can be updated, with a red count; it opens one "Updates" dialog. Features add what
  they can update with `registerUpdateSource({id, order, module, title, icon, messages, load})`; `load()` returns
  `{count, running, items: [{title, detail, list, note, href, hrefLabel, action: {label, primary, disabled, run}}]}`.
  `messages` are WebSocket types that make the icon look again. Built in: `app` (order 10, Spoolmill itself from
  `/api/system/notice`), `system` (order 20, `static/osupdate.js`); printer firmware registers order 30.
- **Spoolmill itself**: git installs compare with `origin/main` (every merged PR is a new version). Installer and Docker
  installs ask GitHub for the latest release (`Updater.check_release()`), so they only see versions that have a `v*` tag.
- **System updates** (`app/osupdate/`, `/api/osupdate`): the root helper `packaging/osupdate/printfarm-osupdate` (sudo -n,
  same pattern as the printer network; install.sh -> `/usr/local/sbin`, packages -> `/usr/lib/printfarm`) lists updates
  (`apt-get -s full-upgrade` or `dnf check-update`, plus `rpi-eeprom-update` on a Pi 4/5) and installs them as its own
  systemd unit `printfarm-osupdate` (a Spoolmill restart never interrupts dpkg), then says whether a restart is needed.
  Checked once a day (setting `osupdate.auto_check`); the last result is in `<data>/.osupdate.json`. Install and restart
  are refused while a printer is printing, paused or preparing. Not offered on Windows, macOS or in Docker. Card on
  Backup & update (`mountOsCard`). Tests drive `tests/fake_osupdate` via `SPOOLMILL_OSUPDATE_HELPER`.

## Installers and first start (`packaging/`, `get.sh`, `install.sh`)

Every way of installing ends the same: Spoolmill runs in the background, starts with the computer, listens on port 80
(`--port 80 --fallback-port 8080`: if 80 is taken it uses 8080; on Windows a restart waits for the port with
`SPOOLMILL_RESTART_WAIT`) and answers on `http://spoolmill.local`. `run.py` writes the chosen port to `<data>/.port`
for the "Open Spoolmill" shortcuts.

- `get.sh`: one-line Linux installer (apt/dnf/pacman/zypper): installs git, clones to `~/spoolmill` (root:
  `/opt/spoolmill` with a `printfarm` system user), runs `install.sh`. Asks for a GitHub login while the repo is private.
- `install.sh`: Python 3.11+ (installs it if missing), venv, service user (`--user`), systemd unit with
  `CAP_NET_BIND_SERVICE`, firewall (firewalld/ufw). `--no-start` is used inside the Raspberry Pi image. A git clone:
  one-click updates work.
- `packaging/linux/build.sh`: `.deb` and `.rpm` (noarch; code in `/opt/spoolmill`, venv made by the post-install
  script, data in `/var/lib/spoolmill`, `/usr/bin/spoolmill` for `--reset-password`). `SPOOLMILL_INSTALL=package`.
- `packaging/windows/`: Inno Setup installer with its own Python (python-build-standalone) in `Program Files\Spoolmill`,
  a scheduled task "Spoolmill" at start-up as SYSTEM (`start.cmd`), a firewall rule for the local subnet, data in
  `C:\ProgramData\Spoolmill`. `service.ps1 install|stop|uninstall|open`.
- `packaging/macos/`: one `.pkg` for Apple chip and Intel (both Pythons inside, `postinstall` keeps the right one),
  LaunchDaemon `dk.printfarm.server` running as the installing user, data in `/Library/Application Support/Spoolmill`,
  `/Applications/Spoolmill.app` opens the browser, `/Library/Spoolmill/uninstall.sh`.
- `packaging/raspberrypi/build-image.sh`: the newest Raspberry Pi OS Lite 64-bit + Spoolmill (git clone in
  `/opt/spoolmill`, installed with `install.sh` in a qemu chroot) + an Imager manifest (`init_format` follows the base
  image, so Imager's Wi-Fi/user settings work).
- `.github/workflows/installers.yml` builds all of them, installs each on a real Windows/Mac/Linux runner and checks
  that Spoolmill answers; on a `v*` tag it puts them on a GitHub release and pushes the Docker image to ghcr.io.

**spoolmill.local** (`app/localname/`): `LocalName` publishes `<name>.local` and an `_http._tcp` service "Spoolmill"
with python-zeroconf (works on Linux, Windows and macOS without avahi/Bonjour). If another device answers for the name
with a different address it takes `printfarm-2`, and so on; it follows a new IP address every minute. Settings
`localname.enabled|name`, `GET/PUT /api/localname`, card on Settings → Access (`static/localname.js`). Tests set
`SPOOLMILL_NO_MDNS`; `LocalName(backend=...)` takes a fake.

**Getting started** (`app/gettingstarted/`, `static/getting-started.js`): dashboard checklist (order 0, also on the
empty dashboard): add your printer (simulators don't count), add filament (only with the filament module), first
successful print, open on your phone (ticks itself when a phone asks), plus optional extras that never block it: reach Spoolmill away from home (`remote`, public link on) and phone messages (`notify`, a channel exists). Done steps stay done (`gettingstarted.done`);
the owner can hide it (`gettingstarted.hidden`).

## Slicing in the app (`app/slicer/`, `static/slicer.js`)

Module id `slicer` (on for every profile). OrcaSlicer's command line does the slicing as its own process; nothing of
it is linked in. `ORCA_VERSION` in `engine.py` pins the version (2.5.3), with the official download and its sha256 per
platform in `ASSETS`: Linux AppImage x86_64 and aarch64 (Raspberry Pi 4/5, 64-bit OS), Windows x64/ARM64 portable zip,
macOS universal dmg. The Linux build needs glibc 2.38+ (Raspberry Pi OS Trixie, Debian 13, Ubuntu 24.04);
`check_platform()` says so plainly on older systems (Bookworm, 32-bit).

- `engine.py`: `Engine.find()` picks, in order, the path in setting `slicer.path` (protected setting, own route),
  our copy in `<data>/slicer/orca` (`install()` downloads, checks the hash, unpacks the AppImage with
  `--appimage-extract` or `unsquashfs`), or one on the computer (PATH, /Applications, Program Files, Flatpak).
  `run()` starts it with `nice`, reads progress from OrcaSlicer's `--pipe` (JSON lines) and `result.json`;
  `explain_exit()` turns its exit codes into the owner's words.
- Presets: OrcaSlicer resolves `inherits` only for presets in its own settings folder, so each job writes tiny user
  presets (`"from": "User", "inherits": "<system preset>"` + our changes from `tuning.overrides()`) into
  `<data>/slicer/orca-data/user/default/{machine,process,filament}/` and passes `--datadir` there; `system/` is a link to
  the install's `resources/profiles`. The files are removed after the job.
- `profiles.py`: release builds ship presets only as a binary cache, so the app carries `orca_profiles.json.gz`
  (printers, qualities, filaments and which fit which; ~90 KB), made by `scripts/build_orca_catalog.py` from OrcaSlicer's
  source tree. Rebuild it when `ORCA_VERSION` changes. An install with the JSON tree is read directly.
  `match_machines()` maps a printer's reported model ("P1S", "Original Prusa MK4") to presets.
- `service.py`: one job at a time in the background (`slicer.update` pushes), results go into the library next to
  the model (`sliced_from` in the file's meta, the model's picture when the G-code has none). Bambu printers get a
  sliced `.gcode.3mf`, everyone else `.gcode` (one file per plate). The last choice per printer is remembered
  (setting `slicer.printers`). Event `file_sliced` {job_id, file_id, name}.
- Own settings (`tuning.py`): the dialog shows Quality as Fast / Normal / Fine (`profiles.quality_levels()`: the
  printer's default quality and the nearest thicker/thinner one; the full list is under "More settings"). "More
  settings" holds supports, infill, walls, brim and the `SETTINGS` list (OrcaSlicer keys by group, served by
  `GET /api/slicer/tuning`, labels translated in `lang/da/slicer.js`, the server reads the same Danish), plus any other
  OrcaSlicer key by name (`section_of()` puts it in the process, filament or printer preset). Values are checked by
  `clean_extra()`. Saved sets ("My settings") live in setting `slicer.profiles` (`/api/slicer/profiles`).
- Filament preset: the spool loaded in the printer (Filament module, read-only SQL) decides. `match_filament()` finds
  the maker's own OrcaSlicer preset (Polymaker PolyTerra, eSUN PLA+, Bambu PLA Matte...), else Generic with the
  spool's own temperatures added at slice time. A preset the owner picks for a filament is remembered per product
  (setting `slicer.spools`). Without a spool: a Bambu spool read by the AMS (`tray_sub_brands`), else the AMS type.
  `options` returns `filament_reason` and the dialog says in one line which preset is used and why.
- Library: `.stl`, `.obj`, `.step` are kept as 3D models (`model_meta()`: size, triangles and a small shaded picture
  drawn in pure Python by `models.py`).
- Queue (`autoslice.py`, registered with `queue.set_slicer()`): a 3D model or a .3mf without G-code in the queue is
  sliced when a printer gets it, with `AutoSlice.choice()` = what the slice dialog would offer that printer (remembered
  choices, levels, the spool). The key of (file, plate, presets, settings, spool temperatures, output) is stored in the
  result's meta `auto_keys`; `Library.by_key()` finds it again, so the next copy prints at once. While it slices the
  queue keeps the printer for the item (`QueueService._slicing`, shown as `preparing` on the item) and starts it on a
  later tick or on `file_sliced`. A failed slice puts the item on hold with the reason. The simulator prints an unsliced
  .3mf as it is. `.3mf` projects without G-code can be sliced with the
  settings saved in them.
- Installers: `install.sh` installs the libraries OrcaSlicer needs (`python -m app.slicer packages apt|dnf|pacman|zypper`)
  and with `--with-slicer` OrcaSlicer itself (the Pi image does); Docker has the libraries and downloads OrcaSlicer into
  `/data`; Windows/macOS download it with one click. Backups skip `<data>/slicer`.
- 3D views (`static/viewer3d.js`, drawn in the browser with three.js so the Pi only sends files). three.js is
  `static/vendor/three.min.js`, a cut-down build made by `scripts/three/build.sh` from `scripts/three/entry.js`
  (checked in, no build step at run time; loaded only when a view opens).
  - Plate view: the slice dialog shows STL/OBJ models on the printer's plate (bed size `b` per printer in the
    catalog). Drag to move, turn 90°, lay flat, size in %. If the person changed anything, the job gets
    `place` = {`m`: 3x3 turn+size, row by row, `c`: middle on the plate}; `models.place_mesh()` does the same sums
    as the browser, writes a placed STL and OrcaSlicer runs with `--arrange 0` (with copies > 1 it arranges).
  - Layer view: `preview.py` reads a `.gcode` or sliced `.gcode.3mf` once into `<data>/slicer/preview/` (points +
    one byte per line for its kind: wall, infill, support...). `GET /api/slicer/preview/{id}` gives the layer index,
    `.../layers?start=&end=` the raw layers. The browser fetches only the layers shown (fewer on a phone). Shown after
    slicing and from the "Layers" button in the library.
- Tests use `tests/fake_orca/orca-slicer`, which checks the arguments and presets like the real one.

## Printer firmware (`app/firmware/`)

Module id `firmware` (on for every profile). Shows what each printer runs, newer versions, and updates where it is safe.
Page `#/firmware` (`static/pages/firmware.js`, `firmware.css`, Danish in `lang/da/firmware.js`, server Danish in
`firmware/da.py`), plus a printer-window section, a card line, a dashboard notice and a source for the top-bar update
icon (`updates.js`, imported dynamically, so it is optional).

- **Adapters** say how (`firmware_method`): `printfarm` = Spoolmill installs through the printer's API
  (`update_firmware(ids)`: Moonraker `/machine/update/upgrade`, OctoPrint `/plugin/softwareupdate/update`, simulator);
  `storage` = Spoolmill copies the maker's file onto the SD card / USB stick (`put_firmware_file`: Bambu over FTPS,
  Prusa over PrusaLink) and the owner starts it on the screen; `screen` = only on the printer (Elegoo, Creality,
  Anycubic; `fwutil.find_version` reads the version they report). `firmware()` returns
  `{"components": [{id, name, version, latest, update, can_install, note}], "busy"}`; `latest`/`update` are None when
  only the printer knows. Bambu asks `get_version` over MQTT (printer + AMS units).
- **Newest versions** (`sources.py`, pure except `fetch_latest`): Bambu from the wiki's release history page per family
  (the download page blocks programs, so the owner downloads the offline package), Prusa from GitHub releases of
  Prusa-Firmware-Buddy (with the .bbf per model). Cached in settings `firmware.latest` (12 h, retry after 1 h).
  Tests set `SPOOLMILL_NO_FIRMWARE_DOWNLOADS`.
- **Service** (`service.py`): daily check of printers not checked for 24 h (setting `firmware.auto_check`), event
  `firmware_available` once per printer+version (notification), `firmware_updated` after an update. An update is refused
  while printing/offline (checked again right before), a start guard ("Updating firmware") keeps the queue away while it
  runs, and the service polls `firmware()` until it is done (45 min timeout). Log in `firmware.log`. View extra
  `firmware` {updates, names, latest, version, main, updating, copying}. `GET /api/firmware/summary` is the short list
  for the update icon; WebSocket `firmware.update` on changes. "Skip this version" per printer (`firmware.dismissed`).
- **Printer network**: when `app.state.printernet` runs and a printer's address is in its subnet with internet off,
  Spoolmill-installed updates are refused until the owner allows internet; `POST /api/firmware/internet {minutes}`
  turns it on and closes it again by itself (also after a restart, and only if we opened it).

## Printer network (`app/printernet/`, `static/printernet.js`)

Settings → Printer network (`#/printer-network`): one button turns the computer's built-in Wi-Fi (Raspberry Pi) into the
printers' own Wi-Fi while the computer stays on the normal network by cable. Colleagues reach Spoolmill over the cable;
the printers sit behind it, isolated.

- **Root helper** `packaging/printernet/printfarm-printernet` (stdlib Python, run with `sudo -n`; install.sh copies it
  root-owned to `/usr/local/sbin`, packages to `/usr/lib/printfarm`, plus a sudoers rule for exactly that program).
  NetworkManager keyfile `printfarm-printers` (mode ap, 2.4 GHz, WPA2-AES, PMF off, `ipv4.method=shared` = DHCP/DNS/NAT,
  subnet 10.42.0.0/24 or another free one), and the nftables table `inet printfarm_printernet` (forward hook, priority
  -10): nothing in to the printers, printers out only to the internet when allowed (never RFC1918/CGNAT). The rules come
  back at every start through a NetworkManager dispatcher script (`pre-up` and `up`). `down` deletes it all and
  NetworkManager reconnects the old Wi-Fi. Every value is checked again in the helper. Bump `VERSION` in both the helper
  and `helper.py` when its interface changes.
- **Safety** (`service.py`): needs a cable with an address, refuses when this browser came in over the Wi-Fi that would go
  (`request.scope["server"]`) or when the default route is Wi-Fi; after "on" the browser must `POST /confirm` within
  `CONFIRM_S` (the page does it by itself), otherwise it is turned off again.
- **Printers that move**: before switching, printers' MAC addresses are read from `/proc/net/arp`; when a MAC (or a Bambu
  serial from discovery) shows up on the printer network with a new IP, the printer's `host` is changed and it reconnects.
- **Hooks in core**: `discovery.EXTRA_NETWORKS` (the scan and the Elegoo broadcast also cover the printer network) and
  `auth.remote.HIDDEN_NETWORKS` (its address is left out of QR codes and spoolmill.local).
- Raspberry Pi Wi-Fi handles about 8 devices in access-point mode (`CAPACITY_PI`). Not available in Docker or on
  Windows/macOS. Tests drive `tests/fake_printernet` via `SPOOLMILL_PRINTERNET_HELPER`.

## Wi-Fi and the SSH setup menu (`app/wifi/`, `static/wifi.js`, `packaging/setup/`)

- **Root helper** `packaging/setup/printfarm-wifi` (stdlib Python, like the printer network helper: install.sh copies it
  root-owned to `/usr/local/sbin`, packages to `/usr/lib/printfarm`, sudoers rule `/etc/sudoers.d/printfarm-wifi`).
  NetworkManager only: `status`, `scan`, `connect` (writes a 0600 keyfile `printfarm-wifi-<id>.nmconnection`, SSID as a
  byte list; on failure the new one is deleted and the old network or the setup Wi-Fi comes back; ignores SIGHUP, so a
  dropped SSH session doesn't stop it), `forget`, `country` (raspi-config + `iw reg set` + rfkill unblock),
  `hotspot-on|off`, `set-auto`, and `auto` (service `printfarm-wifi-setup`: no network 90 s after boot, or 3 min later →
  setup Wi-Fi `Spoolmill-Setup` / `printfarm` on 192.168.4.1; closes when a cable or Wi-Fi works; every 5 min with
  nobody on it, tries the saved networks again). Never touches the printer network's connection. Outcome of the last
  join in `/run/printfarm-wifi/last.json`. One change at a time (flock).
- **API** `/api/wifi` (status, `scan`, `connect` runs in the background and answers 202, `forget`, `country`,
  `hotspot`, `auto`); `via_wifi` tells the page that the browser is on the Wi-Fi that changes. Tests use
  `tests/fake_wifi/printfarm-wifi` via `SPOOLMILL_WIFI_HELPER`, and `tests/fake_wifi/bin/nmcli` for the real helper.
- **UI** `static/wifi.js`: page `#/wifi`, Settings card (only where it works), dashboard notice and setup-wizard step
  (order 5) while the setup Wi-Fi is on. Danish in `lang/da/wifi.js`.
- **SSH menu** `packaging/setup/spoolmill-setup` (stdlib curses, `/usr/local/bin/spoolmill-setup`, `/usr/bin` in
  packages). Re-runs itself with sudo; the SSH address and language go as arguments. Wi-Fi through the root helper;
  everything about Spoolmill through its own API with the **local admin key** (`app/auth/local.py`: `<data>/.local-admin`,
  0600, header `X-Spoolmill-Local`, loopback only and never through a proxy; counts as the owner, may set a new
  password without the old one). Finds the install from `systemctl show spoolmill`. English/Danish in its `DA` dict
  (`T()`; `tests/test_wifi.py` checks every text has Danish). `install.sh --appliance` (used by the Pi image) adds
  `/etc/profile.d/spoolmill-setup.sh` (opens the menu at an interactive SSH login; `~/.hushspoolmill` turns it off)
  and the setup Wi-Fi service.

## Adding a printer brand

Subclass `PrinterAdapter` (or `PollingAdapter` for HTTP APIs), map the printer's data to `PrinterState` in a pure `parse...()` function with unit tests, set `kind`, `accepts`, `secret_keys`, register it in `adapters/__init__.py`, and add its form fields, help steps and troubleshooting tips to `KIND_INFO` in `static/i18n.js`. If the brand can be found on the network, add a probe to `discovery.py` (used by both the scan and `identify()`), and list what the user still has to type in `NEEDS`. Implement `describe()` to return a friendly name/model after a successful connection test; the add flow (`static/add-printer.js`) uses it to name the printer. Implement `camera()` (returns `{url, format: mjpeg|ffmpeg|webpage, label}`) and the camera module shows it with no brand code of its own. Newer brands keep their UI in `static/brands.js` (KIND_INFO entries, `FOUND_FIELD`, `FOUND_HELP`, `foundNote`) with Danish in `static/lang/da/brands.js`; `discovery.needs_for(item)` says what a found printer still needs typed.

## Language (English first, Danish second)

English is the main language and the source language. Danish is the second language. Every browser picks its own
language (Settings → Language, or the first step of the setup wizard); the choice is kept in `localStorage` and the
page reloads. The app-wide setting `language` (default `en`) is used for phone notifications and as the start value
for a browser that has never chosen.

**Browser.** Write every user-facing text in English inside `t()`; placeholders in `{curly}` braces:

```js
import { t } from "../i18n.js";
t("Clear the plate");  t("{n} printers", { n: 3 });
```

Put the Danish in a dictionary file for your feature, `app/static/lang/da/<feature>.js`, and register it from the
feature's entry file as its **first import** (so it is loaded before any of your code runs):

```js
// app/static/lang/da/system.js
import { addTranslations } from "../../i18n.js";
addTranslations("da", {
  "Back up now": "Tag backup nu",
  "{n} printers": "{n} printere",
});

// app/static/pages/system.js
import "../lang/da/system.js";
import { registerPage } from "../router.js";
```

The key is the exact English text, including `<b>` tags and placeholders. A missing entry shows English, never breaks.
Do not edit other features' dictionaries; core texts live in `lang/da/core.js`. Format numbers and dates with
`LOCALE` from `i18n.js` (`n.toLocaleString(LOCALE)`, `a.localeCompare(b, LOCALE)`), never a fixed `"da-DK"`.
Texts that come from the server and are fixed (module names, labels in API data) can be passed through `t()` in
the browser; put their Danish in your JS dictionary.

**Server.** Texts made on the server (error `detail`s, notification titles and bodies, anything with variables) use
`tr()` from `app/i18n.py`, in English, and register Danish once at import time:

```python
from ..i18n import add_translations, tr
add_translations("da", {
    "Printer not found": "Printeren findes ikke",
    "{name} is ready again": "{name} er klar igen",
})
raise HTTPException(404, tr("Printer not found"))
```

Inside a request `tr()` uses the browser's language (`api()` sends an `X-Lang` header; links can add `?lang=da`);
outside a request (notifications, background tasks) it uses the app-wide `language` setting. Put the dict in your
feature package (e.g. `app/system/da.py` imported by `routes.py`). Tests run in English.

**Tone** for both languages: see DESIGN.md (plain words, talk to the user, say what to do next).

## Login and remote access (`app/auth/`)

- **Off until a login is made** (first setup-guide step after the welcome, order 7, or Settings → Access, page `pages/access.js`). One owner login: a username (`auth.username`, compared without case) and a scrypt-hashed password (`auth.password`). Installs from before usernames have `username` "" and log in with the password alone until the owner adds one (`POST /api/auth/username`, needs the password). `/api/auth/status` says `has_username`, and the name itself only to a logged-in browser. Every password field gets a show/hide eye from `static/pw-peek.js` (skip one with `data-peek`).
- **Sessions**: random token in an HttpOnly, SameSite=Lax cookie `pf_session` (Secure on https); only its SHA-256 is stored (`auth_sessions` migration). "Keep me logged in" = 90 days, sliding; otherwise 12 hours. Changing the password logs out other devices.
- **More people and roles** (optional; migration 15 `auth_users`, `auth_sessions.user_id`): once login is on and the owner
  has a username, Settings → Access → People (`static/people.js`) adds people with their own username, password and a
  role: `owner` (everything), `operator` (prints, plates, queue, files, slicing, spools, maintenance ticks, in-house
  requests, production runs) or `viewer` (look only, nothing secret). The first login stays in `auth.*` settings and is
  always an owner; a session with `user_id` NULL is that owner. `auth/roles.py` `allowed(role, method, path)` is checked
  by `AuthGuard` on every request: owners may do everything, other roles may read all but `OWNER_READS` and write only
  `OPERATOR_WRITES` (plus logging out and their own password). **A new feature is owner-only for writes by default**; add
  a path pattern to `OPERATOR_WRITES` if operators should do it, and to `OWNER_READS` if reading it shows secrets.
  A role change works at once; a new password or removal logs that person out. Login can't be turned off while people
  exist. In the browser `static/role.js` (`me`, `isOwner()`, `canRun()`) sets `body.role-operator|role-viewer`;
  `registerPage`, dashboard/printer/settings sections and card notes take `owner: true` to hide themselves from other
  roles, people without the owner role get "My login" (`#/account`) instead of Settings, and for viewers `auth.css`
  hides buttons that change something. With nobody added, nothing changes for the owner except one line on Access.
  In-house colleagues on `/request` are a separate thing (`inhouse_people`).
- **`AuthGuard`** (pure ASGI middleware in `auth/routes.py`) protects every `/api/...` route and `/ws` once login is on. Public: `/`, `/static/*`, `/manifest.webmanifest`, `/sw.js`, `/api/info`, `/api/auth/status|login|logout`. A new feature needs nothing to be protected; add a path to `PUBLIC_EXACT` only if it must work logged out. The live WebSocket closes with code 4401 when its session is revoked.
- **Cross-site guard**, also with login off: a POST/PUT/PATCH/DELETE or WebSocket whose `Origin` is not this host (or `X-Forwarded-Host`) gets 403, so a web page cannot stop prints on your network.
- **Brute force**: 5 free tries per address, then 30 s doubling to 15 min (`Limiter`). Behind a local proxy the `X-Forwarded-For` address is used.
- **Browser**: `auth.js` (login screen, `authGate()` before `loadAll()`, log out in the sidebar, dashboard nudge, PWA registration); `api()` fires `pf:login-required` on a 401.
- **Remote access**: `GET /api/auth/remote` reads (never changes) `tailscale status/serve --json` and the LAN addresses; the Access page shows the address and a QR code (`static/qr.js`). We recommend Tailscale (+ `tailscale serve` for https); never port forwarding.
- **Phone app (PWA)**: `static/pwa/` (manifest, icons, `sw.js`, `offline.html`). The service worker only answers page loads that fail with the offline page; it caches nothing else.
- Forgot the password: `python run.py --reset-password` turns login off (password and username) and logs every device out.
- **Public link** (`app/publiclink/`, `static/publiclink.js`, Danish in `lang/da/publiclink.js`): one click puts Spoolmill on
  the internet without port forwarding, and only while login is on. Tailscale Funnel (recommended: fixed
  `https://spoolmill.<tailnet>.ts.net`) or Cloudflare Tunnel (`domain`: log in once, Spoolmill creates the tunnel and DNS
  record; `token`: a dashboard tunnel; `quick`: a free `*.trycloudflare.com` link that changes on restart, event
  `public_link_changed` + notification, and notify's `app_url` follows it). Spoolmill downloads `tailscale`/`tailscaled`
  (pkgs.tailscale.com) or `cloudflared` (GitHub releases) for the CPU into `<data>/.publiclink/bin` (Linux only; programs
  already on the PATH are used too) and runs them as child processes: tailscaled in userspace-networking mode with its
  state in `<data>/.publiclink/tailscale`, so no root and it works in Docker. `.publiclink` starts with a dot, so backups
  skip it. Child PIDs are kept in `pids.json` and stopped after a restart (`os.execv` keeps children). Turning login
  off (or `--reset-password`) turns the link off. `AuthGuard` accepts writes from the public host name (`public_hosts`)
  because a proxy may rewrite `Host`. Tests drive fake programs in `tests/fake_tunnel` via `SPOOLMILL_PUBLICLINK_BIN`.
  Setup-wizard step order 27 (only with login on), dashboard to-do while a login/approval is pending.

## Security: encrypted secrets, HTTPS, open API, retention

- **Encrypted secrets** (`app/vault.py`): printer config keys in `db.PRINTER_SECRETS` (every adapter's `secret_keys`
  must be listed there; a test checks it) are encrypted by `Database` when stored and decrypted when read, so code
  using `db.get_printer()` sees plain values. Other modules use `db.seal(cfg, keys)` / `db.unseal(cfg, keys)` (notify
  does for its tokens). The key is `<data>/.secret-key` (0600); backups skip it. A lost key makes the value `""` and
  `db.secrets_status()` counts it; plain values from older versions are encrypted at start.
- **Protected settings**: keys starting `auth.` or `https.` are never returned by `/api/settings` or changed through it.
- **HTTPS** (`app/auth/tls.py`): setting `https.mode` off | self-signed (made with the `openssl` CLI into
  `<data>/.tls/`) | files (own cert/key paths). `run.py` serves https on `https.port` next to plain http, which
  redirects other devices (`HttpsRedirect`; loopback and proxied requests are not redirected). `PUT /api/https`
  validates, saves and restarts. A certificate that fails at start logs the reason and falls back to http;
  `python run.py --no-https` turns it off.
- **Open API** (`app/publicapi/`, see [docs/api.md](docs/api.md)): `/api/v1/...` with API keys (`api_keys`, migration 8,
  hash only). The `AuthGuard` requires a key for `/api/v1` (also with login off); `require_write` for changes.
  Keep v1 backwards compatible.
- **Retention** (`app/retention/`): settings `retention.*` (days, 0 = forever) for print history, library files,
  done queue jobs and the notification log; a daily clean-up and `POST /api/retention/run`. Modules protect data
  with `app.state.retention.add_job_keeper(fn)` and listen for `history_pruned` {seconds, jobs} (maintenance does
  both, so print hours never go down). Camera pictures are never stored. Page `static/pages/data.js`.

## Conventions

- Python 3.11+, type hints, standard library first. New dependencies only when clearly worth it (must run on a Raspberry Pi).
- Code, comments and source texts in English. The UI is English by default with Danish as the second language: see Language.
- Secrets (access codes, API keys) are listed in the adapter's `secret_keys` and are masked in API responses.
- Work on a branch per feature and open a pull request to `main`; CI runs the tests.
