"""Weekly digest (contract jorah-learning-v1 paths table): <state>/digest/<YYYY-Www>.md, read by L1's
`/jorah-learned`. Ids, counts, enums and the short machine-written lesson text only. A missing or
unreadable source shows as "no data", never as 0.

Usage: python3 -I digest.py [--week YYYY-Www] [--dry-run]
Env: JORAH_LEARNING_STATE, JORAH_LAB (metrics.jsonl), JORAH_LEARNING_CONFIG.
"""
from __future__ import annotations

import sys as _sys, pathlib as _pl; _sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))  # -I drops it

import argparse
import datetime as dt
import sys
from pathlib import Path

import common
import ledger


def week_of(t: dt.datetime) -> str:
    y, w, _ = t.isocalendar()
    return f"{y}-W{w:02d}"


def week_bounds(week: str) -> tuple[dt.date, dt.date]:
    y, w = week.split("-W")
    start = dt.date.fromisocalendar(int(y), int(w), 1)
    return start, start + dt.timedelta(days=7)


def in_week(ts, start: dt.date, end: dt.date) -> bool:
    t = common.parse_ts(ts) if ts else None
    return t is not None and start <= t.date() < end


def digest_path(week: str) -> Path:
    return common.state_dir() / "digest" / f"{week}.md"


def metrics_lines() -> list[str]:
    p = common.lab_dir() / "metrics.jsonl"
    if not p.exists():
        return ["- no data (metrics.jsonl missing)"]
    try:
        rows, skipped = common.read_jsonl(p)
    except OSError:
        return ["- no data (metrics.jsonl unreadable)"]
    if not rows:
        return [f"- no data ({skipped} unreadable rows)" if skipped else "- no data"]
    last = rows[-1]
    out = [f"- as of {last.get('ts', 'unknown')}"]
    for k, v in last.items():
        if k in ("v", "ts"):
            continue
        if v is None:
            out.append(f"- {k}: no data")
        elif isinstance(v, (int, float, str, bool)):
            out.append(f"- {k}: {v}")
    return out


def build(week: str) -> str:
    start, end = week_bounds(week)
    cfg = common.load_config()
    rows, skipped_l = common.read_jsonl(common.ledger_path())
    items = ledger.fold(rows)
    applied, skipped_a = common.read_jsonl(common.applied_path())
    out = [f"# Jorah learned: {week}", ""]
    out.append("Modes: " + ", ".join(f"{k} `{v}`" for k, v in cfg["layers"].items()))
    if not common.config_path().exists():
        out.append("(config/learning.json missing: every layer off)")
    out.append("")

    def text_of(lid):
        it = items.get(lid)
        return f"{it['text']}" if it else "(unknown lesson)"

    out.append("## Applied this week")
    week_applied = [r for r in applied if in_week(r.get("ts"), start, end) and r.get("of") != "undo"]
    if week_applied:
        for r in week_applied:
            out.append(f"- {r.get('change')} {r.get('lesson')} ({r.get('of', '?')}, {r.get('mode')}, "
                       f"{r.get('target')}): {text_of(r.get('lesson'))}")
        out.append("")
        out.append("Undo any one with `/jorah-unlearn <id>`.")
    else:
        out.append("- none")
    out.append("")
    out.append("## Undone this week")
    week_undone = [r for r in applied if in_week(r.get("ts"), start, end) and r.get("of") == "undo"]
    out += [f"- {r.get('change')} undid {r.get('undo_of')} ({r.get('lesson')})" for r in week_undone] or ["- none"]
    out.append("")

    waiting = [i for i in items.values() if (i.get("decision") or {}).get("mode") in ("propose", "auto")
               and i["status"] in ("proposed", "active") and (i["status"] == "proposed" or i.get("pending"))]
    out.append("## Waiting for Adam")
    for i in sorted(waiting, key=lambda i: int(i["id"][2:])):
        d = i["decision"]
        what = i["text"] if i["status"] == "proposed" else f"{i['pending'].get('op')}: {i['pending'].get('text') or i['text']}"
        why = ", ".join(d.get("reasons") or []) or "needs your yes"
        out.append(f"- {i['id']} ({i['scope']}{' ' + i['skill'] if i.get('skill') else ''}): {what} [{why}]")
    if not waiting:
        out.append("- none")
    else:
        out.append("")
        out.append("Apply one with `python3 -I services/jorah-learning/promote.py apply <id>` (propose mode).")
    out.append("")

    shadow = [i for i in items.values() if (i.get("decision") or {}).get("mode") == "shadow"
              and i["status"] in ("proposed", "active")]
    out.append("## Shadow (would have happened)")
    for i in sorted(shadow, key=lambda i: int(i["id"][2:])):
        d = i["decision"]
        verdict = "would pass the cheap checks" if d.get("would") == "checks" else \
            "would wait: " + ", ".join(d.get("reasons") or [])
        out.append(f"- {i['id']} ({i['scope']}): {i['text']} [{verdict}]")
    if not shadow:
        out.append("- none")
    out.append("")

    inbox = sum(1 for i in items.values() if i["status"] == "inbox")
    active = sum(1 for i in items.values() if i["status"] == "active")
    out.append(f"## Ledger\n- active: {active}\n- inbox: {inbox}")
    if skipped_l or skipped_a:
        out.append(f"- unreadable rows: ledger {skipped_l}, applied {skipped_a}")
    out.append("")
    out.append("## Metrics")
    out += metrics_lines()
    return "\n".join(out) + "\n"


def run(week: str | None = None, dry_run: bool = False) -> dict:
    week = week or week_of(common.now())
    text = build(week)
    if not dry_run:
        common.write_private(digest_path(week), text)
    return {"step": "digest", "week": week, "chars": len(text), "status": "ok"}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--week")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    if a.dry_run:
        sys.stdout.write(build(a.week or week_of(common.now())))
        return 0
    print(run(a.week))
    return 0


if __name__ == "__main__":
    sys.exit(main())
