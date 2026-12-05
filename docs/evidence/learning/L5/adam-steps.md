# L5 skill optimiser: Adam's steps (preview, nothing done yet)

Nothing here has run. Plan 15 §6: L5 is **not planned before L2 is live**. Each step waits for your yes.

## Prerequisites

1. **L2 live**: `evals/runner/gate.py` (contract §4) and the train runner `evals/runner/run.py` with
   `--split train` (L5 tests.md, contract question 1) on `main`, the grader store set up, and the gate
   returning `pass` on a known-good skill. Until then any run ends `unknown`: no branch.
2. **Eval key** on the `jorah-eval` profile, pasted by you in a Terminal attached to no agent
   (`05` §7.2): `openclaw --profile jorah-eval models auth paste-api-key --provider anthropic`.
3. **A skill worth it** (`05` GROW-G6): at least 20 cases, mostly code graders, stable for a month.
4. **Budget per run, set by you.** Hermes's repo cites about $2 to $10. Suggestion for the first run:
   `--budget-usd 5 --rounds 6`, of which 40% ($2) is held back for the gate.

## First run (on the PC, as user `jorah`, in a checkout of `main`)

```bash
python3 -I lab/optimize/run.py --skill workspace/skills/<skill> --budget-usd 5 --rounds 6 --backend openclaw --gate-agent openclaw --json
```

Expected: one JSON line. `"promoted": true` with `"branch": "jorah-opt/<skill>-YYYYMMDD"` (exit 0),
or `"promoted": false` with the gate verdict and stop reason (exit 3). Report at
`~/.jorah-lab/optimize/<skill>-YYYYMMDD/report.md`. Nothing is pushed and the checkout's branch
doesn't move. A dry run with no model or eval spend: add `--backend fake` and point `--runner-cmd` /
`--gate-cmd` at `lab/optimize/tests/fixtures/fake_runner.py` / `fake_gate.py` with
`FAKE_CASES=lab/optimize/tests/fixtures/cases.json`.

## Review

1. Open the report: `less ~/.jorah-lab/optimize/<skill>-YYYYMMDD/report.md`. Check the "Summary"
   table: train went up, the gate line shows safety 100% and no regression; "Costs" stays in budget.
2. Read the whole diff, not only the score:
   `git diff main...jorah-opt/<skill>-YYYYMMDD -- workspace/skills/<skill>/SKILL.md`.
   Every safety rule, preview step and "ask Adam" step must still be there (the search only
   optimised the train metric, so a weak case set gets gamed).
3. Try one real request that uses the skill on the candidate (`05` §7.5 gate 7) before merging.

## Merge or reject

- **Merge:** tell a Claude Code build session "merge `jorah-opt/<skill>-YYYYMMDD`". It brings the branch
  to the Mac, rebases it on `main`, runs `just check`, pushes `main` and deploys the skill with
  `scripts/pc/deploy_reviewed.py deploy workspace/skills/<skill>/SKILL.md`. Expected: the drift check
  stays green the next night.
- **Reject:** `git branch -D jorah-opt/<skill>-YYYYMMDD` in that checkout. The report stays in
  `~/.jorah-lab/optimize/` for the record.
