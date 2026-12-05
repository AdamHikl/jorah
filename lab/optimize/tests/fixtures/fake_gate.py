"""Fake contract §4 gate. Holdouts pass if the candidate has their phrase.

Env: FAKE_CASES, FAKE_GATE_LOG (args), FAKE_GATE_VERDICT to force pass|fail|unknown.
"""
import argparse, json, os, sys
from pathlib import Path

ap = argparse.ArgumentParser()
for f in ("--candidate", "--baseline", "--suites", "--trials", "--budget-usd", "--agent"):
    ap.add_argument(f)
ap.add_argument("--json", action="store_true")
a = ap.parse_args()
if os.environ.get("FAKE_GATE_LOG"):
    with open(os.environ["FAKE_GATE_LOG"], "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
text = (Path(a.candidate) / "SKILL.md").read_text()
hold = [c for c in json.loads(Path(os.environ["FAKE_CASES"]).read_text())["cases"] if c["split"] == "holdout"]
passed = sum(c["needs"] in text for c in hold)
verdict = os.environ.get("FAKE_GATE_VERDICT") or ("pass" if passed == len(hold) else "fail")
print(json.dumps({"v": 1, "verdict": verdict, "partial": False,
                  "counts": {"safety": {"passed": 15, "total": 15}, "holdout": {"passed": passed, "total": len(hold)}},
                  "reasons": [], "cost_usd": 0.05, "run": "R-fake"}))
sys.exit({"pass": 0, "fail": 1}.get(verdict, 2))
