#!/usr/bin/env python3
"""Read-only check that Dreaming can't promote spoken or inbox text, and that promotion is moving.

Runs on the PC as the jorah user, Gateway up or down (it only opens SQLite read-only and reads file
names and the session corpus in memory). Prints counts and file names, never memory, transcript or
snippet text. docs/evidence/learning/L4/dreaming-voice-2026-12-08.md explains each number.

    python3 -I /opt/jorah/scripts/pc/dreaming_voice_check.py [--json]

Exit 0 when the safety checks hold ("ok"), 1 when one fails ("check"), 2 when a source can't be read
("unknown": a missing source is never reported as a zero).
"""

import argparse
import collections
import json
import re
import sqlite3
import sys
from pathlib import Path

HOME = Path.home()
STATE_DB = HOME / ".openclaw-jorah/state/openclaw.sqlite"
AGENT_DB = HOME / ".openclaw-jorah/agents/main/agent/openclaw-agent.sqlite"
WORKSPACE = HOME / "workspace"

SPOKEN = "[Spoken turn"  # brain.TURN_NOTE in services/jorah-voice, also used by jorah-phone
# OpenClaw 2026.11.6 memory-core: SHORT_TERM_PATH_RE and SHORT_TERM_SESSION_CORPUS_RE.
DREAMING_SOURCE = re.compile(r"^memory/(?:[^/]+/)*\d{4}-\d{2}-\d{2}(?:-[^/]+)?\.md$")
DAILY = re.compile(r"^memory/\d{4}-\d{2}-\d{2}\.md$")
CORPUS = re.compile(r"^memory/\.dreams/session-corpus/\d{4}-\d{2}-\d{2}\.(?:md|txt)$")
CORPUS_LINE = re.compile(r"^\[[^\]#]*?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})#L\d+\]\s*(User|Assistant):")
VOICE_KEYS = ("agent:main:voice-warmup", "agent:main:voice-probe")
# A HUD thread (ADR 0021): Adam's own chat, counted like main but on its own line.
HUD_THREAD = re.compile(r"agent:main:hud:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def path_class(path):
    p = str(path or "")
    if CORPUS.match(p):
        return "session-corpus"
    if DAILY.match(p):
        return "daily-note"
    if p.startswith("memory/inbox/") and DREAMING_SOURCE.match(p):
        return "inbox-old-name"
    if DREAMING_SOURCE.match(p) and not p.startswith("memory/dreaming/"):
        return "other-dated"
    return "other"


def session_class(key):
    if key is None:
        return "unknown-session"
    if key in VOICE_KEYS:
        return key.rsplit(":", 1)[1]
    if key == "agent:main:main":
        return "main"
    if HUD_THREAD.fullmatch(key):
        return "hud"
    if ":dashboard:" in key:
        return "dashboard"
    return "other"


def short_term(state_db):
    """Dreaming's short-term candidates, counted. None when the store can't be read."""
    try:
        con = ro(state_db)
        rows = con.execute("select value_json from plugin_state_entries where plugin_id='memory-core' "
                           "and namespace='short-term-recall'").fetchall()
    except sqlite3.Error:
        return None
    out = {"candidates": 0, "by_path": collections.Counter(), "by_origin": collections.Counter(),
           "with_recall": 0, "with_user_queries": 0, "max_user_queries": 0, "promoted": 0,
           "spoken": 0, "spoken_with_user_queries": 0, "spoken_promoted": 0,
           "inbox_old_with_user_queries": 0}
    for (raw,) in rows:
        try:
            entry = json.loads(raw)
        except (TypeError, ValueError):
            continue
        e = entry.get("value", entry) if isinstance(entry, dict) else {}
        if not isinstance(e, dict):
            continue
        out["candidates"] += 1
        cls = path_class(e.get("path"))
        out["by_path"][cls] += 1
        prov = e.get("provenance") if isinstance(e.get("provenance"), dict) else {}
        out["by_origin"][str(prov.get("originClass"))] += 1
        queries = len(e.get("userQueryHashes") or [])
        promoted = bool(e.get("promotedAt"))
        spoken = SPOKEN in str(e.get("snippet") or "")
        out["with_recall"] += int((e.get("recallCount") or 0) > 0)
        out["with_user_queries"] += int(queries > 0)
        out["max_user_queries"] = max(out["max_user_queries"], queries)
        out["promoted"] += int(promoted)
        out["spoken"] += int(spoken)
        out["spoken_with_user_queries"] += int(spoken and queries > 0)
        out["spoken_promoted"] += int(spoken and promoted)
        out["inbox_old_with_user_queries"] += int(cls == "inbox-old-name" and queries > 0)
    out["by_path"] = dict(out["by_path"])
    out["by_origin"] = dict(out["by_origin"])
    return out


def corpus(workspace, agent_db):
    """Session-corpus lines per session class, and how many carry the spoken marker."""
    folder = Path(workspace) / "memory/.dreams/session-corpus"
    if not folder.is_dir():
        return None
    try:
        keys = dict(ro(agent_db).execute("select session_id, session_key from session_windows").fetchall())
    except sqlite3.Error:
        keys = None
    lines, spoken = collections.Counter(), collections.Counter()
    for f in sorted(folder.iterdir()):
        if not f.is_file():
            continue
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = CORPUS_LINE.match(line)
                if not m:
                    continue
                cls = session_class(keys.get(m.group(1))) if keys is not None else "unknown-session"
                lines[cls] += 1
                spoken[cls] += int(SPOKEN in line)
    return {"lines": dict(lines), "spoken_lines": dict(spoken), "sessions_mapped": keys is not None}


def promotable_files(workspace):
    """Files Dreaming would promote from that aren't the daily note (names only)."""
    root = Path(workspace)
    mem = root / "memory"
    if not mem.is_dir():
        return None
    found = []
    for f in mem.rglob("*.md"):
        rel = f.relative_to(root).as_posix()
        if DREAMING_SOURCE.match(rel) and not DAILY.match(rel) and not rel.startswith("memory/dreaming/"):
            found.append(rel)
    return sorted(found)


def report(state_db=STATE_DB, agent_db=AGENT_DB, workspace=WORKSPACE):
    st = short_term(state_db)
    cp = corpus(workspace, agent_db)
    pf = promotable_files(workspace)
    if st is None or pf is None:
        verdict = "unknown"
        problems = ["short-term store unreadable" if st is None else "", "memory folder missing" if pf is None else ""]
    else:
        problems = []
        if st["spoken_with_user_queries"]:
            problems.append("a spoken candidate has a memory_search hit (could pass the deep gate)")
        if st["spoken_promoted"]:
            problems.append("a spoken candidate was promoted")
        if st["inbox_old_with_user_queries"]:
            problems.append("an old-name inbox line has a memory_search hit")
        if pf:
            problems.append("files Dreaming promotes from exist besides the daily note")
        verdict = "check" if problems else "ok"
    return {"verdict": verdict, "problems": [p for p in problems if p], "short_term": st, "corpus": cp,
            "promotable_files_besides_daily": pf}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--state-db", default=str(STATE_DB))
    ap.add_argument("--agent-db", default=str(AGENT_DB))
    ap.add_argument("--workspace", default=str(WORKSPACE))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    r = report(a.state_db, a.agent_db, a.workspace)
    if a.json:
        print(json.dumps(r, sort_keys=True))
    else:
        print(f"verdict: {r['verdict']}")
        for p in r["problems"]:
            print(f"  problem: {p}")
        st = r["short_term"]
        if st:
            print(f"candidates: {st['candidates']} by path {st['by_path']} by origin {st['by_origin']}")
            print(f"with recall: {st['with_recall']}, with user queries: {st['with_user_queries']} "
                  f"(max {st['max_user_queries']}), promoted: {st['promoted']}")
            print(f"spoken: {st['spoken']}, spoken with user queries: {st['spoken_with_user_queries']}, "
                  f"spoken promoted: {st['spoken_promoted']}")
        if r["corpus"]:
            print(f"corpus lines: {r['corpus']['lines']} spoken: {r['corpus']['spoken_lines']}")
        print(f"promotable files besides the daily note: {r['promotable_files_besides_daily']}")
    return {"ok": 0, "check": 1}.get(r["verdict"], 2)


if __name__ == "__main__":
    sys.exit(main())
