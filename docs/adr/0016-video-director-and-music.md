# ADR 0016: a Fable director for the videos, and legal background music

**Status:** accepted by Adam in chat on 2026-12-03 ("Yes, build it", to the order in section 8).
Built: step 1 of section 8 (music), in source and unit tests only. Nothing is installed or applied,
no track is on the shelf, and nobody has heard a mix. Every later step is still previewed first.
Adam asked for the design in chat on 2026-12-03 ("fable gets the final reviewer and the screenwriter
and director and producer role ... haiku just executes it"; "create a music workflow that would pick
the best music for it and pick it from a legal source"). Draft 1 was read by five reviewers (fit,
OpenClaw config, guard and lanes, render code, licences); three had a second reader check them.
Draft 2 was checked again by two readers against the source. This draft holds the fixes of both.

It adds to ADR 0013 (video studio and YouTube) and changes none of its limits: Jorah never deletes,
never replies to comments, never changes channel settings, and every visibility change is a card.

## 1. Who does what

| Job | Who | How |
|---|---|---|
| Producer: which videos, their order, the playlist; keeps the strategy | Fable 5.2, thinking high | reads the strategy copy and the channel's numbers; proposes strategy changes to Adam in chat |
| Screenwriter | Fable | writes the script, one sentence per line |
| Director: the video plan | Fable | writes `plan.md` and one small step file per job (section 3) |
| Picking the cut | Fable | reads the transcript, writes the phrase IDs as a step file |
| Final review before Adam watches | Fable | reads the check results, captions, cut list and still frames; says "ready for Adam" or lists fixes |
| Editing, rendering, ranking music, mixing, checking for mistakes | code (the media worker and `jorah-roughcut`) | fixed checks with counted results; a failed gate stops the take |
| Day-to-day: running each step, status, the pack, swapping music on Adam's word, reading results | Main (Haiku 5.5) | calls one tool per step and reports its result |
| Recording, listening, watching the final video, uploading, anything in Studio | Adam | as in ADR 0013 |

Two honest limits. Fable can't watch video or hear sound: its review covers text, numbers and still
images, and Adam's watch stays the last check. And the "reviewing for mistakes" Adam named as a
Haiku job is done by code that Haiku runs and reports, because a count from a program is worth more
than a small model's reading.

## 2. The plan is applied by code, not read by Haiku

Draft 1 had Main read `plan.md` and act on it. The guard review showed why not: the director reads
text other people wrote (traffic-source names and search terms, video titles, whatever Adam read
aloud in a take), and a plan read in a later chat would count as clean, so its prose could steer Main
with no card (`lib/policy.js` case "read"; `lib/state.js` `taintedChildOf`). It also breaks the lane
rule that the orchestrator sees shaped results only (`docs/plan/14-lanes.md`).

So:

- Everything the director writes goes under `youtube/<slug>/observed/` in Jorah's workspace:
  `plan.md`, `<slug>.txt` (the script), `pack.md`, and `steps/cut.json`, `steps/overlays.json`,
  `steps/thumbnail.json`, `steps/music.json`, `steps/pack.json`. Each step file has a schema.
- Main never opens them. It runs a step with one new tool, `video_apply({ slug, take, step })`, for
  `cut`, `overlays`, `thumbnail` and `music`. The plugin's code reads the step file, checks it
  against the schema and the take (phrase IDs exist, anchors exist, the mood is on the shelf), and
  writes it as a request under `/srv/jorah-media/requests/<take>/`. The worker checks it again. Main
  sees only: done, or refused with a fixed reason and counts.
- The pack goes the same way: `youtube_pack({ slug, take })` loads `steps/pack.json` in code, instead
  of taking the titles and description as Main's own arguments as it does today.
- Main sends `plan.md`, the script and `pack.md` to Adam with `MEDIA:`. That is a line in Main's
  reply, not a tool call: it sends workspace files (`docs/runbooks/jorah-on-pc.md` 1278) and Main
  never reads the content. It has not been tried on an observed path on the PC. If it fails, a build
  session fetches the files until it is fixed.
- The guard marks any chat that opens a path with an `observed` folder (`read`, `view_image`, `ls`,
  `edit`), built on the existing `isObservedPath` in `lib/lanes.js`, with a test. Nothing in Jorah's
  workspace uses observed paths yet, so this breaks nothing today, and it closes the later-chat gap
  for every observed file.
- The director's reply to Main is short: the files it wrote, counts, and questions for Adam.
  `DIRECTOR.md` says so; nothing enforces it. Main's chat is marked once the director reads outside
  text or an observed file (`index.js` 466-475), and then `youtube_pack` is a card, as it already is
  after any YouTube read. The safety argument doesn't rest on that mark. It rests on Main never
  opening the files and on the tools returning only fixed fields.

**What gets a card.** `cut` and `music` carry only IDs, a mood name from the shelf and numbers, so
they are classed as `video_select` is today: no card. `overlays` and `thumbnail` carry free text
that ends up on screen, written by a model that read outside text. They get no card either, and that
is a choice for Adam to accept: the render has no way out of the PC, every overlay is in the stills
the review reads, Adam watches the file before uploading by hand, and the schema refuses links,
handles and long text. The pack text is public, so `youtube_pack` stays a card, and the card shows
the three titles and the description.

This also covers the gap draft 1 left open: overlays and thumbnails had no tool, so the pack would
have refused (it needs exactly 3 thumbnails).

## 3. The plan

`plan.md` is for Adam and for the director's own later consults. Fixed headings:

1. **Promise:** one sentence, the one kind of viewer, the pillar, the playlist and position.
2. **Hook, 0:00 to 0:30:** the lines and what is on screen; the result or the stake comes first.
3. **Proof:** what from Adam's build is on screen; each claim with its source or "not tested".
4. **Adam captures:** the inserts and screens to record, each with its rule (what must not be in
   frame), and the four script lines Adam puts in Adam's own words.
5. **Must not show, must not claim:** always includes "no live config, addresses, paths or guard
   rules on screen or in the pack" (`docs/youtube-strategy.md`); Adam decides per video.
6. **Steps:** the step files this plan has, one line each.
7. **End screen and playlist; upload day.**
8. **Review list:** yes/no checks, each naming the file it is checked in.
9. **Log:** appended by the director at each consult. Unknown stays unknown.

The step files:

| Step | Holds | Checked by code |
|---|---|---|
| `cut` | rules before the take; after the transcript, the phrase IDs | IDs exist; every script line is kept or listed as cut |
| `overlays` | per script line that needs one, the overlay in `overlays.json` terms | anchors exist; none dropped by the cut; no links or handles |
| `thumbnail` | 3 thumbnail specs in `thumbnail.json` terms | exactly 3; at most 4 words each |
| `music` | the brief (section 5) | mood on the shelf; anchors exist |
| `pack` | 3 titles, description, chapter titles by anchor, tags | lengths and byte limits; chapter times are computed from `edit/edl.json`, never typed; every number in the text appears in Proof |

After each render the worker writes `evidence/plan-check.json` (those counts) and a contact sheet:
one still every 3 s over 0:00 to 0:30, one per overlay midpoint, one per chapter start. The
director's review reads them through a new read tool, `video_review({ take, slug })`, which returns
the gates, the plan check, the cut list and the captions, and copies the stills into
`youtube/<slug>/observed/review/` where `view_image` can open them.

Three Fable consults a video: plan and script before the recording, the cut after the transcript,
the review after the render. At 10 videos a month that is about 30 high consults; what that costs of
the Max limit is unknown until the first video measures it.

**The script reaches the teleprompter** as `<slug>.txt`: the HUD takes the project and take name
from the file's name (`Teleprompter.swift` 19-27). Main sends it with `MEDIA:` (section 2); Adam
saves it and opens it in the Teleprompter.

**The first video** is made outside this flow. `docs/youtube/video-01-hack-my-own-ai/` is already
written, and Adam's "Jorah beginning" test video (chat, 2026-12-03) comes before any of this is
installed. Whichever is recorded first keeps its files and gets no plan; only its music brief is
new, written by the build session.

## 4. Fable: two stages

**Stage A, no new agent.** Main says "Let me ask Fable" and calls
`sessions_spawn({ agentId: "deep", model: "anthropic/claude-fable-5-2", thinking: "high", task: "You are deep. For this job follow DIRECTOR.md. <brief>" })`.
This is `deep` as it runs today with another model: same workspace, same tools, same guard checks.
What it needs:

- **A check that it really was Fable.** OpenClaw skips a model id it doesn't accept and runs the
  child on the default model with only a warning (OpenClaw docs, `tools/subagents/tool-reference.md`
  207-208), and the rules files tell every `deep` child it is Opus 5.5. So the skill has Main read
  `resolvedModel` in the spawn result. If it is Fable 5.2, Main relays "Fable says". If not, Main
  says "Fable isn't available, this is Opus" and relays "Opus says". Jorah still never changes model
  silently, and the flow works on either model.
- `workspace/DIRECTOR.md`: the roles, the plan format, "write only under `youtube/<slug>/observed/`",
  the reply shape, and a first paragraph that overrides what a `deep` child is told elsewhere (the
  "you are Opus 5.5" line, DEEP.md's reply shape, "When to Ask Opus" in AGENTS.md). It is added to
  `redLineFiles` and `RED_LINE_DEFAULT` so a marked chat can't rewrite it, and to
  `scripts/pc/deploy_reviewed.py` `LIVE` and `services/jorah-watchdog/drift.py` so the nightly check
  knows it. The same for `workspace/youtube/strategy.md`, the copy of the strategy the director reads
  (`drift.py` needs a narrow pattern for the subfolder). Strategy changes are proposed in chat and
  land through a build session.
- The `youtube-video` skill gets Main's side: when to ask Fable, what a brief holds, the step order.
  Its lines 14 and 38 ("You have no tool to edit video...", "Adam makes the thumbnails...") are
  rewritten. `AGENTS.md` has 46 characters of room, so nothing goes there.
- Works only in the main conversation: an unsandboxed child can be started only from an unsandboxed
  session (`config/pc/max-lane.patch.json5` 20-22). Adam uses only that conversation.

**Open risks of stage A, for Adam to accept or to skip to stage B:**

1. The director is `deep`, so it keeps the web and every tool Main has, while it reads private
   channel numbers and outside text. That is what `deep` and Main already are today; stage A adds no
   new exposure, but it doesn't have the "no way out" that stage B gives.
2. "Write only under `observed/`" is a rule in `DIRECTOR.md`. The guard doesn't enforce it in stage A.
3. On the API lane the model override would run Fable on the key. The skill tells Main not to; the
   $80 cap of ADR 0009 bounds the cost.
4. The lane registry (shadow only, nothing blocked) puts `deep-consult` in the orchestrator lane,
   which may not open observed files. Stage A's reads will be logged there as "would refuse". That
   is expected and is recorded in the evidence.

**Stage B, a narrowed `director` agent,** after two videos show the split is worth keeping. A fifth
agent (main, background, deep and arm exist):

- `config/pc/director.patch.json5`: `workspace: "/home/jorah/workspace"`, `bootstrapMaxChars: 40000`
  (AGENTS.md is 35,979 characters; the default cuts at 20,000), model Fable 5.2,
  `thinkingDefault: "high"`, and an explicit `tools.allow`: `read`, `ls`, `write`, `edit`,
  `view_image`, the six read-only `youtube_*` tools, `video_status`, `video_transcript`,
  `video_review`, `session_status`. A deny list alone would leave it everything Main has (cron,
  GitHub pushes, coding jobs, memory, session history). The deny list stays as a second line and
  gains `group:web`, `browser`, `price_compare`, `group:sessions`.
- No web, because it holds private numbers and reads outside text, so it must have no way out
  (`14-lanes.md` 1). When a script needs a fact checked, Main asks `deep`, which writes the sources
  to `youtube/<slug>/observed/research.md` for the director to read as data.
- Main's `subagents.allowAgents` becomes `["background", "deep", "director"]` (arrays are replaced,
  so the patch repeats the old entries; `config/pc/dev/mirror.patch.json5` too).
- Guard: a new class beside consult and extension agents, with its own tool list and path rules
  (reads only `youtube/`, `DIRECTOR.md` and the skill; writes only `youtube/*/observed/`; never
  `MEMORY.md`, `USER.md` or `memory/`). `extensionAgents` would give it all of Main's permissions and
  `consultAgents` forbids writes. Also `AGENT_JOB` in `plugins/jorah-guard/lib/policy.js`, `RESERVED`
  in `lib/rooms.js`, and a `director` lane with its own job kind in `config/lanes.json` (outside
  text and private data, no way out, may read observed files), each with its test.
- Lane switch: `scripts/pc/brain-lane.sh api` sets Main's `allowAgents` back to
  `["background", "deep"]`, so OpenClaw refuses the spawn and Main says "Fable is only on the Max
  plan"; `max` adds `director`. The lane test asserts both.
- `scripts/pc/tests/test_bootstrap_budget.py` learns the director.
- Install: `openclaw agents add director --workspace /home/jorah/workspace --model anthropic/claude-fable-5-2 --non-interactive`,
  the patch, one Gateway restart, then a spawn that prints its tool list and tries one denied read.

**Unknown until tested:** whether OpenClaw 2026.11.6 and `claude-cli` accept the id
`claude-fable-5-2` at all (its docs name Fable 5 and 5.1); whether the HUD Model menu lists it;
whether `deep`'s own model list (`max-lane.patch.json5` names only Opus 5.5) turns the override into
the silent fallback; whether `thinking: "high"` is accepted on a cross-agent `claude-cli` child and
whether `view_image` works there; whether a `claude-cli` child honours `tools.allow` as the built-in
runtime does; whether a spawned child is given `USER.md` or `MEMORY.md` at start.

## 5. Music: where it comes from

Ranked by how safe a monetized video is from a Content ID claim. Pages read 2026-12-03.

| Source | Licence | Credit | Use |
|---|---|---|---|
| **YouTube Audio Library**, filter "Attribution not required" | Audio Library terms; YouTube says these tracks "won't be claimed by a rights holder" [verified: support.google.com/youtube/answer/3376882] | none | **the shelf** |
| **Incompetech** (Kevin MacLeod) | CC BY 4.0 [verified: incompetech.com, licence page] | three fixed lines plus "Edited: trimmed, faded and mixed under narration" (the licence requires saying a work was changed) | second shelf: picked only when nothing on the first passes. Its tracks are registered in Content ID and wrong third-party claims happen [verified: incompetech.com, Content ID page] |
| **Epidemic Sound** (paid) | subscription; videos published while subscribed stay cleared; the channel is safelisted | none | later, only if the shelves are too small. It has an MCP server in beta that needs a subscription. Adam buys and signs in. Price unknown |

Not used: AI-generated music (commercial rights only on paid plans, ownership unclear); any CC NC
or ND track (NC bans monetizing, ND bans syncing to video); Audio Library tracks that require
attribution (version 1 refuses them rather than risk a missed credit); Jamendo's free tier (personal
use); NCS (no changes beyond trimming); Pixabay (its licence disclaims third-party rights, gives no
Content ID assurance and bans bulk download); Uppbeat's free tier and Freesound (terms not read).

Neither shelf has an API, so **Adam fills the shelf by hand, once**: about 30 tracks, downloaded on
the Mac into `~/Music/Jorah shelf/<licence>/<mood>/Title - Artist.mp3`. `<licence>` is
`audio-library-no-attribution` or `incompetech-cc-by-4`. `<mood>` is the name Studio's Mood filter
shows for that track; the folder names become the shelf's mood list. The folder is Adam's statement
of where a file came from; no program can check it. A build session copies the folder to
`/srv/jorah-media/music/` on the PC.

**The licence record.** `jorah-roughcut music-scan` hashes the files and writes proposed records to
`/srv/jorah-media/state/music-scan.json` (schema `jorah-video/music-scan@1`; the worker can't write
`/opt/jorah`). The scan file is not a lock: a build session copies only its `tracks` list into
`config/video/music.lock` as `{"schema": "jorah-video/music-lock@1", "tracks": [...]}` (the scan's
`scanned_at` and `refused` keys stay out), commits on Adam's yes and deploys it with
`deploy_reviewed.py`. As built, a record holds: sha256, file, title, artist, licence, source, credit
text if one is required, mood and date added. The scan writes no terms link or approver; the lock
accepts them as optional `terms` and `approver` keys, which the build session adds by hand. The
scan skips dot files (macOS `._*`, `.DS_Store`), refuses a linked shelf root, and refuses a title
or artist with `<` or `>` (the upload pack refuses those too). The render reads the lock
(`--music-lock /opt/jorah/config/video/music.lock`), opens tracks only by hash from the shelf root,
follows no symlinks, and refuses a track with no record. Refills are the same steps.

## 6. Music: picking and mixing

"Best" means: fits the mood, stays out of the voice's way, provably legal. No YouTube data shows
music under speech raising retention, and lab studies of narrated lessons found extra sound hurt
recall [secondary]. So version 1 is sparse: **music under the intro and the outro only**, none under
the explanation, and "no music" is always a valid pick.

1. **Brief**: mood, energy 1 to 5, longest intro, where the outro starts. As built, the worker reads
   it from `requests/<take>/music.json` (section 8 step 5), not `steps/music.json`. Listing the
   shelf's moods and track counts in `video_status` is plugin work, deferred to step 6a.
2. **Measure** (once per track, cached by hash, with ffmpeg, numpy and faster-whisper, all on the PC
   today): duration, integrated loudness, loudness range, true peak, vocals (words transcribed from
   the track alone), and a rough busyness number (onsets per second and treble share), ranked
   within the shelf to give 1 to 5. That number is a stand-in for energy [inference]; how well it
   matches the ear is unknown.
3. **Reject:** no licence record; vocals; used in either of the last 2 videos. That avoid list is
   written into `edit/music-brief.json`, so it is part of the compile key, and it is frozen per take
   for as long as the brief stays the same: when the worker finds a well-formed brief file for this
   take whose fields other than `pick` and `avoid` match the new request, it keeps that file's
   `avoid`. A re-run for any other reason after newer videos were published therefore never swaps
   the track of a video Adam already watched. A changed brief (mood, energy, intro, outro, author)
   computes the list fresh; a changed pick alone keeps it.
4. **Rank** by mood match, then energy match. The top 5 go to `edit/music-candidates.json` with
   their numbers. The worker runs this after the cut and before the render, as a step of its `cut`
   stage, not a stage of its own: Studio, the HUD and the `jorah-video` plugin already list fixed
   stage names. Its messages start with "music: " ("music: ranking the shelf for a calm track",
   "music: 3 candidates, pick 1", "music: no track passed the checks; the render goes on without
   music"), and a brief that can't be used stops the take at `cut` with "the music brief can't be
   used: " and a fixed reason. The state record keeps its own `music` entry.
5. **Pick:** rank 1, automatically, with the reason logged. No language model can hear, so nobody
   claims how a track sounds; Adam hears it in the final watch. Adam's "other music" makes Main call
   `video_music({ take, pick: 2 })`; "no music" is `pick: "none"`. Both re-render. The pick is its
   own request file (`requests/<take>/music-pick.json`), so it never rewrites the director's brief.
6. **Cues** are built by code from the cut: intro from 0:00 to the second chapter or the brief's
   limit, whichever is shorter; outro from the brief's anchor to the end. In this first build the
   anchor is a chapter number, a phrase ID or "the last n seconds" (default: the last 15 s); a
   script-line anchor waits for the director flow. They go to `edit/music.json`
   (`jorah-video/music@1`) and into the EDL's `music` slot, which was empty before.
7. **Mix:** no mixed file is written. Loudness pass 1 on `base.mp4` runs as before and gives the
   voice's integrated loudness. One filter graph then lays the cues under the voice, and both a
   second measuring pass and loudness pass 2 use it, so the audio is encoded once, as before; the
   composite keeps copying the voice. A cue's gain puts the track 10 dB under the voice where it
   plays alone (before the first word, after the last); `sidechaincompress`, keyed on the voice,
   takes it about 10 dB further down while Adam talks, so it sits about 20 dB under. Fades of 1 to
   2 s in and 3 s out; `amix` with `normalize=0`. All numbers are starting points to tune after
   Adam's first listen, and the ones used are recorded in `evidence/music-mix.json`.
8. **Gates:** every cue's track has a licence record; loudness pass 2 reports a linear normalise
   (today nothing checks that, and a dynamic one would pump the music) and the mix's loudness range
   is recorded. The existing gates keep working on the final file: -14 ±1 LUFS, and `content_match`
   (the final file re-transcribed against the cut) now also proves the voice is still intelligible.
9. **Cache:** the brief, the pick and the lock join the worker's inputs, and the brief with its
   ranked candidates joins the compile key, so a music change re-renders and nothing else does. A
   take with no brief keeps exactly the inputs, keys and commands it had before.
10. **Pack:** the worker publishes `renders/<take>/music.json` (the records of the tracks used).
    `pack.py` adds the required credit text from that file itself and refuses if a CC BY credit or
    its "Edited" line is missing. When a second-shelf track was used, the pack's checklist gets the
    line "check Studio for a copyright claim within 5 days of uploading" (the pack can't know the
    upload day, so it names no date); no reminder is scheduled. The OTIO export
    gets the cues as a second audio track. Limit: the pack checks `music.json` only when
    `render.json` names it (its `music.sha256`); a folder with both deleted, or a `render.json`
    with no `music` key, builds a pack with no credit, since renders from before music look the
    same. The hash catches an accidental change, not a writer: what keeps the `jorah` user (the
    pack's) from editing these files is that `/srv/jorah-media/renders` is owned by `jorah-media`
    (755, files 0644). Open for Adam: require `render.json` after a cutoff date, or add a music
    field to the leak-gate record.
11. **Learn:** the EDL holds each cue's times, so the retention curve at those seconds can be read
    later. Only the channel's own curves can test music.

Later, each a new dependency with the 7-day wait: tempo and beat-aligned cuts, a bed under light
sections, more than one track.

**If a claim arrives anyway.** Jorah has no tool that sees claims and does nothing in Studio. Adam
sees it in Studio and decides; `renders/<take>/music.json` is the proof. A dispute filed within 5
days keeps the revenue from the claim's first day held for whoever wins; filed later, only from the
dispute's date, and only when both sides want to monetize
[verified: support.google.com/youtube/answer/7000961]. Studio's "Replace song" (with an Audio
Library track), "Trim out segment" and "Mute" are offered in the EEA; only the AI-made replacement
is limited there [verified: support.google.com/youtube/answer/2902117].

## 7. Where the code goes

- `services/jorah-roughcut`: `music-scan`, measure, rank, cues, mix, gates (`compile_edl.py` 354,
  `render.py`, `composite.py`, `gates.py`, `drive.py` compile key).
- `services/jorah-media/worker`: the rank stage, `roughcut_args`, `renders/<take>/music.json`; and
  for the director flow: `requests/<take>/overlays.json`, `thumbnail.json` and `music.json` read,
  checked and added to `inputs()` (today only `selection.json` is read from `requests/`; a request
  wins over the file in `edit/`, as the selection does), the plan check and the contact sheet.
- `plugins/jorah-video`: `video_apply`, `video_music`, `video_review`; moods in `video_status`; a
  `workspace` config key (as `jorah-projects` has) with the same no-symlink path rules, so the
  plugin may read `youtube/*/observed/steps/` and write `observed/review/`, and nothing else outside
  the media root. The manifest and the matrix's `video.about` text change to say so. Each new tool
  gets a class in `config/permission-matrix.json` (`video_apply` and `video_music` beside
  `video_select`, `video_review` beside `video_transcript`) and a lane in `config/lanes.json`.
- `plugins/jorah-youtube` and `services/jorah-youtube/pack.py`: `youtube_pack` by `slug` and `take`,
  pack text from the step file, chapter times from the EDL, credits, the claims line.
- `plugins/jorah-guard`: the observed mark; the two red lines; in stage B the director class.
- Rules and config: section 4.

## 8. Order, and what each step needs from Adam

| # | Step | Tier | Adam |
|---|---|---|---|
| 0 | Fable probe, in the main conversation: Model menu > `anthropic/claude-fable-5-2`, "hi", `/status`, back to Default. Then ask Jorah: "Ask deep, with model anthropic/claude-fable-5-2 and thinking high, to describe one picture from the workspace. Tell me the resolvedModel of the spawn result." | shows whether Fable runs on the Max login, as a child, with pictures | 2 minutes |
| 1 | Music in `jorah-roughcut`, the worker's rank stage and `pack.py` credits | source, tests | yes to the commit |
| 2 | Fill the shelf (section 5) and say "the shelf is ready" | | about 20 minutes, once |
| 3 | The media worker (#26) and `plugins/jorah-video` on the PC. This belongs to the video worker session | install | that session's yes |
| 4 | Copy the shelf, scan, commit `music.lock`, deploy step 1. On the PC the shelf folder `/srv/jorah-media/music` is owned by root and not writable by the `jorah` user, so a track can't be swapped between the licence check and the render. A lock that can't be read is a retried failure of the `cut` stage, with the reason shown | install | yes to the records and the install |
| 5 | The first video with music. No chat tool carries music yet, so the build session writes the brief as `requests/<take>/music.json` by hand, and "other music" or "no music" is a re-render by the build session | acceptance of the music | records, listens, watches |
| 6a | Director flow, code: the three plugin tools with their matrix and lane entries and the `workspace` key; `youtube_pack` by slug; the worker's overlay and thumbnail requests, plan check and contact sheet; the guard's observed mark and red lines | source, tests | yes to the commit |
| 6b | Director flow, rules: `DIRECTOR.md`, the strategy copy, the skill, the `deploy_reviewed.py` and `drift.py` entries | source, tests | yes to the commit |
| 6c | Install 6a and 6b: plugin config patch, one Gateway restart, the rules files copied live and recorded; then one `MEDIA:` send of an observed file and one Fable consult as checks | install, launch | yes to the install |
| 7 | Videos 2 and 3 planned by Fable (or Opus, if step 0 failed), run by Haiku | acceptance | reads the plan, records, watches |
| 8 | Stage B, if the split earned it | source to launch | yes per patch |

Steps 1 to 5 don't depend on Fable. Step 6 ships whether or not step 0 passed: the consult falls
back to Opus 5.5 and says so (section 4).

## 9. As built: steps 6a and 6b

The director's rules are in `workspace/DIRECTOR.md`. Its example step files are the shared
fixtures in `tests/fixtures/director/`, which the plugin, worker and pack tests also use. Where
this section differs from sections 1 to 8, this section is what was built.

- **Chapters.** render.json holds chapters only for a take that has a plan marker, meaning the
  director planned it.
- **Chapter titles** are checked when the cut step is applied. They are listed in pack.md, not
  on the card.
- **The number check** compares exact text. A number in a title, the description or a chapter
  title must appear in plan.md's `## 2. Proof` as the same string: `1,000` does not match
  `1000`.
- **A bad line anchor.** A line anchor outside the script is not refused when the step is
  applied. The render fails on it.
- **"Dropped by the cut"** in the plan check is always 0 as built.
- **Settle delay.** The worker waits until the script and overlays.json have gone 30 s without
  a write. Then the take renders again.
- **Thumbnails.** A thumbnail set takes three graphics runs.
- **Main's chat** is marked after every director run, because the director reads outside text.
  Main says so in a fixed sentence. /new clears it.
- **The youtube_pack card.** The Gateway refuses a plugin approval description over 512 code
  points. It does not cut it short, so the tool would be blocked with no card. The guard
  therefore keeps the card to 500 code points and builds it in this order:
  1. the pack step's first 12 hex characters
  2. the three titles, always whole, at most 60 characters each (longer titles are blocked)
  3. the tag count
  4. "description (N chars):" and as much of the description as fits
  5. when the description is cut, a fixed last line telling Adam to read description.txt
  A cut description is acceptable because Adam uploads by hand from the pack. The take is
  shown clipped to 40 characters. The slug is in the card's title.
- **youtube_pack takes only {slug, take}.** The tool has no path for a take without a director
  plan. Why: Main then never writes or passes pack text; every title and description comes from a
  checked step file and is shown on a card. The build contract's iron rule (a take without the
  director's files behaves exactly as before) therefore covers the worker and pack.py, not the
  youtube_pack tool: pack.py still accepts a v1 spec byte for byte as before,
  for a build session to run by hand. A plain take is packed by handing it to the director, which
  writes plan.md and the step files for it. A take with no plan marker can be adopted by any slug;
  only a marker naming another slug refuses. Pack titles are at most 60 characters on the v2 path;
  a v1 spec keeps its old limit.
- **Card-to-tool binding** is detect-and-log. The guard keeps the 12 hex characters the card
  showed for that call. If the pack is built from a different step, the guard logs
  "pack-mismatch". It does not undo the build.
- **Known limit: the director's folder.** Only DIRECTOR.md's text keeps the director inside its
  own slug's `observed/` folder. No tool policy for the deep agent enforces it in this build.
- **Known limit: the wide link rule** (pack text) also refuses a non-ASCII word followed straight
  by a period and 2 or more letters, as in prose with no space after a full stop.
- **Known limit: repeated cut_lines.** The worker's `plan_marker_ok` accepts a hand-written marker
  that lists a cut line twice; the video_apply tool refuses that.
- **Known limit: the card margin.** The 12 code points between PACK_CARD_MAX (500) and the
  Gateway's 512 are untested against a Gateway redaction that adds characters. It fails closed:
  no card, no pack.
- **Not built yet:** still and insert overlays (overlays are text only), and music anchored on
  script lines (music anchors are phrases or chapters).
