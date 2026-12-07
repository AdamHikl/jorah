"""Coding jobs (coding_job_start): one-shot Claude Code work on jorah/<task>, run by the runner."""

import fcntl
import json
import os
import unittest
from dataclasses import replace
from unittest import mock

from world import World, git, wt  # noqa: I001 - world puts jorah_projects on the path
from jorah_projects import scan


def request(w, task="fix-login", brief="Fix the login form and run the tests.", hours=2, rid="job-1", **extra):
    """What the plugin's coding_job_start writes."""
    folder = w.state_dir / "jobs" / "requests"
    folder.mkdir(parents=True, exist_ok=True)
    body = {"v": 1, "id": rid, "type": "job", "task": task, "brief": brief, "hours": hours, "by": "adam",
            "via": "hud", "at": "2026-11-17T10:00:00+01:00", **extra}
    (folder / f"{rid}.json").write_text(json.dumps(body))
    return rid


def report_path(w, rid="job-1"):
    return str(w.settings.work_root / ".jorah-jobs" / w.name / rid / "report.md")


def job(w, rid="job-1"):
    return json.loads((w.state_dir / "jobs" / f"{rid}.json").read_text())


class JobTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.minutes = []
        inner = self.w.runner

        def runner():
            r = inner()
            claude_run = r._claude_run

            def spy(settings, project, brief, *, minutes, setup=False):
                self.minutes.append(minutes)
                return claude_run(settings, project, brief, minutes=minutes, setup=setup)
            r._claude_run = spy
            return r
        self.w.runner = runner

    def tearDown(self):
        self.w.cleanup()

    def test_a_job_makes_its_branch_runs_claude_commits_leftovers_and_reports(self):
        w = self.w
        w.behave([
            {"op": "write", "path": wt(w, "app/login.js"), "text": "export const ok = true;\n"},
            {"op": "commit", "message": "Fix the login form"},
            {"op": "write", "path": wt(w, "app/notes.txt"), "text": "left over\n"},
            {"op": "write", "path": report_path(w), "text": "# Report\n\nFixed the login. Checks: npm test passed.\n"},
        ])
        request(w, hours=3)
        records = w.tick()
        self.assertEqual(len(records), 1, (records, w.logs))
        record = records[0]
        self.assertEqual(record["status"], "done", record)
        self.assertEqual(record["branch"], "jorah/fix-login")
        self.assertEqual(record["base"], "new from main")
        self.assertEqual([c["message"] for c in record["commits"]], ["Fix the login form", "Runner: changes the job left uncommitted"])
        self.assertIn("Fixed the login", record["report"]["text"])
        self.assertTrue(record["report"]["present"])
        self.assertTrue(record["ran"]["started"])
        self.assertEqual(record["ran"]["turns"], 3)
        self.assertTrue(record["gitleaks"]["ran"] or record["gitleaks"]["error"])
        self.assertNotIn("Fix the login form and run", json.dumps(record))  # no prompt text in the record
        self.assertEqual(self.minutes, [180])

        # Claude Code: the job's brief, the project-run settings, the job's turn cap, no push.
        call = w.calls()[0]
        argv = call["argv"]
        self.assertEqual(argv[argv.index("--max-turns") + 1], "500")
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
        self.assertTrue(argv[argv.index("--settings") + 1].endswith("project-settings-web.json"))
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual(call["env"]["CLAUDE_CONFIG_DIR"], str(w.settings.claude_config_dir))
        self.assertIn("Fix the login form and run the tests.", call["brief"])
        self.assertIn(report_path(w), call["brief"])
        self.assertIn("Commit on jorah/fix-login after every meaningful step", call["brief"])
        self.assertIn("Never push", call["brief"])

        # The folder is back on the branch it was on; the job's branch holds the work.
        self.assertEqual(git(w.work, "symbolic-ref", "--short", "HEAD").stdout.strip(), "main")
        self.assertEqual(git(w.work, "rev-parse", "jorah/fix-login").stdout.strip(), record["endHead"])
        self.assertFalse(git(w.work, "status", "--porcelain").stdout.strip())

        # Record, request and outbox: private, and the outbox names the job.
        saved = job(w)
        self.assertEqual(saved["status"], "done")
        self.assertEqual(oct((w.state_dir / "jobs" / "job-1.json").stat().st_mode & 0o777), "0o600")
        self.assertTrue((w.state_dir / "jobs/requests/taken/job-1.json").exists())
        self.assertFalse((w.state_dir / "jobs/requests/job-1.json").exists())
        out = json.loads((w.state_dir / "outbox" / "job-job-1.json").read_text())
        self.assertEqual(out["job"]["status"], "done")
        self.assertEqual(out["job"]["branch"], "jorah/fix-login")
        self.assertEqual(out["job"]["commits"], 2)
        self.assertEqual(out["job"]["lastCommit"]["sha"], record["endHead"])
        self.assertIn("coding job fix-login: the job left uncommitted changes; the runner committed them", out["problems"])
        # Nothing was pushed: GitHub has no such branch.
        self.assertNotIn("jorah/fix-login", git(w.github, "branch", "--list").stdout)

    def test_an_existing_branch_on_github_is_continued(self):
        w = self.w
        git(w.seed, "checkout", "-q", "-b", "jorah/fix-login")
        (w.seed / "app.txt").write_text("from the first job\n")
        git(w.seed, "add", "-A")
        git(w.seed, "commit", "-q", "-m", "First job's step")
        git(w.seed, "push", "-q", "gh", "jorah/fix-login")
        git(w.seed, "checkout", "-q", "main")
        w.behave([{"op": "write", "path": wt(w, "app.txt"), "text": "finished\n"}, {"op": "commit", "message": "Second step"},
                  {"op": "write", "path": report_path(w), "text": "done\n"}])
        request(w)
        record = w.tick()[0]
        self.assertEqual(record["status"], "done", record)
        self.assertEqual(record["base"], "continued jorah/fix-login from GitHub")
        log = git(w.work, "log", "--format=%s", "jorah/fix-login").stdout
        self.assertIn("First job's step", log)
        self.assertIn("Second step", log)

    def test_a_local_branch_is_continued_and_a_second_job_waits_for_the_next_tick(self):
        w = self.w
        w.behave([{"op": "write", "path": wt(w, "a.txt"), "text": "1\n"}, {"op": "commit", "message": "Step one"}])
        request(w, rid="job-1")
        request(w, rid="job-2")
        os.utime(w.state_dir / "jobs/requests/job-2.json", (2_000_000_000, 2_000_000_000))
        self.assertEqual([r["id"] for r in w.tick()], ["job-1"])
        self.assertTrue((w.state_dir / "jobs/requests/job-2.json").exists())
        w.behave([{"op": "write", "path": wt(w, "a.txt"), "text": "2\n"}, {"op": "commit", "message": "Step two"}])
        record = w.tick()[0]
        self.assertEqual(record["id"], "job-2")
        self.assertEqual(record["base"], "continued jorah/fix-login")
        self.assertEqual([c["message"] for c in record["commits"]], ["Step two"])
        self.assertIn("the job wrote no final report", record["problems"])

    def test_bad_requests_are_refused_without_running_claude(self):
        w = self.w
        cases = [({"task": "line"}, "kebab-case"), ({"task": "Fix Login"}, "kebab-case"), ({"hours": 5}, "at most 4"),
                 ({"hours": 0}, "above 0"), ({"brief": ""}, "brief"), ({"type": "run-now"}, "not a v 1 job request")]
        for i, (change, why) in enumerate(cases):
            rid = f"bad-{i}"
            request(w, rid=rid, **change)
            record = w.tick()[0]
            self.assertEqual(record["status"], "failed", change)
            self.assertIn(why, record["reason"])
        self.assertEqual(w.calls(), [])

    def test_the_project_line_is_never_a_job_branch(self):
        w = self.w
        w.entry["branch"] = "jorah/main-line"
        w.write_registry()
        request(w, task="main-line")
        record = w.tick()[0]
        self.assertEqual(record["status"], "failed")
        self.assertIn("project's own line", record["reason"])

    def test_the_same_checks_as_runs_stop_a_job(self):
        w = self.w
        (w.home / ".jorah-guard/FROZEN").write_text("")
        request(w)
        record = w.tick()[0]
        self.assertEqual(record["status"], "failed")
        self.assertIn("not started: Jorah is frozen", record["reason"])
        os.unlink(w.home / ".jorah-guard/FROZEN")
        (w.settings.claude_config_dir / "project-settings-web.json").unlink()
        request(w, rid="job-2")
        self.assertIn("project-settings-web.json is missing", w.tick()[0]["reason"])
        self.assertEqual(w.calls(), [])
        out = json.loads((w.state_dir / "outbox" / "job-job-2.json").read_text())
        self.assertTrue(any("coding job fix-login failed: not started" in p for p in out["problems"]))

    def test_a_job_does_not_use_up_the_projects_runs(self):
        w = self.w
        w.entry["limits"]["runsPerDay"] = 0
        w.write_registry()
        w.behave([{"op": "write", "path": report_path(w), "text": "ok\n"}])
        request(w)
        self.assertEqual(w.tick()[0]["status"], "done")

    def test_the_wall_clock_kills_a_long_job_and_its_commits_stay(self):
        w = self.w
        w.minutes = 0.03
        w.behave([{"op": "write", "path": wt(w, "a.txt"), "text": "1\n"}, {"op": "commit", "message": "Step one"},
                  {"op": "write", "path": wt(w, "b.txt"), "text": "half\n"}, {"op": "sleep", "seconds": 30}])
        request(w)
        record = w.tick()[0]
        self.assertEqual(record["status"], "killed", record)
        self.assertIn("2-hour limit", record["reason"])
        self.assertEqual([c["message"] for c in record["commits"]], ["Step one", "Runner: changes the job left uncommitted"])

    def test_a_failed_claude_run_is_failed(self):
        w = self.w
        w.behave([{"op": "exit", "code": 1}, {"op": "result", "set": {"is_error": True, "terminal_reason": "max_turns"}}])
        request(w)
        record = w.tick()[0]
        self.assertEqual(record["status"], "failed")
        self.assertIn("max_turns", record["reason"])

    def test_a_job_left_running_by_a_stopped_runner_is_marked_killed(self):
        w = self.w
        (w.state_dir / "jobs").mkdir(parents=True)
        (w.state_dir / "jobs" / "old.json").write_text(json.dumps({"v": 1, "kind": "job", "id": "old", "task": "fix-login",
                                                                   "status": "running", "startedAt": "2026-11-17T01:00:00+01:00"}))
        self.assertEqual(w.tick(), [])
        old = job(w, "old")
        self.assertEqual(old["status"], "killed")
        self.assertIn("runner stopped", old["reason"])
        out = json.loads((w.state_dir / "outbox" / "job-old.json").read_text())
        self.assertEqual(out["job"]["status"], "killed")

    def _stopped_job_on_its_branch(self):
        """The work folder as a runner stopped mid-job leaves it: on jorah/fix-login, a commit, dirty."""
        w = self.w
        main = git(w.work, "rev-parse", "HEAD").stdout.strip()
        git(w.work, "checkout", "-q", "-b", "jorah/fix-login")
        (w.work / "a.txt").write_text("step one\n")
        git(w.work, "add", "-A")
        git(w.work, "commit", "-q", "-m", "Step one")
        (w.work / "b.txt").write_text("half done\n")
        (w.state_dir / "jobs").mkdir(parents=True, exist_ok=True)
        (w.state_dir / "jobs" / "old.json").write_text(json.dumps({
            "v": 1, "kind": "job", "id": "old", "task": "fix-login", "branch": "jorah/fix-login", "status": "running",
            "original": "main", "scanFrom": main, "startHead": main, "problems": [], "commits": [],
            "startedAt": "2026-11-17T01:00:00+01:00"}))
        return main

    def test_a_stopped_jobs_folder_is_put_back_and_scanned_before_the_next_run(self):
        w = self.w
        main = self._stopped_job_on_its_branch()
        scans = []

        def fake_scan(settings, project, start, end):
            scans.append((start, end))
            return {"ran": True, "findings": [], "error": None}
        w.request()
        with mock.patch.object(scan, "scan", side_effect=fake_scan):
            records = w.tick()
        old = job(w, "old")
        self.assertEqual(old["status"], "killed", old)
        self.assertEqual([c["message"] for c in old["commits"]], ["Step one", "Runner: changes a stopped job left"])
        self.assertIn("the stopped job left uncommitted changes; the runner committed them", old["problems"])
        self.assertEqual(scans[0], (main, old["endHead"]))
        self.assertEqual(git(w.work, "rev-parse", "jorah/fix-login").stdout.strip(), old["endHead"])
        # The project's run that followed wasn't stopped by the job's leftovers.
        runs = [r for r in records if r.get("kind") != "job"]
        self.assertEqual(len(runs), 1, (records, w.logs))
        self.assertNotIn("uncommitted changes", runs[0].get("reason") or "")
        self.assertNotEqual(runs[0]["outcome"], "error", runs[0])
        self.assertFalse(w.state().get("paused"))

    def test_a_secret_a_stopped_job_left_pauses_the_project(self):
        w = self.w
        self._stopped_job_on_its_branch()
        found = {"ran": True, "findings": [{"rule": "generic-api-key", "file": "b.txt", "commit": "x"}], "error": None}
        with mock.patch.object(scan, "scan", return_value=found):
            self.assertEqual(w.tick(), [])
        old = job(w, "old")
        self.assertEqual(old["status"], "failed")
        self.assertIn("gitleaks found a secret on jorah/fix-login", old["reason"])
        state = w.state()
        self.assertTrue(state["paused"])
        self.assertTrue(state["pushBlocked"])
        self.assertEqual(git(w.work, "symbolic-ref", "--short", "HEAD").stdout.strip(), "main")

    def test_leftovers_on_the_jobs_branch_are_scanned_with_the_job(self):
        w = self.w
        main = git(w.work, "rev-parse", "HEAD").stdout.strip()
        git(w.work, "checkout", "-q", "-b", "jorah/fix-login")
        (w.work / "left.txt").write_text("left over\n")
        w.behave([{"op": "write", "path": report_path(w), "text": "ok\n"}])
        request(w)
        scans = []

        def fake_scan(settings, project, start, end):
            scans.append((start, end))
            return {"ran": True, "findings": [], "error": None}
        with mock.patch.object(scan, "scan", side_effect=fake_scan):
            record = [r for r in w.tick() if r.get("kind") == "job"][0]
        self.assertEqual(record["status"], "done", record)
        self.assertEqual(record["scanFrom"], main)
        self.assertIn((main, record["endHead"]), scans)

    def test_a_held_lock_leaves_the_job_queued(self):
        w = self.w
        request(w)
        (w.state_dir).mkdir(parents=True, exist_ok=True)
        with open(w.state_dir / "lock", "a+") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(w.tick(), [])
        self.assertTrue((w.state_dir / "jobs/requests/job-1.json").exists())

    def test_someone_elses_uncommitted_work_stops_the_job(self):
        w = self.w
        (w.work / "README.md").write_text("Adam's edit\n")
        request(w)
        record = w.tick()[0]
        self.assertEqual(record["status"], "failed")
        self.assertIn("uncommitted changes on main", record["reason"])
        self.assertEqual((w.work / "README.md").read_text(), "Adam's edit\n")
        self.assertEqual(w.calls(), [])

    def test_changes_to_the_project_folder_are_flagged(self):
        w = self.w
        w.behave([{"op": "write", "path": wt(w, "project/DECISIONS.md"), "text": "# Decisions\nmine\n"},
                  {"op": "commit", "message": "Touch the project folder"}])
        request(w)
        record = w.tick()[0]
        self.assertTrue(any("changed the project folder (project/DECISIONS.md)" in p for p in record["problems"]))

    def test_a_linked_report_is_not_read(self):
        w = self.w
        secret = w.tmp / "secret.txt"
        secret.write_text("private\n")
        w.behave([{"op": "git", "args": ["status"]}])
        request(w)
        # The job makes its report a link to a file outside.
        w.behave([{"op": "write", "path": wt(w, "x.txt"), "text": "x\n"}])
        r = w.runner()
        inner = r._claude_run

        def link_report(settings, project, brief, *, minutes, setup=False):
            out = inner(settings, project, brief, minutes=minutes, setup=setup)
            os.symlink(secret, report_path(w))
            return out
        r._claude_run = link_report
        record = r.tick()[0]
        self.assertIsNone(record["report"]["text"])
        self.assertTrue(any("report couldn't be read" in p for p in record["problems"]))

    def test_a_separate_jobs_command_runs_only_jobs(self):
        w = self.w
        w.request()  # a run-now request: not for `jobs`
        w.behave([{"op": "write", "path": report_path(w), "text": "ok\n"}])
        request(w)
        record = w.runner().run_jobs()
        self.assertEqual(record["status"], "done")
        self.assertEqual(list((w.state_dir / "runs").glob("*.json")) if (w.state_dir / "runs").exists() else [], [])
        w.settings.jobs_in_tick = False
        request(w, rid="job-2")
        records = w.tick()
        self.assertEqual([r.get("kind") for r in records], [None])  # the run, not the job
        self.assertTrue((w.state_dir / "jobs/requests/job-2.json").exists())


if __name__ == "__main__":
    unittest.main()


class LeftoverTest(unittest.TestCase):
    """2026-12-07: a partaci job left backend/node_modules and web/dist in a repo whose .gitignore
    lacked them, and the runner's leftover commit took all 30,310 files."""

    def setUp(self):
        self.w = World()

    def tearDown(self):
        self.w.cleanup()

    def outbox(self, record):
        return json.loads((self.w.state_dir / "outbox" / f"job-{record['id']}.json").read_text())

    def test_dependency_and_build_output_is_never_committed(self):
        w = self.w
        w.behave([
            {"op": "write", "path": wt(w, "backend/node_modules/left-pad/index.js"), "text": "module.exports = 1;\n"},
            {"op": "write", "path": wt(w, "web/dist/app.js"), "text": "bundle\n"},
            {"op": "write", "path": wt(w, "tools/__pycache__/x.cpython-312.pyc"), "text": "\0\0"},
            {"op": "write", "path": wt(w, ".venv/bin/python"), "text": "#!\n"},
            {"op": "write", "path": wt(w, "app/real.txt"), "text": "the job's work\n"},
            {"op": "write", "path": report_path(w), "text": "done\n"},
        ])
        request(w)
        record = w.tick()[0]
        self.assertEqual(record["status"], "done", record)
        self.assertEqual([c["message"] for c in record["commits"]], ["Runner: changes the job left uncommitted"])
        self.assertEqual(record["commits"][0]["files"], ["app/real.txt"])
        self.assertEqual(record["leftover"]["junkLeftOut"], 4)
        self.assertEqual(record["leftover"]["junkDirs"], [".venv", "backend/node_modules", "tools/__pycache__", "web/dist"])
        # The junk stays on disk, untracked, and doesn't keep the folder "dirty": it went back to main.
        self.assertTrue((w.work / "backend/node_modules/left-pad/index.js").exists())
        self.assertEqual(git(w.work, "symbolic-ref", "--short", "HEAD").stdout.strip(), "main")
        tracked = git(w.work, "ls-tree", "-r", "--name-only", "jorah/fix-login").stdout
        self.assertNotIn("node_modules", tracked)
        self.assertNotIn("dist", tracked)
        self.assertEqual(self.outbox(record)["job"]["leftover"]["junkLeftOut"], 4)

        # A second job on the same folder starts: the junk isn't someone's uncommitted work.
        w.behave([{"op": "write", "path": wt(w, "app/real.txt"), "text": "more\n"}, {"op": "commit", "message": "More"}])
        request(w, rid="job-2")
        second = w.tick()[0]
        self.assertEqual(second["status"], "done", second)
        self.assertEqual([c["message"] for c in second["commits"]], ["More"])

    def test_a_leftover_pile_over_the_cap_is_left_for_review(self):
        w = self.w
        w.settings = replace(w.settings, leftover_max_files=5)
        steps = [{"op": "write", "path": wt(w, f"gen/file{i}.txt"), "text": f"{i}\n"} for i in range(8)]
        w.behave(steps + [{"op": "write", "path": report_path(w), "text": "done\n"}])
        request(w)
        record = w.tick()[0]
        self.assertEqual(record["commits"], [])
        problem = next(p for p in record["problems"] if p.startswith("uncommitted changes left for review"))
        self.assertIn("8 files", problem)
        self.assertIn("committed none of it", problem)
        self.assertTrue(record["leftover"]["refused"])
        self.assertFalse(record["leftover"]["committed"])
        # Left as it was: on the job's branch, every file still there, nothing staged.
        self.assertEqual(git(w.work, "symbolic-ref", "--short", "HEAD").stdout.strip(), "jorah/fix-login")
        self.assertEqual(len(list((w.work / "gen").iterdir())), 8)
        self.assertEqual(git(w.work, "diff", "--cached", "--name-only").stdout, "")
        out = self.outbox(record)
        self.assertTrue(any("uncommitted changes left for review" in p for p in out["problems"]))
        self.assertTrue(out["job"]["leftover"]["refused"])

    def test_a_byte_cap_also_refuses(self):
        w = self.w
        w.settings = replace(w.settings, leftover_max_bytes=1000)
        w.behave([{"op": "write", "path": wt(w, "big.bin"), "text": "x" * 5000}])
        request(w)
        record = w.tick()[0]
        self.assertTrue(record["leftover"]["refused"])
        self.assertEqual(record["commits"], [])
        self.assertTrue((w.work / "big.bin").exists())

    def test_a_brief_naming_existing_branches_is_reported(self):
        w = self.w
        git(w.work, "branch", "jorah/mac-ios-run")
        git(w.work, "branch", "jorah/continue-app-backend")
        w.behave([{"op": "write", "path": report_path(w, "job-1"), "text": "done\n"}])
        request(w, task="sync-mac-ios-and-backend",
                brief="Commit README.md on jorah/mac-ios-run and fast-forward jorah/continue-app-backend. Leave feature/nope alone.")
        record = w.tick()[0]
        self.assertEqual(record["base"], "new from main")
        self.assertEqual(record["briefBranches"], ["jorah/mac-ios-run", "jorah/continue-app-backend"])
        problem = next(p for p in record["problems"] if p.startswith("the brief names existing branches"))
        self.assertIn("new branch jorah/sync-mac-ios-and-backend from main", problem)
        self.assertIn("task mac-ios-run continues jorah/mac-ios-run", problem)
        self.assertEqual(self.outbox(record)["job"]["briefBranches"], ["jorah/mac-ios-run", "jorah/continue-app-backend"])

    def test_a_brief_naming_its_own_continued_branch_is_not_flagged(self):
        w = self.w
        git(w.work, "branch", "jorah/fix-login")
        request(w, brief="Keep going on jorah/fix-login.")
        record = w.tick()[0]
        self.assertEqual(record["base"], "continued jorah/fix-login")
        self.assertIsNone(record["briefBranches"])
