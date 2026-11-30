# Jorah on YouTube, phase A: reads and the upload pack

Issue #31, ADR 0013 point 7. **State: source and unit tests only.** `services/jorah-youtube` (the
Python CLI), `plugins/jorah-youtube` (7 tools with #34), `packages/contracts/youtube`
(the result schema), and the guard's new tools in `config/permission-matrix.json`. Nothing is
installed, no Google Cloud project, client or token exists, and the live Gateway is unchanged. The
install script has Adam's yes of 2026-11-29; the sign-in, the timer and the Gateway plugin are Adam's
steps. Studio edits (phase B, #32) and uploads (phase C, #33) are separate.

## What Jorah gets

| Tool | What it answers | Guard class |
|---|---|---|
| `youtube_channel` | Title, handle, created, subscribers (null if hidden), total views, video count | taintRead |
| `youtube_videos` (max 1-25) | Newest uploads: id, title, published, privacy, schedule, duration, public views, likes, comments | taintRead |
| `youtube_video_stats` (video: `latest` or an id; optional start/end) | Views, watch minutes, average view duration, average percentage viewed, subscribers gained, traffic sources | taintRead |
| `youtube_retention` (same) | Up to 100 retention points: share of the video, share still watching, compared with similar videos | taintRead |
| `youtube_report` (video id, milestone 48h/7d/28d) | The stored milestone report (#34), from the private store only | taintRead |
| `youtube_growth_notes` (month) | The stored monthly growth notes (#34), every claim tagged | taintRead |
| `youtube_pack` | Builds the upload pack in the outbox, only after the leak gate passed on that exact file | localWrite |

- **Unknown is null, never 0.** A number YouTube hid, didn't send or failed to give is null, and the
  answer lists it under `unknown`. Impressions and click-through rate are always null for now: the
  Analytics API doesn't give them per video, and the Reporting API's reach reports aren't proven on
  Adam's channel (`jorah-youtube reporting-check` only lists the report types; it creates no job).
  Analytics lag about two days.
- **Read-only.** The token holds exactly `youtube.readonly` and `yt-analytics.readonly`; the CLI
  refuses a token with any other scope. Nothing in phase A uploads, edits or deletes.
- **The token never reaches the Gateway.** The plugin runs the CLI with the token's path, a bare
  environment and only flags it checked; the CLI reads the file (mode 600, owned by jorah, not a
  symlink) per call. Errors pass as a status (`signed_out`, `not_set_up`, `quota`, `unavailable`,
  `refused`, `not_found`) with the plugin's own words, never Google's or Python's text.
- **The pack** goes to `/srv/jorah-media/outbox/<date>-<slug>/`, opened in Windows Explorer as
  `\\wsl.localhost\<distro>\srv\jorah-media\outbox`. It holds the video (copied, SHA-256 checked),
  `titles.txt` (3 choices), `description.txt` with chapters, `tags.txt`, `captions.srt`, three
  thumbnails, `disclosure-checklist.md` (altered or synthetic content, made for kids, paid promotion,
  upload Private first) and `pack.json`. The CLI checks YouTube's limits (chapters from 0:00, at least
  3, 10 s apart; titles up to 100 characters; tags up to 500; description up to 5000 bytes;
  thumbnails JPEG/PNG up to 2 MB; a valid SRT) and refuses emails, IPs, tailnet names and key-like
  text in the words. It builds in a `.partial` folder and renames it, so a refusal leaves nothing.
- **The leak gate contract** (for #29 and #27): the render folder holds `gates.json` with
  `{"leak": {"status": "pass", "hits": [], "sha256": "<SHA-256 of the final file>"}}`. Any other
  status, any hit, a missing file or a different hash refuses the pack.

## Adam's steps

### From the phone (Google Cloud console, console.cloud.google.com)

1. Project picker, **New project**, name it `jorah-youtube`, **Create**, then select it.
2. **APIs & Services > Library**: enable **YouTube Data API v3**, **YouTube Analytics API** and
   **YouTube Reporting API** (search each, **Enable**).
3. **APIs & Services > OAuth consent screen** (Google Auth Platform): **Get started**, app name
   `Jorah`, your support email, audience **External**, your contact email, agree, **Create**.
   Under **Audience**, **Publish app** to production. It stays unverified: Google shows an
   "unverified app" warning at sign-in, which you pass with **Advanced > Go to Jorah**. In testing
   mode the token would expire after 7 days.
4. **Data access**: add no scopes here; the sign-in asks only for the two read-only scopes.
5. **Clients > Create client**, type **Desktop app**, name `jorah-youtube-pc`, **Create**. Don't
   download the JSON on the phone.

Expected: the project shows three enabled APIs and one Desktop client.

### On the computer (waits for the install below)

1. Download the client JSON from **Clients > jorah-youtube-pc > Download JSON** to a folder outside
   every repo, then copy it to the PC as jorah, for example into `/home/jorah/client.json`, mode 600.
2. In a Terminal attached to no agent, as jorah on the PC:
   `/opt/jorah-tools/youtube/bin/jorah-youtube sign-in --client-secrets /home/jorah/client.json`.
   It prints a Google link; open it in the PC's browser, choose the channel's account, pass the
   unverified warning and allow the two read-only permissions. Expected: `Saved the read-only sign-in to
   /home/jorah/.config/jorah-youtube/token.json (mode 600).`
3. `rm /home/jorah/client.json`, and delete the downloaded copy on the computer.
4. Check: `/opt/jorah-tools/youtube/bin/jorah-youtube channel` prints `"status": "ok"` and the
   channel's title. `reporting-check` lists the report types.

To sign out: delete the token file, and remove Jorah at myaccount.google.com > Security > Third-party
connections.

## Install (Adam runs the script; yes of 2026-11-29)

The intake must be installed first (`scripts/pc/install-ingestd.sh`). From the repo on the Mac:

```bash
scripts/pc/deploy_reviewed.py deploy services/jorah-youtube deploy/jorah-youtube-snapshot.service deploy/jorah-youtube-snapshot.timer scripts/pc/install-video-tools.sh
```

Then on the PC, in a Terminal attached to no agent:

```bash
sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only youtube,timer --dry-run
```

```bash
sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only youtube,timer
```

What it does:

- A root-owned venv at `/opt/jorah-tools/youtube`, read-only for jorah, from
  `services/jorah-youtube/requirements.lock.txt` (25 wheels, every one pinned by hash and released at
  least 7 days before 2026-11-29: google-api-python-client 2.202.0, google-auth 2.63.1,
  google-auth-oauthlib 1.5.0), installed with `pip --require-hashes --no-deps --only-binary :all:`,
  then `pip check`. The CLI is `/opt/jorah-tools/youtube/bin/jorah-youtube`.
- `/srv/jorah-media/outbox`, owned by jorah, if it's absent.
- The snapshot units copied to `/etc/systemd/system` and checked, the timer **not** enabled.
- **Not** done: the `jorah-youtube` Gateway plugin, its seven tools on main's tool list and the
  Gateway restart. That's a separate step with its own yes. The guard already knows the tools.
  Done on 2026-11-30 (Adam's yes): see "Gateway plugin" below.

Expected in the summary: `youtube: /opt/jorah-tools/youtube and the CLI; outbox
/srv/jorah-media/outbox. Not done: the Gateway plugin and restart` and `timer: units installed, not
enabled (…)`. Then the sign-in above (phase A), and the timer below.

To undo: `sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only youtube,timer --undo`. It
keeps the outbox, the token and the store.

## Gateway plugin (live since 2026-11-30)

The plugin needs an entry in `/etc/jorah/install-allowlist.json` (`plugin`, `jorah-youtube`,
`local-path`). It is linked from `/opt/jorah/plugins/jorah-youtube`, listed in `plugins.allow`, and
its seven tools are on main's `tools.sandbox.tools.alsoAllow`. The guard's live matrix puts the six
reads under `taintRead` and `youtube_pack` under `localWrite`. The steps, checks and undo are in
`docs/evidence/31/gateway-plugin-2026-11-30.md`. After a plugin change, restart with
`systemctl start jorah-gateway-recycle.service`, which waits until Jorah is idle.

## Insights: snapshot, milestone reports, growth notes (#34)

Issue #34, ADR 0013 point 8. **State: source and unit tests only.** Nothing is installed or
scheduled; it needs phase A's install and sign-in first.

### Commands (all print one JSON line; exit 0 only on `ok`)

| Command | What it does |
|---|---|
| `jorah-youtube snapshot` | Reads every upload (up to 200) with its public counters, the lifetime Analytics totals per video in one query, and traffic sources for the newest 50, and stores them as one run |
| `jorah-youtube diff` | What changed between the last two runs, per video: views, likes, comments, watch time and the rest, new and gone videos, title and thumbnail changes |
| `jorah-youtube link --video ID --edl render/edit/edl.json` | Links jorah-roughcut's EDL to the uploaded video. Only segment ids, beats (60 characters, cleaned) and times are stored, never the model's reasons |
| `jorah-youtube report --video ID --milestone 48h\|7d\|28d [--stored]` | Builds (or with `--stored`, reads back) the report: views, watch time, average view, % viewed, subscribers; retention at 0:30, half and end; per EDL segment the share still watching at its start and end and the share lost; the 3 biggest drops; traffic sources with shares; title history and thumbnail; each number against the channel median at the same milestone |
| `jorah-youtube due` | Reports that are due (milestone passed), and partial reports to rebuild once their window plus 3 days has passed |
| `jorah-youtube growth --month YYYY-MM [--stored]` | Monthly growth notes from the stored reports |
| `jorah-youtube daily` | What the timer runs: snapshot, then due reports (only if the snapshot worked), then last month's notes if missing |

`--store PATH` (or `JORAH_YOUTUBE_STORE`) picks the store; the default is
`~/.local/share/jorah-youtube/analytics.sqlite`. The CLI refuses a store inside any git checkout, a
symlink, or a file other users can read (status `refused`, exit 3), and creates it 600 in a 700
folder.

The plugin's `youtube_report` (video id, milestone) and `youtube_growth_notes` (month) only read the
store (`--stored`): they never call YouTube, and a missing report is `not_found`. Both are
taintRead in the guard. Their answers carry `text`, Markdown for chat or the HUD's Studio mode.

### Unknown, never 0

- A failed pull is stored as a run with its status (`quota`, `signed_out`, `unavailable`...). A diff
  across it gives every change as null and says which day failed.
- If the Analytics query fails, the run keeps the public counters and each video's Analytics numbers
  are null with the failure as `analytics_status`. A video YouTube leaves out of the answer is
  `missing`: unknown, not zero.
- A report window that ended less than 3 days ago is `partial` (Analytics lags) and is rebuilt once
  by `daily`. Retention segments are unknown without a linked EDL, or when the EDL's length differs
  from the video's by more than 2 s (wrong EDL). The channel median is unknown until another video
  has a report at the same milestone. Impressions and click-through rate stay unknown (phase A).

### Growth notes

Every claim carries one tag: `[verified: channel data]` (a number computed from the stored
reports), `[verified: <YouTube Help link>]` (a paraphrase of a YouTube creator doc, each page read on
2026-11-29: answers 9314415, 7628154, 12340300 and 141805), or `[inference]` (Jorah's guess). The
notes end with exactly 3 things to try in the next video, most grounded first. With too little data
(fewer than 3 videos with both numbers) the correlation is listed as unknown instead of guessed.

### Timer (installed by the script, enabled only after the sign-in)

- Unit: `deploy/jorah-youtube-snapshot.service` (oneshot, `User=jorah`, home read-only except
  `~jorah/.local/share/jorah-youtube`, no capabilities) and `deploy/jorah-youtube-snapshot.timer`.
- Schedule: daily at 11:05 PC time, up to 5 min random delay, `Persistent=true`. Clear of the
  02:20/08:20/14:20/20:20 Gateway restarts, the 03:40 watch and the 04:30 backup.
- Runs: `jorah-youtube --token ~jorah/.config/jorah-youtube/token.json --store
  ~jorah/.local/share/jorah-youtube/analytics.sqlite daily`.
- Writes: only that SQLite file. No message, no upload, no Gateway change. Quota: about 1 channel
  read, 1 playlist page per 50 uploads, 1 videos.list per 50, and up to 51 Analytics queries plus 3
  per due report: far under the daily quota.
- Steps, after the install and the sign-in, on the PC in a Terminal attached to no agent:

  ```bash
  sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only timer --enable-youtube-timer
  ```

  It refuses without `~jorah/.config/jorah-youtube/token.json` (checked to exist, never read), runs
  one snapshot (`systemctl start jorah-youtube-snapshot.service`; on failure it shows the journal and
  leaves the timer off), then `enable --now` the timer. Expected: `timer: one snapshot ran, the daily
  timer is on`, and `systemctl list-timers jorah-youtube-snapshot.timer` shows the next run at 11:05.
- After the next upload: `jorah-youtube link --video <id> --edl <render>/edit/edl.json`, so its
  48 h report can name the segments that lost viewers.
