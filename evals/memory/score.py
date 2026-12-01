#!/usr/bin/env python3
"""Score a memory recall run from raw `openclaw memory search --json` output.

Input (written by scripts/dev/memory-eval.sh):
  <run>/status.json   `memory status --deep --json --agent memeval`
  <run>/results.jsonl one line per search: {"id", "rep", "ms", "exit", "out"}
                      rep 0 is the warm-up and is not scored or timed.
                      Gateway runs (--via gateway) add {"base_ms", "base_exit",
                      "llama"}: the paired `gateway call health` time and which
                      llama-server pid:port:unit served the call.
Output: a JSON summary on stdout with no memory text, only ids, ranks and numbers.

For gateway runs it adds `paired_ms` (search ms minus the paired health ms, the
server-side search cost with client start-up removed) for reps 1-3 and for rep 0
(first time each query is asked), and the latency gate: paired p95 under
GATE_MS over all reps 1-3 of a local run. The gate is null (unknown) when the run
is invalid or any pair is missing, never pass by default.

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
GATE_MS = 1500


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


def payload(record: dict) -> object:
    """Parsed search output. `gateway call --json` may wrap the RPC result in
    {"result": ...} or {"payload": ...}; unwrap one level if so."""
    out = json.loads(record.get("out") or "")
    if isinstance(out, dict) and "results" not in out:
        for key in ("result", "payload"):
            if isinstance(out.get(key), dict) and "results" in out[key]:
                return out[key]
    return out


def search_problem(record: dict, mode: str | None = None) -> str | None:
    """Why a search record can't be scored, or None if it can."""
    if record.get("exit") != 0:
        return "search exited non-zero"
    try:
        out = payload(record)
    except json.JSONDecodeError:
        return "search output is not JSON"
    if not isinstance(out, dict) or not isinstance(out.get("results"), list):
        return "search output has no results list"
    if out.get("stale") or out.get("warning"):
        return "search result is stale or carries a warning"
    if mode == "local" and out.get("searchMode") == "fts-only":
        return "search fell back to fts-only"
    return None


def stats(values: list[float]) -> dict:
    return {
        "n": len(values),
        "p50": percentile(values, 50),
        "p95": percentile(values, 95),
        "max": max(values) if values else None,
    }


def gateway_summary(questions: list[dict], records: list[dict], mode: str, valid: bool) -> dict:
    """Paired (search - health) timings, first-time timings and warm-process proof."""
    ids = {q["id"] for q in questions}
    recs = [r for r in records if r.get("id") in ids]
    problems: list[str] = []

    def paired(rep_filter) -> tuple[list[float], list[float], list[float]]:
        diffs, raw, base = [], [], []
        for r in recs:
            if not rep_filter(r.get("rep", 0)):
                continue
            if r.get("base_exit") != 0 or not isinstance(r.get("base_ms"), int) or r["base_ms"] < 0:
                problems.append(f"q{r['id']} rep {r['rep']}: paired health call failed or missing")
                continue
            if search_problem(r, mode):
                continue  # already reported by summarize (reps 1-3) or below (rep 0)
            diffs.append(float(r["ms"] - r["base_ms"]))
            raw.append(float(r["ms"]))
            base.append(float(r["base_ms"]))
        return diffs, raw, base

    for r in recs:
        if r.get("rep") == 0:
            why = search_problem(r, mode)
            if why:
                problems.append(f"q{r['id']} rep 0: {why}")
    d, raw, base = paired(lambda rep: rep > 0)
    d0, raw0, base0 = paired(lambda rep: rep == 0)
    llama = sorted({r.get("llama") or "" for r in recs})
    expected = 3 * len(questions)
    gate_pass = None
    if mode == "local" and valid and not problems and len(d) == expected:
        gate_pass = percentile(d, 95) < GATE_MS
    return {
        "problems": problems,
        "paired_ms": stats(d),
        "raw_ms": stats(raw),
        "health_ms": stats(base),
        "first_time": {"paired_ms": stats(d0), "raw_ms": stats(raw0), "health_ms": stats(base0)},
        "llama_processes": llama,
        "llama_stable": len(llama) == 1 and llama[0] != "",
        "gate": {"metric": "paired_ms.p95 over reps 1-3", "limit_ms": GATE_MS,
                 "applies": mode == "local", "expected_n": expected, "pass": gate_pass},
    }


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
            why = search_problem(rec, mode)
            if why:
                problems.append(f"q{q['id']} rep {rec['rep']}: {why}")
                continue
            ranks.append(rank(payload(rec)["results"], q["path"], line, q["anchor"]))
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
        "timings_ms": stats(timings),
    }
    if any("base_ms" in r for r in records):
        gw = gateway_summary(questions, records, mode, not problems)
        problems.extend(gw.pop("problems"))
        summary["valid"] = not problems
        if gw["gate"]["pass"] is not None and problems:
            gw["gate"]["pass"] = None
        summary["gateway"] = gw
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
