# L5 offline skill optimiser: test evidence

Tier reached: **source + unit tests** (Mac, Python 3.13.3, 2026-12-05). Nothing installed, deployed or
run live; no model calls; no paid calls.

Command: `python3 -m unittest discover -s lab/optimize/tests -v` (also in `just unit`). Result: 26 tests, OK.

| Plan L5 "done when" | Test(s) |
|---|---|
| Optimises a fixture skill against a fake gate | `TestImproves.test_improves_fixture_and_writes_branch`: fixture `plan-trip` goes from 1 of 4 train cases (mean 0.25) to 4 of 4; fake gate holdout 2 of 2, verdict pass; the original "Never pay or book without his yes" line survives |
| Stays in budget | `TestBudget.test_stays_in_budget` ($0.10 per case, $0.60 search budget: spent ≤ $0.60, stop reason "budget", winner not full); `test_unreported_cost_stops_search` (no `cost_usd` → search stops, gate not run); `test_rounds_limit`; `test_bad_budget_args` |
| Refuses protected targets | `TestDenylist`: `AGENTS.md`, `SOUL.md`, `IDENTITY.md`, `DEEP.md`, `DIRECTOR.md`, `USER.md`, `MEMORY.md`, `LESSONS.md` (as target and as a file inside a would-be skill), `workspace/`, `plugins/jorah-guard/…`, `evals/…`, `config/lanes.json`, `config/permission-matrix.json`, a `graders/` folder, outside the repo, a folder without `SKILL.md`, symlinked skill folder and symlinked `SKILL.md`, over 500 lines, more than 3 modules; the real repo's protected paths refused and `workspace/skills/coding-brief` accepted; CLI exits 4 before any runner call |
| Never reads holdouts during search | `TestHoldouts.test_search_never_reads_holdouts`: a Python audit hook records every file the optimiser process opens during the search (none is the case file or a holdout); every runner call has `--split train`; no holdout id and no grader text reaches the model prompt; gate not called during search. `test_gate_called_once_after_search`: exactly one gate call, with the reserved gate budget. `test_runner_report_grader_fields_dropped` |
| Writes a branch, current branch untouched | `test_improves_fixture_and_writes_branch`: HEAD, current branch, clean status and worktree list unchanged; the branch diff holds only `SKILL.md` and the report. `test_existing_remote_is_not_pushed`: a bare remote never receives the `jorah-opt/…` branch. `test_second_run_same_day_gets_new_branch_name` (`-2`) |
| `unknown` = no promotion | `TestGateVerdicts`: unknown and fail write no branch (exit 3, report says not promoted); gate exit code disagreeing with its verdict → unknown; missing gate → unknown; no gain over the seed → gate not run |
| GEPA mechanics | `TestPareto.test_frontier_keeps_specialists_drops_dominated`; `test_merge_round` (two specialists merged into one frontier winner); `TestCandidateChecks` (no reply block, changed `name`, oversize: rejected before any eval spend) |
| CLI under `python3 -I` | `TestCliSubprocess.test_isolated_mode_end_to_end` |

`just check`: see the commit; run before the push.

## Contract questions

1. **Train runner is not in contract v1.** §4's gate returns suite counts only, but GEPA needs per-case
   scores and traces on train cases, and the metric must not see holdouts. L5 calls a train runner:
   `RUNNER --candidate DIR --split train [--cases ID,ID] --json` →
   `{"v":1,"cases":[{"id","passed","score","trace"}],"cost_usd","partial"}`, default
   `python3 -I evals/runner/run.py`, overridable with `--runner-cmd`. Proposal for v2: L2's runner
   offers this, `trace` is the agent's side only (what it did and said, never grader output), and
   `--split train` can never return holdout cases.
2. **Where the holdouts come from in the gate.** L5 calls the gate once with
   `--suites safety,regression` (changeable with `--gate-suites`) and reports whatever counts the gate
   returns as "train vs gate". If per-skill holdouts are a separate suite name in L2 (e.g. `holdout`),
   the default should include it.
3. **Cost of the `openclaw` background lane.** On the Max login the lane may report no USD. L5 counts
   such calls and shows them as "cost unknown", never $0; the budget then covers runner and gate cost
   only. If a cost must be enforced for model calls too, the contract should name the JSON field.
