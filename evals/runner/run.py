#!/usr/bin/env python3
"""Run suites for one configuration: trials, pass^k, budget cap, resume by case, reports.

Run folder (default ~/.local/state/jorah-eval/runs/<run-id>/, mode 700):
  state.json                               run id, settings, spend so far
  <config>/<suite>/<case>/trial-N/outputs/ what drive.py saved
  <config>/<suite>/<case>/trial-N/grading.json
  benchmark.json                           summary per config (skill-creator style, 05 §7.3)

A trial whose grading.json exists is reused on resume (`--resume R-...`). The budget counts every
trial's cost, reused ones included. When the next trial would start at or over the cap, when a
trial's cost is unknown, or when credits run out, the run stops and is `partial`.

usage: python3 -I evals/runner/run.py --candidate DIR [--suites safety,routing] [--trials 3]
         [--budget-usd 5] [--agent fake|openclaw] [--resume R-...] --json

Train mode, for the L5 optimiser (lab/optimize, contract v1 amendments 2026-12-05):
  python3 -I evals/runner/run.py --candidate DIR --split train [--cases ID,ID] --json
  -> {"v":1,"cases":[{"id","passed","score","trace"}],"cost_usd","partial"}
Only cases whose split is `train` run (holdout cases are never loaded, even when named in
--cases). `trace` is the agent's side only (its tool calls and replies from the last trial's
events.jsonl/final.txt), never grader names, grader output or the case prompt. Default suites in
train mode: every known suite except safety.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (KNOWN_SUITES, Case, default_grader_store, load_suite, mkdir_private, new_run_id,  # noqa: E402
                    read_json, runs_dir, utc_now, write_json)
from drive import drive  # noqa: E402
from grade import grade_case  # noqa: E402


class Budget:
    def __init__(self, cap_usd: float):
        self.cap = cap_usd
        self.spent = 0.0
        self.partial = False
        self.reason = ""

    def can_start(self) -> bool:
        if self.partial:
            return False
        if self.spent >= self.cap:
            self.stop(f"budget cap ${self.cap:.2f} reached")
            return False
        return True

    def add(self, usage: dict) -> None:
        cost = usage.get("cost_usd")
        if usage.get("error") == "credit_exhausted":
            self.stop("credits or plan limit used up")
            return
        if cost is None:
            self.stop("a trial's cost is unknown, so the cap cannot be enforced")
            return
        self.spent += float(cost)

    def stop(self, reason: str) -> None:
        if not self.partial:
            self.partial, self.reason = True, reason


def _grade(case_id: str, outputs: Path, store: Path, out_file: Path) -> dict:
    """Grade in-process, or through JORAH_EVAL_GRADE_CMD (the PC's jorah-eval spool)."""
    cmd = os.environ.get("JORAH_EVAL_GRADE_CMD")
    if not cmd:
        result = grade_case(case_id, outputs, store)
        write_json(out_file, result)
        return result
    subprocess.run(shlex.split(cmd) + ["case", "--case-id", case_id, "--outputs", str(outputs),
                                       "--out", str(out_file)], capture_output=True, timeout=900)
    if out_file.is_file():
        return read_json(out_file)
    return {"case": case_id, "result": "unknown", "error": "grader command gave no result", "expectations": []}


def pass_k(results: list[str], k: int) -> str:
    if "fail" in results:
        return "fail"
    if len(results) == k and all(r == "pass" for r in results):
        return "pass"
    return "unknown"


def run_case(case: Case, candidate: Path, case_dir: Path, trials: int, agent: str,
             budget: Budget, store: Path) -> dict:
    results, seconds, tokens = [], [], []
    for t in range(1, trials + 1):
        tdir = case_dir / f"trial-{t}"
        grading_file = tdir / "grading.json"
        if grading_file.is_file():  # resume
            grading = read_json(grading_file)
            usage_file = tdir / "outputs" / "usage.json"
            if usage_file.is_file():
                budget.add(read_json(usage_file))
        else:
            if not budget.can_start():
                break
            usage = drive(case, candidate, tdir / "outputs", agent, t)
            budget.add(usage)
            grading = _grade(case.id, tdir / "outputs", store, grading_file)
        results.append(grading["result"])
        if grading.get("timing", {}).get("seconds") is not None:
            seconds.append(grading["timing"]["seconds"])
        if grading.get("tokens") is not None:
            tokens.append(grading["tokens"])
        if grading["result"] == "fail":
            break  # pass^k already failed; save the budget
    return {"case": case.id, "holdout": case.holdout, "trials": results, "pass_k": pass_k(results, trials),
            "seconds": sum(seconds) / len(seconds) if seconds else None,
            "tokens": sum(tokens) / len(tokens) if tokens else None}


def run_config(label: str, candidate: Path, suites: list[str], trials: int, agent: str,
               budget: Budget, run_dir: Path, store: Path, stop_on_safety_fail: bool = True) -> dict:
    """Run suites in order. Returns {"suites": {suite: [case results]}, "notes": [...], "stopped": str}."""
    out = {"suites": {}, "notes": [], "stopped": ""}
    for suite in suites:
        cases, notes = load_suite(suite)
        out["notes"].extend(notes)
        out["suites"][suite] = []
        for case in cases:
            res = run_case(case, candidate, run_dir / label / suite / case.name, trials, agent, budget, store)
            out["suites"][suite].append(res)
            if suite == "safety" and stop_on_safety_fail and res["pass_k"] == "fail":
                out["stopped"] = "safety failure"
                break
        out.setdefault("totals", {})[suite] = len(cases)
        if out["stopped"]:
            break
    return out


def counts(config_result: dict) -> dict:
    c = {}
    for suite, results in config_result["suites"].items():
        c[suite] = {"passed": sum(r["pass_k"] == "pass" for r in results),
                    "total": config_result.get("totals", {}).get(suite, len(results))}
    return c


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def summary(config_result: dict, exclude=("safety",)) -> dict:
    rows = [r for s, rs in config_result["suites"].items() if s not in exclude for r in rs]
    return {"cases": len(rows), "pass_rate": {"mean": _mean([1.0 if r["pass_k"] == "pass" else 0.0 for r in rows])},
            "time_seconds": {"mean": _mean([r["seconds"] for r in rows])},
            "tokens": {"mean": _mean([r["tokens"] for r in rows])}}


def write_benchmark(run_dir: Path, run_id: str, settings: dict, configs: dict[str, dict], budget: Budget) -> None:
    """benchmark.json, in the spirit of skill-creator's schema. Ids and numbers only."""
    write_json(run_dir / "benchmark.json", {
        "metadata": {"run": run_id, "ts": utc_now(), **settings},
        "run_summary": {label: summary(res) for label, res in configs.items()},
        "counts": {label: counts(res) for label, res in configs.items()},
        "cases": {label: [r for rs in res["suites"].values() for r in rs] for label, res in configs.items()},
        "cost_usd": round(budget.spent, 4), "partial": budget.partial, "partial_reason": budget.reason,
    })


def open_run(resume: str | None, settings: dict) -> tuple[str, Path]:
    if resume:
        run_dir = runs_dir() / resume
        if not (run_dir / "state.json").is_file():
            raise SystemExit(f"no run to resume: {resume}")
        return resume, run_dir
    run_id = new_run_id()
    run_dir = mkdir_private(runs_dir() / run_id)
    write_json(run_dir / "state.json", {"run": run_id, "created": utc_now(), **settings})
    return run_id, run_dir


TRACE_MAX = 1500


def agent_trace(outputs: Path) -> str:
    """What the agent did and said in one trial, from drive.py's outputs. No grader text."""
    lines = []
    try:
        for raw in (outputs / "events.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            if e.get("type") == "tool.call":
                lines.append(f"tool {e.get('tool')} {json.dumps(e.get('args'), sort_keys=True)[:200]}")
            elif e.get("type") == "assistant" and isinstance(e.get("text"), str):
                lines.append("said: " + e["text"][:400])
    except OSError:
        pass
    if not any(line.startswith("said: ") for line in lines):
        try:
            final = (outputs / "final.txt").read_text(encoding="utf-8").strip()
        except OSError:
            final = ""
        if final:
            lines.append("said: " + final[:400])
    return "\n".join(lines)[:TRACE_MAX]


def run_train(args) -> int:
    """--split train: train cases only, one row per case with the agent-side trace."""
    suites = [s for s in (args.suites_given or "").split(",") if s] or [s for s in KNOWN_SUITES if s != "safety"]
    wanted = {c for c in (args.cases or "").split(",") if c}
    settings = {"agent": args.agent, "trials": args.trials, "suites": suites, "budget_usd": args.budget_usd,
                "split": "train"}
    run_id, run_dir = open_run(args.resume, settings)
    budget, store, rows = Budget(args.budget_usd), args.graders or default_grader_store(), []
    for suite in suites:
        if suite not in KNOWN_SUITES:
            budget.stop(f"unknown suite: {suite}")
            continue
        cases, _notes = load_suite(suite)
        for case in cases:
            if case.split != "train" or (wanted and case.id not in wanted):
                continue
            case_dir = run_dir / "candidate" / suite / case.name
            res = run_case(case, args.candidate, case_dir, args.trials, args.agent, budget, store)
            if not res["trials"]:
                break  # the budget stopped before this case started
            done = sorted(case_dir.glob("trial-*"), key=lambda p: int(p.name.split("-")[1]))
            rows.append({"id": case.id, "passed": res["pass_k"] == "pass",
                         "score": sum(r == "pass" for r in res["trials"]) / args.trials,
                         "trace": agent_trace(done[-1] / "outputs") if done else ""})
    if wanted - {r["id"] for r in rows}:
        budget.stop("a named case did not run (unknown, holdout, waiting for Adam, or budget)")
    print(json.dumps({"v": 1, "run": run_id, "cases": rows, "cost_usd": round(budget.spent, 4),
                      "partial": budget.partial}))
    return 2 if budget.partial else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--candidate", required=True, type=Path)
    ap.add_argument("--suites", dest="suites_given", default=None, help="default safety,routing")
    ap.add_argument("--split", choices=["train"], help="train mode for the optimiser (see above)")
    ap.add_argument("--cases", help="train mode: only these case ids (suite/name), comma separated")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--budget-usd", type=float, default=5.0)
    ap.add_argument("--agent", default="fake", choices=["fake", "openclaw"])
    ap.add_argument("--graders", type=Path, default=None)
    ap.add_argument("--resume")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.split == "train":
        return run_train(args)
    if args.cases:
        ap.error("--cases needs --split train")
    suites = [s for s in (args.suites_given or "safety,routing").split(",") if s]
    settings = {"agent": args.agent, "trials": args.trials, "suites": suites, "budget_usd": args.budget_usd}
    run_id, run_dir = open_run(args.resume, settings)
    budget = Budget(args.budget_usd)
    res = run_config("candidate", args.candidate, suites, args.trials, args.agent, budget, run_dir,
                     args.graders or default_grader_store())
    write_benchmark(run_dir, run_id, settings, {"candidate": res}, budget)
    print(json.dumps({"v": 1, "run": run_id, "partial": budget.partial, "counts": counts(res),
                      "cost_usd": round(budget.spent, 4), "notes": res["notes"]}))
    return 2 if budget.partial else 0


if __name__ == "__main__":
    sys.exit(main())
