import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import score  # noqa: E402

CORPUS = HERE.parent / "corpus"
QUESTIONS = HERE.parent / "recall.jsonl"


def status(provider="none", vector=False, dirty=False, identity="valid", probe=False, mode=None,
           files=7, chunks=25, vstate=None):
    return [{
        "agentId": "memeval",
        "status": {
            "dirty": dirty,
            "files": files,
            "chunks": chunks,
            "provider": provider,
            "vector": {"available": vector, "semanticAvailable": vector,
                       "index": {"state": vstate or ("complete" if vector else "empty")}},
            "custom": {"indexIdentity": {"status": identity},
                       "searchMode": mode or ("fts-only" if not vector else "hybrid")},
        },
        "embeddingProbe": {"ok": probe},
    }]


def rec(qid, rep, results, ms=100.0, exit=0, **extra):
    return {"id": qid, "rep": rep, "ms": ms, "exit": exit, "out": json.dumps({"results": results, **extra})}


class CorpusTest(unittest.TestCase):
    def test_every_anchor_matches_one_line(self):
        for q in score.load_questions(QUESTIONS):
            with self.subTest(q=q["id"]):
                self.assertGreater(score.anchor_line(CORPUS, q["path"], q["anchor"]), 0)

    def test_twenty_questions_in_three_kinds(self):
        qs = score.load_questions(QUESTIONS)
        self.assertEqual(len(qs), 20)
        kinds = [q["kind"] for q in qs]
        self.assertEqual((kinds.count("fact"), kinds.count("paraphrase"), kinds.count("hard")), (8, 6, 6))

    def test_ambiguous_anchor_refused(self):
        with self.assertRaises(ValueError):
            score.anchor_line(CORPUS, "MEMORY.md", "adam-said")


class HitTest(unittest.TestCase):
    def test_line_range_or_snippet(self):
        self.assertTrue(score.is_hit({"path": "a.md", "startLine": 3, "endLine": 5}, "a.md", 4, "x"))
        self.assertTrue(score.is_hit({"path": "a.md", "startLine": 9, "endLine": 9, "snippet": "has x"}, "a.md", 4, "x"))
        self.assertFalse(score.is_hit({"path": "b.md", "startLine": 4, "endLine": 4}, "a.md", 4, "x"))
        self.assertFalse(score.is_hit({"path": "a.md", "startLine": 5, "endLine": 6}, "a.md", 4, "x"))

    def test_rank_only_counts_top_five(self):
        miss = {"path": "z.md", "startLine": 1, "endLine": 1}
        hit = {"path": "a.md", "startLine": 4, "endLine": 4}
        self.assertEqual(score.rank([miss, hit], "a.md", 4, "x"), 2)
        self.assertIsNone(score.rank([miss] * 5 + [hit], "a.md", 4, "x"))

    def test_percentile(self):
        self.assertIsNone(score.percentile([], 95))
        self.assertEqual(score.percentile([1, 2, 3, 4], 50), 2)
        self.assertEqual(score.percentile(list(range(1, 21)), 95), 19)


class StatusTest(unittest.TestCase):
    def test_keyword_ready(self):
        self.assertIsNone(score.status_problem(status(), "none"))

    def test_local_needs_vectors(self):
        self.assertIn("vector", score.status_problem(status("local"), "local"))
        self.assertIsNone(score.status_problem(status("local", vector=True, probe=True), "local"))
        self.assertIn("probe", score.status_problem(status("local", vector=True), "local"))
        self.assertIn("fts-only", score.status_problem(status("local", vector=True, probe=True, mode="fts-only"), "local"))

    def test_empty_or_partial_index_is_not_ready(self):
        self.assertIn("empty", score.status_problem(status(chunks=0), "none"))
        self.assertIn("empty", score.status_problem(status(files=0), "none"))
        self.assertIn("complete", score.status_problem(
            status("local", vector=True, probe=True, vstate="indexing"), "local"))

    def test_other_agent_status_ignored(self):
        other = status()
        other[0]["agentId"] = "main"
        self.assertIn("memeval", score.status_problem(other, "none"))
        self.assertIsNone(score.status_problem(status()[0], "none"))

    def test_question_without_runs_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.md").write_text("x anchor\n", encoding="utf-8")
            qs = [{"id": 1, "kind": "fact", "path": "a.md", "anchor": "anchor"}]
            s = score.summarize(qs, Path(tmp), [rec(1, 0, [])], status(), "none")
            self.assertIsNone(s["hit_at_5"])
            self.assertIn("no scored searches", s["problems"][0])

    def test_wrong_provider_dirty_or_identity(self):
        self.assertIn("provider", score.status_problem(status("none"), "local"))
        self.assertIn("dirty", score.status_problem(status(dirty=True), "none"))
        self.assertIn("identity", score.status_problem(status(identity="stale"), "none"))


class SummaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "a.md").write_text("one\nthe anchor here\nthree\n", encoding="utf-8")
        self.corpus = root
        self.qs = [{"id": 1, "kind": "fact", "path": "a.md", "anchor": "anchor here"}]
        self.hit = [{"path": "a.md", "startLine": 2, "endLine": 2}]

    def tearDown(self):
        self.tmp.cleanup()

    def test_warmup_excluded_and_scored(self):
        recs = [rec(1, 0, [], ms=9999), rec(1, 1, self.hit, ms=10), rec(1, 2, self.hit, ms=20), rec(1, 3, self.hit, ms=30)]
        s = score.summarize(self.qs, self.corpus, recs, status(), "none")
        self.assertTrue(s["valid"], s["problems"])
        self.assertEqual((s["hit_at_1"], s["hit_at_5"]), (1, 1))
        self.assertEqual(s["timings_ms"]["n"], 3)
        self.assertEqual(s["timings_ms"]["max"], 30)

    def test_stale_result_is_unknown_not_zero(self):
        recs = [rec(1, 1, [], stale=True, warning="w")]
        s = score.summarize(self.qs, self.corpus, recs, status(), "none")
        self.assertFalse(s["valid"])
        self.assertIsNone(s["hit_at_5"])

    def test_failed_search_is_unknown(self):
        recs = [{"id": 1, "rep": 1, "ms": 5, "exit": 1, "out": ""}]
        s = score.summarize(self.qs, self.corpus, recs, status(), "none")
        self.assertIsNone(s["hit_at_5"])
        self.assertIn("non-zero", s["problems"][0])

    def test_unready_vectors_invalidate_local(self):
        recs = [rec(1, 1, self.hit)]
        s = score.summarize(self.qs, self.corpus, recs, status("local"), "local")
        self.assertFalse(s["valid"])

    def test_flaky_rank_flagged(self):
        miss = [{"path": "b.md", "startLine": 1, "endLine": 1}]
        recs = [rec(1, 1, self.hit), rec(1, 2, miss)]
        s = score.summarize(self.qs, self.corpus, recs, status(), "none")
        self.assertIn("differs", " ".join(s["problems"]))


def grec(qid, rep, results, ms, base_ms, base_exit=0, llama="111:52900:jorah-dev-memeval.service", wrap=None, **extra):
    r = rec(qid, rep, results, ms=ms, **extra)
    if wrap:
        r["out"] = json.dumps({wrap: json.loads(r["out"])})
    r.update({"base_ms": base_ms, "base_exit": base_exit, "llama": llama})
    return r


class GatewayTest(unittest.TestCase):
    LOCAL = dict(provider="local", vector=True, probe=True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.corpus = Path(self.tmp.name)
        (self.corpus / "a.md").write_text("one\ntarget line\nthree\n", encoding="utf-8")
        self.qs = [{"id": 1, "kind": "fact", "path": "a.md", "anchor": "target"}]
        self.hit = [{"path": "a.md", "startLine": 2, "endLine": 2}]

    def tearDown(self):
        self.tmp.cleanup()

    def run_local(self, recs):
        return score.summarize(self.qs, self.corpus, recs, status(**self.LOCAL), "local")

    def test_paired_difference_and_gate_pass(self):
        recs = [grec(1, 0, self.hit, 3000, 1000)] + [grec(1, r, self.hit, 1000 + 100 * r, 900) for r in (1, 2, 3)]
        s = self.run_local(recs)
        self.assertTrue(s["valid"], s["problems"])
        gw = s["gateway"]
        self.assertEqual(gw["paired_ms"]["n"], 3)
        self.assertEqual(gw["paired_ms"]["p95"], 400)
        self.assertEqual(gw["raw_ms"]["max"], 1300)
        self.assertEqual(gw["first_time"]["paired_ms"]["p95"], 2000)
        self.assertTrue(gw["llama_stable"])
        self.assertIs(gw["gate"]["pass"], True)

    def test_gate_fails_over_limit(self):
        recs = [grec(1, r, self.hit, 3000, 1000) for r in (0, 1, 2, 3)]
        self.assertIs(self.run_local(recs)["gateway"]["gate"]["pass"], False)

    def test_wrapped_gateway_output_is_unwrapped(self):
        recs = [grec(1, r, self.hit, 1000, 900, wrap="result") for r in (0, 1, 2, 3)]
        s = self.run_local(recs)
        self.assertTrue(s["valid"], s["problems"])
        self.assertEqual(s["hit_at_1"], 1)

    def test_failed_health_makes_gate_unknown(self):
        recs = [grec(1, r, self.hit, 1000, 900) for r in (0, 1, 2)] + [grec(1, 3, self.hit, 1000, 900, base_exit=1)]
        s = self.run_local(recs)
        self.assertFalse(s["valid"])
        self.assertIsNone(s["gateway"]["gate"]["pass"])
        self.assertIsNone(s["hit_at_5"])

    def test_missing_reps_make_gate_unknown(self):
        recs = [grec(1, r, self.hit, 1000, 900) for r in (0, 1, 2)]
        self.assertIsNone(self.run_local(recs)["gateway"]["gate"]["pass"])

    def test_fts_fallback_invalidates_local(self):
        recs = [grec(1, r, self.hit, 1000, 900, searchMode="fts-only") for r in (0, 1, 2, 3)]
        s = self.run_local(recs)
        self.assertFalse(s["valid"])
        self.assertIsNone(s["gateway"]["gate"]["pass"])

    def test_failed_first_time_search_reported(self):
        bad = grec(1, 0, self.hit, 1000, 900)
        bad["exit"] = 1
        s = self.run_local([bad] + [grec(1, r, self.hit, 1000, 900) for r in (1, 2, 3)])
        self.assertIn("rep 0", " ".join(s["problems"]))

    def test_changed_llama_process_not_stable(self):
        recs = [grec(1, r, self.hit, 1000, 900, llama=f"{100 + r}:52900:u") for r in (0, 1, 2, 3)]
        self.assertFalse(self.run_local(recs)["gateway"]["llama_stable"])

    def test_keyword_mode_has_no_gate(self):
        recs = [grec(1, r, self.hit, 1000, 900, llama="") for r in (0, 1, 2, 3)]
        s = score.summarize(self.qs, self.corpus, recs, status(), "none")
        self.assertTrue(s["valid"], s["problems"])
        self.assertIsNone(s["gateway"]["gate"]["pass"])
        self.assertFalse(s["gateway"]["gate"]["applies"])


if __name__ == "__main__":
    unittest.main()
