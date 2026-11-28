"""Against the real tools, where they are installed.

- `RealGitleaksTest` runs wherever gitleaks is (the Mac running `just check`, and the PC), with
  the repo's `.gitleaks.toml` and keys made up at run time.
- `RealOcrTest` needs ffmpeg, fc-match and tesseract (the PC after the install Adam approves). It
  draws the issue's planted fixtures into a 4K clip and runs the whole gate: the 100% recall
  target. If tesseract misses one, the answer is RapidOCR (ADR 0013), not a looser test."""
import json
import shutil
import unittest
import subprocess

from world import REPO, Planted, Tmp, cfg_for
from jorah_leakgate import gate
from jorah_leakgate.leaks import Gitleaks, LeaksError

GITLEAKS = shutil.which("gitleaks")
CONFIG = REPO / ".gitleaks.toml"


@unittest.skipUnless(GITLEAKS, "gitleaks is not installed")
class RealGitleaksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Tmp()
        self.gl = Gitleaks(GITLEAKS, CONFIG, tmp_root=str(self.tmp.dir))
        self.p = Planted()

    def tearDown(self):
        self.tmp.cleanup()

    def test_planted_keys_in_ocr_forms(self):
        from jorah_leakgate.text import forms
        a = self.p.anthropic
        units = {
            "wrapped": forms(f"export ANTHROPIC_API_KEY={a[:50]}\n{a[50:]}\n$ "),
            "spaced": forms(f"key = {self.p.tailscale[:15]} {self.p.tailscale[15:]}"),
            "clean": forms("hello world\nlistening on 127.0.0.1:8080"),
        }
        found = self.gl.scan(units)
        self.assertIn("wrapped", found)
        self.assertIn("spaced", found)
        self.assertNotIn("clean", found)

    def test_nothing_left_behind(self):
        self.gl.scan({"x": ["hello"]})
        self.assertEqual(list(self.tmp.dir.iterdir()), [])

    def test_a_config_that_misses_the_canary_is_an_error(self):
        empty = self.tmp.file("empty.toml", "title = 'no rules'\n")
        with self.assertRaises(LeaksError):
            Gitleaks(GITLEAKS, empty, tmp_root=str(self.tmp.dir)).scan({"x": ["hi"]})

    def test_missing_config_is_an_error(self):
        with self.assertRaises(LeaksError):
            Gitleaks(GITLEAKS, self.tmp.dir / "none.toml").scan({})


TOOLS = all(shutil.which(t) for t in ("ffmpeg", "ffprobe", "fc-match", "tesseract", "gitleaks"))


@unittest.skipUnless(TOOLS, "needs ffmpeg, fc-match, tesseract and gitleaks (the PC)")
class RealOcrTest(unittest.TestCase):
    """Issue #29's fixtures, drawn into a 4 s 4K clip with ffmpeg drawtext."""

    def setUp(self):
        self.tmp = Tmp()
        self.p = Planted()
        self.deny = self.tmp.file("deny.txt", self.p.denylist_text())
        font = subprocess.run(["fc-match", "-f", "%{file}", "monospace"], capture_output=True,
                              text=True, check=True).stdout.strip()
        # (seconds shown, font px, text). The terminal key is 28 px, as in a 4K terminal.
        self.shots = [
            (0, 4, 28, f"adam@pc:~$ export ANTHROPIC_API_KEY={self.p.anthropic}"),
            (0, 4, 12, f"tailnet {self.p.tailnet}   chat {self.p.chat_id}"),
            (2, 4, 28, f"ssh {self.p.user}@{self.p.tailnet_host}"),
            (2, 4, 28, f"inet {self.p.ip}/32 scope global"),
        ]
        filters = []
        for i, (a, b, px, txt) in enumerate(self.shots):
            tf = self.tmp.file(f"t{i}.txt", txt, 0o644)
            filters.append(f"drawtext=fontfile={font}:textfile={tf}:fontcolor=white:fontsize={px}"
                           f":x=80:y={120 + i * 200}:enable='between(t,{a},{b})'")
        self.video = self.tmp.dir / "final.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=0x1e1e1e:s=3840x2160:r=30:d=4", "-vf", ",".join(filters),
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(self.video)], check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def cfg(self, **kw):
        return cfg_for(self.tmp, self.deny, gitleaks=GITLEAKS, gitleaks_config=str(CONFIG),
                       ffmpeg=shutil.which("ffmpeg"), ffprobe=shutil.which("ffprobe"),
                       tesseract=shutil.which("tesseract"), **kw)

    def test_every_fixture_is_caught(self):
        spoken = self.tmp.file("t.srt", "1\n00:00:00,500 --> 00:00:03,500\n"
                               f"and the key is {self.p.anthropic}\n", 0o644)
        rec = gate.check(self.video, spoken, self.cfg())
        rules = {h["rule"] for h in rec["hits"]}
        print("\nreal OCR hits:", sorted(rules), "problems:", rec["problems"])
        self.assertEqual(rec["status"], "fail")
        for want in ("gitleaks-anthropic-api-key", "tailnet-name", "telegram-chat", "pc-user",
                     "tailnet-hostname", "ipv4-address"):
            self.assertIn(want, rules)
        self.assertIn("transcript", {h["source"] for h in rec["hits"]})
        blob = json.dumps(rec)
        for v in self.p.values():
            self.assertNotIn(v, blob)

    def test_clean_clip_passes(self):
        clean = self.tmp.dir / "clean.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=3840x2160:r=30:d=2", "-c:v", "libx264", "-pix_fmt",
                        "yuv420p", str(clean)], check=True)
        srt = self.tmp.file("c.srt", "1\n00:00:00,000 --> 00:00:02,000\nhello there\n", 0o644)
        rec = gate.check(clean, srt, self.cfg())
        self.assertEqual(rec["status"], "pass", rec["problems"] + rec["hits"])


FFMPEG = all(shutil.which(t) for t in ("ffmpeg", "ffprobe", "fc-match"))


@unittest.skipUnless(FFMPEG, "needs ffmpeg and fc-match")
class RealFramesTest(unittest.TestCase):
    """Frame times, scene frames, chunking and the canary frame with the real ffmpeg."""

    def setUp(self):
        self.tmp = Tmp()

    def tearDown(self):
        self.tmp.cleanup()

    def test_interval_and_scene_frames_over_chunks(self):
        from jorah_leakgate.media import FfmpegFrames
        v = self.tmp.dir / "v.mp4"
        # Black for 1.7 s, then white: one scene change, inside the second chunk.
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=640x360:r=30:d=1.7", "-f", "lavfi", "-i",
                        "color=c=white:s=640x360:r=30:d=1.3", "-filter_complex",
                        "[0][1]concat=n=2:v=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(v)],
                       check=True)
        fr = FfmpegFrames(shutil.which("ffmpeg"), shutil.which("ffprobe"), chunk_s=1.5)
        dur = fr.duration(v)
        self.assertAlmostEqual(dur, 3.0, delta=0.1)
        work = self.tmp.dir / "w"
        work.mkdir()
        got = [(round(t, 2), kind) for chunk in fr.chunks(v, work, dur) for t, p, kind in chunk
               if p.is_file()]
        times = [t for t, k in got if k == "interval"]
        self.assertEqual(times, [0.0, 0.5, 1.0, 1.5, 2.0, 2.5])
        scenes = [t for t, k in got if k == "scene"]
        self.assertEqual(len(scenes), 1, got)
        self.assertAlmostEqual(scenes[0], 1.7, delta=0.05)
        self.assertEqual(list(work.iterdir()), [])  # every chunk's PNGs are gone

    def test_canary_frame(self):
        from jorah_leakgate.media import FfmpegFrames
        out = self.tmp.dir / "c.png"
        FfmpegFrames(shutil.which("ffmpeg"), shutil.which("ffprobe")).canary("LEAKGATEXY", out)
        self.assertGreater(out.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
