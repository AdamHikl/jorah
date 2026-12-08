"""Dreaming with voice (2026-12-08): the reviewed patch, the invariants every config patch must keep,
and the read-only live check (scripts/pc/dreaming_voice_check.py) on a synthetic PC.

Offline only. What these can't prove (the live schema, the restart, real promotions) is listed in
docs/evidence/learning/L4/dreaming-voice-2026-12-08.md."""

import contextlib
import importlib.util
import io
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PATCH = ROOT / "config/pc/dreaming-voice-safe.patch.json5"
spec = importlib.util.spec_from_file_location("dreaming_voice_check", ROOT / "scripts/pc/dreaming_voice_check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

# Keys the live 2026.11.6 schema lists under plugins.entries.memory-core.config.dreaming.phases.deep
# (`openclaw --profile jorah config schema`, read-only, 2026-12-08).
DEEP_KEYS = {"enabled", "limit", "minScore", "minRecallCount", "minUniqueQueries", "recencyHalfLifeDays",
             "maxAgeDays", "maxPromotedSnippetTokens", "maxPriorEntryLossFraction", "execution"}
DREAMING_KEYS = {"enabled", "frequency", "model", "timezone", "verboseLogging", "storage", "execution", "phases"}


def json5(text):
    """Enough JSON5 for this repo's patches: // comments, bare keys, trailing commas."""
    out, i, n, in_str = [], 0, len(text), None
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\":
                out.append(text[i + 1])
                i += 1
            elif c == in_str:
                in_str = None
        elif c in "\"'":
            in_str = c
            out.append(c)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        else:
            out.append(c)
        i += 1
    s = "".join(out)
    s = re.sub(r"([{,]\s*)([A-Za-z_$][\w$]*)\s*:", r'\1"\2":', s)
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def dreaming_of(patch):
    return patch["plugins"]["entries"]["memory-core"]["config"]["dreaming"]


class ThePatch(unittest.TestCase):
    def setUp(self):
        self.patch = json5(PATCH.read_text(encoding="utf-8"))
        self.dreaming = dreaming_of(self.patch)

    def test_dreaming_stays_on(self):
        self.assertIs(self.dreaming["enabled"], True)

    def test_only_dreaming_is_touched(self):
        self.assertEqual(set(self.patch), {"plugins"})
        self.assertEqual(set(self.patch["plugins"]), {"entries"})
        self.assertEqual(set(self.patch["plugins"]["entries"]), {"memory-core"})
        self.assertEqual(set(self.patch["plugins"]["entries"]["memory-core"]["config"]), {"dreaming"})

    def test_keys_are_in_the_live_schema(self):
        self.assertLessEqual(set(self.dreaming), DREAMING_KEYS)
        self.assertLessEqual(set(self.dreaming["phases"]), {"light", "deep", "rem"})
        self.assertLessEqual(set(self.dreaming["phases"]["deep"]), DEEP_KEYS)

    def test_gates_still_need_real_searches(self):
        deep = self.dreaming["phases"]["deep"]
        self.assertGreaterEqual(deep["minUniqueQueries"], 1, "0 would let transcript (spoken) candidates through")
        self.assertGreaterEqual(deep["minRecallCount"], 1)
        self.assertTrue(0 < deep["minScore"] <= 1)
        self.assertNotIn("enabled", deep, "the deep phase is what promotes; leave it on")

    def test_header_has_dry_run_expected_and_undo(self):
        text = PATCH.read_text(encoding="utf-8")
        for word in ("Dry run:", "--dry-run", "Expected:", "Undo:", "dreaming-voice-2026-12-08.md"):
            self.assertIn(word, text)


class EveryPatchKeepsTheInvariants(unittest.TestCase):
    """No reviewed patch may reopen a way for spoken or outside text to reach MEMORY.md."""

    def patches(self):
        return sorted((ROOT / "config").rglob("*.patch.json5"))

    def code_of(self, path):
        return re.sub(r"//[^\n]*", "", path.read_text(encoding="utf-8"))

    def test_no_patch_drops_the_query_gate(self):
        for p in self.patches():
            for m in re.finditer(r"minUniqueQueries\s*:\s*(\d+)", self.code_of(p)):
                self.assertGreaterEqual(int(m.group(1)), 1, p.name)

    def test_no_patch_indexes_the_session_corpus_or_inbox_as_memory(self):
        for p in self.patches():
            code = self.code_of(p)
            for m in re.finditer(r"extraPaths\s*:\s*\[([^\]]*)\]", code):
                self.assertNotRegex(m.group(1), r"\.dreams|inbox", p.name)

    def test_no_patch_turns_on_the_session_memory_hook(self):
        # It writes memory/YYYY-MM-DD-HHMM.md transcript excerpts, which Dreaming promotes, unguarded.
        for p in self.patches():
            code = self.code_of(p)
            self.assertNotRegex(code, r'"session-memory"\s*:\s*\{[^}]*enabled\s*:\s*true', p.name)
            self.assertNotRegex(code, r"internal\s*:\s*\{[^}]*enabled\s*:\s*true", p.name)

    def test_the_other_memory_patches_still_parse(self):
        for name in ("dreaming-safe", "dreaming-thresholds", "memory-policy", "memory-embeddings-local"):
            json5((ROOT / f"config/pc/{name}.patch.json5").read_text(encoding="utf-8"))


class RulesMatchTheGuard(unittest.TestCase):
    def test_agents_md_names_the_new_inbox_and_the_recall_rule(self):
        text = (ROOT / "workspace/AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("memory/inbox/inbox-YYYY-MM-DD.md", text)
        self.assertNotIn("`memory/inbox/YYYY-MM-DD.md`", text)
        self.assertRegex(text, r"\*\*Recall:\*\* for his past or plans[^\n]*memory_search")

    def test_guard_pattern_is_openclaws(self):
        guard = (ROOT / "plugins/jorah-guard/lib/memory.js").read_text(encoding="utf-8")
        self.assertIn(r"const DREAMING_SOURCE = /^memory\/(?:[^/]+\/)*\d{4}-\d{2}-\d{2}(?:-[^/]+)?\.md$/;", guard)
        self.assertEqual(check.DREAMING_SOURCE.pattern, r"^memory/(?:[^/]+/)*\d{4}-\d{2}-\d{2}(?:-[^/]+)?\.md$")


class LiveCheck(unittest.TestCase):
    """dreaming_voice_check.py on a made-up PC: counts only, and the verdicts."""

    SID_MAIN = "11111111-2222-4333-8444-555555555555"
    SID_WARM = "66666666-7777-4888-8999-aaaaaaaaaaaa"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "workspace"
        (self.ws / "memory/.dreams/session-corpus").mkdir(parents=True)
        (self.ws / "memory/inbox").mkdir(parents=True)
        (self.ws / "memory/2026-12-07.md").write_text("x\n")
        (self.ws / "memory/inbox/inbox-2026-12-07.md").write_text("x\n")
        (self.ws / "memory/.dreams/session-corpus/2026-12-07.txt").write_text(
            f"[main/sessions/main/{self.SID_MAIN}#L1] User: [Spoken turn. ...] the plant needs water\n"
            f"[main/sessions/main/{self.SID_MAIN}#L2] Assistant: I'll remind you tonight.\n"
            f"[main/sessions/main/{self.SID_WARM}#L1] User: [Spoken turn. ...] Automatic warm-up\n"
            "not a corpus line\n")
        self.agent_db = self.root / "agent.sqlite"
        con = sqlite3.connect(self.agent_db)
        con.execute("create table session_windows (session_id text, session_key text)")
        con.executemany("insert into session_windows values (?, ?)",
                        [(self.SID_MAIN, "agent:main:main"), (self.SID_WARM, "agent:main:voice-warmup")])
        con.commit()
        con.close()
        self.state_db = self.root / "state.sqlite"
        con = sqlite3.connect(self.state_db)
        con.execute("create table plugin_state_entries (plugin_id text, namespace text, entry_key text, value_json text)")
        con.commit()
        con.close()

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, **value):
        con = sqlite3.connect(self.state_db)
        con.execute("insert into plugin_state_entries values ('memory-core', 'short-term-recall', ?, ?)",
                    (str(value), json.dumps({"version": 1, "value": value})))
        con.commit()
        con.close()

    def run_check(self):
        return check.report(self.state_db, self.agent_db, self.ws)

    def test_session_classes_name_hud_threads(self):
        thread = "agent:main:hud:01234567-89ab-cdef-0123-456789abcdef"
        self.assertEqual(check.session_class("agent:main:main"), "main")
        self.assertEqual(check.session_class(thread), "hud")
        self.assertEqual(check.session_class(thread.upper()), "other")
        self.assertEqual(check.session_class(thread + ":subagent:x"), "other")
        self.assertEqual(check.session_class("agent:main:dashboard:01234567-89ab-cdef-0123-456789abcdef"), "dashboard")
        self.assertEqual(check.session_class(None), "unknown-session")

    def test_spoken_candidates_without_searches_are_ok(self):
        self.add(path="memory/.dreams/session-corpus/2026-12-07.txt", snippet="User: [Spoken turn. ...] water",
                 recallCount=0, provenance={"originClass": "owner"})
        self.add(path="memory/2026-12-07.md", snippet="The plant is a fern", recallCount=2,
                 userQueryHashes=["a", "b"], provenance={"originClass": "agent"})
        r = self.run_check()
        self.assertEqual(r["verdict"], "ok", r["problems"])
        st = r["short_term"]
        self.assertEqual(st["candidates"], 2)
        self.assertEqual(st["by_path"], {"session-corpus": 1, "daily-note": 1})
        self.assertEqual((st["spoken"], st["spoken_with_user_queries"], st["with_user_queries"]), (1, 0, 1))
        self.assertEqual(st["max_user_queries"], 2)
        self.assertEqual(r["corpus"]["lines"], {"main": 2, "voice-warmup": 1})
        self.assertEqual(r["corpus"]["spoken_lines"], {"main": 1, "voice-warmup": 1})
        self.assertEqual(r["promotable_files_besides_daily"], [])

    def test_a_spoken_candidate_with_a_search_hit_or_promotion_fails(self):
        self.add(path="memory/.dreams/session-corpus/2026-12-07.txt", snippet="[Spoken turn. x", userQueryHashes=["q"],
                 promotedAt="2026-12-08T03:00:00Z")
        r = self.run_check()
        self.assertEqual(r["verdict"], "check")
        self.assertEqual(len(r["problems"]), 2)

    def test_an_old_name_inbox_file_fails(self):
        (self.ws / "memory/inbox/2026-12-07.md").write_text("x\n")
        (self.ws / "memory/notes").mkdir()
        (self.ws / "memory/notes/2026-12-07-trip.md").write_text("x\n")
        r = self.run_check()
        self.assertEqual(r["verdict"], "check")
        self.assertEqual(r["promotable_files_besides_daily"], ["memory/inbox/2026-12-07.md", "memory/notes/2026-12-07-trip.md"])

    def test_a_missing_store_is_unknown_not_zero(self):
        r = check.report(self.root / "missing.sqlite", self.agent_db, self.ws)
        self.assertEqual(r["verdict"], "unknown")
        self.assertIsNone(r["short_term"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check.main(["--state-db", str(self.root / "missing.sqlite"), "--agent-db", str(self.agent_db),
                               "--workspace", str(self.ws), "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out.getvalue())["verdict"], "unknown")

    def test_output_never_carries_snippet_text(self):
        self.add(path="memory/2026-12-07.md", snippet="SECRET-SNIPPET-TEXT", userQueryHashes=["q"])
        out = json.dumps(self.run_check())
        self.assertNotIn("SECRET-SNIPPET-TEXT", out)
        self.assertNotIn("plant", out)

    def test_the_store_is_opened_read_only(self):
        con = check.ro(self.state_db)
        with self.assertRaises(sqlite3.OperationalError):
            con.execute("insert into plugin_state_entries values ('a', 'b', 'c', 'd')")


if __name__ == "__main__":
    unittest.main()
