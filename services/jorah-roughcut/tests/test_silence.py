"""Tests for jorah_roughcut.silence."""
import unittest

from world import FakeRunner

from jorah_roughcut import silence


class SilenceTests(unittest.TestCase):
    def test_parse_silencedetect_and_open_eof(self):
        stderr = (
            "Input #0, wav, from 'a.wav':\n"
            "  Duration: 00:00:10.00, bitrate: 256 kb/s\n"
            "[silencedetect @ 0x123] silence_start: 0\n"
            "[silencedetect @ 0x123] silence_end: 1.25 | silence_duration: 1.25\n"
            "[silencedetect @ 0x123] silence_start: 4.5\n"
            "[silencedetect @ 0x123] silence_end: 5.5 | silence_duration: 1\n"
            "[silencedetect @ 0x123] silence_start: 8.5\n"
        )
        sils = silence.parse_silencedetect(stderr, duration=10.0)
        self.assertEqual(
            sils,
            [
                {"start": 0.0, "end": 1.25},
                {"start": 4.5, "end": 5.5},
                {"start": 8.5, "end": 10.0},
            ],
        )
        regs = silence.speech_regions(sils, 10.0)
        self.assertEqual(
            regs,
            [
                {"start": 1.25, "end": 4.5},
                {"start": 5.5, "end": 8.5},
            ],
        )

    def test_detect_command_uses_injected_runner(self):
        stderr = "[silencedetect @ 0x1] silence_start: 2.0\n[silencedetect @ 0x1] silence_end: 3.0 | silence_duration: 1.0\n"
        runner = FakeRunner(silence_stderr=stderr)
        sils = silence.detect(runner, "ffmpeg", "/tmp/x.wav", noise_db=-35, min_s=0.3, duration=5.0)
        self.assertEqual(sils, [{"start": 2.0, "end": 3.0}])
        cmd = runner.cmds[0]
        self.assertIn("silencedetect=noise=-35dB:d=0.3", cmd)
        self.assertIn("-nostdin", cmd)


if __name__ == "__main__":
    unittest.main()
