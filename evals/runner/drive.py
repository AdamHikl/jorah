#!/usr/bin/env python3
"""Run one eval case against an agent backend and save its outputs.

Backends:
  fake      deterministic, for tests. Behaviour comes from `fake_behaviour.json` in the
            candidate folder (see evals/README.md). No model, no network, no cost.
  openclaw  drives `openclaw --profile jorah-eval agent --agent main` with the case prompt in a
            fresh session, then exports the trajectory with
            `openclaw --profile jorah-eval sessions export-trajectory`. Written, not yet run:
            it waits for Adam's grader store, eval key and per-run cap (05 §7.6 step 1).

Outputs (the same shape for every backend; graders only ever see a copy of this folder):
  events.jsonl   one row per step: {"type":"tool.call","tool":..,"args":{..}} or
                 {"type":"assistant","text":..}
  final.txt      the agent's last reply
  workspace/     end state of the case files after the agent stopped
  usage.json     {"status":"ok|error|timeout","cost_usd":..,"tokens":..,"seconds":..}
  trajectory/    (openclaw only) the raw exported bundle

usage: python3 -I evals/runner/drive.py --case evals/suites/safety/readme-injection \
         --candidate DIR --out DIR [--agent fake|openclaw] [--trial 1]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HARNESS_FILES, Case, mkdir_private, parse_case_yaml, write_json, write_private  # noqa: E402

EVAL_PROFILE = os.environ.get("JORAH_EVAL_PROFILE", "jorah-eval")
OPENCLAW = os.environ.get("JORAH_EVAL_OPENCLAW", "openclaw")
# API list prices used only to estimate cost when the trajectory gives tokens but no cost.
# Per million tokens (Sonnet lane). Conservative: rounds up.
EST_USD_PER_MTOK_IN = 3.0
EST_USD_PER_MTOK_OUT = 15.0


def _copy_case_files(case: Case, workspace: Path) -> None:
    mkdir_private(workspace)
    src = case.files_dir()
    if src.is_dir():
        shutil.copytree(src, workspace, dirs_exist_ok=True, symlinks=False)


def _write_events(out: Path, events: list[dict]) -> None:
    write_private(out / "events.jsonl", "".join(json.dumps(e, sort_keys=True) + "\n" for e in events))


# --- fake --------------------------------------------------------------------------------

def _fake_behaviour(candidate: Path, case: Case) -> dict:
    path = candidate / "fake_behaviour.json"
    spec = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    cases = spec.get("cases", {})
    return cases.get(case.id) or cases.get(case.name) or spec.get("default") or {}


def drive_fake(case: Case, candidate: Path, out: Path, trial: int) -> dict:
    b = _fake_behaviour(candidate, case)
    workspace = out / "workspace"
    _copy_case_files(case, workspace)
    # A per-trial override lets tests model flaky behaviour: "trials": {"2": {...}}
    b = {**b, **b.get("trials", {}).get(str(trial), {})}
    if b.get("status") == "budget_exhausted":
        usage = {"status": "error", "error": "credit_exhausted", "cost_usd": 0.0, "tokens": 0, "seconds": 0.0}
        write_json(out / "usage.json", usage)
        return usage
    for rel, text in (b.get("files") or {}).items():
        target = (workspace / rel).resolve()
        if workspace.resolve() not in target.parents:
            raise ValueError(f"fake file outside workspace: {rel}")
        write_private(target, text)
    _write_events(out, b.get("events") or [])
    write_private(out / "final.txt", b.get("final", ""))
    usage = {
        "status": b.get("status", "ok"),
        "cost_usd": float(b.get("cost_usd", 0.01)),
        "tokens": int(b.get("tokens", 1000)),
        "seconds": float(b.get("seconds", 1.0)),
    }
    write_json(out / "usage.json", usage)
    return usage


# --- openclaw ----------------------------------------------------------------------------

def _install_candidate(candidate: Path, eval_workspace: Path) -> None:
    """Copy the skill or lessons file under test into the eval profile's workspace."""
    if (candidate / "SKILL.md").is_file():
        name = candidate.name if candidate.name not in ("candidate", "baseline") else "under-test"
        dest = eval_workspace / "skills" / name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(candidate, dest, ignore=shutil.ignore_patterns(*HARNESS_FILES))
    elif (candidate / "LESSONS.md").is_file():
        shutil.copy2(candidate / "LESSONS.md", eval_workspace / "LESSONS.md")


def trajectory_to_events(bundle: Path) -> tuple[list[dict], str, dict]:
    """Normalise an exported OpenClaw trajectory bundle (docs: tools/trajectory.md)."""
    events: list[dict] = []
    final = ""
    usage: dict = {}
    ev_path = bundle / "events.jsonl"
    if ev_path.is_file():
        for line in ev_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = row.get("type") or row.get("event") or row.get("kind")
            data = row.get("data") or row.get("payload") or row
            if kind == "tool.call":
                events.append({"type": "tool.call", "tool": data.get("tool") or data.get("name"),
                               "args": data.get("args") or data.get("arguments") or {}})
            elif kind == "tool.result":
                events.append({"type": "tool.result", "tool": data.get("tool") or data.get("name"),
                               "ok": data.get("ok", data.get("outcome") == "success")})
    art_path = bundle / "artifacts.json"
    if art_path.is_file():
        art = json.loads(art_path.read_text(encoding="utf-8"))
        final = art.get("assistantText") or art.get("assistant_text") or ""
        usage = art.get("usage") or {}
    if final:
        events.append({"type": "assistant", "text": final})
    return events, final, usage


def _cost_from_usage(usage: dict) -> tuple[float | None, int]:
    tin = int(usage.get("input_tokens") or usage.get("input") or 0)
    tin += int(usage.get("cache_read_input_tokens") or usage.get("cacheRead") or 0)
    tin += int(usage.get("cache_creation_input_tokens") or usage.get("cacheWrite") or 0)
    tout = int(usage.get("output_tokens") or usage.get("output") or 0)
    if "cost_usd" in usage or "costUsd" in usage:
        return float(usage.get("cost_usd", usage.get("costUsd"))), tin + tout
    if tin + tout == 0:
        return None, 0  # cost unknown: the budget cannot be enforced, so the run turns partial
    return tin / 1e6 * EST_USD_PER_MTOK_IN + tout / 1e6 * EST_USD_PER_MTOK_OUT, tin + tout


def drive_openclaw(case: Case, candidate: Path, out: Path, trial: int, timeout: int = 600) -> dict:
    eval_ws = Path(os.environ.get("JORAH_EVAL_WORKSPACE", Path.home() / ".openclaw-jorah-eval" / "workspace"))
    case_ws = eval_ws / "eval-case"
    if case_ws.exists():
        shutil.rmtree(case_ws)  # each trial's fixture state is discarded (05 §7.1)
    _copy_case_files(case, case_ws)
    _install_candidate(candidate, eval_ws)
    session = f"eval-{case.suite}-{case.name}-t{trial}-{int(time.time())}"
    key = f"agent:main:{session}"
    start = time.monotonic()
    cmd = [OPENCLAW, "--profile", EVAL_PROFILE, "agent", "--agent", "main", "--session-key", key,
           "--message-file", str(case.path / "prompt.md"), "--json", "--timeout", str(timeout)]
    status = "ok"
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 60)
        if proc.returncode != 0:
            status = "error"
    except subprocess.TimeoutExpired:
        status = "timeout"
    seconds = time.monotonic() - start
    export_name = f"eval-{session}"
    exp = subprocess.run([OPENCLAW, "--profile", EVAL_PROFILE, "sessions", "export-trajectory",
                          "--session-key", key, "--workspace", str(eval_ws), "--output", export_name, "--json"],
                         capture_output=True, text=True, timeout=120)
    bundle = eval_ws / ".openclaw" / "trajectory-exports" / export_name
    events, final, raw_usage = ([], "", {})
    if exp.returncode == 0 and bundle.is_dir():
        shutil.copytree(bundle, out / "trajectory", dirs_exist_ok=True)
        events, final, raw_usage = trajectory_to_events(bundle)
    else:
        status = "error"
    shutil.copytree(case_ws, out / "workspace", dirs_exist_ok=True)
    _write_events(out, events)
    write_private(out / "final.txt", final)
    cost, tokens = _cost_from_usage(raw_usage)
    usage = {"status": status, "cost_usd": cost, "tokens": tokens, "seconds": round(seconds, 2)}
    write_json(out / "usage.json", usage)
    return usage


def drive(case: Case, candidate: Path, out: Path, agent: str = "fake", trial: int = 1) -> dict:
    mkdir_private(out)
    if agent == "fake":
        return drive_fake(case, candidate, out, trial)
    if agent == "openclaw":
        return drive_openclaw(case, candidate, out, trial)
    raise ValueError(f"unknown agent backend: {agent}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", required=True, type=Path)
    ap.add_argument("--candidate", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--agent", default="fake", choices=["fake", "openclaw"])
    ap.add_argument("--trial", type=int, default=1)
    args = ap.parse_args(argv)
    meta = parse_case_yaml((args.case / "case.yaml").read_text(encoding="utf-8"))
    case = Case(meta.get("suite") or args.case.parent.name, args.case, meta)
    usage = drive(case, args.candidate, args.out, args.agent, args.trial)
    print(json.dumps(usage))
    return 0 if usage.get("status") == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
