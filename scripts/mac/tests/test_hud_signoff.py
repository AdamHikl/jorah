"""Tests for scripts/mac/hud_signoff.py and the argument checks of hud-signoff.sh.
Nothing here needs sudo or touches /Library: every shell case stops before the file."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "hud-signoff.sh"
spec = importlib.util.spec_from_file_location("hud_signoff", HERE.parent / "hud_signoff.py")
so = importlib.util.module_from_spec(spec)
sys.modules["hud_signoff"] = so
spec.loader.exec_module(so)

A, B = "a" * 40, "b" * 40
ALLOWLIST = {"contract": "jorah-ios/1", "projects": {}, "hud": {"repo": "AdamHikl/jorah", "signedOff": [A]}}


class Helper(unittest.TestCase):
    def text(self, **hud):
        data = json.loads(json.dumps(ALLOWLIST))
        data["hud"].update(hud)
        return json.dumps(data)

    def test_check_sha(self):
        self.assertEqual(so.check_sha(A), A)
        for bad in (A.upper(), A[:39], A + "0", A + "\n", "HEAD", "", None, "g" * 40):
            with self.assertRaises(ValueError, msg=repr(bad)):
                so.check_sha(bad)

    def test_add_and_remove(self):
        added = json.loads(so.apply(self.text(), "add", B))
        self.assertEqual(added["hud"]["signedOff"], [A, B])
        self.assertEqual(added["projects"], {})  # the rest is kept
        self.assertEqual(json.loads(so.apply(self.text(), "remove", A))["hud"]["signedOff"], [])

    def test_refusals(self):
        for text, action, sha in ((self.text(), "add", A), (self.text(), "remove", B),
                                  (self.text(), "drop", B), (self.text(signedOff=["abc"]), "add", B),
                                  (json.dumps({"projects": {}}), "add", B), (json.dumps([1]), "add", B),
                                  (self.text(), "add", "HEAD")):
            with self.assertRaises(ValueError, msg=(action, sha)):
                so.apply(text, action, sha)

    def test_listed(self):
        self.assertEqual(so.listed(self.text(signedOff=[A, B])), [A, B])
        self.assertEqual(so.listed(json.dumps({"projects": {}, "hud": {"repo": "x"}})), [])

    def test_main_reads_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ios-projects.json"
            path.write_text(self.text())
            out = subprocess.run([sys.executable, "-I", str(HERE.parent / "hud_signoff.py"), "add", B, str(path)],
                                 capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout)["hud"]["signedOff"], [A, B])
            self.assertEqual(json.loads(path.read_text())["hud"]["signedOff"], [A])  # stdout only
            bad = subprocess.run([sys.executable, "-I", str(HERE.parent / "hud_signoff.py"), "add", A, str(path)],
                                 capture_output=True, text=True)
            self.assertEqual(bad.returncode, 1)
            self.assertIn("already signed off", bad.stderr)


class ShellArguments(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run(["/bin/bash", str(SCRIPT), *args], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=30)

    def test_usage_errors(self):
        for args in ((), ("--bogus", A), (A, B), ("--list", A), ("--list", "--dry-run"), ("--remove",)):
            out = self.run_script(*args)
            self.assertEqual(out.returncode, 2, args)
            self.assertIn("hud-signoff.sh", out.stderr)

    def test_bad_sha_stops_before_anything(self):
        for sha in (A.upper(), A[:12], "HEAD", A + "0"):
            out = self.run_script("--dry-run", sha)
            self.assertEqual(out.returncode, 1, sha)
            self.assertIn("not a full commit SHA", out.stderr)

    def test_needs_sudo_unless_dry_run(self):
        out = self.run_script(A)
        self.assertEqual(out.returncode, 1)
        self.assertIn("sudo", out.stderr)


if __name__ == "__main__":
    unittest.main()
