"""Tests for scripts/boundaries.py (issue #38). No openclaw, network or live profile."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import boundaries as b  # noqa: E402

FIX = REPO / "tests" / "fixtures" / "boundaries"
REGISTRY = json.loads((REPO / "config" / "boundaries.json").read_text())


def rows_for(fixture):
    src = b.ValuesSource(json.loads((FIX / fixture).read_text()))
    return {r["id"]: r for r in b.build(REGISTRY, src)}


class Registry(unittest.TestCase):
    def test_entries_well_formed(self):
        ids = set()
        for e in REGISTRY["entries"]:
            self.assertNotIn(e["id"], ids)
            ids.add(e["id"])
            self.assertIn(e["kind"], {"model", "plugin", "channel", "service"})
            self.assertIn(e["boundary"], {"local", "leaves"})
            self.assertTrue(e["destination"] and e["data"])
            for s in e["source"]:
                self.assertTrue((REPO / s).exists(), s)

    def test_no_probe_path_is_secret(self):
        for e in REGISTRY["entries"]:
            p = e.get("probe", {})
            if "path" in p:
                b.check_path(p["path"])

    def test_secret_paths_refused(self):
        src = b.ValuesSource({})
        for p in ("channels.telegram.botToken", "gateway.auth.token", "models.providers.x.apiKey"):
            with self.assertRaises(ValueError):
                src.get(p)


class Fixtures(unittest.TestCase):
    def test_scratch_statuses(self):
        r = rows_for("scratch.json")
        self.assertEqual(r["jorah-github"]["status"], "live")
        self.assertEqual(r["jorah-github"]["boundary"], "leaves")
        self.assertEqual(r["jorah-google"]["status"], "installed-off")
        self.assertEqual(r["jorah-phone"]["status"], "installed-off")
        self.assertEqual(r["jorah-youtube"]["status"], "source-only")
        self.assertEqual(r["telegram"]["status"], "live")
        self.assertEqual(r["tailscale-serve"]["status"], "live")
        self.assertEqual(r["browser"]["status"], "live")
        self.assertEqual(r["tts"]["boundary"], "local")
        self.assertEqual(r["model-main"]["boundary"], "leaves")
        self.assertIn("Anthropic", r["model-main"]["destination"])

    def test_scratch_gate_and_summary(self):
        s = b.summary(list(rows_for("scratch.json").values()))
        self.assertEqual(s["m3_gate"], "no private connector live")
        self.assertIn("telegram", s["leaves_live"])
        self.assertNotIn("jorah-google", s["leaves_live"])

    def test_unreadable_is_unknown_never_local(self):
        r = rows_for("unreadable.json")
        for rid in ("jorah-guard", "jorah-voice-provider", "jorah-github", "telegram", "browser", "model-main", "tts"):
            self.assertEqual(r[rid]["status"], "unknown", rid)
            self.assertNotEqual(r[rid]["boundary"], "local", rid)
        self.assertEqual(r["jorah-voice-provider"]["boundary"], "unknown")
        self.assertEqual(r["tts"]["boundary"], "unknown")
        # A provider the registry doesn't know is unknown, not local.
        self.assertEqual(r["model-deep"]["boundary"], "unknown")
        s = b.summary(list(r.values()))
        self.assertEqual(s["overall"], "unknown")
        self.assertTrue(s["m3_gate"].startswith("unknown"))

    def test_no_row_is_local_with_unknown_status(self):
        for f in ("scratch.json", "unreadable.json"):
            for r in rows_for(f).values():
                if r["status"] == "unknown":
                    self.assertNotEqual(r["boundary"], "local", (f, r["id"]))

    def test_private_live_flags_gate(self):
        vals = json.loads((FIX / "scratch.json").read_text())
        vals["plugins.allow"] = vals["plugins.allow"] + ["jorah-google"]
        rows = b.build(REGISTRY, b.ValuesSource(vals))
        self.assertEqual(b.summary(rows)["m3_gate"], "private connector live: jorah-google")

    def test_allow_unset_is_unknown(self):
        r = {x["id"]: x for x in b.build(REGISTRY, b.ValuesSource({}))}
        self.assertEqual(r["jorah-github"]["status"], "unknown")
        self.assertEqual(r["jorah-guard"]["boundary"], "unknown")

    def test_missing_source_is_unknown(self):
        reg = {"entries": [dict(REGISTRY["entries"][-5], source=["no/such/file"])]}
        row = b.build(reg, None)[0]
        self.assertEqual((row["status"], row["boundary"]), ("unknown", "unknown"))

    def test_repo_mode_reads_nothing_live(self):
        rows = b.build(REGISTRY, None)
        self.assertTrue(all(r["status"] == "not checked" for r in rows))


class Live(unittest.TestCase):
    """LiveSource against a stand-in openclaw that prints canned JSON."""

    def fake(self, body):
        d = tempfile.mkdtemp()
        p = Path(d) / "openclaw"
        p.write_text("#!/usr/bin/env python3\n" + body)
        p.chmod(0o755)
        return str(p)

    def test_failed_command_is_unknown(self):
        src = b.LiveSource(self.fake("import sys; sys.exit(3)"), "jorah-dev")
        row = b.probe(next(e for e in REGISTRY["entries"] if e["id"] == "jorah-guard"), src, {})
        self.assertEqual((row["status"], row["boundary"]), ("unknown", "unknown"))

    def test_missing_binary_is_unknown(self):
        src = b.LiveSource("/no/such/openclaw", "jorah-dev")
        row = b.probe(next(e for e in REGISTRY["entries"] if e["id"] == "telegram"), src, {})
        self.assertEqual(row["status"], "unknown")

    def test_reads_values_and_args(self):
        body = (
            "import json, sys\n"
            "a = sys.argv[1:]\n"
            "assert a[:4] == ['--profile', 'jorah-dev', 'config', 'get'] and a[-1] == '--json', a\n"
            "vals = {'plugins.allow': ['jorah-guard']}\n"
            "if a[4] in vals: print(json.dumps(vals[a[4]]))\n"
            "else: print(json.dumps({'ok': False, 'error': 'path not set'})); sys.exit(1)\n"
        )
        src = b.LiveSource(self.fake(body), "jorah-dev")
        r = {x["id"]: x for x in b.build(REGISTRY, src)}
        self.assertEqual(r["jorah-guard"]["status"], "live")
        self.assertEqual(r["jorah-google"]["status"], "source-only")
        self.assertEqual(r["model-main"]["boundary"], "unknown")


class Cli(unittest.TestCase):
    def test_cli_repo_and_json(self):
        out = subprocess.run([sys.executable, str(REPO / "scripts" / "boundaries.py"), "--json",
                              "--values", str(FIX / "unreadable.json")], capture_output=True, text=True, check=True)
        data = json.loads(out.stdout)
        self.assertEqual(data["summary"]["overall"], "unknown")
        md = subprocess.run([sys.executable, str(REPO / "scripts" / "boundaries.py")],
                            capture_output=True, text=True, check=True).stdout
        self.assertIn("repo only", md)


if __name__ == "__main__":
    unittest.main()
