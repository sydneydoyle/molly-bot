from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta, timezone

from . import discord, forum
from .config import Config
from .parse import LABEL, Event, Review, html_to_lines, looks_like_range, parse_patch_note, parse_range
from .schedule import deadlines, reminder_times


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


# --- reminders -------------------------------------------------------------------------------

def remind(cfg: Config, state: dict, now: datetime, dry_run: bool = False) -> int:
    """Send every reminder that is due and hasn't been sent. Returns how many were sent."""
    grace = timedelta(hours=cfg.bot["late_grace_hours"])
    sent = 0
    for d in deadlines(cfg, state, now - timedelta(days=1), now + timedelta(days=2)):
        for tag, when in reminder_times(cfg, d):
            key = f"{d.id}:{tag}"
            if key in state["sent"] or not (when <= now < when + grace) or (d.end_known and now >= d.end):
                continue
            discord.post(cfg, "announcements", discord.reminder_payload(cfg, d, tag, now), dry_run)
            state["sent"][key] = now.isoformat()
            sent += 1
    cutoff = (now - timedelta(days=60)).isoformat()
    state["sent"] = {k: v for k, v in state["sent"].items() if v >= cutoff}
    return sent


def remind_now(cfg: Config, state: dict, content: str, now: datetime, dry_run: bool = False) -> None:
    upcoming = [d for d in deadlines(cfg, state, now, now + timedelta(days=21))
                if d.content == content and (not d.end_known or d.end > now)]
    if not upcoming:
        raise SystemExit(f"No upcoming {content} deadline in the next 3 weeks.")
    discord.post(cfg, "announcements", discord.reminder_payload(cfg, upcoming[0], "now", now), dry_run)


def upcoming(cfg: Config, state: dict, now: datetime, days: int, post: bool, dry_run: bool = False) -> None:
    items = [d for d in deadlines(cfg, state, now, now + timedelta(days=days)) if not d.end_known or d.end > now]
    payload = discord.upcoming_payload(cfg, items, days)
    if post:
        discord.post(cfg, "announcements", payload, dry_run)
    else:
        for d in items:
            when = d.end.strftime("%a %b %d %H:%M") if d.end_known else d.end.strftime("%a %b %d") + " (time unknown)"
            print(f"{d.id:40} {when:28} {d.label:12} {d.source}")


def skip(cfg: Config, state: dict, content: str, date: str | None, now: datetime) -> str:
    if content not in cfg.contents:
        raise SystemExit(f"Unknown content {content!r}. Choose from: {', '.join(cfg.contents)}")
    if not date:
        nxt = [d for d in deadlines(cfg, state, now, now + timedelta(days=21)) if d.content == content]
        if not nxt:
            raise SystemExit(f"No upcoming {content} deadline to skip.")
        date = nxt[0].end.date().isoformat()
    key = f"{content}:{date}"
    if key not in state["skips"]:
        state["skips"].append(key)
    return key


# --- announcement monitor ----------------------------------------------------------------------

def _review_id(r: Review) -> str:
    return hashlib.sha1(f"{r.source}|{r.heading}".encode()).hexdigest()[:8]


def _summarize(cfg: Config, events: list[Event]) -> str:
    by_content: dict[str, list[Event]] = {}
    for e in events:
        by_content.setdefault(e.content, []).append(e)
    lines = []
    for cid, evs in by_content.items():
        name = cfg.contents.get(cid, {}).get("name", cid)
        first, last = evs[0], evs[-1]
        if len(evs) == 1:
            lines.append(f"**{name}** {first.label}: ends {discord.times(cfg, first.end)}")
        else:
            lines.append(f"**{name}** {first.label} – {last.label}: next ends {discord.times(cfg, first.end)}; "
                         f"dates run through {discord.day(cfg, last.end)}")
    return "\n".join(lines)


def _with_local_times(cfg: Config, lines: list[str]) -> str:
    """Nexon's text with each '(Server Time)' period also shown in the display zones."""
    out = []
    for ln in lines:
        out.append(ln)
        if looks_like_range(ln):
            rng = parse_range(LABEL.sub("", ln).strip(" :-|"), cfg.tz)
            if rng:
                out.append(f"  → {discord.times(cfg, rng[0])}  to  {discord.times(cfg, rng[1])}")
    return "\n".join(out)


def _queue(state: dict, now: datetime, title: str, body: str, kind: str = "info") -> None:
    """Save a note for the weekly officer digest."""
    state["officer_notes"].append({"title": title, "body": body, "kind": kind, "at": now.isoformat()})


def monitor(cfg: Config, state: dict, now: datetime, dry_run: bool = False, fetch=forum) -> dict:
    """Check the forum for new posts, update the schedule, and flag anything uncertain.
    Officer notes are saved for the weekly digest rather than posted right away."""
    community = cfg.raw["forum"]["community"]
    seen = set(state["seen_threads"])
    contents = cfg.contents
    report = {"new_threads": 0, "added": 0, "pending": 0}

    for board_name, board in cfg.raw["forum"]["boards"].items():
        for t in reversed(fetch.threads(community, board)):  # oldest first
            tid = str(t["threadId"])
            if tid in seen:
                continue
            report["new_threads"] += 1
            detail = fetch.thread(community, tid)
            url = fetch.thread_url(community, board, tid)
            source = f"{t['title']} <{url}>"
            events, reviews = parse_patch_note(html_to_lines(detail.get("content", "")), contents, cfg.tz, source)

            fresh = []
            for e in events:
                if e.end <= now:
                    continue
                old = state["events"].get(e.id)
                if old is None or old["end"] != e.end.isoformat():
                    state["events"][e.id] = e.to_json()
                    fresh.append(e)
            if fresh:
                report["added"] += len(fresh)
                _queue(state, now, "📅 Schedule updated from the forum",
                       f"{_summarize(cfg, fresh)}\n\nSource: [{t['title']}]({url})")

            for r in reviews:
                if r.proposed and r.latest_end and r.latest_end <= now:
                    continue  # already over
                rid = _review_id(r)
                excerpt = _with_local_times(cfg, r.lines[:15])
                if r.proposed:
                    state["pending"][rid] = {"reason": r.reason, "heading": r.heading, "source": source,
                                             "events": [e.to_json() for e in r.proposed]}
                    report["pending"] += 1
                    who = "" if r.content else " <content>"
                    action = (f"\n\nTo add these dates: **Actions → Manage Molly Bot → approve, argument `{rid}{who}`**"
                              f" (or reject `{rid}`). New content has to be added to config.yaml first.")
                elif r.content:
                    action = "\n\nNo dates were changed. If the schedule moved, add a correction under `extra_events` in config.yaml."
                else:
                    action = "\n\nNo dates were added. To get reminders for this, add it to config.yaml."
                _queue(state, now, f"🔎 Needs a look: {r.reason}",
                       f"**{r.heading}**\n```\n{excerpt[:900]}\n```Source: [{t['title']}]({url}){action}", "warn")
            state["seen_threads"].append(tid)
            seen.add(tid)

    # Warn officers when an announced schedule runs out: the 12 Guild War seasons, or the Boss Battle /
    # Training Ground rotation (checked as one group, since only one of them runs at a time).
    for cid, c in contents.items():
        days = c.get("warn_when_schedule_runs_out_days")
        if c["schedule"] != "announced" or days is None:
            continue
        group = [cid] + [g for g in c.get("shares_schedule_with", []) if g in contents]
        names = " / ".join(contents[g]["name"] for g in group)
        ends = [datetime.fromisoformat(e["end"]) for e in state["events"].values() if e["content"] in group]
        latest = max(ends, default=None)
        if latest and latest < now + timedelta(days=days):
            key = f"runout:{'+'.join(sorted(group))}:{latest.date()}"
            if key not in state["warned"]:
                _queue(state, now, f"⏳ No new {names} dates yet",
                       f"The last known {names} deadline ended or ends {discord.times(cfg, latest)}, and Nexon hasn't posted "
                       f"new dates. Reminders for it are paused until new dates appear in patch notes. If it's running in game, "
                       f"add the dates under `extra_events` in config.yaml.", "warn")
                state["warned"][key] = now.isoformat()
    return report


def digest(cfg: Config, state: dict, now: datetime, dry_run: bool = False) -> int:
    """Post the weekly officer digest: the week ahead, items waiting for review, and saved notes."""
    today = now.astimezone(cfg.tz).date().isoformat()
    if state.get("last_digest") == today:
        return -1  # already posted today: the outside timer and GitHub's schedule can both start it
    if (not dry_run and os.environ.get("GITHUB_ACTIONS") == "true"
            and not os.environ.get("DISCORD_LEADERSHIP_WEBHOOK_URL", "").strip()):
        raise SystemExit("DISCORD_LEADERSHIP_WEBHOOK_URL secret is not set; notes are kept for next week.")
    week = [d for d in deadlines(cfg, state, now, now + timedelta(days=6)) if not d.end_known or d.end > now]
    rows = [f"{cfg.contents[d.content].get('emoji', '')} **{cfg.contents[d.content]['name']}**"
            + (f" · {d.label}" if d.label else "") + f": last day {discord.day(cfg, d.end)}" for d in week]
    body = "**This week's deadlines**\n" + ("\n".join(rows) or "None")
    if state["pending"]:
        body += "\n\n**Waiting for review** (Actions → Manage Molly Bot → approve / reject)\n" + "\n".join(
            f"`{rid}` {item['heading']}" for rid, item in state["pending"].items())
    notes = state["officer_notes"]
    body += f"\n\n{len(notes)} update{'s' if len(notes) != 1 else ''} from the forum this week" + (":" if notes else ".")
    embeds = [discord.note("🗓️ Weekly officer digest", body)["embeds"][0]]
    embeds += [discord.note(n["title"], n["body"], n["kind"])["embeds"][0] for n in notes]

    batch, size = [], 0
    for e in embeds:  # Discord: at most 10 embeds and ~6000 characters per message
        n = len(e["title"]) + len(e["description"])
        if batch and (len(batch) == 10 or size + n > 5500):
            discord.post(cfg, "leadership", {"embeds": batch, "allowed_mentions": {"parse": []}}, dry_run)
            batch, size = [], 0
        batch.append(e)
        size += n
    discord.post(cfg, "leadership", {"embeds": batch, "allowed_mentions": {"parse": []}}, dry_run)
    state["officer_notes"] = []
    if not dry_run:
        state["last_digest"] = today
    return len(notes)


def approve(cfg: Config, state: dict, rid: str, content: str | None = None) -> list[str]:
    """Accept a pending detection. `content` assigns it when the bot couldn't tell which content it was."""
    item = state["pending"].get(rid)
    if item is None:
        raise SystemExit(f"No pending item {rid!r}. Pending: {', '.join(state['pending']) or 'none'}")
    if content and content not in cfg.contents:
        raise SystemExit(f"Unknown content {content!r}. Choose from: {', '.join(cfg.contents)}")
    for e in item["events"]:
        if (content or e["content"]) not in cfg.contents:
            raise SystemExit(f"Say which content these dates belong to: approve {rid} <content>. "
                             f"Choose from: {', '.join(cfg.contents)} (add new content to config.yaml first).")
    state["pending"].pop(rid)
    added = []
    for e in item["events"]:
        e["content"] = content or e["content"]
        e["id"] = f"{e['content']}:{e['end'][:10]}"
        state["events"][e["id"]] = e
        added.append(e["id"])
    return added


def reject(state: dict, rid: str) -> None:
    if state["pending"].pop(rid, None) is None:
        raise SystemExit(f"No pending item {rid!r}.")
