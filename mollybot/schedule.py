"""Combine weekly content, detected seasons and officer overrides into one list of deadlines."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from .config import WEEKDAYS, Config, parse_hhmm


@dataclass
class Deadline:
    content: str
    end: datetime
    end_known: bool  # False when only the day is known
    label: str = ""
    source: str = ""

    @property
    def id(self) -> str:
        return f"{self.content}:{self.end.date().isoformat()}"


def deadlines(cfg: Config, state: dict, start: datetime, end: datetime) -> list[Deadline]:
    """All deadlines whose last day falls between start and end (inclusive by date)."""
    found: dict[str, Deadline] = {}
    first, last = start.astimezone(cfg.tz).date(), end.astimezone(cfg.tz).date()

    for cid, c in cfg.contents.items():
        if c["schedule"] != "weekly":
            continue
        weekday = WEEKDAYS.index(c["ends_on"])
        at = parse_hhmm(c["ends_at"], cid) if c.get("ends_at") else time(23, 59)
        day = first + timedelta(days=(weekday - first.weekday()) % 7)
        while day <= last:
            d = Deadline(cid, datetime.combine(day, at, cfg.tz), bool(c.get("ends_at")), source="weekly")
            found[d.id] = d
            day += timedelta(days=7)

    for e in state["events"].values():
        if e["content"] not in cfg.contents:
            continue
        d = Deadline(e["content"], datetime.fromisoformat(e["end"]).astimezone(cfg.tz), True, e.get("label", ""), e.get("source", ""))
        if first <= d.end.date() <= last:
            found[d.id] = d

    for e in cfg.raw["extra_events"]:
        d = Deadline(e["content"], cfg.parse_local(str(e["end"])), True, e.get("label", ""), "config")
        if first <= d.end.date() <= last and e["content"] in cfg.contents:
            found[d.id] = d  # replaces a detected deadline on the same day

    skipped = set(cfg.raw["skip"]) | set(state["skips"])
    return sorted((d for d in found.values() if d.id not in skipped), key=lambda d: d.end)


def reminder_times(cfg: Config, d: Deadline) -> list[tuple[str, datetime]]:
    """(tag, when) for each reminder configured for this deadline."""
    out = []
    for r in cfg.reminders_for(d.content):
        if "last_day" in r:
            at = parse_hhmm(r["last_day"], d.content)
            when = datetime.combine(d.end.date(), at, cfg.tz)
            if d.end_known and when >= d.end:
                continue
            out.append((f"day{at.strftime('%H%M')}", when))
        elif d.end_known:
            hours = r["hours_before_end"]
            out.append((f"h{hours}", d.end - timedelta(hours=hours)))
    return out
