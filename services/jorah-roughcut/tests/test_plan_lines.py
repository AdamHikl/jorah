"""roughcut plan-lines (contract 2.8): which script lines the rendered cut keeps."""
import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from world import make_word

from jorah_roughcut import cli, plan_lines

HERE = Path(__file__).resolve()


def shared_fixtures():
    """tests/fixtures/director/ of the repo this file is in, found by walking up to the justfile."""
    for d in HERE.parents:
        if (d / "justfile").is_file():
            return d / "tests" / "fixtures" / "director"
    return None


FIX = shared_fixtures()
KEEP = (("c1", ("p0001", "p0002", "p0003")), ("c1", ("p0005", "p0006")), ("c2", ("p0007", "p0008")))


@unittest.skipIf(FIX is None, "shared fixtures are not deployed")
class PlanLinesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.proj = Path(tmp.name) / "projects" / "t-demo"
        self.edit = self.proj / "edit"
        (self.edit / "transcripts").mkdir(parents=True)
        shutil.copyfile(FIX / "phrases.json", self.edit / "phrases.json")
        shutil.copyfile(FIX / "requests" / "script.txt", self.edit / "script.txt")
        phrases = json.loads((FIX / "phrases.json").read_text())["phrases"]
        by_id = {p["id"]: p for p in phrases}
        # each phrase's words, padded with "um" to its word_range, spread over its time span
        for clip in ("c1", "c2"):
            words = []
            for p in (p for p in phrases if p["clip"] == clip):
                a, b = p["word_range"]
                texts = p["text"].split()
                texts += ["um"] * (b - a + 1 - len(texts))
                step = (p["end"] - p["start"]) / len(texts)
                words += [make_word(t, p["start"] + i * step, p["start"] + (i + 1) * step) for i, t in enumerate(texts)]
            (self.edit / "transcripts" / f"{clip}.json").write_text(json.dumps({"words": words}))
        segs = [{"source": clip, "phrase_ids": list(ids), "in_frame": round(by_id[ids[0]]["start"] * 30),
                 "out_frame": round(by_id[ids[-1]]["end"] * 30)} for clip, ids in KEEP]
        (self.edit / "edl.json").write_text(json.dumps({"fps": "30/1", "segments": segs}))

    def test_the_kept_lines_of_the_fixture_take(self):
        self.assertEqual(plan_lines.plan_lines(self.proj),
                         {"status": "ok", "total": 8, "kept": 6, "kept_lines": [1, 2, 3, 4, 5, 6]})

    def test_no_script_is_its_own_status(self):
        (self.edit / "script.txt").unlink()
        self.assertEqual(plan_lines.plan_lines(self.proj), {"status": "no_script"})

    def test_bad_inputs_are_errors(self):
        (self.edit / "edl.json").write_text("{not json")
        with self.assertRaisesRegex(plan_lines.PlanLinesError, "edit/edl.json is not JSON"):
            plan_lines.plan_lines(self.proj)
        (self.edit / "edl.json").write_text(json.dumps({"fps": "30/1", "segments": [
            {"source": "../x", "phrase_ids": [], "in_frame": 0, "out_frame": 1}]}))
        with self.assertRaisesRegex(plan_lines.PlanLinesError, "bad clip"):
            plan_lines.plan_lines(self.proj)
        (self.edit / "script.txt").write_bytes(b"\xff\xfe")
        with self.assertRaisesRegex(plan_lines.PlanLinesError, "not UTF-8"):
            plan_lines.plan_lines(self.proj)
        (self.edit / "script.txt").unlink()
        (self.edit / "script.txt").symlink_to(FIX / "requests" / "script.txt")
        with self.assertRaisesRegex(plan_lines.PlanLinesError, "regular file"):
            plan_lines.plan_lines(self.proj)

    def test_cli_prints_the_result(self):
        root = self.proj.parent.parent
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["plan-lines", "--root", str(root), "--slug", "t-demo", "--model", "/m",
                           str(root / "spool" / "t-demo")])
        self.assertIn(rc, (0, None))
        self.assertEqual(json.loads(out.getvalue())["kept_lines"], [1, 2, 3, 4, 5, 6])
        (self.edit / "edl.json").unlink()
        with self.assertRaisesRegex(SystemExit, "^plan-lines: edit/edl.json is missing"):
            with contextlib.redirect_stdout(io.StringIO()):
                cli.main(["plan-lines", "--root", str(root), "--slug", "t-demo", str(root / "spool" / "t-demo")])


if __name__ == "__main__":
    unittest.main()
