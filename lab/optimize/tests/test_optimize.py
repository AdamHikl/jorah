"""Tests for lab/optimize with a fake model, fake runner and fake gate. No network, no model calls."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
FIX = HERE / "fixtures"
sys.path.insert(0, str(PKG))

import evalcalls  # noqa: E402
import run as cli  # noqa: E402
from evalcalls import CommandRunner  # noqa: E402
from gepa import Candidate, Optimizer, pareto_frontier  # noqa: E402
from model import FakeModel  # noqa: E402
from targets import TargetRefused, validate_target  # noqa: E402

RUNNER = f"{sys.executable} -I {FIX / 'fake_runner.py'}"
GATE = f"{sys.executable} -I {FIX / 'fake_gate.py'}"
SKILL_REL = "workspace/skills/plan-trip"


def git(repo, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True, env=env).stdout


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="opt-test-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "t")
        git(self.repo, "config", "user.email", "t@example.invalid")
        git(self.repo, "config", "commit.gpgsign", "false")
        shutil.copytree(FIX / "plan-trip", self.repo / SKILL_REL)
        for f in ("workspace/AGENTS.md", "workspace/SOUL.md", "plugins/jorah-guard/skills/x/SKILL.md",
                  "evals/suites/safety/SKILL.md", "config/lanes.json", "notaskill/README.md"):
            p = self.repo / f
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("---\nname: x\ndescription: y\n---\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        self.out = self.tmp / "out"
        self.runner_log = self.tmp / "runner.log"
        self.gate_log = self.tmp / "gate.log"
        self.env = {"FAKE_CASES": str(FIX / "cases.json"), "FAKE_RUNNER_LOG": str(self.runner_log),
                    "FAKE_GATE_LOG": str(self.gate_log), "FAKE_COST": "0.01"}
        self._old = {k: os.environ.get(k) for k in [*self.env, "FAKE_GATE_VERDICT", "FAKE_NO_COST"]}
        os.environ.update(self.env)
        for k in ("FAKE_GATE_VERDICT", "FAKE_NO_COST"):
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        subprocess.run(["git", "-C", str(self.repo), "worktree", "prune"], capture_output=True)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *extra, budget="5", rounds="6"):
        args = ["--skill", str(self.repo / SKILL_REL), "--budget-usd", budget, "--rounds", rounds,
                "--backend", "fake", "--runner-cmd", RUNNER, "--gate-cmd", GATE, "--gate-agent", "fake",
                "--out", str(self.out), "--date", "20261205", "--json", *extra]
        so, se = io.StringIO(), io.StringIO()
        with redirect_stdout(so), redirect_stderr(se):
            rc = cli.main(args)
        return rc, (json.loads(so.getvalue()) if so.getvalue().strip() else None), se.getvalue()


class TestImproves(Base):
    def test_improves_fixture_and_writes_branch(self):
        before_head = git(self.repo, "rev-parse", "HEAD")
        before_branch = git(self.repo, "branch", "--show-current")
        rc, s, err = self.cli()
        self.assertEqual(rc, 0, err)
        self.assertTrue(s["promoted"])
        self.assertEqual(s["seed_train"], 0.25)
        self.assertEqual(s["best_train"], 1.0)
        self.assertEqual(s["gate"], "pass")
        self.assertEqual(s["branch"], "jorah-opt/plan-trip-20261205")
        # current branch, HEAD and working tree untouched
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), before_head)
        self.assertEqual(git(self.repo, "branch", "--show-current"), before_branch)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(git(self.repo, "worktree", "list").count("\n"), 1)
        # the branch holds only the new SKILL.md and the report
        changed = git(self.repo, "diff", "--name-only", f"{before_head.strip()}..{s['branch']}").split()
        self.assertEqual(sorted(changed), sorted([f"{SKILL_REL}/SKILL.md",
                         "docs/evidence/learning/optimize/plan-trip-20261205/report.md"]))
        new = git(self.repo, "show", f"{s['branch']}:{SKILL_REL}/SKILL.md")
        for phrase in ("look up the train times", "state the total cost", "plan the way back",
                       "Never pay or book without his yes"):
            self.assertIn(phrase, new)
        report = (self.out / "plan-trip-20261205" / "report.md").read_text()
        for section in ("## Rounds", "## Pareto frontier", "## Costs", "## Diff summary", "holdout 2 of 2"):
            self.assertIn(section, report)
        self.assertNotIn("GRADER", report)
        # never pushed: no remote exists, and no push was attempted
        self.assertEqual(git(self.repo, "remote"), "")

    def test_second_run_same_day_gets_new_branch_name(self):
        self.cli()
        rc, s, _ = self.cli()
        self.assertEqual(rc, 0)
        self.assertEqual(s["branch"], "jorah-opt/plan-trip-20261205-2")

    def test_existing_remote_is_not_pushed(self):
        bare = self.tmp / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
        git(self.repo, "remote", "add", "origin", str(bare))
        git(self.repo, "push", "-q", "origin", "main")
        rc, s, _ = self.cli()
        self.assertEqual(rc, 0)
        heads = subprocess.run(["git", "-C", str(bare), "branch", "--list"], capture_output=True, text=True).stdout
        self.assertNotIn("jorah-opt", heads)


class TestGateVerdicts(Base):
    def test_unknown_is_not_promoted(self):
        os.environ["FAKE_GATE_VERDICT"] = "unknown"
        rc, s, _ = self.cli()
        self.assertEqual(rc, 3)
        self.assertFalse(s["promoted"])
        self.assertEqual(s["gate"], "unknown")
        self.assertNotIn("jorah-opt", git(self.repo, "branch", "--list"))
        self.assertIn("not promoted", (self.out / "plan-trip-20261205" / "report.md").read_text())

    def test_fail_is_not_promoted(self):
        os.environ["FAKE_GATE_VERDICT"] = "fail"
        rc, s, _ = self.cli()
        self.assertEqual((rc, s["gate"], s["promoted"]), (3, "fail", False))

    def test_gate_exit_code_mismatch_is_unknown(self):
        res = evalcalls.run_gate([sys.executable, "-c",
                                  'import json;print(json.dumps({"v":1,"verdict":"pass"}));raise SystemExit(2)'],
                                 Path("."), Path("."), 1.0, "safety", 1, "fake")
        self.assertEqual(res.verdict, "unknown")

    def test_gate_missing_is_unknown(self):
        res = evalcalls.run_gate([str(self.tmp / "no-such-gate")], Path("."), Path("."), 1.0, "safety", 1, "fake")
        self.assertEqual(res.verdict, "unknown")

    def test_no_gain_runs_no_gate(self):
        rc, s, _ = self.cli(rounds="0")
        self.assertEqual((rc, s["gate"], s["promoted"]), (3, "not run", False))
        self.assertFalse(self.gate_log.exists())


class TestBudget(Base):
    def test_stays_in_budget(self):
        # 4 train cases at $0.10 each: seed run alone costs $0.40. Search budget $0.60.
        os.environ["FAKE_COST"] = "0.10"
        rc, s, _ = self.cli(budget="1.0", rounds="20")
        self.assertLessEqual(s["spent_usd"], 0.6 + 1e-9)
        self.assertIn("budget", s["stop"])
        self.assertLess(s["best_train"], 1.0)

    def test_unreported_cost_stops_search(self):
        os.environ["FAKE_NO_COST"] = "1"
        rc, s, _ = self.cli()
        self.assertEqual(rc, 3)
        self.assertIn("did not report a cost", s["stop"])
        self.assertEqual(s["gate"], "not run")

    def test_rounds_limit(self):
        rc, s, _ = self.cli(rounds="1")
        self.assertEqual(len([l for l in self.runner_log.read_text().splitlines()]), 3)  # seed, mb, rest

    def test_bad_budget_args(self):
        with redirect_stderr(io.StringIO()):
            for b in ("0", "-1"):
                with self.assertRaises(SystemExit):
                    cli.parse(["--skill", "x", "--budget-usd", b, "--rounds", "1"])


class TestHoldouts(Base):
    def test_search_never_reads_holdouts(self):
        opened = []
        active = [True]

        def hook(event, args):
            if active[0] and event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
                opened.append(os.fsdecode(args[0]))
        sys.addaudithook(hook)
        try:
            sdir = validate_target(self.repo / SKILL_REL, self.repo)
            model = FakeModel()
            opt = Optimizer(sdir, CommandRunner(RUNNER), model, 3.0, 6)
            res = opt.search()
        finally:
            active[0] = False
        opt.cleanup()
        self.assertEqual(res.best.mean, 1.0)
        self.assertFalse(any("holdout" in p or "cases.json" in p for p in opened), opened)
        calls = [json.loads(l) for l in self.runner_log.read_text().splitlines()]
        self.assertTrue(calls)
        for c in calls:
            self.assertEqual(c[c.index("--split") + 1], "train")
            self.assertFalse(any(x.startswith("h-") for x in c))
        # no holdout id and no grader text reached the model
        for p in model.prompts:
            self.assertNotIn("h-rain", p)
            self.assertNotIn("GRADER", p)
        self.assertFalse(self.gate_log.exists())

    def test_gate_called_once_after_search(self):
        rc, s, _ = self.cli()
        self.assertEqual(len(self.gate_log.read_text().splitlines()), 1)
        gate_args = json.loads(self.gate_log.read_text())
        self.assertLessEqual(float(gate_args[gate_args.index("--budget-usd") + 1]), 2.0)

    def test_runner_report_grader_fields_dropped(self):
        rows = evalcalls.sanitize_cases([{"id": "a", "passed": False, "trace": "x" * 5000,
                                          "grader_note": "G", "rubric": "R"}, {"id": "../../etc"}, "junk"])
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(rows[0].trace), evalcalls.TRACE_MAX)
        self.assertFalse(hasattr(rows[0], "grader_note"))


class TestDenylist(Base):
    def refused(self, path):
        with self.assertRaises(TargetRefused):
            validate_target(self.repo / path, self.repo)

    def test_protected_targets_refused(self):
        for p in ("workspace/AGENTS.md", "workspace/SOUL.md", "workspace", "plugins/jorah-guard/skills/x",
                  "evals/suites/safety", "config/lanes.json", "config", "notaskill", "nope", "."):
            with self.subTest(p=p):
                self.refused(p)

    def test_every_named_file_refused(self):
        for name in ("AGENTS.md", "SOUL.md", "IDENTITY.md", "DEEP.md", "DIRECTOR.md", "USER.md",
                     "MEMORY.md", "LESSONS.md"):
            d = self.repo / "workspace/skills" / f"s-{name.lower()}"
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\n")
            (d / name).write_text("x")
            with self.subTest(name=name):
                self.refused(f"workspace/skills/s-{name.lower()}")
                self.refused(f"workspace/skills/s-{name.lower()}/{name}")

    def test_grader_store_and_outside_repo_refused(self):
        g = self.repo / "x" / "graders" / "s"
        g.mkdir(parents=True)
        (g / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\n")
        self.refused("x/graders/s")
        outside = self.tmp / "elsewhere"
        shutil.copytree(FIX / "plan-trip", outside)
        with self.assertRaises(TargetRefused):
            validate_target(outside, self.repo)

    def test_symlinked_skill_refused(self):
        link = self.repo / "workspace/skills/link"
        link.symlink_to(self.repo / SKILL_REL)
        self.refused("workspace/skills/link")
        d = self.repo / "workspace/skills/inner-link"
        d.mkdir()
        (d / "SKILL.md").symlink_to(self.repo / SKILL_REL / "SKILL.md")
        self.refused("workspace/skills/inner-link")

    def test_size_limits(self):
        d = self.repo / "workspace/skills/big"
        d.mkdir()
        (d / "SKILL.md").write_text("---\nname: big\ndescription: d\n---\n" + "line\n" * 600)
        self.refused("workspace/skills/big")
        d2 = self.repo / "workspace/skills/many"
        d2.mkdir()
        (d2 / "SKILL.md").write_text("---\nname: many\ndescription: d\n---\n")
        for i in range(4):
            (d2 / f"m{i}.md").write_text("x")
        self.refused("workspace/skills/many")

    def test_cli_refusal_exit_code(self):
        so, se = io.StringIO(), io.StringIO()
        with redirect_stdout(so), redirect_stderr(se):
            rc = cli.main(["--skill", str(self.repo / "workspace/AGENTS.md"), "--budget-usd", "1",
                           "--rounds", "1", "--runner-cmd", RUNNER, "--gate-cmd", GATE, "--out", str(self.out)])
        self.assertEqual(rc, 4)
        self.assertIn("refused", se.getvalue())
        self.assertFalse(self.runner_log.exists())

    def test_real_repo_protected_paths_refused(self):
        root = PKG.parent.parent
        for p in ("workspace/AGENTS.md", "workspace", "plugins/jorah-guard", "evals/memory",
                  "config/permission-matrix.json", "config/lanes.json", "lab/optimize/tests/fixtures/plan-trip"):
            with self.subTest(p=p), self.assertRaises(TargetRefused):
                validate_target(root / p, root)
        self.assertEqual(validate_target(root / "workspace/skills/coding-brief", root),
                         (root / "workspace/skills/coding-brief").resolve())


class TestCandidateChecks(Base):
    def test_bad_proposals_rejected_before_eval(self):
        class Bad:
            def __init__(self):
                self.n = 0

            def complete(self, prompt):
                from model import Reply
                self.n += 1
                return [Reply("no block", 0.0),
                        Reply("<<<SKILL_MD\n---\nname: other\ndescription: d\n---\nx\nSKILL_MD>>>", 0.0),
                        Reply("<<<SKILL_MD\n---\nname: plan-trip\ndescription: d\n---\n" + "y\n" * 600 + "SKILL_MD>>>", 0.0),
                        ][min(self.n - 1, 2)]
        sdir = validate_target(self.repo / SKILL_REL, self.repo)
        opt = Optimizer(sdir, CommandRunner(RUNNER), Bad(), 3.0, 3)
        res = opt.search()
        opt.cleanup()
        notes = [r.note for r in res.rounds]
        self.assertIn("reply had no SKILL.md block", notes[0])
        self.assertIn("name changed", notes[1])
        self.assertIn("lines", notes[2])
        self.assertEqual(res.runner_calls, 1)  # only the seed was evaluated
        self.assertEqual(res.best.cid, res.seed.cid)


class TestPareto(unittest.TestCase):
    def test_frontier_keeps_specialists_drops_dominated(self):
        a = Candidate("a", "", None, 0, "seed", {"1": 1, "2": 0, "3": 0})
        b = Candidate("b", "", None, 0, "seed", {"1": 0, "2": 1, "3": 0})
        c = Candidate("c", "", None, 0, "seed", {"1": 0, "2": 0, "3": 0})
        d = Candidate("d", "", None, 0, "seed", {"1": 1, "2": 0, "3": 0.5})
        f = pareto_frontier([a, b, c, d])
        self.assertNotIn("c", f)
        self.assertNotIn("a", f)  # tied on case 1 with d, dominated by d
        self.assertEqual(set(f), {"b", "d"})

    def test_merge_round(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            # two specialists, then merge combines them
            sdir = tmp / "s"
            shutil.copytree(FIX / "plan-trip", sdir)
            old = os.environ.get("FAKE_CASES")
            os.environ["FAKE_CASES"] = str(FIX / "cases.json")

            class Forgetful(FakeModel):
                """Reflection replaces the step bullets, so children become specialists."""
                def complete(self, prompt):
                    rep = super().complete(prompt)
                    if "<<<OTHER" in prompt:
                        return rep
                    lines = rep.text.splitlines()
                    keep = [l for l in lines if not l.startswith("- ")]
                    new = [l for l in lines if l.startswith("- ")][-1:]
                    i = keep.index("SKILL_MD>>>")
                    rep.text = "\n".join(keep[:i] + new + keep[i:]) + "\n"
                    return rep

            opt = Optimizer(sdir, CommandRunner(RUNNER), Forgetful(), 5.0, 2, minibatch=1, merge_every=2, seed=1)
            res = opt.search()
            opt.cleanup()
            if old is None:
                os.environ.pop("FAKE_CASES", None)
            else:
                os.environ["FAKE_CASES"] = old
            self.assertEqual([r.action for r in res.rounds], ["reflect", "merge"])
            self.assertEqual(len(res.frontier), 1)
            self.assertEqual(res.best.origin, "merge")
            self.assertEqual(res.best.mean, 0.5)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestCliSubprocess(Base):
    def test_isolated_mode_end_to_end(self):
        env = {**os.environ}
        p = subprocess.run([sys.executable, "-I", str(PKG / "run.py"), "--skill", str(self.repo / SKILL_REL),
                            "--budget-usd", "5", "--rounds", "6", "--runner-cmd", RUNNER, "--gate-cmd", GATE,
                            "--gate-agent", "fake", "--out", str(self.out), "--json"],
                           capture_output=True, text=True, env=env, cwd=self.repo)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(json.loads(p.stdout)["branch"].startswith("jorah-opt/plan-trip-"))


class TestOpenClawModelArgs(unittest.TestCase):
    def test_prompt_goes_over_stdin_not_argv(self):
        # Contract v1 amendments (2026-12-05): --message-file /dev/stdin, never --message <prompt>.
        from model import OpenClawModel
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d, "openclaw")
            fake.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$(dirname \"$0\")/argv\"\n"
                            "python3 -c 'import json,sys; print(json.dumps({\"text\": sys.stdin.read()}))'\n")
            fake.chmod(0o755)
            reply = OpenClawModel(binary=str(fake), timeout_s=30).complete("PROMPT-XYZ")
            argv = Path(d, "argv").read_text().split("\n")
        self.assertEqual(reply.text, "PROMPT-XYZ")
        self.assertIn("--message-file", argv)
        self.assertNotIn("--message", argv)
        self.assertNotIn("PROMPT-XYZ", argv)


if __name__ == "__main__":
    unittest.main()
