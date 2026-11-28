"""Tests for jorah_roughcut.cli."""
import contextlib
import io
import json
import unittest
from unittest import mock

from world import FakeRunner, SpoolWorld, make_word

from jorah_roughcut import cli


class CliTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        self.tdir = self.w.write_take(
            take_id="take-cli",
            clips=[{"rel": "C001.mov", "wav": "mic.wav", "duration_s": 10.0, "fps": 30.0, "color": "rec709", "offset_s": 0.0}],
        )
        self.tr_json = self.w.root / "fake_tr.json"
        self.tr_json.write_text(
            json.dumps({"language": "en", "words": [make_word("Hello", 1.0, 1.5), make_word("world.", 1.6, 2.2)]}),
            encoding="utf-8",
        )

    def test_prepare_compile_status_with_fake_transcriber(self):
        runner = FakeRunner(duration_s=1.4, fps="30/1")
        out = io.StringIO()
        with mock.patch("jorah_roughcut.drive.default_run", runner), contextlib.redirect_stdout(out):
            rc = cli.main(
                ["--root", str(self.w.root), "prepare", str(self.tdir), "--transcriber", f"fake:{self.tr_json}"]
            )
        self.assertEqual(rc, 0)
        res = json.loads(out.getvalue())
        self.assertEqual(res["status"], "needs_selection")

        proj = self.w.projects / "take-cli"
        (proj / "edit" / "selection.json").write_text(
            json.dumps(
                {
                    "schema": "jorah-video/selection@1",
                    "target_seconds": 1.4,
                    "segments": [{"phrase_ids": ["p0001"], "beat": "hook", "reason": "ok"}],
                }
            ),
            encoding="utf-8",
        )
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            rc2 = cli.main(["compile", str(self.tdir), "--root", str(self.w.root)])
        self.assertEqual(rc2, 0)
        self.assertTrue((proj / "edit" / "edl.json").is_file())

        out3 = io.StringIO()
        with contextlib.redirect_stdout(out3):
            rc3 = cli.main(["status", "--project", str(proj), "--json"])
        self.assertEqual(rc3, 0)
        st = json.loads(out3.getvalue())
        self.assertEqual(st["take"], "take-cli")


if __name__ == "__main__":
    unittest.main()
