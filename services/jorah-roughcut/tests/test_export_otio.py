"""Tests for jorah_roughcut.export_otio."""
import builtins
import json
import sys
import unittest
from unittest import mock

from world import SpoolWorld

from jorah_roughcut import export_otio, take


class ExportOtioTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        tdir = self.w.write_take(
            clips=[
                {
                    "rel": "C001.mov",
                    "wav": "mic.wav",
                    "duration_s": 30.0,
                    "wav_duration_s": 40.0,
                    "fps": 29.97,
                    "offset_s": 4.0,
                }
            ]
        )
        self.take = take.load_take(tdir)
        self.edl = {
            "schema": 1,
            "fps": "30000/1001",
            "segments": [
                {"id": "s001", "source": "c01", "in_frame": 30, "out_frame": 150},
            ],
        }

    def test_timeline_structure_rates_and_audio_offset(self):
        proj = self.w.projects / "demo-slug"
        tl = export_otio.timeline(self.edl, self.take, proj)
        self.assertEqual(tl["OTIO_SCHEMA"], "Timeline.1")
        self.assertEqual(tl["name"], "demo-slug")
        self.assertIsNone(tl["global_start_time"])
        tracks = tl["tracks"]["children"]
        self.assertEqual([t["kind"] for t in tracks], ["Video", "Audio"])

        vclip = tracks[0]["children"][0]
        aclip = tracks[1]["children"][0]
        self.assertEqual(vclip["OTIO_SCHEMA"], "Clip.2")
        self.assertEqual(vclip["active_media_reference_key"], "DEFAULT_MEDIA")
        rate = 30000.0 / 1001.0
        self.assertAlmostEqual(vclip["source_range"]["start_time"]["rate"], rate)
        self.assertEqual(vclip["source_range"]["start_time"]["value"], 30.0)
        self.assertEqual(vclip["source_range"]["duration"]["value"], 120.0)
        self.assertTrue(vclip["media_references"]["DEFAULT_MEDIA"]["target_url"].startswith("file://"))

        # Audio shifted by offset_s (4.0s * rate)
        self.assertAlmostEqual(aclip["source_range"]["start_time"]["value"], 30.0 + 4.0 * rate)
        self.assertEqual(aclip["source_range"]["duration"]["value"], 120.0)
        self.assertIn("mic.wav", aclip["media_references"]["DEFAULT_MEDIA"]["target_url"])

        otio_path, xml_path = export_otio.export(self.edl, self.take, proj)
        self.assertTrue(otio_path.is_file())
        loaded = json.loads(otio_path.read_text(encoding="utf-8"))
        self.assertEqual(loaded["OTIO_SCHEMA"], "Timeline.1")
        self.assertIsNone(xml_path)

    def test_fcp7_returns_none_without_opentimelineio(self):
        real_import = builtins.__import__

        def block_otio(name, *args, **kwargs):
            if name == "opentimelineio" or name.startswith("opentimelineio."):
                raise ImportError("No module named 'opentimelineio'")
            return real_import(name, *args, **kwargs)

        notes: list[str] = []
        with mock.patch.dict(sys.modules, {"opentimelineio": None}):
            with mock.patch("builtins.__import__", side_effect=block_otio):
                res = export_otio.fcp7(self.w.root / "x.otio", self.w.root / "x.xml", log=notes.append)
        self.assertIsNone(res)
        self.assertTrue(any("opentimelineio" in n for n in notes))


if __name__ == "__main__":
    unittest.main()
