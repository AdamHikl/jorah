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


# Taint is judged per conversation (contract amendments 2026-12-07): the span between resets that
# holds the signal. OpenClaw keeps the sessionId across /new, /reset and sessions.reset, so a whole
# session would stay tainted forever after one web lookup.
#   - HARD taints (spoken, sandboxed, or an adam-spoken row) keep the conversation out of reflection,
#     as before.
#   - Any other taint (outside_text, cron, hook, subagent, or a session_taint row naming none) lets
#     its signals be reflected into proposals, which never auto-apply (`tainted_conversation`).
#   - A row without `conv` (written before 2026-12-07, or when the guard didn't know the sessionId)
#     belongs to its session's day: its taint is every taint of that session on that day, and it
#     never auto-applies either.
HARD_TAINTS = {"spoken", "sandboxed"}
CLEAN, TAINTED, EXCLUDED = "clean", "tainted", "excluded"


def conv_of(row: dict) -> str | None:
    c = row.get("conv")
    return c if isinstance(c, str) and c else None


def unit_of(row: dict) -> tuple | None:
    """The conversation a row belongs to: ("conv", session, conv), or ("day", session, day) for a
    row without `conv`."""
    s = row.get("session")
    if not s:
        return None
    c = conv_of(row)
    return ("conv", s, c) if c else ("day", s, day_of(row))


def _row_taints(r: dict) -> set[str]:
    t = {x for x in (r.get("taint") or []) if isinstance(x, str)}
    if r.get("source") == "adam-spoken":
        t.add("spoken")
    if r.get("kind") == "session_taint" and not t:
        t.add("unknown")
    return t


def unit_taints(rows: list[dict]) -> dict[tuple, set[str]]:
    """Taints of every conversation. A ("conv", ...) unit has those of its own rows on any day,
    plus those of its session's rows without `conv` on the days it has rows (the day L1 started
    writing `conv`). A ("day", ...) unit has those of every row of its session that day."""
    by_conv: dict[tuple, set[str]] = {}
    conv_days: dict[tuple, set[str]] = {}
    legacy_day: dict[tuple, set[str]] = {}
    any_day: dict[tuple, set[str]] = {}
    for r in rows:
        u = unit_of(r)
        if u is None:
            continue
        t = _row_taints(r)
        day = (u[1], day_of(r))
        any_day.setdefault(day, set()).update(t)
        if u[0] == "conv":
            by_conv.setdefault(u, set()).update(t)
            conv_days.setdefault(u, set()).add(day_of(r))
        else:
            legacy_day.setdefault(day, set()).update(t)
    out: dict[tuple, set[str]] = {}
    for u, t in by_conv.items():
        out[u] = set(t)
        for d in conv_days[u]:
            out[u] |= legacy_day.get((u[1], d), set())
    for (s, d), t in any_day.items():
        out[("day", s, d)] = set(t)
    return out


def status(row: dict, taints: dict[tuple, set[str]]) -> str:
    """clean, tainted (reflect, never auto-apply) or excluded (never reflected or applied)."""
    u = unit_of(row)
    if u is None:
        return EXCLUDED
    t = taints.get(u, set()) | _row_taints(row)
    if t & HARD_TAINTS:
        return EXCLUDED
    if t or u[0] == "day":
        return TAINTED
    return CLEAN


def evidence_status(rows: list[dict], ev: list[dict]) -> str:
    """The worst status of the conversations a change cites. A cited turn with no signal row of
    the cited kind counts as excluded (it can't be judged)."""
    taints = unit_taints(rows)
    worst = CLEAN
    for e in ev:
        found = [r for r in find(rows, e.get("session"), e.get("turn")) if r.get("kind") == e.get("signal")]
        st = EXCLUDED if not found else max((status(r, taints) for r in found), key=_RANK.get)
        worst = max(worst, st, key=_RANK.get)
    return worst


_RANK = {CLEAN: 0, TAINTED: 1, EXCLUDED: 2}


def reset_anchors(rows: list[dict]) -> dict[tuple, str]:
    """{(session, conv): anchor} from L1's reset rows: the conversation ended, and its archive can
    be opened by the session id plus this transcript entry id. Two different anchors for one
    conversation give none (fail closed)."""
    out: dict[tuple, str] = {}
    bad = set()
    for r in rows:
        if r.get("kind") != "reset" or r.get("source") != "guard":
            continue
        c, a, s = conv_of(r), r.get("anchor"), r.get("session")
        if not (c and s and isinstance(a, str) and a):
            continue
        k = (s, c)
        if k in out and out[k] != a:
            bad.add(k)
        out[k] = a
    for k in bad:
        out.pop(k, None)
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
    spans: dict[str | None, dict] = {}
    for r in rows:
        if r.get("session") != session:
            continue
        if isinstance(r.get("session_id"), str) and r["session_id"]:
            ids.add(r["session_id"])
        if isinstance(r.get("session_key"), str) and r["session_key"]:
            keys.add(r["session_key"])
        if (turns is None or r.get("turn") in turns) and r.get("ts") and r.get("kind") != "reset":
            at.append(str(r["ts"]))
            sp = spans.setdefault(conv_of(r), {"conv": conv_of(r), "at": set(), "turns": set()})
            sp["at"].add(str(r["ts"]))
            if isinstance(r.get("turn"), str) and r["turn"]:
                sp["turns"].add(r["turn"])
    # Amendments 2026-12-07: each cited conversation, with the anchor of its archive when L1 saw it
    # end (a reset row). The reader opens an ended one by session id + anchor, the current one by key.
    anchors = reset_anchors(rows)
    out_spans = [{"conv": c, "anchor": anchors.get((session, c)) if c else None,
                  "at": sorted(sp["at"]), "turns": sorted(sp["turns"])}
                 for c, sp in sorted(spans.items(), key=lambda kv: min(kv[1]["at"]))]
    return {"session_id": next(iter(ids)) if len(ids) == 1 else None,
            "key": next(iter(keys)) if len(keys) == 1 else None, "at": sorted(set(at)), "spans": out_spans}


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
