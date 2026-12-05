#!/usr/bin/env python3
"""Jorah's per-call usage ledger and cost summary (#39).

Runs on the PC as the jorah user, called by the Mac HUD through
scripts/pc/jorah-brain.sh usage:

  python3 -I usage-ledger.py summary   # records new calls, then prints USAGE: <json>
  python3 -I usage-ledger.py record    # records new calls only

Source: the Gateway's own usage RPCs (sessions.usage and
sessions.usage.timeseries). Never sessions.usage.logs, which carries message
text. The ledger keeps counts and ids only: time, agent, session key,
provider, model, lane and the four token counts. Never a session label,
never text.

Rules (CLAUDE.md "Never fabricate"):
- A failed or missing source shows as unknown, never as $0.
- The Max plan (provider claude-cli) is "on plan": tokens only, no dollars.
- An API call whose model has no price in config/prices/anthropic.json makes
  its whole row's dollars unknown, not a smaller sum.
- A Gateway usage cache that is stale or refreshing marks the summary stale.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
PRICES = Path(os.environ.get("JORAH_PRICE_TABLE", ROOT / "config/prices/anthropic.json"))
ROOMS = Path(os.environ.get("JORAH_ROOMS", ROOT / "config/rooms.json"))
STATE = Path(os.environ.get("JORAH_USAGE_DIR")
             or Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "jorah-usage")
TZ = os.environ.get("JORAH_TZ", "Europe/Prague")
OPENCLAW = os.environ.get("JORAH_OPENCLAW", "openclaw")
TIMEOUT = 60
SESSION_LIMIT = 1000
TOKEN_KEYS = ("input", "output", "cacheRead", "cacheWrite")
LANES = {"claude-cli": "max", "anthropic": "api"}


class SourceError(Exception):
    pass


def call(method: str, params: dict) -> dict:
    """One Gateway RPC. Any failure raises SourceError (shown as unknown)."""
    cmd = [OPENCLAW, "--profile", "jorah", "gateway", "call", method,
           "--params", json.dumps(params, separators=(",", ":")), "--json"]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SourceError(f"{method}: {type(exc).__name__}") from None
    if done.returncode != 0:
        raise SourceError(f"{method}: exit {done.returncode}")
    try:
        data = json.loads(done.stdout)
    except ValueError:
        raise SourceError(f"{method}: not JSON") from None
    if not isinstance(data, dict):
        raise SourceError(f"{method}: unexpected shape")
    return data


def now() -> dt.datetime:
    fixed = os.environ.get("JORAH_USAGE_NOW")
    zone = ZoneInfo(TZ)
    if fixed:
        return dt.datetime.fromisoformat(fixed).astimezone(zone)
    return dt.datetime.now(zone)


def norm_model(model) -> str | None:
    if not isinstance(model, str) or not model:
        return None
    name = model.split("/")[-1]
    return re.sub(r"-\d{8}$", "", name)


def lane_of(session: dict) -> str:
    provider = session.get("providerOverride") or session.get("modelProvider")
    return LANES.get(provider, "unknown")


def room_ids() -> set[str]:
    try:
        return set(json.loads(ROOMS.read_text()).get("rooms", {}))
    except (OSError, ValueError, AttributeError):
        return set()


def kind_of(agent: str, rooms: set[str]) -> str:
    if agent in ("main", "deep", "background"):
        return agent
    if agent in rooms or agent.startswith("room-"):
        return "room"
    return "other"


def tokens_of(usage) -> dict | None:
    if not isinstance(usage, dict):
        return None
    out = {}
    for key in TOKEN_KEYS:
        value = usage.get(key, 0)
        if not isinstance(value, (int, float)) or value < 0:
            return None
        out[key] = int(value)
    return out


def load_prices() -> dict:
    data = json.loads(PRICES.read_text())
    if not isinstance(data.get("models"), dict) or not data.get("asOf"):
        raise ValueError("price table has no models or asOf")
    return data


def usd(tokens: dict, rate: dict) -> float:
    return sum(tokens[k] * float(rate[k]) for k in TOKEN_KEYS) / 1_000_000


def price_range(tokens: dict, model: str | None, prices: dict):
    """(low, high) in USD, or None when the model has no price."""
    rate = prices["models"].get(model) if model else None
    if not rate or any(k not in rate for k in TOKEN_KEYS):
        return None
    low = usd(tokens, rate)
    tier = rate.get("longPrompt")
    if not tier:
        return (low, low)
    # Above the threshold the whole call bills at the long-prompt rate. A
    # session sum cannot say which calls crossed it, so give the honest range.
    prompt = tokens["input"] + tokens["cacheRead"] + tokens["cacheWrite"]
    if prompt <= int(tier["aboveTokens"]):
        return (low, low)
    return (low, usd(tokens, tier))


def empty_row(agent: str, kind: str) -> dict:
    return {"agent": agent, "kind": kind,
            "api": {"tokens": dict.fromkeys(TOKEN_KEYS, 0), "usdLow": 0.0, "usdHigh": 0.0,
                    "priced": True, "calls": 0},
            "max": {"tokens": dict.fromkeys(TOKEN_KEYS, 0), "sessions": 0},
            "unknown": {"sessions": 0}}


def add_tokens(into: dict, tokens: dict) -> None:
    for key in TOKEN_KEYS:
        into[key] += tokens[key]


def window(start: dt.date, end: dt.date, prices: dict, rooms: set[str]) -> dict:
    """Totals per agent for one date range. Raises SourceError when unreadable."""
    data = call("sessions.usage", {
        "startDate": start.isoformat(), "endDate": end.isoformat(),
        "agentScope": "all", "mode": "specific", "timeZone": TZ, "limit": SESSION_LIMIT})
    sessions = data.get("sessions")
    if not isinstance(sessions, list):
        raise SourceError("sessions.usage: no sessions list")
    cache = (data.get("cacheStatus") or {}).get("status", "fresh")
    rows: dict[str, dict] = {}
    for s in sessions:
        if not isinstance(s, dict):
            continue
        agent = str(s.get("agentId") or "unknown")
        row = rows.setdefault(agent, empty_row(agent, kind_of(agent, rooms)))
        tokens = None if s.get("computing") else tokens_of(s.get("usage"))
        lane = lane_of(s)
        if tokens is None or lane == "unknown":
            row["unknown"]["sessions"] += 1
            continue
        if lane == "max":
            add_tokens(row["max"]["tokens"], tokens)
            row["max"]["sessions"] += 1
            continue
        add_tokens(row["api"]["tokens"], tokens)
        row["api"]["calls"] += 1
        cost = price_range(tokens, norm_model(s.get("model")), prices)
        if cost is None:
            row["api"]["priced"] = False
        else:
            row["api"]["usdLow"] += cost[0]
            row["api"]["usdHigh"] += cost[1]
    ordered = sorted(rows.values(), key=lambda r: (
        ["main", "deep", "background", "room", "other"].index(r["kind"]), r["agent"]))
    for row in ordered:
        if not row["api"]["priced"]:
            row["api"]["usdLow"] = row["api"]["usdHigh"] = None
        else:
            row["api"]["usdLow"] = round(row["api"]["usdLow"], 6)
            row["api"]["usdHigh"] = round(row["api"]["usdHigh"], 6)
    truncated = len(sessions) >= SESSION_LIMIT
    return {"start": start.isoformat(), "end": end.isoformat(), "cache": cache,
            "truncated": truncated, "agents": ordered, "_sessions": sessions}


# ---- ledger: one line per model call -------------------------------------

def ledger_path() -> Path:
    return STATE / "calls.jsonl"


def marks_path() -> Path:
    return STATE / "watermarks.json"


def read_marks() -> dict:
    try:
        data = json.loads(marks_path().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_private(path: Path, text: str, append: bool = False) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    os.chmod(STATE, 0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if append else os.O_TRUNC), 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def points_of(session: dict) -> tuple[list[dict], bool]:
    """Timeseries points and whether the Gateway grouped them (over 200 calls)."""
    data = call("sessions.usage.timeseries",
                {"key": session["key"], "agentId": session.get("agentId")})
    pts = data.get("points")
    if not isinstance(pts, list):
        raise SourceError("timeseries: no points")
    good = [p for p in pts if isinstance(p, dict) and isinstance(p.get("timestamp"), (int, float))
            and tokens_of(p) is not None]
    return good, len(good) >= 200


def record(today_sessions: list[dict]) -> tuple[int, dict | None, list[str]]:
    """Append calls newer than each session's watermark.

    Returns (calls written, last turn, errors). A grouped timeseries (a
    session with more than 200 calls) is written as one line per group with
    "grouped": true, never split into made-up calls."""
    marks = read_marks()
    lines, errors, last = [], [], None
    newest = None
    for s in today_sessions:
        if not isinstance(s, dict) or not s.get("key") or s.get("computing"):
            continue
        updated = s.get("updatedAt") or 0
        mark = marks.get(s["key"], {})
        if newest is None or updated > (newest.get("updatedAt") or 0):
            newest = s
        if updated and updated <= mark.get("updatedAt", 0):
            continue
        try:
            pts, grouped = points_of(s)
        except SourceError as exc:
            errors.append(str(exc))
            continue
        since = mark.get("ts", 0)
        for p in pts:
            if p["timestamp"] <= since:
                continue
            entry = {"ts": int(p["timestamp"]), "agent": s.get("agentId"), "sessionKey": s["key"],
                     "provider": s.get("providerOverride") or s.get("modelProvider"),
                     "model": norm_model(s.get("model")), "lane": lane_of(s), **tokens_of(p)}
            if grouped:
                entry["grouped"] = True
            lines.append(json.dumps(entry, separators=(",", ":")))
        if pts:
            marks[s["key"]] = {"ts": int(pts[-1]["timestamp"]), "updatedAt": updated}
    if newest is not None:
        last = last_turn(newest)
    if lines:
        write_private(ledger_path(), "\n".join(lines) + "\n", append=True)
    write_private(marks_path(), json.dumps(marks, separators=(",", ":")))
    return len(lines), last, errors


def last_turn(session: dict) -> dict | None:
    """The newest call of the most recently updated session, priced."""
    try:
        pts, grouped = points_of(session)
    except SourceError:
        return None
    if not pts:
        return None
    p = pts[-1]
    tokens = tokens_of(p)
    lane = lane_of(session)
    model = norm_model(session.get("model"))
    turn = {"ts": int(p["timestamp"]), "agent": session.get("agentId"), "lane": lane,
            "model": model, "tokens": tokens, "grouped": grouped, "usdLow": None, "usdHigh": None}
    if lane == "api" and not grouped:
        cost = price_range(tokens, model, PRICE_CACHE)
        if cost is not None:
            turn["usdLow"], turn["usdHigh"] = round(cost[0], 6), round(cost[1], 6)
    return turn


PRICE_CACHE: dict = {}


def summary() -> dict:
    t = now()
    out = {"readAt": t.isoformat(timespec="seconds"), "timeZone": TZ, "status": "ok",
           "reasons": [], "today": None, "week": None, "lastTurn": None,
           "priceAsOf": None, "priceSource": None}
    try:
        PRICE_CACHE.update(load_prices())
        out["priceAsOf"], out["priceSource"] = PRICE_CACHE["asOf"], PRICE_CACHE.get("source")
    except (OSError, ValueError, KeyError) as exc:
        # Without prices every API dollar figure is unknown; tokens still show.
        PRICE_CACHE.clear()
        PRICE_CACHE["models"] = {}
        out["reasons"].append(f"price table unreadable: {type(exc).__name__}")
    rooms = room_ids()
    today = t.date()
    try:
        out["today"] = window(today, today, PRICE_CACHE, rooms)
        out["week"] = window(today - dt.timedelta(days=6), today, PRICE_CACHE, rooms)
    except SourceError as exc:
        out["status"] = "unknown"
        out["reasons"].append(str(exc))
        return out
    for name in ("today", "week"):
        w = out[name]
        if w["cache"] in ("stale", "refreshing", "partial"):
            out["status"] = "stale"
            out["reasons"].append(f"{name}: Gateway usage cache {w['cache']}")
        if w["truncated"]:
            out["status"] = "stale"
            out["reasons"].append(f"{name}: over {SESSION_LIMIT} sessions, list cut")
    today_sessions = out["today"].pop("_sessions")
    out["week"].pop("_sessions")
    try:
        _, out["lastTurn"], errors = record(today_sessions)
        out["reasons"].extend(f"ledger: {e}" for e in errors[:3])
    except OSError as exc:
        out["reasons"].append(f"ledger: {type(exc).__name__}")
    return out


def main(argv: list[str]) -> int:
    if argv[1:] == ["summary"]:
        print("USAGE: " + json.dumps(summary(), separators=(",", ":")))
        return 0
    if argv[1:] == ["record"]:
        try:
            PRICE_CACHE.update(load_prices())
        except (OSError, ValueError):
            PRICE_CACHE["models"] = {}
        today = now().date().isoformat()
        try:
            sessions = call("sessions.usage", {
                "startDate": today, "endDate": today, "agentScope": "all", "mode": "specific",
                "timeZone": TZ, "limit": SESSION_LIMIT}).get("sessions") or []
            written, _, errors = record(sessions)
        except SourceError as exc:
            print(f"UNKNOWN: {exc}")
            return 1
        print(f"RECORDED: {written} calls" + (f", {len(errors)} sessions unreadable" if errors else ""))
        return 0
    print("usage: usage-ledger.py summary|record", file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv))
