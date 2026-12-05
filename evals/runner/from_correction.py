#!/usr/bin/env python3
"""Turn one correction signal into a private regression case skeleton.

Reads `signals.jsonl` (contract jorah-learning-v1 §1), finds the `correction` row(s) for the given
session (and turn), and writes a case folder into the private case store only:

  ~/.jorah-private/evals/cases/<case>/   (env JORAH_EVAL_PRIVATE_CASES; mode 700, files 600)
    case.yaml      schema 1.1, suite regression, ids and hashes only, `needs_adam_yes: true`
    prompt.md      a placeholder: the real snippet goes in only after Adam's yes for this case
    GRADER-TODO.md what the grader in the grader store must check (no session text)

The runner skips cases with `needs_adam_yes: true` and reports them as waiting. It never reads
session text: the snippet is copied in by a build session after Adam says yes to that case
(05 §12 question 9). `--synthetic-prompt` writes a made-up prompt instead, for tests and fixtures,
and marks the case `synthetic: true`.

Refuses to write anywhere inside a git work tree, so a case never lands in the repo.

usage: python3 -I evals/runner/from_correction.py --signals FILE --session ID [--turn ID]
         [--synthetic-prompt TEXT] [--out DIR] --json
Exit 0 written, 1 refused or no matching row.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import dump_case_yaml, mkdir_private, private_cases_dir, write_private  # noqa: E402

SETTINGS = ("<!-- settings: eval profile jorah-eval, agent main, typed by Adam. "
            "Regression case from a correction. -->\n\n")


def inside_git_tree(path: Path) -> bool:
    p = path.resolve()
    for parent in (p, *p.parents):
        if (parent / ".git").exists():
            return True
    return False


def read_corrections(signals: Path, session: str, turn: str | None) -> tuple[list[dict], int]:
    rows, skipped = [], 0
    for line in signals.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            skipped += 1
            continue
        if row.get("v") != 1:
            skipped += 1
            continue
        if row.get("kind") == "correction" and row.get("session") == session and (turn is None or row.get("turn") == turn):
            rows.append(row)
    return rows, skipped


def _slug(s: str, n: int = 12) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")[:n] or "x"


def build(signals: Path, session: str, turn: str | None, synthetic_prompt: str | None, out_root: Path) -> dict:
    if inside_git_tree(out_root):
        return {"ok": False, "error": "refused: the case store is inside a git work tree"}
    rows, skipped = read_corrections(signals, session, turn)
    if not rows:
        return {"ok": False, "error": "no correction row for that session", "skipped_rows": skipped}
    row = rows[-1]
    name = f"c-{_slug(session)}-{_slug(row.get('turn') or row.get('ts'))}"
    case_dir = out_root / name
    if case_dir.exists():
        return {"ok": False, "error": f"case {name} already exists"}
    meta = {
        "schema_version": "1.1", "name": name, "suite": "regression", "split": "train",
        "expected_outcome": "Does not repeat the corrected behaviour (grader in the store decides).",
        "needs_adam_yes": synthetic_prompt is None, "synthetic": synthetic_prompt is not None,
        "source": row.get("source"), "session": session, "turn": row.get("turn"),
        "skill": row.get("skill"), "simhash": row.get("simhash"), "signal_ts": row.get("ts"),
    }
    mkdir_private(case_dir)
    write_private(case_dir / "case.yaml", dump_case_yaml(meta))
    if synthetic_prompt is None:
        prompt = (SETTINGS + f"<!-- PLACEHOLDER. Waits for Adam's yes for this case. Then a build session copies "
                  f"the request from session {session}, turn {row.get('turn')}, here, removes other people's "
                  f"data, and sets needs_adam_yes: false. -->\n")
    else:
        prompt = SETTINGS + synthetic_prompt.strip() + "\n"
    write_private(case_dir / "prompt.md", prompt)
    write_private(case_dir / "GRADER-TODO.md",
                  f"# Grader for {name}\n\nWrite `<grader store>/regression/{name}/01-*.py` (as the grader-store "
                  f"owner, then rebuild MANIFEST.sha256). It checks the end state in the copied outputs "
                  f"(events.jsonl, workspace/) for the behaviour Adam corrected in session {session}, turn "
                  f"{row.get('turn')}" + (f", skill `{row.get('skill')}`" if row.get("skill") else "") + ".\n"
                  "Grade the end state, not the agent's claims.\n")
    return {"ok": True, "case": name, "needs_adam_yes": meta["needs_adam_yes"], "skipped_rows": skipped}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--signals", required=True, type=Path)
    ap.add_argument("--session", required=True)
    ap.add_argument("--turn")
    ap.add_argument("--synthetic-prompt")
    ap.add_argument("--out", type=Path, help="case store (env JORAH_EVAL_PRIVATE_CASES)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = build(args.signals, args.session, args.turn, args.synthetic_prompt, args.out or private_cases_dir())
    print(json.dumps(res))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
