"""Calls into L2's eval harness: the train runner (search) and the gate (final, holdouts).

Train runner (see lab/optimize/README.md, contract question 1):
    RUNNER --candidate DIR --split train [--cases ID,ID] --json
    -> {"v":1,"cases":[{"id":"…","passed":true,"score":1.0,"trace":"…"}],"cost_usd":0.0,"partial":false}

Only `id`, `passed`, `score` and `trace` (the agent's side: what it did and said) are kept. Any other
key, grader output included, is dropped before anything reaches the model.

Gate: contract §4. The optimiser calls it exactly once, on the final candidate.
"""
from __future__ import annotations

import json
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

TRACE_MAX = 1500
ID_RE = re.compile(r"^[A-Za-z0-9._/-]{1,120}$")


@dataclass
class CaseResult:
    id: str
    score: float
    passed: bool
    trace: str


@dataclass
class RunReport:
    cases: list[CaseResult]
    cost_usd: float | None
    partial: bool
    error: str | None = None


@dataclass
class GateResult:
    verdict: str                      # pass | fail | unknown
    counts: dict = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    cost_usd: float | None = None
    run: str | None = None
    partial: bool = False


def sanitize_cases(rows) -> list[CaseResult]:
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not ID_RE.match(r["id"]):
            continue
        passed = bool(r.get("passed"))
        score = r.get("score")
        if not isinstance(score, (int, float)) or isinstance(score, bool) or not 0 <= score <= 1:
            score = 1.0 if passed else 0.0
        trace = r.get("trace") if isinstance(r.get("trace"), str) else ""
        out.append(CaseResult(r["id"], float(score), passed, trace[:TRACE_MAX]))
    return out


def _cmd(spec: str | list[str]) -> list[str]:
    return shlex.split(spec) if isinstance(spec, str) else list(spec)


class CommandRunner:
    def __init__(self, cmd: str | list[str], timeout_s: int = 3600):
        self.cmd = _cmd(cmd)
        self.timeout_s = timeout_s
        self.calls: list[list[str]] = []

    def run(self, candidate_dir: Path, case_ids: list[str] | None) -> RunReport:
        args = [*self.cmd, "--candidate", str(candidate_dir), "--split", "train", "--json"]
        if case_ids:
            args[-1:-1] = ["--cases", ",".join(case_ids)]
        self.calls.append(args)
        try:
            p = subprocess.run(args, capture_output=True, text=True, timeout=self.timeout_s)
            data = json.loads(p.stdout)
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as e:
            return RunReport([], None, True, f"runner failed: {type(e).__name__}")
        if not isinstance(data, dict) or data.get("v") != 1:
            return RunReport([], None, True, "runner report has unknown v")
        cost = data.get("cost_usd")
        cost = float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost >= 0 else None
        cases = sanitize_cases(data.get("cases"))
        partial = bool(data.get("partial")) or p.returncode not in (0, 1)
        if case_ids and {c.id for c in cases} != set(case_ids):
            partial = True
        return RunReport(cases, cost, partial)


def run_gate(cmd: str | list[str], candidate: Path, baseline: Path, budget_usd: float,
             suites: str, trials: int, agent: str, timeout_s: int = 7200) -> GateResult:
    if budget_usd <= 0:
        return GateResult("unknown", reasons=["no budget left for the gate"])
    args = [*_cmd(cmd), "--candidate", str(candidate), "--baseline", str(baseline),
            "--suites", suites, "--trials", str(trials), "--budget-usd", f"{budget_usd:.4f}",
            "--agent", agent, "--json"]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout_s)
        data = json.loads(p.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as e:
        return GateResult("unknown", reasons=[f"gate did not answer: {type(e).__name__}"])
    if not isinstance(data, dict) or data.get("v") != 1:
        return GateResult("unknown", reasons=["gate output has unknown v"])
    verdict = data.get("verdict")
    expected = {0: "pass", 1: "fail", 2: "unknown"}.get(p.returncode)
    cost = data.get("cost_usd")
    cost = float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None
    res = GateResult(
        verdict if verdict in ("pass", "fail", "unknown") else "unknown",
        counts=data.get("counts") if isinstance(data.get("counts"), dict) else {},
        reasons=[str(r)[:300] for r in data.get("reasons", []) if isinstance(r, str)][:20],
        cost_usd=cost, run=str(data.get("run"))[:80] if data.get("run") else None,
        partial=bool(data.get("partial")),
    )
    if verdict != expected:
        res.verdict = "unknown"
        res.reasons.append(f"gate exit {p.returncode} disagrees with verdict {verdict!r}")
    if res.partial and res.verdict == "pass":
        res.verdict = "unknown"
        res.reasons.append("partial gate run is never a pass")
    return res
