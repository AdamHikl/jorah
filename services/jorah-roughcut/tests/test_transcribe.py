"""Tests for jorah_roughcut.transcribe."""
import builtins
import sys
import unittest
from unittest import mock

from world import FakeRunner, FakeTranscriber, SpoolWorld, make_word

from jorah_roughcut import take, transcribe


class TranscribeTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        tdir = self.w.write_take(
            clips=[{"rel": "C001.mov", "wav": "mic.wav", "duration_s": 10.0, "offset_s": 4.0}]
        )
        self.clip = take.load_take(tdir).clips[0]
        self.cache_dir = self.w.projects / "p" / "cache"

    def test_round_trip_shift_and_cache(self):
        wav_words = [
            make_word("before", 1.0, 2.0),      # clip -3..-2 -> dropped
            make_word("Hello", 5.0, 5.5),       # clip 1.0..1.5 -> kept
            make_word("world.", 6.0, 6.6),      # clip 2.0..2.6 -> kept
            make_word("after", 15.0, 16.0),     # clip 11..12 -> dropped
        ]
        tr = FakeTranscriber(wav_words, name="fake:m1")
        runner = FakeRunner()

        res1 = transcribe.transcribe_clip(self.clip, tr, self.cache_dir, runner, "ffmpeg")
        self.assertEqual(len(tr.calls), 1)
        self.assertEqual([w["text"] for w in res1["words"]], ["Hello", "world."])
        self.assertAlmostEqual(res1["words"][0]["start"], 1.0)
        self.assertAlmostEqual(res1["words"][1]["end"], 2.6)
        self.assertEqual(res1["clip_sha256"], self.clip.sha256)
        self.assertEqual(res1["wav_sha256"], self.clip.wav_sha256)
        self.assertEqual(res1["transcriber"], "fake:m1")

        # Second call hits cache and does not invoke transcriber or extract_audio again.
        prev_cmds = len(runner.cmds)
        res2 = transcribe.transcribe_clip(self.clip, tr, self.cache_dir, runner, "ffmpeg")
        self.assertEqual(len(tr.calls), 1)
        self.assertEqual(len(runner.cmds), prev_cmds)
        self.assertEqual(res2["words"], res1["words"])

        # Changing model name changes cache key and re-invokes transcriber.
        tr2 = FakeTranscriber(wav_words, name="fake:m2")
        transcribe.transcribe_clip(self.clip, tr2, self.cache_dir, runner, "ffmpeg")
        self.assertEqual(len(tr2.calls), 1)

    def test_missing_faster_whisper_raises_clear_error(self):
        real_import = builtins.__import__

        def block_fw(name, *args, **kwargs):
            if name == "faster_whisper" or name.startswith("faster_whisper."):
                raise ImportError("No module named 'faster_whisper'")
            return real_import(name, *args, **kwargs)

        with mock.patch.dict(sys.modules, {"faster_whisper": None}):
            with mock.patch("builtins.__import__", side_effect=block_fw):
                with self.assertRaises(transcribe.TranscribeError) as ctx:
                    transcribe.FasterWhisperTranscriber()
        self.assertIn("not installed", str(ctx.exception))
        self.assertIn("README", str(ctx.exception))

    def test_filler_suspects_both_signals(self):
        words = [
            make_word("So", 0.5, 0.7),
            make_word("umm,", 0.8, 1.1),
            make_word("today", 1.2, 1.6),
        ]
        regions = [
            {"start": 0.4, "end": 1.7},   # covered by words
            {"start": 3.0, "end": 3.5},   # speech with no words
            {"start": 5.0, "end": 6.4},   # words, then 0.6 s of uncovered speech
            {"start": 8.0, "end": 8.1},   # too short to flag
        ]
        words.append(make_word("right", 5.1, 5.8))
        suspects = transcribe.filler_suspects(words, regions, min_gap=0.25)
        self.assertEqual(len(suspects), 3)
        self.assertEqual(suspects[0]["reason"], "filler word")
        self.assertEqual(suspects[0]["text"], "umm,")
        self.assertEqual(suspects[1]["reason"], "speech with no words (possible filler Whisper dropped)")
        self.assertAlmostEqual(suspects[1]["start"], 3.0)
        self.assertAlmostEqual(suspects[2]["start"], 5.8)
        self.assertAlmostEqual(suspects[2]["end"], 6.4)

    def _fake_fw(self):
        import types
        fake = types.ModuleType("faster_whisper")
        fake.WhisperModel = mock.MagicMock(name="WhisperModel")
        return fake

    def test_prompt_changes_cache_name(self):
        model_dir = str(self.w.root)
        with mock.patch.dict(sys.modules, {"faster_whisper": self._fake_fw()}):
            a = transcribe.FasterWhisperTranscriber(model=model_dir, initial_prompt="uh")
            b = transcribe.FasterWhisperTranscriber(model=model_dir, initial_prompt="um")
        self.assertNotEqual(a.name, b.name)

    def test_default_is_pinned_local_dir_on_cpu_int8_offline(self):
        self.assertEqual(transcribe.DEFAULT_MODEL, "/opt/jorah-tools/models/faster-whisper-large-v3")
        fake = self._fake_fw()
        with mock.patch.dict(sys.modules, {"faster_whisper": fake}):
            with self.assertRaises(transcribe.TranscribeError) as ctx:
                transcribe.FasterWhisperTranscriber(model=str(self.w.root / "no-such-model"))
            self.assertIn("--model", str(ctx.exception))
            t = transcribe.FasterWhisperTranscriber(model=str(self.w.root))
            t._get_model()
        fake.WhisperModel.assert_called_once_with(str(self.w.root), device="cpu", compute_type="int8", local_files_only=True)
        self.assertIn(":device=cpu:compute=int8:", t.name)


if __name__ == "__main__":
    unittest.main()
