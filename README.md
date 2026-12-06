# Molly Bot

Guild deadline reminders for MapleStory Idle RPG, posted to Discord. It runs on GitHub Actions and
Discord webhooks, so there's no server to keep running and normal use costs nothing.

**What it does**

- On the **morning of the last day** of each guild content, it posts a reminder to the guild channel with
  an @Content ping: "Last day for Guild War! Please run and check #guides to maximize your score."
- **Twice a day** it reads new posts from the official forum (patch notes, notices, events) and picks up
  Guild War seasons, Guild Boss Battle rounds and Guild Training Ground rounds automatically.
- Anything it isn't sure about is held for an officer to approve or reject (see *Officer digest* below).
  It never guesses, and it doesn't treat a season's end date as a round deadline.
- Any time it mentions, such as in officer posts or Nexon's "(Server Time)" periods, is converted to
  **Pacific and Eastern time** (`show_times_in` in `config.yaml`).
- It warns officers (in the Sunday digest) when a published schedule is about to run out, for example the last of the 12
  announced Guild War seasons.

| Content | Where the dates come from |
| --- | --- |
| Guild War | Patch notes (Thu 12:00 PM → Mon 9:59 PM, 12 seasons at a time) |
| Guild Boss Battle (Evil Snake Brothers) | Patch notes (3 rounds, Fri 12:00 PM → Wed 9:59 PM) |
| Guild Training Ground | Patch notes (3 rounds, alternates with Boss Battle) |
| Guild Conquest | Weekly, Sunday (end time not yet confirmed) |
| Guild Bounties | Weekly, settles Sunday 00:00, so the last day is Saturday |

## Setup (about 10 minutes)

1. **Create a GitHub repo** from this folder and push it. Private is fine.
2. **Create a Discord webhook** in the guild's reminder channel: *Edit Channel → Integrations → Webhooks →
   New Webhook*. Name it "Molly Bot" and copy the URL.
3. **Add it as a repo secret** named `DISCORD_WEBHOOK_URL` (*Settings → Secrets and variables → Actions*).
   For the Sunday officer digest, also add `DISCORD_LEADERSHIP_WEBHOOK_URL` (a private officer channel).
4. **Edit `config.yaml`:**
   - `ping_role_id`: the role to @mention. Turn on Developer Mode in Discord, then right-click the role
     and choose *Copy Role ID*.
   - `server`: your guild's server (Skania, Aria, Aquila, Luna or Bera). Nexon's "Server Time" depends
     on it, and the bot won't run until it's set.
   - `guides_channel_id`: the guides channel to link in reminders (right-click the channel → *Copy Channel ID*).
     Linking the channel keeps working when guides are re-posted. A content's `guide` can point at one
     message instead, but that link breaks if the message is deleted.
   - Optional: messages, emoji, `reminder_time`.
5. Open the **Actions** tab and enable workflows if GitHub asks. Then run **Manage Molly Bot → check**
   to confirm everything is valid.

## Outside timer (makes reminders run on time)

GitHub's own scheduler often starts runs hours late or skips them on quiet repos. A free outside timer
at [cron-job.org](https://cron-job.org) asks GitHub to start the workflows at set times instead, and
GitHub runs those requests right away. GitHub's own schedule stays on as a backup. Reminders are
never sent twice, whichever run comes first.

**1. Create a GitHub key that can only start this repo's workflows**

1. GitHub → your picture → **Settings → Developer settings → Personal access tokens → Fine-grained tokens
   → Generate new token**.
2. Name: `molly-bot timer`. Expiration: the longest offered. Note the date: when it expires, the timer
   stops working, and reminders fall back to GitHub's own schedule.
3. **Repository access: Only select repositories → molly-bot.**
4. **Permissions → Repository permissions → Actions: Read and write.** Leave everything else as is.
5. Generate and copy the key. GitHub shows it only once. Treat it like a password and don't paste it
   anywhere except the timer site.

**2. Create the timers at cron-job.org** (free account). Make one job per row:

| Title | URL (POST) | Schedule (UTC) | Bera time |
| --- | --- | --- | --- |
| Molly reminders | `https://api.github.com/repos/sydneydoyle/molly-bot/actions/workflows/reminders.yml/dispatches` | Every day 14:07 | 6:07 AM |
| Molly reminders backup | same as above | Every day 17:07 | 9:07 AM |
| Molly digest | `https://api.github.com/repos/sydneydoyle/molly-bot/actions/workflows/digest.yml/dispatches` | Sundays 18:17 | 10:17 AM |

For each job:

- **Common** tab: paste the URL, choose **Custom** schedule, set the time zone to **UTC** and enter the time.
  Turn on failure notifications.
- **Advanced** tab:
  - Request method: **POST**
  - Headers (one per line):
    - `Authorization`: `Bearer <your key>`
    - `Accept`: `application/vnd.github+json`
    - `X-GitHub-Api-Version`: `2022-11-28`
    - `User-Agent`: `molly-bot-timer`
  - Request body: `{"ref":"main"}`
- Save, then use **Test run**. A working job answers **204**, and a new run appears in the repo's
  Actions tab marked *workflow_dispatch*. A 401 means the key is wrong or expired. A 403 or 404 means
  the key is missing *Actions: Read and write* or access to molly-bot.

The times are in UTC on purpose. Bera time doesn't change for daylight saving, so neither does UTC.
If you change `reminder_time`, move these times too.

## Officer controls

These run from the repo's **Actions → Manage Molly Bot → Run workflow**. They stand in for slash
commands until there's a real Discord app.

| Command | Argument | Does |
| --- | --- | --- |
| `upcoming` | | Posts the next 7 days of deadlines to the guild channel |
| `remind-now` | `guild_conquest` | Posts a reminder right away |
| `skip` | `guild_bounties` or `guild_bounties 2026-12-12` | Skips the next reminder (or the one on that date) |
| `approve` | `e9d93937` or `e9d93937 guild_war` | Accepts flagged dates (ids are listed by `check`) |
| `reject` | `e9d93937` | Dismisses a flagged item |
| `check` | | Validates `config.yaml` and lists the next 2 weeks |

To **change a date** or **add a one-off deadline**, add it under `extra_events` in `config.yaml`. An
entry for the same content and date replaces the detected one. Permanent skips go under `skip`.

## Boss Battle and Training Ground rotation

The two take turns in 3-round blocks, and Nexon announces each block in the patch notes the day before
it starts. The bot reads that and switches over automatically. It doesn't predict the next block, because
there have been breaks with neither running (Sep 24 – Nov 5, 2026). If no new rounds are announced within
2 days of the last one ending, the Sunday digest says so.

Nexon has changed its date format several times. Posts since August 2026 are read automatically. If a post
names a guild content near dates the bot can't read, for example an older or new layout, it's flagged in
the digest instead of being skipped.

## Officer digest (Sundays)

Officers get one message a week, Sunday morning server time, in the channel behind the
`DISCORD_LEADERSHIP_WEBHOOK_URL` secret. It lists:

- this week's deadlines
- anything waiting for review, with its id for **Manage Molly Bot → approve / reject**
- what the bot picked up from the forum during the week: schedule updates, items it wasn't sure about
  (with Nexon's times converted to PT and ET), and "schedule running out" warnings

The forum is still checked twice a day, so reminders stay up to date between digests. Only the officer
messages wait for Sunday. Uncertain items get no reminders until approved, so an item flagged on Monday
waits until an officer acts after Sunday's digest. To post a digest right away, run the **Weekly officer
digest** workflow by hand. If the secret is missing, the digest run fails and keeps the notes for the next
run.

## How it works

```
mollybot/
  parse.py     reads patch-note tables (3 date formats Nexon has used so far)
  forum.py     the forum's public JSON API (same one the website uses)
  schedule.py  merges weekly content, detected seasons and officer overrides
  jobs.py      remind / monitor / approve logic
  discord.py   webhook messages
data/state.json  what the bot has seen, detected and sent (committed back by the workflows)
```

Local use:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -m mollybot upcoming --days 14
.venv/bin/python -m mollybot --dry-run --now 2026-12-07T10:15:00+00:00 remind
.venv/bin/python -m pytest -q
```

## What's confirmed, and what isn't

Confirmed from Nexon's own posts:

- **Server time zones** (official FAQ): Skania UTC+9, Aria and Aquila UTC+8, Luna UTC+1, Bera UTC−8.
- **Resets** (official FAQ): daily at 00:00, weekly on Monday at 00:00, server time.
- **Guild War, Boss Battle, Training Ground** end at 9:59 PM server time, not at reset (patch notes).
- **Guild Bounties**: "Settlement takes place every Sunday at midnight" (Nov 5, 2026 patch notes).

Still to check in game:

- **Guild Conquest's last day.** Nexon hasn't published Conquest's schedule. Sunday comes from the guild's
  own experience.
- **Bounties "Sunday at midnight"** could mean the start of Sunday or the end of it. The config reads it
  as the end of Saturday, which matches the guild's experience. If the in-game timer says otherwise,
  change `ends_on` to `sunday`.

GitHub pauses scheduled workflows in a repo with no activity for 60 days. The bot's own state commits
normally keep the repo active.
