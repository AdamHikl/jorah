# Jorah on YouTube, phase A: reads and the upload pack

Issue #31, ADR 0013 point 7. **State: source and unit tests only.** `services/jorah-youtube` (the
Python CLI, 32 tests), `plugins/jorah-youtube` (5 tools, 11 tests), `packages/contracts/youtube`
(the result schema), and the guard's new tools in `config/permission-matrix.json`. Nothing is
installed, no Google Cloud project, client or token exists, and the live Gateway is unchanged. Every
step below needs Adam's yes. Studio edits (phase B, #32) and uploads (phase C, #33) are separate.

## What Jorah gets

| Tool | What it answers | Guard class |
|---|---|---|
| `youtube_channel` | Title, handle, created, subscribers (null if hidden), total views, video count | taintRead |
| `youtube_videos` (max 1-25) | Newest uploads: id, title, published, privacy, schedule, duration, public views, likes, comments | taintRead |
| `youtube_video_stats` (video: `latest` or an id; optional start/end) | Views, watch minutes, average view duration, average percentage viewed, subscribers gained, traffic sources | taintRead |
| `youtube_retention` (same) | Up to 100 retention points: share of the video, share still watching, compared with similar videos | taintRead |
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

## Install preview (not done; needs Adam's yes)

- A venv at `/opt/jorah-tools/youtube`, root-owned, read-only for jorah, with
  google-api-python-client, google-auth and google-auth-oauthlib pinned with hashes, each release at
  least 7 days old. `services/jorah-youtube` copied in with `deploy_reviewed.py`; the CLI at
  `/opt/jorah-tools/youtube/bin/jorah-youtube`.
- `/srv/jorah-media/outbox` created, owned by jorah, if #25's intake hasn't made it.
- Then, separately: the `jorah-youtube` plugin installed on the Gateway, its five tools on main's
  tool list, and a Gateway restart. The guard already knows the tools once this commit is live.
