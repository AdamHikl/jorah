import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import learning_metrics as lm  # noqa: E402

NOW = "2026-12-05T03:00:00Z"
A = "0123456789abcdef"
NEAR = "0123456789abcdee"  # 1 bit away
FAR = "fedcba9876543210"


def sig(ts, kind, **kw):
    return {"v": 1, "ts": ts, "kind": kind, "agent": "main", "session": kw.pop("session", "s1"), "turn": kw.pop("turn", None),
            "skill": kw.pop("skill", None), "source": kw.pop("source", "adam-typed"), "simhash": kw.pop("simhash", None),
            "card_class": kw.pop("card_class", None), "outcome": kw.pop("outcome", None), "taint": [], "ref": kw.pop("ref", None)}


def write(path, rows, extra=""):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows) + extra)


def run(args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = lm.main(args + ["--now", NOW])
    return code, out.getvalue()


def by_metric(rows):
    return {r["metric"]: r for r in rows}


class Metrics(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.signals = self.d / "signals.jsonl"
        self.applied = self.d / "applied.jsonl"
        self.out = self.d / "lab" / "metrics.jsonl"

    def compute(self):
        return by_metric(lm.compute(self.signals, self.applied, lm.parse_ts(NOW)))

    def test_missing_inputs_are_null_with_a_reason_never_zero(self):
        m = self.compute()
        for name in ("repeat_correction_rate", "first_time_right", "undo_rate_learned", "cards_approved", "cards_denied"):
            self.assertIsNone(m[name]["value"], name)
            self.assertIn("no signals.jsonl" if name != "undo_rate_learned" else "no applied.jsonl", m[name]["reason"])

    def test_repeat_needs_close_hash_same_skill_and_30_days(self):
        write(self.signals, [
            sig("2026-11-20T10:00:00Z", "correction", turn="t1", simhash=A, skill="video"),
            sig("2026-11-25T10:00:00Z", "correction", turn="t2", simhash=NEAR, skill="video"),   # repeat
            sig("2026-11-26T10:00:00Z", "correction", turn="t3", simhash=NEAR, skill="tea"),     # other skill
            sig("2026-11-27T10:00:00Z", "correction", turn="t4", simhash=FAR),                    # far
            sig("2026-11-28T10:00:00Z", "correction", turn="t5", simhash=FAR),                    # repeat, both null skill
            sig("2026-11-28T11:00:00Z", "learned", turn="t6", source="tool", skill="video"),
            sig("2026-11-29T11:00:00Z", "tool_error", turn="t7", source="tool", ref="web_fetch"),
            sig("2026-11-29T12:00:00Z", "undo", turn="t8"),
            sig("2026-11-30T12:00:00Z", "session_taint", turn="t9", source="guard"),
            sig("2026-11-30T12:00:00Z", "correction", turn="t10", simhash=A, skill="video", source="adam-typed"),  # repeat
        ])
        m = self.compute()
        r = m["repeat_correction_rate"]
        self.assertEqual(r["n"], 10)
        self.assertEqual(r["repeats"], 3)
        self.assertEqual(r["value"], 30.0)
        # 7 of 10 turns hold a correction (6) or an undo (1).
        self.assertEqual(m["first_time_right"]["value"], 0.3)

    def test_turn_rows_are_the_task_count_when_present(self):
        write(self.signals, [
            sig("2026-11-20T10:00:00Z", "turn", turn="t1"),
            sig("2026-11-20T10:00:01Z", "correction", turn="t1", simhash=A),
            sig("2026-11-21T10:00:00Z", "turn", turn="t2", source="adam-spoken"),
            sig("2026-11-22T10:00:00Z", "turn", turn="t3"),
            sig("2026-11-22T10:00:01Z", "correction", turn="t3", simhash=NEAR),  # repeat
            sig("2026-11-23T10:00:00Z", "turn", turn="t4"),
            sig("2026-11-23T10:00:00Z", "tool_error", turn="t9", source="tool", ref="web_fetch"),  # not a task now
        ])
        m = self.compute()
        r = m["repeat_correction_rate"]
        self.assertEqual(r["tasks_basis"], "turns")
        self.assertEqual(r["n"], 4)
        self.assertEqual(r["repeats"], 1)
        self.assertEqual(r["value"], 25.0)
        self.assertEqual(m["first_time_right"]["value"], 0.5)
        self.assertEqual(m["first_time_right"]["tasks_basis"], "turns")

    def test_without_turn_rows_the_old_upper_bound_method_stays(self):
        write(self.signals, [sig("2026-11-20T10:00:00Z", "correction", turn="t1", simhash=A),
                             sig("2026-11-20T11:00:00Z", "tool_error", turn="t2", source="tool")])
        r = self.compute()["repeat_correction_rate"]
        self.assertIn("lower bound", r["tasks_basis"])
        self.assertEqual(r["n"], 2)

    def test_old_correction_outside_30_days_is_not_a_repeat(self):
        write(self.signals, [
            sig("2026-10-01T10:00:00Z", "correction", turn="old", simhash=A),
            sig("2026-11-20T10:00:00Z", "correction", turn="new", simhash=A),
        ])
        r = self.compute()["repeat_correction_rate"]
        self.assertEqual(r["repeats"], 0)
        self.assertEqual(r["value"], 0.0)  # a real zero: there were tasks and no repeats

    def test_cards_counted_and_unknown_versions_skipped(self):
        write(self.signals, [
            sig("2026-12-01T10:00:00Z", "card", source="guard", outcome="approved", card_class="install"),
            sig("2026-12-01T10:00:00Z", "card", source="guard", outcome="approved", card_class="install"),
            sig("2026-12-01T11:00:00Z", "card", source="guard", outcome="denied", card_class="message"),
            {"v": 2, "ts": "2026-12-01T10:00:00Z", "kind": "card", "outcome": "approved"},
        ], extra="not json\n")
        m = self.compute()
        self.assertEqual(m["cards_approved"]["value"], 2)
        self.assertEqual(m["cards_denied"]["value"], 1)
        self.assertEqual(m["cards_expired"]["value"], 0)
        self.assertEqual(m["cards_approved"]["skipped_rows"], 2)
        self.assertIsNone(m["repeat_correction_rate"]["value"])
        self.assertEqual(m["repeat_correction_rate"]["reason"], "no tasks in the window")

    def test_undo_rate_of_learned_changes(self):
        write(self.signals, [
            sig("2026-12-02T10:00:00Z", "unlearn_request", ref="A-0031"),
            sig("2026-12-02T10:00:00Z", "unlearn_request", ref="L-0040"),
        ])
        base = {"v": 1, "target": "workspace/LESSONS.md", "sha256_before": "a", "sha256_after": "b", "snapshot": "x", "gate": "pass", "second": "agree"}
        write(self.applied, [
            {**base, "ts": "2026-12-01T10:00:00Z", "change": "A-0031", "lesson": "L-0012", "mode": "auto"},
            {**base, "ts": "2026-12-01T10:00:00Z", "change": "A-0032", "lesson": "L-0040", "mode": "auto"},
            {**base, "ts": "2026-12-01T10:00:00Z", "change": "A-0033", "lesson": "L-0041", "mode": "propose"},
            {**base, "ts": "2026-12-01T10:00:00Z", "change": "A-0034", "lesson": "L-0042", "mode": "auto"},
            {**base, "ts": "2026-12-01T10:00:00Z", "change": "A-0035", "lesson": "L-0043", "mode": "shadow"},
        ])
        u = self.compute()["undo_rate_learned"]
        self.assertEqual((u["n"], u["undone"], u["value"]), (4, 2, 0.5))

    def test_dry_run_prints_and_writes_nothing(self):
        write(self.signals, [sig("2026-12-01T10:00:00Z", "correction", turn="t1", simhash=A)])
        code, out = run(["--signals", str(self.signals), "--applied", str(self.applied), "--out", str(self.out), "--dry-run"])
        self.assertEqual(code, 0)
        rows = [json.loads(l) for l in out.splitlines()]
        self.assertEqual({r["run"] for r in rows}.__len__(), 1)
        self.assertTrue(all(r["v"] == 1 and r["ts"] == NOW for r in rows))
        self.assertFalse(self.out.exists())

    def test_writes_append_with_private_modes(self):
        write(self.signals, [sig("2026-12-01T10:00:00Z", "undo", turn="t1")])
        args = ["--signals", str(self.signals), "--applied", str(self.applied), "--out", str(self.out)]
        run(args)
        run(args)
        rows = [json.loads(l) for l in self.out.read_text().splitlines()]
        self.assertEqual(len({r["run"] for r in rows}), 2)
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.out.parent.stat().st_mode), 0o700)

    def test_env_overrides_paths(self):
        lab = self.d / "envlab"
        old = {k: os.environ.get(k) for k in ("JORAH_LEARNING_DIR", "JORAH_LAB_DIR")}
        os.environ["JORAH_LEARNING_DIR"] = str(self.d)
        os.environ["JORAH_LAB_DIR"] = str(lab)
        try:
            write(self.signals, [sig("2026-12-01T10:00:00Z", "undo", turn="t1")])
            run([])
            self.assertTrue((lab / "metrics.jsonl").exists())
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
