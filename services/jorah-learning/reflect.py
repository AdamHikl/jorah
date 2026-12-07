"""Nightly reflector (plan 15 §3 step 2): proposes small ledger deltas from one day's sessions.

Selection: `main` sessions with a qualifying signal (correction, undo, check_fail, tool_error) on
that UTC day, taint judged per conversation (sig.status). Session text is read in place through OpenClaw (adapter) and
goes only to the model; nothing of it is written to our files. Every delta must cite a session and
turn from the selection whose signal row exists; anything else is dropped and counted.

Usage: python3 -I reflect.py [--date YYYY-MM-DD] [--dry-run] [--json]
Env: JORAH_LEARNING_STATE, JORAH_LEARNING_BACKEND (fake|openclaw), JORAH_PROFILE,
     JORAH_LEARNING_PROMPT (default config/learning-review.prompt.md).
"""
from __future__ import annotations

import sys as _sys, pathlib as _pl; _sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))  # -I drops it

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import adapter
import common
import ledger
import sig

MAX_SESSIONS = 8
MAX_DELTAS = 10


def prompt_path() -> Path:
    return common.env_path("JORAH_LEARNING_PROMPT", common.REPO / "config/learning-review.prompt.md")


def select(rows: list[dict], day: str) -> dict[str, dict[str, str]]:
    """{session: {turn: kind}} for qualifying main signals of that day. Taint is judged per
    conversation (sig.status, amendments 2026-12-07): a conversation with a spoken or sandboxed
    turn is left out; one with outside text, cron, hook or subagent traffic (or a row from before
    `conv`) is reflected, and promote never auto-applies what cites it. `turn` rows (one per Adam
    turn, the metrics' denominator) never select a session: they are not in QUALIFYING."""
    taints = sig.unit_taints(rows)
    out: dict[str, dict[str, str]] = {}
    for r in rows:
        if sig.day_of(r) != day or r.get("agent") != "main" or r.get("kind") not in sig.QUALIFYING:
            continue
        s, t = r.get("session"), r.get("turn")
        if not s or not t or sig.status(r, taints) == sig.EXCLUDED:
            continue
        out.setdefault(s, {})[str(t)] = r["kind"]
    # Most signals first, capped.
    keep = sorted(out, key=lambda s: (-len(out[s]), s))[:MAX_SESSIONS]
    return {s: out[s] for s in keep}


def build_prompt(items: dict[str, dict], texts: dict[str, str], selection: dict[str, dict[str, str]]) -> str:
    led = [{"id": i["id"], "status": i["status"], "scope": i["scope"], "skill": i["skill"], "text": i["text"]}
           for i in items.values() if i["status"] in ("inbox", "proposed", "active")]
    parts = [prompt_path().read_text(encoding="utf-8"), "\n## Ledger\n", json.dumps(led, ensure_ascii=False)]
    for s, turns in selection.items():
        parts.append(f"\n## Session {s}\nSignal turns: {json.dumps(turns)}\n<session-text>\n{texts[s]}\n</session-text>\n")
    return "".join(parts)


def validate(delta, items: dict[str, dict], selection: dict[str, dict[str, str]],
             sigrows: list[dict]) -> tuple[dict | None, str | None]:
    """A clean delta (only known fields), or the reason it is refused."""
    if not isinstance(delta, dict):
        return None, "not_object"
    op = delta.get("op")
    if op not in ("add", "upvote", "downvote", "edit", "retire"):
        return None, "bad_op"
    ev = delta.get("evidence")
    if not isinstance(ev, list) or not ev:
        return None, "no_evidence"
    clean_ev = []
    for e in ev:
        if not isinstance(e, dict):
            return None, "bad_evidence"
        s, t, k = str(e.get("session", "")), str(e.get("turn", "")), e.get("signal")
        if s not in selection:
            return None, "evidence_session_not_selected"
        if t not in selection[s]:
            return None, "evidence_turn_not_signal"
        if k != selection[s][t] or not sig.find(sigrows, s, t):
            return None, "evidence_signal_mismatch"
        clean_ev.append({"session": s, "turn": t, "signal": k})
    out = {"op": op, "evidence": clean_ev}
    if op == "add":
        scope, skill = delta.get("scope"), delta.get("skill")
        if scope not in ledger.SCOPES:
            return None, "bad_scope"
        if scope == "skill":
            if not isinstance(skill, str) or not common.SKILL_NAME.match(skill):
                return None, "bad_skill"
        else:
            skill = None
        out.update(scope=scope, skill=skill)
    else:
        lid = delta.get("id")
        it = items.get(lid) if isinstance(lid, str) else None
        if it is None or it["status"] in ("retired", "undone"):
            return None, "unknown_id"
        out["id"] = lid
    if op in ("add", "edit"):
        problem = common.text_problem(delta.get("text"))
        if problem:
            return None, f"text_{problem}"
        out["text"] = delta["text"].strip()
    return out, None


def to_rows(clean: list[dict], items: dict[str, dict], rows: list[dict], day: str) -> list[dict]:
    """Ledger rows for accepted deltas. Changes to an active lesson wait as `pending`."""
    out: list[dict] = []
    all_rows = list(rows)
    for d in clean:
        if d["op"] == "add":
            lid = ledger.next_id(all_rows + out)
            out.append(ledger.row("add", lid, "reflector", scope=d["scope"], skill=d["skill"], text=d["text"],
                                  evidence=d["evidence"], status="inbox", day=day))
            continue
        it = items[d["id"]]
        if d["op"] in ("upvote", "downvote"):
            out.append(ledger.row(d["op"], d["id"], "reflector", evidence=d["evidence"], status=it["status"], day=day))
        elif it["status"] == "active":
            pending = {"op": d["op"], "evidence": d["evidence"]}
            if d["op"] == "edit":
                pending["text"] = d["text"]
            out.append(ledger.row(d["op"], d["id"], "reflector", evidence=d["evidence"], status="active",
                                  pending=pending, day=day))
        elif d["op"] == "edit":
            out.append(ledger.row("edit", d["id"], "reflector", text=d["text"], evidence=d["evidence"],
                                  status=it["status"], day=day))
        else:  # retire of an inbox/proposed item: nothing live changes
            out.append(ledger.row("retire", d["id"], "reflector", evidence=d["evidence"], status="retired", day=day))
    return out


def already_reflected(day: str) -> bool:
    runs, _ = common.read_jsonl(common.runs_path())
    return any(r.get("step") == "reflect" and r.get("day") == day and r.get("status") == "ok" for r in runs)


def run(day: str | None = None, dry_run: bool = False, force: bool = False) -> dict:
    day = day or (common.now().date() - dt.timedelta(days=1)).isoformat()
    summary = {"step": "reflect", "day": day, "sessions": 0, "unreadable": 0, "deltas": 0, "rejected": {},
               "status": "ok"}
    if already_reflected(day) and not force:
        summary["status"] = "skipped_already_done"
        return summary
    sigrows = sig.load()
    selection = select(sigrows, day)
    texts = {}
    for s in list(selection):
        t = adapter.read_session(s, **sig.session_ref(sigrows, s, set(selection[s])))
        if t is None:
            summary["unreadable"] += 1
            del selection[s]
        else:
            texts[s] = t
    summary["sessions"] = len(selection)
    rows, items = ledger.load()
    if selection:
        reply = adapter.call("reflect", build_prompt(items, texts, selection))
        data = adapter.parse_json_reply(reply)
        if data is None or not isinstance(data.get("deltas"), list):
            summary["status"] = "model_unknown"
        else:
            clean = []
            for d in data["deltas"][:MAX_DELTAS]:
                c, why = validate(d, items, selection, sigrows)
                if c is None:
                    summary["rejected"][why] = summary["rejected"].get(why, 0) + 1
                else:
                    clean.append(c)
            extra = len(data["deltas"]) - MAX_DELTAS
            if extra > 0:
                summary["rejected"]["over_limit"] = extra
            new = to_rows(clean, items, rows, day)
            summary["deltas"] = len(new)
            summary["ids"] = [r["id"] for r in new]
            if not dry_run:
                ledger.append(new)
    texts.clear()
    if not dry_run:
        common.append_jsonl(common.runs_path(), [{"v": 1, "ts": common.iso(), **{k: v for k, v in summary.items()
                                                                                  if k != "ids"}}])
    return summary


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--date")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true", help="reflect a day again")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    s = run(a.date, a.dry_run, a.force)
    print(json.dumps(s) if a.json else f"reflect {s['day']}: {s['status']}, {s['sessions']} sessions, "
          f"{s['deltas']} deltas, rejected {s['rejected']}")
    return 0 if s["status"] in ("ok", "skipped_already_done") else 1


if __name__ == "__main__":
    sys.exit(main())
