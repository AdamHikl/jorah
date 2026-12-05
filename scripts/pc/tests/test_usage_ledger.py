"""Tests for scripts/pc/usage-ledger.py (#39): unknown, stale, the Max lane, pricing and the ledger.

A fake `openclaw` on PATH answers the two usage RPCs from a JSON state file.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LEDGER = ROOT / "scripts/pc/usage-ledger.py"

FAKE_OPENCLAW = r'''#!/usr/bin/env python3
import json, os, sys
state = json.load(open(os.environ["FAKE_STATE"]))
args = sys.argv[3:]  # after --profile jorah
with open(os.environ["FAKE_CALLS"], "a") as f:
    f.write(json.dumps(args) + "\n")
method = args[2]
params = json.loads(args[4])
answer = state.get(method)
if method == "sessions.usage.timeseries" and isinstance(answer, dict):
    answer = answer.get(params["key"])
if answer is None or answer == "fail":
    sys.stderr.write("gateway closed\n")
    sys.exit(1)
print(json.dumps(answer))
'''

LABEL = "Adam's private chat title"


def session(key, agent, provider, model, usage=None, updated=1000, computing=False):
    s = {"key": key, "label": LABEL, "agentId": agent, "modelProvider": provider,
         "model": model, "updatedAt": updated}
    if computing:
        s["computing"] = True
    else:
        s["usage"] = usage
    return s


def tok(i=0, o=0, r=0, w=0):
    return {"input": i, "output": o, "cacheRead": r, "cacheWrite": w, "totalTokens": i + o + r + w}


def point(ts, **kw):
    return {"timestamp": ts, **tok(**kw)}


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        (t / "bin").mkdir()
        fake = t / "bin/openclaw"
        fake.write_text(FAKE_OPENCLAW)
        fake.chmod(0o755)
        self.state_file, self.calls = t / "state.json", t / "calls.log"
        self.usage_dir = t / "state"
        self.env = {**os.environ, "PATH": f"{t / 'bin'}:{os.environ['PATH']}",
                    "FAKE_STATE": str(self.state_file), "FAKE_CALLS": str(self.calls),
                    "JORAH_USAGE_DIR": str(self.usage_dir), "JORAH_TZ": "Europe/Prague",
                    "JORAH_USAGE_NOW": "2026-12-05T12:00:00+01:00"}

    def tearDown(self):
        self.tmp.cleanup()

    def run_ledger(self, state, *args, env=None):
        self.state_file.write_text(json.dumps(state))
        done = subprocess.run([sys.executable, "-I", str(LEDGER), *(args or ("summary",))],
                              capture_output=True, text=True, env={**self.env, **(env or {})})
        return done

    def summary(self, state, env=None):
        done = self.run_ledger(state, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        line = done.stdout.strip().splitlines()[-1]
        self.assertTrue(line.startswith("USAGE: "), line)
        return json.loads(line[len("USAGE: "):]), done.stdout

    @staticmethod
    def row(window, agent):
        return next(r for r in window["agents"] if r["agent"] == agent)

    # ---- unknown --------------------------------------------------------

    def test_gateway_down_is_unknown_not_zero(self):
        out, raw = self.summary({"sessions.usage": "fail"})
        self.assertEqual(out["status"], "unknown")
        self.assertIsNone(out["today"])
        self.assertIsNone(out["week"])
        self.assertNotIn("0.0", raw)

    def test_missing_sessions_list_is_unknown(self):
        out, _ = self.summary({"sessions.usage": {"totals": {}}})
        self.assertEqual(out["status"], "unknown")

    def test_unpriced_model_makes_row_dollars_unknown(self):
        state = {"sessions.usage": {"sessions": [
            session("a", "deep", "anthropic", "anthropic/claude-opus-5-5", tok(i=1_000_000)),
            session("b", "deep", "anthropic", "anthropic/claude-made-up-9", tok(i=10)),
        ]}, "sessions.usage.timeseries": {}}
        out, _ = self.summary(state)
        api = self.row(out["today"], "deep")["api"]
        self.assertIsNone(api["usdLow"])
        self.assertIsNone(api["usdHigh"])
        self.assertEqual(api["tokens"]["input"], 1_000_010)

    def test_computing_session_counts_as_unknown(self):
        state = {"sessions.usage": {"sessions": [
            session("a", "main", "anthropic", "claude-opus-5-5", computing=True)]}}
        out, _ = self.summary(state)
        row = self.row(out["today"], "main")
        self.assertEqual(row["unknown"]["sessions"], 1)
        self.assertEqual(row["api"]["calls"], 0)

    def test_unknown_provider_is_not_priced(self):
        state = {"sessions.usage": {"sessions": [
            session("a", "main", "openrouter", "claude-opus-5-5", tok(i=100))]}}
        out, _ = self.summary(state)
        self.assertEqual(self.row(out["today"], "main")["unknown"]["sessions"], 1)

    def test_missing_price_table_keeps_tokens_and_drops_dollars(self):
        state = {"sessions.usage": {"sessions": [
            session("a", "main", "anthropic", "claude-opus-5-5", tok(i=100))]},
            "sessions.usage.timeseries": {}}
        out, _ = self.summary(state, env={"JORAH_PRICE_TABLE": str(Path(self.tmp.name) / "none.json")})
        api = self.row(out["today"], "main")["api"]
        self.assertIsNone(api["usdLow"])
        self.assertEqual(api["tokens"]["input"], 100)
        self.assertIsNone(out["priceAsOf"])

    # ---- stale ----------------------------------------------------------

    def test_stale_gateway_cache_marks_summary_stale(self):
        for status in ("stale", "refreshing", "partial"):
            state = {"sessions.usage": {"sessions": [], "cacheStatus": {"status": status}}}
            out, _ = self.summary(state)
            self.assertEqual(out["status"], "stale", status)

    def test_fresh_cache_is_ok(self):
        out, _ = self.summary({"sessions.usage": {"sessions": [], "cacheStatus": {"status": "fresh"}}})
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["priceAsOf"], "2026-11-03")

    def test_session_list_at_limit_is_stale(self):
        sessions = [session(f"k{i}", "main", "claude-cli", "claude-opus-5-5", tok(i=1)) for i in range(1000)]
        out, _ = self.summary({"sessions.usage": {"sessions": sessions}, "sessions.usage.timeseries": {}})
        self.assertEqual(out["status"], "stale")

    # ---- Max lane -------------------------------------------------------

    def test_max_lane_is_on_plan_without_dollars(self):
        state = {"sessions.usage": {"sessions": [
            session("m", "main", "claude-cli", "claude-opus-5-5", tok(i=5000, o=700, r=90000, w=2000))]},
            "sessions.usage.timeseries": {"m": {"points": [point(1764932400000, i=5000, o=700, r=90000, w=2000)]}}}
        out, _ = self.summary(state)
        row = self.row(out["today"], "main")
        self.assertEqual(row["max"]["tokens"]["cacheRead"], 90000)
        self.assertEqual(row["max"]["sessions"], 1)
        self.assertEqual(row["api"]["usdLow"], 0.0)  # no API calls: a true zero, not a Max price
        self.assertEqual(row["api"]["calls"], 0)
        self.assertEqual(out["lastTurn"]["lane"], "max")
        self.assertIsNone(out["lastTurn"]["usdLow"])

    # ---- pricing --------------------------------------------------------

    def test_api_cost_by_agent_with_rooms(self):
        state = {"sessions.usage": {"sessions": [
            session("a", "main", "anthropic", "anthropic/claude-opus-5-5",
                    tok(i=1_000_000, o=100_000, r=1_000_000, w=100_000)),
            session("b", "arm", "anthropic", "claude-sonnet-5-5-20261001", tok(i=1_000_000)),
            session("c", "background", "anthropic", "claude-haiku-4-5", tok(o=1_000_000)),
        ]}, "sessions.usage.timeseries": {}}
        out, _ = self.summary(state)
        today = out["today"]
        # opus 5.5: 4 + 0.1*20 + 0.2 + 0.1*5 = 6.7
        self.assertAlmostEqual(self.row(today, "main")["api"]["usdLow"], 6.7)
        self.assertAlmostEqual(self.row(today, "arm")["api"]["usdLow"], 2.0)
        self.assertEqual(self.row(today, "arm")["kind"], "room")
        self.assertAlmostEqual(self.row(today, "background")["api"]["usdLow"], 5.0)
        self.assertEqual([r["agent"] for r in today["agents"]], ["main", "background", "arm"])

    def test_haiku_long_prompt_gives_a_range(self):
        state = {"sessions.usage": {"sessions": [
            session("h", "background", "anthropic", "claude-haiku-5-5", tok(i=200_000, o=1_000_000))]},
            "sessions.usage.timeseries": {}}
        out, _ = self.summary(state)
        api = self.row(out["today"], "background")["api"]
        self.assertAlmostEqual(api["usdLow"], 0.02 + 0.5)
        self.assertAlmostEqual(api["usdHigh"], 0.1 + 2.5)

    def test_week_window_and_dates(self):
        out, _ = self.summary({"sessions.usage": {"sessions": []}})
        self.assertEqual(out["today"]["start"], "2026-12-05")
        self.assertEqual(out["week"]["start"], "2026-11-29")
        args = [json.loads(line) for line in self.calls.read_text().splitlines()]
        params = [json.loads(a[4]) for a in args if a[2] == "sessions.usage"]
        self.assertTrue(all(p["timeZone"] == "Europe/Prague" and p["limit"] == 1000 for p in params))

    def test_never_calls_message_logs(self):
        state = {"sessions.usage": {"sessions": [
            session("a", "main", "anthropic", "claude-opus-5-5", tok(i=1))]},
            "sessions.usage.timeseries": {"a": {"points": [point(1, i=1)]}}}
        self.summary(state)
        methods = {json.loads(line)[2] for line in self.calls.read_text().splitlines()}
        self.assertEqual(methods, {"sessions.usage", "sessions.usage.timeseries"})

    # ---- ledger ---------------------------------------------------------

    def ledger_lines(self):
        path = self.usage_dir / "calls.jsonl"
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def test_ledger_records_counts_only_and_last_turn_cost(self):
        state = {"sessions.usage": {"sessions": [
            session("agent:main:main", "main", "anthropic", "claude-opus-5-5", tok(i=3000, o=300), updated=50)]},
            "sessions.usage.timeseries": {"agent:main:main": {"points": [
                point(10, i=1000, o=100), point(20, i=2000, o=200)]}}}
        out, _ = self.summary(state)
        lines = self.ledger_lines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(set(lines[0]), {"ts", "agent", "sessionKey", "provider", "model", "lane",
                                         "input", "output", "cacheRead", "cacheWrite"})
        raw = (self.usage_dir / "calls.jsonl").read_text()
        self.assertNotIn(LABEL, raw)
        self.assertEqual(oct((self.usage_dir / "calls.jsonl").stat().st_mode & 0o777), "0o600")
        self.assertEqual(out["lastTurn"]["ts"], 20)
        self.assertAlmostEqual(out["lastTurn"]["usdLow"], (2000 * 4 + 200 * 20) / 1e6)

    def test_ledger_dedupes_by_watermark(self):
        pts = [point(10, i=1), point(20, i=2)]
        state = {"sessions.usage": {"sessions": [session("s", "main", "anthropic", "claude-opus-5-5", tok(i=3), updated=50)]},
                 "sessions.usage.timeseries": {"s": {"points": pts}}}
        self.summary(state)
        self.summary(state)  # nothing new: same updatedAt
        self.assertEqual(len(self.ledger_lines()), 2)
        state["sessions.usage"]["sessions"][0]["updatedAt"] = 60
        state["sessions.usage.timeseries"]["s"]["points"] = pts + [point(30, i=3)]
        self.summary(state)
        self.assertEqual([x["ts"] for x in self.ledger_lines()], [10, 20, 30])

    def test_grouped_timeseries_is_flagged_and_last_turn_unpriced(self):
        pts = [point(i, i=1) for i in range(1, 201)]
        state = {"sessions.usage": {"sessions": [session("g", "main", "anthropic", "claude-opus-5-5", tok(i=200))]},
                 "sessions.usage.timeseries": {"g": {"points": pts}}}
        out, _ = self.summary(state)
        self.assertTrue(all(x.get("grouped") for x in self.ledger_lines()))
        self.assertTrue(out["lastTurn"]["grouped"])
        self.assertIsNone(out["lastTurn"]["usdLow"])

    def test_timeseries_failure_still_gives_totals(self):
        state = {"sessions.usage": {"sessions": [session("x", "main", "anthropic", "claude-opus-5-5", tok(i=1_000_000))]},
                 "sessions.usage.timeseries": "fail"}
        out, _ = self.summary(state)
        self.assertEqual(out["status"], "ok")
        self.assertAlmostEqual(self.row(out["today"], "main")["api"]["usdLow"], 4.0)
        self.assertIsNone(out["lastTurn"])
        self.assertTrue(any(r.startswith("ledger:") for r in out["reasons"]))

    def test_record_command_and_bad_word(self):
        state = {"sessions.usage": {"sessions": []}}
        done = self.run_ledger(state, "record")
        self.assertEqual(done.returncode, 0)
        self.assertIn("RECORDED: 0 calls", done.stdout)
        self.assertEqual(self.run_ledger(state, "rm").returncode, 3)
        self.assertEqual(self.run_ledger({"sessions.usage": "fail"}, "record").returncode, 1)


class PriceTableTest(unittest.TestCase):
    def test_table_is_dated_sourced_and_complete(self):
        data = json.loads((ROOT / "config/prices/anthropic.json").read_text())
        self.assertRegex(data["asOf"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertTrue(data["source"].startswith("https://"))
        for name, rate in data["models"].items():
            for key in ("input", "output", "cacheRead", "cacheWrite"):
                self.assertGreater(rate[key], 0, f"{name}.{key}")
            self.assertAlmostEqual(rate["cacheWrite"], rate["input"] * 1.25, msg=name)

    def test_hud_has_no_hard_coded_prices(self):
        hud = ROOT / "clients/mac-hud/Sources"
        for path in hud.rglob("*.swift"):
            text = path.read_text()
            self.assertNotRegex(text, r"claude-(opus|sonnet|haiku|fable)-\d", str(path))


if __name__ == "__main__":
    unittest.main()
