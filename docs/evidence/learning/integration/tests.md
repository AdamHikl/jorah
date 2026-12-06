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
