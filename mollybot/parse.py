"""Turn MapleStory Idle patch-note text into guild content schedules.

Nexon publishes season/round periods in patch notes as small tables, e.g.

    🔸Guild Training Ground Seasons Added
    Round   Period
    Round 1
    November 27, 2026 (Fri) 12:00 PM ~ December 2, 2026 (Wed) 9:59 PM (Server Time)

The date format has varied between posts, so the parser accepts several.
Anything it can't map to exactly one known content with clean dates becomes a
"review" item for officers instead of being added automatically.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo

SECTION = re.compile(r"^\s*(🔸|🔹|◆)")  # top-level patch-note heading
SUBSECTION = re.compile(r"^\s*(◼|■|▪|▶)")  # heading nested under a 🔸
YEAR = re.compile(r"\b20\d\d\b")
RANGE_SPLIT = re.compile(r"\s*~\s*|\s+[–—]\s+")
LABEL = re.compile(r"^(Season|Round|Week)\s*(\d+)\b", re.I)
WEEKDAY_PAREN = re.compile(r"\((Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\.?\)", re.I)
WEEKDAY_PREFIX = re.compile(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\.?,?\s+", re.I)
SCHEDULE_WORDS = re.compile(r"season|round|schedule|period|duration", re.I)
CHANGE_WORDS = re.compile(
    r"postpone|extend|delay|cancel|suspend|ends? early|reschedul|"
    r"(period|schedule|end time|reset time)s? (has|have|will) (been )?chang",
    re.I,
)
TIMING_WORDS = re.compile(r"season|round|period|schedule|deadline|settlement|reset|\bends?\b|start", re.I)
FORMATS = (
    "%B %d %Y %I:%M %p",
    "%b %d %Y %I:%M %p",
    "%Y-%m-%d %I:%M %p",
    "%Y.%m.%d %I:%M %p",
    "%B %d %Y %H:%M",
    "%b %d %Y %H:%M",
    "%Y-%m-%d %H:%M",
    "%Y.%m.%d %H:%M",
)
MAX_ROUND_LENGTH = timedelta(days=60)  # sanity check against misreads (event periods run ~3 weeks)


@dataclass
class Event:
    content: str
    label: str
    start: datetime
    end: datetime
    source: str

    @property
    def id(self) -> str:
        return f"{self.content}:{self.end.date().isoformat()}"

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "content": self.content,
            "label": self.label,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "source": self.source,
        }


@dataclass
class Review:
    """Something an officer should look at before it reaches the schedule."""

    reason: str
    heading: str
    lines: list[str]
    source: str
    content: str | None = None
    proposed: list[Event] = field(default_factory=list)

    @property
    def latest_end(self) -> datetime | None:
        return max((e.end for e in self.proposed), default=None)


def parse_datetime(text: str, tz: tzinfo) -> datetime | None:
    s = re.sub(r"\(?server time\)?", " ", text, flags=re.I)
    s = WEEKDAY_PAREN.sub(" ", s).strip()
    s = WEEKDAY_PREFIX.sub("", s)
    s = s.replace(",", " ")
    s = re.sub(r"\bSept\b", "Sep", s)
    s = re.sub(r"\b([ap])\.?m\.?(?=\s|$)", lambda m: m.group(1).upper() + "M", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    for fmt in FORMATS:
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=tz)
        except ValueError:
            continue
    return None


def parse_range(line: str, tz: tzinfo) -> tuple[datetime, datetime] | None:
    line = re.sub(r"^[^\d]*?:\s+", "", line.strip())  # "📌 Event Period: Friday, ..." → "Friday, ..."
    parts = RANGE_SPLIT.split(line)
    if len(parts) != 2:
        return None
    start, end = parse_datetime(parts[0], tz), parse_datetime(parts[1], tz)
    if not start or not end or not (start < end <= start + MAX_ROUND_LENGTH):
        return None
    return start, end


def looks_like_range(line: str) -> bool:
    return len(YEAR.findall(line)) >= 2 and bool(RANGE_SPLIT.search(line))


def html_to_lines(html_text: str) -> list[str]:
    import html as htmllib

    text = re.sub(r"<br\s*/?>|</p>|</li>|</tr>|</td>|</th>|</h\d>|</div>", "\n", html_text, flags=re.I)
    text = htmllib.unescape(re.sub(r"<[^>]+>", "", text))
    return [ln.strip() for ln in text.split("\n") if ln.strip()]


def _sections(lines: list[str]):
    """Yield (context, body_lines). Context = parent heading + sub-heading."""
    parent, heading, body = "", "", []
    for ln in lines:
        if SECTION.match(ln) or SUBSECTION.match(ln):
            if heading:
                yield heading, body
            if SECTION.match(ln):
                parent, heading = ln, ln
            else:
                heading = f"{parent} › {ln}" if parent else ln
            body = []
        else:
            body.append(ln)
    if heading:
        yield heading, body


def parse_patch_note(lines: list[str], contents: dict, tz: tzinfo, source: str):
    """Return (events, reviews) found in one forum post."""
    events: list[Event] = []
    reviews: list[Review] = []

    for heading, body in _sections(lines):
        context = " ".join([heading] + body[:2]).lower()
        matched = [cid for cid, c in contents.items() if any(m.lower() in context for m in c.get("match", []))]
        range_lines = [ln for ln in body if looks_like_range(ln)]

        if not range_lines:
            sentences = re.split(r"(?<=[.!?])\s+|\n", "\n".join(body))
            if matched and any(CHANGE_WORDS.search(s) and TIMING_WORDS.search(s) for s in sentences):
                reviews.append(Review("Possible schedule change", heading, body[:12], source, matched[0]))
            continue
        if not matched and "guild" not in context:
            continue  # a non-guild event table
        if not SCHEDULE_WORDS.search(context):
            continue

        proposed, failed, label = [], [], ""
        for ln in body:
            m = LABEL.match(ln)
            if m:
                label = f"{m.group(1).title()} {m.group(2)}"
                rest = ln[m.end():].strip(" :-|")
                if not looks_like_range(rest):
                    continue
                ln = rest
            if not looks_like_range(ln):
                continue
            parsed = parse_range(ln, tz)
            if parsed is None:
                failed.append(ln)
                continue
            proposed.append(Event(matched[0] if len(matched) == 1 else "unknown", label, *parsed, source))

        if len(matched) == 1 and proposed and not failed:
            events.extend(proposed)
        else:
            if not matched:
                reason = "Guild schedule for content Molly Bot doesn't know yet"
            elif len(matched) > 1:
                reason = f"Heading mentions several contents ({', '.join(matched)})"
            else:
                reason = f"Couldn't read {len(failed)} of {len(range_lines)} dates"
            reviews.append(
                Review(reason, heading, body[:30], source, matched[0] if len(matched) == 1 else None, proposed)
            )
    return events, reviews
