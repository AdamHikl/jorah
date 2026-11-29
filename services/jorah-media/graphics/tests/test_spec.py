"""Spec validation fails closed."""
import copy
import json
import unittest

from world import ROOT, small_spec

from jorah_graphics import spec as specmod


class SpecTests(unittest.TestCase):
    def bad(self, s, msg):
        with self.assertRaises(specmod.SpecError) as cm:
            specmod.validate(s)
        self.assertIn(msg, str(cm.exception))

    def test_valid(self):
        specmod.validate(small_spec())

    def test_committed_scene_is_valid(self):
        s = specmod.load(ROOT / "scenes" / "compare-10s.json")
        specmod.validate(s)
        self.assertEqual((s["width"], s["height"], s["fps"], s["duration"]), (3840, 2160, 30, 10))
        self.assertEqual({o["type"] for o in s["overlays"]}, {"title_card", "lower_third", "code_callout"})

    def test_unknown_top_key(self):
        self.bad(small_spec(colour="red"), "unknown keys")

    def test_unknown_type(self):
        self.bad(small_spec(overlays=[{"type": "explosion", "start": 0, "end": 1}]), "type must be")

    def test_unknown_param(self):
        self.bad(small_spec(overlays=[{"type": "lower_third", "start": 0, "end": 1, "name": "a", "font": "x"}]),
                 "unknown parameters")

    def test_missing_param(self):
        self.bad(small_spec(overlays=[{"type": "lower_third", "start": 0, "end": 1}]), "missing parameters")

    def test_times(self):
        for a, b in ((-1, 1), (1, 1), (0, 4), ("0", 1), (True, 1)):
            self.bad(small_spec(overlays=[{"type": "lower_third", "start": a, "end": b, "name": "a"}]), "start < end")

    def test_odd_size_and_ranges(self):
        self.bad(small_spec(width=641), "even")
        self.bad(small_spec(fps=0), "fps")
        self.bad(small_spec(fps=29.97), "whole")
        self.bad(small_spec(background="blue"), "background")
        self.bad(small_spec(footer=["a", "b", "c"]), "footer")
        self.bad(small_spec(version=2), "version")
        self.bad(small_spec(overlays={}), "overlays must be a list")
        self.bad([], "object")

    def test_bad_param_value_names_overlay(self):
        s = small_spec(overlays=[{"type": "lower_third", "start": 0, "end": 1, "name": "a", "accent": "pink"}])
        with self.assertRaises(specmod.SpecError) as cm:
            specmod.build(s)
        self.assertIn("overlays[0]", str(cm.exception))
        s = small_spec(overlays=[{"type": "diagram", "start": 0, "end": 1, "nodes": [{"label": "a"}]}])
        self.assertRaises(specmod.SpecError, specmod.build, s)

    def test_load_rejects_non_json(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write("{nope")
        self.assertRaises(specmod.SpecError, specmod.load, f.name)

    def test_validate_does_not_mutate(self):
        s = small_spec()
        before = json.dumps(s, sort_keys=True)
        specmod.build(copy.deepcopy(s))
        specmod.validate(s)
        self.assertEqual(json.dumps(s, sort_keys=True), before)


if __name__ == "__main__":
    unittest.main()
