#!/usr/bin/env python3
"""Jorah's learning metrics (docs/plan/15-self-learning.md L1, contract docs/contracts/jorah-learning-v1.md).

Reads the guard's signals (never any message text; there is none to read) and, when present, the
applied-changes log. Appends one row per metric to ~/.jorah-lab/metrics.jsonl, all rows of one run
sharing a `run` id. A missing or unreadable input gives value null with a reason, never 0.

  python3 learning_metrics.py [--signals F] [--applied F] [--out F] [--days 30] [--dry-run]

Defaults: JORAH_LEARNING_DIR (else ~/.local/state/jorah-learning)/signals.jsonl and applied.jsonl;
JORAH_LAB_DIR (else ~/.jorah-lab)/metrics.jsonl. --dry-run prints the rows and writes nothing.

Definitions (window = the last --days days, default 30):
  task      One of Adam's turns the guard saw, counted as a distinct (session, turn) pair over the
            signal rows that carry a turn id: Adam's corrections, undo and forget, the learned, card
            and tool_error rows of the turn, and the session_taint rows of the turn. A turn that
            raised no signal at all is not in the file, so this undercounts tasks and the rates
            below are upper bounds. Reported as `n` and in `tasks_basis`. When the window holds any
            `turn` rows (one per Adam turn to main, contract amendments 2026-12-05), the tasks are
            the distinct (session, turn) of those rows instead and `tasks_basis` is "turns".
  repeat    A correction whose simhash is within Hamming distance 3 of an earlier correction in
            the 30 days before it, with the same skill (or both without one).
  repeat_correction_rate   repeats per 100 tasks.
  first_time_right         share of tasks whose turn holds no correction and no undo.
  undo_rate_learned        applied changes (applied.jsonl, mode not shadow) later undone: an
                           unlearn_request naming the change or its lesson. Null without applied.jsonl.
  cards_<outcome>          card signals by outcome (approved, denied, expired, undone).
"""

import argparse, datetime as dt, json, os, sys, uuid
from pathlib import Path

V = 1
REPEAT_BITS = 3
REPEAT_DAYS = 30
CARD_OUTCOMES = ("approved", "denied", "expired", "undone")
ADAM = {"adam-typed", "adam-spoken"}


def learning_dir(env=os.environ):
    return Path(env.get("JORAH_LEARNING_DIR") or Path.home() / ".local/state/jorah-learning")


def lab_dir(env=os.environ):
    return Path(env.get("JORAH_LAB_DIR") or Path.home() / ".jorah-lab")


def parse_ts(s):
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def read_rows(path):
    """(rows, skipped, problem). problem is a reason string when the file can't be used."""
    if path is None or not Path(path).exists():
        return None, 0, f"no {Path(path).name if path else 'file'}"
    rows, skipped = [], 0
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    skipped += 1
                    continue
                if not isinstance(r, dict) or r.get("v") != V or parse_ts(r.get("ts")) is None:
                    skipped += 1  # unknown version or a broken row: counted, never guessed at
                    continue
                r["_ts"] = parse_ts(r["ts"])
                rows.append(r)
    except OSError as e:
        return None, 0, f"{Path(path).name} unreadable ({e.__class__.__name__})"
    return rows, skipped, None


def hamming(a, b):
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except (TypeError, ValueError):
        return None


def repeats(corrections):
    """Corrections that repeat an earlier one (sorted by time)."""
    out, seen = [], []
    for c in sorted(corrections, key=lambda r: r["_ts"]):
        h = c.get("simhash")
        if h:
            for p in seen:
                if (c["_ts"] - p["_ts"]).days < REPEAT_DAYS and p.get("skill") == c.get("skill"):
                    d = hamming(h, p["simhash"])
                    if d is not None and d <= REPEAT_BITS:
                        out.append(c)
                        break
            seen.append(c)
    return out


def compute(signals_path, applied_path, now, days=30):
    since = now - dt.timedelta(days=days)
    rows = []

    def row(metric, value, unit, n=None, reason=None, **extra):
        r = {"metric": metric, "value": value, "unit": unit, "n": n, "window_days": days}
        if value is None:
            r["reason"] = reason or "no data"
        elif reason:
            r["note"] = reason
        r.update(extra)
        rows.append(r)

    sig, skipped, problem = read_rows(signals_path)
    if sig is None:
        for m, u in (("repeat_correction_rate", "per_100_tasks"), ("first_time_right", "ratio")):
            row(m, None, u, reason=problem)
        for o in CARD_OUTCOMES:
            row(f"cards_{o}", None, "count", reason=problem)
    else:
        # Repeats look back up to 30 days before the window starts.
        history = [r for r in sig if r.get("kind") == "correction" and r["_ts"] >= since - dt.timedelta(days=REPEAT_DAYS)]
        window = [r for r in sig if r["_ts"] >= since]
        turn_rows = [r for r in window if r.get("kind") == "turn" and r.get("turn") and r.get("source") in ADAM]
        bad_turns = {(r.get("session"), r.get("turn")) for r in window
                     if r.get("turn") and r.get("kind") in ("correction", "undo") and r.get("source") in ADAM}
        if turn_rows:
            tasks = {(r.get("session"), r.get("turn")) for r in turn_rows}
            bad_turns &= tasks
            basis = {"tasks_basis": "turns", "skipped_rows": skipped}
        else:
            tasks = {(r.get("session"), r.get("turn")) for r in window if r.get("turn")}
            basis = {"tasks_basis": "distinct (session, turn) in signals; a lower bound", "skipped_rows": skipped}
        rep = [r for r in repeats(history) if r["_ts"] >= since]
        if tasks:
            row("repeat_correction_rate", round(100 * len(rep) / len(tasks), 2), "per_100_tasks", len(tasks), repeats=len(rep), **basis)
            row("first_time_right", round(1 - len(bad_turns) / len(tasks), 4), "ratio", len(tasks), **basis)
        else:
            row("repeat_correction_rate", None, "per_100_tasks", 0, "no tasks in the window", **basis)
            row("first_time_right", None, "ratio", 0, "no tasks in the window", **basis)
        cards = [r for r in window if r.get("kind") == "card"]
        for o in CARD_OUTCOMES:
            row(f"cards_{o}", sum(1 for r in cards if r.get("outcome") == o), "count", len(cards), skipped_rows=skipped)

    applied, a_skipped, a_problem = read_rows(applied_path)
    if applied is None:
        row("undo_rate_learned", None, "ratio", reason=a_problem)
    elif sig is None:
        row("undo_rate_learned", None, "ratio", reason=problem)
    else:
        changes = [r for r in applied if r["_ts"] >= since and r.get("mode") != "shadow" and r.get("change")]
        asked = {r.get("ref") for r in sig if r.get("kind") == "unlearn_request" and r.get("ref")}
        undone = [c for c in changes if c.get("change") in asked or (c.get("lesson") and c.get("lesson") in asked)]
        if changes:
            row("undo_rate_learned", round(len(undone) / len(changes), 4), "ratio", len(changes), undone=len(undone), skipped_rows=a_skipped)
        else:
            row("undo_rate_learned", None, "ratio", 0, "no applied changes in the window", skipped_rows=a_skipped)
    return rows


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--signals", type=Path, default=None)
    p.add_argument("--applied", type=Path, default=None)
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--now", default=None, help=argparse.SUPPRESS)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    ldir = learning_dir()
    signals = a.signals or ldir / "signals.jsonl"
    applied = a.applied or ldir / "applied.jsonl"
    out = a.out or lab_dir() / "metrics.jsonl"
    now = parse_ts(a.now) if a.now else dt.datetime.now(dt.timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    run = uuid.uuid4().hex[:12]
    rows = [{"v": V, "ts": ts, "run": run, **r} for r in compute(signals, applied, now, a.days)]
    text = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows)
    if a.dry_run:
        sys.stdout.write(text)
        return 0
    out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(out.parent, 0o700)
    fd = os.open(out, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, text.encode())
    finally:
        os.close(fd)
    os.chmod(out, 0o600)
    print(f"{len(rows)} metric rows appended to {out} (run {run})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
