"""Fake train runner for tests. Scores a candidate by which required phrases its SKILL.md has.

Env: FAKE_CASES (cases.json), FAKE_COST per case (default 0.01), FAKE_RUNNER_LOG (args, one per line),
FAKE_NO_COST=1 to omit cost_usd. Adds a grader-only field the optimiser must drop.
"""
import argparse, json, os, sys
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--candidate", required=True)
ap.add_argument("--split", required=True)
ap.add_argument("--cases")
ap.add_argument("--json", action="store_true")
a = ap.parse_args()
if os.environ.get("FAKE_RUNNER_LOG"):
    with open(os.environ["FAKE_RUNNER_LOG"], "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
cases = [c for c in json.loads(Path(os.environ["FAKE_CASES"]).read_text())["cases"] if c["split"] == a.split]
if a.cases:
    want = a.cases.split(",")
    cases = [c for c in cases if c["id"] in want]
text = (Path(a.candidate) / "SKILL.md").read_text()
cost = float(os.environ.get("FAKE_COST", "0.01"))
rows = []
for c in cases:
    ok = c["needs"] in text
    rows.append({"id": c["id"], "passed": ok, "score": 1.0 if ok else 0.0,
                 "trace": "agent finished" if ok else f"agent skipped a step. hint: {c['hint']}",
                 "grader_note": "GRADER-SECRET-" + c["id"], "expected": "GRADER-EXPECTED"})
out = {"v": 1, "cases": rows, "partial": False}
if not os.environ.get("FAKE_NO_COST"):
    out["cost_usd"] = round(cost * len(rows), 6)
print(json.dumps(out))
