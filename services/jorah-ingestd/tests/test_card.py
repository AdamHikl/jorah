"""JORAH STORAGE card batches: card.json gates them, every file is checked against it, and the
batch splits into teleprompter takes, folders and runs of loose clips."""
import hashlib
import json
import unittest
from unittest import mock

from test_spool import Fakes
from world import Root, video_report, wav_report

from jorah_ingestd import card, cli, proxy, scan, spool

CARD = "card-20261128-120000"


def sidecar(take, start="2026-11-28T11:00:00+01:00"):
    return json.dumps({"schema": card.TAKE_AUDIO, "audio_file": f"{take}.wav", "start_time": start,
                       "device": "MacBook Pro Microphone", "sample_rate": 48000, "take": take,
                       "lines": [{"line": 0, "t": 0.0}, {"line": 1, "t": 40.0}]}).encode()


def card_json(files, wrong=(), **extra):
    data = {"schema": card.SCHEMA, "label": "JORAH STORAGE", "volume_serial": "1234-ABCD",
            "started_at": "2026-11-28T12:00:00Z", "finished_at": "2026-11-28T12:03:00Z",
            "files": [{"path": p, "size": len(b),
                       "sha256": ("0" * 64 if p in wrong else hashlib.sha256(b).hexdigest()),
                       "mtime": "2026-11-28T10:00:00Z"} for p, b in sorted(files.items())],
            "skipped": [{"path": "notes.txt", "reason": "not video, sound or .json"}]}
    data.update(extra)
    return json.dumps(data).encode("utf-8-sig")  # PowerShell 5.1 may write a BOM


FILES = {
    "Jorah Takes/demo-1/demo-1.wav": b"wav " * 50,
    "Jorah Takes/demo-1/demo-1.json": sidecar("demo-1"),
    "DCIM/100APPLE/IMG_0001.MOV": b"clip during the take",
    "DCIM/100APPLE/IMG_0002.MOV": b"b-roll at two",
    "DCIM/100APPLE/IMG_0003.MOV": b"b-roll five minutes later",
    "DCIM/100APPLE/IMG_0004.MOV": b"b-roll an hour later",
    "Trip/a.mp4": b"a phone video in its own folder",
}
REPORTS = {
    "demo-1.wav": wav_report(120.0),
    "IMG_0001.MOV": video_report(60.0, "2026-11-28T10:00:30Z", color_transfer="arib-std-b67"),
    "IMG_0002.MOV": video_report(60.0, "2026-11-28T14:00:00Z", width=1920, height=1080,
                                 pix_fmt="yuv420p", color_transfer="unknown",
                                 color_primaries="unknown"),
    "IMG_0003.MOV": video_report(30.0, "2026-11-28T14:05:00Z", color_transfer="arib-std-b67"),
    "IMG_0004.MOV": video_report(30.0, "2026-11-28T15:20:00Z", color_transfer="arib-std-b67"),
    "a.mp4": video_report(20.0, "2026-11-27T09:00:00Z", color_transfer="arib-std-b67"),
}


class CardBase(unittest.TestCase):
    def setUp(self):
        self.root = Root(default_color="hlg")
        self.addCleanup(self.root.cleanup)
        self.cfg = self.root.cfg
        self.fakes = Fakes(REPORTS)
        for target, attr, fn in ((spool.probe, "run_ffprobe", self.fakes.ffprobe),
                                 (proxy.subprocess, "run", self.fakes.run),
                                 (proxy, "has_filters", lambda *a: True)):
            p = mock.patch.object(target, attr, fn)
            p.start()
            self.addCleanup(p.stop)

    def put(self, files=FILES, cj=None):
        self.root.take(CARD, dict(files))
        if cj is not False:
            (self.cfg.incoming / CARD / "card.json").write_bytes(cj or card_json(files))

    def run_card(self):
        folder, entries = scan.groups(self.cfg.incoming)[f"card:{CARD}"]
        return card.ingest_card(self.cfg, f"card:{CARD}", folder, entries, log=lambda m: None,
                                decode=self.fakes.decode)

    def result(self):
        return json.loads(card.result_path(self.cfg, CARD).read_text())


class SplitTest(CardBase):
    def test_a_card_splits_into_takes_and_says_what_it_spooled(self):
        self.put()
        res = self.run_card()
        # "done" is about the card's files; a take's own questions (sync, say) stay in its take.json.
        self.assertEqual(res["status"], "done", res)
        r = self.result()
        self.assertEqual(r["schema"], "jorah-media/card-result@1")
        self.assertEqual((r["label"], r["volume_serial"]), ("JORAH STORAGE", "1234-ABCD"))
        take_of = {p: (f["take"], f["media"]) for p, f in r["files"].items()}
        self.assertEqual(take_of, {
            "Jorah Takes/demo-1/demo-1.wav": ("demo-1", "demo-1.wav"),
            "Jorah Takes/demo-1/demo-1.json": ("demo-1", "demo-1.json"),
            "DCIM/100APPLE/IMG_0001.MOV": ("demo-1", "IMG_0001.MOV"),  # overlaps the take
            "DCIM/100APPLE/IMG_0002.MOV": ("clips-20261128-140000", "IMG_0002.MOV"),
            "DCIM/100APPLE/IMG_0003.MOV": ("clips-20261128-140000", "IMG_0003.MOV"),
            "DCIM/100APPLE/IMG_0004.MOV": ("clips-20261128-152000", "IMG_0004.MOV"),
            "Trip/a.mp4": ("trip", "a.mp4"),
        })
        for p, f in r["files"].items():
            self.assertEqual(f["status"], "spooled", p)
            self.assertEqual(f["sha256"], hashlib.sha256(FILES[p]).hexdigest(), p)
        self.assertIn("1 file(s) stayed on the card", r["notes"][0])
        # Originals and card.json leave incoming; a copy of card.json stays in state.
        self.assertFalse((self.cfg.incoming / CARD).exists())
        self.assertTrue((self.cfg.state / "cards" / f"{CARD}.card.json").exists())
        man = spool.read_manifest(self.cfg.spool / "demo-1")
        self.assertEqual(man["files"]["IMG_0001.MOV"]["origin"],
                         {"card": CARD, "path": "DCIM/100APPLE/IMG_0001.MOV"})
        # The untagged 8-bit clip is Rec.709, assumed; the tagged ones keep their tag.
        b = spool.read_manifest(self.cfg.spool / "clips-20261128-140000")["files"]
        self.assertEqual(b["IMG_0002.MOV"]["color"], {"value": "rec709", "basis": "assumed"})
        self.assertEqual(b["IMG_0003.MOV"]["color"]["value"], "hlg")
        # No Mac WAV in a b-roll take: the clips use their own sound, which is no question.
        broll = spool.read_manifest(self.cfg.spool / "clips-20261128-152000")
        self.assertEqual(broll["pairs"][0]["status"], "camera")
        self.assertEqual(broll["questions"], [])
        self.assertEqual(broll["layout"], "wide")
        summary = spool.status_summary(self.cfg)["cards"]
        self.assertEqual(summary[0]["card"], CARD)
        self.assertEqual(summary[0]["spooled"], 7)

    def test_a_sha_mismatch_is_a_question_and_the_original_stays(self):
        bad = "Trip/a.mp4"
        self.put(cj=card_json(FILES, wrong={bad}))
        res = self.run_card()
        self.assertEqual(res["status"], "question")
        r = self.result()
        self.assertEqual(r["files"][bad]["status"], "mismatch")
        self.assertIsNone(r["files"][bad]["sha256"])
        self.assertTrue(any("SHA-256 differs" in q and bad in q for q in r["questions"]))
        self.assertTrue((self.cfg.incoming / CARD / bad).exists())
        self.assertTrue((self.cfg.incoming / CARD / "card.json").exists())
        self.assertFalse((self.cfg.spool / "trip" / "media" / "a.mp4").exists())
        self.assertEqual(r["files"]["DCIM/100APPLE/IMG_0004.MOV"]["status"], "spooled")
        # Run again on the same bytes: still a mismatch, and not copied a second time.
        with mock.patch.object(spool, "copy_hash", side_effect=AssertionError("copied")):
            self.run_card()
        self.assertEqual(self.result()["files"][bad]["status"], "mismatch")

    def test_unlisted_and_missing_files_are_questions(self):
        files = dict(FILES)
        self.put(files, cj=card_json({k: v for k, v in files.items() if k != "Trip/a.mp4"}
                                     | {"DCIM/100APPLE/IMG_0009.MOV": b"never copied"}))
        self.run_card()
        r = self.result()
        self.assertEqual(r["files"]["Trip/a.mp4"]["status"], "unlisted")
        self.assertEqual(r["files"]["DCIM/100APPLE/IMG_0009.MOV"]["status"], "missing")
        self.assertTrue((self.cfg.incoming / CARD / "Trip/a.mp4").exists())
        self.assertEqual(r["status"], "question")

    def test_an_unsafe_card_json_spools_nothing(self):
        for bad in ("../etc/passwd", "/abs.mov", "C:/x.mov", "a\\b.mov", "a/./b.mov"):
            self.assertFalse(card.safe_path(bad), bad)
        self.put(cj=card_json(FILES) .replace(b"Trip/a.mp4", b"../a.mp4"))
        res = self.run_card()
        self.assertEqual(res["status"], "question")
        self.assertIn("unsafe path", self.result()["questions"][0])
        self.assertEqual(list(self.cfg.spool.iterdir()), [])

    def test_refused_for_space_retries_with_the_same_split(self):
        self.put()
        with mock.patch.object(spool, "free_bytes", return_value=0):
            res = self.run_card()
        self.assertEqual(res["status"], "refused")
        r = self.result()
        self.assertEqual(r["status"], "waiting")
        self.assertEqual(r["files"]["DCIM/100APPLE/IMG_0001.MOV"]["take"], "demo-1")
        self.assertEqual(r["files"]["DCIM/100APPLE/IMG_0001.MOV"]["status"], "pending")
        self.run_card()
        self.assertEqual(self.result()["files"]["DCIM/100APPLE/IMG_0001.MOV"]["status"], "spooled")


class GateTest(CardBase):
    def test_a_card_waits_for_card_json_and_then_needs_no_settle_time(self):
        self.put(cj=False)
        clock = [0.0]
        settler = scan.Settler(30, lambda: clock[0])
        self.assertEqual(settler.update(scan.groups(self.cfg.incoming)), [])
        clock[0] = 1000.0
        self.assertEqual(settler.update(scan.groups(self.cfg.incoming)), [])
        runner = cli.Runner(self.cfg)
        runner.write_status(scan.groups(self.cfg.incoming))
        status = json.loads((self.cfg.state / "status.json").read_text())
        self.assertIn("waiting for card.json", status["incoming"][f"card:{CARD}"])
        (self.cfg.incoming / CARD / "card.json").write_bytes(card_json(FILES))
        self.assertEqual(settler.update(scan.groups(self.cfg.incoming)), [f"card:{CARD}"])

    def test_only_card_named_folders_are_cards(self):
        self.root.take("card-notes", {"a.mov": b"x"})
        self.root.take("CARD-20261128-120000-2", {"a.mov": b"x"})
        keys = set(scan.groups(self.cfg.incoming))
        self.assertEqual(keys, {"dir:card-notes", "card:CARD-20261128-120000-2"})


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.cfg = Root().cfg

    def clip(self, start, dur=60.0, kind="video"):
        return {"kind": kind, "size": 1, "source_mtime": None,
                "probe": {"creation_time": start, "duration_s": dur}}

    def test_runs_of_loose_clips_split_on_a_15_minute_gap(self):
        files = {"A.MOV": self.clip("2026-11-28T10:00:00Z"),
                 "DCIM/B.MOV": self.clip("2026-11-28T10:15:00Z"),   # 14 min after A ends
                 "DCIM/C.MOV": self.clip("2026-11-28T10:40:00Z")}   # 24 min after B ends
        out = card.plan(files, {}, self.cfg, CARD)
        self.assertEqual(out["A.MOV"][0], out["DCIM/B.MOV"][0])
        self.assertEqual(out["DCIM/C.MOV"][0], "clips-20261128-104000")

    def test_undated_clips_and_name_clashes(self):
        files = {"DCIM/100/IMG_1.MOV": {"kind": "video", "size": 1, "probe": None},
                 "DCIM/101/IMG_1.MOV": {"kind": "video", "size": 1, "probe": None},
                 "x/day/a.mov": self.clip("2026-11-28T10:00:00Z"),
                 "y/day/a.mov": self.clip("2026-11-28T10:00:00Z")}
        out = card.plan(files, {}, self.cfg, CARD)
        self.assertEqual(out["DCIM/100/IMG_1.MOV"], (CARD, "DCIM/100/IMG_1.MOV"))
        self.assertEqual(out["DCIM/101/IMG_1.MOV"], (CARD, "DCIM/101/IMG_1.MOV"))
        self.assertEqual({out["x/day/a.mov"][0], out["y/day/a.mov"][0]}, {"day", "day-2"})


if __name__ == "__main__":
    unittest.main()
