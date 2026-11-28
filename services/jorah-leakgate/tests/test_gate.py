"""The gate end to end with fake frames, OCR and gitleaks: the planted fixtures from issue #29, the
clean fixture, fail-closed cases, and that no output ever holds a planted value."""
import json
import unittest

from world import FakeFrames, FakeGitleaks, FakeOcr, Planted, Tmp, cfg_for, deps
from jorah_leakgate import gate
from jorah_leakgate.text import fold

CLEAN_SCREEN = """adam@pc:~/jorah$ just check
python3 -m unittest discover -s services/jorah-leakgate/tests
listening on 127.0.0.1:8080, docs example 192.0.2.10
Co-Authored-By: Claude <noreply@anthropic.com>
version 1.2.3 OK (32 tests)"""

CLEAN_SRT = """1
00:00:00,000 --> 00:00:04,000
Today I'll show how Jorah checks a video before upload.

2
00:00:04,000 --> 00:00:08,500
It reads every frame and what I say, then blocks anything private.
"""


class GateCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Tmp()
        self.p = Planted()
        self.deny = self.tmp.file("deny.txt", self.p.denylist_text())
        self.video = self.tmp.file("final.mp4", "not really a video", 0o644)
        self.srt = self.tmp.file("master.srt", CLEAN_SRT, 0o644)
        self.cfg = cfg_for(self.tmp, self.deny)

    def tearDown(self):
        self.tmp.cleanup()

    def frames(self, texts, extra=()):
        """A 4 s render: interval frames every 0.5 s with these texts, plus scene frames."""
        fr = [(i * 0.5, texts[i] if i < len(texts) else "", "interval") for i in range(8)]
        return FakeFrames(sorted(fr + list(extra)), duration=4.0)

    def run_gate(self, frames, transcript="srt", **kw):
        t = self.srt if transcript == "srt" else transcript
        return gate.check(self.video, t, self.cfg, deps(frames, cfg=self.cfg, **kw))

    def assert_no_values(self, rec):
        blob = json.dumps(rec)
        for v in self.p.values():
            self.assertNotIn(v, blob)
            self.assertNotIn(fold(v), fold(blob).replace(fold(str(self.video)), ""))

    def rules(self, rec):
        return {h["rule"] for h in rec["hits"]}


class PlantedFixtures(GateCase):
    def test_clean_fixture_passes(self):
        rec = self.run_gate(self.frames([CLEAN_SCREEN] * 8))
        self.assertEqual(rec["status"], "pass", rec["problems"] + rec["hits"])
        self.assertEqual(rec["coverage"]["frames_read"], 8)
        self.assertEqual(gate.EXIT[rec["status"]], 0)

    def test_key_in_a_terminal_at_4k(self):
        screen = f"adam@pc:~$ export ANTHROPIC_API_KEY={self.p.anthropic}\n$ "
        rec = self.run_gate(self.frames(["", "", screen, screen]))
        self.assertEqual(rec["status"], "fail")
        hit = [h for h in rec["hits"] if h["rule"] == "gitleaks-anthropic-api-key"]
        self.assertEqual(len(hit), 1, rec["hits"])
        self.assertEqual((hit[0]["at"], hit[0]["until"], hit[0]["frames"]), (1.0, 1.5, 2))
        self.assert_no_values(rec)

    def test_12px_text_read_with_ocr_mistakes(self):
        # What tesseract gives for tiny text: capitals, O for 0 or l for 1, spaces in the token.
        garbled = self.p.tailnet.upper().replace("A", "A ").replace("L", "1")
        rec = self.run_gate(self.frames([f"Tailnet: {garbled}"]))
        self.assertIn("tailnet-name", self.rules(rec))
        self.assertEqual(rec["status"], "fail")
        self.assert_no_values(rec)

    def test_tailnet_shaped_hostname(self):
        rec = self.run_gate(self.frames(["", f"ssh {self.p.user}@{self.p.tailnet_host}"]))
        self.assertTrue({"tailnet-hostname", "tailnet-default-name"} <= self.rules(rec), rec["hits"])
        self.assert_no_values(rec)

    def test_ip_address_even_with_ocr_spacing(self):
        spaced = self.p.ip.replace(".", ". ", 1).replace(".", ",", 2)
        rec = self.run_gate(self.frames([f"inet {spaced}/32 scope global"]))
        self.assertIn("ipv4-address", self.rules(rec))
        self.assert_no_values(rec)

    def test_only_at_a_scene_change(self):
        # A flash between two interval frames is caught by the scene frame.
        rec = self.run_gate(self.frames([], extra=[(2.2, f"chat {self.p.chat_id}", "scene")]))
        hit = [h for h in rec["hits"] if h["rule"] == "telegram-chat"]
        self.assertEqual(hit[0]["at"], 2.2)
        self.assertEqual(rec["coverage"]["scene_frames"], 1)

    def test_spoken_key_in_the_transcript(self):
        srt = self.tmp.file("spoken.srt", "1\n00:00:01,000 --> 00:00:03,000\n"
                            f"so the key is {self.p.anthropic[:40]}\n\n"
                            "2\n00:00:03,000 --> 00:00:06,000\n"
                            f"{self.p.anthropic[40:]} and that's it\n", 0o644)
        rec = self.run_gate(self.frames([]), transcript=srt)
        hit = [h for h in rec["hits"] if h["source"] == "transcript"]
        self.assertEqual([h["rule"] for h in hit], ["gitleaks-anthropic-api-key"])
        self.assertEqual(hit[0]["at"], 1.0)
        self.assert_no_values(rec)

    def test_spoken_address_and_chat_id(self):
        words = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five",
                 "6": "six", "7": "seven", "8": "eight", "9": "nine", ".": "dot"}
        said_ip = " ".join(words[c] for c in self.p.ip)
        said_chat = " ".join(self.p.chat_id)
        seg = {"segments": [{"start": 5.0, "end": 9.0, "text": f"the PC is at {said_ip}"},
                            {"start": 9.0, "end": 12.0, "text": f"and my chat is {said_chat}"}]}
        t = self.tmp.file("t.json", json.dumps(seg), 0o644)
        rec = self.run_gate(self.frames([]), transcript=t)
        self.assertTrue({"ipv4-address", "telegram-chat"} <= self.rules(rec), rec["hits"])
        self.assert_no_values(rec)

    def test_written_gates_json_and_output_hold_no_values(self):
        rec = self.run_gate(self.frames([f"{self.p.user} {self.p.ip} {self.p.anthropic}"]))
        out = self.tmp.dir / "gates.json"
        gate.write(rec, out)
        self.assertEqual(out.stat().st_mode & 0o777, 0o640)
        self.assert_no_values(json.loads(out.read_text()))
        self.assertEqual(rec["status"], "fail")


class FailsClosed(GateCase):
    def assert_unknown(self, rec, words):
        self.assertEqual(rec["status"], "unknown")
        self.assertTrue(any(words in p for p in rec["problems"]), rec["problems"])
        self.assertEqual(gate.EXIT["unknown"], 2)

    def test_missing_denylist(self):
        self.deny.unlink()
        self.assert_unknown(self.run_gate(self.frames([CLEAN_SCREEN])), "no denylist")

    def test_unsafe_denylist(self):
        self.deny.chmod(0o644)
        self.assert_unknown(self.run_gate(self.frames([])), "readable by others")
        self.deny.chmod(0o620)
        self.assert_unknown(self.run_gate(self.frames([])), "writable by group")

    def test_denylist_not_root_owned_when_required(self):
        self.cfg["denylist_require_root"] = True
        self.assert_unknown(self.run_gate(self.frames([])), "not owned by root")

    def test_denylist_link_refused(self):
        link = self.tmp.dir / "link.txt"
        link.symlink_to(self.deny)
        self.cfg["denylist_path"] = str(link)
        self.assert_unknown(self.run_gate(self.frames([])), "not a regular file")

    def test_empty_denylist(self):
        self.deny.write_text("# nothing yet\n")
        self.assert_unknown(self.run_gate(self.frames([])), "no entries")

    def test_no_ocr_engine(self):
        f = self.frames([])
        self.assert_unknown(self.run_gate(f, ocr=FakeOcr(f, broken=True)), "not installed")

    def test_ocr_cannot_read_the_canary(self):
        f = self.frames([CLEAN_SCREEN])
        f.canary_ok = False
        self.assert_unknown(self.run_gate(f), "canary")

    def test_ocr_error_on_one_frame(self):
        f = self.frames([CLEAN_SCREEN] * 8)
        self.assert_unknown(self.run_gate(f, ocr=FakeOcr(f, fail_frame=3)), "frames: tesseract")

    def test_frames_missing(self):
        f = FakeFrames([(0.0, "", "interval"), (0.5, "", "interval")], duration=4.0)
        self.assert_unknown(self.run_gate(f), "only 2 of 8 frames")

    def test_no_transcript(self):
        self.assert_unknown(self.run_gate(self.frames([]), transcript=None), "speech was not checked")

    def test_bad_transcript(self):
        t = self.tmp.file("t.json", json.dumps({"text": "no times"}), 0o644)
        self.assert_unknown(self.run_gate(self.frames([]), transcript=t), "neither segments")

    def test_gitleaks_missing_or_broken(self):
        self.assert_unknown(self.run_gate(self.frames([]), gitleaks=FakeGitleaks("missing")),
                            "gitleaks: gitleaks is not installed")
        self.assert_unknown(self.run_gate(self.frames([]), gitleaks=FakeGitleaks("canary-missed")),
                            "canary")

    def test_hit_with_a_problem_is_still_fail(self):
        f = self.frames([f"chat {self.p.chat_id}"])
        rec = self.run_gate(f, transcript=None)
        self.assertEqual(rec["status"], "fail")
        self.assertTrue(rec["problems"])


class Cleared(GateCase):
    def test_only_a_pass_for_the_same_file(self):
        out = self.tmp.dir / "gates.json"
        gate.write(self.run_gate(self.frames([CLEAN_SCREEN])), out)
        self.assertEqual(gate.cleared(out, self.video), (True, ""))
        self.video.write_text("re-rendered")
        self.assertFalse(gate.cleared(out, self.video)[0])

    def test_fail_unknown_and_missing_never_clear(self):
        out = self.tmp.dir / "gates.json"
        gate.write(self.run_gate(self.frames([f"{self.p.ip}"])), out)
        self.assertEqual(gate.cleared(out, self.video), (False, "the leak gate is fail"))
        gate.write(self.run_gate(self.frames([]), transcript=None), out)
        self.assertEqual(gate.cleared(out, self.video), (False, "the leak gate is unknown"))
        self.assertFalse(gate.cleared(self.tmp.dir / "none.json", self.video)[0])


class TakeFromSpool(GateCase):
    def take(self, proxies):
        d = self.tmp.dir / "take-1"
        d.mkdir()
        files = {"A001.mov": {"kind": "video"}, "B001.mov": {"kind": "video"},
                 "mac.wav": {"kind": "audio"}}
        (d / "take.json").write_text(json.dumps({"schema": "jorah-media/take@1", "files": files,
                                                 "proxies": proxies}))
        return d

    def test_each_finished_proxy_is_checked_and_an_unfinished_one_is_unknown(self):
        d = self.take({"A001.mov": {"status": "done", "path": str(self.video)},
                       "B001.mov": {"status": "waiting"}})
        rec = gate.check_take(d, self.srt, self.cfg, deps(self.frames([CLEAN_SCREEN]), cfg=self.cfg))
        self.assertEqual(rec["clips"]["A001.mov"]["status"], "pass")
        self.assertEqual(rec["clips"]["B001.mov"]["status"], "unknown")
        self.assertEqual(rec["status"], "unknown")

    def test_a_hit_in_any_proxy_fails_the_take(self):
        d = self.take({"A001.mov": {"status": "done", "path": str(self.video)}})
        rec = gate.check_take(d, self.srt, self.cfg,
                              deps(self.frames([self.p.tailnet_host]), cfg=self.cfg))
        self.assertEqual(rec["status"], "fail")

    def test_wrong_schema(self):
        d = self.tmp.dir / "t"
        d.mkdir()
        (d / "take.json").write_text('{"schema": "something@2"}')
        self.assertEqual(gate.check_take(d, None, self.cfg)["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
