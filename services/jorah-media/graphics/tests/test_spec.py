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


    def test_fit_build_must_be_bool(self):
        self.bad(small_spec(fit_build="yes"), "fit_build")
        specmod.validate(small_spec(fit_build=True))

    def test_fit_build_squeezes_build_ins_into_short_windows(self):
        rows = [{"label": f"r{i}", "before": "ALLOW", "after": "BLOCK"} for i in range(4)]
        ov = [{"type": "before_after", "start": 0, "end": 1.7, "title": "T", "rows": rows, "note": "n"}]
        plain = specmod.build(small_spec(duration=1.7, overlays=ov))
        fit = specmod.build(small_spec(duration=1.7, overlays=ov, fit_build=True))
        self.assertEqual(len(plain.els), len(fit.els))
        # Without the key a late reveal is still building when the window ends (unchanged behaviour)...
        self.assertGreater(max(e.t0 + e.dur for e in plain.els), 1.7)
        # ...with it every element is built by 55% of the window, in the same order.
        self.assertLessEqual(max(e.t0 + e.dur for e in fit.els), 0.55 * 1.7 + 1e-6)
        order = lambda tl: sorted(range(len(tl.els)), key=lambda i: (tl.els[i].t0, i))
        self.assertEqual(order(plain), order(fit))
        # The held part of the window is still: every element fully in, none fading yet.
        a, b = fit.frame_key(0.95), fit.frame_key(1.2)
        self.assertEqual(a, b)

    def test_fit_build_leaves_long_windows_alone(self):
        ov = [{"type": "title_card", "start": 0, "end": 10, "title": "Hello", "kicker": "K", "subtitle": "Sub"}]
        plain = specmod.build(small_spec(duration=10, overlays=ov))
        fit = specmod.build(small_spec(duration=10, overlays=ov, fit_build=True))
        self.assertEqual([(e.t0, e.dur) for e in plain.els], [(e.t0, e.dur) for e in fit.els])

if __name__ == "__main__":
    unittest.main()
