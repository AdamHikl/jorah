# L1 tests: signals, metrics, learning commands

Tier reached: **source and unit tests** (2026-12-05, Mac, no PC, no deploy). Install, launch and
signed-in use are open (`adam-steps.md`).

## What was built

- `plugins/jorah-guard/lib/signals.js` (new): the `signals.jsonl` writer (contract §1), English and
  Slovak phrase lists, a 64-bit simhash of normalised content words, the digest, metrics and modes
  readers for the commands.
- `plugins/jorah-guard/lib/cards.js`: `CardBook({ onOutcome })` tells every `approved`, `denied`,
  `expired` and `undone` outcome once, with the card's permission class (`13` §9.3).
- `plugins/jorah-guard/index.js`: hooks write `correction`, `undo`, `forget`, `learned`, `card`,
  `tool_error` and `session_taint`; commands `/jorah-learned`, `/jorah-unlearn <L-id|A-id>`,
  `/jorah-learn-mode`. No blocking rule changed.
- `plugins/jorah-guard/openclaw.plugin.json`: five optional path settings (`learningDir`,
  `learningSignalsFile`, `learningDigestDir`, `learningMetricsFile`, `learningConfigFile`). Defaults
  are the contract paths; no config change is needed on the PC.
- `scripts/pc/learning_metrics.py` (new, stdlib): appends one row per metric to
  `~/.jorah-lab/metrics.jsonl`; `--dry-run` prints only.

## Where each signal comes from

| kind | source | when |
|---|---|---|
| correction | adam-typed / adam-spoken | Adam's own line matches the phrase list (`no, …`, `that's wrong`, `I told you`, `nie, …`, `to je zle`, `uz som ti hovoril`, …); or a non-read `skill_workshop` call in a run Adam typed, once per run |
| undo, forget | adam-typed / adam-spoken | the line starts with `undo`/`revert`/`roll back`/`vráť to`/`zruš to` or `forget`/`zabudni` |
| learned | tool | a non-read `skill_workshop` call that succeeded |
| learned | guard | a `💾 Learned:` line in a reply with no skill change seen in that session in the last 10 minutes |
| card | guard | a card resolved approved, denied or expired (`CardBook.undone()` exists for `undone`) |
| tool_error | tool | a tool call that came back with an error and that the guard didn't refuse; `ref` is the tool name |
| session_taint | guard | the first time a session gains a taint kind; `taint` is the full set so far |
| unlearn_request | adam-typed | `/jorah-unlearn` with a valid id |

Only Adam's own turns count: the guard's `typedByOwner` decides typed; a spoken turn from the HUD is
`adam-spoken`. Strangers, children, cron and hooks never produce a correction.

## Runs

| Command | Result |
|---|---|
| `node --test plugins/jorah-guard/test/` | 643 tests, 643 pass, 0 fail, ~7 s (624 before this change, all still pass) |
| `node --test plugins/jorah-guard/test/signals.test.js` | 19 tests pass |
| `python3 -m unittest scripts/pc/tests/test_learning_metrics.py` | 8 tests OK |
| `just check` | green (exit 0) before the push |

What the new tests cover:

- Rows: only the contract's 13 fields, bad kinds, sources and outcomes refused, a ref is a name
  never a message, `unlearn_request` needs `L-`/`A-` ids.
- File: mode 600, folder 700; a broken path never throws (counted in `failed`); a broken path never
  breaks a turn or a tool call; 1,000 writes in well under 2 s.
- Text: English and Slovak corrections, undo, forget, and lines that are not ("no problem",
  "nie je problém"); simhash near repeats ≤ 3 bits, unrelated ≥ 4, diacritics ignored.
- Cards through the plugin: a denied card writes one `card` row with its class.
- Commands: no data (never 0) when the digest or metrics are missing; only the latest metrics run;
  unknown versions skipped; `/jorah-unlearn` validates and confirms only when written; not owner →
  refused; `/jorah-learn-mode` "not configured" without the file, and doesn't change it.
- **No text:** six fixture turns with a unique secret sentence, skill content, tool error text,
  `💾 Learned:` lines and an unlearn argument: none of its words is in `signals.jsonl`.
- Metrics: repeats need ≤ 3 bits, the same skill (or both none) and 30 days; first-time-right; undo
  rate from `applied.jsonl` and unlearn requests; card counts; null with a reason for missing inputs;
  unknown versions and broken lines skipped and counted; `--dry-run` writes nothing; modes 600/700;
  `JORAH_LEARNING_DIR` and `JORAH_LAB_DIR` overrides.

## Speed

A signal is one `appendFileSync` of under 400 bytes, inside the hook's existing try; the folder check
runs once per process. The full guard suite took the same ~7 s as before.

## Contract questions

1. **What is a task?** The contract has no per-turn row, so `learning_metrics.py` counts a task as a
   distinct `(session, turn)` among signal rows. Turns with no signal at all are missing, so the
   rates are upper bounds (`tasks_basis` says so on every row). Proposal: a `turn` kind (one row per
   Adam turn, no text) or a per-day counter, so the denominator is real.
2. **Metrics row format** isn't in the contract. Used:
   `{"v":1,"ts","run","metric","value"|null,"unit","n","window_days","reason"?,...}`, one row per
   metric, rows of one run sharing `run`. `/jorah-learned` reads that shape.
3. **`cancelled` cards** (cancelled early, not expired) and unknown decisions aren't in the
   contract's outcomes, so they aren't written.
4. **`undone` cards:** nothing links an `undo` to the card it reverses yet. `CardBook.undone(id)`
   writes the row when a caller knows the card.
5. **`check_fail`** has no producer in the guard; deterministic checks live elsewhere (L2/L3).
6. **Skill call as correction:** the brief says a `skill_workshop` call after Adam's turn is a
   correction. That also counts "learn this" (not a fix). Kept as briefed; L3 may want to tell them
   apart.
7. **`config/learning.json` format** wasn't written yet. `/jorah-learn-mode` accepts `layers`
   (or top-level keys) with a mode string or `{mode}`; a layer with any other value is left out, and no valid layer at all shows "unknown".
8. **`session`** is OpenClaw's sessionId when the guard has seen it, else the session key.
