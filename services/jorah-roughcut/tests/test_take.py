"""Tests for jorah_roughcut.take."""
import json
import unittest

from world import SpoolWorld

from jorah_roughcut import take


class TakeTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)

    def test_ready_take_loads_clips_sorted_with_sidecar(self):
        sidecars = {
            "mic.json": {
                "audio_file": "mic.wav",
                "lines": [{"line": 7, "t": 12.0}, {"line": 1, "t": 0.5}],
            }
        }
        tdir = self.w.write_take(
            take_id="take-ready",
            clips=[
                {"rel": "B002.mov", "wav": "mic.wav", "fps": 29.97, "offset_s": 2.0, "color": "rec709"},
                {"rel": "A001.mov", "wav": "mic.wav", "fps": 30.0, "offset_s": 4.0, "color": "apple_log"},
            ],
            sidecars=sidecars,
        )
        t = take.load_take(tdir)
        self.assertEqual(t.take_id, "take-ready")
        self.assertEqual([c.id for c in t.clips], ["c01", "c02"])
        self.assertEqual([c.rel for c in t.clips], ["A001.mov", "B002.mov"])
        self.assertEqual(t.clips[0].fps, "30/1")
        self.assertEqual(t.clips[1].fps, "30000/1001")
        self.assertEqual(t.clips[0].color, "apple_log")
        self.assertEqual(t.clips[1].color, "rec709")
        self.assertEqual([x["line"] for x in t.clips[0].sidecar_lines], [1, 7])
        self.assertIsNotNone(t.clips[0].proxy_path)

    def test_non_ready_take_refused_with_questions(self):
        tdir = self.w.write_take(status="ask", questions=["C001.mov: low sync confidence"])
        with self.assertRaises(take.TakeError) as ctx:
            take.load_take(tdir)
        self.assertIn("ask", str(ctx.exception))
        self.assertIn("low sync confidence", str(ctx.exception))

    def test_clip_with_ask_pair_refused(self):
        tdir = self.w.write_take(
            status="ready",
            clips=[{"rel": "C001.mov", "wav": "mic.wav", "pair_status": "ask", "pair_reason": "drift 80ms"}],
        )
        with self.assertRaises(take.TakeError) as ctx:
            take.load_take(tdir)
        self.assertIn("drift 80ms", str(ctx.exception))

    def test_fps_fraction_mapping(self):
        self.assertEqual(take.fps_to_fraction(29.97), "30000/1001")
        self.assertEqual(take.fps_to_fraction(23.976), "24000/1001")
        self.assertEqual(take.fps_to_fraction(59.94), "60000/1001")
        self.assertEqual(take.fps_to_fraction(30.0), "30/1")
        self.assertEqual(take.fps_to_fraction(24.0), "24/1")
        self.assertEqual(take.fps_to_fraction(60), "60/1")
        with self.assertRaises(take.TakeError):
            take.fps_to_fraction("unknown")


if __name__ == "__main__":
    unittest.main()
