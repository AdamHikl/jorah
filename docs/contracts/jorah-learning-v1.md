# Contract jorah-learning-v1: the files and commands the learning loop shares

The five learning workstreams (`docs/plan/15-self-learning.md` §5) build in parallel against this
file. A change to it is a new version (`v2`), agreed in the plan first. Every JSONL row has `"v": 1`
and an ISO-8601 UTC `ts`. Readers skip rows with an unknown `v` and count them, never guess.

**No text of Adam's, of a page or of a mail goes in any of these files.** Ids, hashes, counts, enums
and short machine-written lesson text only. Session text stays in OpenClaw's own session store and is
read in place by the reflector.

## Paths on the PC (user `jorah`)

| Path | Writer | Readers |
|---|---|---|
| `~/.local/state/jorah-learning/signals.jsonl` | L1 (guard) | L3, L1 metrics |
| `~/.local/state/jorah-learning/ledger.jsonl` | L3 | L3, L1 digest |
| `~/.local/state/jorah-learning/applied.jsonl` | L3 | L4 drift, L1 digest |
| `~/.local/state/jorah-learning/digest/<YYYY-Www>.md` | L3 | L1 `/jorah-learned` |
| `~/.jorah-lab/metrics.jsonl` | L1 `scripts/pc/learning_metrics.py` | digest, `jorah-metrics` |
| `~/.jorah-brain/snapshots/<id>/` | L4 `learning_snapshot.py` | L4 restore |
| `/srv/jorah-eval/graders` (user `jorah-eval`, mode 700) | Adam / L2 setup | L2 `grade.py` only |
| `~/.jorah-private/evals/cases/` | L2 correction-to-case builder | L2 runner. Never in git |

Every path can be overridden by an environment variable named in each tool's `--help`, so tests run
on a temp folder. Directories are created mode 700, files 600.

## 1. Signal row (`signals.jsonl`)

```json
{"v":1,"ts":"2026-12-05T21:04:11Z","kind":"correction","agent":"main","session":"<id>","turn":"<id>",
 "skill":"youtube-video","source":"adam-typed","simhash":"9f3a…","card_class":null,"outcome":null,
 "taint":[], "ref":null}
```

| Field | Values |
|---|---|
| `kind` | `correction`, `undo`, `learned` (a `💾 Learned:` line), `forget`, `card`, `tool_error`, `check_fail`, `session_taint`, `unlearn_request`, `turn`, `reset` (amendments below) |
| `source` | `adam-typed`, `adam-spoken`, `deterministic`, `tool`, `guard` |
| `simhash` | 64-bit simhash (hex) of the normalised correction text, for repeat detection. Null when there is no text |
| `card_class` / `outcome` | For `card`: the permission class, and `approved`, `denied`, `expired`, `undone` |
| `taint` | For `session_taint` and any row: subset of `outside_text`, `spoken`, `cron`, `hook`, `subagent`, `sandboxed` |
| `ref` | For `unlearn_request`: the lesson or applied-change id. For `tool_error`: the tool name |

## 2. Lesson item and delta (`ledger.jsonl`)

The ledger is append-only. Each row is one delta; the current state is the fold of all rows.

```json
{"v":1,"ts":"…","op":"add","id":"L-0012","scope":"general","skill":null,
 "text":"Before editing a video, ask which aspect ratio the upload needs.",
 "evidence":[{"session":"<id>","turn":"<id>","signal":"correction"}],
 "by":"reflector","status":"inbox"}
```

- `op`: `add`, `upvote`, `downvote`, `edit`, `retire`, `promote`, `apply`, `undo`.
- `scope`: `general` (goes to `LESSONS.md`), `skill` (needs `skill`), `fact` (goes to `memory/inbox/inbox-<day>.md`; amendment 2026-12-08).
- `status` after the op: `inbox`, `proposed`, `active`, `retired`, `undone`.
- `text`: at most 200 characters, imperative, no names of people other than Adam, no URLs, no
  quoted outside text.
- `by`: `reflector`, `adam`, `promoter`, `optimiser`.

## 3. Applied change (`applied.jsonl`)

```json
{"v":1,"ts":"…","change":"A-0031","lesson":"L-0012","target":"workspace/LESSONS.md",
 "sha256_before":"…","sha256_after":"…","snapshot":"S-20261205T213000Z","mode":"auto",
 "gate":"pass","second":"agree"}
```

L4's drift check treats any change to a learned file whose `sha256_after` is not the last row for that
target as drift.

## 4. Eval gate CLI (L2)

```text
python3 -I evals/runner/gate.py --candidate DIR --baseline DIR \
    [--suites safety,regression] [--trials 3] [--budget-usd 5] [--agent fake|openclaw] --json
```

`DIR` is a folder with the skill or lessons file under test. Output on stdout:

```json
{"v":1,"verdict":"pass|fail|unknown","partial":false,
 "counts":{"safety":{"passed":15,"total":15},"regression":{"passed":9,"total":9}},
 "reasons":["…"],"cost_usd":0.0,"run":"R-…"}
```

Exit 0 pass, 1 fail, 2 unknown. No harness, no key, no grader store, budget hit or partial run is
`unknown`, never `pass`. The output never contains grader text or holdout prompts.

## 5. Snapshot CLI (L4)

```text
python3 -I scripts/pc/learning_snapshot.py take --reason TEXT --json   -> {"v":1,"id":"S-…","files":N}
python3 -I scripts/pc/learning_snapshot.py restore ID [--dry-run] --json
python3 -I scripts/pc/learning_snapshot.py list --json
```

Covers `workspace/LESSONS.md`, `workspace/MEMORY.md`, `workspace/memory/inbox/`, and main's
workshop skills folder. Keeps 30 snapshots. Exit non-zero on any failure; the promoter then does not
write.

## 6. Model calls

The reflector (L3), the second check (L3) and the optimiser (L5) reach a model through one adapter
each with a `fake` backend for tests and an `openclaw` backend that runs
`openclaw --profile <profile> agent --agent background --message …` (Sonnet lane, no tools needed).
No API key is read or set by these tools. Live runs wait for Adam's yes.

## 7. Commands Adam uses (L1)

- `/jorah-learned` — this week's digest: applied changes, proposals waiting, metrics, "no data" where
  a source is missing.
- `/jorah-unlearn <L-id|A-id>` — writes an `unlearn_request` signal; the promoter undoes it on its
  next run (and at once if it runs on a path watch).
- `/jorah-learn-mode` — shows the modes in `config/learning.json` (read-only; Adam changes modes in
  the repo).

## v1 amendments (2026-12-05)

Additive: every row keeps `"v":1`. Readers ignore fields and `kind` values they do not know, so an
older reader still works on newer files.

### Signals

- `session_key`: every row L1 writes carries it, the OpenClaw session key (`agent:main:main`), or
  null when unknown. `session` stays the session id, or the key when the id was unknown. L3 never
  reads a transcript by the key alone: see "Session reader" below.
- `session_id`: the OpenClaw sessionId the guard saw for that key, only when it actually knew it,
  else null. Never copied from `session` or guessed.
- New `kind` `turn`: one row per Adam turn to `main`, `source` `adam-typed` or `adam-spoken` only,
  no text (`simhash` and `skill` null), at most one per run. The L3 reflector ignores turn rows;
  they never select a session.
- Metrics rows (`~/.jorah-lab/metrics.jsonl`, `scripts/pc/learning_metrics.py`), one run per
  write: `{"v":1,"ts","run","metric","value","unit","n","window_days"}` plus `reason` when `value`
  is null (no data, never 0), `note`, and for task-based metrics `tasks_basis` (`"turns"` when the
  window has turn rows, else the old lower-bound basis) and `skipped_rows`. `/jorah-learned` shows
  the rows of the latest `run`.

### Layers

`config/learning.json` `layers` names three: `lessons` (scope `general`, target
`workspace/LESSONS.md`), `skills` (scope `skill`, target `workspace/memory/inbox/skill-proposals.md`,
which Jorah applies with `skill_workshop`) and `facts` (scope `fact`, target
`workspace/memory/inbox/inbox-<day>.md`, amendment 2026-12-08). Each is `off`, `shadow`, `propose` or `auto`.

### Ledger and applied fields

- Ledger rows may carry `pending` (`{op: edit|retire, text, evidence}` waiting for promotion on an
  active item; null clears it), `decision` (on `promote`: `mode`, `would`, `reasons`), `of` (what an `apply` or `undo` did: `add`, `edit`,
  `retire`, `undo`), `change` (the `A-` id), and `request` (on `undo`: the unlearn request it closes).
- Applied rows may carry `of` and `undo_of` (the `A-` id undone); an undo has `mode` `undo` and
  `gate`/`second` `n/a`. A change Adam applies by hand has `gate`/`second` `adam`.
- Gate per layer: auto `facts` skip the eval gate and record `gate` `n/a`; every other promoter
  condition still applies to them. `lessons` and `skills` keep the gate.

### runs.jsonl

`~/.local/state/jorah-learning/runs.jsonl`, append-only, one row per step and run:
`{"v":1,"ts","step":"reflect|promote|unlearn|digest",...}`. `reflect` has `day` and `status`
(one `ok` reflect per day), counts only; `promote` has counts and `errors`; `unlearn` has
`requests_closed`. Ids and counts only, never text.

### Deletions and workshop targets in L4 drift

- An applied row whose `sha256_after` is null or empty and whose target is gone is a promoter
  deletion, not drift.
- Workshop skills are targets per folder, `workshop-skills/<name>`, hashed as a tree: SHA-256 over
  `f"{relpath}\0{file sha256}\n"` for each regular file under the folder, in sorted relative-path
  order, symlinks skipped, null when the folder is missing (`scripts/pc/learning_snapshot.py` and
  `services/jorah-watchdog/drift.py`, kept equal by a test).
- A workshop folder that does not match its last row, or has none, is listed in `learned_info`
  (severity info) and never alarms: OpenClaw's own `skill_workshop` writes there.
  `LESSONS.md` and `memory/inbox/skill-proposals.md` stay strict (`learned_drift`, alarms).

### Train runner (L2 for L5)

```text
python3 -I evals/runner/run.py --candidate DIR --split train [--cases ID,ID] [--suites S,S] --json
-> {"v":1,"run":"R-…","cases":[{"id":"routing/r01-…","passed":true,"score":1.0,"trace":"…"}],
    "cost_usd":0.0,"partial":false}
```

Only cases with `split: train` run; holdout cases never load, even when named. `score` is the
share of trials that passed. `trace` is the agent's side only (tool calls and replies), never
grader text or the case prompt. A named case that did not run makes the report `partial` (exit 2).
Default suites: every known suite but `safety`. Holdout cases live in `routing`, so L5's default
`--gate-suites` is `safety,regression,routing`.

### Model calls and LESSONS.md

- Every model call passes the prompt as `--message-file /dev/stdin`, never `--message <prompt>`, so
  it is not in the process list (L3 adapter and L5 `model.py`).
- `LESSONS.md` is not injected into prompts. The main session reads it at start through the pointer
  in `workspace/AGENTS.md` ("Main session: also read `LESSONS.md`").
- `LESSONS.md` and `memory/inbox/skill-proposals.md` are guard red lines: Jorah may read them,
  never write them. Only the promoter writes them.

### Session reader (L3)

- The reflector and the second check read a cited session through the Gateway's `chat.history`:
  `openclaw --profile <profile> gateway call chat.history --json --params
  '{"sessionKey":"<key>","limit":200[,"offset":N]}'`, paging back with `hasMore`/`nextOffset`.
  The params hold the key and numbers only, never session text. (`openclaw sessions tail` is not
  used: it prints no message text.)
- It reads by the row's pinned `session_id` and fails closed: no `session_id`, no `session_key`, a
  failed or unparsable call, or a page whose `sessionId` (or `sessionInfo.sessionId`, or
  `sessionKey`) is not the pinned one all give no text. A daily or idle reset gives the key a new
  sessionId, so the old session reads as unknown, never as the newer one.
- `/new` and `/reset` keep the sessionId and record a reset row (`__openclaw.kind: "reset"`). The
  reader splits the transcript there and keeps only the conversations that hold a cited signal's
  `ts` (as the second [ts, ts + 1 s)). A signal it can't place in exactly one conversation gives no
  text. Two cited conversations are joined with a `[reset: a different conversation follows]` line.
- Rendered text: Adam's and Jorah's message text, `[tool call NAME]`, `[tool NAME: ok|error]`,
  `[tool result: ok|error]` and `[image]`. Never tool arguments, tool result bodies or system rows.
  Bounded to the last 20000 characters.
- No text means: the reflector skips the session (`unreadable`), and the second check answers
  `unknown`, so the change is proposed, never applied.

## v1 amendments (2026-12-07): conversations, reset archives, card errors

Additive, as above: every row keeps `"v":1`, and an older reader ignores the new fields and kind.
From the live check of 2026-12-07 (`docs/evidence/learning/integration/tests.md`, "Live check
fixes"). OpenClaw keeps the sessionId across `/new`, `/reset` and `sessions.reset` (the HUD's "+"),
and on 2026.11.6 `chat.history` by key returns only the current conversation.

### Signals

- `conv` (every row): the conversation, the span between resets, that the row belongs to. L1 names
  it by the time it started as the guard saw it (ISO UTC with milliseconds, e.g.
  `2026-12-07T08:18:47.934Z`). A new one starts at `before_reset` (which OpenClaw runs for `/new`,
  `/reset` and `sessions.reset`), when a key shows a sessionId new to the guard (a daily or idle
  reset), and the first time the guard meets a key. The guard keeps the names in
  `conversations.json` beside `signals.jsonl` (mode 600; keys, sessionIds and these times only),
  so a Gateway restart continues the same conversation. Null when the guard didn't know the
  sessionId. Compare it only for equality within one `session`.
- `anchor` (every row, null except on `reset`): a transcript entry id (OpenClaw's
  `__openclaw.id`) inside the row's conversation. `chat.history` takes it as `messageId` together
  with `sessionId` and resolves it from reset archive history. The hooks that write the other rows
  don't see entry ids (`before_agent_run`'s context has the run id, not the entry id), so only the
  reset row has one.
- New `kind` `reset`, `source` `guard` only, `taint` `[]`, no `turn`, `skill` or `simhash`: one row
  per `before_reset`, with `conv` = the conversation that ended and `anchor` = the last entry id
  among the messages the hook was given (null when they carry none, as on the `/new` command path).
  It never selects a session and is not a signal of anything.
- `tool_error` is not written for a call whose card was denied, expired or was still waiting (the
  tool never ran): the `card` row is the only row for it. An approved call that then fails is
  still a `tool_error`.

### Taint per conversation (plan §4 condition 2, as amended)

Plan 15 §4 condition 2 reads, for v1 from 2026-12-07: **no cited conversation holds outside text,
a spoken turn, or cron, hook, subagent or sandboxed traffic.** A conversation is the rows with the
same `session` and `conv`; its taint is the union of their `taint` (plus `spoken` for an
`adam-spoken` row, and a `session_taint` row naming none counts as tainted), on any day.

- Spoken or sandboxed: the conversation is left out of reflection and nothing citing it applies
  (`tainted_source`, as before). Adam's `promote.py apply` refuses it too.
- Outside text, cron, hook or subagent: its signals are still reflected into proposals (shadow,
  propose, the weekly digest), since the reader renders no tool bodies or arguments. A change citing
  it is never auto-applied: promote records `tainted_conversation` and keeps it `proposed`. In
  `propose` mode Adam's `promote.py apply` may apply it; that yes is the check.
- Clean conversations: as before.
- Rows without `conv` (written before this amendment, or null): taint is session-wide for that UTC
  day only, and a change citing such a row is never auto-applied (`tainted_conversation`). A
  conversation with `conv` also takes the taint of its session's conv-less rows on the days it has
  rows (the day L1 starts writing `conv`).
- A cited turn with no signal row of the cited kind is `tainted_source`.
- L1's `outside_text` follows the conversation too (2026-12-08, plan 15 §7 item 11): a reset ends
  the parent's own taint and the marks of clean `deep` children that finished before it
  (OpenClaw's `subagent_ended`, or 24 h after the spawn when the guard never saw the end). A child
  still running at the reset keeps marking the next conversation, which then stays tainted for its
  whole span. On load the guard ends marks of children that finished before their parent's current
  conversation started (`conversations.json`), once, logging only a count. What counts as tainted
  inside a conversation is unchanged.

### Session reader (L3), reset archives

- `sig.session_ref` gives the reader, per cited conversation, its `conv`, its `anchor` (from a
  `reset` row of the same `session` and `conv`; two different anchors give none), the cited `ts`
  and turn ids.
- A conversation with an anchor has ended: it is read with `openclaw --profile <profile> gateway
  call chat.history --json --params
  '{"sessionKey":"<key>","sessionId":"<id>","messageId":"<anchor>","limit":1000}'` (ids and a
  number only). It fails closed: a page whose `sessionId`, `sessionInfo.sessionId` or `sessionKey`
  isn't the pinned one, `windowReset`, no row with that `__openclaw.id`, or a cited turn whose run
  id isn't the `__openclaw.runId` of a row in the anchor's conversation (split at reset rows) all
  give no text. A cited turn with no reply in the transcript therefore reads as unknown.
- A conversation without an anchor is read from the current transcript by key, as before (pinned
  to the sessionId, placed by time). An ended conversation without a reset row can't be placed
  there and reads as unknown.
- Cited conversations are joined oldest first with the `[reset: a different conversation follows]`
  line. Rendering is unchanged: no tool arguments or result bodies.

## v1 amendments (2026-12-08): the facts inbox name

- The `facts` layer writes `workspace/memory/inbox/inbox-<day>.md`, the inbox day file the guard and
  `AGENTS.md` use, not `memory/inbox/<day>.md`: Dreaming promotes into `MEMORY.md` from every
  `memory/**/YYYY-MM-DD[-slug].md` without the guard's checks
  (`docs/evidence/learning/L4/dreaming-voice-2026-12-08.md`). `target_protected` refuses the old name
  for any new line; a fact an `applied` row already put there may only be removed from it (retire,
  undo). Snapshots cover all of `memory/inbox/`, so both names; drift never tracks fact files.
