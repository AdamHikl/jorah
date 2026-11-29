"""CLI exit codes."""
import contextlib
import io
import json
import os
import tempfile
import unittest

from world import ROOT, small_spec

from jorah_graphics import cli


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def write(self, s):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "s.json")
        with open(p, "w") as f:
            json.dump(s, f)
        return p

    def test_validate(self):
        self.assertEqual(run("validate", str(ROOT / "scenes" / "compare-10s.json"))[0], 0)
        rc, _, err = run("validate", self.write(small_spec(width=7)))
        self.assertEqual(rc, 1)
        self.assertIn("invalid spec", err)

    def test_missing_file(self):
        self.assertEqual(run("validate", "/nonexistent/x.json")[0], 2)

    def test_hashes_and_stills(self):
        p = self.write(small_spec())
        rc, out, _ = run("hashes", p)
        self.assertEqual(rc, 0)
        self.assertEqual(len(out.split()), 30)
        d = tempfile.mkdtemp()
        rc, out, _ = run("stills", p, "-o", d, "--at", "0.5", "2.5")
        self.assertEqual(rc, 0)
        self.assertEqual(len(os.listdir(d)), 2)

    def test_html_twin_has_no_remote_urls(self):
        html = (ROOT / "hyperframes" / "compare-10s" / "index.html").read_text()
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertIn('src="assets/gsap.min.js"', html)


if __name__ == "__main__":
    unittest.main()
