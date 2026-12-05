"""Lessons ledger (contract jorah-learning-v1 §2): append-only JSONL, current state is the fold.

Rows set fields; the fold applies them in order. Fields beyond the contract's example, all written
by L3 only:
  - `pending`: {"op": "edit"|"retire", "text"?, "evidence"} on an active item: a change that waits
    for promotion. `null` clears it.
  - `of`: on `apply` and `undo`, which change was applied or undone (`add`, `edit`, `retire`).
  - `change`: the `A-` id of the applied.jsonl row, on `apply` and `undo`.
  - `mode`, `would`, `reasons`: on `promote` rows (the promoter's decision, enums only).
  - `day`: on reflector rows, the UTC day whose signals produced it.
  - `request`: on `undo`, the key of the unlearn_request signal it answers.

Usage: python3 -I ledger.py show [--json]
"""
from __future__ import annotations

import sys as _sys, pathlib as _pl; _sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))  # -I drops it

import argparse
import json
import re
import sys

import common

OPS = ("add", "upvote", "downvote", "edit", "retire", "promote", "apply", "undo")
SCOPES = ("general", "skill", "fact")
STATUSES = ("inbox", "proposed", "active", "retired", "undone")
BYS = ("reflector", "adam", "promoter", "optimiser")
ID_RE = re.compile(r"^L-\d{4,}$")
CHANGE_RE = re.compile(r"^A-\d{4,}$")


def fold(rows: list[dict]) -> dict[str, dict]:
    items: dict[str, dict] = {}
    for r in rows:
        op, lid = r.get("op"), r.get("id")
        if op not in OPS or not isinstance(lid, str) or not ID_RE.match(lid):
            continue
        if op == "add":
            if lid in items:
                continue
            items[lid] = {"id": lid, "scope": r.get("scope"), "skill": r.get("skill"), "text": r.get("text"),
                          "status": r.get("status", "inbox"), "evidence": list(r.get("evidence") or []),
                          "up": 0, "down": 0, "pending": None, "created": r.get("ts"),
                          "history": [], "decision": None}
            items[lid]["history"].append(_hist(r, items[lid]))
            continue
        it = items.get(lid)
        if it is None:
            continue
        if op == "upvote":
            it["up"] += 1
        elif op == "downvote":
            it["down"] += 1
        for k in ("text", "status", "scope", "skill"):
            if k in r and r[k] is not None:
                it[k] = r[k]
        if "pending" in r:
            it["pending"] = r["pending"]
        if op == "promote":
            it["decision"] = {"mode": r.get("mode"), "would": r.get("would"), "reasons": r.get("reasons") or [],
                              "ts": r.get("ts")}
        if op in ("apply", "undo"):
            it["decision"] = None
        for e in r.get("evidence") or []:
            if e not in it["evidence"]:
                it["evidence"].append(e)
        it["history"].append(_hist(r, it))
    return items


def _hist(r: dict, it: dict) -> dict:
    return {"op": r.get("op"), "ts": r.get("ts"), "status": it["status"], "text": it["text"],
            "of": r.get("of"), "change": r.get("change"), "by": r.get("by")}


def load() -> tuple[list[dict], dict[str, dict]]:
    rows, _ = common.read_jsonl(common.ledger_path())
    return rows, fold(rows)


def next_id(rows: list[dict], prefix: str = "L") -> str:
    n = 0
    key = "id" if prefix == "L" else "change"
    for r in rows:
        v = r.get(key)
        if isinstance(v, str) and v.startswith(prefix + "-"):
            try:
                n = max(n, int(v[2:]))
            except ValueError:
                pass
    return f"{prefix}-{n + 1:04d}"


def next_change_id() -> str:
    rows, _ = common.read_jsonl(common.applied_path())
    lrows, _ = common.read_jsonl(common.ledger_path())
    a = next_id(rows, "A")
    b = next_id(lrows, "A")
    return max(a, b, key=lambda s: int(s[2:]))


def row(op: str, lid: str, by: str, **fields) -> dict:
    assert op in OPS and by in BYS
    r = {"v": common.V, "ts": common.iso(), "op": op, "id": lid, "by": by}
    r.update({k: v for k, v in fields.items()})
    if "status" in r:
        assert r["status"] in STATUSES
    return r


def append(rows: list[dict]) -> None:
    common.append_jsonl(common.ledger_path(), rows)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Show the folded lessons ledger. Env: JORAH_LEARNING_STATE.")
    p.add_argument("cmd", choices=["show"])
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    rows, items = load()
    if a.json:
        print(json.dumps({"v": 1, "items": list(items.values())}, ensure_ascii=False))
    else:
        for it in items.values():
            print(f"{it['id']} {it['status']:<8} {it['scope']:<7} +{it['up']}/-{it['down']} {it['text']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
