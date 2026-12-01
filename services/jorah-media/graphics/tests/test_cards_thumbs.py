"""The #28 cards (number, before/after, wrapped lower third), thumbnails and the engine fingerprint."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw
from world import small_spec

from jorah_graphics import cli, render, thumbs
from jorah_graphics import spec as specmod


def card(type_, dur=2.0, background="studio", **params):
    return small_spec(duration=dur, background=background, footer=[],
                      overlays=[{"type": type_, "start": 0, "end": dur, **params}])


def frame(spec, t):
    return np.asarray(specmod.build(spec).frame(int(t * spec["fps"])))


class CardTests(unittest.TestCase):
    def test_number_card_draws_and_validates(self):
        s = card("number_card", figure="81", caption="runs, 81 pass", kicker="Test copy", note="Claude Haiku")
        specmod.validate(s)
        f = frame(s, 1.5)
        bg = frame(card("number_card", figure=" ", caption=" "), 1.5)
        self.assertGreater(np.abs(f.astype(int) - bg.astype(int)).mean(), 1.0)
        self.assertRaises(specmod.SpecError, specmod.validate, card("number_card", figure="81"))

    def test_before_after_pair_rows_and_show(self):
        pair = card("before_after", title="Cases", before={"value": "121", "sub": "16 failed"},
                    after={"value": "174", "sub": "0 failed"})
        rows = card("before_after", title="Probes", rows=[
            {"label": "A", "before": "ALLOW", "after": "BLOCK"},
            {"label": "B", "before": "ALLOW", "after": "BLOCK"}])
        for s in (pair, rows):
            specmod.validate(s)
            self.assertTrue(specmod.build(s).frame_key(1.5))
        only = card("before_after", before={"value": "121"}, after={"value": "174"}, show="before")
        both = card("before_after", before={"value": "121"}, after={"value": "174"})
        self.assertFalse(np.array_equal(frame(only, 1.8), frame(both, 1.8)))
        for bad in ({"before": {"value": "1"}},  # after missing
                    {"rows": []},
                    {"before": {"value": "1"}, "after": {"value": "2"}, "show": "after"},
                    {"rows": [{"label": "A", "before": "x"}]}):
            with self.subTest(bad=bad):
                self.assertRaises(specmod.SpecError, specmod.build, card("before_after", **bad))

    def test_long_lower_third_wraps_inside_the_frame(self):
        s = card("lower_third", background="transparent", name="A very long name that has to wrap " * 2,
                 role="and a role line that also goes on for quite a while")
        specmod.validate(s)
        a = frame(s, 1.5)[..., 3]
        cols = np.where(a.max(axis=0) > 0)[0]
        self.assertTrue(len(cols))
        self.assertLess(cols.max(), s["width"] * 0.75)

    def test_alpha_output_uses_bt709(self):
        tl = specmod.build(card("lower_third", background="transparent", name="N"))
        cmd = render.ffmpeg_cmd(tl, "o.mov", alpha=True)
        self.assertIn("scale=out_color_matrix=bt709:out_range=tv", cmd)
        self.assertLess(cmd.index("-vf"), cmd.index("prores_ks"))


def source(w=1920, h=1080, seed=0):
    im = Image.new("RGB", (w, h), (30 + seed * 40, 50, 80))
    d = ImageDraw.Draw(im)
    for x in range(0, w, 120):
        d.rectangle((x, 0, x + 60, h), fill=(80, 90 + seed * 20, 130))
    d.ellipse((w * 0.55, h * 0.2, w * 0.8, h * 0.8), fill=(220, 180, 150))
    return im


class ThumbTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def test_three_distinct_files_in_the_youtube_limits(self):
        man = thumbs.make(source(), "I tried to hack my own AI", self.d, highlight="hack", kicker="81 runs")
        self.assertEqual([f["file"] for f in man["files"]], ["thumbnail-1.jpg", "thumbnail-2.jpg", "thumbnail-3.jpg"])
        self.assertEqual(len({f["sha256"] for f in man["files"]}), 3)
        for f in man["files"]:
            p = os.path.join(self.d, f["file"])
            self.assertLessEqual(os.path.getsize(p), thumbs.MAX_BYTES)
            with Image.open(p) as im:
                self.assertEqual(im.format, "JPEG")
                self.assertGreaterEqual(im.width, 1280)
                self.assertEqual(im.width * 9, im.height * 16)
        self.assertEqual(json.load(open(os.path.join(self.d, "thumbnails.json")))["files"], man["files"])
        self.assertFalse([n for n in os.listdir(self.d) if n.endswith(".part")])

    def test_deterministic(self):
        a = thumbs.make(source(), "81 runs. 0 leaks.", os.path.join(self.d, "a"))
        b = thumbs.make(source(), "81 runs. 0 leaks.", os.path.join(self.d, "b"))
        self.assertEqual([f["sha256"] for f in a["files"]], [f["sha256"] for f in b["files"]])
        c = thumbs.make(source(seed=1), "81 runs. 0 leaks.", os.path.join(self.d, "c"))
        self.assertNotEqual(a["files"][0]["sha256"], c["files"][0]["sha256"])

    def test_text_rules(self):
        for bad, kw in (("", {}), ("one two three four five six seven eight nine", {}),
                        ("x" * 41, {}), ("short text", {"highlight": "missing"}),
                        ("short text", {"kicker": "k" * 25})):
            with self.subTest(text=bad, kw=kw):
                self.assertRaises(thumbs.ThumbError, thumbs.make, source(), bad, self.d, **kw)
        self.assertRaises(thumbs.ThumbError, thumbs.make, source(320, 180), "ok", self.d)
        self.assertRaises(thumbs.ThumbError, thumbs.make, source(), "ok", self.d, focus=(1.2, 0.5))
        # one long word that cannot fit the panel at the minimum size
        self.assertRaises(thumbs.ThumbError, thumbs.make, source(), "W" * 30, self.d)

    def test_text_is_readable_small(self):
        _, size = thumbs.text_block("I tried to hack my own AI", 900, 700, 220)
        self.assertGreaterEqual(size, thumbs.MIN_SIZE)
        self.assertGreaterEqual(thumbs.MIN_SIZE * 360 / thumbs.W, 20)  # >= 20 px tall at 360 wide

    def test_jpeg_steps_quality_down_to_fit(self):
        noise = Image.fromarray(np.random.default_rng(1).integers(0, 255, (1080, 1920, 3), dtype=np.uint8))
        data, q = thumbs.encode_jpeg(noise, limit=1_200_000)
        self.assertLessEqual(len(data), 1_200_000)
        self.assertLess(q, 92)
        self.assertRaises(thumbs.ThumbError, thumbs.encode_jpeg, noise, limit=10_000)

    def test_frame_and_check_commands(self):
        cmd = thumbs.frame_cmd("ffmpeg", "m.mp4", 12.5, "f.png")
        self.assertEqual(cmd[cmd.index("-ss") + 1], "12.500")
        self.assertIn("in_color_matrix=bt709", cmd[cmd.index("-vf") + 1])
        chk = thumbs.check_video_cmd("ffmpeg", "d", "c.mp4")
        self.assertEqual(sum(1 for x in chk if x == "-i"), 3)
        self.assertIn("bt709", chk)
        self.assertIn("\nHack my own AI\n", thumbs.check_srt("Hack my own AI", 6))
        self.assertIn("00:00:06,000", thumbs.check_srt("x", 6))

    def test_cli_still(self):
        src = os.path.join(self.d, "s.png")
        source().save(src)
        out = os.path.join(self.d, "out")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["thumbnails", "--still", src, "--text", "81 runs. 0 leaks.", "--focus", "0.6,0.5",
                           "-o", out])
        self.assertEqual(rc, 0)
        man = json.loads(buf.getvalue())
        self.assertEqual(man["source"], {"still": "s.png"})
        self.assertEqual(sorted(os.listdir(out)), ["thumbnail-1.jpg", "thumbnail-2.jpg", "thumbnail-3.jpg",
                                                   "thumbnails.json"])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["thumbnails", "--still", src, "--text", "x" * 50, "-o", out]), 1)
            self.assertEqual(cli.main(["thumbnails", "--frame", "m.mp4", "--text", "ok", "-o", out]), 1)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_cli_frame_with_real_ffmpeg(self):
        src = os.path.join(self.d, "s.png")
        source().save(src)
        master = os.path.join(self.d, "m.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", "10", "-t", "2", "-i", src,
                        "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264",
                        "-colorspace", "bt709", master], check=True)
        out = os.path.join(self.d, "out")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["thumbnails", "--frame", master, "--at", "1", "--text", "Hack my own AI",
                           "--check-video", "-o", out])
        self.assertEqual(rc, 0)
        for n in ("thumbnails-check.mp4", "thumbnails-check.srt"):
            self.assertTrue(os.path.getsize(os.path.join(out, n)) > 0)
        # the frame came through with its colours: the skin-tone ellipse is still there
        with Image.open(os.path.join(out, "thumbnail-2.jpg")) as im:
            px = np.asarray(im.convert("RGB")).reshape(-1, 3).astype(int)
        self.assertTrue(((abs(px - [220, 180, 150]).max(axis=1)) < 18).any())


class FingerprintTests(unittest.TestCase):
    def test_stable_hex(self):
        a, b = cli.fingerprint(), cli.fingerprint()
        self.assertEqual(a, b)
        self.assertRegex(a, r"^[0-9a-f]{64}$")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli.main(["fingerprint"]), 0)
        self.assertEqual(buf.getvalue().strip(), a)


if __name__ == "__main__":
    unittest.main()
