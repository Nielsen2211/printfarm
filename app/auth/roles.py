"""What each role may do. Checked by the login guard (routes.AuthGuard) for every request of a logged-in person.

- ``owner``: everything, also adding people and changing settings. The first login is always an owner.
- ``operator``: the daily work: start, pause and stop prints, clear plates, the queue, files, slicing, spools,
  ticking off maintenance, in-house requests and production runs. No settings, printers or people.
- ``viewer``: looks only. Every page that shows printers, but no changes and nothing secret.

Only owners need a rule change when a new feature lands: a write the operator should be able to do is added to
``OPERATOR_WRITES``. Anything not listed is owner-only, so a new feature is safe by default.
"""
from __future__ import annotations

import re

ROLES = ("owner", "operator", "viewer")
WRITE = {"POST", "PUT", "PATCH", "DELETE"}

# Every logged-in person may log out, change their own password and log out their own devices.
# The handlers check that a non-owner only touches their own login.
ANYONE_WRITES = [re.compile(p) for p in (
    r"^/api/auth/logout$",
    r"^/api/auth/password$",
    r"^/api/auth/sessions/\d+$",
    r"^/api/auth/sessions/revoke-others$",
)]

OPERATOR_WRITES = [re.compile(p) for p in (
    r"^/api/printers/\d+/(print|pause|resume|cancel|clear-plate|did-finish|did-not-finish)$",
    r"^/api/queue/(items(/\d+(/start)?)?|order|clear-done|dispatch)$",
    r"^/api/library/",
    r"^/api/models/fetch$",
    r"^/api/gridfinity/(make|jobs/\w+/save)$",
    r"^/api/slicer/(jobs|profiles)(/|$)",
    r"^/api/filament/spools(/|$)",
    r"^/api/filament/jobs/\d+/usage$",
    r"^/api/stats/jobs/\d+/note$",
    r"^/api/maintenance/tasks/\d+/done$",
    r"^/api/maintenance/printers/\d+/mode$",
    r"^/api/plateswap/printers/\d+/(refill|swap)$",
    r"^/api/inhouse/(requests|buy|files)(/|$)",
    r"^/api/business/runs(/|$)",
    r"^/api/business/orders/\d+/(pack|unpack|ship|produce)$",
    r"^/api/business/boxes/plan$",
)]

# Reading these is for owners only: they hold addresses, tokens, backups or the setup of the computer.
OWNER_READS = (
    "/api/auth/users", "/api/auth/secrets", "/api/auth/remote", "/api/apikeys", "/api/system", "/api/notify",
    "/api/mail", "/api/publiclink", "/api/wifi", "/api/printernet", "/api/osupdate", "/api/https",
    "/api/retention", "/api/localname", "/api/discover", "/api/octoprint", "/api/business/sales",
    "/api/offsite",
)


def allowed(role: str, method: str, path: str) -> bool:
    """May a person with ``role`` make this request? (The WebSocket counts as a read.)"""
    if role == "owner":
        return True
    if role not in ROLES:
        return False
    if method in WRITE:
        if any(p.match(path) for p in ANYONE_WRITES):
            return True
        return role == "operator" and any(p.match(path) for p in OPERATOR_WRITES)
    return not any(path == p or path.startswith(p + "/") for p in OWNER_READS)
