from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from mollybot import config as config_mod
from mollybot import jobs, state as state_mod
from mollybot.parse import parse_datetime, parse_patch_note

FIX = Path(__file__).parent / "fixtures"
UTC = ZoneInfo("UTC")


def load_with(tmp_path, **bot):
    import yaml
    raw = yaml.safe_load(config_mod.ROOT.joinpath("config.yaml").read_text())
    raw["bot"].update(bot)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False))
    return config_mod.load(path)


@pytest.fixture(autouse=True)
def not_in_actions(monkeypatch):
    """Tests run the same locally and on GitHub (where GITHUB_ACTIONS=true enables secret checks)."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


@pytest.fixture
def cfg(tmp_path):
    return load_with(tmp_path, server_timezone="UTC", reminder_time="10:00", late_grace_hours=6, guides_channel_id="")


def test_server_names_map_to_faq_offsets(tmp_path):
    bera = load_with(tmp_path, server="Bera")
    end = parse_datetime("December 7, 2026 (Mon) 9:59 PM", bera.tz)
    assert end.astimezone(UTC) == datetime(2026, 12, 8, 5, 59, tzinfo=UTC)  # UTC−8
    assert load_with(tmp_path, server="skania").tz.utcoffset(None).total_seconds() == 9 * 3600
    with pytest.raises(config_mod.ConfigError):
        load_with(tmp_path, server="")  # must choose a server
    with pytest.raises(config_mod.ConfigError):
        load_with(tmp_path, server="Scania")


@pytest.fixture
def st(tmp_path):
    return state_mod.load(tmp_path / "none.json")


def lines(name):
    return [x.strip() for x in (FIX / name).read_text().split("\n") if x.strip()]


@pytest.mark.parametrize("text", [
    "November 26, 2026 (Thu) 12:00 PM",
    "2026-11-26 (Thu) 12:00 PM",
    "Thu, Nov 26, 2026, 12:00 PM",
    "November 26, 2026 (Thu) 12:00 PM (Server Time)",
])
def test_date_formats(text):
    assert parse_datetime(text, UTC) == datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize("fixture,content,count,last_end", [
    ("3588304.txt", "guild_war", 12, datetime(2027, 2, 15, 21, 59, tzinfo=UTC)),
    ("3588304.txt", "guild_training_ground", 3, datetime(2026, 12, 16, 21, 59, tzinfo=UTC)),
    ("3575991.txt", "guild_boss_battle", 3, datetime(2026, 11, 25, 21, 59, tzinfo=UTC)),
    ("3537355.txt", "guild_war", 12, datetime(2026, 11, 23, 21, 59, tzinfo=UTC)),  # nested ◼ heading
    ("3522342.txt", "guild_boss_battle", 3, datetime(2026, 9, 2, 21, 59, tzinfo=UTC)),  # ISO dates, en dash
])
def test_patch_notes(cfg, fixture, content, count, last_end):
    events, _ = parse_patch_note(lines(fixture), cfg.contents, UTC, fixture)
    mine = [e for e in events if e.content == content]
    assert len(mine) == count
    assert mine[-1].end == last_end


def test_balance_change_is_not_schedule_change(cfg):
    _, reviews = parse_patch_note(lines("3588304.txt"), cfg.contents, UTC, "x")
    assert not any("Inferno Wolf" in r.heading for r in reviews)
    assert any("Co-op" in r.heading and r.proposed for r in reviews)  # unknown guild event → officers


def test_last_day_reminder_sent_once(cfg, st, monkeypatch):
    posted = []
    monkeypatch.setattr("mollybot.discord.post", lambda c, ch, p, d=False: posted.append((ch, p)))
    events, _ = parse_patch_note(lines("3588304.txt"), cfg.contents, UTC, "x")
    st["events"] = {e.id: e.to_json() for e in events}

    # Monday Dec 7 2026: Guild War Season 54 ends 21:59. Before 10:00 → nothing.
    assert jobs.remind(cfg, st, datetime(2026, 12, 7, 9, 30, tzinfo=UTC)) == 0
    # Late cron run at 10:40 → sends; second run → no duplicate.
    assert jobs.remind(cfg, st, datetime(2026, 12, 7, 10, 40, tzinfo=UTC)) == 1
    assert jobs.remind(cfg, st, datetime(2026, 12, 7, 11, 5, tzinfo=UTC)) == 0
    embed = posted[0][1]["embeds"][0]
    assert embed["title"] == "⚔️ Last day for Guild War!"
    assert embed["description"] == "Please run and check #guides to maximize your score."


def test_weekly_content_and_skip(cfg, st, monkeypatch):
    posted = []
    monkeypatch.setattr("mollybot.discord.post", lambda c, ch, p, d=False: posted.append(p))
    sunday = datetime(2026, 12, 6, 10, 5, tzinfo=UTC)
    assert jobs.remind(cfg, st, sunday) == 1  # Guild Conquest
    assert "Conquest" in posted[0]["embeds"][0]["title"]
    assert posted[0]["embeds"][0]["description"].startswith("Please run and check")

    jobs.skip(cfg, st, "guild_bounties", None, datetime(2026, 12, 10, tzinfo=UTC))
    assert jobs.remind(cfg, st, datetime(2026, 12, 12, 10, 5, tzinfo=UTC)) == 0


def test_too_late_reminders_are_dropped(cfg, st, monkeypatch):
    monkeypatch.setattr("mollybot.discord.post", lambda *a, **k: None)
    assert jobs.remind(cfg, st, datetime(2026, 12, 6, 17, 0, tzinfo=UTC)) == 0  # 7h after 10:00, grace is 6h


def test_extra_event_overrides_detected(cfg, st):
    cfg.raw["extra_events"] = [{"content": "guild_war", "end": "2026-12-07 23:00", "label": "Season 54 (extended)"}]
    events, _ = parse_patch_note(lines("3588304.txt"), cfg.contents, UTC, "x")
    st["events"] = {e.id: e.to_json() for e in events}
    from mollybot.schedule import deadlines
    war = [d for d in deadlines(cfg, st, datetime(2026, 12, 7, tzinfo=UTC), datetime(2026, 12, 7, 23, tzinfo=UTC))
           if d.content == "guild_war"]
    assert len(war) == 1 and war[0].label == "Season 54 (extended)"


class FakeForum:
    def threads(self, community, board):
        return [{"threadId": "3588304", "title": "November 26 Patch Notes"}] if board == 6675 else []

    def thread(self, community, tid):
        html = "".join(f"<p>{ln}</p>" for ln in lines("3588304.txt"))
        return {"content": html}

    def thread_url(self, community, board, tid):
        return f"https://example/{tid}"


def test_monitor_and_approve(cfg, st, monkeypatch):
    posted = []
    monkeypatch.setattr("mollybot.discord.post", lambda c, ch, p, d=False: posted.append(ch))
    report = jobs.monitor(cfg, st, datetime(2026, 12, 3, tzinfo=UTC), fetch=FakeForum())
    assert report["added"] == 13 and report["pending"] == 1
    assert posted == [] and len(st["officer_notes"]) == 2  # saved for the Sunday digest
    rid = next(iter(st["pending"]))
    with pytest.raises(SystemExit):
        jobs.approve(cfg, st, rid)  # unknown content needs a name
    assert jobs.approve(cfg, st, rid, "guild_conquest") == ["guild_conquest:2026-12-16"]
    # Second pass: thread already seen, nothing new.
    assert jobs.monitor(cfg, st, datetime(2026, 12, 3, 3, tzinfo=UTC), fetch=FakeForum())["new_threads"] == 0


def test_times_shown_in_pt_and_et(tmp_path):
    from mollybot import discord
    bera = load_with(tmp_path, server="Bera")
    winter = bera.parse_local("2026-12-07 21:59")
    assert discord.times(bera, winter) == "Mon Dec 7, 9:59 PM PT · Tue Dec 8, 12:59 AM ET"
    summer = bera.parse_local("2026-07-06 21:59")  # Bera stays UTC−8; Pacific moves to PDT
    assert discord.times(bera, summer) == "Mon Jul 6, 10:59 PM PT · Tue Jul 7, 1:59 AM ET"
    assert discord.times(bera, bera.parse_local("2026-12-04 12:00")) == "Fri Dec 4, 12:00 PM PT · 3:00 PM ET"


def test_officer_posts_convert_nexon_times(tmp_path, monkeypatch):
    bera = load_with(tmp_path, server="Bera")
    st = state_mod.load(tmp_path / "none.json")
    jobs.monitor(bera, st, datetime(2026, 12, 3, tzinfo=UTC), fetch=FakeForum())
    posts = [n["body"] for n in st["officer_notes"]]
    assert "Guild War** Season 54 – Season 64: next ends Mon Dec 7, 9:59 PM PT · Tue Dec 8, 12:59 AM ET" in posts[0]
    coop = next(p for p in posts if "Co-op" in p)
    assert "→ Fri Nov 27, 12:00 AM PT · 3:00 AM ET  to  Wed Dec 16, 11:59 PM PT · Thu Dec 17, 2:59 AM ET" in coop


def test_guide_links_to_channel_unless_message_set(cfg):
    from mollybot import discord
    from mollybot.schedule import Deadline
    d = Deadline("guild_war", datetime(2026, 12, 7, 21, 59, tzinfo=UTC), True, "Season 54")
    now = datetime(2026, 12, 7, 10, tzinfo=UTC)
    text = lambda: discord.reminder_payload(cfg, d, "day1000", now)["embeds"][0]["description"]
    assert text() == "Please run and check #guides to maximize your score."  # no channel ID yet: plain text
    cfg.raw["bot"]["guides_channel_id"] = "123456789"
    assert text() == "Please run and check <#123456789> to maximize your score."  # clickable channel
    cfg.raw["content"]["guild_war"]["guide"] = "https://discord.com/channels/1/2/3"
    assert "(https://discord.com/channels/1/2/3)" in text()


def test_weekly_digest(cfg, st, monkeypatch):
    monkeypatch.setattr("mollybot.discord.post", lambda *a, **k: None)
    jobs.monitor(cfg, st, datetime(2026, 12, 3, tzinfo=UTC), fetch=FakeForum())
    posted = []
    monkeypatch.setattr("mollybot.discord.post", lambda c, ch, p, d=False: posted.append((ch, p)))
    assert jobs.digest(cfg, st, datetime(2026, 12, 6, 10, tzinfo=UTC)) == 2
    channels = {ch for ch, _ in posted}
    embeds = [e for _, p in posted for e in p["embeds"]]
    assert channels == {"leadership"} and len(embeds) == 3
    head = embeds[0]["description"]
    assert "Guild War** · Season 54: last day Mon Dec 7" in head
    assert "Waiting for review" in head and "Co-op Mission Event" in head
    assert st["officer_notes"] == []
    posted.clear()
    jobs.digest(cfg, st, datetime(2026, 12, 13, 10, tzinfo=UTC))  # quiet week: still posts the week ahead
    assert len(posted) == 1 and "0 updates" in posted[0][1]["embeds"][0]["description"]


def test_digest_keeps_notes_when_secret_missing(cfg, st, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("DISCORD_LEADERSHIP_WEBHOOK_URL", raising=False)
    st["officer_notes"] = [{"title": "t", "body": "b", "kind": "info", "at": "x"}]
    with pytest.raises(SystemExit):
        jobs.digest(cfg, st, datetime(2026, 12, 6, tzinfo=UTC))
    assert len(st["officer_notes"]) == 1


@pytest.mark.parametrize("fixture,content", [
    ("3449161.txt", "guild_boss_battle"),       # May 2026: "Round 1: 5/22 (Fri) 12:00 PM ~ ..." (no year)
    ("3474001.txt", "guild_training_ground"),   # June 2026: start and end on separate lines
])
def test_old_formats_are_flagged_not_skipped(cfg, fixture, content):
    events, reviews = parse_patch_note(lines(fixture), cfg.contents, UTC, fixture)
    assert not events
    assert any(r.content == content or r.content is None for r in reviews)


def test_rotation_warning_after_last_round(cfg, st, monkeypatch):
    events, _ = parse_patch_note(lines("3588304.txt"), cfg.contents, UTC, "x")
    st["events"] = {e.id: e.to_json() for e in events}
    quiet = type("F", (), {"threads": lambda s, c, b: []})()
    jobs.monitor(cfg, st, datetime(2026, 12, 17, 12, tzinfo=UTC), fetch=quiet)  # 1 day after Round 3: no warning yet
    assert not any("Boss Battle" in n["title"] for n in st["officer_notes"])
    jobs.monitor(cfg, st, datetime(2026, 12, 19, 12, tzinfo=UTC), fetch=quiet)  # 2+ days, nothing new
    titles = [n["title"] for n in st["officer_notes"]]
    assert titles.count("⏳ No new Guild Boss Battle / Guild Training Ground dates yet") == 1


def test_workflow_runs_cover_the_reminder_window(tmp_path):
    """Every scheduled reminder run must fall after reminder_time and within late_grace_hours."""
    import yaml
    from datetime import timedelta
    real = config_mod.load()
    wf = yaml.safe_load(config_mod.ROOT.joinpath(".github/workflows/reminders.yml").read_text())
    crons = [c["cron"].split() for c in wf[True]["schedule"]]
    day = datetime(2026, 12, 7, tzinfo=UTC)
    runs = [day.replace(hour=int(h), minute=int(m)).astimezone(real.tz)
            for m, hours, *_ in crons for h in hours.split(",")]
    h, mi = map(int, real.bot["reminder_time"].split(":"))
    due = runs[0].replace(hour=h, minute=mi)
    assert len(runs) >= 3
    for r in runs:
        assert due <= r < due + timedelta(hours=real.bot["late_grace_hours"]), r


def test_digest_posts_once_per_day(cfg, st, monkeypatch):
    posted = []
    monkeypatch.setattr("mollybot.discord.post", lambda c, ch, p, d=False: posted.append(ch))
    assert jobs.digest(cfg, st, datetime(2026, 12, 6, 16, 20, tzinfo=UTC)) == 0   # timer test run
    assert jobs.digest(cfg, st, datetime(2026, 12, 6, 18, 17, tzinfo=UTC)) == -1  # Sunday timer: skipped
    assert jobs.digest(cfg, st, datetime(2026, 12, 6, 19, 40, tzinfo=UTC)) == -1  # GitHub schedule: skipped
    assert jobs.digest(cfg, st, datetime(2026, 12, 13, 18, 17, tzinfo=UTC)) == 0  # next Sunday posts
    assert len(posted) == 2
