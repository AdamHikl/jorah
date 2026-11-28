"""Tests for jorah_roughcut.compile_edl using synthetic transcripts."""
import unittest

from world import SpoolWorld, make_word

from jorah_roughcut import compile_edl, pack, take


class CompileEdlTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        tdir = self.w.write_take(
            clips=[{"rel": "C001.mov", "wav": "mic.wav", "duration_s": 30.0, "fps": 30.0, "offset_s": 0.0}]
        )
        self.take = take.load_take(tdir)
        clip = self.take.clips[0]
        self.words = [
            make_word("First", 1.0, 1.5),
            make_word("sentence.", 1.6, 2.5),
            make_word("Second", 4.0, 4.5),
            make_word("sentence.", 4.6, 5.5),
            make_word("Third", 7.0, 7.5),
            make_word("sentence.", 7.6, 8.5),
            make_word("Fourth", 10.0, 10.5),
            make_word("sentence.", 10.6, 11.5),
        ]
        self.words_by_clip = {"c01": self.words}
        self.phrases = pack.pack(self.words_by_clip, silence=0.5)
        self.meta = {"c01": {"clip_sha256": clip.sha256, "wav_sha256": clip.wav_sha256}}

    def _sel(self, segs, target=5.0, hard=False, chapters=None):
        return {
            "schema": "jorah-video/selection@1",
            "target_seconds": target,
            "hard_length": hard,
            "segments": segs,
            "chapters": chapters or [],
        }

    def test_happy_path_frames_and_chapters(self):
        sel = self._sel(
            [
                {"phrase_ids": ["p0001", "p0002"], "reason": "good", "beat": "intro"},
                {"phrase_ids": ["p0004"], "reason": "close", "beat": "cta"},
            ],
            target=6.5,
            chapters=[{"title": "Intro", "at_phrase": "p0001"}, {"title": "CTA", "at_phrase": "p0004"}],
        )
        edl = compile_edl.compile_edl(self.phrases, self.words_by_clip, self.take, sel, transcript_meta=self.meta)
        self.assertEqual(edl["schema"], 1)
        self.assertEqual(edl["fps"], "30/1")
        self.assertEqual(len(edl["segments"]), 2)
        s1, s2 = edl["segments"]
        # p0001 starts at 1.0 - 0.08 = 0.92 -> frame floor(27.6) = 27
        # p0002 ends at 5.5 + 0.12 = 5.62 -> frame ceil(168.6) = 169
        self.assertEqual((s1["in_frame"], s1["out_frame"]), (27, 169))
        s1_dur = (169 - 27) / 30.0
        self.assertAlmostEqual(edl["chapters"][0]["at"], 0.0, places=4)
        self.assertAlmostEqual(edl["chapters"][1]["at"], s1_dur, places=4)
        self.assertEqual(edl["captions"], {"mode": "sidecar", "burn": False})

    def test_rejects_unknown_phrase_and_duplicate_and_non_consecutive(self):
        with self.assertRaises(compile_edl.EdlError):
            compile_edl.compile_edl(
                self.phrases, self.words_by_clip, self.take,
                self._sel([{"phrase_ids": ["p9999"]}], target=2.0),
            )
        with self.assertRaises(compile_edl.EdlError):
            compile_edl.compile_edl(
                self.phrases, self.words_by_clip, self.take,
                self._sel([{"phrase_ids": ["p0001"]}, {"phrase_ids": ["p0001"]}], target=3.5),
            )
        with self.assertRaises(compile_edl.EdlError):
            compile_edl.compile_edl(
                self.phrases, self.words_by_clip, self.take,
                self._sel([{"phrase_ids": ["p0001", "p0003"]}], target=3.5),
            )

    def test_rejects_overlap_when_neighboring_phrases_selected_too_close(self):
        # Construct two phrases whose gaps are narrower than two segments' frame-snapping or overlapping words.
        # Put p0002 starting at 2.60 and p0001 ending at 2.58: midpoint is 2.59;
        # at 30fps, out_frame of s1 = ceil(2.59*30)=78 (2.60s) and in_frame of s2 = floor(2.59*30)=77 (2.5667s)!
        # Both overlap on frame 77..78!
        tight_words = {
            "c01": [
                make_word("One", 1.0, 2.58),
                make_word("Two", 2.60, 4.00),
            ]
        }
        # Force two phrases by splitting manually
        tight_phrases = [
            {"id": "p0001", "clip": "c01", "start": 1.0, "end": 2.58, "text": "One", "word_range": [0, 0]},
            {"id": "p0002", "clip": "c01", "start": 2.60, "end": 4.00, "text": "Two", "word_range": [1, 1]},
        ]
        # Give tiny gap so frame snapping lands inside a word OR overlaps
        # Here gap 2.58..2.60 -> mid=2.59 -> 77/30=2.5667 is inside "One" (1.0..2.58)!
        # So test cut-inside-a-word directly here, and overlap with a gap at exact frame boundary where floor/ceil overlap?
        # Wait: let's test cut-inside-a-word with tight_words, and overlap with 2 segments whose phrases are close.
        with self.assertRaises(compile_edl.EdlError) as ctx:
            compile_edl.compile_edl(
                tight_phrases, tight_words, self.take,
                self._sel([{"phrase_ids": ["p0001"]}, {"phrase_ids": ["p0002"]}], target=3.0),
            )
        self.assertIn("cut inside a word", str(ctx.exception))

    def test_rejects_overlapping_segments_in_same_clip(self):
        # Words with gap [2.00, 2.02] at 30fps: frame 60 = 2.000s, frame 61 = 2.033s.
        # Word 0: [1.0, 2.00], Word 1: [2.035, 3.00] -> midpoint = 2.0175.
        # Wait: 2.0175*30 = 60.525 -> seg1 out_frame = ceil(60.525) = 61 (2.0333 <= 2.035, safe!)
        # seg2 in_frame = floor(60.525) = 60 (2.000 >= 2.000, safe!)
        # And seg1 [.., 61) intersects seg2 [60, ..) -> OVERLAP!
        words = {
            "c01": [
                make_word("Alpha", 1.0, 2.00),
                make_word("Beta", 2.035, 3.00),
            ]
        }
        phrases = [
            {"id": "p0001", "clip": "c01", "start": 1.0, "end": 2.00, "text": "Alpha", "word_range": [0, 0]},
            {"id": "p0002", "clip": "c01", "start": 2.035, "end": 3.00, "text": "Beta", "word_range": [1, 1]},
        ]
        with self.assertRaises(compile_edl.EdlError) as ctx:
            compile_edl.compile_edl(
                phrases, words, self.take,
                self._sel([{"phrase_ids": ["p0001"]}, {"phrase_ids": ["p0002"]}], target=2.0),
            )
        self.assertIn("overlapping segments", str(ctx.exception))

    def test_rejects_changed_checksum_and_bad_duration(self):
        bad_meta = {"c01": {"clip_sha256": "deadbeef", "wav_sha256": self.take.clips[0].wav_sha256}}
        with self.assertRaises(compile_edl.EdlError) as ctx:
            compile_edl.compile_edl(
                self.phrases, self.words_by_clip, self.take,
                self._sel([{"phrase_ids": ["p0001"]}], target=1.7),
                transcript_meta=bad_meta,
            )
        self.assertIn("checksum", str(ctx.exception))

        # Duration outside +/-10%
        with self.assertRaises(compile_edl.EdlError):
            compile_edl.compile_edl(
                self.phrases, self.words_by_clip, self.take,
                self._sel([{"phrase_ids": ["p0001"]}], target=10.0),
            )

        # hard_length +/- 1s
        with self.assertRaises(compile_edl.EdlError):
            compile_edl.compile_edl(
                self.phrases, self.words_by_clip, self.take,
                self._sel([{"phrase_ids": ["p0001"]}], target=3.0, hard=True),
            )

    def test_overrides_cut_keep_pad_and_survive_new_selection(self):
        overrides = {
            "schema": "jorah-video/overrides@1",
            "cut_phrases": ["p0002"],
            "keep_phrases": ["p0004"],
            "pad_ms": {"p0001": [40, 200]},
        }
        sel1 = self._sel([{"phrase_ids": ["p0001", "p0002", "p0003"], "beat": "main"}], target=5.5)
        edl1 = compile_edl.compile_edl(self.phrases, self.words_by_clip, self.take, sel1, overrides=overrides)
        # p0001..p0003 split around cut p0002 into [p0001] and [p0003], then kept p0004 appended in source order
        self.assertEqual([s["phrase_ids"] for s in edl1["segments"]], [["p0001"], ["p0003"], ["p0004"]])
        self.assertTrue(edl1["segments"][0]["override"])
        self.assertEqual(edl1["segments"][0]["pad_ms"], [40, 200])
        self.assertTrue(edl1["segments"][1]["override"])
        self.assertTrue(edl1["segments"][2]["override"])

        # Unknown override ID rejected
        with self.assertRaises(compile_edl.EdlError):
            compile_edl.compile_edl(
                self.phrases, self.words_by_clip, self.take, sel1,
                overrides={"schema": "jorah-video/overrides@1", "cut_phrases": ["p9999"]},
            )

        # Re-compile with a DIFFERENT selection and the SAME overrides -> overrides still applied!
        sel2 = self._sel([{"phrase_ids": ["p0001", "p0002"], "beat": "short"}], target=3.5)
        edl2 = compile_edl.compile_edl(self.phrases, self.words_by_clip, self.take, sel2, overrides=overrides)
        self.assertEqual([s["phrase_ids"] for s in edl2["segments"]], [["p0001"], ["p0004"]])


if __name__ == "__main__":
    unittest.main()
