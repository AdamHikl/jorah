"""Tests for jorah_roughcut.drive: kill/resume, overrides rerun, needs_selection, PID lock."""
import json
import os
import unittest

from world import FakeRunner, FakeTranscriber, SpoolWorld, make_word

from jorah_roughcut import drive


class DriveTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        self.tdir = self.w.write_take(
            take_id="take-drv",
            clips=[
                {
                    "rel": "C001.mov",
                    "wav": "mic.wav",
                    "duration_s": 20.0,
                    "wav_duration_s": 25.0,
                    "fps": 30.0,
                    "color": "apple_log",
                    "offset_s": 0.0,
                }
            ],
        )
        self.proj = self.w.projects / "take-drv"
        self.words = [
            make_word("Hook", 1.0, 1.5),
            make_word("line.", 1.6, 2.2),
            make_word("Body", 4.0, 4.5),
            make_word("line.", 4.6, 5.2),
            make_word("Extra", 8.0, 8.5),
            make_word("line.", 8.6, 9.2),
        ]
        self.cfg = {
            "lut_path": str(self.w.lut_path),
            "lut_sha256": self.w.lut_sha256,
            "encoder": "h264_nvenc",
        }

    def test_missing_selection_stops_at_needs_selection(self):
        tr = FakeTranscriber(self.words)
        runner = FakeRunner(duration_s=3.0, fps="30/1")
        deps = drive.Deps(run=runner, transcriber=tr, cfg=self.cfg)
        res = drive.drive(self.proj, self.tdir, deps)
        self.assertEqual(res["status"], "needs_selection")
        self.assertTrue((self.proj / "edit" / "takes_packed.md").is_file())
        self.assertFalse((self.proj / ".lock").exists())

    def test_retranscribe_measures_content_gates(self):
        tr = FakeTranscriber(self.words)
        runner = FakeRunner(duration_s=3.0, fps="30/1")
        drive.drive(self.proj, self.tdir, drive.Deps(run=runner, transcriber=tr, cfg=self.cfg))
        sel = {
            "schema": "jorah-video/selection@1",
            "target_seconds": 3.0,
            "segments": [{"phrase_ids": ["p0001"]}, {"phrase_ids": ["p0002"]}],
        }
        (self.proj / "edit" / "selection.json").write_text(json.dumps(sel), encoding="utf-8")
        deps = drive.Deps(run=FakeRunner(duration_s=3.0, fps="30/1"), transcriber=tr, cfg=self.cfg, retranscribe=True)
        res = drive.drive(self.proj, self.tdir, deps)
        self.assertEqual(res["status"], "done")
        self.assertEqual(tr.calls[-1][0].name, "final.16k.wav")
        self.assertTrue((self.proj / "evidence" / "retranscript.json").is_file())
        report = json.loads((self.proj / "evidence" / "gates.json").read_text(encoding="utf-8"))
        status = {g["name"]: g["status"] for g in report["gates"]}
        self.assertNotEqual(status["content_match"], "unknown")
        self.assertNotEqual(status["av_sync"], "unknown")

    def test_kill_mid_render_and_resume_skips_transcriber_and_seg1(self):
        # First run stops at needs_selection
        tr = FakeTranscriber(self.words)
        runner1 = FakeRunner(duration_s=3.0, fps="30/1")
        drive.drive(self.proj, self.tdir, drive.Deps(run=runner1, transcriber=tr, cfg=self.cfg))
        self.assertEqual(len(tr.calls), 1)

        # Model writes selection.json with 2 segments
        sel = {
            "schema": "jorah-video/selection@1",
            "target_seconds": 3.0,
            "segments": [
                {"phrase_ids": ["p0001"], "beat": "hook", "reason": "good"},
                {"phrase_ids": ["p0002"], "beat": "body", "reason": "good"},
            ],
        }
        (self.proj / "edit" / "selection.json").write_text(json.dumps(sel), encoding="utf-8")

        # Simulated kill on segment 2 of render
        runner_kill = FakeRunner(duration_s=3.0, fps="30/1", fail_on_seg_call=2)
        with self.assertRaises(RuntimeError):
            drive.drive(self.proj, self.tdir, drive.Deps(run=runner_kill, transcriber=tr, cfg=self.cfg))
        # Segment 1 rendered; transcriber was NOT called again
        self.assertEqual(len(tr.calls), 1)
        seg_files = list((self.proj / "render" / "seg").glob("s001.*.mp4"))
        self.assertEqual(len(seg_files), 1)

        # Resume: does NOT call transcriber, does NOT re-render seg 1, and finishes!
        runner_resume = FakeRunner(duration_s=3.0, fps="30/1")
        res = drive.drive(self.proj, self.tdir, drive.Deps(run=runner_resume, transcriber=tr, cfg=self.cfg))
        self.assertEqual(res["status"], "done")
        self.assertEqual(len(tr.calls), 1)
        seg_cmds = [c for c in runner_resume.cmds if "-af" in c and "afade=" in c[c.index("-af") + 1]]
        self.assertEqual(len(seg_cmds), 1)  # only s002 rendered!
        self.assertTrue((self.proj / "render" / "take-drv.otio").is_file())

        # Editing overrides.json reruns compile and later stages only (transcriber still 1 call!)
        (self.proj / "edit" / "overrides.json").write_text(
            json.dumps({"schema": "jorah-video/overrides@1", "cut_phrases": ["p0002"], "keep_phrases": ["p0003"]}),
            encoding="utf-8",
        )
        runner_ov = FakeRunner(duration_s=2.87, fps="30/1")
        res_ov = drive.drive(self.proj, self.tdir, drive.Deps(run=runner_ov, transcriber=tr, cfg=self.cfg))
        self.assertEqual(res_ov["status"], "done")
        self.assertEqual(len(tr.calls), 1)
        edl = json.loads((self.proj / "edit" / "edl.json").read_text(encoding="utf-8"))
        self.assertEqual([s["phrase_ids"] for s in edl["segments"]], [["p0001"], ["p0003"]])

    def test_lock_refuses_active_driver_and_cleans_stale_lock(self):
        self.proj.mkdir(parents=True, exist_ok=True)
        lock = self.proj / ".lock"
        lock.write_text(f"{os.getpid()}\n", encoding="utf-8")
        with self.assertRaises(drive.LockError):
            drive.drive(self.proj, self.tdir, drive.Deps(run=FakeRunner(), transcriber=FakeTranscriber(self.words)))

        # Stale lock (impossible PID) is cleared automatically
        lock.write_text("99999999\n", encoding="utf-8")
        res = drive.drive(self.proj, self.tdir, drive.Deps(run=FakeRunner(), transcriber=FakeTranscriber(self.words)))
        self.assertEqual(res["status"], "needs_selection")


if __name__ == "__main__":
    unittest.main()
