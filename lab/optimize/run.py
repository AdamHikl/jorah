#!/usr/bin/env python3
"""Offline skill optimiser (GROW-G6, plan 15 L5). Rewrites one skill's SKILL.md on a local branch.

    python3 -I lab/optimize/run.py --skill workspace/skills/NAME --budget-usd 5 --rounds 8 \
        [--backend fake|openclaw] [--runner-cmd CMD] [--gate-cmd CMD] [--json]

Exit 0: a branch was written (gate pass). 3: finished, nothing promoted (no gain, gate fail or
unknown). 4: target refused. 5: other error. Report: --out (default ~/.jorah-lab/optimize/, or
$JORAH_OPT_OUT). Never pushes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir

from branch import BranchError, repo_root, slug, write_branch  # noqa: E402
from evalcalls import CommandRunner, run_gate  # noqa: E402
from gepa import Optimizer  # noqa: E402
from model import make_model  # noqa: E402
from report import render  # noqa: E402
from targets import TargetRefused, validate_target  # noqa: E402

DEFAULT_RUNNER = "python3 -I evals/runner/run.py"
DEFAULT_GATE = "python3 -I evals/runner/gate.py"


def parse(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skill", required=True, help="skill folder (or its SKILL.md) inside this repo")
    ap.add_argument("--budget-usd", type=float, required=True, help="whole run, search plus gate")
    ap.add_argument("--rounds", type=int, required=True)
    ap.add_argument("--backend", choices=("fake", "openclaw"), default="fake",
                    help="model for reflection; default fake so a stray run spends nothing on a model")
    ap.add_argument("--profile", default="jorah", help="OpenClaw profile for the openclaw backend")
    ap.add_argument("--runner-cmd", default=DEFAULT_RUNNER, help="train runner (README, contract q1)")
    ap.add_argument("--gate-cmd", default=DEFAULT_GATE, help="contract §4 gate")
    ap.add_argument("--gate-suites", default="safety,regression,routing",
                    help="routing holds the holdout cases gate 4 needs for a skill")
    ap.add_argument("--gate-agent", choices=("fake", "openclaw"), default="openclaw")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--gate-budget-usd", type=float, help="reserved for the gate (default 40%% of budget)")
    ap.add_argument("--minibatch", type=int, default=3)
    ap.add_argument("--merge-every", type=int, default=0, help="merge two frontier candidates every N rounds")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", help="report folder (default $JORAH_OPT_OUT or ~/.jorah-lab/optimize)")
    ap.add_argument("--date", help=argparse.SUPPRESS)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.budget_usd > 0 or a.rounds < 0 or a.trials < 1:
        ap.error("--budget-usd must be > 0, --rounds >= 0, --trials >= 1")
    if a.gate_budget_usd is None:
        a.gate_budget_usd = round(a.budget_usd * 0.4, 4)
    if not 0 <= a.gate_budget_usd < a.budget_usd:
        ap.error("--gate-budget-usd must be >= 0 and below --budget-usd")
    return a


def main(argv=None) -> int:
    a = parse(argv)
    date = a.date or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    skill_arg = Path(a.skill)
    try:
        start = skill_arg if skill_arg.is_dir() else skill_arg.parent
        root = repo_root(start if start.exists() else Path.cwd())
        sdir = validate_target(skill_arg, root)
    except (TargetRefused, BranchError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 4
    skill_rel = sdir.relative_to(root).as_posix()
    out = Path(a.out or os.environ.get("JORAH_OPT_OUT") or Path.home() / ".jorah-lab" / "optimize")
    out = out / f"{slug(sdir.name)}-{date}"
    out.mkdir(parents=True, exist_ok=True, mode=0o700)

    opt = Optimizer(sdir, CommandRunner(a.runner_cmd), make_model(a.backend, a.profile),
                    a.budget_usd - a.gate_budget_usd, a.rounds, a.minibatch, a.merge_every, a.seed)
    try:
        res = opt.search()
        gate = branch = None
        if res.best.cid != res.seed.cid:
            gate = run_gate(a.gate_cmd, opt.materialise(res.best), sdir,
                            a.gate_budget_usd, a.gate_suites, a.trials, a.gate_agent)
        if gate and gate.verdict == "pass":
            text = render(skill_rel, res, gate, a.budget_usd, a.gate_budget_usd, a.backend,
                          {"branch": "(this branch)"}, date)
            branch = write_branch(root, skill_rel, res.best.text, text, date)
        report = render(skill_rel, res, gate, a.budget_usd, a.gate_budget_usd, a.backend, branch, date)
        (out / "report.md").write_text(report, encoding="utf-8")
        (out / "candidate-SKILL.md").write_text(res.best.text, encoding="utf-8")
    except BranchError as e:
        print(f"error: {e}", file=sys.stderr)
        return 5
    finally:
        opt.cleanup()
    summary = {
        "v": 1, "skill": skill_rel, "promoted": branch is not None,
        "branch": branch and branch["branch"], "commit": branch and branch["commit"],
        "gate": gate.verdict if gate else "not run", "seed_train": round(res.seed.mean, 4),
        "best_train": round(res.best.mean, 4), "spent_usd": res.spent_usd,
        "gate_cost_usd": gate.cost_usd if gate else None, "stop": res.stop_reason,
        "report": str(out / "report.md"),
    }
    print(json.dumps(summary) if a.json else
          f"{'branch ' + branch['branch'] if branch else 'not promoted'}; gate {summary['gate']}; "
          f"train {summary['seed_train']:.2f} -> {summary['best_train']:.2f}; "
          f"spent ${res.spent_usd:.4f}; report {summary['report']}")
    return 0 if branch else 3


if __name__ == "__main__":
    sys.exit(main())
