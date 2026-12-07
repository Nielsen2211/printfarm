# Spoolmill API (v1)

A small, stable local API so other programs can work with Spoolmill: a webshop can send orders and print
jobs, a spreadsheet can show printer status, a script can upload files. Everything stays on your network.

- Base address: `http://<printfarm>:8080/api/v1` (or `https://<printfarm>:8443/api/v1` with HTTPS on).
- Make a key in the app under **Settings → API for other programs**. It is shown once; Spoolmill only
  keeps a hash. One key per program, so you can stop one without the others.
- Send it with every call: `Authorization: Bearer pf_...` (or `X-API-Key: pf_...`).
- **Read only** keys can use every `GET`. **Read and change** keys can also add files, jobs and orders and
  pause/resume/cancel printers.
- Answers are JSON. Lists can be fetched as CSV with `?format=csv` (Excel: Data → From Web → Advanced, add
  the `Authorization` header). Durations are seconds; times are ISO 8601 in Spoolmill's time zone.
- Errors: `{"detail": "..."}` with 400 (bad input), 401 (no/unknown key), 403 (read-only key),
  404 (not found, or the business module is off), 409 (the printer can't do that now).
- Machine-readable description: `GET /api/v1/openapi.json` (no key needed).

The program must be able to reach Spoolmill: run it on a computer at home, or connect it with Tailscale.
Don't open a port on your router. A hosted webshop (Shopify, WooCommerce) can't call your home Spoolmill
directly; let a small script at home fetch new orders from the shop and post them here.

## Endpoints

| Method | Path | What |
|---|---|---|
| GET | `/api/v1` | Check the key; farm summary (printers by status, need attention, queued jobs) |
| GET | `/api/v1/printers` | All printers: `id, name, placement, model, status, needs, job, progress, remaining_s, finishes_at, temps, error` |
| GET | `/api/v1/printers/{id}` | One printer |
| POST | `/api/v1/printers/{id}/{action}` | `pause`, `resume`, `cancel`, `clear-plate` (write) |
| GET | `/api/v1/jobs` | Print history, newest first. `?limit=`, `?printer_id=`, `?since=<unix time>` |
| GET | `/api/v1/files` | Files in the library. `?q=` searches |
| POST | `/api/v1/files` | Multipart upload: `file`, optional `folder`, `copies` (queue now), `reference` (write) |
| GET | `/api/v1/queue` | Queue jobs. `?status=active\|done\|all`, `?reference=` |
| POST | `/api/v1/queue` | `{file_id, copies, priority, printer_id, plate, note, reference}` (write) |
| GET | `/api/v1/queue/{id}` | One queue job |
| DELETE | `/api/v1/queue/{id}` | Remove from the queue; copies already printing finish (write) |
| GET | `/api/v1/products` | Products and stock (business module) |
| GET | `/api/v1/orders` | Orders. `?status=active\|open\|packed\|shipped\|waiting\|ready` |
| GET | `/api/v1/orders/{number}` | One order, by your order number (or our id) |
| POST | `/api/v1/orders` | Create an order (write), see below |

`reference` is your own text (e.g. the webshop's order number) saved on a queue job, so you can find it again.
Priorities: 2 urgent, 1 high, 0 normal, -1 low.

### Orders (business module)

```json
POST /api/v1/orders
{
  "number": "1001",            // your order number; sending it again returns the existing order (200, "created": false)
  "channel": "Webshop",
  "customer": "Anna Jensen", "address": "Vej 1", "zip": "8000", "city": "Aarhus", "email": "anna@example.com",
  "due_date": "2026-12-20",
  "lines": [{"sku": "HOOK-4", "qty": 2}, {"name": "Plant stake", "qty": 10, "unit_price": 15}],
  "produce": true              // send what's missing from stock to the print queue
}
```

Each line names a product by `sku`, `product_id` or exact `name`. Without `unit_price` the product's price is used.
The answer is the order with `state`: `waiting` (missing stock), `ready`, `packed`, `shipped` or `cancelled`.

## Examples

```bash
KEY=pf_...; PF=http://spoolmill.local:8080
curl -H "Authorization: Bearer $KEY" $PF/api/v1/printers
curl -H "Authorization: Bearer $KEY" -F file=@hook.3mf -F copies=3 -F reference=order-1001 $PF/api/v1/files
curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"file_id": 12, "copies": 5}' $PF/api/v1/queue
```

```python
import requests
BASE, H = "http://spoolmill.local:8080/api/v1", {"Authorization": "Bearer pf_..."}
for p in requests.get(f"{BASE}/printers", headers=H).json():
    print(p["name"], p["status"], p["progress"])
```

The app's API page shows the same examples (curl, Python, JavaScript, Excel) filled in with your own address and key.

## Notes for developers

`app/publicapi/`: `keys.py` (keys, SHA-256 only), `routes.py` (`/api/apikeys` for the app, `/api/v1`). The
`AuthGuard` (`app/auth/routes.py`) checks the key for every `/api/v1/...` path, also when login is off;
a key never opens the app's internal API, and the login cookie never opens `/api/v1`. Keep v1 backwards
compatible: add fields and endpoints, don't rename or remove them.
