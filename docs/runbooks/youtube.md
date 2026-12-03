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
| `youtube_pack` (slug, take; nothing else) | Builds the upload pack in the outbox from the director's pack step, only after the leak gate passed on that exact file. A card every time | confirmAlways |

- **Unknown is null, never 0.** A number YouTube hid, didn't send or failed to give is null, and the
  answer lists it under `unknown`. The Analytics API has no thumbnail impressions, so
  `youtube_video_stats` always gives impressions and click-through rate as null. The milestone
  reports (`youtube_report`) get them from the Reporting API's daily reach report, once Adam has
  created the reach job (see "Thumbnail impressions and click-through rate" below); until then, and
  for any day not imported, they are null with the reason.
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
  upload Private first), `music.txt` when the render folder holds a `music.json` (each track's
  title, artist, licence, source and hash, with the CC BY credit in the description; built and
  unit-tested, not installed) and `pack.json`. The CLI checks YouTube's limits (chapters from 0:00, at least
  3, 10 s apart; titles up to 60 characters, 100 in a v1 spec; tags up to 500; description up to 5000 bytes;
  thumbnails JPEG/PNG up to 2 MB; a valid SRT) and refuses emails, IPs, tailnet names and key-like
  text in the words. It builds in a `.partial` folder and renames it, so a refusal leaves nothing.
- **The pack card.** `youtube_pack` takes only `slug` and `take`. The titles, description and tags
  come from the director's `youtube/<slug>/observed/steps/pack.json`, so Jorah never writes pack
  text. A take with no director plan can't be packed by the tool: Jorah hands it to the director,
  which writes plan.md and the step files for it. The card shows the pack step's first 12 hex
  characters, the three titles whole (at most 60 characters each, so all three fit under the
  Gateway's 512 code points), the tag count, the start of the description and a last line telling
  Adam to read `description.txt` for the rest. A v1 spec (the old titles, description and tags
  given directly, titles up to 100 characters) is still accepted by the CLI when a build session
  runs it by hand; no tool sends one.
- **The leak gate contract** (#29, fixed in #26): the render folder holds `gates.json`, the leak
  gate's own record as `jorah-leakgate render --out` writes it: `schema`
  `jorah-media/leak-gate@1`, `status` `pass`, `hits` `[]` and `render.sha256` equal to the final
  file's SHA-256, the same checks as `jorah-leakgate cleared`. Any other status, any hit, a missing
  file or a different hash refuses the pack. The media worker (#26) puts it there, readable by
  `jorah`; `services/jorah-leakgate/tests/test_pack_contract.py` runs both sides on one file.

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
its seven tools are on main's `tools.sandbox.tools.alsoAllow`. The guard's matrix puts the six
reads under `taintRead`. `youtube_pack` was under `localWrite`; since the director build (ADR 0016
step 6b, source only, not deployed yet) it is under `confirmAlways`, so Adam approves every pack on
a card. The steps, checks and undo are in
`docs/evidence/31/gateway-plugin-2026-11-30.md`. After a plugin change, restart with
`systemctl start jorah-gateway-recycle.service`, which waits until Jorah is idle.

## The media worker (#26)

**State: source and unit tests only (2026-12-01).** Nothing is installed on the PC yet.

The worker turns each take the intake finished in `/srv/jorah-media/spool/<take>/` into a render
Adam reviews in Studio, with no manual step. It runs as `jorah-media` (`deploy/jorah-media-worker.service`,
`services/jorah-media/worker`), one take at a time, and holds `state/worker.lock` so a second copy
refuses to start.

| Stage | What happens | Stops on |
|---|---|---|
| intake | waits for the intake to mark the take ready | the intake's question or failure (shown as waiting or failed) |
| transcribe | `jorah-roughcut prepare`: audio, silences, transcript, `edit/phrases.json`, `edit/takes_packed.md` | a failed run (retried 3 times, 10 minutes apart) |
| cut | Jorah's cut from `requests/<take>/selection.json` if there is one, else the cut already in `edit/selection.json`, else the default cut: every phrase in order, only the last take of each retake, filler-only phrases dropped | an ID that isn't in the transcript, a segment that isn't consecutive |
| cut, music step (ADR 0016; built and unit-tested, not installed) | Only when `requests/<take>/music.json` exists. Shown under the stage `cut`, with messages that start with `music: `. The worker checks the brief and the optional `music-pick.json`, writes `edit/music-brief.json` with the avoid list (the tracks of the last 2 published videos, frozen for this take while the brief stays the same; a new pick keeps it), and `jorah-roughcut music-rank` ranks the shelf into `edit/music-candidates.json`. No track that passes, `"pick": "none"` or a pick past the candidates: the render goes on without music. Without a brief, the take runs exactly as before (the worker passes `--music-lock` to roughcut only with a brief). Known limit: `video_status` gives Jorah only the stage, so a stopped music brief looks to her like a stopped cut; Studio and the HUD show Adam the full reason | a brief or pick that can't be used ("the music brief can't be used: …"), never a fallback; a failed rank run is a retried failure |
| render | `jorah-roughcut run`: the 4K render, captions and roughcut's own checks | any check that didn't pass |
| leak_gate | `jorah-leakgate render` on the final file and its transcript | fail or unknown (an empty denylist is unknown) |
| publish | `renders/<take>/`: `master.mp4`, `master.srt`, `gates.json` (the leak-gate record, which `jorah-leakgate cleared` and the pack both accept), `roughcut-gates.json`, `render.json`, `music.json` when the render has music cues (the tracks used and their licence records, for the pack's credit; built, not installed), and `thumbnail-1..3.jpg` with `thumbnails-gates.json` when `projects/<take>/edit/thumbnail.json` exists (`{"schema": "jorah-video/thumbnail@1", "text": "…", "at": 12.5}`, optional `highlight`, `kicker`, `focus`): #28's `jorah-graphics thumbnails --frame master.mp4 --check-video` makes them and `jorah-leakgate render` must pass their 6 s check clip. No spec or no graphics part: recorded as `missing`; a check clip the gate doesn't pass: `blocked`, nothing copied. Either way the cut still reaches review | `jorah-leakgate cleared` saying no; the file changing after the gate |
| review | ready for Adam in Studio | |

A stop or failure is never shown as ready: Studio and the HUD show the stage and the worker's own
message, and "render: ready for review" only when every stage passed. If the worker isn't running,
Studio says so and a take shown as working is marked as not moving. A new cut from Jorah, a changed
denylist or gate config, a hand edit in Studio (`overrides.json`) or a new `overlays.json` re-runs
the take. A stopped take is retried only when one of those inputs changes.

Jorah's tools (plugin `jorah-video`, guard classes in `config/permission-matrix.json` `video`):

| Tool | What it does | Guard |
|---|---|---|
| `video_status` | Each take's stage, state, cut length, leak-gate result and whether it's ready for review. No messages or file names | read |
| `video_transcript` | One take's `edit/takes_packed.md`, capped at 60,000 characters | taintRead |
| `video_select` | Jorah's cut as phrase IDs, written to `requests/<take>/selection.json`; the worker checks and renders it | read (Adam's call, 2026-12-01) |

### Install (Adam runs it; needs its own yes)

Needs the roughcut and leakgate parts installed and the reviewed commit in `/opt/jorah`
(`scripts/pc/deploy_reviewed.py`). In a Terminal attached to no agent, inside the PC:

1. Preview, which writes nothing:
   `wsl -d jorah -u root -- bash /opt/jorah/scripts/pc/install-video-tools.sh --dry-run --only worker`
   Expected: `checks: ok …`, `would: install -d -o jorah-media … /srv/jorah-media/renders`,
   `would: install -d -o jorah … /srv/jorah-media/requests`, `systemd-analyze verify jorah-media-worker.service: ok`
   and `worker: dry run` in the summary.
2. Install: the same line without `--dry-run`. Expected: `heartbeat in /srv/jorah-media/state/worker.json: ok`
   and `worker: running as jorah-media; …` in the summary. With no heartbeat in 60 s it stops and
   disables the service itself.
3. The GPU check: `sudo -u jorah-media /usr/bin/python3 -I /opt/jorah/services/jorah-media/worker/bin/jorah-media-worker probe`.
   It prints NVENC and CUDA as ok, failed or unknown. The roughcut venv is CPU-only, so CUDA shows failed
   until that changes; the render still works, more slowly.
4. Status at any time: `sudo -u jorah-media /usr/bin/python3 -I /opt/jorah/services/jorah-media/worker/bin/jorah-media-worker status`.

Undo: `wsl -d jorah -u root -- bash /opt/jorah/scripts/pc/install-video-tools.sh --only worker --undo`
(add `--dry-run` first to see it). It stops and removes the unit. It keeps `renders/`, `requests/`
and `state/worker.json`.

### The Gateway plugin (a separate yes, after the install)

Like `jorah-youtube` (`docs/evidence/31/gateway-plugin-2026-11-30.md`): an entry in
`/etc/jorah/install-allowlist.json` (`plugin`, `jorah-video`, `local-path`), the link from
`/opt/jorah/plugins/jorah-video`, `jorah-video` in `plugins.allow`, the three tools added to main's
`tools.sandbox.tools.alsoAllow` (the whole list: read it live first and check it with
`scripts/pc/allowlist-check.py`), the live guard matrix updated from this commit, and a recycle with
`systemctl start jorah-gateway-recycle.service`. The arm room already denies the three tools
(`config/pc/rooms-arm.patch.json5`).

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
| `jorah-youtube daily` | What the timer runs: snapshot, the reach import, then due reports (only if the snapshot worked), then last month's notes if missing |
| `jorah-youtube reach-job status` | Lists the reach job on YouTube, the days imported and the last import. A read |
| `jorah-youtube reach-job create\|delete [--confirm]` | Creates or deletes the Reporting API job. Without `--confirm` it only says what it would do. Adam runs these; see below |
| `jorah-youtube ctr-unit [--set percent\|ratio]` | How the reach report's CTR column is read; `--set` after checking one video against YouTube Studio. Writes only to the store |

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
  has a report at the same milestone. Impressions and click-through rate: see the next section.

### Thumbnail impressions and click-through rate (Reporting API reach report)

Read on 2026-12-01 from developers.google.com/youtube/reporting: the daily report
`channel_reach_basic_a1` (added 2026-01-15) has per video and Pacific-time day
`video_thumbnail_impressions` and `video_thumbnail_impressions_ctr`. It needs a **job**, a standing
resource on Adam's channel, so nothing in Jorah creates one: Adam does, once. The read-only scope
already granted (`yt-analytics.readonly`) covers the job and the downloads; no new sign-in.

- **What `snapshot` and `daily` do:** list the job's reports and download the new ones (the newest
  issue of each day; a reissued day replaces the old one) into the store. They never create or delete
  a job. A failed listing or download never fails the snapshot: the answer's `reach.status` says what
  happened, and the day is retried next run. `diff` shows the reach days the last snapshot imported,
  per video.
- **In a report:** impressions over the milestone window and the click-through rate (clicks ÷
  impressions over the window), each against the channel median at the same milestone, in
  `metrics`, `baseline` and the text line `Thumbnail impressions … click-through rate …% (median …%)`.
- **Unknown, never 0:** a window with a day not imported is unknown, with `reach.status`:
  `no_job` (no job yet), `before_job` (a day before the job's history, which starts 30 days before
  its creation), `pending` (YouTube posts a day about 2 days later; the report is partial and rebuilt),
  `missing` (a day that should be there wasn't imported). A day that was imported but has no row
  for a video counts as no impressions (Adam, 2026-12-01). A report built before its reach days
  arrived is rebuilt once by `daily` when they are all in.
- **CTR unit:** Google's docs call the column a percentage and also clicks divided by impressions.
  A value above 1 proves a percentage; otherwise it's read as a ratio and the report says it's not
  checked yet. Check it once (step 4 below). If the setting and the data disagree, CTR is unknown.

Steps for Adam, on the PC in a Terminal attached to no agent, as jorah, after the deploy of this
version (`/opt/jorah-tools/youtube/bin/jorah-youtube`, shortened to `jorah-youtube` here):

1. Preview: `jorah-youtube reach-job create`. Expected: `"status": "ok", "dry_run": true`, `would:
   create a Reporting API job for channel_reach_basic_a1 named jorah-reach-basic`, and `jobs: []`.
   Nothing changes on YouTube.
2. Create: `jorah-youtube reach-job create --confirm`. Expected: `"status": "ok"`, `created` with
   the job id and name `jorah-reach-basic`. A second run is `refused` (a job exists).
3. After 2-3 days: `jorah-youtube reach-job status`. Expected: the job, `days` about 30 or more,
   `coverage_from` 30 days before the creation day, and `last_import` with `"status": "ok"` from the
   11:05 timer. Then `jorah-youtube report --video <id> --milestone 7d` for a video published in
   that range shows a `Thumbnail impressions` line instead of unknown.
4. Check the CTR unit: in YouTube Studio > Analytics > Advanced mode, pick that video, the metrics
   Impressions and Impressions click-through rate, and the report's window dates. If Studio's
   impressions match the report's and its CTR equals the report's, run `jorah-youtube ctr-unit
   --set ratio`; if the report shows the CTR 100 times too small, `--set percent`. Expected:
   `"source": "set"`. (Studio may differ a little where it counts views or days differently.)

**Undo:** `jorah-youtube reach-job delete` (preview, `dry_run: true`), then `jorah-youtube
reach-job delete --confirm`. Expected: `"deleted": [<job id>]`. It removes only a job named
`jorah-reach-basic`; the days already in the store stay. Reports built after that are `missing` or
`no_job` for days it didn't import. To drop the stored reach days as well, delete the store file
(it holds every snapshot too). Google deletes the job's reports itself after 60 days.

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
  per due report: far under the daily quota. Once the reach job exists: one jobs list, one reports
  list and the new report downloads (about one a day; up to 70 on the first run) on the Reporting
  API.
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
