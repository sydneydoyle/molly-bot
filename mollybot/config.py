from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
HHMM = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")
# From Nexon's official FAQ ("When does rewards reset for various contents?"). Fixed offsets, no DST.
# Etc/GMT signs are inverted: Etc/GMT-9 is UTC+9.
SERVER_ZONES = {
    "skania": "Etc/GMT-9",
    "aria": "Etc/GMT-8",
    "aquila": "Etc/GMT-8",
    "luna": "Etc/GMT-1",
    "bera": "Etc/GMT+8",
}


class ConfigError(ValueError):
    pass


def parse_hhmm(value: str, where: str) -> time:
    if not isinstance(value, str) or not HHMM.match(value):
        raise ConfigError(f'{where}: expected a time like "10:00", got {value!r}')
    h, m = value.split(":")
    return time(int(h), int(m))


@dataclass
class Config:
    raw: dict
    tz: ZoneInfo

    @property
    def bot(self) -> dict:
        return self.raw["bot"]

    @property
    def contents(self) -> dict:
        return {k: v for k, v in self.raw["content"].items() if v.get("enabled", True)}

    @property
    def display_zones(self) -> list[dict]:
        """Zones every mentioned time is shown in: [{'label': 'PT', 'tz': ZoneInfo}, ...]."""
        return self.raw["bot"]["_display_zones"]

    def reminders_for(self, cid: str) -> list[dict]:
        return self.contents[cid].get("reminders") or [{"last_day": self.bot["reminder_time"]}]

    def parse_local(self, value: str) -> datetime:
        return datetime.strptime(value, "%Y-%m-%d %H:%M").replace(tzinfo=self.tz)


def load(path: Path | None = None) -> Config:
    path = path or ROOT / "config.yaml"
    raw = yaml.safe_load(path.read_text())
    bot = raw.setdefault("bot", {})
    bot.setdefault("name", "Molly Bot")
    bot.setdefault("reminder_time", "10:00")
    bot.setdefault("late_grace_hours", 6)
    server = str(bot.get("server") or "").strip().lower()
    if server and server not in SERVER_ZONES:
        raise ConfigError(f"bot.server must be one of: {', '.join(s.title() for s in SERVER_ZONES)}")
    zone = bot.get("server_timezone") or SERVER_ZONES.get(server)
    if not zone:
        raise ConfigError("bot.server is not set: choose your guild's server (Skania, Aria, Aquila, Luna or Bera)")
    try:
        tz = ZoneInfo(zone)
    except Exception as exc:  # ZoneInfoNotFoundError, ValueError
        raise ConfigError(f"bot.server_timezone: unknown time zone {zone!r}") from exc
    parse_hhmm(bot["reminder_time"], "bot.reminder_time")
    zones = bot.get("show_times_in") or {"PT": "America/Los_Angeles", "ET": "America/New_York"}
    if not isinstance(zones, dict):
        raise ConfigError('bot.show_times_in must map a label to a time zone, e.g. PT: America/Los_Angeles')
    bot["_display_zones"] = []
    for label, zone in zones.items():
        try:
            bot["_display_zones"].append({"label": str(label), "tz": ZoneInfo(zone)})
        except Exception as exc:
            raise ConfigError(f"bot.show_times_in.{label}: unknown time zone {zone!r}") from exc
    raw.setdefault("extra_events", [])
    raw["extra_events"] = raw["extra_events"] or []
    raw["skip"] = raw.get("skip") or []
    raw.setdefault("forum", {"community": "maplestoryidle", "boards": {}})

    content = raw.get("content") or {}
    if not content:
        raise ConfigError("content: define at least one guild content")
    for cid, c in content.items():
        where = f"content.{cid}"
        if not c.get("name"):
            raise ConfigError(f"{where}.name is required")
        c.setdefault("match", [])
        sched = c.get("schedule")
        if sched == "weekly":
            if str(c.get("ends_on", "")).lower() not in WEEKDAYS:
                raise ConfigError(f"{where}.ends_on must be a weekday name")
            c["ends_on"] = c["ends_on"].lower()
            if c.get("ends_at") is not None:
                parse_hhmm(c["ends_at"], f"{where}.ends_at")
        elif sched != "announced":
            raise ConfigError(f"{where}.schedule must be 'announced' or 'weekly'")
        for r in c.get("reminders") or []:
            if "last_day" in r:
                parse_hhmm(r["last_day"], f"{where}.reminders.last_day")
            elif not isinstance(r.get("hours_before_end"), (int, float)):
                raise ConfigError(f"{where}.reminders: use last_day: \"HH:MM\" or hours_before_end: N")

    cfg = Config(raw, tz)
    for i, e in enumerate(raw["extra_events"]):
        if e.get("content") not in content:
            raise ConfigError(f"extra_events[{i}].content must be one of: {', '.join(content)}")
        try:
            cfg.parse_local(str(e["end"]))
        except (KeyError, ValueError) as exc:
            raise ConfigError(f'extra_events[{i}].end must look like "2026-12-07 21:59"') from exc
    return cfg
