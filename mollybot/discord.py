"""Post to Discord through webhooks. No bot token or always-on server needed."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime

from .config import Config
from .schedule import Deadline

USER_AGENT = "MollyBot (guild reminders, 1.0)"
COLORS = {"reminder": 0xF4A7B9, "info": 0x7AA2F7, "warn": 0xE0AF68}


def ts(dt: datetime, style: str = "F") -> str:
    """Discord timestamp: renders in each reader's own time zone."""
    return f"<t:{int(dt.timestamp())}:{style}>"


def _clock(t: datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def _date(t: datetime) -> str:
    return f"{t.strftime('%a %b')} {t.day}"


def times(cfg: Config, dt: datetime) -> str:
    """A moment in each configured display zone, e.g. 'Mon Dec 7, 9:59 PM PT · Tue Dec 8, 12:59 AM ET'.
    The date is repeated only when it differs between zones."""
    parts, last_date = [], None
    for z in cfg.display_zones:
        t = dt.astimezone(z["tz"])
        d = _date(t)
        parts.append(f"{_clock(t)} {z['label']}" if d == last_date else f"{d}, {_clock(t)} {z['label']}")
        last_date = d
    return " · ".join(parts)


def day(cfg: Config, dt: datetime) -> str:
    """A server-time date, e.g. 'Mon Dec 7'."""
    return _date(dt.astimezone(cfg.tz))


def day_name(cfg: Config, d: Deadline, today) -> str:
    """'today', 'tomorrow' or the weekday, in server time. No clock times: simpler to read."""
    delta = (d.end.astimezone(cfg.tz).date() - today).days
    return {0: "today", 1: "tomorrow"}.get(delta, d.end.astimezone(cfg.tz).strftime("%A"))


def reminder_payload(cfg: Config, d: Deadline, tag: str, now: datetime | None = None) -> dict:
    c = cfg.contents[d.content]
    emoji = c.get("emoji", "")
    today = (now or datetime.now(cfg.tz)).astimezone(cfg.tz).date()
    when = day_name(cfg, d, today)
    if tag.startswith("h"):
        title = f"{emoji} {c['name']} ends in {tag[1:]} hours!"
    elif when == "today":
        title = f"{emoji} {c.get('title') or 'Last day for ' + c['name'] + '!'}"
    else:
        title = f"{emoji} {c['name']} ends {when}"
    lines = [c.get("message", "").strip()]
    if tag.startswith("h"):
        lines.append(f"\n**Ends** {times(cfg, d.end)}")
    elif when == "today":
        lines.append("\n**Ends today**")
    embed = {"title": title.strip(), "description": "\n".join(lines).strip(), "color": COLORS["reminder"]}
    if d.label:
        embed["footer"] = {"text": d.label}
    guides_channel = str(cfg.bot.get("guides_channel_id") or "").strip()
    if c.get("guide"):  # a specific message link, if an officer set one for this content
        embed["fields"] = [{"name": "Guide", "value": f"[{c['name']} Guide]({c['guide']})"}]
    elif guides_channel:  # channel mention: still works when guide posts are replaced
        embed["fields"] = [{"name": "Guide", "value": f"See <#{guides_channel}>"}]
    return with_ping(cfg, {"embeds": [embed]})


def upcoming_payload(cfg: Config, items: list[Deadline], days: int) -> dict:
    if not items:
        body = "Nothing scheduled."
    else:
        rows = []
        for d in items:
            c = cfg.contents[d.content]
            label = f" · {d.label}" if d.label else ""
            rows.append(f"{c.get('emoji', '')} **{c['name']}**{label}: last day "
                        f"{d.end.astimezone(cfg.tz).strftime('%a %b')} {d.end.astimezone(cfg.tz).day}")
        body = "\n".join(rows)
    return {"embeds": [{"title": f"📅 Guild deadlines, next {days} days", "description": body, "color": COLORS["info"]}]}


def with_ping(cfg: Config, payload: dict) -> dict:
    role = str(cfg.bot.get("ping_role_id") or "").strip()
    if role:
        payload["content"] = f"<@&{role}>"
        payload["allowed_mentions"] = {"roles": [role]}
    else:
        payload["allowed_mentions"] = {"parse": []}
    return payload


def note(title: str, body: str, kind: str = "info") -> dict:
    return {"embeds": [{"title": title[:256], "description": body[:4000], "color": COLORS[kind]}],
            "allowed_mentions": {"parse": []}}


def post(cfg: Config, channel: str, payload: dict, dry_run: bool = False) -> None:
    """channel: 'announcements' or 'leadership'."""
    env = {"announcements": "DISCORD_WEBHOOK_URL", "leadership": "DISCORD_LEADERSHIP_WEBHOOK_URL"}[channel]
    url = os.environ.get(env, "").strip()
    payload = {"username": cfg.bot["name"], **({"avatar_url": cfg.bot["avatar_url"]} if cfg.bot.get("avatar_url") else {}), **payload}
    # The leadership channel is optional: without it, officer notes only appear in the Actions run log.
    if not url and not dry_run and channel == "announcements" and os.environ.get("GITHUB_ACTIONS") == "true":
        # Fail the run so nothing is marked as sent and state isn't saved; it retries once the secret exists.
        raise SystemExit(f"{env} secret is not set: add it under Settings → Secrets and variables → Actions.")
    if dry_run or not url:
        why = "dry run" if dry_run else f"{env} not set"
        print(f"--- [{channel}] ({why}) ---\n{json.dumps(payload, indent=2, ensure_ascii=False)}")
        return
    body = json.dumps(payload).encode()
    for attempt in range(3):
        req = urllib.request.Request(url + ("&" if "?" in url else "?") + "wait=true", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20):
                return
        except urllib.error.HTTPError as err:
            if err.code == 429 and attempt < 2:
                retry = json.loads(err.read() or b"{}").get("retry_after", 2)
                time.sleep(float(retry) + 0.5)
                continue
            raise RuntimeError(f"Discord rejected the {channel} post: HTTP {err.code} {err.read()[:300]!r}") from err
