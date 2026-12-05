"""scripts/setup-learning.sh: --create-review-job is retired (2026-12-05). It refuses in one line,
pointing at the nightly jorah-learning reflector, and never calls openclaw. No other script builds a
cron job from config/learning-review.prompt.md (that prompt is reflect.py's)."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/setup-learning.sh"


class SetupLearning(unittest.TestCase):
    def run_script(self, *args):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d, "calls.log")
            fake = Path(d, "openclaw")
            fake.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\nexit 0\n')
            fake.chmod(0o755)
            env = {**os.environ, "PATH": f"{d}:{os.environ.get('PATH', '')}"}
            p = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=60)
            calls = log.read_text() if log.exists() else ""
        return p, calls

    def test_create_review_job_refuses_and_calls_nothing(self):
        p, calls = self.run_script("--create-review-job")
        self.assertEqual(p.returncode, 2)
        self.assertEqual(len(p.stderr.strip().splitlines()), 1)
        self.assertIn("jorah-learning", p.stderr)
        self.assertIn("nothing was created", p.stderr)
        self.assertEqual(calls, "")

    def test_default_run_creates_no_job(self):
        p, calls = self.run_script()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("cron add", calls)
        self.assertIn("retired", p.stdout)

    def test_no_script_uses_the_review_prompt_as_a_cron_prompt(self):
        for path in list((REPO / "scripts").rglob("*.sh")) + list((REPO / "scripts").rglob("*.py")):
            if "tests" in path.parts:
                continue
            text = path.read_text(errors="replace")
            if "learning-review.prompt.md" in text:
                self.assertNotIn("cron add", text, path)
        self.assertNotIn("cron add", SCRIPT.read_text())


if __name__ == "__main__":
    unittest.main()
