"""Tests for jorah_roughcut.render (mocked runner + optional real-ffmpeg test)."""
import dataclasses
import shutil
import subprocess
import unittest
from pathlib import Path

from world import IDENTITY_LUT, FakeRunner, SpoolWorld, make_word, sha256_bytes

from jorah_roughcut import gates, render, take


class RenderCmdTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        tdir = self.w.write_take(
            clips=[
                {
                    "rel": "C001.mov",
                    "wav": "mic.wav",
                    "duration_s": 20.0,
                    "fps": 30.0,
                    "color": "apple_log",
                    "offset_s": 4.0,
                },
                {
                    "rel": "C002.mov",
                    "wav": "mic.wav",
                    "duration_s": 20.0,
                    "fps": 30.0,
                    "color": "rec709",
                    "offset_s": 2.0,
                    "width": 1920,
                    "height": 1080,
                },
            ]
        )
        self.take = take.load_take(tdir)
        self.edl = {
            "schema": 1,
            "fps": "30/1",
            "target_seconds": 6.0,
            "computed_seconds": 6.0,
            "segments": [
                {"id": "s001", "source": "c01", "in_frame": 30, "out_frame": 120},
                {"id": "s002", "source": "c02", "in_frame": 0, "out_frame": 90},
            ],
        }

    def test_segment_cmd_apple_log_and_rec709_and_bad_lut(self):
        c1 = self.take.clip_by_id("c01")
        cmd = render.segment_cmd("ffmpeg", c1, self.edl["segments"][0], "30/1", str(self.w.lut_path), "/tmp/out.mp4")
        joined = " ".join(cmd)
        self.assertIn(f"lut3d=file='{self.w.lut_path}'", joined)
        self.assertIn("bt709", joined)
        self.assertIn("h264_nvenc", cmd)
        self.assertIn("afade=t=in:st=0:d=0.03,afade=t=out:st=2.970000:d=0.03", joined)
        # First -ss is 1.000000 (frame 30 @ 30fps), second -ss is 5.000000 (1.0 + offset_s 4.0)
        ss_indices = [i for i, tok in enumerate(cmd) if tok == "-ss"]
        self.assertEqual(cmd[ss_indices[0] + 1], "1.000000")
        self.assertEqual(cmd[ss_indices[1] + 1], "5.000000")

        # Rec709 1080p clip skips LUT and scales to 3840x2160
        c2 = self.take.clip_by_id("c02")
        cmd2 = render.segment_cmd("ffmpeg", c2, self.edl["segments"][1], "30/1", None, "/tmp/out2.mp4")
        vf2 = cmd2[cmd2.index("-vf") + 1]
        self.assertNotIn("lut3d", vf2)
        self.assertIn("scale=3840:2160:flags=lanczos", vf2)
        self.assertNotIn("zscale", vf2)

        # An HLG or PQ clip is tone-mapped to BT.709 before the 8-bit format
        for color, tin in (("hlg", "arib-std-b67"), ("pq", "smpte2084")):
            hdr = dataclasses.replace(c2, color=color)
            vf3 = render.segment_cmd("ffmpeg", hdr, self.edl["segments"][1], "30/1", None, "/tmp/o.mp4")
            vf3 = vf3[vf3.index("-vf") + 1]
            self.assertIn(f"zscale=tin={tin}:pin=bt2020", vf3)
            self.assertLess(vf3.index("scale=3840"), vf3.index("tonemap=tonemap=hable"))
            self.assertLess(vf3.index("zscale=t=bt709:m=bt709"), vf3.index("format=yuv420p"))
            self.assertNotIn("lut3d", vf3)

        # Unsafe LUT characters refused
        for bad in ("/tmp/a'b.cube", "/tmp/a:b.cube", "/tmp/a;b.cube", "/tmp/a[1].cube"):
            with self.assertRaises(render.RenderError):
                render.segment_cmd("ffmpeg", c1, self.edl["segments"][0], "30/1", bad, "/tmp/o.mp4")

    def test_segment_before_wav_start_is_delayed_not_shifted(self):
        c2 = dataclasses.replace(self.take.clip_by_id("c02"), offset_s=-0.5)
        cmd = render.segment_cmd("ffmpeg", c2, self.edl["segments"][1], "30/1", None, "/tmp/o.mp4")
        ss = [cmd[i + 1] for i, tok in enumerate(cmd) if tok == "-ss"]
        ts = [cmd[i + 1] for i, tok in enumerate(cmd) if tok == "-t"]
        self.assertEqual(ss, ["0.000000", "0.000000"])
        self.assertEqual(ts, ["3.000000", "2.500000"])
        af = cmd[cmd.index("-af") + 1]
        self.assertTrue(af.startswith("adelay=500.000:all=1,apad,atrim=0:3.000000,"), af)

    def test_nvenc_fallback_unpinned_lut_and_resume(self):
        proj = self.w.projects / "p1"
        # Unpinned LUT refused
        bad_cfg = {"lut_path": str(self.w.lut_path), "lut_sha256": None, "encoder": "h264_nvenc"}
        with self.assertRaises(render.RenderError) as ctx:
            render.render(proj, self.take, self.edl, FakeRunner(), bad_cfg)
        self.assertIn("unpinned", str(ctx.exception))

        # NVENC fails -> falls back to libx264
        runner = FakeRunner(fail_nvenc=True)
        good_cfg = {"lut_path": str(self.w.lut_path), "lut_sha256": self.w.lut_sha256, "encoder": "h264_nvenc"}
        words = {"c01": [make_word("Hello", 1.1, 1.5), make_word("there.", 1.6, 2.1)], "c02": [make_word("Bye!", 0.2, 0.9)]}
        res = render.render(proj, self.take, self.edl, runner, good_cfg, words_by_clip=words)
        self.assertEqual(res["encoders"]["s001"], "libx264")
        self.assertTrue(res["final"].is_file())
        self.assertTrue(res["srt"].is_file())

        # Resume skips already-rendered segments
        runner2 = FakeRunner(fail_nvenc=False)
        res2 = render.render(proj, self.take, self.edl, runner2, good_cfg, words_by_clip=words)
        self.assertEqual(res2["encoders"]["s001"], "cached")
        self.assertEqual(res2["encoders"]["s002"], "cached")
        # Only concat + loudnorm pass 1 + loudnorm pass 2 ran (no segment ffmpeg calls)
        self.assertEqual(len(runner2.cmds), 3)

    def test_build_srt_output_time_and_no_overlaps(self):
        words = {
            "c01": [
                make_word("One", 1.0, 1.2),
                make_word("two", 1.25, 1.4),
                make_word("three", 1.45, 1.6),
                make_word("four", 1.65, 1.8),
                make_word("five", 1.85, 2.0),
                make_word("six", 2.05, 2.2),
                make_word("seven", 2.25, 2.4),
                make_word("eight.", 2.45, 2.7),
            ],
            "c02": [
                make_word("Next", 0.0, 0.5),
                make_word("clip!", 0.6, 1.2),
            ],
        }
        srt = render.build_srt(self.edl, words)
        cues = gates.parse_srt(srt)
        self.assertGreaterEqual(len(cues), 3)
        # First cue capped at 7 words; starts at output time 0.0 (1.0 - seg_in 1.0)
        self.assertEqual(len(cues[0]["text"].split()), 7)
        self.assertAlmostEqual(cues[0]["start"], 0.0, places=3)
        # Second segment starts at 3.0s in output time
        self.assertAlmostEqual(cues[-1]["start"], 3.0, places=3)
        for a, b in zip(cues, cues[1:]):
            self.assertLessEqual(a["end"], b["start"])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg is not installed")
class RealFfmpegTest(unittest.TestCase):
    def test_renders_two_lavfi_segments_and_measures(self):
        w = SpoolWorld()
        self.addCleanup(w.cleanup)
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        tdir = w.write_take(
            clips=[{"rel": "C001.mov", "wav": "mic.wav", "duration_s": 2.0, "fps": 30.0, "color": "rec709", "offset_s": 0.0}]
        )
        t = take.load_take(tdir)
        subprocess.run(
            [
                ffmpeg, "-nostdin", "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=s=3840x2160:r=30:d=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(t.clips[0].media_path),
            ],
            check=True,
        )
        subprocess.run(
            [
                ffmpeg, "-nostdin", "-v", "error", "-y",
                "-f", "lavfi", "-i", "sine=f=440:r=48000:d=2",
                "-c:a", "pcm_s16le", str(t.clips[0].wav_path),
            ],
            check=True,
        )
        edl = {
            "schema": 1,
            "fps": "30/1",
            "target_seconds": 1.5,
            "computed_seconds": 1.5,
            "segments": [
                {"id": "s001", "source": "c01", "in_frame": 0, "out_frame": 22},
                {"id": "s002", "source": "c01", "in_frame": 25, "out_frame": 48},
            ],
        }
        proj = w.projects / "real"
        cfg = {"ffmpeg": ffmpeg, "encoder": "libx264", "lut_path": None, "lut_sha256": None}
        res = render.render(proj, t, edl, None, cfg, words_by_clip={"c01": [make_word("Tone", 0.1, 0.5)]})
        meas = gates.measure(None, ffmpeg, ffprobe, res["final"])
        self.assertIsInstance(meas["ffprobe"], dict)
        self.assertIsInstance(meas["loudness"]["integrated_lufs"], float)
        self.assertTrue(meas["faststart"])


if __name__ == "__main__":
    unittest.main()
