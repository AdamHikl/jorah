# Dreaming on, safe with voice, promotion that can work (2026-12-08)

Adam's decision (2026-12-08): "for the dreaming, turn it on and fix it for voice". Not
`dreaming-safe` (Dreaming off). OpenClaw 2026.11.6 (06afb10) on the PC, profile `jorah`.

Tier reached: **source + tests + read-only live diagnosis.** Nothing was deployed, applied or
restarted. Private content removed: only counts, file names, config keys and OpenClaw source
locations below; no transcript, memory or snippet text was printed or kept.

## 1. What actually carries spoken text toward MEMORY.md

Read-only on the PC (SQLite opened `mode=ro`, OpenClaw's own `dist/` and docs):

| Finding | Evidence |
|---|---|
| Spoken turns are recorded as the **owner's** (`__openclaw.senderIsOwner: true`), so Dreaming's origin gate admits them (owner and agent pass; untrusted and system don't) | `agent:main:main`: 17 spoken user turns, all owner; HUD chats 6; Chat Completions with the shared token always gets owner scopes (`gateway/openai-http-api.md`), `classifySessionMessageOrigin` in `session-provenance-*.mjs` |
| Dreaming ingests them: 13 spoken candidates in the short-term store (all owner, interactive), plus Jorah's replies to them (agent class) | `plugin_state_entries` `memory-core/short-term-recall`: 512 candidates, 502 from `memory/.dreams/session-corpus/`, 10 from daily notes |
| The voice warm-up and latency-probe sessions are ordinary interactive sessions: 298 of 872 corpus lines (34%) are theirs | corpus lines per session: main 443, voice-warmup 195, voice-probe 103, HUD chats 102, build tests 29 |
| **No 2026.11.6 key can keep voice out of ingestion.** `memoryPolicy.excludeSessions` matches recorded session metadata only, and HTTP (Chat Completions) sessions record **no channel** and no or `direct` chat type. This holds on `agent:main:main` and on a session key of voice's own, so "give voice its own key, then `excludeSessions.channels`" (L4's plan) would not work. `x-openclaw-message-channel` isn't recorded as the session's channel | `session_windows`: `channel` null for voice-warmup, voice-probe and all HUD chats; `telegram` only on windows Telegram opened; `sessionExclusionReasons` in `session-ingestion-*.mjs` |
| **But no transcript candidate can be promoted.** The deep gate needs `userQueryHashes >= minUniqueQueries` (default 3). Those are added only by a real `memory_search` (`signalType "recall"`), and only for results with `source: "memory"` on a short-term path. The session corpus (`.txt` under `memory/.dreams/`) is not in the memory index, and `sessions`-source results are skipped. So every spoken (and every outside-text) transcript line stays at 0 queries | `rankShortTermPromotionCandidates` and `recordShortTermRecalls` (`short-term-promotion-*.mjs`, `short-term-promotion-record-*.mjs`); `memory_index_sources`: MEMORY.md, USER.md, 2 daily notes, dreaming reports, 65 session transcripts (as `sessions`), no corpus file; live: 0 of 512 candidates have a query hash |
| What Dreaming **can** promote is any `memory/**/YYYY-MM-DD[-slug].md` outside `memory/dreaming/` (`SHORT_TERM_PATH_RE`) | `short-term-promotion-*.mjs` line 442 |
| **The inbox day file `memory/inbox/YYYY-MM-DD.md` is such a file.** `AGENTS.md` sends voice, HUD drive mode, inferences and post-outside-text flushes there. Written in a spoken turn (owner, untainted) its provenance is `agent`, so its lines pass the origin gate, and once searched 3 times they would be promoted into `MEMORY.md` without the guard's adam-said check | file provenance `core:memory-artifact-provenance`: daily files written in clean main turns are `agent`; the guard's own comment (policy.js R6) already noted "Dreaming may promote it later". No inbox day file exists live today |
| Same for the bundled `session-memory` hook (`memory/YYYY-MM-DD-HHMM.md` transcript excerpts, unguarded). It is **not loaded** today: no `hooks.internal` config, so the Gateway skips directory hooks | `hooks list` shows it "ready"; `config get hooks` unset; no such files in `memory/` |

**Root cause of the voice risk:** not the session key. Spoken turns sit in `agent:main:main` as
owner text, and 2026.11.6 can't filter them per turn or per session. The way they could reach
`MEMORY.md` is through a Markdown file whose name Dreaming treats as a source: the inbox day file
(voice inferences, flushes) and any other `memory/**/YYYY-MM-DD*.md`, none of which the guard's
adam-said rule protects once Dreaming copies them.

Also found (for goal 2): 9 of the 10 daily-note candidates are `untrusted` (written in a tainted
turn), so they can never be promoted either. Today the only promotable candidate is one daily-note
line with 0 searches.

## 2. The fix

### 2a. Voice keeps `agent:main:main` (no change to jorah-voice)

A key of its own was rejected:

- it would **not** let config exclude voice (HTTP sessions record no channel; see above);
- spoken turns would lose main's context and the HUD's "speak in the open chat" (dashboard keys),
  and approval cards, rooms and the voice-confirm flow all key on the session;
- it isn't needed: transcript lines, spoken or not, can't collect the searches the deep gate needs.

Trade-off accepted: spoken turns stay in the Dreaming corpus (light/REM phases read them and the
Dream Diary, `DREAMS.md`, may paraphrase them). They are not promotable while `minUniqueQueries >= 1`
and the corpus isn't indexed as memory; both are now checked in `just check` and on the PC.

### 2b. The inbox stops being a Dreaming source (guard, one separate place)

`plugins/jorah-guard/lib/memory.js` (`dreamingSource`, `inboxFile`, `isInboxDay`) and the memory
rules block of `lib/policy.js` (`memoryDecision`). No taint or state code changed.

- The inbox day file is now `memory/inbox/inbox-YYYY-MM-DD.md` (not a Dreaming source: the name
  doesn't start with the date). Every guard message that sends a line to the inbox names it; the
  memory flush after outside text goes there.
- New lines in any other file whose name Dreaming promotes from (the old inbox name,
  `memory/notes/2026-12-08-x.md`, ...) are **refused**, except the daily note `memory/YYYY-MM-DD.md`,
  which keeps taking only Adam's words (plus the clean-chat flush). Moving a file to such a name is
  refused. Removing lines from an old file stays allowed.
- `workspace/AGENTS.md`, `skills/memory-tidy`, `templates/MEMORY.md` and
  `config/permission-matrix.json` (`memoryRulesAbout`) name the new inbox file.
- Tests: guard suite 668/668 (4 new tests; existing ones moved to the new name).

### 2c. Promotion that can work

The cause stays L4's: no searches, few hits. Now that only guard-checked daily notes can be
promoted, the fixes are:

1. **Rule (live with the guard):** `AGENTS.md` Recall line now reads "for his past or plans, and
   before saying you don't know: `memory_search` 2-4 key nouns, then synonyms" (it was only "before
   saying you don't know"). Within the 36,000-char bootstrap margin (exactly 36,000).
2. **Gates:** `config/pc/dreaming-voice-safe.patch.json5`: `dreaming.enabled: true`,
   `phases.deep` `minScore 0.65` (from 0.75), `minRecallCount 3` (recalls plus Dreaming's daily
   sightings), `minUniqueQueries 2` (from 3, never 0). With the 2026.11.6 weights a daily-note line
   with 3 hits from 3 queries over a few days scores about 0.7, under the old 0.75. Supersedes
   `dreaming-thresholds.patch.json5`; `dreaming-safe.patch.json5` is marked not taken.
3. **Local embeddings (separate step, not a blocker):** `memory-embeddings-local.patch.json5` as
   prepared by L4 (`adam-steps.md` step 4). `@openclaw/llama-cpp-provider@2026.11.6` was published
   2026-11-19T14:29Z (npm registry), 19 days ago: the 7-day rule holds. It needs a plugin install and
   run C on `jorah-dev` first, so it stays its own previewed step.

## 3. Deploy steps (coordinator; each needs its usual yes)

From a Mac checkout on the pushed `main`. PC shell = `ssh -i ~/.ssh/jorah-pc-setup -o
IdentitiesOnly=yes adamh@100.115.240.14`, then `wsl -d jorah -u jorah` (or `-u root`).

**Step 0, before (read-only, PC as jorah):**
`python3 -I /opt/jorah/scripts/pc/dreaming_voice_check.py` after step 1 deploys it. Expected today:
`verdict: ok`, 512 candidates, `with user queries: 0`, `spoken with user queries: 0`,
`promotable files besides the daily note: []`. Also `openclaw --profile jorah config get hooks`
says unset (the session-memory hook stays unloaded).

**Step 1, guard + rules + check script (no config change):**

```bash
python3 scripts/pc/deploy_reviewed.py deploy plugins/jorah-guard workspace/AGENTS.md workspace/skills/memory-tidy/SKILL.md workspace/templates/MEMORY.md config/permission-matrix.json scripts/pc/dreaming_voice_check.py config/pc/dreaming-voice-safe.patch.json5 config/pc/dreaming-safe.patch.json5 config/pc/dreaming-thresholds.patch.json5
```

Then, on the PC as jorah, copy the live rules with backups and record them (Mac):

```bash
cp -p ~/workspace/AGENTS.md ~/workspace/AGENTS.md.pre-dreaming-voice && cp /opt/jorah/workspace/AGENTS.md ~/workspace/AGENTS.md
cp -p ~/workspace/skills/memory-tidy/SKILL.md ~/workspace/skills/memory-tidy/SKILL.md.pre-dreaming-voice && cp /opt/jorah/workspace/skills/memory-tidy/SKILL.md ~/workspace/skills/memory-tidy/SKILL.md
```

```bash
python3 scripts/pc/deploy_reviewed.py record-live workspace/AGENTS.md=/home/jorah/workspace/AGENTS.md workspace/skills/memory-tidy/SKILL.md=/home/jorah/workspace/skills/memory-tidy/SKILL.md
```

Restart (root): `systemctl start jorah-gateway-recycle.service`, then `/readyz` ready.
Check: the Gateway log since the restart has no "bootstrap file AGENTS.md is ... truncating";
the guard log shows the plugin loaded; in a typed HUD chat, asking Jorah to note
an inference makes it write `memory/inbox/inbox-<today>.md`.
Undo: `deploy_reviewed.py deploy plugins/jorah-guard workspace/AGENTS.md config/permission-matrix.json`
from a checkout at the previous `main` (`ff1e342`), copy the `.pre-dreaming-voice` backups back,
`record-live` them, same restart.

**Step 2, Dreaming gates (after step 1 is live):**

```bash
openclaw --profile jorah config patch --file /opt/jorah/config/pc/dreaming-voice-safe.patch.json5 --dry-run
```

Expected: "Dry run successful"; updates under `plugins.entries.memory-core.config.dreaming`:
`phases.deep.minScore`, `minRecallCount`, `minUniqueQueries` (`enabled` is already true). If a key
is rejected, drop that key, don't work around it. Back up
(`cp -p ~/.openclaw-jorah/openclaw.json ~/.openclaw-jorah/openclaw.json.pre-dreaming-voice`), apply
the same command without `--dry-run`, restart as in step 1.
Checks: `openclaw --profile jorah config get plugins.entries.memory-core.config.dreaming` shows the
values; `cron list --all` still has "Memory Dreaming Promotion" enabled; with the Gateway stopped
(it needs that), `openclaw --profile jorah memory status --deep --agent main` shows Dreaming enabled
and the gates `minScore=0.65 minRecallCount=3 minUniqueQueries=2`; start the Gateway again.
Undo: `openclaw --profile jorah config unset plugins.entries.memory-core.config.dreaming.phases`,
restart (back to 0.75/3/3, Dreaming still on).

**Step 3, local embeddings (optional, separate yes, jorah-dev first):** `adam-steps.md` step 4
unchanged (run C on jorah-dev, install `@openclaw/llama-cpp-provider@2026.11.6`, copy the server,
re-read `plugins.allow`, dry run, apply, restart, `memory status --deep`). Undo is in that patch.

**Step 4, the proof over time (read-only, PC as jorah, after a few nights):**
`python3 -I /opt/jorah/scripts/pc/dreaming_voice_check.py`. Expected: `verdict: ok` every time;
`spoken with user queries: 0` and `spoken promoted: 0` always; `with user queries` and
`max user queries` rising from 0 (candidates gaining recalls); `promoted` above 0 once a daily-note
line reaches 2 queries. Exit 1 (`check`) means a safety line broke: stop Dreaming with
`config set plugins.entries.memory-core.config.dreaming.enabled false` and restart while it is
looked at. Never test with `openclaw memory search`: it records recalls.

## 4. Unverified, and what is left for others

- **Not run live:** the dry run, the restart, `memory status --deep`, a real promotion. The schema
  keys were read from `config schema`; the gate math from OpenClaw's minified source.
- **Learning promoter (not changed, owner: `services/jorah-learning`):** its `facts` layer writes
  `workspace/memory/inbox/<day>.md` (`promote.py` line 94, `common.py` line 231,
  `docs/contracts/jorah-learning-v1.md`). That name is a Dreaming source. It writes directly, not
  through the guard, so the new guard rule doesn't stop it, and `dreaming_voice_check.py` would
  report the file. One-line fix for its owner: `inbox-<day>.md`. It is in `shadow` today.
- **Clean-chat memory flush (not changed, owner: guard taint work):** a flush may append untagged
  lines to the daily note in an untainted chat, and spoken turns don't taint a session. A flush
  after a spoken turn could put a summary of it into the daily note, which Dreaming may promote
  after 2 searches. Suggestion: treat "a spoken turn since the last reset" like outside text for the
  flush (inbox only).
- **Dream Diary:** light and REM read spoken and warm-up lines and `DREAMS.md` may paraphrase them.
  Whether `DREAMS.md` reaches Jorah's context on 2026.11.6 is not checked.
- **Warm-up noise:** a third of the corpus is warm-up and probe turns. Harmless for promotion;
  moving them off `agent:main:*` would need another agent or a session Dreaming skips, and 11.6 has
  no such key for HTTP callers.
- **Old inbox files:** none exist live (checked). The eval corpus keeps `memory/inbox/2026-11-22.md`
  (fiction, never deployed).

## 5. Follow-ups closed (2026-12-08, source + tests, nothing deployed)

- **Learning promoter's facts layer:** it writes `workspace/memory/inbox/inbox-<day>.md`, the
  guard's and `AGENTS.md`'s name (`common.fact_inbox`, `FACT_INBOX`; `promote.target_for`).
  `target_protected` refuses the old `memory/inbox/<day>.md` for any new line; a fact an
  `applied.jsonl` row already put there may still be retired or undone in place. Snapshots cover
  all of `memory/inbox/` and drift never tracks fact files, so neither changed. Contract
  `jorah-learning-v1.md`: amendment of 2026-12-08.
- **Memory flush after spoken turns:** the guard keeps a per-conversation spoken mark
  (`GuardState.markSpoken`/`spokeIn`, `taint.json` `spoken`, keyed by `conv`; ended by a reset or a
  new session, kept across a restart). In a conversation with a spoken turn, a memory flush goes to
  `inbox-<day>.md` only (untagged lines allowed, no `observed` needed), and a daily-note line must be
  in Adam's typed words, else it is blocked with a pointer to the inbox (no second check, no card).
  Memory writes only: turn rows, cards, learning and links still see `spoken` as its own kind, and
  a later typed turn's row stays clean. Typed-only conversations keep the clean-chat flush.
- Tests: guard 681 (`test/spoken-memory.test.js`, 5 new), jorah-learning 91 (1 new, 3 moved to the
  new name), integration/learning 6 (1 new).
- **Deploy, beyond section 3:** step 1's `plugins/jorah-guard` already carries the guard change.
  Add `services/jorah-learning` (`python3 scripts/pc/deploy_reviewed.py deploy services/jorah-learning`;
  no config, unit or timer change, the next timer run picks it up). No snapshot, drift or config
  path changed.
