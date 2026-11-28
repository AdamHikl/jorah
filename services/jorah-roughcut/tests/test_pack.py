"""Tests for jorah_roughcut.pack."""
import unittest

from world import SpoolWorld, make_word

from jorah_roughcut import pack, take


class PackTests(unittest.TestCase):
    def test_pack_breaks_at_half_second_and_assigns_ids(self):
        words = {
            "c01": [
                make_word("Hello", 1.0, 1.3),
                make_word("world.", 1.4, 1.8),
                make_word("Next", 2.3, 2.6),  # gap 2.3 - 1.8 = 0.5 -> break
                make_word("line.", 2.7, 3.0),
            ],
            "c02": [
                make_word("Second", 0.5, 0.8),
                make_word("clip.", 0.9, 1.2),
            ],
        }
        phrases = pack.pack(words, silence=0.5)
        self.assertEqual([p["id"] for p in phrases], ["p0001", "p0002", "p0003"])
        self.assertEqual(phrases[0]["text"], "Hello world.")
        self.assertEqual(phrases[0]["word_range"], [0, 1])
        self.assertEqual(phrases[1]["word_range"], [2, 3])
        self.assertEqual(phrases[2]["clip"], "c02")

    def test_retake_clusters_window_and_short_phrase_ignore(self):
        words = {
            "c01": [
                make_word("Hi", 1.0, 1.2),  # < 3 words -> ignored
                make_word("This", 10.0, 10.2),
                make_word("is", 10.25, 10.4),
                make_word("our", 10.45, 10.6),
                make_word("launch", 10.65, 10.9),
                make_word("video.", 10.95, 11.3),
                make_word("This", 40.0, 40.2),  # 30s later -> clusters
                make_word("is", 40.25, 40.4),
                make_word("the", 40.45, 40.6),
                make_word("launch", 40.65, 40.9),
                make_word("video!", 40.95, 41.3),
                make_word("This", 240.0, 240.2),  # 200s later -> outside 120s window
                make_word("is", 240.25, 240.4),
                make_word("our", 240.45, 240.6),
                make_word("launch", 240.65, 240.9),
                make_word("video.", 240.95, 241.3),
            ]
        }
        phrases = pack.pack(words, silence=0.5)
        pack.retake_clusters(phrases, window_s=120.0, threshold=0.8)
        self.assertNotIn("cluster", phrases[0])
        self.assertEqual(phrases[1]["cluster"], "r01")
        self.assertNotIn("last_in_cluster", phrases[1])
        self.assertEqual(phrases[2]["cluster"], "r01")
        self.assertTrue(phrases[2]["last_in_cluster"])
        self.assertNotIn("cluster", phrases[3])

    def test_script_lines_and_markdown_format(self):
        w = SpoolWorld()
        self.addCleanup(w.cleanup)
        tdir = w.write_take(
            clips=[{"rel": "C001.mov", "wav": "mic.wav", "offset_s": 4.0}],
            sidecars={"mic.json": {"audio_file": "mic.wav", "lines": [{"line": 7, "t": 15.0}]}},
        )
        clip = take.load_take(tdir).clips[0]
        words = {"c01": [make_word("Testing", 12.4, 13.0), make_word("lines", 13.1, 14.0), make_word("now", 14.1, 15.1)]}
        phrases = pack.pack(words)
        phrases[0]["cluster"] = "r03"
        pack.script_lines(phrases, clip)  # 12.4 + 4.0 = 16.4 >= 15.0 -> L7
        self.assertEqual(phrases[0]["script_line"], 7)
        md = pack.render_markdown(phrases)
        self.assertIn("p0001 c01 [012.40-015.10] r03 L7 Testing lines now", md)


if __name__ == "__main__":
    unittest.main()
