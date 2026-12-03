"""The shared overlay cases (tests/fixtures/director/overlay-rules.json) through roughcut's loader.

The plugin's overlays step (plugins/jorah-video/lib/steps.js) gives each case its verdict.
Every case it accepts must load here, and every case marked "both" must be refused here
too. Cases with "both": false are refused by the plugin only (caps, text rules, node
counts, the cut and the script, still and insert): the plugin is stricter by design.
"""
import json
import tempfile
import unittest
from pathlib import Path

import world  # noqa: F401  (puts the service on sys.path)

from jorah_roughcut import overlays

HERE = Path(__file__).resolve()


def shared_fixtures():
    """tests/fixtures/director/ of the repo this file is in, found by walking up to the justfile."""
    for d in HERE.parents:
        if (d / "justfile").is_file():
            return d / "tests" / "fixtures" / "director"
    return None


FIX = shared_fixtures()


@unittest.skipIf(FIX is None, "shared fixtures are not deployed")
class OverlayRulesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.edit = Path(tmp.name) / "edit"
        self.edit.mkdir()
        self.cases = json.loads((FIX / "overlay-rules.json").read_text(encoding="utf-8"))["cases"]

    def load(self, case):
        ovs = case["overlays"] if "overlays" in case else [case["overlay"]]
        doc = {"schema": overlays.SCHEMA, "overlays": ovs}
        (self.edit / "overlays.json").write_text(json.dumps(doc), encoding="utf-8")
        return overlays.load(self.edit)

    def test_every_case_the_plugin_accepts_loads(self):
        ok = [c for c in self.cases if c["verdict"] == "ok"]
        self.assertGreaterEqual(len(ok), 30)
        for c in ok:
            with self.subTest(c["name"]):
                doc, _script, assets, _fp = self.load(c)
                self.assertEqual(doc["overlays"], c["overlays"] if "overlays" in c else [c["overlay"]])
                self.assertEqual(assets, {})

    def test_every_shared_refusal_is_refused(self):
        shared = [c for c in self.cases if c["verdict"] == "refused" and c["both"] is True]
        self.assertGreaterEqual(len(shared), 50)
        for c in shared:
            with self.subTest(c["name"]):
                with self.assertRaises(overlays.OverlayError):
                    self.load(c)

    def test_every_case_is_marked(self):
        for c in self.cases:
            with self.subTest(c["name"]):
                self.assertIn(c["verdict"], ("ok", "refused"))
                self.assertEqual(("overlay" in c) + ("overlays" in c), 1)
                if c["verdict"] == "refused":
                    self.assertIsInstance(c["both"], bool)
                else:
                    self.assertNotIn("both", c)


if __name__ == "__main__":
    unittest.main()
