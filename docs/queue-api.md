# Queue and file library API

Module: `app/queue/` (library.py, metadata.py, schedule.py, planner.py, service.py, routes.py).
Tables: `library_files`, `queue_items`, `queue_runs`, `queue_printers` (migration 2).

## Concepts

- **File** (`library_files`): an uploaded `.gcode`, `.bgcode` or `.3mf` with metadata read from the slicer
  (time, grams, filament types/colours, printer model, thumbnail). A Bambu `.gcode.3mf` can hold
  several **plates**; each plate is printed separately. `.gco` and `.g` are stored as `.gcode` (every
  printer takes that name); 3D models (`.stl`, `.step`, `.obj`, ...) are refused with a "slice it first" message.
- **Folders and tags**: `folder` is a path, `/` makes a subfolder (`Kunder/Ole`). Tags are in
  `library_tags` (migration 9). Search columns `search_text`, `filament_types`, `colors` are kept up to
  date by `Library.reindex(id)` (search logic in `app/queue/search.py`: typos forgiven, any word order,
  `-word` leaves out, name matches rank first).
- **Item** (`queue_items`): "print plate P of file F, N copies". Has priority (2 Haster, 1 Høj,
  0 Normal, -1 Lav), queue position, optional pin to a printer or group, `tag` for other modules,
  `held` (on hold), `options` (passed to the printer; `any_model`, `match_color` are queue options).
- **Run** (`queue_runs`): one copy sent to one printer. Linked to the core `print_jobs` row.
  Failed/cancelled copies go back into the queue automatically; after `max_failures` failures in
  a row the item is put on hold.
- **Dispatch**: whenever a printer can start (`manager.can_start`), automatic start is on, and the
  printer is not opted out, the queue picks an item with `planner.pick` and starts it.
- **Schedule** ("Din dag"): when someone is there to clear plates. `continuous` (awake from/to) or
  `rounds` (fixed times, weekdays). The planner follows queue order but may jump up to 8 places to
  pick a job that finishes just before someone comes by (e.g. a long job before the night).

## Python API (`app.state.queue`, `app.state.library`)

```python
q = app.state.queue
item_id = q.add_item(file_id, copies=10, priority=0, tag="business_run:12",
                     printer_id=None, group=None, note="", plate=1)
q.items(status="active", tag="business_run:12")   # list of item dicts (see below)
q.item(item_id)
q.update_item(item_id, copies=12, held=True)
q.remove_item(item_id)          # copies already printing finish normally
q.cancel_by_tag("business_run:12") -> int
q.add_matcher(fn)               # fn(printer_view, item) -> (ok, reason_in_danish)
q.plan(hours=48)                # same as GET /api/queue/plan
q.upcoming(hours=24, limit=5)   # same as GET /api/queue/upcoming

lib = app.state.library
lib.list(q="", folder=None); lib.get(file_id); lib.path(file_dict)
```

Item dict: `id, file_id, plate, name, filename, ext, est_time_s, filament_g, filaments[{type,color,grams,slot}],
thumbnail_url, copies, done, failed, printing, remaining, priority, held, hold_reason, printer_id, group,
tag, note, options, status (queued|done|cancelled), runs[{printer_id, printer_name, progress, remaining_s}], eta`.

## Events (on `manager.events`, printer_id = printer)

| event | data |
|---|---|
| `queue_item_started` | `item_id, run_id, tag, file_id` |
| `queue_item_finished` | `item_id, run_id, tag, file_id, outcome` (`success`/`failed`/`cancelled`) |
| `queue_item_done` | `item_id, tag, file_id` (all copies printed) |

Count only `success` toward production; failures are re-queued by the queue itself.
Browser push: `{"type": "queue.update"}` on the WebSocket whenever the queue changes.

## REST

Library
- `GET /api/library/search` → `{items, total, offset, limit, sort}`. Filters: `q`, `folder` (`""` = no folder;
  subfolders included unless `sub=false`), `tag` (repeat; all must match), `type` (filament, repeat; any),
  `color` (hex, close match), `model`, `ext`, `sliced`, `printed=never|yes`, `time=short|medium|long|xlong`;
  `sort` = relevance | recent | newest | oldest | name | name_desc | time | time_desc | filament | filament_desc |
  size_desc | most_printed; `offset`, `limit` (≤ 500).
- `GET /api/library/files` same filters, every match as a plain list · `GET /api/library/ids` same filters → `{ids, total}`
- `GET /api/library/facets` → folders (with counts, parents included), tags, filament types, colours, printer models, file types
- `POST /api/library/bulk` `{ids, action: move|add_tags|remove_tags|delete, folder, tags, force}` → `{done, skipped}`
- `POST /api/library/folders/rename` `{old, new}` (subfolders move along) → `{moved}`
- `GET /api/library/files/{id}` (includes `queued` items and `tags`)
- `POST /api/library/files` multipart `files` (one or more), `folder` → list of files (`duplicate: true` if the same content was already there)
- `PATCH /api/library/files/{id}` `{name, folder, notes, tags}` · `DELETE /api/library/files/{id}[?force=true]` (409 if queued)
- `GET /api/library/files/{id}/thumbnail[?plate=N]` · `GET /api/library/files/{id}/download` · `GET /api/library/folders`

Queue
- `GET /api/queue/items?status=active|done|all&tag=` (items include `eta` and `waiting`, a Danish reason)
- `POST /api/queue/items` `{file_id, plate (0 = all plates), copies, priority, printer_id, group, tag, note, options, held, top}` → list of items
- `GET|PATCH|DELETE /api/queue/items/{id}` (GET includes `fits`: per printer ok/reason)
- `POST /api/queue/items/{id}/start` `{printer_id}` print one copy now
- `POST /api/queue/order` `{ids: [...]}` · `POST /api/queue/clear-done`
- `GET /api/queue/status` (settings, counts, recent log) · `PUT /api/queue/settings` `{auto, schedule, max_failures}`
- `PUT /api/queue/printers/{id}` `{auto}` · `POST /api/queue/dispatch` · `GET /api/queue/runs`
- `GET /api/queue/plan?hours=48` → `{rounds: [{at, plates[], starts[], filament[]}], timeline: [per printer], eta: {item_id: unix|null}, next_round, avg_wait_s}`
- `GET /api/queue/upcoming?hours=24&limit=5` → `{auto, mode, next_round, counts: {items, copies_left, held, printing}, starts: [first starts overall], printers: {id: {next: {item_id, name, start, end, thumbnail_url, colors, filament_type} | null, reason, auto}}}`. `reason` is only set when something waits in the queue but this printer gets nothing. Used by the dashboard section, printer cards and the printer drawer (`static/queue-extras.js`).
