# Learning loop: v1 amendments and end-to-end integration test (2026-12-05)

Tier reached: **source and tests**. Nothing installed, nothing deployed, no live Gateway or PC
touched, no real model or eval agent called.

## What was tested

`tests/integration/learning/test_learning_loop.py` (in `just unit`) runs every layer as its real
code on temp-dir fixtures, wired only by environment variables and plugin config:

- L1 `plugins/jorah-guard` through `tests/integration/learning/l1_driver.mjs` (node, stand-in api)
- L1 `scripts/pc/learning_metrics.py`
- L3 `services/jorah-learning/run.py` (reflect with the fake model, promote in auto mode, digest)
- L2 `evals/runner/gate.py --agent fake` with a temp grader store and one synthetic regression case
- L4 `scripts/pc/learning_snapshot.py` and `services/jorah-watchdog/drift.py check`

Three cases:

1. Correction to lesson and back: Adam's owner turn "no, that's wrong ..." in `agent:main:main`
   gives one `correction` row and two `turn` rows, all with `session_key` and no text. Reflect
   proposes a lesson, the real gate says pass, a snapshot is taken, `LESSONS.md` gets the lesson,
   `applied.jsonl` has `gate:"pass"`, `second:"agree"`. Drift is clean. A hand edit of
   `LESSONS.md` is flagged "changed outside the promoter" (with no file text in the report); restored,
   drift is clean. `/jorah-unlearn L-0001` leads to an undo row on the next run and clean drift
   (`learned_drift` and `learned_info` empty). The weekly digest exists, `/jorah-learned` renders it
   with metrics, and the metrics rows carry `tasks_basis:"turns"`. No session words appear in any
   file the loop wrote.
2. Gate unknown (no grader store): the lesson waits as `proposed` with reason `gate_unknown`,
   `LESSONS.md` and `applied.jsonl` unchanged.
3. Tainted session (`web_fetch` before the correction, `outside_text`): reflect selects no session,
   the ledger and applied files stay empty, `LESSONS.md` is the template, no snapshot.

The auto path with a passing stand-in gate stays covered by `services/jorah-learning/tests`.

## Rulings implemented (each with unit tests)

1. Guard red lines for `workspace/LESSONS.md` and `workspace/memory/inbox/skill-proposals.md`.
2. `session_key` on every L1 row; L3 reads transcripts by it.
3. `turn` signal kind; metrics `tasks_basis:"turns"`; reflector ignores turn rows.
4. `setup-learning.sh --create-review-job` retired (refuses, exit 2).
5. Gate per layer: auto facts record `gate:"n/a"`; lessons and skills keep the gate.
6. L4 drift: workshop folders off-record go to `learned_info` (never alarm); `LESSONS.md` and
   `skill-proposals.md` stay strict; null/empty `sha256_after` with the target gone is a deletion;
   workshop targets per folder by tree hash.
7. L2 train runner `run.py --candidate DIR --split train [--cases] --json` for L5; holdout cases
   never load; trace is agent-side only. L5 `--gate-suites` default now `safety,regression,routing`.
8. `docs/contracts/jorah-learning-v1.md` "v1 amendments (2026-12-05)".
9. This integration test.

## Interface bugs found and fixed

- L3 second check read sessions by the bare session id; OpenClaw stores by key. Now reads by
  `session_key` (falls back to `session`).
- L5 `lab/optimize/model.py` passed the prompt on argv (`--message`), visible in the process list.
  Now `--message-file /dev/stdin`, as the L3 adapter does.
- L5 called a train runner interface that L2 `run.py` did not have. Added.
- L5's gate suites never included the holdout cases (in `routing`), so its gate could only say
  unknown for skills. Default now includes `routing`.

## Counts

`just check` passed (exit 0): 1561 Python unittest tests in 23 suites, 1055 node tests, 0 failures.
The integration suite is 3 tests (about 2-3 s). Per area: guard red lines, `session_key`, `turn`
and taint in `plugins/jorah-guard/test`; jorah-learning 66; watchdog 131; eval runner 47
(5 train-split); lab/optimize 27; setup-learning 3.

## Open items

- After `/new`, the same `session_key` names a newer transcript, so reading an old session by key
  can show the newer one. Addressed in source on 2026-12-06: see "Session reader fix" below.
- `config/learning.json` gate suites are `safety,regression`; L3 auto skills therefore stay
  `proposed` at the gate (fails closed). Adding `routing` there is Adam's call.
- Undoing a fact leaves the inbox day file empty rather than deleting it.
- Signed-in device behaviour, install and live runs: not reached.

## Session reader fix (2026-12-06)

Tier reached: source and tests (fake Gateway runner). Not run against a Gateway.

**Bug.** (1) L3 read a transcript by `session_key`; after a reset the key names a newer session, so
an old signal could be judged against the wrong conversation. (2) The `openclaw` backend used
`openclaw sessions tail`, which prints no message text, so a live read could never work.

**Fix.** (contract: "Session reader (L3)" in `docs/contracts/jorah-learning-v1.md`)
- L1 adds `session_id` to signal rows only when the guard knew the sessionId (`plugins/jorah-guard`).
- `services/jorah-learning/adapter.py` reads through `openclaw --profile <p> gateway call
  chat.history --json --params '{"sessionKey":…,"limit":200[,"offset":N]}'` and accepts a page
  only when its `sessionId` (and `sessionInfo.sessionId`, `sessionKey` when present) match the
  pinned id and key. Anything else is no text. It never falls back to the key alone.
- `/new` and `/reset` keep the sessionId and write a reset row, so the reader splits there and keeps
  only conversations that hold a cited signal's time; a signal it can't place gives no text.
- Output is message text and tool names with ok/error only; no tool arguments or result bodies.
- No text: the reflector skips the session; the second check says `unknown`, so it proposes.
- Grounding, OpenClaw 2026.10.9 on the Mac (the PC runs 2026.11.6): `docs/cli/gateway/query.md`
  (`gateway call … --params --json`), `docs/gateway/clients.md` (`__openclaw` envelope, `kind:
  "reset"`, paging with `hasMore`/`nextOffset`), `docs/reference/session-management-compaction/
  schema.md` (`/new`, `/reset` keep the sessionId; daily and idle resets make a new one). The
  2026.10.9 handler refuses `sessionId` without `messageId`, so the reader doesn't send it and
  checks the reply's `sessionId` instead.

**Tests.** `services/jorah-learning/tests/test_learning.py` `TestOpenclawRead` (12 tests): two
conversations under one key with a reset between (A gives A, never B; both cited are joined); a
reset row with no time or a read-time fallback time (a signal in the gap gives none); missing id,
key-as-id, missing key or time (none, no call made); Gateway exit code, bad JSON, non-object, OSError
(none); another sessionId, key or `sessionInfo.sessionId` (none); tool arguments, result bodies,
images and system rows never in the text; backward paging and the page cap; no session text on
argv; reflect counts an unreadable session; reflect sees only the cited conversation; second check
with a failed read gives `second_unknown` and `proposed`, no model call. Integration
(`tests/integration/learning`): rows carry `session_id`, fake transcripts are by id, and a new case
where only the newer session's transcript exists reads nothing. Guard: `session_id` on rows when
the sessionId is known, null for a key-only context. Counts: jorah-learning 78, integration 4,
guard node tests 649, all passing.

**Unverified until the live PC (OpenClaw 2026.11.6):** the exact `gateway call chat.history`
output and the operator scope it needs; the `offset` paging direction; whether reset rows carry
the record's time (if they carry read time, signals near a reset read as unknown, which is safe);
whether 2026.11.6 changed the `sessionId`/`messageId` rule.

## Live check fixes (2026-12-07)

Tier reached: **source and tests**. Nothing deployed, restarted or configured. The PC was read
only: guard config paths through `openclaw --profile jorah config get`, enum, id-hash and
timestamp fields of `signals.jsonl`, `decisions.jsonl` and `taint.json`, `chat.history` metadata
(keys, roles, hashed ids, no text), and the OpenClaw 2026.11.6 dist. No message text was printed.
Contract: `docs/contracts/jorah-learning-v1.md`, "v1 amendments (2026-12-07)".

### 1. "A HUD-typed turn gives no signal row": not reproduced, the row exists

- Probe: `signals.jsonl` row 24 (index 23), `2026-12-07T08:20:29Z`, `kind:"turn"`,
  `source:"adam-typed"`, `agent:"main"`, `session_key:"agent:main:main"`, the same `session_id` as
  the 12-06 rows (hash `5b6bd3e9`), and its `turn` equals the `__openclaw.runId` of Jorah's reply to
  the 08:20:23 message in `chat.history` (hash `26869853`). A `session_taint` row follows in the
  same second. A second HUD turn at 16:16:37Z also has its `turn` row. `decisions.jsonl` classes the
  run's tool calls (`tool_search` 08:20:33, `write` 08:20:41) `from:"hud-typed"`, channel
  `webchat`, trigger `user`. The owner line is off (`ownerLineKey` unset, mode unset = shadow), so
  `hud = "unsigned"` (`plugins/jorah-guard/index.js` ~855) can't apply.
- Cause of the report: the run started 6 s after the message (08:20:23 typed, 08:20:29 row). The
  check counted 23 rows, which is exactly the file before that row; the snapshot was most likely
  read before it was written. No code path drops it: `typedByOwner` (`lib/policy.js` 89) returns
  true for this context, and `noteTurn` writes it.
- Fix: none needed in the turn path. Regression tests reproduce the real 2026.11.6 HUD path
  (`before_prompt_build` with the line, then `before_agent_run` with `channel:"webchat"`,
  `trigger:"user"`, no requester, `senderIsOwner` on the event), including the first turn after a
  `before_reset`. Security intent kept and tested: not the owner, no line as sent, an HTTP run id,
  drive mode, a side chat and a heartbeat give no `turn`/`correction`; in owner-line enforce an
  unsigned line gives none and a signed one does.
- Found on the way, not changed: the 08:20:29 turn, the first after a reset, carried
  `outside_text`. `taint.json` holds a `cleanChildren` mark from 2026-12-04 (a `deep` child, now
  tainted) whose `parentSession` equals main's sessionId. `GuardState.taintedChildOf` counts marks
  "of the current session", and the sessionId survives resets, so main reads as tainted after every
  reset until that mark goes. This is the guard's own taint rule (stricter, so safe), but it means
  main's conversations stay `tainted_conversation` for learning. Changing it is a guard security
  decision for Adam (for example: drop a parent's marks of children that finished before the reset).

### 2. Taint excluded `main` forever: now per conversation

- Cause: `sig.tainted_sessions` took every row on every day, keyed by sessionId; the sessionId
  survives `/new`, `/reset` and `sessions.reset`, so one web lookup on 12-06 excluded main for good.
- Fix: the guard writes `conv` on every row (`lib/signals.js` `ConvBook`, file
  `conversations.json` beside `signals.jsonl`); `before_reset` (run by OpenClaw 2026.11.6 for the
  `/new`/`/reset` commands, `commands-reset-hooks`, and for `sessions.reset`,
  `session-reset-service`) ends one and starts the next; a new sessionId starts one too.
  `sig.unit_taints`/`sig.status` judge taint per (`session`, `conv`): spoken or sandboxed excluded
  (`tainted_source`), outside_text/cron/hook/subagent reflected but never auto-applied
  (`tainted_conversation`), rows without `conv` tainted for their session-day and never
  auto-applied. `reflect.select` uses it; `promote.cheap_checks` records the reason; Adam's
  `promote.py apply` may apply a `tainted_conversation` change in propose mode, never a
  `tainted_source` one.
- Tests: guard `plugin: Adam's HUD-typed turns ... first turn after a reset too` (conv before and
  after), `the conversation survives a Gateway restart; a new sessionId starts another`, `ConvBook:
  ...`; jorah-learning `test_taint_is_per_conversation_not_per_session`,
  `test_rows_without_conv_are_tainted_for_their_session_day_only`,
  `test_spoken_or_sandboxed_conversation_never_selected`,
  `test_tainted_conversation_is_reflected_into_a_proposal`,
  `test_condition2_never_auto_applies_from_any_tainted_conversation`,
  `test_condition2_a_clean_conversation_after_a_reset_applies`,
  `test_condition2_rows_without_conv_never_auto_apply`,
  `test_adams_yes_applies_a_tainted_conversation_change_but_never_a_spoken_one`; integration
  `test_reset_between_a_tainted_and_a_clean_conversation` (a tainted conversation, a reset, a clean
  one: the clean correction applies as L-0002, the tainted one stays `proposed` with
  `tainted_conversation`) and `test_tainted_conversation_only_proposes` (was "tainted session
  changes nothing").

### 3. Earlier conversations unreadable after a reset: read from the reset archive

- Cause: on 2026.11.6 `chat.history` by key returns only the current conversation (probe: 5
  messages, `hasMore:false`). `chat-history-pages` refuses `sessionId` without `messageId`
  ("sessionId requires messageId"); with both, `readChatHistoryAnchorPage` resolves the anchor with
  `allowResetArchiveFallback:true`, and `readChatHistoryMessageId` matches `__openclaw.id` (the
  transcript entry id), nothing else (not the idempotency key or the run id).
- What the guard can see: `before_agent_run`'s context (`buildAgentHookContext`) has run id,
  agent, key and sessionId, no entry id, so ordinary rows can't carry an anchor. `before_reset`
  gets the ending conversation's messages; on the `sessions.reset` path they are read with
  `readSessionMessagesAsync` (the projection `projectTranscriptEntryMessage` attaches
  `__openclaw.id`); on the `/new` command path they are raw `entry.message` objects without it.
- Fix: one `reset` row per `before_reset` with `conv` (the conversation that ended) and `anchor`
  (the last `__openclaw.id` among its messages, null when none). `sig.session_ref` passes each
  cited conversation's anchor; `adapter.read_history` reads an ended one with
  `{"sessionKey","sessionId","messageId":anchor,"limit":1000}` and fails closed on another
  session/key, `windowReset`, a missing anchor row, or a cited turn whose run id isn't an
  `__openclaw.runId` in the anchor's conversation (assistant rows carry it: probe, hash
  `26869853` = the 08:20 turn). A conversation without an anchor reads from the current transcript
  as before. Tool arguments and bodies stay out (same `render_row`).
- Tests (fake runner): `test_an_ended_conversation_is_read_from_the_archive_by_id_and_anchor`,
  `test_an_archive_read_fails_closed` (wrong turn, no turn, unknown anchor, anchor not an id,
  another sessionId or key, window reset, a window holding two conversations),
  `test_an_archived_and_the_current_conversation_are_joined_in_order`,
  `test_reflect_reads_yesterdays_conversation_after_a_reset`,
  `test_two_different_anchors_for_one_conversation_give_none`; guard: reset row anchor `e-4`, and
  `a /new without entry ids still ends the conversation, with no anchor`.

### 4. An expired card logged as `tool_error`

- Cause: `after_tool_call` wrote `tool_error` for any `event.error` the guard didn't block itself;
  a denied or expired card makes OpenClaw return an error for a tool that never ran (12-06: two
  `github_open_pr` `tool_error` rows at the second of the two expired cards).
- Fix: `CardBook.unapproved(call)`; no `tool_error` for a call whose card is denied, expired,
  cancelled or still waiting. The `card` row stays. An approved call that fails is still a
  `tool_error`.
- Test: guard `a card that expired, was denied or still waits is a card row only; an approved call
  that fails is a tool_error`.

### Counts

Guard node tests 657, jorah-learning 90, integration 5, all passing; `just check` passed (see the
commit).

### Unverified until Adam redeploys the guard

- That `before_reset` fires on the PC for the HUD's "+" with messages carrying `__openclaw.id`
  (read from the 2026.11.6 dist, not observed), and so that `reset` rows get an anchor.
- That `chat.history` with `sessionId` + `messageId` returns the archived conversation around the
  anchor with `sessionId` equal to the pinned one, and what operator scope it needs (dist read,
  never called with those params).
- That `conversations.json` is written in `~/.local/state/jorah-learning/` (mode 600) by the
  Gateway's user.
- The expired-card path: that `after_tool_call` for an expired card carries the same `toolCallId`
  the card was raised with.
- Rows written before the redeploy have no `conv`: they stay tainted for their day and never
  auto-apply. Main also reads as tainted after resets until the stale `cleanChildren` mark (item 1)
  is dealt with.

## Taint marks across resets (2026-12-08)

Plan 15 §7 item 11, on Adam's yes of 2026-12-08. Tier reached: **source and tests**; nothing
deployed. Builds on `fbae8ba` (live 2026-12-08 06:47 CET), which already ended every clean-child
mark of a parent at `before_reset` and dropped the parent's own record there.

- Cause: `GuardState.taintedChildOf` (`plugins/jorah-guard/lib/state.js` ~90) counts every
  unended `cleanChildren` mark whose `parentSession` is the parent's current sessionId, and
  OpenClaw keeps the sessionId across `/new`, `/reset` and `sessions.reset`. Before `fbae8ba` a
  mark lived until a new sessionId, so the 2026-12-04 `deep` mark tainted every new Main
  conversation. `fbae8ba` ended marks at each reset, including those of children still running,
  whose result may still arrive in the new conversation, and it left marks that no reset has met
  since (the PC's 12-04 mark until Main's next reset).
- Fix (Adam's ruling): taint belongs to the conversation. A reset ends the parent's own record (as
  before) and the marks of children that finished before it. "Finished" is OpenClaw's
  `subagent_ended` for the child's key (2026.11.6 hook reference: `targetSessionKey` is the
  child's key), recorded as `done` in `taint.json`; a child the guard never saw end counts as
  finished 24 h after it was asked (`CHILD_RUN_CAP_MS`), so a lost hook can't taint Main for good.
  A child woken again (`before_agent_run` for its key) is running again. A child still running
  keeps its mark, so the next conversation is tainted from when the child reads outside text to
  that conversation's end (its result is in that conversation's context); the first reset after
  the child ended clears it. A new sessionId (daily or idle reset) carries a running child's mark
  into the new session the same way (before: it was dropped by the session check, a leak).
- Startup: on each load the guard ends marks of children that finished before their parent's
  current conversation started (`conversations.json` beside `signals.jsonl`); an unknown
  conversation ends nothing. Idempotent; one `decisions.jsonl` row `verdict:"stale-marks"` with a
  count, no ids, only when it ended any. A mark is ended (kept, `ended` set), never deleted, so
  the child is still judged by its own record.
- Unchanged: what counts as tainted inside a conversation; marks of other sessions; children
  asked after a reset.
- Tests (`plugins/jorah-guard/test/reset-taint.test.js`, through the plugin's hooks and the turn
  row's `taint`): a tainted child that finished, then a reset: clean; still running at the reset:
  tainted, and still after it ends, clean after the next reset; a child woken again counts as
  running; outside text in conversation 1, a reset: conversation 2 clean; restart mid-conversation
  keeps its taint (own read, and a child that ran across the reset); another session's marks
  untouched by a reset and by the startup clean-up; a new sessionId carries a running child's
  mark; the startup clean-up (the 12-04-style mark and a `done` one ended, a current one and
  another chat's kept, one log line, `ended 2 ...`, no ids, nothing on a second load). Updated for
  the ruling: `guard.test.js` (before_reset ends a clean child's mark), `rooms.test.js` (two room
  tests), `launder.test.js` (a new session starts clean once deep has ended). jorah-learning and
  the integration test need no change: they read `taint` from rows.
- Counts: guard node tests 672, all passing.
- Unverified until deployed: that `subagent_ended` fires on the PC for `deep` children with
  `targetSessionKey` equal to the spawn's `childSessionKey`; without it the 24 h cap applies.
- Follow-ups of the Dreaming fix (2026-12-08, source and tests, nothing deployed): the `facts`
  layer writes `memory/inbox/inbox-<day>.md` (not a Dreaming source; the old name takes only a
  removal), covered by `test_a_fact_goes_to_the_inbox_file_dreaming_never_promotes_from` here and
  `services/jorah-learning` tests; and a conversation with a spoken turn sends a memory flush and
  unproved daily-note lines to the inbox, without counting as taint
  (`plugins/jorah-guard/test/spoken-memory.test.js`). Counts: guard 681, jorah-learning 91,
  integration/learning 6, all passing.
