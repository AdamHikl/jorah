# Contract: jorah-studio v1 (HUD Studio mode ↔ the PC)

Issue #30, ADR 0013 point 4. Server: `services/jorah-studiod`. Client: `clients/mac-hud`
(`HUDCore/Studio.swift` parses, `JorahHUD/Studio/StudioModel.swift` fetches).

```
Mac HUD ──tailnet, HTTPS──> Windows: tailscale serve :43241 ──> 127.0.0.1:43240 (jorah-studiod, in the distro)
```

- **Transport.** HTTPS through Tailscale Serve, tailnet only. Funnel stays off. The server binds
  127.0.0.1 and has no option to bind anything else. The HUD accepts `https://` addresses, and
  `http://` only for 127.0.0.1 or localhost (a local test), with no path, query or credentials.
- **Auth.** Every request, the proxy's range requests included, carries
  `Authorization: Bearer <token>`. The token is 32–128 of `A-Z a-z 0-9 - _`. It lives in
  `/etc/jorah-media/studiod.token` (0600) on the PC and in the Mac's Keychain (service
  `jorah-hud`, account `studio-token`). It is compared in constant time and never logged. It never
  goes in a URL.
- **No approvals.** Studio mode reads, and writes only Adam's hand edits to the cut and his proxy
  notes. Rendering, the leak gate, packing and uploading stay cards (ADR 0007).
- **Unknown is not empty.** A missing or unreadable file is reported as unknown with a reason. The
  HUD shows "unknown (reason)", never an empty list or a zero.
- Responses carry `Cache-Control: no-store`. Errors are `{"error": "<text>"}`: 400 bad path,
  401 no or wrong token, 404 no such thing, 409 a write that failed its checks, 411/413/415 for a
  body with no length, too large (256 KB) or not JSON.

## GET /v1/projects → `jorah-studio/projects@1`

```json
{"schema": "jorah-studio/projects@1", "free_bytes": 812000000000,
 "projects": [{"slug": "intro-video-1", "intake": "ready", "questions": [], "notes": [],
               "updated_at": "…", "cut": "needs_selection"},
              {"slug": "intro-video-2", "intake": "ask", "questions": ["c01.mov: …"],
               "cut_unknown": "no rough cut yet"}],
 "intake_unknown": "the intake daemon hasn't written status.json"}
```

- The slugs are the union of the intake's takes (`state/status.json`, `jorah-media/status@1`)
  and the folders under `projects/`. Slugs are lowercase letters, digits and `-`, up to 64.
- `intake` is the take's intake status (ready, working, waiting, ask, failed); `settling` when the
  take isn't in the status file; `unknown` when the status file is missing or unreadable, with
  `intake_unknown` saying why. `free_bytes` is a number or `"unknown"`.
- `cut` is `state.json`'s rough-cut status (running, needs_selection, done); otherwise
  `cut_unknown` says why.
- `worker` (since #26) is the media worker's record for the take from `state/worker.json`
  (`jorah-media/worker@1`), shaped: `stage` (intake, transcribe, cut, render, leak_gate, publish,
  review), `state` (waiting, working, ready, stopped, failed), `message`, `updated_at`,
  `review_ready`, and `cut`, `leak_gate`, `roughcut_gates` and `render` when they exist. A stage or
  state the endpoint doesn't know is `unknown`. `review_ready` is true only with state `ready`.
  The top-level `worker` holds the worker's `heartbeat_at`, `started_at` and `running` (true, false
  or `"unknown"`); `worker_unknown` says why the worker's state is unknown or stale (not installed,
  unreadable, or the process isn't running, so a take shown as working isn't moving).
- The HUD groups takes of one video by the slug without its trailing `-N`.

## GET /v1/projects/<slug> → `jorah-studio/project@1`

```json
{"schema": "jorah-studio/project@1", "slug": "intro-video-1",
 "clips": {"c01": "done", "c02": "waiting"}, "colors": {"c01": "hlg", "c02": "unknown"},
 "phrases": {…phrases.json…}, "selection": {…selection.json…} , "overrides": {…} ,
 "notes": {…notes.json…}, "gates": {…evidence/gates.json…}, "leak_gate": {…},
 "pack": {"name": "2026-11-30-intro-video", "titles": ["1. …", "2. …", "3. …"],
          "description": "…", "tags": "…", "thumbnails": ["thumbnail-1.jpg"], "video_sha256": "…"},
 "unknown": {"selection": "Jorah hasn't picked the cut yet"}}
```

| Key | From | Missing | Unreadable |
|---|---|---|---|
| `clips` | `spool/<take>/take.json`; clip ids `c01`.. over the sorted video files, as in #27; the take is `state.json`'s `take`, else the slug | absent, `unknown.clips` | absent, `unknown.clips` |
| `colors` | the same take.json: `files[rel].color.value` per clip (rec709, hlg, pq, …), as the intake read it from the file's tags | `"unknown"` for that clip | `"unknown"` for that clip |
| `phrases` | `projects/<slug>/edit/phrases.json` (`jorah-video/phrases@1`) | null, `unknown.phrases` | null, `unknown.phrases` |
| `selection` | `edit/selection.json` (`jorah-video/selection@1`) | null, `unknown.selection` | null, `unknown.selection` |
| `overrides` | `edit/overrides.json` (`jorah-video/overrides@1`) | null (no hand edits) | `{"unreadable": …}`; the HUD won't edit |
| `notes` | `edit/notes.json` (`jorah-video/notes@1`) | null (no notes) | `{"unreadable": …}`; the HUD won't overwrite |
| `gates` | `edit/../evidence/gates.json` (`jorah-video/gates@1`, #27) | null: unknown | `{"unreadable": …}`: unknown |
| `leak_gate` | `renders/<slug>/gates.json`: #29's flat `jorah-media/leak-gate@1` (the pack reads the same since #26; the old `{"leak": {…}}` is still parsed) | null: unknown | `{"unreadable": …}`: unknown |
| `worker` | `state/worker.json`, the take's shaped record as in the list above (#26) | absent, `unknown.worker` | absent, `unknown.worker`; also set when the worker isn't running |
| `pack` | the newest `outbox/<YYYY-MM-DD>-<name>/` where name is the slug or its video | null: unknown | `{"unreadable": …}`: unknown |

Studio assumes no colour space. The camera files may be Rec.2020 HDR (HLG or PQ) or SDR; the HUD
shows each clip's `colors` value next to it. Proxies are 1080p Rec.709 either way.

Phrase times are clip time, which is also proxy time, so the HUD seeks the proxy to a phrase's
`start`. With no selection, every phrase is shown as unknown, not as cut.

## GET /v1/projects/<slug>/proxy/<cNN>

The clip's 1080p proxy (`video/mp4`) from `take.json`'s `proxies[rel]` when its status is `done`.
The file must resolve inside `<root>/proxies`. Supports `Range: bytes=a-b`, `a-` and `-n` (206,
`Content-Range`), 416 outside the file. One range per request.

## GET /v1/projects/<slug>/pack/thumbnail-[1-3].(jpg|jpeg|png)

A thumbnail from the pack folder, `image/jpeg` or `image/png`.

## PUT /v1/projects/<slug>/overrides

Body `jorah-video/overrides@1` with `cut_phrases`, `keep_phrases` and optional `pad_ms`
(`{"p0001": [before_ms, after_ms]}`, 0..2000), nothing else. Every id must be in `phrases.json`,
no repeats, and no id in both lists. The server writes it atomically in phrase order. The rough
cut includes the file's SHA-256 in its compile input, so its next run recompiles with it.

The HUD writes only the difference from Jorah's selection: unticking a phrase Jorah kept adds it to
`cut_phrases`; ticking it back removes it. `pad_ms` from the file is sent back unchanged.

## PUT /v1/projects/<slug>/notes

Body `jorah-video/notes@1`: `{"notes": [{"id": "n1a2b3c4d", "clip": "c01", "t": 12.3, "text": "…"}]}`,
at most 500 notes. Ids are 1–24 of `a-z 0-9` and unique; `t` is seconds into the clip (0.1 s);
text is one line of 1–500 characters. The whole list replaces the file. The rough cut doesn't read
notes yet; they are for Adam and for Jorah's next pass.
