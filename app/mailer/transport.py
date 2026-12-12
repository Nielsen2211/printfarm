"""How Spoolmill hands a finished e-mail to a mail server.

Two ways, both standard library + httpx:

- ``smtp``: any mail server with a login (Gmail with an app password, a company mail server, a relay without
  login, Microsoft 365 while the tenant still allows SMTP AUTH).
- ``graph``: Microsoft 365 through the Microsoft Graph API with an app registration (tenant, client id, client secret,
  permission Mail.Send). Microsoft turns SMTP AUTH with a password off by default at the end of December 2026, so this
  is the way that keeps working for Microsoft 365.
"""
from __future__ import annotations

import base64
import smtplib
import socket
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

import httpx

from ..i18n import tr

TIMEOUT = 20.0
GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN = "https://login.microsoftonline.com"

# Ready-made settings, picked with one click on the page. "help" texts are in the browser.
PRESETS: dict[str, dict] = {
    "microsoft365": {"method": "graph"},
    "microsoft365_smtp": {"method": "smtp", "host": "smtp.office365.com", "port": 587, "security": "starttls"},
    "gmail": {"method": "smtp", "host": "smtp.gmail.com", "port": 587, "security": "starttls"},
    "relay": {"method": "smtp", "host": "", "port": 25, "security": "starttls"},
    "other": {"method": "smtp", "host": "", "port": 587, "security": "starttls"},
}


class MailError(Exception):
    pass


def build(cfg: dict, to: list[str], subject: str, text: str, html: str, logo: bytes | None) -> EmailMessage:
    """A multipart message: plain text + HTML (+ the logo as an inline picture ``cid:logo``)."""
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = formataddr((cfg.get("from_name") or "Spoolmill", cfg["from_addr"]))
    m["To"] = ", ".join(to)
    m["Message-ID"] = make_msgid(domain=cfg["from_addr"].rpartition("@")[2] or None)
    m["Date"] = formatdate(localtime=True)  # a mail without Date counts against it in spam filters
    m["Auto-Submitted"] = "auto-generated"  # no out-of-office replies back to us
    m["X-Auto-Response-Suppress"] = "All"  # the same for Exchange / Microsoft 365
    m.set_content(text)
    m.add_alternative(html, subtype="html")
    if logo:
        m.get_payload()[1].add_related(logo, "image", "png", cid="<logo>", filename="logo.png")
    return m


def send_smtp(cfg: dict, msg: EmailMessage) -> None:
    """Blocking: run it in a thread."""
    host, port = (cfg.get("host") or "").strip(), int(cfg.get("port") or 587)
    if not host:
        raise MailError(tr("Type the mail server's address"))
    sec = cfg.get("security") or "starttls"
    ctx = ssl.create_default_context()
    try:
        if sec == "ssl":
            s = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=ctx)
        else:
            s = smtplib.SMTP(host, port, timeout=TIMEOUT)
        with s:
            s.ehlo()
            if sec == "starttls":
                s.starttls(context=ctx)
                s.ehlo()
            if cfg.get("username"):
                s.login(cfg["username"], cfg.get("password") or "")
            s.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        hint = ""
        if "gmail" in host:
            hint = " " + tr("Gmail needs an app password, not your normal password.")
        elif "office365" in host or "outlook" in host:
            hint = " " + tr("Your Microsoft 365 may have SMTP login turned off. Use the Microsoft 365 (app) choice instead.")
        raise MailError(tr("The mail server didn't accept the login.") + hint + _detail(e)) from e
    except smtplib.SMTPNotSupportedError as e:
        raise MailError(tr("The mail server doesn't support this security setting. Try another one.") + _detail(e)) from e
    except smtplib.SMTPRecipientsRefused as e:
        raise MailError(tr("The mail server refused the address: {to}", to=", ".join(e.recipients))) from e
    except smtplib.SMTPSenderRefused as e:
        raise MailError(tr("The mail server won't send from {addr}. Use the address you log in with.", addr=e.sender)) from e
    except smtplib.SMTPException as e:
        raise MailError(tr("The mail server said no.") + _detail(e)) from e
    except ssl.SSLError as e:
        raise MailError(tr("Secure connection failed. Check the port and security setting (587 + STARTTLS or 465 + SSL).")) from e
    except (socket.timeout, TimeoutError) as e:
        raise MailError(tr("The mail server didn't answer. Check the address and port.")) from e
    except OSError as e:
        raise MailError(tr("Couldn't reach the mail server {host}:{port}.", host=host, port=port) + f" ({e.strerror or e})") from e


def _detail(e: smtplib.SMTPException) -> str:
    err = getattr(e, "smtp_error", b"")
    if isinstance(err, bytes):
        err = err.decode("utf-8", "replace")
    return f" ({str(err).strip()[:200]})" if err else ""


class GraphSender:
    """Microsoft 365 via Graph ``/users/{from}/sendMail`` with the client-credentials flow."""

    def __init__(self):
        self._token: tuple[str, str, float] | None = None  # (cache key, token, expires)

    async def token(self, cfg: dict, client: httpx.AsyncClient) -> str:
        key = f"{cfg.get('tenant')}|{cfg.get('client_id')}|{cfg.get('client_secret')}"
        if self._token and self._token[0] == key and self._token[2] > time.time() + 60:
            return self._token[1]
        for k, label in (("tenant", "Tenant"), ("client_id", "Client ID"), ("client_secret", "Client secret")):
            if not cfg.get(k):
                raise MailError(tr("Fill in {field}", field=label))
        r = await client.post(f"{LOGIN}/{cfg['tenant'].strip()}/oauth2/v2.0/token", data={
            "grant_type": "client_credentials", "client_id": cfg["client_id"].strip(),
            "client_secret": cfg["client_secret"], "scope": "https://graph.microsoft.com/.default"})
        if r.status_code != 200:
            raise MailError(tr("Microsoft didn't accept the app login.") + _graph_error(r))
        data = r.json()
        self._token = (key, data["access_token"], time.time() + int(data.get("expires_in", 3000)))
        return data["access_token"]

    async def send(self, cfg: dict, to: list[str], subject: str, html: str, logo: bytes | None,
                   client: httpx.AsyncClient | None = None) -> None:
        own = client is None
        client = client or httpx.AsyncClient(timeout=TIMEOUT)
        try:
            tok = await self.token(cfg, client)
            msg = {"subject": subject, "body": {"contentType": "HTML", "content": html},
                   "toRecipients": [{"emailAddress": {"address": a}} for a in to]}
            if logo:
                msg["attachments"] = [{"@odata.type": "#microsoft.graph.fileAttachment", "name": "logo.png",
                                       "contentType": "image/png", "contentBytes": base64.b64encode(logo).decode(),
                                       "isInline": True, "contentId": "logo"}]
            r = await client.post(f"{GRAPH}/users/{cfg['from_addr']}/sendMail",
                                  headers={"Authorization": f"Bearer {tok}"},
                                  json={"message": msg, "saveToSentItems": False})
            if r.status_code == 401:
                self._token = None
            if r.status_code >= 400:
                hint = ""
                if r.status_code == 403:
                    hint = " " + tr("Give the app the Mail.Send permission (Application) and press Grant admin consent.")
                elif r.status_code == 404:
                    hint = " " + tr("The From address must be a real mailbox in your Microsoft 365.")
                raise MailError(tr("Microsoft 365 didn't send the mail.") + hint + _graph_error(r))
        except httpx.HTTPError as e:
            raise MailError(tr("Couldn't reach Microsoft 365: {error}", error=e.__class__.__name__)) from e
        finally:
            if own:
                await client.aclose()


def _graph_error(r: httpx.Response) -> str:
    try:
        d = r.json()
        msg = d.get("error_description") or (d.get("error") or {}).get("message") or ""
    except ValueError:
        msg = r.text
    msg = str(msg).splitlines()[0][:200] if msg else str(r.status_code)
    return f" ({msg})"
