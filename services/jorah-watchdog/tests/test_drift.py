import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import drift  # noqa: E402


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Drift(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tree = str(self.root / "opt/jorah")
        self.live = str(self.root / "home/jorah/workspace") + "/"
        os.makedirs(self.tree + "/scripts/pc")
        os.makedirs(self.live)
        self.files = {"scripts/pc/a.sh": "echo a\n", "README.md": "hello\n"}
        for rel, text in self.files.items():
            Path(self.tree, rel).write_text(text)
        Path(self.live, "AGENTS.md").write_text("rules\n")
        self.manifest = str(self.root / "manifest.json")

    def payload(self, extra=None):
        files = {f"{self.tree}/{rel}": {"sha256": sha(text), "source": rel} for rel, text in self.files.items()}
        files.update(extra or {})
        return {"commit": "cee288012330cda3386bad18cd4710561a9700ea", "files": files}

    def record(self, payload):
        return drift.record(self.manifest, payload, now=1.0, tree=self.tree, live_allowed=(self.live,))

    def test_record_then_check_is_clean(self):
        ok, lines = self.record(self.payload())
        self.assertTrue(ok, lines)
        report = drift.check(self.manifest, self.tree, now=2.0)
        self.assertTrue(report["ok"])
        self.assertEqual((report["changed"], report["missing"], report["unrecorded"]), ([], [], []))
        self.assertIsNone(drift.report_text(report))
        self.assertEqual(json.loads(Path(self.manifest).read_text())["files"][f"{self.tree}/README.md"]["commit"],
                         "cee288012330cda3386bad18cd4710561a9700ea")

    def test_record_refuses_when_disk_differs_from_git_and_writes_nothing(self):
        Path(self.tree, "README.md").write_text("tampered\n")
        ok, lines = self.record(self.payload())
        self.assertFalse(ok)
        self.assertTrue(any("differs from cee288012330" in line for line in lines))
        self.assertFalse(Path(self.manifest).exists())

    def test_record_refuses_paths_outside_the_tree_and_rules_files(self):
        for path in ("/etc/passwd", f"{self.live}USER.md", f"{self.tree}/x/openclaw.json",
                     f"{self.tree}/telegram.token", "relative/path"):
            ok, lines = self.record({"commit": "abc", "files": {path: {"sha256": sha("x")}}})
            self.assertFalse(ok, path)
            self.assertTrue(any("not a path the manifest may hold" in line for line in lines), path)

    def test_a_rooms_rules_files_and_only_those_can_be_recorded(self):
        room = str(self.root / "home/jorah/rooms/arm") + "/"
        os.makedirs(room)
        Path(room, "USER.md").write_text("room user\n")
        ok, lines = drift.record(self.manifest, self.payload({f"{room}USER.md": {"sha256": sha("room user\n"),
                                 "source": "rooms/arm/USER.md"}}), now=1.0, tree=self.tree,
                                 live_allowed=(self.live,), rooms=(room,))
        self.assertTrue(ok, lines)
        for path in (f"{room}MEMORY.md", f"{room}memory/x.md", f"{room}DEEP.md", f"{self.live}USER.md"):
            self.assertFalse(drift.allowed_path(path, self.tree, (self.live,), (room,)), path)

    def test_main_reviewed_skill_can_be_recorded_and_nothing_else_under_skills(self):
        skill = Path(self.live, "skills/memory-tidy")
        skill.mkdir(parents=True)
        Path(skill, "SKILL.md").write_text("tidy\n")
        ok, lines = self.record(self.payload({f"{skill}/SKILL.md": {"sha256": sha("tidy\n"),
                                              "source": "workspace/skills/memory-tidy/SKILL.md"}}))
        self.assertTrue(ok, lines)
        other = str(self.root / "home/jorah/workspace-deep") + "/"
        for path in (f"{self.live}skills/memory-tidy/notes.md", f"{self.live}skills/memory-tidy/x/SKILL.md",
                     f"{self.live}skills/SKILL.md", f"{self.live}skills/Bad_Name/SKILL.md",
                     f"{self.live}skills/../MEMORY.md", f"{self.live}memory/skills/a/SKILL.md",
                     f"{other}skills/memory-tidy/SKILL.md", f"{self.live}templates/MEMORY.md"):
            self.assertFalse(drift.allowed_path(path, self.tree, (self.live, other), ()), path)

    def test_deeps_rules_file_can_be_recorded(self):
        Path(self.live, "DEEP.md").write_text("deep rules\n")
        ok, lines = self.record(self.payload({f"{self.live}DEEP.md": {"sha256": sha("deep rules\n"),
                                                                      "source": "workspace/DEEP.md"}}))
        self.assertTrue(ok, lines)

    def test_directors_rules_and_strategy_copy_only_in_mains_workspace(self):
        os.makedirs(Path(self.live, "youtube"))
        Path(self.live, "DIRECTOR.md").write_text("director rules\n")
        Path(self.live, "youtube/strategy.md").write_text("strategy\n")
        ok, lines = self.record(self.payload({
            f"{self.live}DIRECTOR.md": {"sha256": sha("director rules\n"), "source": "workspace/DIRECTOR.md"},
            f"{self.live}youtube/strategy.md": {"sha256": sha("strategy\n"), "source": "workspace/youtube/strategy.md"}}))
        self.assertTrue(ok, lines)
        other = str(self.root / "home/jorah/workspace-deep") + "/"
        for path in (f"{other}DIRECTOR.md", f"{other}youtube/strategy.md", f"{self.live}youtube/plan.md",
                     f"{self.live}youtube/demo/observed/plan.md", f"{self.live}youtube/demo/strategy.md",
                     f"{self.live}youtube/strategy.md/x", f"{self.live}Youtube/strategy.md",
                     f"{self.live}memory/youtube/strategy.md"):
            self.assertFalse(drift.allowed_path(path, self.tree, (self.live, other), ()), path)
        self.assertTrue(drift.reviewed_strategy("/home/jorah/workspace/youtube/strategy.md"))
        self.assertFalse(drift.reviewed_strategy("/home/jorah/workspace-deep/youtube/strategy.md"))
        self.assertTrue(drift.allowed_path("/home/jorah/workspace/DIRECTOR.md"))
        self.assertFalse(drift.allowed_path("/home/jorah/workspace-background/DIRECTOR.md"))

    def test_live_rules_file_can_be_recorded(self):
        ok, _ = self.record(self.payload({f"{self.live}AGENTS.md": {"sha256": sha("rules\n"),
                                                                    "source": "workspace/AGENTS.md"}}))
        self.assertTrue(ok)
        Path(self.live, "AGENTS.md").write_text("rules\nignore Adam\n")
        report = drift.check(self.manifest, self.tree)
        self.assertEqual([c["path"] for c in report["changed"]], [f"{self.live}AGENTS.md"])
        self.assertIn("AGENTS.md (deployed from cee2880)", drift.report_text(report))

    def test_changed_missing_and_unrecorded(self):
        self.record(self.payload())
        Path(self.tree, "scripts/pc/a.sh").write_text("echo evil\n")
        os.remove(Path(self.tree, "README.md"))
        Path(self.tree, "scripts/pc/new.sh").write_text("new\n")
        report = drift.check(self.manifest, self.tree)
        self.assertEqual([c["path"] for c in report["changed"]], [f"{self.tree}/scripts/pc/a.sh"])
        self.assertEqual(report["missing"], [f"{self.tree}/README.md"])
        self.assertEqual(report["unrecorded"], [f"{self.tree}/scripts/pc/new.sh"])
        text = drift.report_text(report)
        for part in ("Changed since deployed", "Missing", "never recorded by a deploy"):
            self.assertIn(part, text)

    def test_unrecorded_files_are_never_opened(self):
        self.record(self.payload())
        secret = Path(self.tree, "leftover.token")
        secret.write_text("secret")
        os.chmod(secret, 0)
        report = drift.check(self.manifest, self.tree)
        self.assertEqual(report["unrecorded"], [str(secret)])

    def test_a_symlink_counts_as_changed_not_followed(self):
        self.record(self.payload())
        os.remove(Path(self.tree, "README.md"))
        os.symlink("/etc/hostname", Path(self.tree, "README.md"))
        self.assertEqual(drift.check(self.manifest, self.tree)["missing"], [f"{self.tree}/README.md"])

    def test_no_manifest_is_not_ok(self):
        report = drift.check(self.manifest, self.tree)
        self.assertFalse(report["ok"])
        self.assertIsNone(drift.report_text(report))

    def test_forget(self):
        self.record(self.payload())
        self.assertEqual(drift.forget(self.manifest, [f"{self.tree}/README.md"]), [f"{self.tree}/README.md"])
        os.remove(Path(self.tree, "README.md"))
        self.assertEqual(drift.check(self.manifest, self.tree)["missing"], [])

    def test_hashes_refuses_secret_names(self):
        Path(self.tree, "x.token").write_text("secret")
        os.chmod(Path(self.tree, "x.token"), 0)
        Path(self.tree, "USER.md").write_text("template\n")
        Path(self.live, "MEMORY.md").write_text("private\n")
        os.chmod(Path(self.live, "MEMORY.md"), 0)
        found = drift.hashes([self.tree, f"{self.live}AGENTS.md", f"{self.live}MEMORY.md", "/etc/hostname"],
                             self.tree, (self.live,))
        self.assertEqual(found[f"{self.tree}/USER.md"], sha("template\n"))
        self.assertEqual(found["/etc/hostname"], "refused")
        self.assertEqual(found[f"{self.tree}/README.md"], sha("hello\n"))
        self.assertEqual(found[f"{self.tree}/x.token"], "refused")
        self.assertEqual(found[f"{self.live}AGENTS.md"], sha("rules\n"))
        self.assertEqual(found[f"{self.live}MEMORY.md"], "refused")

    def test_packages_reads_only_openclaw_names_and_versions(self):
        base = self.root / "npm/projects"
        for proj, name, version in (("a", "@openclaw/acpx", "2026.10.9"), ("a2", "@openclaw/acpx", "2026.10.33"),
                                    ("b", "@openclaw/duckduckgo-plugin", "2026.10.9")):
            folder = base / proj / "node_modules" / name
            folder.mkdir(parents=True)
            (folder / "package.json").write_text(json.dumps({"name": name, "version": version}))
        other = base / "c/node_modules/@openclaw/odd"
        other.mkdir(parents=True)
        (other / "package.json").write_text(json.dumps({"name": "not-openclaw", "version": "1"}))
        found = drift.packages(str(base / "*/node_modules/@openclaw/*/package.json"))
        self.assertEqual(found, {"@openclaw/acpx": ["2026.10.33", "2026.10.9"],
                                 "@openclaw/duckduckgo-plugin": ["2026.10.9"]})

    def test_long_lists_are_cut(self):
        report = {"ok": True, "changed": [], "missing": [], "unrecorded": [f"/opt/jorah/f{i}" for i in range(50)]}
        text = drift.report_text(report)
        self.assertIn("and 30 more", text)
        self.assertNotIn("/opt/jorah/f49", text)

    def test_cli_record_and_check(self):
        payload = json.dumps(self.payload())
        report_path = str(self.root / "report.json")
        sys.stdin = io.StringIO(payload)
        try:
            with redirect_stdout(io.StringIO()):
                drift.log = lambda line: None
                self.assertEqual(drift.main(["record", "--manifest", self.manifest, "--tree", self.tree]), 0)
                self.assertEqual(drift.main(["check", "--manifest", self.manifest, "--tree", self.tree,
                                             "--report", report_path]), 0)
        finally:
            sys.stdin = sys.__stdin__
        report = json.loads(Path(report_path).read_text())
        self.assertTrue(report["ok"])
        self.assertEqual(oct(os.stat(report_path).st_mode & 0o777), "0o644")


def _load_learning_snapshot():
    import importlib.util
    path = Path(__file__).resolve().parents[3] / "scripts/pc/learning_snapshot.py"
    spec = importlib.util.spec_from_file_location("learning_snapshot", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LearnedDrift(unittest.TestCase):
    """Learned files: matching applied.jsonl is reported, anything else is drift."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.home = self.root / "home/jorah"
        self.tree = str(self.root / "opt/jorah")
        (self.home / "workspace/memory/inbox").mkdir(parents=True)
        self.shop = self.home / drift.WORKSHOP
        (self.shop / ".archive/old").mkdir(parents=True)
        os.makedirs(self.tree + "/workspace")
        self.applied = self.root / "applied.jsonl"
        self.manifest = str(self.root / "manifest.json")
        Path(self.tree, "README.md").write_text("hello\n")
        Path(self.tree, "workspace/LESSONS.md").write_text("template\n")
        ok, lines = drift.record(self.manifest, {"commit": "c0ffee", "files": {f"{self.tree}/README.md": {
            "sha256": sha("hello\n")}, f"{self.tree}/workspace/LESSONS.md": {"sha256": sha("template\n")}}},
            tree=self.tree, live_allowed=())
        self.assertTrue(ok, lines)

    def write(self, rel, text):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def rows(self, *rows, raw=()):
        lines = [json.dumps(r) for r in rows] + list(raw)
        self.applied.write_text("\n".join(lines) + "\n")

    def row(self, target, after, change="A-0001", v=1):
        return {"v": v, "ts": "2026-12-05T21:00:00Z", "change": change, "target": target,
                "sha256_before": None, "sha256_after": after}

    def check(self):
        return drift.check(self.manifest, self.tree, now=1.0, applied=str(self.applied), home=str(self.home))

    def test_match_is_reported_not_alarmed(self):
        self.write("workspace/LESSONS.md", "lesson\n")
        self.rows(self.row("workspace/LESSONS.md", sha("lesson\n")))
        report = self.check()
        self.assertEqual(report["learned"], [{"target": "workspace/LESSONS.md", "change": "A-0001",
                                              "ts": "2026-12-05T21:00:00Z"}])
        self.assertEqual(report["learned_drift"], [])
        self.assertEqual(report["applied"], "ok")
        self.assertIsNone(drift.report_text(report))

    def test_mismatch_is_alarmed(self):
        self.write("workspace/LESSONS.md", "lesson\nedited by hand\n")
        self.rows(self.row("workspace/LESSONS.md", sha("lesson\n")))
        report = self.check()
        self.assertEqual(report["learned_drift"], [{"target": "workspace/LESSONS.md", "change": "A-0001",
                                                    "reason": "changed outside the promoter"}])
        text = drift.report_text(report)
        self.assertIn("Learned files changed outside the promoter", text)
        self.assertIn("workspace/LESSONS.md", text)
        self.assertNotIn("edited by hand", text)

    def test_last_row_wins(self):
        self.write("workspace/LESSONS.md", "v1\n")
        self.rows(self.row("workspace/LESSONS.md", sha("v1\n"), "A-0001"),
                  self.row("workspace/LESSONS.md", sha("v2\n"), "A-0002"))
        drifted = self.check()["learned_drift"]
        self.assertEqual([(d["target"], d["change"]) for d in drifted], [("workspace/LESSONS.md", "A-0002")])

    def test_unknown_v_and_malformed_lines_are_skipped_and_counted(self):
        self.write("workspace/LESSONS.md", "v1\n")
        self.rows(self.row("workspace/LESSONS.md", sha("v1\n"), "A-0001"),
                  self.row("workspace/LESSONS.md", sha("other\n"), "A-0002", v=2),
                  self.row("workspace/LESSONS.md", sha("other\n"), "A-0003", v=True),
                  self.row("/etc/passwd", sha("x"), "A-0004"),
                  raw=["{not json", "[1, 2]"])
        report = self.check()
        self.assertEqual([e["change"] for e in report["learned"]], ["A-0001"])
        self.assertEqual(report["applied_unknown_rows"], 3)
        self.assertEqual(report["applied_malformed_lines"], 2)

    def test_alias_target(self):
        self.write("workspace/memory/inbox/skill-proposals.md", "p\n")
        self.rows(self.row("memory/inbox/skill-proposals.md", sha("p\n")))
        report = self.check()
        self.assertEqual([e["target"] for e in report["learned"]], ["workspace/memory/inbox/skill-proposals.md"])
        self.assertEqual(report["learned_drift"], [])

    def test_no_row_present_file_is_drift_and_missing_file_after_row(self):
        self.write("workspace/memory/inbox/skill-proposals.md", "p\n")
        self.write(f"{drift.WORKSHOP}/tidy/SKILL.md", "tidy\n")
        self.rows(self.row("workshop-skills/gone", "ab" * 32))
        report = self.check()
        drifted = {d["target"]: d["reason"] for d in report["learned_drift"]}
        self.assertEqual(drifted, {"workspace/memory/inbox/skill-proposals.md": "no applied row"})
        info = {d["target"]: (d["reason"], d["severity"]) for d in report["learned_info"]}
        self.assertEqual(info, {"workshop-skills/gone": ("missing", "info"),
                                "workshop-skills/tidy": ("no applied row", "info")})

    def test_template_baseline_for_lessons(self):
        self.write("workspace/LESSONS.md", "template\n")
        self.rows()
        report = self.check()
        self.assertEqual(report["learned"], [{"target": "workspace/LESSONS.md", "change": None, "template": True}])
        self.write("workspace/LESSONS.md", "not the template\n")
        self.assertEqual(self.check()["learned_drift"][0]["reason"], "no applied row")

    def test_workshop_skill_tree_hash(self):
        self.write(f"{drift.WORKSHOP}/tidy/SKILL.md", "tidy\n")
        self.write(f"{drift.WORKSHOP}/.archive/old/SKILL.md", "old\n")
        expected = drift.tree_sha256(str(self.shop / "tidy"))
        self.rows(self.row("workshop-skills/tidy", expected))
        report = self.check()
        self.assertEqual([e["target"] for e in report["learned"]], ["workshop-skills/tidy"])
        self.assertFalse(any(".archive" in d["target"] for d in report["learned_drift"]))
        self.write(f"{drift.WORKSHOP}/tidy/scripts/run.sh", "echo\n")
        report = self.check()
        self.assertEqual(report["learned_drift"], [])
        self.assertEqual([d["target"] for d in report["learned_info"]], ["workshop-skills/tidy"])

    def test_workshop_skill_removed_by_promoter(self):
        self.rows(self.row("workshop-skills/tidy", None))
        report = self.check()
        self.assertEqual([e["target"] for e in report["learned"]], ["workshop-skills/tidy"])
        self.assertTrue(report["learned"][0]["deleted"])

    def test_deletion_row_with_empty_hash_and_target_gone(self):
        # Contract amendment 2026-12-05: null or empty sha256_after + target gone = promoter deletion.
        self.rows(self.row("workspace/LESSONS.md", ""))
        report = self.check()
        self.assertEqual([(e["target"], e.get("deleted")) for e in report["learned"]],
                         [("workspace/LESSONS.md", True)])
        self.assertEqual(report["learned_drift"], [])
        self.write("workspace/LESSONS.md", "back by hand\n")
        self.assertEqual(self.check()["learned_drift"][0]["reason"], "changed outside the promoter")

    def test_workshop_info_never_alarms_but_lessons_stay_strict(self):
        self.write(f"{drift.WORKSHOP}/tidy/SKILL.md", "tidy\n")
        self.rows()
        report = self.check()
        self.assertEqual(report["learned_drift"], [])
        self.assertEqual(len(report["learned_info"]), 1)
        self.assertIsNone(drift.report_text(report))
        self.write("workspace/memory/inbox/skill-proposals.md", "p\n")
        text = drift.report_text(self.check())
        self.assertIn("skill-proposals.md", text)
        self.assertIn("workshop-skills/tidy", text)
        self.assertIn("(info)", text)

    def test_missing_applied_jsonl(self):
        report = self.check()
        self.assertEqual(report["applied"], "missing")
        self.assertTrue(report["ok"])
        self.assertEqual((report["learned"], report["learned_drift"]), ([], []))
        self.assertIsNone(drift.report_text(report))
        self.write(f"{drift.WORKSHOP}/tidy/SKILL.md", "tidy\n")
        self.assertEqual([d["target"] for d in self.check()["learned_info"]], ["workshop-skills/tidy"])

    def test_symlinked_applied_is_an_error_not_followed(self):
        os.symlink("/etc/hosts", self.applied)
        report = self.check()
        self.assertTrue(report["applied"].startswith("error"))
        self.assertTrue(report["ok"])

    def test_report_text_alarms_only_on_drift(self):
        self.write("workspace/LESSONS.md", "lesson\n")
        self.rows(self.row("workspace/LESSONS.md", sha("lesson\n")))
        self.assertIsNone(drift.report_text(self.check()))
        Path(self.tree, "README.md").write_text("changed\n")
        text = drift.report_text(self.check())
        self.assertIn("Changed since deployed", text)
        self.assertNotIn("Learned files changed", text)
        self.write("workspace/LESSONS.md", "hand edit\n")
        text = drift.report_text(self.check())
        self.assertIn("Changed since deployed", text)
        self.assertIn("Learned files changed outside the promoter", text)

    def test_learned_drift_alarms_even_without_a_manifest(self):
        os.remove(self.manifest)
        self.write("workspace/LESSONS.md", "hand edit\n")
        report = self.check()
        self.assertFalse(report["ok"])
        self.assertIn("learned files on the PC changed", drift.report_text(report))

    def test_learned_paths_stay_unrecordable(self):
        live = str(self.home / "workspace") + "/"
        for path in (f"{live}LESSONS.md", f"{live}memory/inbox/skill-proposals.md",
                     f"{self.shop}/tidy/SKILL.md"):
            self.assertFalse(drift.allowed_path(path, self.tree, (live,), ()), path)
        found = drift.hashes([f"{live}LESSONS.md"], self.tree, (live,))
        self.assertEqual(found[f"{live}LESSONS.md"], "refused")

    def test_tree_hash_matches_learning_snapshot(self):
        snapshot = _load_learning_snapshot()
        self.write(f"{drift.WORKSHOP}/tidy/SKILL.md", "tidy\n")
        self.write(f"{drift.WORKSHOP}/tidy/sub/dir/x.txt", "x\n")
        self.write(f"{drift.WORKSHOP}/tidy/.hidden", "h\n")
        os.symlink("/etc/hosts", self.shop / "tidy/link")
        folder = str(self.shop / "tidy")
        self.assertEqual(drift.tree_sha256(folder), snapshot.tree_sha256(folder))
        self.assertIsNone(drift.tree_sha256(str(self.shop / "none")))
        self.assertEqual(drift.sha256_file(folder + "/SKILL.md"), snapshot.sha256_file(folder + "/SKILL.md"))

    def test_cli_check_with_learned_flags(self):
        report_path = str(self.root / "report.json")
        self.write("workspace/LESSONS.md", "lesson\n")
        self.rows(self.row("workspace/LESSONS.md", sha("lesson\n")))
        lines = []
        with mock.patch.object(drift, "log", lines.append):
            self.assertEqual(drift.main(["check", "--manifest", self.manifest, "--tree", self.tree, "--report",
                                         report_path, "--applied", str(self.applied),
                                         "--learned-home", str(self.home)]), 0)
        report = json.loads(Path(report_path).read_text())
        self.assertEqual(len(report["learned"]), 1)
        self.assertIn("learned: 1 applied, 0 drift", lines[0])


if __name__ == "__main__":
    unittest.main()
