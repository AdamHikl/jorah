"""Overlays draw, frames are deterministic, and the yuv420 path round-trips."""
import shutil
import subprocess
import tempfile
import unittest

import numpy as np
from world import small_spec

from jorah_graphics import mock_security, overlays, render
from jorah_graphics import spec as specmod
from jorah_graphics.timeline import Timeline, from_yuv420, to_yuv420


class FrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tl = specmod.build(small_spec())

    def test_overlays_add_elements_in_their_window(self):
        tl = self.tl
        self.assertEqual(tl.frames, 30)
        self.assertGreater(len(tl.els), 8)
        self.assertEqual(tl.frame_key(-0.1), ())
        self.assertTrue(tl.frame_key(0.9))            # title card on screen
        k = tl.frame_key(1.25)
        self.assertTrue(all(tl.els[i].t0 >= 1.2 for i, *_ in k))  # only the callout

    def test_frames_differ_from_background(self):
        bg = np.asarray(self.tl.bg)
        fr = np.asarray(self.tl.frame(9))
        self.assertGreater(np.abs(fr.astype(int) - bg).sum(), 0)
        self.assertEqual(fr.shape, (360, 640, 4))

    def test_deterministic(self):
        a = render.frame_hashes(specmod.build(small_spec()))
        b = render.frame_hashes(specmod.build(small_spec()))
        self.assertEqual(a, b)
        self.assertEqual(len(a), 30)
        self.assertGreater(len(set(a)), 5)

    def test_runs_cover_all_frames(self):
        self.assertEqual(sum(c for _, c in self.tl.runs()), self.tl.frames)

    def test_yuv_roundtrip(self):
        fr = self.tl.frame(9)
        rgb = np.asarray(fr)[..., :3].astype(int)
        back = from_yuv420(to_yuv420(fr), 640, 360).astype(int)
        self.assertEqual(len(to_yuv420(fr)), 640 * 360 * 3 // 2)
        self.assertLess(np.abs(back - rgb).mean(), 3.0)   # chroma subsampling blurs edges only

    def test_transparent_background_stays_clear(self):
        tl = specmod.build(small_spec(background="transparent", footer=[]))
        fr = np.asarray(tl.frame(0))
        self.assertEqual(fr[..., 3].max(), 0)
        self.assertGreater(np.asarray(tl.frame(9))[..., 3].max(), 0)

    def test_diagram_and_captions(self):
        tl = Timeline(640, 360, 10, 4)
        overlays.diagram(tl, 0, 2, [{"label": "A", "sub": "s"}, {"label": "B", "color": "green"}], heading="H")
        overlays.captions(tl, 2, 4, [{"start": 0, "end": 1, "text": "one"}, {"start": 1, "end": 2, "text": "two"}])
        self.assertTrue(tl.frame_key(1.5) and tl.frame_key(2.5) and tl.frame_key(3.5))
        with self.assertRaises(ValueError):
            overlays.captions(tl, 2, 4, [{"start": 1, "end": 3, "text": "late"}])

    def test_mock_builds(self):
        tl = mock_security.build(12)
        self.assertEqual((tl.w, tl.h, tl.frames), (3840, 2160, 360))
        self.assertGreater(len(tl.els), 10)
        self.assertNotEqual(tl.frame_key(3.0), tl.frame_key(10.0))

    def test_ffmpeg_cmd_alpha_and_opaque(self):
        cmd = render.ffmpeg_cmd(self.tl, "o.mov", alpha=True)
        self.assertIn("prores_ks", cmd)
        self.assertIn("rgba", cmd)
        self.assertIn("h264_nvenc", render.ffmpeg_cmd(self.tl, "o.mp4"))
        self.assertRaises(ValueError, render.encoder_args, "vp9", 18)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_ffmpeg_decode_matches(self):
        d = tempfile.mkdtemp()
        out = f"{d}/t.mp4"
        res = render.render_video(("spec", small_spec()), out, encoder="libx264", cq=10, workers=2,
                                  log=lambda *_: None)
        self.assertEqual(res["exit"], 0)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", out, "-vf", "select=eq(n\\,9)", "-frames:v", "1",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        got = np.frombuffer(raw, np.uint8).reshape(360, 640, 3).astype(int)
        want = np.asarray(self.tl.frame(9))[..., :3].astype(int)
        self.assertLess(np.abs(got - want).mean(), 4.0)


if __name__ == "__main__":
    unittest.main()
