# Architecture

PrintFarm is a single Python process (FastAPI + SQLite) that keeps a live connection to every printer and serves a plain-JavaScript dashboard. No build step, no cloud, no external services. It must stay installable with `pip install -r requirements.txt` on a Raspberry Pi.

```
app/
  models.py          PrinterState + Status: the one normalized printer state every brand maps to
  adapters/          one file per printer brand
    base.py          PrinterAdapter: start/stop/pause/resume/cancel/start_print, emit(state)
    bambu.py         Bambu Lab LAN: MQTT (8883, TLS) for status/commands, implicit FTPS (990) for files
    moonraker.py     Klipper via Moonraker HTTP (polling)
    octoprint.py     OctoPrint HTTP (polling)
    polling.py       shared HTTP polling base
    simulator.py     fake printer for demos and tests
  manager.py         PrinterManager: runs adapters, farm logic (plate clearing, job history), EventBus, live push
  db.py              SQLite + append-only MIGRATIONS list
  main.py            REST API, WebSocket /ws, static files
  static/            index.html, app.js (router + views), i18n.js (all texts), style.css
tests/               pytest; API tests drive simulated printers end to end
```

## Core concepts

- **Status** (`models.Status`): offline, idle, preparing, printing, paused, finished, failed, error. Adapters only map brand-specific data into this; farm logic never looks at brand data.
- **Plate clearing**: when a job ends (finished or failed) the manager sets `printers.plate_clear_pending`. A printer with a pending plate cannot start a new job (`PrinterManager.can_start`). The user clears it from the UI (`POST /api/printers/{id}/clear-plate`).
- **needs** (in the printer view): why a printer needs a human: `error`, `failed`, `paused`, `clear_plate`, or null.
- **display_status**: the status shown in the UI; `finished`/`failed` with the plate cleared shows as `ready`.
- **Job history**: `print_jobs` rows are opened when a printer becomes active and closed with `success`/`failed`/`cancelled`.

## How to build a feature on top (queue, filament, business, ...)

1. **New module, not edits to core.** Put a feature in its own package, e.g. `app/queue/` with `routes.py` (an `APIRouter`), `service.py` and its own tables. Register the router in `main.create_app` with one line.
2. **React to printers through events**, not by editing the manager:
   ```python
   manager.events.subscribe(handler)  # handler(event, printer_id, data); may be async
   ```
   Events: `state_changed` {old,new}, `job_started` {job_id,name}, `job_finished` {job_id,outcome,name}, `plate_cleared`, `printer_added`, `printer_removed`.
   Example: the queue listens for `plate_cleared` and calls `manager.start_print(...)` when `manager.can_start(pid)` is true.
3. **Database changes**: append a new SQL string to `db.MIGRATIONS`. Never edit or reorder existing entries. Prefix your tables with the feature (`queue_items`, `filament_spools`, ...). Reference printers with `REFERENCES printers(id) ON DELETE CASCADE`.
4. **API**: JSON under `/api/<feature>/...`. Errors as `HTTPException` with a Danish `detail` message (shown to the user as-is). Raise `AdapterError` for printer problems.
5. **UI**: add a page in `app/static/` as its own module (`queue.js`) exporting a `render(main)` function, add a route in `app.js` `render()` and a link in the sidebar in `index.html`. Use the existing CSS classes (`panel`, `card`, `btn`, `chip`, `status-pill`, `field`, `kv`, `tile`). All user-facing text goes through `t()` from `i18n.js` and is written in Danish.
6. **Live data**: if the UI needs push updates, call `manager.broadcast({"type": "<feature>.update", ...})`; `app.js` receives every message on the WebSocket.
7. **Tests**: add `tests/test_<feature>.py`; use the `client` fixture pattern from `tests/test_api.py` with simulator printers (`speed` makes jobs finish fast). `python -m pytest -q` must pass before merging.
8. **Optional features**: business features (orders, shipping, ...) must be switchable off in settings so a hobbyist sees a simple app. Use the `settings` table (key/value).

## Business module (`app/business/`, optional)

Off by default (`settings` key `business`, JSON). `routes.register(app, db, manager)` adds `/api/business/...` and `app.state.business`.

- **Products**: units per plate, plate time, filament, price, packed size/weight (for box math), `file_match` (normalized print-job name) and optional `file_id` (queue library).
- **Production runs** (e.g. 470/500): counted from `queue_item_finished` events tagged `business_run:<id>` when the run was sent to the queue, otherwise from core `job_finished` by matching the job name to `file_match`, or registered by hand. Good units go on stock.
- **Stock** is a ledger (`business_stock_moves`); on hand = sum. Open orders reserve stock oldest/earliest-due first; an order is `waiting` or `ready` from that allocation.
- **Orders**: open → packed (stock moves out, packages recorded) → shipped. "Produce missing" creates runs rounded up to whole plates.
- **Box math** (`packing.py`, pure): exact grid count for one product per box, 80 % volume rule for mixed boxes, weight limits, cheapest box that fits.
- **UI**: `static/business.js` + `business.css`; labels (100×150 mm, Code 128 barcode) and packing slips render client-side under `#/business/print/...`.
- Uses the queue only through `app.state.queue` (`add_item`, `cancel_by_tag`, `items(tag=)`) and `app.state.library` (`get`), and works without them.

## Adding a printer brand

Subclass `PrinterAdapter` (or `PollingAdapter` for HTTP APIs), map the printer's data to `PrinterState` in a pure `parse...()` function with unit tests, set `kind`, `accepts`, `secret_keys`, register it in `adapters/__init__.py`, and add its form fields to `KIND_INFO` in `static/i18n.js`.

## Conventions

- Python 3.11+, type hints, standard library first. New dependencies only when clearly worth it (must run on a Raspberry Pi).
- Code and comments in English; everything the user sees in Danish.
- Secrets (access codes, API keys) are listed in the adapter's `secret_keys` and are masked in API responses.
- Work on a branch per feature and open a pull request to `main`; CI runs the tests.
