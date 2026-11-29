# Mutual Growth

A local-first, human-in-the-loop desk for running a TikTok **follow-for-follow**
(mutuals) workflow without headless browsers, password access, or automated
follows.

Mutual Growth keeps the bookkeeping: a deduplicated target queue, a daily action
dashboard, safety pacing, a follow-back audit, and niche performance metrics. You
open each profile in your own browser and decide whether to follow. The app never
touches TikTok on your behalf.

---

## Why this design

TikTok's terms and anti-automation systems make headless follows, scraping, and
credential-based bots risky for the account. This project deliberately stays on
the safe side of that line:

- **No login, cookies, or password storage.** The app never authenticates to TikTok.
- **No headless browser and no scraping.** Profiles open in your default browser.
- **No automatic follows or unfollows.** Every action is logged by a human click.
- **Local SQLite only.** Your data stays in `data/mutuals.db` on this machine.
- **Hard caps enforced in a transaction.** The app refuses to log a follow beyond
  the configured daily cap, rolling-hour cap, or cooldown.

The trade-off is that the app cannot observe TikTok. You must log a follow after
you perform it. The metrics are only as accurate as those logged actions.

---

## Features

### Target discovery and queue

- Paste handles (`@creator`), bare usernames, or TikTok profile URLs.
- Paste CSV text or upload a `.csv` / `.txt` file.
- CSV columns: `username`, `profile_url`, `niche_tag`, `priority` (common aliases
  such as `handle`, `url`, `tag`, and `score` are also accepted).
- Case-insensitive deduplication at parse time and again in SQLite.
- Accounts already stored or marked **do not follow** are filtered out.
- Per-target niche tags and priority `0–100`; the queue is ordered by priority
  then oldest entry.

### Daily execution dashboard

- A focused queue showing one card per target.
- **Open profile ↗** opens the profile in a new tab on the viewer's machine.
- Quick actions: **Followed**, **Skip**, **Already mutual**.
- A live pacing panel shows daily and rolling-hour usage, cooldown state, a
  countdown to the next safe slot, and advance warnings near a cap.
- Every action is revalidated in a short SQLite transaction, so stale pages or
  double-clicks cannot exceed the limits.

### Pending audit and niche metrics

- **Pending audit** lists accounts followed longer than the audit window
  (72 hours by default) that are still awaiting a follow-back.
- Card actions: **Open profile**, **Log recheck**, **Mark mutual**, and
  **Unfollow (non-mutual)**.
- Confirmed mutuals are protected from the unfollow action.
- Headline metrics: Total followed, Confirmed mutuals, Follow-back rate, and Best
  niche.
- Per-niche table with followed, mutuals, follow-back %, pending, and unfollowed
  counts.
- Recent follow/unfollow activity log.
- An expander shows pending accounts that are still inside the audit window.

### Management

- Edit pacing settings within enforced safe ranges.
- Manage a do-not-follow list; blocked accounts never re-enter the queue.
- Browse, search, filter, and edit account records.
- Requeue skipped accounts.
- Export every tracked field to CSV.
- Restore conservative defaults at any time.

---

## Project structure

```text
tiktok-mutuals/
├── app.py                          # Streamlit entry point and tab layout
├── follow_session.py               # Optional terminal companion for Daily queue
├── demo_auto_follow.py             # Offline scoring/auto-follow simulator
├── requirements.txt                # Runtime dependency
├── requirements-dev.txt            # Runtime + pytest
├── pytest.ini
├── sample_targets.csv              # Example import file
├── .gitignore
├── .streamlit/
│   └── config.toml                 # Theme and local server settings
├── data/
│   └── .gitkeep                    # mutuals.db is created here on first launch
├── tiktok_mutuals/
│   ├── __init__.py
│   ├── config.py                   # Constants, safe ranges, AppSettings
│   ├── db.py                       # Schema, connections, transactions, settings
│   ├── utils.py                    # UTC/local time helpers
│   ├── importer.py                 # Handle/URL/CSV parsing and normalization
│   ├── accounts.py                 # Queue, transitions, block list, requeue
│   ├── rate_limiter.py             # Daily/hour caps and cooldown logic
│   ├── metrics.py                  # Dashboard, audit, and niche aggregation
│   └── ui/
│       ├── __init__.py
│       ├── common.py               # CSS, metrics, pacing panel, shared actions
│       ├── queue.py                # Daily queue tab
│       ├── targets.py              # Add targets/import tab
│       ├── audit.py                # Pending audit and niche tables
│       └── manage.py               # Settings, block list, database browser
└── tests/
    ├── conftest.py
    ├── test_importer.py
    ├── test_accounts.py
    ├── test_rate_limiter.py
    ├── test_db.py
    ├── test_metrics.py
    ├── test_follow_session.py
    └── test_app_smoke.py
```

`data/mutuals.db` is intentionally ignored by Git. The database is created and
seeded automatically the first time the app starts.

---

## Requirements

- Python **3.10 or newer**
- macOS, Windows, or Linux with a default web browser
- No TikTok developer account or API key
- No network access is needed after dependencies are installed

Tested locally with Python 3.12 and Streamlit 1.67. The declared minimum is
Streamlit 1.41.

---

## Install and launch

From a terminal:

```bash
cd ~/Downloads/tiktok-mutuals

python3 -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

streamlit run app.py
```

Streamlit prints a local URL, normally:

```text
http://localhost:8501
```

Open that URL if the browser does not open automatically. On first launch the
app creates `data/mutuals.db`, applies the schema, and seeds the safe defaults.

### Windows PowerShell

```powershell
cd $HOME\Downloads\tiktok-mutuals

py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

streamlit run app.py
```

### Run on a different port

If port `8501` is already in use:

```bash
streamlit run app.py --server.port 8502
```

### Use a different database file

The environment variable `TIKTOK_MUTUALS_DB` overrides the database path. This is
useful for a separate test or backup copy:

```bash
TIKTOK_MUTUALS_DB="$HOME/Desktop/mutuals-backup.db" streamlit run app.py
```

The path is displayed in the sidebar and at the bottom of the Manage tab.

---

## Five-minute walkthrough

1. Start the app and open the **Add targets** tab.
2. Either paste a few handles or upload [`sample_targets.csv`](sample_targets.csv).
3. Set a default niche and priority, then press **Add to queue**.
4. Open **Daily queue**. Press **Open profile ↗** on the first card.
5. In TikTok, follow the account manually, then press **Followed** here.
6. Repeat until the pacing panel warns you to slow down or hard-blocks the next
   follow.
7. Return after the audit window (72 hours by default) and open **Pending audit**
   to mark mutuals or record non-mutual unfollows.

### What each action means

| Action | Database effect | Consumes a follow slot? |
| --- | --- | --- |
| **Open profile** | Nothing; opens a profile tab in your browser | No |
| **Followed** | Moves queued → pending, records follow date, writes a follow event | Yes |
| **Skip** | Moves queued → skipped | No |
| **Already mutual** | Moves the account to mutual; if it had no follow date, records today as the best-known date | No |
| **Log recheck** | Updates `last_checked`; stays pending | No |
| **Mark mutual** | Moves pending → mutual and records the confirmation | No |
| **Unfollow (non-mutual)** | Moves pending → unfollowed and writes an unfollow event; you still unfollow in TikTok | No |
| **Unblock / requeue** | Returns the account to an importable or queued state | No |

The follow slot is counted when you press **Followed**, because that is the moment
the app learns a follow occurred. Pressing **Followed** twice for the same account
is rejected by the state transition guard; the second click cannot consume a slot
or create a duplicate event.

### Terminal follow session (optional)

If you prefer the keyboard to clicking dashboard cards, `follow_session.py` runs
the same queue in Terminal:

```bash
cd /Users/austintaylor/Downloads/tiktok-mutuals
source .venv/bin/activate
python follow_session.py --import-csv livestream_targets.csv
```

For each queued account it prints the handle and priority, opens the TikTok
profile in your default browser, and waits for one of:

| Key | Meaning |
| --- | --- |
| `f` | You followed manually — log it and consume a follow slot |
| `s` | Skip this account |
| `m` | Already mutual |
| `o` | Reopen the profile |
| `q` | End the session |

The script uses the same SQLite database, settings, caps, cooldown, and state
transitions as the dashboard. It counts down the cooldown before showing the next
profile, so the next tab is not opened before a follow is safe. It does **not**
log in to TikTok, scrape a profile, or click Follow — the follow itself remains a
human action. Useful options:

```bash
# Stop after 5 successful follows
python follow_session.py --limit 5

# Import, then start
python follow_session.py --import-csv livestream_targets.csv --limit 5

# Print links instead of opening browser tabs
python follow_session.py --no-open

# Exit at a cooldown instead of waiting
python follow_session.py --no-wait

# Use a different database
python follow_session.py --db /path/to/mutuals.db
```

You can run it while the Streamlit app is open; both use SQLite's WAL mode and
short write transactions. Refresh the browser tab to see actions logged in
Terminal.

### Offline auto-follow demo

`demo_auto_follow.py` demonstrates automatic profile scoring and automatic
following without touching TikTok:

```bash
python demo_auto_follow.py
```

It creates `data/auto_follow_demo.db`, inserts six fictional profiles, reviews
their mock bios and stats, and auto-follows only the profiles above the fit
threshold:

```text
@demo.clip.circle · 18.4K followers · 15.2K following
Review: 100/100 · STRONG FIT
→ AUTO-FOLLOWED in the demo database (simulated)
```

The score uses transparent local heuristics: niche keywords, follower range,
following/follower ratio, recent post activity, F4F/mutual language, average
views, and penalties for brand/private accounts. The demo advances simulated
time by 31 seconds per follow, so it exercises the real 30-second cooldown and
caps immediately instead of waiting.

Useful options:

```bash
python demo_auto_follow.py --threshold 70
python demo_auto_follow.py --limit 2
python demo_auto_follow.py --target-niche "gaming clips"
python demo_auto_follow.py --keep
```

This is a sandbox, not a TikTok bot. It makes no network requests, opens no
browser, and explicitly refuses to run against the live `data/mutuals.db`. The
real app continues to require a manual follow.

---

## Safety pacing

Settings live in **Manage → Safe pacing settings**. Values outside the allowed
ranges are rejected; defaults deliberately sit below the top of each range.

| Setting | Default | Allowed |
| --- | --- | --- |
| Follows per local day | 40 | 30–50 |
| Follows per rolling hour | 10 | 1–10 |
| Minimum seconds between follows | 90 | 30–900 |
| Audit window | 72 hours | 24–168 hours |

How enforcement works:

- A follow event ledger is the source of truth, not a mutable counter.
- **Daily usage** counts follow events between local midnight and now. The reset
  time follows the machine's local timezone.
- **Hourly usage** uses a strict rolling 60-minute window, so the boundary event
  from exactly one hour ago has already expired.
- **Cooldown** starts from the most recent logged follow; the next follow is
  blocked until the configured number of seconds has elapsed.
- The app warns at 80% of the daily cap and when one hourly slot remains.
- Every **Followed** press re-reads the database inside a `BEGIN IMMEDIATE`
  transaction. Two rapid clicks cannot both consume the final slot.
- The same rules apply even if the browser tab is stale. Refresh the limiter
  status with the button in the pacing panel.

The caps are conservative local guardrails, not a guarantee. TikTok may apply
undocumented limits or flags. Staying well below any published or observed limit
is safer than treating these values as a target.

---

## Audit and metrics

The audit window defaults to 72 hours. An account is **due** when its recorded
follow date is at or before the cutoff and its state is still `pending`. The
window is configurable from 24 to 168 hours.

Metric definitions:

- **Total followed** — accounts with a non-null `date_followed`, including mutuals
  confirmed directly from the queue.
- **Confirmed mutuals** — accounts in the `mutual` workflow state.
- **Follow-back rate** — confirmed mutuals ÷ total followed.
- **Best niche** — niches with at least three follows are preferred, then ranked
  by a smoothed score of `(mutuals + 1) / (followed + 2)`. This prevents a single
  lucky follow from making a tiny niche look dominant. If no niche has three
  follows yet, the app falls back to any niche with at least one logged follow.
- **Pending due / too recent** — pending accounts outside or inside the audit
  window.
- **Awaiting audit** — the number of currently due accounts.

Because **Already mutual** can record a date on a never-followed queue item
without creating a follow event, such an account counts in **Total followed** but
does not consume a daily or hourly slot. This is intentional: no new follow
happened in the app.

---

## Database

Default path: `data/mutuals.db`.

The schema has three tables:

### `accounts`

Core fields required for the workflow: `username`, `profile_url`, `niche_tag`,
`date_followed`, `follow_back_status` (`pending`, `mutual`, `unfollowed`), and
`last_checked`. Additional operational fields support the queue and dashboard:
`interaction_notes`, `workflow_state`, `priority`, `source`, `is_blocked`,
`blocked_reason`, and timestamps.

`username` is `UNIQUE ... COLLATE NOCASE`, which gives case-insensitive
deduplication. CHECK constraints keep `workflow_state` and `follow_back_status`
consistent: queued/skipped rows cannot have a follow date; pending/mutual/
unfollowed rows must have the matching status and a follow date.

### `follow_events`

An append-only ledger of manual `follow` and `unfollow` actions with timestamps
and optional notes. Rate limiting and activity history read from this table.

### `settings`

Validated key/value pacing settings, seeded with defaults on first launch.

Connections use WAL mode, foreign keys, a busy timeout, and short per-operation
transactions. There is no ORM and no server process beyond Streamlit.

### Backup and restore

Stop the app, then use SQLite's backup command (recommended) or copy the database
file:

```bash
sqlite3 data/mutuals.db ".backup 'data/mutuals-backup.db'"
```

To restore, stop the app and replace `data/mutuals.db` with a backup while the app
is not running. Include any `-wal` / `-shm` files if you copy with the app running.
The **Manage → Export** CSV is a human-readable copy of every account field, but
it is not a full database restore because it does not include the follow-event
ledger or settings.

### Start over

Back up first, then remove the database files:

```bash
rm -f data/mutuals.db data/mutuals.db-wal data/mutuals.db-shm
```

The next launch recreates an empty database with default settings.

---

## Deploy on Streamlit Community Cloud

The app runs best locally because SQLite is a local file. A Community Cloud
deployment is useful for a demo or for reaching the dashboard from another device,
but read the storage warning below before entering real data.

### 1. Put the project on GitHub

The repository must contain `app.py` at the path you select, plus
`requirements.txt`. The database is intentionally ignored, so a fresh deployment
starts empty.

A **private** repository is recommended. Community Cloud inherits repository
privacy, so a private repo produces a private app visible only to workspace
developers and explicitly invited viewers. Community Cloud allows one private app
per account.

### 2. Create the app

1. Sign in at [share.streamlit.io](https://share.streamlit.io) with the GitHub
   account that owns the repository.
2. Choose **Create app** → **Yup, I have an app**.
3. Enter the repository, branch `main`, and main file path `app.py`.
4. Open **Advanced settings** and select **Python 3.12**.
5. Leave secrets empty; this app does not require any.
6. Deploy.

After the first build, open **App settings → Sharing** and confirm the app is
private. Invite only people you trust: there is no login inside the app, so anyone
who can view it can change the queue, settings, and account records.

### Cloud limitations

- **SQLite is ephemeral on Community Cloud.** The container filesystem can be
  reset on reboot, redeploy, or scale event. Follow events and account records
  will be lost. Export **Manage → Download accounts CSV** regularly, or keep the
  real workflow on your Mac. A persistent deployment needs a hosted database such
  as Postgres, not this SQLite file.
- **The server timezone is usually UTC.** Daily caps reset at the server's local
  midnight, which may differ from your timezone. Local runs use your Mac's
  timezone.
- **No authentication.** Repository privacy is the only access control.
- **Manual by design.** Profile buttons are ordinary links; the server never
  opens a browser and never touches TikTok.

---

## Tests

Install the development requirements and run the suite:

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest
```

The tests use temporary SQLite files and cover URL/handle/CSV parsing,
deduplication and do-not-follow filtering, state-transition guards, rollback on
rate-limit rejection, rolling-hour boundary handling, local-day caps, cooldowns,
settings validation, metric aggregation, niche ranking, and a Streamlit app boot
smoke test.

---

## Operational notes and limitations

- **Single user by design.** There is no authentication inside the app. Locally,
  do not expose the Streamlit port to a network. On Community Cloud, deploy from a
  private repository and share only with people you trust.
- **Profile links open in the viewer's browser.** The app emits a normal link; it
  does not launch a browser on the server.
- **You perform every follow and unfollow.** The app records what you report.
- **No scraping.** Discovery relies on handles and URLs you paste or upload, such
  as accounts from comment threads or a manual CSV.
- **Manual unfollow.** Marking an account **Unfollow (non-mutual)** records the
  decision and removes it from the audit; it does not interact with TikTok.
- **Mutuals are protected.** The app refuses to block or unfollow a confirmed
  mutual through the normal workflow. Handle that relationship manually if it
  genuinely changes.
- **Timestamps are UTC in SQLite** and presented in the machine's local timezone.
  Daily caps reset at local midnight. On Community Cloud that is normally UTC,
  not your home timezone.
- **Closing the browser tab does not close the Streamlit server.** Stop it with
  `Ctrl+C` in the terminal.
- **Pacing settings are guardrails**, not a compliance guarantee. TikTok's rules
  and enforcement can change independently of this app.

---

## Troubleshooting

**A profile link does nothing.**
The buttons are normal browser links. If your browser blocks the new tab, allow
pop-ups for the Streamlit domain, or right-click the button and open it manually.

**The deployed app lost its data.**
Community Cloud storage is ephemeral; this is expected with SQLite. Keep the real
database on your Mac and use **Manage → Download accounts CSV** before a redeploy.
For durable cloud storage, replace the SQLite layer with a hosted database.

**Port 8501 is already in use.**
Run `streamlit run app.py --server.port 8502` and open the URL Streamlit prints.

**`database is locked`.**
Close duplicate Streamlit instances using the same database and retry. The app
sets a 15-second busy timeout, but two writers can still contend on a network
filesystem. Keep the database on a local disk.

**The import says "No valid TikTok username found."**
TikTok usernames are 2–24 characters of letters, digits, periods, and underscores.
Check the CSV header or remove a trailing `/video/...` segment and paste the
profile URL instead.

**The CSV is rejected.**
Export it as UTF-8 (with or without a BOM). The app decodes uploaded files as
UTF-8 and does not guess legacy encodings.

**The metrics look empty.**
Metrics come from logged actions. Add targets, press **Followed** after following
manually, and audit those accounts after the window.

**A countdown expired but the buttons still say paused.**
Press **Refresh limiter status** or reload the page. The countdown is a visual
timer; the transaction guard is always authoritative.

---

## Development

```bash
source .venv/bin/activate
python -m pytest
python -m compileall -q app.py tiktok_mutuals tests
```

The domain layer (`tiktok_mutuals/*.py`) has no Streamlit imports. UI modules are
isolated under `tiktok_mutuals/ui/` and depend on the domain API, which keeps the
workflow testable without a browser.

---

## Responsible use

Use this for your own account, at a human pace, with content and creators you
actually want to engage with. Follow-for-follow is a growth tactic, but empty
mutuals can hurt engagement quality. The safest growth loop is the one this app
supports: find relevant creators, engage like a person, wait, and audit honestly.
