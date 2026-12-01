"""Tests for jorah_roughcut.gates including planted failures and CLI exit code."""
import contextlib
import io
import json
import math
import unittest

from world import FakeRunner, SpoolWorld, make_faststart_mp4, make_word

from jorah_roughcut import gates


def _clean_measurements(duration=6.0, fps="30/1", lufs=-14.0, tp=-1.5, faststart=True):
    return {
        "ffprobe": {
            "format": {"duration": str(duration)},
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "profile": "High",
                    "pix_fmt": "yuv420p",
                    "width": 3840,
                    "height": 2160,
                    "avg_frame_rate": fps,
                    "color_primaries": "bt709",
                    "color_transfer": "bt709",
                    "color_space": "bt709",
                },
                {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2},
            ],
        },
        "loudness": {"integrated_lufs": lufs, "true_peak_dbtp": tp},
        "black": [],
        "freeze": [],
        "faststart": faststart,
        "samples": [0.1 * math.sin(2 * math.pi * 440 * i / 48000) for i in range(6 * 48000)],
        "sample_rate": 48000,
    }


def _edl():
    return {
        "schema": 1,
        "fps": "30/1",
        "target_seconds": 6.0,
        "hard_length": False,
        "computed_seconds": 6.0,
        "segments": [
            {"id": "s001", "source": "c01", "in_frame": 30, "out_frame": 120},
            {"id": "s002", "source": "c01", "in_frame": 150, "out_frame": 240},
        ],
    }


class GatesTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        self.edl = _edl()
        self.words = {"c01": [make_word("Hello", 1.0, 1.5), make_word("world.", 5.0, 5.6)]}
        self.srt = "1\n00:00:00,000 --> 00:00:00,500\nHello\n\n2\n00:00:03,000 --> 00:00:03,600\nworld.\n"
        self.retranscript = [make_word("Hello", 0.02, 0.5), make_word("world.", 3.01, 3.6)]

    def test_all_passing(self):
        rep = gates.evaluate(
            self.edl,
            _clean_measurements(),
            words_by_clip=self.words,
            srt_text=self.srt,
            retranscript_words=self.retranscript,
        )
        self.assertTrue(rep["ok"], rep)

    def test_pop_gate_clean_passes_and_spike_fails(self):
        rate = 48000
        samples = [0.1 * math.sin(2 * math.pi * 440 * i / rate) for i in range(2 * rate)]
        self.assertEqual(gates.pop_gate(samples, rate, [1.0])["status"], "pass")
        samples[rate] = 1.0  # planted spike right on the 1.0s boundary
        res = gates.pop_gate(samples, rate, [1.0])
        self.assertEqual(res["status"], "fail")

    def test_planted_black_frame_wrong_length_and_bad_loudness(self):
        black = gates.parse_blackdetect("[blackdetect @ 0x1] black_start:1.2 black_end:1.5 black_duration:0.3\n")
        m = _clean_measurements()
        m["black"] = black
        rep = gates.evaluate(self.edl, m, self.words, self.srt, self.retranscript)
        self.assertFalse(rep["ok"])
        self.assertEqual({g["name"]: g["status"] for g in rep["gates"]}["picture"], "fail")

        # Wrong length
        m2 = _clean_measurements(duration=8.0)
        rep2 = gates.evaluate(self.edl, m2, self.words, self.srt, self.retranscript)
        self.assertEqual({g["name"]: g["status"] for g in rep2["gates"]}["duration"], "fail")

        # Loudness out of range
        m3 = _clean_measurements(lufs=-10.0)
        rep3 = gates.evaluate(self.edl, m3, self.words, self.srt, self.retranscript)
        self.assertEqual({g["name"]: g["status"] for g in rep3["gates"]}["loudness"], "fail")

    def test_unknown_measurement_blocks_ok(self):
        # No re-transcript -> content_match and av_sync are "unknown" -> ok is False
        rep = gates.evaluate(self.edl, _clean_measurements(), self.words, self.srt, retranscript_words=None)
        self.assertFalse(rep["ok"])
        by_name = {g["name"]: g["status"] for g in rep["gates"]}
        self.assertEqual(by_name["content_match"], "unknown")
        self.assertEqual(by_name["av_sync"], "unknown")

    def test_faststart_on_tiny_synthetic_files(self):
        good = self.w.root / "good.mp4"
        bad = self.w.root / "bad.mp4"
        good.write_bytes(make_faststart_mp4(True))
        bad.write_bytes(make_faststart_mp4(False))
        self.assertTrue(gates.check_faststart(good))
        self.assertFalse(gates.check_faststart(bad))

    def test_srt_overlap_fails(self):
        bad_srt = "1\n00:00:00,000 --> 00:00:01,500\nHello\n\n2\n00:00:01,000 --> 00:00:02,000\nworld.\n"
        rep = gates.evaluate(self.edl, _clean_measurements(), self.words, bad_srt, self.retranscript)
        self.assertFalse(rep["ok"])
        self.assertEqual({g["name"]: g["status"] for g in rep["gates"]}["captions"], "fail")

    def test_cli_exits_1_on_failure_and_writes_gates_json(self):
        proj = self.w.projects / "g1"
        (proj / "edit" / "transcripts").mkdir(parents=True)
        (proj / "render").mkdir(parents=True)
        final = proj / "render" / "final.mp4"
        final.write_bytes(make_faststart_mp4(False))  # fails faststart -> fails format
        edl_path = proj / "edit" / "edl.json"
        edl_path.write_text(json.dumps(self.edl), encoding="utf-8")
        (proj / "edit" / "transcripts" / "c01.json").write_text(json.dumps({"words": self.words["c01"]}), encoding="utf-8")
        (proj / "render" / "master.srt").write_text(self.srt, encoding="utf-8")

        runner = FakeRunner(duration_s=6.0, fps="30/1", lufs=-14.0, tp=-1.5)
        rep = gates.run_gates(final, edl_path, proj, run=runner)
        self.assertFalse(rep["ok"])
        self.assertTrue((proj / "evidence" / "gates.json").is_file())

        # Direct CLI call (using missing final/mocked ffprobe failure -> exit 1)
        with contextlib.redirect_stdout(io.StringIO()):
            rc = gates.main([str(final), str(edl_path), "--project", str(proj), "--ffmpeg", "false", "--ffprobe", "false"])
        self.assertEqual(rc, 1)


class DecoderTests(unittest.TestCase):
    def test_ffmpeg_decoder_reads_s16le_and_unknown_on_failure(self):
        import array
        import subprocess
        pcm = array.array("h", [0, 1000, -1000, 32767])
        if __import__("sys").byteorder != "little":
            pcm.byteswap()
        ok = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, pcm.tobytes(), b"")
        samples, rate = gates.ffmpeg_decoder(ok, "ffmpeg")("final.mp4")
        self.assertEqual(list(samples), [0, 1000, -1000, 32767])
        self.assertEqual(rate, 48000)
        bad = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, b"", b"boom")
        self.assertIsNone(gates.ffmpeg_decoder(bad, "ffmpeg")("final.mp4"))
        empty = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, b"", b"")
        decoded = gates.ffmpeg_decoder(empty, "ffmpeg")("final.mp4")
        self.assertIsNone(decoded)
        self.assertEqual(gates.pop_gate(None, 0, [1.0])["status"], "unknown")

if __name__ == "__main__":
    unittest.main()
