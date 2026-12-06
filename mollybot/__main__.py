"""Molly Bot command line.

  python -m mollybot remind              send reminders that are due (run several times each morning)
  python -m mollybot monitor             read new forum posts and update the schedule (run every few hours)
  python -m mollybot digest              post the weekly officer digest (Sundays)
  python -m mollybot upcoming [--post]   list deadlines for the next week
  python -m mollybot remind-now CONTENT  post a reminder for CONTENT's next deadline right away
  python -m mollybot skip CONTENT [DATE] don't remind for CONTENT's next (or given) last day
  python -m mollybot approve ID [CONTENT] / reject ID   handle detections flagged for review
  python -m mollybot check               validate config.yaml

Add --dry-run to print Discord messages instead of posting them.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime

from . import config as config_mod
from . import jobs, state as state_mod


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mollybot", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="print messages instead of posting")
    p.add_argument("--now", help="pretend the time is this ISO datetime (testing)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("remind")
    sub.add_parser("monitor")
    sub.add_parser("digest")
    up = sub.add_parser("upcoming")
    up.add_argument("--days", type=int, default=7)
    up.add_argument("--post", action="store_true", help="post the list to the announcements channel")
    rn = sub.add_parser("remind-now")
    rn.add_argument("content")
    sk = sub.add_parser("skip")
    sk.add_argument("content")
    sk.add_argument("date", nargs="?", help="YYYY-MM-DD of the last day; default: the next one")
    ap = sub.add_parser("approve")
    ap.add_argument("id")
    ap.add_argument("content", nargs="?")
    rj = sub.add_parser("reject")
    rj.add_argument("id")
    sub.add_parser("check")
    args = p.parse_args(argv)

    try:
        cfg = config_mod.load()
    except config_mod.ConfigError as err:
        print(f"config.yaml problem: {err}", file=sys.stderr)
        return 2
    st = state_mod.load()
    now = datetime.fromisoformat(args.now) if args.now else jobs.now_utc()
    if now.tzinfo is None:
        now = now.replace(tzinfo=cfg.tz)

    if args.cmd == "check":
        print(f"config.yaml OK: {len(cfg.contents)} contents, server time {cfg.tz.key}")
        jobs.upcoming(cfg, st, now, 14, post=False)
        print(f"\nFlagged for review: {len(st['pending']) or 'none'}")
        for rid, item in st["pending"].items():
            dates = ", ".join(e["end"][:10] for e in item["events"])
            print(f"  {rid}  {item['heading']}  (last days: {dates})\n          {item['reason']} · {item['source']}")
        return 0
    if args.cmd == "remind":
        print(f"Sent {jobs.remind(cfg, st, now, args.dry_run)} reminder(s).")
    elif args.cmd == "monitor":
        print(jobs.monitor(cfg, st, now, args.dry_run))
    elif args.cmd == "digest":
        n = jobs.digest(cfg, st, now, args.dry_run)
        print("Digest already posted today; skipped." if n < 0 else f"Posted the officer digest with {n} saved note(s).")
    elif args.cmd == "upcoming":
        jobs.upcoming(cfg, st, now, args.days, args.post, args.dry_run)
    elif args.cmd == "remind-now":
        jobs.remind_now(cfg, st, args.content, now, args.dry_run)
    elif args.cmd == "skip":
        print("Skipping", jobs.skip(cfg, st, args.content, args.date, now))
    elif args.cmd == "approve":
        print("Added", ", ".join(jobs.approve(cfg, st, args.id, args.content)))
    elif args.cmd == "reject":
        jobs.reject(st, args.id)
        print("Rejected", args.id)

    if not args.dry_run:
        state_mod.save(st)
    return 0


if __name__ == "__main__":
    sys.exit(main())
