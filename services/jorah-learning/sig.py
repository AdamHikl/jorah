"""Reading signals.jsonl (contract jorah-learning-v1 §1), written by L1's guard."""
from __future__ import annotations

import common

# Plan §4 condition 1: only these start a change. tool_error counts only when the same tool failed
# in 2 or more sessions.
OUTSIDE = {"correction": ("adam-typed",), "undo": ("adam-typed", "guard"), "check_fail": ("deterministic",)}
QUALIFYING = ("correction", "undo", "check_fail", "tool_error")


def load() -> list[dict]:
    rows, _ = common.read_jsonl(common.signals_path())
    return rows


def day_of(row: dict) -> str:
    return str(row.get("ts", ""))[:10]


def tainted_sessions(rows: list[dict]) -> set[str]:
    """Sessions that held outside text, a spoken turn, cron, hook, subagent or sandboxed traffic,
    on any day. Any row with a non-empty taint, a session_taint row, or a spoken source taints."""
    out = set()
    for r in rows:
        s = r.get("session")
        if not s:
            continue
        if r.get("kind") == "session_taint" or r.get("taint") or r.get("source") == "adam-spoken":
            out.add(s)
    return out


def tool_failure_sessions(rows: list[dict]) -> dict[str, set[str]]:
    by_tool: dict[str, set[str]] = {}
    for r in rows:
        if r.get("kind") == "tool_error" and r.get("ref") and r.get("session"):
            by_tool.setdefault(str(r["ref"]), set()).add(r["session"])
    return by_tool


def session_ref(rows: list[dict], session: str, turns=None) -> dict:
    """What adapter.read_session needs for one signal session (contract amendments 2026-12-05):
    `session_id`, the OpenClaw sessionId L1 pinned (its `session_id` field, written only when the
    guard knew it; `session` alone may be the key), `key` (`session_key`), and `at`, the `ts` of the
    cited rows (those of `turns` when given, else all the session's rows). Rows that disagree on
    the id or the key give None for it, so the reader fails closed."""
    ids, keys, at = set(), set(), []
    for r in rows:
        if r.get("session") != session:
            continue
        if isinstance(r.get("session_id"), str) and r["session_id"]:
            ids.add(r["session_id"])
        if isinstance(r.get("session_key"), str) and r["session_key"]:
            keys.add(r["session_key"])
        if (turns is None or r.get("turn") in turns) and r.get("ts"):
            at.append(str(r["ts"]))
    return {"session_id": next(iter(ids)) if len(ids) == 1 else None,
            "key": next(iter(keys)) if len(keys) == 1 else None, "at": sorted(set(at))}


def find(rows: list[dict], session: str, turn: str) -> list[dict]:
    return [r for r in rows if r.get("session") == session and r.get("turn") == turn]


def is_outside(row: dict, rows: list[dict]) -> bool:
    kind = row.get("kind")
    if kind in OUTSIDE:
        return row.get("source") in OUTSIDE[kind]
    if kind == "tool_error" and row.get("ref"):
        return len(tool_failure_sessions(rows).get(str(row["ref"]), set())) >= 2
    return False


def unlearn_requests(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("kind") == "unlearn_request" and r.get("ref")]


def request_key(row: dict) -> str:
    return f"{row.get('ts')}|{row.get('ref')}"
