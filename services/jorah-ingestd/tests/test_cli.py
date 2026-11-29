"""The CLI's config fallback: jorah can't read the live config (root:jorah-media 0640)."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import world  # noqa: F401  (puts the package on the path)
from jorah_ingestd import cli, config as config_mod


class UnreadableConfigTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "state").mkdir()
        (self.root / "state" / "status.json").write_text(json.dumps(
            {"schema": "jorah-media/status@1", "updated_at": "2026-11-29T17:34:36Z",
             "free_bytes": 10**9, "takes": [], "cards": [], "incoming": {}}))
        real = config_mod.load

        def load(path=None, overrides=None):
            if path is not None:
                raise PermissionError(13, "Permission denied", path)
            return real(None, {"root": str(self.root)})
        patcher = mock.patch.object(cli.config_mod, "load", side_effect=load)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--config", "/etc/jorah-media/ingest.json", *argv])
        return code, out.getvalue(), err.getvalue()

    def test_status_falls_back_to_default_paths_and_says_so(self):
        code, out, err = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("updated 2026-11-29T17:34:36Z", out)
        self.assertIn("not readable as this user", err)

    def test_status_json_still_works(self):
        code, out, _ = self.run_cli("status", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["schema"], "jorah-media/status@1")

    def test_other_commands_still_stop(self):
        code, out, err = self.run_cli("check")
        self.assertEqual(code, 2)
        self.assertIn("Permission denied", err)


if __name__ == "__main__":
    unittest.main()
