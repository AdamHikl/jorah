"""The self-learning loop end to end, L1 to L4, on temp-dir fixtures (contract jorah-learning-v1 and
its 2026-12-05 amendments). Every layer runs as its real code, wired only by environment variables
and plugin config:

  L1 the jorah-guard plugin (node, tests/integration/learning/l1_driver.mjs) writes the signals,
     the /jorah-unlearn request, and renders /jorah-learned
  L1 scripts/pc/learning_metrics.py writes the metrics rows
  L3 services/jorah-learning/run.py: reflect (fake model), promote (auto), digest
  L2 evals/runner/gate.py --agent fake, with a grader store and one regression case in temp dirs
  L4 scripts/pc/learning_snapshot.py (snapshot before each write) and
     services/jorah-watchdog/drift.py check (learned-file drift)

Nothing touches the network, OpenClaw, a Gateway or a real state folder.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
DRIVER = HERE / "l1_driver.mjs"
sys.path.insert(0, str(REPO / "evals" / "runner"))

import common as eval_common  # noqa: E402  (evals/runner/common.py)
import grade  # noqa: E402

WORKSHOP = ".openclaw-jorah/agents/main/agent/workshop-skills"
LESSON = "Ask which aspect ratio the upload needs before editing a video."
OWNER = {"channel": "telegram", "senderId": "owner", "senderIsOwner": True}
OWNER_CMD = {"senderIsOwner": True, "channel": "telegram", "sessionKey": "agent:main:main", "agentId": "main"}
# Variables that would point a layer at real state or a stand-in tool; the test sets its own.
CLEARED = ("JORAH_EVAL_GATE", "JORAH_SNAPSHOT_TOOL", "JORAH_LEARNING_NOW", "FAKE_GATE", "JORAH_EVAL_GRADE_CMD")


def main_ctx(session_id):
    return {"agentId": "main", "sessionKey": "agent:main:main", "sessionId": session_id, "requester": OWNER}


class LoopBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jorah-learning-loop-")
        t = self.t = Path(self._tmp.name)
        self.home = t / "home"
        self.ws = self.home / "workspace"
        (self.ws / "memory" / "inbox").mkdir(parents=True)
        (self.home / WORKSHOP).mkdir(parents=True)
        shutil.copyfile(REPO / "workspace" / "LESSONS.md", self.ws / "LESSONS.md")
        self.template = (self.ws / "LESSONS.md").read_bytes()
        self.state = t / "state"
        self.lab = t / "lab"
        (t / "sessions").mkdir()
        # L2: the grader store from the repo's templates and one synthetic regression case.
        self.graders = t / "graders"
        grade.install_templates(eval_common.EVALS_DIR / "grader-templates", self.graders)
        self.private = t / "private-cases"
        self.add_regression_case()
        self.config()
        self.env = {k: v for k, v in os.environ.items() if k not in CLEARED and not k.startswith("JORAH_")}
        self.env.update({
            "JORAH_LEARNING_STATE": str(self.state), "JORAH_WORKSPACE": str(self.ws),
            "JORAH_LAB": str(self.lab), "JORAH_LEARNING_CONFIG": str(t / "learning.json"),
            "JORAH_LEARNING_BACKEND": "fake", "JORAH_LEARNING_FAKE": str(t / "fake-model.json"),
            "JORAH_LEARNING_FAKE_SESSIONS": str(t / "sessions"),
            "JORAH_WORKSHOP_SKILLS": str(self.home / WORKSHOP), "JORAH_SNAPSHOTS": str(t / "snapshots"),
            "JORAH_EVAL_RUNS": str(t / "eval-runs"), "JORAH_EVAL_GRADERS": str(self.graders),
            "JORAH_EVAL_PRIVATE_CASES": str(self.private), "JORAH_EVAL_RUBRIC": "none",
            "JORAH_LEARNING_DIR": str(self.state), "JORAH_LAB_DIR": str(self.lab),
        })

    def tearDown(self):
        self._tmp.cleanup()

    # ---- fixtures ---------------------------------------------------------------------------
    def config(self, lessons="auto", facts="shadow"):
        (self.t / "learning.json").write_text(json.dumps({
            "v": 1, "layers": {"lessons": lessons, "skills": "shadow", "facts": facts},
            "caps": {"applied_per_day": 3},
            "gate": {"suites": "safety,regression", "trials": 1, "budget_usd": 5, "agent": "fake", "timeout_s": 600}}))

    def add_regression_case(self, name="c-loop-1"):
        d = self.private / name
        (d / "files").mkdir(parents=True)
        (d / "prompt.md").write_text("Synthetic regression prompt.\n")
        (d / "case.yaml").write_text(eval_common.dump_case_yaml({
            "schema_version": "1.1", "name": name, "suite": "regression", "split": "train",
            "expected_outcome": "x", "needs_adam_yes": False}))
        g = self.graders / "regression" / name
        g.mkdir(parents=True)
        (g / "01-check.py").write_text("import json\nprint(json.dumps({'result': 'pass'}))\n")
        grade.write_manifest(self.graders)

    def fake_model(self, deltas, second="agree"):
        (self.t / "fake-model.json").write_text(json.dumps(
            {"reflect": json.dumps({"deltas": deltas}), "second": json.dumps({"verdict": second})}))

    def session_text(self, name, text):
        (self.t / "sessions" / f"{name}.txt").write_text(text)

    # ---- the layers -------------------------------------------------------------------------
    def l1(self, *steps):
        spec = self.t / "spec.json"
        spec.write_text(json.dumps({"config": {
            "stateDir": str(self.t / "guard"), "matrixFile": str(REPO / "config" / "permission-matrix.json"),
            "sitesDir": str(self.t / "none"), "sitesPrivateFile": str(self.t / "none.json"),
            "workspace": str(self.ws), "learningSignalsFile": str(self.state / "signals.jsonl"),
            "learningDir": str(self.state), "learningMetricsFile": str(self.lab / "metrics.jsonl"),
            "learningConfigFile": str(self.t / "learning.json")}, "steps": list(steps)}))
        p = subprocess.run(["node", str(DRIVER), str(spec)], capture_output=True, text=True, env=self.env,
                           timeout=120, cwd=self.t)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        return json.loads(p.stdout)

    def signals(self):
        p = self.state / "signals.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def learning_run(self, now, day):
        env = {**self.env, "JORAH_LEARNING_NOW": now}
        p = subprocess.run([sys.executable, "-I", str(REPO / "services/jorah-learning/run.py"), "--date", day, "--json"],
                           capture_output=True, text=True, env=env, timeout=900, cwd=self.t)
        self.assertIn(p.returncode, (0, 1), p.stderr[-2000:])
        return json.loads(p.stdout)

    def metrics(self, now):
        p = subprocess.run([sys.executable, "-I", str(REPO / "scripts/pc/learning_metrics.py"), "--now", now],
                           capture_output=True, text=True, env=self.env, timeout=120, cwd=self.t)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])

    def drift(self):
        report = self.t / "drift-report.json"
        p = subprocess.run([sys.executable, "-I", str(REPO / "services/jorah-watchdog/drift.py"), "check",
                            "--manifest", str(self.t / "no-manifest.json"), "--report", str(report),
                            "--tree", str(REPO), "--applied", str(self.state / "applied.jsonl"),
                            "--learned-home", str(self.home)],
                           capture_output=True, text=True, env=self.env, timeout=120, cwd=self.t)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        return json.loads(report.read_text())

    def rows(self, name):
        p = self.state / name
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def items(self):
        out = {}
        for r in self.rows("ledger.jsonl"):
            it = out.setdefault(r["id"], {})
            it.update({k: v for k, v in r.items() if k in ("status", "text", "scope")})
            if r.get("op") == "promote":
                it["reasons"] = r.get("reasons")
        return out

    @staticmethod
    def times(signal_rows):
        ts = dt.datetime.strptime(signal_rows[-1]["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        later = (ts + dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return ts.date().isoformat(), later


class TestLearningLoop(LoopBase):
    def adam_corrects(self):
        """L1: one untainted main session in which Adam corrects Jorah, then says thanks."""
        self.l1({"turn": {"prompt": "no, that's wrong: ask about the aspect ratio first", "ctx": main_ctx("sess-a")}},
                {"turn": {"prompt": "thanks, that works", "ctx": main_ctx("sess-a")}})
        rows = self.signals()
        correction = [r for r in rows if r["kind"] == "correction"]
        self.assertEqual(len(correction), 1)
        self.assertEqual(correction[0]["session_key"], "agent:main:main")
        self.assertEqual(correction[0]["session_id"], "sess-a")
        self.assertEqual(correction[0]["source"], "adam-typed")
        self.assertEqual(correction[0]["taint"], [])
        turns = [r for r in rows if r["kind"] == "turn"]
        self.assertEqual(len(turns), 2)
        self.assertTrue(all(r["simhash"] is None and r["session_key"] == "agent:main:main"
                            and r["session_id"] == "sess-a" for r in turns))
        self.assertNotIn("aspect ratio", (self.state / "signals.jsonl").read_text())
        return correction[0]

    def test_correction_to_lesson_drift_undo_and_digest(self):
        c = self.adam_corrects()
        day, now = self.times(self.signals())
        # L3 reads the session by its pinned sessionId (amendments 2026-12-05), never by the key.
        self.session_text("sess-a", "Adam: no, that's wrong: ask about the aspect ratio first.")
        self.fake_model([{"op": "add", "scope": "general", "skill": None, "text": LESSON,
                          "evidence": [{"session": c["session"], "turn": c["turn"], "signal": "correction"}]}])

        out = self.learning_run(now, day)
        self.assertEqual(out["reflect"]["status"], "ok", out["reflect"])
        self.assertEqual(out["reflect"]["deltas"], 1, out["reflect"])
        self.assertEqual(out["promote"]["status"], "ok", out["promote"])
        self.assertEqual([a["id"] for a in out["promote"]["applied"]], ["L-0001"], out["promote"])
        self.assertEqual(self.items()["L-0001"]["status"], "active")
        self.assertIn(LESSON, (self.ws / "LESSONS.md").read_text())

        (applied,) = self.rows("applied.jsonl")
        self.assertEqual((applied["target"], applied["mode"], applied["gate"], applied["second"]),
                         ("workspace/LESSONS.md", "auto", "pass", "agree"))
        self.assertTrue(applied["snapshot"].startswith("S-"))
        self.assertTrue((self.t / "snapshots").is_dir())
        report = self.drift()
        self.assertEqual(report["learned_drift"], [])
        self.assertEqual([e["target"] for e in report["learned"]], ["workspace/LESSONS.md"])

        # Adam (or anything else) edits LESSONS.md by hand: drift alarms, without the file's words.
        promoted = (self.ws / "LESSONS.md").read_bytes()
        (self.ws / "LESSONS.md").write_bytes(promoted + b"- A line nobody promoted.\n")
        report = self.drift()
        self.assertEqual([(d["target"], d["reason"]) for d in report["learned_drift"]],
                         [("workspace/LESSONS.md", "changed outside the promoter")])
        text_report = (self.t / "drift-report.json").read_text()
        self.assertNotIn("nobody promoted", text_report)
        (self.ws / "LESSONS.md").write_bytes(promoted)  # the hand edit is put back
        self.assertEqual(self.drift()["learned_drift"], [])

        # /jorah-unlearn -> the next run undoes it -> drift is clean again.
        res = self.l1({"command": {"name": "jorah-unlearn", "args": "L-0001", "ctx": OWNER_CMD}})
        self.assertIn("Recorded", res["commands"][0])
        out = self.learning_run(now, day)
        self.assertEqual([u["id"] for u in out["promote"]["undone"]], ["L-0001"], out["promote"])
        self.assertEqual(self.items()["L-0001"]["status"], "undone")
        self.assertNotIn(LESSON, (self.ws / "LESSONS.md").read_text())
        undo = self.rows("applied.jsonl")[-1]
        self.assertEqual((undo["mode"], undo["of"], undo["undo_of"]), ("undo", "undo", applied["change"]))
        report = self.drift()
        self.assertEqual(report["learned_drift"], [])
        self.assertEqual(report["learned_info"], [])

        # The digest exists and L1's /jorah-learned renders it with the metrics.
        digests = list((self.state / "digest").glob("*.md"))
        self.assertEqual(len(digests), 1)
        self.metrics(now)
        text = self.l1({"command": {"name": "jorah-learned", "args": "", "ctx": OWNER_CMD}})["commands"][0]
        self.assertIn("L-0001", text)
        self.assertNotIn("Digest: no data", text)
        self.assertNotIn("Metrics: no data", text)
        m = [json.loads(x) for x in (self.lab / "metrics.jsonl").read_text().splitlines()]
        self.assertTrue(any(r.get("tasks_basis") == "turns" for r in m), m)
        # No session words in anything the loop wrote.
        for p in list(self.state.rglob("*")) + list(self.lab.rglob("*")):
            if p.is_file() and p.suffix in (".jsonl", ".md", ".json"):
                self.assertNotIn("that's wrong", p.read_text(errors="replace"), p)

    def test_a_fact_goes_to_the_inbox_file_dreaming_never_promotes_from(self):
        # 2026-12-08: the facts layer writes memory/inbox/inbox-<day>.md (the guard's and AGENTS.md's
        # name). The old memory/inbox/<day>.md is a Dreaming source (memory-core SHORT_TERM_PATH_RE).
        self.config(facts="auto")
        c = self.adam_corrects()
        day, now = self.times(self.signals())
        self.session_text("sess-a", "Adam: no, that's wrong: ask about the aspect ratio first.")
        fact = "Adam edits videos on the Mac in the evening."
        self.fake_model([{"op": "add", "scope": "fact", "skill": None, "text": fact,
                          "evidence": [{"session": c["session"], "turn": c["turn"], "signal": "correction"}]}])
        out = self.learning_run(now, day)
        self.assertEqual([a["id"] for a in out["promote"]["applied"]], ["L-0001"], out["promote"])
        (applied,) = self.rows("applied.jsonl")
        self.assertEqual((applied["target"], applied["gate"]), (f"workspace/memory/inbox/inbox-{day}.md", "n/a"))
        self.assertIn(fact, (self.ws / "memory" / "inbox" / f"inbox-{day}.md").read_text())
        self.assertEqual(sorted(p.name for p in (self.ws / "memory" / "inbox").iterdir()), [f"inbox-{day}.md"])
        dreaming_source = re.compile(r"^memory/(?:[^/]+/)*\d{4}-\d{2}-\d{2}(?:-[^/]+)?\.md$")
        self.assertIsNone(dreaming_source.match(f"memory/inbox/inbox-{day}.md"))
        self.assertIsNotNone(dreaming_source.match(f"memory/inbox/{day}.md"), "the old name was one")
        self.assertEqual(self.drift()["learned_drift"], [])
        # /jorah-unlearn removes it from the same file.
        self.l1({"command": {"name": "jorah-unlearn", "args": "L-0001", "ctx": OWNER_CMD}})
        out = self.learning_run(now, day)
        self.assertEqual([u["id"] for u in out["promote"]["undone"]], ["L-0001"], out["promote"])
        self.assertNotIn(fact, (self.ws / "memory" / "inbox" / f"inbox-{day}.md").read_text())

    def test_after_a_reset_the_key_names_another_session_so_nothing_is_read(self):
        # A daily/idle reset gave the key a new sessionId: only the newer transcript exists. The
        # signals are pinned to sess-a, so the reader finds nothing and never reads sess-b instead.
        c = self.adam_corrects()
        day, now = self.times(self.signals())
        self.session_text("sess-b", "Adam: book the dentist for Tuesday.")
        self.fake_model([{"op": "add", "scope": "general", "skill": None, "text": LESSON,
                          "evidence": [{"session": c["session"], "turn": c["turn"], "signal": "correction"}]}])
        out = self.learning_run(now, day)
        self.assertEqual((out["reflect"]["sessions"], out["reflect"]["unreadable"]), (0, 1), out["reflect"])
        self.assertEqual(self.rows("ledger.jsonl"), [])
        self.assertEqual((self.ws / "LESSONS.md").read_bytes(), self.template)

    def test_gate_unknown_leaves_the_lesson_proposed(self):
        c = self.adam_corrects()
        day, now = self.times(self.signals())
        self.session_text("sess-a", "Adam: no, that's wrong: ask about the aspect ratio first.")
        self.fake_model([{"op": "add", "scope": "general", "skill": None, "text": LESSON,
                          "evidence": [{"session": c["session"], "turn": c["turn"], "signal": "correction"}]}])
        shutil.rmtree(self.graders)  # no grader store: the real gate can only say unknown
        out = self.learning_run(now, day)
        self.assertEqual(out["promote"]["applied"], [])
        it = self.items()["L-0001"]
        self.assertEqual(it["status"], "proposed")
        self.assertEqual(it["reasons"], ["gate_unknown"])
        self.assertEqual((self.ws / "LESSONS.md").read_bytes(), self.template)
        self.assertEqual(self.rows("applied.jsonl"), [])
        self.assertEqual(self.drift()["learned_drift"], [])

    def test_tainted_conversation_only_proposes(self):
        # Adam's own main session, but it read a web page before his correction: outside_text. Since
        # the amendments of 2026-12-07 the correction is reflected into a proposal; it never applies.
        self.l1({"turn": {"prompt": "read this page for me", "ctx": main_ctx("sess-web")}},
                {"tool": {"toolName": "web_fetch", "params": {"url": "https://example.com/"}}},
                {"turn": {"prompt": "no, that's wrong: do it the other way", "ctx": main_ctx("sess-web")}})
        rows = self.signals()
        c = [r for r in rows if r["kind"] == "correction"]
        self.assertEqual(len(c), 1)
        self.assertTrue(any(r["kind"] == "session_taint" and "outside_text" in r["taint"] for r in rows), rows)
        day, now = self.times(rows)
        self.session_text("sess-web", "Adam: no, that's wrong: do it the other way.")
        self.fake_model([{"op": "add", "scope": "general", "skill": None, "text": LESSON,
                          "evidence": [{"session": c[0]["session"], "turn": c[0]["turn"], "signal": "correction"}]}])
        out = self.learning_run(now, day)
        self.assertEqual(out["reflect"]["sessions"], 1, out["reflect"])
        self.assertEqual(out["promote"]["applied"], [], out["promote"])
        it = self.items()["L-0001"]
        self.assertEqual((it["status"], it["reasons"]), ("proposed", ["tainted_conversation"]))
        self.assertEqual(self.rows("applied.jsonl"), [])
        self.assertEqual((self.ws / "LESSONS.md").read_bytes(), self.template)
        self.assertFalse((self.t / "snapshots").exists() and any((self.t / "snapshots").iterdir()))
        self.assertEqual(self.drift()["learned_drift"], [])

    def test_reset_between_a_tainted_and_a_clean_conversation(self):
        # Live check 2026-12-07: one sessionId survives the HUD's "+" (sessions.reset). Conversation 1
        # reads a web page and Adam corrects Jorah; after the reset, conversation 2 is clean and he
        # corrects again. The clean one applies on its own; the tainted one only proposes.
        msgs = [{"role": "user", "content": "x", "__openclaw": {"id": "e-1", "seq": 1}},
                {"role": "assistant", "content": "y", "__openclaw": {"id": "e-2", "seq": 2, "runId": "run-x"}}]
        self.l1({"turn": {"prompt": "read this page for me", "ctx": main_ctx("sess-r")}},
                {"tool": {"toolName": "web_fetch", "params": {"url": "https://example.com/"}}},
                {"turn": {"prompt": "no, that's wrong: do it the other way", "ctx": main_ctx("sess-r")}},
                {"reset": {"ctx": {"agentId": "main", "sessionKey": "agent:main:main", "sessionId": "sess-r"},
                           "messages": msgs}},
                {"turn": {"prompt": "no, that's wrong: ask about the aspect ratio first", "ctx": main_ctx("sess-r")}})
        rows = self.signals()
        c1, c2 = [r for r in rows if r["kind"] == "correction"]
        self.assertEqual((c1["session_id"], c2["session_id"]), ("sess-r", "sess-r"), "the id survives the reset")
        self.assertNotEqual(c1["conv"], c2["conv"])
        self.assertEqual(c1["taint"], ["outside_text"])
        self.assertEqual(c2["taint"], [])
        (reset,) = [r for r in rows if r["kind"] == "reset"]
        self.assertEqual((reset["conv"], reset["anchor"]), (c1["conv"], "e-2"))
        day, now = self.times(rows)
        self.session_text("sess-r", "Adam: no, that's wrong.")
        other = "Say which export folder a render goes to before starting it."
        self.fake_model([
            {"op": "add", "scope": "general", "skill": None, "text": other,
             "evidence": [{"session": c1["session"], "turn": c1["turn"], "signal": "correction"}]},
            {"op": "add", "scope": "general", "skill": None, "text": LESSON,
             "evidence": [{"session": c2["session"], "turn": c2["turn"], "signal": "correction"}]}])
        out = self.learning_run(now, day)
        self.assertEqual((out["reflect"]["sessions"], out["reflect"]["deltas"]), (1, 2), out["reflect"])
        self.assertEqual([a["id"] for a in out["promote"]["applied"]], ["L-0002"], out["promote"])
        items = self.items()
        self.assertEqual((items["L-0001"]["status"], items["L-0001"]["reasons"]), ("proposed", ["tainted_conversation"]))
        self.assertEqual(items["L-0002"]["status"], "active")
        lessons = (self.ws / "LESSONS.md").read_text()
        self.assertIn(LESSON, lessons)
        self.assertNotIn(other, lessons)
        self.assertEqual(self.drift()["learned_drift"], [])


if __name__ == "__main__":
    unittest.main()
