#!/usr/bin/env python3
"""Score a memory recall run from raw `openclaw memory search --json` output.

Input (written by scripts/dev/memory-eval.sh):
  <run>/status.json   `memory status --deep --json --agent memeval`
  <run>/results.jsonl one line per search: {"id", "rep", "ms", "exit", "out"}
                      rep 0 is the warm-up and is not scored or timed.
Output: a JSON summary on stdout with no memory text, only ids, ranks and numbers.

A search that failed, returned no JSON, or carried `stale`/`warning` makes the
run `invalid` (never scored as 0). Run B ("local") is also invalid unless the
status shows the vector index ready.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

TOP_K = 5


def load_questions(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def anchor_line(corpus: Path, rel: str, anchor: str) -> int:
    """1-based line of the only line in corpus/rel containing anchor."""
    lines = (corpus / rel).read_text(encoding="utf-8").splitlines()
    found = [i for i, text in enumerate(lines, 1) if anchor in text]
    if len(found) != 1:
        raise ValueError(f"anchor must match exactly one line in {rel}, matched {len(found)}")
    return found[0]


def is_hit(result: dict, rel: str, line: int, anchor: str) -> bool:
    if result.get("path") != rel:
        return False
    start, end = result.get("startLine"), result.get("endLine")
    if isinstance(start, int) and isinstance(end, int) and start <= line <= end:
        return True
    return anchor in (result.get("snippet") or "")


def rank(results: list[dict], rel: str, line: int, anchor: str) -> int | None:
    """1-based rank of the first hit within TOP_K, or None."""
    for i, result in enumerate(results[:TOP_K], 1):
        if is_hit(result, rel, line, anchor):
            return i
    return None


def percentile(values: list[float], pct: float) -> float | None:
    """Nearest-rank percentile; None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    k = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[k - 1]


def search_problem(record: dict) -> str | None:
    """Why a search record can't be scored, or None if it can."""
    if record.get("exit") != 0:
        return "search exited non-zero"
    try:
        out = json.loads(record.get("out") or "")
    except json.JSONDecodeError:
        return "search output is not JSON"
    if not isinstance(out, dict) or not isinstance(out.get("results"), list):
        return "search output has no results list"
    if out.get("stale") or out.get("warning"):
        return "search result is stale or carries a warning"
    return None


def status_problem(status: object, mode: str) -> str | None:
    """Why the index isn't ready for this mode, or None if it is."""
    entries = status if isinstance(status, list) else [status]
    entry = next((e for e in entries if isinstance(e, dict) and e.get("agentId") == "memeval"), None)
    if entry is None:
        return "no status for agent memeval"
    st = entry.get("status") or {}
    if st.get("dirty"):
        return "index is dirty"
    if not (isinstance(st.get("files"), int) and st["files"] > 0 and isinstance(st.get("chunks"), int) and st["chunks"] > 0):
        return "index is empty"
    if st.get("provider") != mode:
        return f"provider is {st.get('provider')!r}, expected {mode!r}"
    custom = st.get("custom") or {}
    if (custom.get("indexIdentity") or {}).get("status") != "valid":
        return "index identity is not valid"
    if mode != "none":
        vector = st.get("vector") or {}
        if not (vector.get("available") and vector.get("semanticAvailable")):
            return "vector search is not available"
        if (vector.get("index") or {}).get("state") != "complete":
            return "vector index is not complete"
        if custom.get("searchMode") == "fts-only":
            return "search mode is fts-only"
        if not (entry.get("embeddingProbe") or {}).get("ok"):
            return "embedding probe failed"
    return None


def summarize(questions: list[dict], corpus: Path, records: list[dict], status: object, mode: str) -> dict:
    problems: list[str] = []
    sp = status_problem(status, mode)
    if sp:
        problems.append(f"status: {sp}")
    by_q: dict[int, list[dict]] = {}
    for rec in records:
        by_q.setdefault(rec["id"], []).append(rec)

    per_q, timings = [], []
    for q in questions:
        line = anchor_line(corpus, q["path"], q["anchor"])
        reps = sorted((r for r in by_q.get(q["id"], []) if r.get("rep", 0) > 0), key=lambda r: r["rep"])
        if not reps:
            problems.append(f"q{q['id']}: no scored searches")
            per_q.append({"id": q["id"], "kind": q["kind"], "rank": None})
            continue
        ranks = []
        for rec in reps:
            why = search_problem(rec)
            if why:
                problems.append(f"q{q['id']} rep {rec['rep']}: {why}")
                continue
            ranks.append(rank(json.loads(rec["out"])["results"], q["path"], line, q["anchor"]))
            timings.append(float(rec["ms"]))
        if len(set(ranks)) > 1:
            problems.append(f"q{q['id']}: rank differs between repeats {ranks}")
        per_q.append({"id": q["id"], "kind": q["kind"], "rank": ranks[0] if ranks else None})

    kinds = sorted({q["kind"] for q in questions})
    summary = {
        "mode": mode,
        "valid": not problems,
        "problems": problems,
        "questions": len(questions),
        "hit_at_1": sum(1 for p in per_q if p["rank"] == 1),
        "hit_at_5": sum(1 for p in per_q if p["rank"] is not None),
        "by_kind": {
            k: {
                "n": sum(1 for p in per_q if p["kind"] == k),
                "hit_at_5": sum(1 for p in per_q if p["kind"] == k and p["rank"] is not None),
            }
            for k in kinds
        },
        "per_question": per_q,
        "timings_ms": {
            "n": len(timings),
            "p50": percentile(timings, 50),
            "p95": percentile(timings, 95),
            "max": max(timings) if timings else None,
        },
    }
    if problems:
        # A broken run is unknown, never 0.
        summary["hit_at_1"] = summary["hit_at_5"] = None
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--questions", type=Path, required=True)
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--run", type=Path, required=True, help="run directory from memory-eval.sh")
    ap.add_argument("--mode", choices=["none", "local"], required=True)
    args = ap.parse_args(argv)
    questions = load_questions(args.questions)
    records = [json.loads(l) for l in (args.run / "results.jsonl").read_text(encoding="utf-8").splitlines() if l]
    status = json.loads((args.run / "status.json").read_text(encoding="utf-8"))
    summary = summarize(questions, args.corpus, records, status, args.mode)
    json.dump(summary, sys.stdout, indent=2)
    print()
    return 0 if summary["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
