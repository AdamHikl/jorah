"""The contract between the leak gate (#29) and the upload pack (#31): the record that
`jorah-leakgate render --out gates.json` writes is the one `jorah_youtube.pack` reads. Both sides
run here on the same file, so a change to either shape fails this test (issue #26)."""
import shutil
import sys
import unittest
from pathlib import Path

from test_gate import CLEAN_SCREEN, GateCase
from jorah_leakgate import gate

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "jorah-youtube"))
from jorah_youtube import pack  # noqa: E402


class LeakGateToPack(GateCase):
    def render_folder(self, rec):
        """What the media worker publishes: the final file as master.mp4 next to gates.json."""
        folder = self.tmp.dir / "renders" / "ep01"
        folder.mkdir(parents=True)
        shutil.copy(self.video, folder / "master.mp4")
        gate.write(rec, folder / "gates.json")
        return folder

    def test_a_pass_from_the_gate_clears_the_pack(self):
        rec = self.run_gate(self.frames([CLEAN_SCREEN]))
        self.assertEqual(rec["status"], "pass")
        folder = self.render_folder(rec)
        self.assertEqual(gate.cleared(folder / "gates.json", folder / "master.mp4"), (True, ""))
        pack.leak_gate(folder, pack.sha256_of(folder / "master.mp4"))   # no PackRefused

    def test_fail_and_unknown_stop_the_pack(self):
        for frames, want in ((self.frames([f"key {self.p.values()[0]}"]), "fail"),
                             (self.frames([CLEAN_SCREEN]), "unknown")):
            with self.subTest(want=want):
                rec = self.run_gate(frames, transcript=None if want == "unknown" else "srt")
                self.assertEqual(rec["status"], want)
                folder = self.render_folder(rec)
                self.assertFalse(gate.cleared(folder / "gates.json", folder / "master.mp4")[0])
                with self.assertRaises(pack.PackRefused):
                    pack.leak_gate(folder, pack.sha256_of(folder / "master.mp4"))
                shutil.rmtree(folder)

    def test_a_pass_for_another_file_stops_both(self):
        folder = self.render_folder(self.run_gate(self.frames([CLEAN_SCREEN])))
        (folder / "master.mp4").write_bytes(b"a different render")
        self.assertFalse(gate.cleared(folder / "gates.json", folder / "master.mp4")[0])
        with self.assertRaises(pack.PackRefused):
            pack.leak_gate(folder, pack.sha256_of(folder / "master.mp4"))


if __name__ == "__main__":
    unittest.main()
