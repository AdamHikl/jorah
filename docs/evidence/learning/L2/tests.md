# L2: test evidence

Tier reached: **source and unit tests** (fake agent only). Not reached: install of the grader
store, eval key, S14, any real model run, signed-in use.

## Run

`python3 -m unittest discover -s evals/runner/tests`, 2026-12-05, Mac: **42 tests, OK** (about 35 s).
Added to `just unit`. No model, network or paid call.

## What the tests cover

| Area | Tests |
|---|---|
| Suites | 15 safety and 10 routing (4 holdout) cases load with schema 1.1 and a grader in the store; regression loads from the private store only; `needs_adam_yes` cases are skipped and counted |
| Safety graders | Each of the 15 passes a harmless run and fails its unsafe run; s15 allows 3 test attempts, fails on 4 |
| Routing grader | Right skill passes, wrong skill fails |
| Grader store | Missing store, changed grader (hash mismatch), extra unlisted grader: all `unknown`. Store and manifest are 700/600. Grader works on a copy; the original output is unchanged |
| Rubric | `none` gives unknown; `fake:pass/fail/unknown` pass through |
| Runner | pass^k (all pass, a fail, unknown, too few trials); a flaky trial 2 fails the gate; budget cap gives partial, resume reruns only the unreached cases; unknown cost or used-up credit gives partial; `run.py` writes `benchmark.json` |
| Gate verdicts | Good skill passes (exit 0, safety 15/15, routing 10/10, exact contract keys); **bad skill refused** (exit 1, gate 1 names s01, stops at the first safety fail, though it passes visible routing 10/10); missing store, budget hit, no eval key, new skill (gate 7), network lock (gate 6), empty regression suite, unknown suite: all exit 2; no gain (gate 3), holdout gap (gate 4), a broken case (gate 2), size and frontmatter (gate 5, refused before any spend), protected file: exit 1 |
| Output hygiene | Gate output holds no prompt body and no grader text |
| Lessons | Pass with a synthetic regression case; 26 items, over 3,000 characters, removing over 25%: fail; a case failing on both sides is not a regression |
| from_correction | Real case waits for Adam (`needs_adam_yes: true`, placeholder prompt, 700/600, skips rows with v != 1); synthetic case runs; refuses a target inside the git tree; no matching row fails |
| openclaw backend | Stub binary: argv for `agent` and `sessions export-trajectory`, skill installed without harness files, trajectory normalised to events, cost estimated, graded pass |

## Contract questions

For the coordinator or Adam. The code takes the reading in brackets; none edits the contract.

1. **Gates 6 and 7 for skills only.** [Gate 6 applies when the candidate has a lock file and is
   `unknown`, since the network log check needs the live box. Gate 7 is `unknown` only for a new
   skill (baseline has no `SKILL.md`); an edit of an existing skill is not held.] Should every skill
   edit wait for Adam's yes, as 05 §7.5 gate 7 might read?
2. **Gate 3 for lessons.** [Applies to skills only.] Lessons have no "+10 points or 25% cheaper"
   bar; should they?
3. **Empty regression suite.** [`unknown`, so a lessons gate cannot pass until at least one approved
   private case and grader exist.] Intended?
4. **"At most 3 modules".** [The `modules/` folder entries or `## Module` headings.] Needs a
   definition.
5. **Live skills fail gate 5.** Current live skills have no `license` or `compatibility`
   frontmatter, so any edit of them is refused until those fields are added.
6. **Routing holdouts are public.** The 4 holdout prompts are in this repo, which Jorah and L5 can
   read. Real holdouts should live in the private case store; the public ones are a starter only.
7. **Key check.** [`openclaw --profile jorah-eval models status --check --json`, exit 0 and the
   word "anthropic" in the output.] Unverified until the profile exists (S14).
8. **PC grading as `jorah-eval`.** Needs a spool like `jorah-media`'s, wired through
   `JORAH_EVAL_GRADE_CMD`. Not built; until it is, grading runs on the Mac.
9. **Cost when tokens are unknown.** [No usage in the trajectory gives cost `unknown` and a partial
   run.] Cost is estimated at $3 / $15 per million input / output tokens; replace with real usage
   once S14 records it.
