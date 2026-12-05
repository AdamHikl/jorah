"""Tests for scripts/pc/learning_snapshot.py (L4): take, list, restore, keep 30, and the refusals."""

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import learning_snapshot as ls  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "learning_snapshot.py"


class Snapshot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "workspace"
        self.shop = self.root / "workshop-skills"
        self.snaps = self.root / "snapshots"
        (self.ws / "memory/inbox").mkdir(parents=True)
        (self.shop / "tidy").mkdir(parents=True)
        (self.ws / "LESSONS.md").write_text("lesson one\n")
        (self.ws / "MEMORY.md").write_text("memory\n")
        (self.ws / "USER.md").write_text("not covered\n")
        (self.ws / "memory/inbox/skill-proposals.md").write_text("proposal\n")
        (self.ws / "memory/other.md").write_text("not covered\n")
        (self.shop / "tidy/SKILL.md").write_text("tidy skill\n")
        self.paths = {"workspace": str(self.ws), "workshop": str(self.shop), "snapshots": str(self.snaps)}
        self.now = 1_800_000_000.0

    def tearDown(self):
        self.tmp.cleanup()

    def take(self, reason="test"):
        self.now += 1
        return ls.take(self.paths, reason, now=self.now)

    def test_take_list_restore_round_trip(self):
        out = self.take("before change")
        self.assertEqual(out["files"], 4)
        self.assertRegex(out["id"], ls.ID_PATTERN)
        manifest = json.loads((self.snaps / out["id"] / "manifest.json").read_text())
        self.assertEqual(sorted(manifest["files"]), ["workshop-skills/tidy/SKILL.md", "workspace/LESSONS.md",
                                                     "workspace/MEMORY.md",
                                                     "workspace/memory/inbox/skill-proposals.md"])
        listed = ls.list_snapshots(self.paths)
        self.assertEqual(listed["snapshots"][0]["id"], out["id"])
        self.assertEqual(listed["snapshots"][0]["reason"], "before change")
        (self.ws / "LESSONS.md").write_text("lesson two\n")
        (self.shop / "tidy/SKILL.md").unlink()
        result = ls.restore(self.paths, out["id"], now=self.now + 5)
        self.assertEqual(sorted(result["restored"]), ["workshop-skills/tidy/SKILL.md", "workspace/LESSONS.md"])
        self.assertEqual(result["unchanged"], 2)
        self.assertEqual((self.ws / "LESSONS.md").read_text(), "lesson one\n")
        self.assertEqual((self.shop / "tidy/SKILL.md").read_text(), "tidy skill\n")
        self.assertEqual((self.ws / "USER.md").read_text(), "not covered\n")

    def test_restore_removes_a_file_created_after_the_snapshot_within_covered_set(self):
        snap = self.take()["id"]
        (self.ws / "memory/inbox/new.md").write_text("new\n")
        (self.shop / "fresh").mkdir()
        (self.shop / "fresh/SKILL.md").write_text("fresh\n")
        (self.ws / "memory/later.md").write_text("outside\n")
        result = ls.restore(self.paths, snap, now=self.now + 5)
        self.assertEqual(result["removed"], ["workshop-skills/fresh/SKILL.md", "workspace/memory/inbox/new.md"])
        self.assertFalse((self.ws / "memory/inbox/new.md").exists())
        self.assertTrue((self.ws / "memory/later.md").exists())

    def test_absent_root_is_recorded_and_restore_removes_it(self):
        (self.ws / "MEMORY.md").unlink()
        snap = self.take()["id"]
        manifest = json.loads((self.snaps / snap / "manifest.json").read_text())
        self.assertIn("workspace/MEMORY.md", manifest["absent"])
        (self.ws / "MEMORY.md").write_text("later\n")
        ls.restore(self.paths, snap, now=self.now + 5)
        self.assertFalse((self.ws / "MEMORY.md").exists())

    def test_dry_run_writes_nothing(self):
        snap = self.take()["id"]
        (self.ws / "LESSONS.md").write_text("changed\n")
        (self.ws / "memory/inbox/new.md").write_text("new\n")
        before = sorted(os.listdir(self.snaps))
        result = ls.restore(self.paths, snap, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["restored"], ["workspace/LESSONS.md"])
        self.assertEqual(result["removed"], ["workspace/memory/inbox/new.md"])
        self.assertEqual((self.ws / "LESSONS.md").read_text(), "changed\n")
        self.assertTrue((self.ws / "memory/inbox/new.md").exists())
        self.assertEqual(sorted(os.listdir(self.snaps)), before)

    def test_pre_restore_snapshot_is_taken(self):
        snap = self.take()["id"]
        (self.ws / "LESSONS.md").write_text("changed\n")
        result = ls.restore(self.paths, snap, now=self.now + 5)
        pre = result["pre_restore"]
        manifest = json.loads((self.snaps / pre / "manifest.json").read_text())
        self.assertEqual(manifest["reason"], f"pre-restore {snap}")
        self.assertEqual((self.snaps / pre / "files/workspace/LESSONS.md").read_text(), "changed\n")

    def test_keeps_30(self):
        ids = [self.take()["id"] for _ in range(33)]
        self.assertEqual(ls.snapshot_ids(str(self.snaps)), ids[3:])
        (self.snaps / "notes").mkdir()
        self.take()
        self.assertTrue((self.snaps / "notes").exists())
        self.assertEqual(len(ls.snapshot_ids(str(self.snaps))), 30)

    def test_same_second_gets_a_suffix(self):
        first = ls.take(self.paths, "a", now=self.now)["id"]
        second = ls.take(self.paths, "b", now=self.now)["id"]
        self.assertEqual(second, first + "-2")
        self.assertEqual(ls.list_snapshots(self.paths)["snapshots"][0]["id"], second)

    def test_modes_700_and_600(self):
        self.addCleanup(os.umask, os.umask(0o022))
        snap = self.take()["id"]
        folder = self.snaps / snap
        for path in [self.snaps, folder, folder / "files", folder / "files/workspace/memory/inbox"]:
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o700, path)
        for path in [folder / "manifest.json", folder / "files/workspace/LESSONS.md"]:
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600, path)

    def test_reason_is_capped_and_cleaned(self):
        snap = self.take("a\x00b\nc\x1b" + "x" * 300)["id"]
        reason = json.loads((self.snaps / snap / "manifest.json").read_text())["reason"]
        self.assertTrue(reason.startswith("abc"))
        self.assertEqual(len(reason), 200)

    def tamper(self, snap, logical, store=True):
        manifest_path = self.snaps / snap / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["files"][logical] = {"sha256": hashlib.sha256(b"evil\n").hexdigest(), "size": 5, "mode": 0o644}
        manifest_path.write_text(json.dumps(manifest))
        if store and not logical.startswith("/"):
            dest = self.snaps / snap / "files" / logical
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text("evil\n")

    def assert_nothing_written(self, snap):
        (self.ws / "LESSONS.md").write_text("changed\n")
        before = sorted(os.listdir(self.snaps))
        with self.assertRaises(ls.SnapshotError):
            ls.restore(self.paths, snap, now=self.now + 5)
        self.assertEqual((self.ws / "LESSONS.md").read_text(), "changed\n")
        self.assertEqual(sorted(os.listdir(self.snaps)), before)

    def test_tampered_manifest_paths_are_refused(self):
        for bad in ("../../etc/x", "workspace/../../x", "/etc/x", "workspace/USER.md",
                    "workspace/memory/other.md", "elsewhere/x", "workshop-skills", "workspace/memory/inbox",
                    "workspace/./LESSONS.md", "workshop-skills//x"):
            snap = self.take()["id"]
            self.tamper(snap, bad, store=False)
            self.assert_nothing_written(snap)
        self.assertFalse((self.root / "x").exists())
        self.assertEqual((self.ws / "USER.md").read_text(), "not covered\n")

    def test_hash_mismatch_is_refused(self):
        snap = self.take()["id"]
        (self.snaps / snap / "files/workspace/MEMORY.md").write_text("swapped\n")
        self.assert_nothing_written(snap)

    def test_symlinks_skipped_on_take_and_refused_on_restore(self):
        outside = self.root / "secret.txt"
        outside.write_text("secret\n")
        os.symlink(outside, self.ws / "memory/inbox/link.md")
        os.symlink(self.root, self.shop / "loop")
        snap = self.take()["id"]
        manifest = json.loads((self.snaps / snap / "manifest.json").read_text())
        self.assertFalse(any("link" in p or "loop" in p for p in manifest["files"]))
        (self.ws / "LESSONS.md").unlink()
        os.symlink(outside, self.ws / "LESSONS.md")
        with self.assertRaises(ls.SnapshotError):
            ls.restore(self.paths, snap, now=self.now + 5)
        self.assertEqual(outside.read_text(), "secret\n")

    def test_symlinked_folder_on_the_way_is_refused(self):
        snap = self.take()["id"]
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        os.rename(self.ws / "memory/inbox", elsewhere / "inbox")
        os.symlink(elsewhere / "inbox", self.ws / "memory/inbox")
        with self.assertRaises(ls.SnapshotError):
            ls.restore(self.paths, snap, now=self.now + 5)

    def test_invalid_ids_are_refused(self):
        for bad in ("../x", "S-1", "S-20261205T213000Z/../x", ""):
            with self.assertRaises(ls.SnapshotError):
                ls.restore(self.paths, bad)
        with self.assertRaises(ls.SnapshotError):
            ls.restore(self.paths, "S-20261205T213000Z")

    def test_failure_mid_restore_rolls_back(self):
        snap = self.take()["id"]
        (self.ws / "LESSONS.md").write_text("changed lesson\n")
        (self.ws / "MEMORY.md").write_text("changed memory\n")
        (self.shop / "tidy/SKILL.md").unlink()
        real = ls._write_atomic
        calls = []

        def flaky(path, data, mode=0o600):
            calls.append(path)
            if len([c for c in calls if str(self.snaps) not in c]) == 2:
                raise OSError("disk full")
            return real(path, data, mode)

        with mock.patch.object(ls, "_write_atomic", flaky):
            with self.assertRaises(ls.SnapshotError) as caught:
                ls.restore(self.paths, snap, now=self.now + 5)
        self.assertIn("rolled back", str(caught.exception))
        self.assertEqual((self.ws / "LESSONS.md").read_text(), "changed lesson\n")
        self.assertEqual((self.ws / "MEMORY.md").read_text(), "changed memory\n")
        self.assertFalse((self.shop / "tidy/SKILL.md").exists())

    def test_tree_sha256(self):
        first = ls.tree_sha256(str(self.shop))
        expected = hashlib.sha256(("tidy/SKILL.md\0" + hashlib.sha256(b"tidy skill\n").hexdigest()
                                   + "\n").encode()).hexdigest()
        self.assertEqual(first, expected)
        os.symlink(self.root, self.shop / "tidy/link")
        self.assertEqual(ls.tree_sha256(str(self.shop)), first)
        (self.shop / "tidy/notes.md").write_text("n\n")
        self.assertNotEqual(ls.tree_sha256(str(self.shop)), first)
        self.assertIsNone(ls.tree_sha256(str(self.root / "missing")))

    def cli(self, *args):
        env = dict(os.environ, JORAH_WORKSPACE=str(self.ws), JORAH_WORKSHOP_SKILLS=str(self.shop),
                   JORAH_SNAPSHOTS=str(self.snaps))
        proc = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], env=env, capture_output=True,
                              text=True, timeout=30)
        return proc.returncode, json.loads(proc.stdout) if proc.stdout.strip() else None

    def test_cli(self):
        code, out = self.cli("take", "--reason", "cli", "--json")
        self.assertEqual(code, 0)
        self.assertEqual((out["v"], out["files"]), (1, 4))
        code, listed = self.cli("list", "--json")
        self.assertEqual((code, listed["snapshots"][0]["id"]), (0, out["id"]))
        (self.ws / "LESSONS.md").write_text("changed\n")
        code, dry = self.cli("restore", out["id"], "--dry-run", "--json")
        self.assertEqual((code, dry["dry_run"], dry["restored"]), (0, True, ["workspace/LESSONS.md"]))
        code, done = self.cli("restore", out["id"], "--json")
        self.assertEqual((code, done["restored"]), (0, ["workspace/LESSONS.md"]))
        self.assertEqual((self.ws / "LESSONS.md").read_text(), "lesson one\n")
        code, err = self.cli("restore", "../x", "--json")
        self.assertNotEqual(code, 0)
        self.assertEqual((err["v"], err["ok"]), (1, False))
        code, err = self.cli("restore", "S-20000101T000000Z", "--json")
        self.assertNotEqual(code, 0)
        self.assertIn("no snapshot", err["error"])


if __name__ == "__main__":
    unittest.main()
