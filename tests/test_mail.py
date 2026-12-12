"""E-mail notifications: mail server settings, bundling, throttling, daily summary, mails to colleagues."""
import asyncio
import json
import threading
import time
from email import message_from_bytes, policy

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.mailer import transport
from app.mailer.service import BATCH_S, next_at
from app.queue import service as queue_service


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    monkeypatch.setattr(queue_service, "TICK_S", 0.1)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.post("/api/setup", json={"profile": "inhouse", "farm_name": "Fabrikken",
                                   "modules": {"inhouse": True, "queue": True, "filament": True}})
        yield c


@pytest.fixture()
def outbox(client):
    """Mails 'sent' by the app: (to, subject, text, html, logo)."""
    sent = []

    async def fake(cfg, to, subject, text, html, logo):
        sent.append({"to": to, "subject": subject, "text": text, "html": html, "logo": logo, "cfg": cfg})
    client.app.state.mail.transport = fake
    return sent


def setup_smtp(c, **kw):
    body = {"method": "smtp", "preset": "gmail", "host": "smtp.gmail.com", "port": 587, "security": "starttls",
            "username": "farm@gmail.com", "password": "abcd efgh ijkl mnop", "from_addr": "farm@gmail.com",
            "from_name": "Print room", **kw}
    r = c.put("/api/mail/settings", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def add_person(c, to="ole@firma.dk", delivery="instant", events=None, **cfg):
    r = c.post("/api/notify/channels", json={"kind": "email", "name": to, "config": {"to": to, "delivery": delivery, **cfg},
                                              "events": events})
    assert r.status_code == 201, r.text
    return r.json()


def flush(c, now=None):
    async def go():
        return await c.app.state.mail.flush(now)
    return c.portal.call(go)


def notify(c, event, title, body="", pid=None):
    async def go():
        c.app.state.notify.notify(event, title, body, pid)
    c.portal.call(go)


# ---------------------------------------------------------------- settings
def test_settings_hide_secrets_and_are_not_in_general_settings(client):
    st = setup_smtp(client)
    assert st["configured"] and st["password"] == "••••••"
    assert all(not k.startswith("mail.") for k in client.get("/api/settings").json())
    raw = client.app.state.mail.db.one("SELECT value FROM settings WHERE key = 'mail.password'")["value"]
    assert "abcd" not in raw  # encrypted in the database
    # saving the mask keeps the password
    client.put("/api/mail/settings", json={"password": "••••••", "from_name": "X"})
    assert client.app.state.mail.config()["password"] == "abcd efgh ijkl mnop"
    assert client.put("/api/mail/settings", json={"from_addr": "not an address"}).status_code == 400
    assert "microsoft365" in client.get("/api/mail/settings").json()["presets"]


def test_graph_needs_app_login(client):
    client.put("/api/mail/settings", json={"method": "graph", "from_addr": "print@firma.dk", "tenant": "firma.dk",
                                           "client_id": "abc"})
    assert not client.get("/api/mail/settings").json()["configured"]
    client.put("/api/mail/settings", json={"client_secret": "s3cret"})
    assert client.get("/api/mail/settings").json()["configured"]


def test_test_mail(client, outbox):
    assert client.post("/api/mail/test", json={"to": "ole@firma.dk"}).status_code == 502  # not set up
    setup_smtp(client)
    assert client.post("/api/mail/test", json={"to": "nope"}).status_code == 400
    r = client.post("/api/mail/test", json={"to": "ole@firma.dk"})
    assert r.status_code == 200, r.text
    m = outbox[-1]
    assert m["to"] == ["ole@firma.dk"] and m["subject"] == "Test from Spoolmill"
    assert "Fabrikken" in m["html"] and "It works" in m["text"]


def test_email_recipient_is_validated(client):
    setup_smtp(client)
    r = client.post("/api/notify/channels", json={"kind": "email", "config": {"to": "ole"}})
    assert r.status_code == 400 and "not an e-mail" in r.json()["detail"]
    r = client.post("/api/notify/channels", json={"kind": "email", "config": {"to": "ole@firma.dk", "delivery": "sometimes"}})
    assert r.status_code == 400


def test_channel_test_button_sends_a_mail(client, outbox):
    setup_smtp(client)
    ch = add_person(client)
    assert client.post(f"/api/notify/channels/{ch['id']}/test").json() == {"ok": True}
    assert outbox[-1]["to"] == ["ole@firma.dk"]
    assert client.get("/api/notify/log").json()[0]["ok"] == 1


# ---------------------------------------------------------------- bundling, throttling, summary
def test_several_messages_become_one_mail(client, outbox):
    setup_smtp(client)
    add_person(client)
    notify(client, "print_done", "Bambu 1: done ✓", "Bracket is done.", 1)
    notify(client, "print_done", "Bambu 2: done ✓", "Hook is done.", 2)
    notify(client, "filament_low", "Bambu 1: filament almost empty", "PLA has 50 g left.", 1)
    assert flush(client) == 0  # waits a little for more
    assert flush(client, time.time() + BATCH_S + 1) == 1
    m = outbox[-1]
    assert m["subject"] == "3 updates from Fabrikken"
    assert "PRINTS" in m["text"] and "FILAMENT AND PLATES" in m["text"] and "Hook is done." in m["text"]
    assert flush(client, time.time() + BATCH_S + 5) == 0  # nothing left


def test_one_finished_print_shows_its_facts_once(client, outbox):
    setup_smtp(client)
    client.app.state.notify.prefs.update({"app_url": "http://farm.local:8080"})
    add_person(client)
    db = client.app.state.mail.db
    pid = db.execute("INSERT INTO printers (name, kind, config, created_at, model, group_name) "
                     "VALUES ('Bambu 1', 'simulator', '{}', ?, 'P1S', 'Værksted, hylde 2')", (time.time(),))
    jid = db.start_job(pid, "Bracket.3mf", started_at=time.time() - 5400)
    db.end_job(jid, "success")
    sid = db.execute("INSERT INTO filament_spools (brand, material, color_name, remaining_g, created_at) "
                     "VALUES ('Bambu', 'PLA', 'PLA Basic Sort', 612.4, ?)", (time.time(),))
    db.execute("INSERT INTO filament_usage (job_id, spool_id, grams) VALUES (?, ?, 41.6)", (jid, sid))

    async def go():
        client.app.state.notify.notify("print_done", "Bambu 1: done ✓", "Bracket.3mf is done.", pid, job_id=jid)
    client.portal.call(go)
    assert flush(client, time.time() + BATCH_S + 1) == 1
    m = outbox[-1]
    assert m["subject"] == "Bambu 1: done ✓"
    assert m["text"].count("Bambu 1: done ✓") == 1  # the heading, not again above the message
    for line in ("Printer: Bambu 1 (P1S)", "Placement: Værksted, hylde 2", "Spool: Bambu PLA Basic Sort, 612 g left",
                 "File: Bracket.3mf", "Print time: 1h 30m", "Filament: 42 g"):
        assert line in m["text"], line
    assert "Open the printer" in m["html"] and "http://farm.local:8080/#/notify" in m["html"]
    assert "prefers-color-scheme:dark" in m["html"] and 'name="color-scheme"' in m["html"]


def test_urgent_goes_right_away_and_takes_the_rest_along(client, outbox):
    setup_smtp(client)
    add_person(client)
    notify(client, "print_done", "Bambu 1: done ✓", "", 1)
    notify(client, "printer_error", "Bambu 2: error", "Nozzle clogged.", 2)
    assert flush(client) == 1
    assert "NEEDS ATTENTION" in outbox[-1]["text"] and "Bambu 1: done" in outbox[-1]["text"]


def test_same_reminder_is_not_repeated(client, outbox):
    setup_smtp(client)
    add_person(client)
    svc = client.app.state.mail
    notify(client, "filament_low", "Bambu 1: filament almost empty", "50 g", 1)
    client.app.state.notify._recent.clear()  # past the phone duplicate guard
    notify(client, "filament_low", "Bambu 1: filament almost empty", "20 g", 1)
    assert len(svc.pending()) == 1
    client.app.state.notify._recent.clear()
    notify(client, "print_done", "Bambu 1: done ✓", "a", 1)
    client.app.state.notify._recent.clear()
    notify(client, "print_done", "Bambu 1: done ✓", "b", 1)
    assert len(svc.pending()) == 3  # every finished print counts


def test_only_what_the_person_chose(client, outbox):
    setup_smtp(client)
    add_person(client, "boss@firma.dk", events=["printer_error"])
    notify(client, "print_done", "Bambu 1: done ✓", "", 1)
    assert client.app.state.mail.pending() == []


def test_important_now_rest_in_daily_summary(client, outbox):
    setup_smtp(client)
    add_person(client, delivery="important", digest_at="16:00")
    notify(client, "print_done", "Bambu 1: done ✓", "Bracket.", 1)
    notify(client, "print_failed", "Bambu 2: print failed", "Spaghetti.", 2)
    assert flush(client, time.time() + BATCH_S + 1) == 1
    first = outbox[-1]
    assert first["subject"] == "Bambu 2: print failed" and "Bracket" not in first["text"]
    at = next_at("16:00", time.time())
    assert flush(client, at - 5) == 0
    assert flush(client, at + 1) == 1
    m = outbox[-1]
    assert m["subject"].startswith("Daily summary from Fabrikken") and "1 prints done" in m["text"]


def test_daily_cap_moves_the_rest_to_the_summary(client, outbox):
    setup_smtp(client, daily_cap=1)
    ch = add_person(client)
    notify(client, "print_done", "A: done ✓", "", 1)
    t0 = next_at("12:00", time.time() + BATCH_S + 1)  # midday, so the second flush is the same day
    assert flush(client, t0) == 1
    client.app.state.notify._recent.clear()
    notify(client, "print_done", "B: done ✓", "", 2)
    assert flush(client, t0 + BATCH_S + 1) == 0
    rows = client.app.state.mail.pending(ch["id"])
    assert len(rows) == 1 and rows[0]["digest"] == 1


def test_quiet_hours_hold_mail_until_morning(client, outbox):
    setup_smtp(client)
    add_person(client)
    from datetime import datetime, timedelta
    n = datetime.now()
    start, end = (n - timedelta(hours=1)).strftime("%H:%M"), (n + timedelta(hours=3)).strftime("%H:%M")
    client.put("/api/notify/settings", json={"quiet_enabled": True, "quiet_start": start, "quiet_end": end})
    notify(client, "print_done", "A: done ✓", "", 1)
    rows = client.app.state.mail.pending()
    assert len(rows) == 1 and rows[0]["send_after"] > time.time() + BATCH_S


def test_failed_send_is_retried_and_logged(client):
    setup_smtp(client)
    add_person(client)
    calls = []

    async def broken(*a):
        calls.append(1)
        raise transport.MailError("The mail server said no.")
    client.app.state.mail.transport = broken
    notify(client, "printer_error", "A: error", "x", 1)
    assert flush(client) == 0
    assert client.app.state.mail.pending()[0]["tries"] == 1
    assert client.get("/api/notify/log").json()[0]["ok"] == 0


# ---------------------------------------------------------------- colleagues
def _colleague_request(c, login="ole@firma.dk"):
    r = c.post("/api/inhouse/people", json={"name": "Ole", "login": login, "role": "requester", "password": "hemmelig1"})
    assert r.status_code == 201, r.text
    assert c.post("/api/inhouse/portal/login", json={"login": login, "password": "hemmelig1"}).status_code == 200
    r = c.post("/api/inhouse/portal/requests", data={"data": json.dumps({"title": "Beslag", "qty": 2, "kind": "print"})})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _wait(outbox, n=1):
    for _ in range(50):
        if len(outbox) >= n:
            return
        time.sleep(0.05)


def test_colleague_gets_a_mail_when_the_part_is_ready(client, outbox):
    setup_smtp(client)
    client.put("/api/inhouse/settings", json={"pickup": "The shelf by the door"})
    rid = _colleague_request(client)
    r = client.post(f"/api/inhouse/requests/{rid}/decide", json={"action": "ready"})
    assert r.status_code == 200, r.text
    _wait(outbox)
    m = outbox[-1]
    assert m["to"] == ["ole@firma.dk"] and m["subject"] == "Your part is ready: Beslag"
    assert "The shelf by the door" in m["text"] and "turn these mails off" in m["text"]


def test_colleague_gets_nothing_for_other_steps_and_can_opt_out(client, outbox):
    setup_smtp(client)
    rid = _colleague_request(client)
    client.post(f"/api/inhouse/requests/{rid}/decide", json={"action": "approve"})
    time.sleep(0.2)
    assert outbox == []  # approved / queued / printing: no mail
    v = client.get("/api/inhouse/portal/mail").json()
    assert v["available"] and v["on"] and v["address"] == "ole@firma.dk"
    assert client.put("/api/inhouse/portal/mail", json={"on": False}).json()["on"] is False
    client.post(f"/api/inhouse/requests/{rid}/decide", json={"action": "ready"})
    time.sleep(0.2)
    assert outbox == []


def test_colleague_without_address_or_with_mail_off_in_settings(client, outbox):
    setup_smtp(client, colleagues=False)
    rid = _colleague_request(client)
    client.post(f"/api/inhouse/requests/{rid}/decide", json={"action": "ready"})
    time.sleep(0.2)
    assert outbox == []
    assert client.get("/api/inhouse/portal/mail").json()["available"] is False


def test_send_for_other_modules(client, outbox):
    async def go():
        return await client.app.state.mail.send("ole@firma.dk", "Welcome", "Your account is ready.")
    assert client.portal.call(go) is False  # not set up: no error
    setup_smtp(client)
    assert client.portal.call(go) is True
    assert outbox[-1]["subject"] == "Welcome" and "Your account is ready." in outbox[-1]["text"]


def test_filament_reorder_is_said_once(client):
    sent = []
    client.app.state.notify.notify = lambda event, title, body, pid=None, now=None: sent.append((event, title, body))
    c = client
    c.put("/api/filament/targets", json={"material": "PLA", "color_name": "Black", "min_spools": 2})
    c.app.state.mail.check_reorder()
    c.app.state.mail.check_reorder()
    assert [s[0] for s in sent] == ["filament_reorder"]
    assert "2 × PLA Black" in sent[0][2]


# ---------------------------------------------------------------- real SMTP conversation
class _FakeSMTP:
    """A tiny SMTP server in a thread: enough for EHLO/AUTH/MAIL/RCPT/DATA."""

    def __init__(self):
        import socket
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.data = b""
        self.auth = None
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        conn, _ = self.sock.accept()
        f = conn.makefile("rb")
        conn.sendall(b"220 fake ESMTP\r\n")
        while True:
            line = f.readline()
            if not line:
                return
            cmd = line.strip().upper()
            if cmd.startswith(b"EHLO"):
                conn.sendall(b"250-fake\r\n250 AUTH PLAIN LOGIN\r\n")
            elif cmd.startswith(b"AUTH"):
                self.auth = line.strip()
                conn.sendall(b"235 ok\r\n")
            elif cmd == b"DATA":
                conn.sendall(b"354 go\r\n")
                buf = b""
                while True:
                    ln = f.readline()
                    if ln == b".\r\n":
                        break
                    buf += ln
                self.data = buf
                conn.sendall(b"250 queued\r\n")
            elif cmd == b"QUIT":
                conn.sendall(b"221 bye\r\n")
                conn.close()
                return
            else:
                conn.sendall(b"250 ok\r\n")


def test_smtp_sends_text_html_and_logo():
    srv = _FakeSMTP()
    cfg = {"host": "127.0.0.1", "port": srv.port, "security": "none", "username": "u", "password": "p",
           "from_addr": "farm@firma.dk", "from_name": "Print room"}
    msg = transport.build(cfg, ["ole@firma.dk"], "Bambu 1: færdig ✓", "tekst", "<p>html</p>", b"\x89PNG fake")
    transport.send_smtp(cfg, msg)
    for _ in range(40):
        if srv.data:
            break
        time.sleep(0.05)
    got = message_from_bytes(srv.data, policy=policy.default)
    assert got["Subject"] == "Bambu 1: færdig ✓" and got["Auto-Submitted"] == "auto-generated"
    assert got["Date"] and got["Message-ID"].endswith("@firma.dk>") and got["X-Auto-Response-Suppress"] == "All"
    assert srv.auth is not None
    kinds = [p.get_content_type() for p in got.walk()]
    assert "text/plain" in kinds and "text/html" in kinds and "image/png" in kinds


def test_smtp_errors_are_plain():
    cfg = {"host": "127.0.0.1", "port": 1, "security": "none", "from_addr": "a@b.dk"}
    msg = transport.build(cfg, ["x@b.dk"], "s", "t", "<p>h</p>", None)
    with pytest.raises(transport.MailError, match="Couldn't reach the mail server"):
        transport.send_smtp(cfg, msg)
    with pytest.raises(transport.MailError, match="address"):
        transport.send_smtp({**cfg, "host": ""}, msg)


def test_graph_sends_with_app_login():
    import httpx
    calls = []

    def handler(req: httpx.Request):
        calls.append(req)
        if "oauth2" in str(req.url):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx.Response(202)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    g = transport.GraphSender()
    cfg = {"tenant": "firma.dk", "client_id": "cid", "client_secret": "sec", "from_addr": "print@firma.dk"}
    asyncio.run(g.send(cfg, ["ole@firma.dk"], "Hej", "<p>x</p>", b"png", client=client))
    assert "firma.dk/oauth2/v2.0/token" in str(calls[0].url)
    assert str(calls[1].url).endswith("/users/print@firma.dk/sendMail")
    assert calls[1].headers["Authorization"] == "Bearer tok"

    def denied(req):
        if "oauth2" in str(req.url):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx.Response(403, json={"error": {"message": "Access is denied"}})
    g2 = transport.GraphSender()
    with pytest.raises(transport.MailError, match="Mail.Send"):
        asyncio.run(g2.send(cfg, ["ole@firma.dk"], "Hej", "<p>x</p>", None,
                            client=httpx.AsyncClient(transport=httpx.MockTransport(denied))))
