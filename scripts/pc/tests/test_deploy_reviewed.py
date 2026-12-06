import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import deploy_reviewed  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


class GitHashes(unittest.TestCase):
    """The manifest's hashes come from git objects; check them against the files' real bytes."""

    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.cwd = os.getcwd()
        os.chdir(self.repo)
        env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
        os.environ.update(env)
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True)
        for key, value in (("user.email", "t@example.invalid"), ("user.name", "t"), ("commit.gpgsign", "false")):
            subprocess.run(["git", "config", key, value], check=True)
        os.makedirs("workspace")
        Path("workspace/AGENTS.md").write_bytes(b"rules v1\n")
        Path("bin.dat").write_bytes(bytes(range(256)) * 3 + b"\n\n")
        os.symlink("workspace/AGENTS.md", "link.md")
        self.commit("one")
        self.first = self.head()
        Path("workspace/AGENTS.md").write_bytes(b"rules v2\n")
        self.commit("two")

    def tearDown(self):
        os.chdir(self.cwd)

    def commit(self, message):
        subprocess.run(["git", "add", "-A"], check=True)
        subprocess.run(["git", "commit", "-q", "-m", message], check=True)

    def head(self):
        return subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    def test_blob_hashes_match_file_bytes_and_skip_symlinks(self):
        found = deploy_reviewed.blobs("HEAD", ["."])
        self.assertEqual(sorted(found), ["bin.dat", "workspace/AGENTS.md"])
        sums = deploy_reviewed.blob_sha256(found.values())
        self.assertEqual(sums[found["bin.dat"]], sha(Path("bin.dat").read_bytes()))
        self.assertEqual(sums[found["workspace/AGENTS.md"]], sha(b"rules v2\n"))

    def test_entries_map_to_targets(self):
        out = deploy_reviewed.entries("HEAD", {"workspace/AGENTS.md": "/home/jorah/workspace/AGENTS.md"})
        self.assertEqual(out, {"/home/jorah/workspace/AGENTS.md": {"sha256": sha(b"rules v2\n"),
                                                                    "source": "workspace/AGENTS.md"}})
        with self.assertRaises(SystemExit):
            deploy_reviewed.entries("HEAD", {"nope.md": "/opt/jorah/nope.md"})

    def test_history_match_finds_the_older_commit(self):
        def commits_for(path):
            return subprocess.run(["git", "log", "--format=%H", "--", path], check=True, capture_output=True,
                                  text=True).stdout.split()

        def sha_at(commit, path):
            blob = deploy_reviewed.blobs(commit, [path])[path]
            return deploy_reviewed.blob_sha256([blob])[blob]
        self.assertEqual(deploy_reviewed.history_match("workspace/AGENTS.md", sha(b"rules v1\n"), commits_for, sha_at),
                         self.first)
        self.assertIsNone(deploy_reviewed.history_match("workspace/AGENTS.md", sha(b"edited\n"), commits_for, sha_at))

    def test_every_live_target_is_one_drift_may_record(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "services/jorah-watchdog"))
        import drift
        for repo, target in deploy_reviewed.LIVE.items():
            self.assertTrue(drift.allowed_path(target), (repo, target))
        for name in ("memory-tidy", "youtube-video", "hud-brief"):
            self.assertIn(f"workspace/skills/{name}/SKILL.md", deploy_reviewed.LIVE)
        self.assertEqual(deploy_reviewed.LIVE["workspace/DIRECTOR.md"], "/home/jorah/workspace/DIRECTOR.md")
        self.assertEqual(deploy_reviewed.LIVE["workspace/youtube/strategy.md"],
                         "/home/jorah/workspace/youtube/strategy.md")

    def test_quoting(self):
        self.assertEqual(deploy_reviewed._quote("/opt/jorah/a-b_c.py"), "/opt/jorah/a-b_c.py")
        self.assertEqual(deploy_reviewed._quote("a b'c"), "'a b'\\''c'")



class GatewayAdvice(unittest.TestCase):
    def test_plugin_code_and_the_matrix_need_one_restart(self):
        line = deploy_reviewed.gateway_advice(
            ["plugins/jorah-guard/index.js", "plugins/jorah-guard/lib/second.js", "config/permission-matrix.json"])
        self.assertTrue(line.startswith("gateway: restart (once"))
        self.assertIn("plugin jorah-guard", line)
        self.assertIn("jorah-guard (matrix)", line)

    def test_plugin_tests_and_docs_need_nothing(self):
        for paths in (["plugins/jorah-guard/test/second.test.js"], ["plugins/jorah-guard/README.md"],
                      ["scripts/pc/gateway-recycle.sh", "deploy/jorah-backup.service", "docs/runbooks/x.md"],
                      ["services/jorah-watchdog/watchdog.py"]):
            self.assertEqual(deploy_reviewed.gateway_advice(paths), "gateway: none", paths)

    def test_rules_files_need_a_new_session(self):
        line = deploy_reviewed.gateway_advice(["workspace/AGENTS.md"])
        self.assertEqual(line, "gateway: new session (/new) after copying workspace/AGENTS.md into the live workspace")
        both = deploy_reviewed.gateway_advice(["workspace/AGENTS.md", "plugins/jorah-projects/index.js"])
        self.assertIn("restart", both)
        self.assertIn("new session (/new) after copying workspace/AGENTS.md", both)

if __name__ == "__main__":
    unittest.main()
