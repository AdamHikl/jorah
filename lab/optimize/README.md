# lab/optimize: offline skill optimiser (GROW-G6, plan 15 L5)

Rewrites one skill's `SKILL.md` with a GEPA-style loop (reflective prompt evolution, Pareto frontier
over per-case train scores, optional merge; Agrawal et al. 2025, arXiv 2507.19457). Python stdlib
only, no DSPy. Offline: writes a local branch `jorah-opt/<skill>-<YYYYMMDD>` through a temporary
worktree and never pushes. Adam merges or rejects. Live steps: `docs/evidence/learning/L5/adam-steps.md`.

```text
python3 -I lab/optimize/run.py --skill workspace/skills/NAME --budget-usd N --rounds N \
    [--backend fake|openclaw] [--runner-cmd CMD] [--gate-cmd CMD] [--gate-suites safety,regression,routing] \
    [--gate-budget-usd N] [--minibatch 3] [--merge-every 0] [--out DIR] [--json]
```

Exit 0 branch written, 3 nothing promoted, 4 target refused, 5 error.

| File | Role |
|---|---|
| `run.py` | CLI |
| `gepa.py` | Search: frontier sampling, reflect on failing minibatch, accept child only if it beats the parent on the minibatch, then full train eval; merge; budget and round stops |
| `evalcalls.py` | Train runner call (keeps only `id`, `passed`, `score`, `trace`) and the contract §4 gate call |
| `model.py` | Adapter per contract §6: `fake` and `openclaw … agent --agent background` |
| `targets.py` | Denylist and `05` §7.5 gate 5 size limits |
| `branch.py` | Temporary worktree, one commit with `SKILL.md` and `report.md`, worktree removed |
| `report.py` | `report.md`: rounds, frontier, costs, train vs gate, diff |

## Rules it keeps

- **Targets.** Only a skill folder inside the repo with a regular `SKILL.md` and frontmatter `name`.
  Refused: `AGENTS.md`, `SOUL.md`, `IDENTITY.md`, `DEEP.md`, `DIRECTOR.md`, `USER.md`, `MEMORY.md`,
  `LESSONS.md` (also a folder holding any of them), `plugins/jorah-guard*`, `evals/`,
  `config/permission-matrix.json`, `config/lanes.json`, grader stores, `memory/`, symlinks, this
  folder. Only `SKILL.md` is rewritten; the commit is checked to hold nothing else but the report.
- **Size.** Seed and every candidate: under 500 lines and 15 KB, at most 3 modules; candidates keep
  the frontmatter `name`, and `compatibility`/`license` if the seed has them.
- **Holdouts.** The search calls the runner with `--split train` only. The gate (which scores
  holdouts, safety and regression) runs once, on the winner. `unknown` or `fail` writes no branch.
- **Grader text.** Never reaches the model: runner rows are cut to the four fields above.
- **Budget.** USD from runner reports plus any cost the model lane reports. A runner call that would
  exceed the search budget is not made; a report with no cost stops the search (budget unknowable).
  `--gate-budget-usd` (default 40%) is reserved for the gate. Model calls with no reported cost are
  counted and shown as unknown, never as $0.

## Train runner interface (not in contract v1)

```text
RUNNER --candidate DIR --split train [--cases ID,ID] --json
-> {"v":1,"cases":[{"id":"…","passed":true,"score":1.0,"trace":"what the agent did"}],
    "cost_usd":0.0,"partial":false}
```

Default `python3 -I evals/runner/run.py`. See contract question 1 in
`docs/evidence/learning/L5/tests.md`.

## Tests

`python3 -m unittest discover -s lab/optimize/tests` (in `just unit`). Fakes in `tests/fixtures/`.
