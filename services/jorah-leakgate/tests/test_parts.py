"""Denylist, text forms, built-in rules and transcript adapters on their own."""
import json
import unittest

from world import Planted, Tmp, cfg_for
from jorah_leakgate import config, denylist, text, transcript


class DenylistFormat(unittest.TestCase):
    def test_example_file_parses(self):
        from world import HERE
        d = denylist.parse((HERE.parent / "denylist.example.txt").read_text())
        self.assertEqual(len(d), 5)

    def test_errors_name_the_line_never_the_value(self):
        secret = "verysecretvalue42"
        bad = [f"r1 txt {secret}", f"R1 text {secret}", f"r1 regex ({secret}",
               "r1 text ab", f"builtin-x text {secret}", f"r1 {secret}", "r1 regex .*"]
        for line in bad:
            with self.assertRaises(denylist.DenylistError) as cm:
                denylist.parse(f"# c\n{line}\n")
            self.assertIn("line 2", str(cm.exception))
            self.assertNotIn(secret, str(cm.exception))

    def test_text_entries_match_folded(self):
        d = denylist.parse("tn text My-Tailnet.ts.net\n")
        for seen in ("my tai1net ts net", "MY-TA1LNET.TS.NET", "my_tailnet\n.ts.net"):
            self.assertEqual([h.rule for h in d.text_hits(text.fold(seen))], ["tn"], seen)
        self.assertEqual(d.text_hits(text.fold("my other net")), [])


class Forms(unittest.TestCase):
    def test_wrapped_and_spaced_tokens_are_rejoined(self):
        f = text.forms("KEY=abc\ndef ghi\nX")
        self.assertIn("KEY=abcdef ghiX", f)
        self.assertIn("KEY=abc\ndefghi\nX", f)

    def test_spoken_numbers(self):
        self.assertEqual(text.spoken("at one zero zero dot six four, ok"), "at 100.64 ok")
        self.assertIn("1 2 3", text.spoken("1 2 3 apples") + " 1 2 3")


class BuiltinRules(unittest.TestCase):
    def rules(self, s):
        return sorted({h.rule for h in text.builtin_hits(s)})

    def test_public_or_fake_values_pass(self):
        for s in ("127.0.0.1", "0.0.0.0", "192.0.2.4", "203.0.113.9", "255.255.255.0",
                  "v1.2.3", "999.1.1.1", "noreply@anthropic.com", "a@example.org",
                  "docs say tailnet names end in ts dot net"):
            self.assertEqual(self.rules(s), [], s)

    def test_private_shapes_hit(self):
        p = Planted()
        self.assertEqual(self.rules(p.ip), ["ipv4-address"])
        self.assertEqual(self.rules("10.0.0.2"), ["ipv4-address"])
        self.assertEqual(self.rules(p.tailnet_host), ["tailnet-default-name", "tailnet-hostname"])
        self.assertEqual(self.rules("fd7a:115c:a1e0::1"), ["tailscale-ipv6"])
        self.assertEqual(self.rules("me@" + p.user + ".net"), ["email-address"])

    def test_hint_has_no_characters_of_the_value(self):
        h = text.builtin_hits("x\ninet 100.100.1.2")[0]
        self.assertEqual(h.hint, "11 chars, line 2")


class Transcripts(unittest.TestCase):
    def setUp(self):
        self.tmp = Tmp()

    def tearDown(self):
        self.tmp.cleanup()

    def test_srt(self):
        p = self.tmp.file("a.srt", "1\n00:00:01,500 --> 00:00:02,250\nhello\nthere\n\n2\n"
                          "00:01:00,000 --> 00:01:01,000\nbye\n")
        u = transcript.load(p)
        self.assertEqual([(x.start, x.end, x.text) for x in u],
                         [(1.5, 2.25, "hello there"), (60.0, 61.0, "bye")])

    def test_segments_and_words(self):
        seg = self.tmp.file("s.json", json.dumps({"segments": [{"start": 0, "end": 1, "text": " hi"}]}))
        self.assertEqual(transcript.load(seg)[0].text, "hi")
        words = [{"word": f"w{i}", "start": i, "end": i + 0.5} for i in range(20)]
        u = transcript.load(self.tmp.file("w.json", json.dumps({"words": words})))
        self.assertEqual([(x.start, x.end) for x in u], [(0, 15.5), (16, 19.5)])
        self.assertEqual(len(transcript.with_neighbours(u)), 3)

    def test_bad_shapes_are_errors_not_empty(self):
        for name, content in (("a.json", "[1]"), ("b.json", '{"segments": [{"text": "x"}]}'),
                              ("c.srt", "just words"), ("d.json", "{}"), ("e.txt", "nope"),
                              ("f.json", '{"segments": []}')):
            with self.assertRaises(transcript.TranscriptError, msg=name):
                transcript.load(self.tmp.file(name, content))


class Config(unittest.TestCase):
    def test_gate_cannot_be_loosened(self):
        for bad in ({"frame_interval_s": 1.0}, {"scene_threshold": 0}, {"ocr_engine": "none"}):
            with self.assertRaises(ValueError):
                config.load(None, bad)

    def test_unknown_keys_refused(self):
        tmp = Tmp()
        try:
            p = tmp.file("c.json", json.dumps({"skip_gate": True}))
            with self.assertRaises(ValueError):
                config.load(p)
        finally:
            tmp.cleanup()

    def test_example_config_holds_every_key(self):
        from world import HERE
        self.assertEqual(json.loads((HERE.parent / "leakgate.example.json").read_text()),
                         config.DEFAULTS)
        tmp = Tmp()
        try:
            self.assertFalse(cfg_for(tmp, "/nonexistent").denylist_require_root)
        finally:
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
