"""Where notifications go. Each sender posts one message to a phone-notification service.

ntfy (free app, can be self-hosted), Telegram, Pushover, Discord and a generic webhook
(for Home Assistant, Node-RED ...). All plain HTTPS POSTs with httpx.
"""
from __future__ import annotations

import httpx

from ..i18n import tr

TIMEOUT = 10.0

# kind -> config keys; secret keys are masked in API responses
KINDS: dict[str, dict] = {
    "ntfy": {"required": ["topic"], "optional": ["server", "token"], "secret": ["token"]},
    "telegram": {"required": ["bot_token", "chat_id"], "optional": [], "secret": ["bot_token"]},
    "pushover": {"required": ["app_token", "user_key"], "optional": [], "secret": ["app_token", "user_key"]},
    "discord": {"required": ["webhook_url"], "optional": [], "secret": ["webhook_url"]},
    "webhook": {"required": ["url"], "optional": [], "secret": []},
    # sent by app/mailer (NotifyService.add_handler): bundled, throttled, optional daily summary
    "email": {"required": ["to"], "optional": ["delivery", "digest_at", "lang"], "secret": []},
}


class SendError(Exception):
    pass


def _check(r: httpx.Response):
    if r.status_code >= 400:
        raise SendError(tr("The service answered {code}: {text}", code=r.status_code, text=r.text[:200]))


async def send(kind: str, config: dict, msg: dict, client: httpx.AsyncClient | None = None):
    """msg: title, body, priority ('high'|'default'|'low'), url (optional), event, tags."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT)
    try:
        title, body, url = msg["title"], msg["body"], msg.get("url")
        high = msg.get("priority") == "high"
        if kind == "ntfy":
            server = (config.get("server") or "https://ntfy.sh").rstrip("/")
            if not server.startswith("http"):
                server = "https://" + server
            # JSON publishing keeps Danish letters intact in the title (headers are latin-1 only)
            payload = {"topic": config["topic"], "title": title, "message": body,
                       "priority": 5 if high else (2 if msg.get("priority") == "low" else 3),
                       "tags": msg.get("tags") or []}
            if url:
                payload["click"] = url
            headers = {"Authorization": f"Bearer {config['token']}"} if config.get("token") else {}
            _check(await client.post(server, json=payload, headers=headers))
        elif kind == "telegram":
            text = f"*{_tg_escape(title)}*\n{_tg_escape(body)}"
            if url:
                text += f"\n{_tg_escape(url)}"
            _check(await client.post(f"https://api.telegram.org/bot{config['bot_token']}/sendMessage",
                                     json={"chat_id": config["chat_id"], "text": text, "parse_mode": "MarkdownV2"}))
        elif kind == "pushover":
            data = {"token": config["app_token"], "user": config["user_key"], "title": title, "message": body,
                    "priority": 1 if high else 0}
            if url:
                data["url"] = url
            _check(await client.post("https://api.pushover.net/1/messages.json", data=data))
        elif kind == "discord":
            content = f"**{title}**\n{body}" + (f"\n{url}" if url else "")
            _check(await client.post(config["webhook_url"], json={"content": content[:1900]}))
        elif kind == "webhook":
            _check(await client.post(config["url"], json=msg))
        else:
            raise SendError(tr("Unknown type: {kind}", kind=kind))
    except httpx.HTTPError as e:
        raise SendError(tr("Couldn't reach the service: {error}", error=e.__class__.__name__)) from e
    except KeyError as e:
        raise SendError(tr("Missing setting: {key}", key=e.args[0])) from e
    finally:
        if own:
            await client.aclose()


def _tg_escape(s: str) -> str:
    for ch in r"\_*[]()~`>#+-=|{}.!":
        s = s.replace(ch, "\\" + ch)
    return s
