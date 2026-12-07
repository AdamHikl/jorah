"""The runner's parts on their own: stream reading, schemas, registry, safe paths, the sync CLI."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from world import CONTRACT, REPO_ROOT, World, git

from jorah_projects import claude, config, contract, fsio, gitsafe


class StreamTest(unittest.TestCase):
    def feed(self, *messages):
        reader = claude.StreamReader()
        for m in messages:
            reader.feed(m if isinstance(m, str) else json.dumps(m))
        return reader

    def test_a_rejected_rate_limit_event_is_the_usage_limit_with_its_reset(self):
        r = self.feed({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1795000000, "rateLimitType": "five_hour", "utilization": 1.0}})
        self.assertTrue(r.limited)
        self.assertEqual(r.limit_reset, "2026-11-18T11:06:40+00:00")
        self.assertEqual(r.limit_type, "five_hour")
        self.assertEqual(r.windows["fiveHour"]["utilization"], 1.0)

    def test_allowed_events_only_record_usage(self):
        r = self.feed({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning", "resetsAt": 1795000000, "rateLimitType": "seven_day", "utilization": 0.8,
                                                                       "unifiedWindows": {"five_hour": {"utilization": 0.2, "resetsAt": 1794000000}}}})
        self.assertFalse(r.limited)
        self.assertEqual(r.windows["sevenDay"]["utilization"], 0.8)
        self.assertEqual(r.windows["fiveHour"]["utilization"], 0.2)

    def test_limit_text_counts_only_from_the_cli_itself(self):
        self.assertTrue(self.feed({"type": "result", "is_error": True, "result": "Claude AI usage limit reached|1795000000"}).limited)
        self.assertTrue(self.feed({"type": "assistant", "error": "rate_limit", "message": {"content": [{"type": "text", "text": "You've hit your limit · resets 3pm"}]}}).limited)
        # The model talking about limits, or a long page quoting them, isn't a limit.
        self.assertFalse(self.feed({"type": "assistant", "message": {"content": [{"type": "text", "text": "The usage limit reached its cap in the docs"}]}}).limited)
        self.assertFalse(self.feed({"type": "result", "is_error": False, "result": "usage limit reached"}).limited)
        self.assertFalse(self.feed({"type": "result", "is_error": True, "result": "usage limit reached " + "x" * 500}).limited)

    def test_the_result_message_is_kept_without_its_text(self):
        r = self.feed("not json", {"type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 200, "terminal_reason": "max_turns", "result": "secret plan"})
        self.assertEqual(r.result, {"subtype": "error_max_turns", "isError": True, "numTurns": 200, "terminalReason": "max_turns", "durationMs": None})
        self.assertEqual(r.bad_lines, 1)
        self.assertNotIn("secret plan", json.dumps(r.usage()))


class ContractTest(unittest.TestCase):
    def setUp(self):
        self.pc = contract.load(CONTRACT)

    def test_the_test_state_passes_the_real_contract(self):
        files = World.default_files()
        docs = {kind: contract.parse(self.pc, files[f"project/{name}"].encode()) for kind, name in contract.KINDS.items()}
        self.assertEqual(contract.state_problems(self.pc, docs), {})

    def test_cross_file_rules_and_bad_yaml_are_problems(self):
        files = World.default_files()
        docs = {kind: contract.parse(self.pc, files[f"project/{name}"].encode()) for kind, name in contract.KINDS.items()}
        docs["backlog"]["items"][0].update(status="done", evidence=[])           # done without evidence
        docs["questions"]["questions"][0].update(status="answered")              # answered without answer
        try:
            contract.parse(self.pc, b"a: &x 1\nb: *x\n")                       # aliases are refused
        except ValueError as error:
            docs["adam-tasks"] = error
        problems = contract.state_problems(self.pc, docs)
        self.assertEqual(set(problems), {"backlog", "questions", "adam-tasks"})

    def test_a_missing_or_broken_contract_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(contract.ContractError):
                contract.load(tmp)
            Path(tmp, "projectcheck.py").write_text("raise SystemExit('no')\n")
            with self.assertRaises(contract.ContractError):
                contract.load(tmp)

    def test_registry_entries_follow_the_contract(self):
        good = {"repo": "AdamHikl/robot", "workDir": "/home/jorah/work/robot", "branch": "jorah/line", "level": 0, "schedule": [],
                "limits": {"runsPerDay": 1, "minutesPerRun": 30, "maxTurns": 100}, "paused": False}
        self.assertEqual(contract.entry_problems(self.pc, "robot", good), [])
        self.assertTrue(contract.entry_problems(self.pc, "Robot", good))
        self.assertTrue(contract.entry_problems(self.pc, "robot", {**good, "limits": {"runsPerDay": 9, "minutesPerRun": 30, "maxTurns": 100}}))


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "work").mkdir()
        self.s = config.Settings(registry=self.tmp / "projects.json", work_root=self.tmp / "work", github_owner="AdamHikl")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, data, mode=0o600):
        self.s.registry.write_text(json.dumps(data))
        self.s.registry.chmod(mode)

    def test_a_good_entry_and_its_defaults(self):
        self.write({"robot": {"repo": "AdamHikl/robot"}})
        p = config.load_registry(self.s)["robot"]
        self.assertEqual((p.branch, p.state_dir, p.level, p.limits, p.web, p.schedule, p.model, p.effort),
                         ("jorah/line", "project", 0, config.DEFAULT_LIMITS, False, [], None, None))
        self.assertEqual(p.work_dir, self.tmp / "work/robot")

    def test_optional_model_and_effort_in_registry(self):
        pc = contract.load(CONTRACT)
        base = {"repo": "AdamHikl/robot", "workDir": str(self.tmp / "work/robot"), "branch": "jorah/line",
                "level": 0, "schedule": [], "limits": dict(config.DEFAULT_LIMITS), "paused": False}
        self.write({
            "a": {**base, "workDir": str(self.tmp / "work/a"), "model": "sonnet", "effort": "xhigh"},
            "b": {**base, "workDir": str(self.tmp / "work/b"), "model": "claude-haiku-5-5", "effort": "max"},
            "c": {**base, "workDir": str(self.tmp / "work/c"), "model": None, "effort": None},
            "bad-model": {**base, "workDir": str(self.tmp / "work/bad-model"), "model": "gpt-4"},
            "bad-model-bool": {**base, "workDir": str(self.tmp / "work/bad-model-bool"), "model": True},
            "bad-effort": {**base, "workDir": str(self.tmp / "work/bad-effort"), "effort": "turbo"},
            "bad-effort-int": {**base, "workDir": str(self.tmp / "work/bad-effort-int"), "effort": 2},
        })
        for checker in (None, pc):
            projects = config.load_registry(self.s, checker)
            self.assertEqual((projects["a"].model, projects["a"].effort), ("sonnet", "xhigh"))
            self.assertEqual((projects["b"].model, projects["b"].effort), ("claude-haiku-5-5", "max"))
            self.assertEqual((projects["c"].model, projects["c"].effort), (None, None))
            for bad_name in ("bad-model", "bad-model-bool", "bad-effort", "bad-effort-int"):
                self.assertIsInstance(projects[bad_name], config.ConfigError, (checker is not None, bad_name))

    def test_runner_json_quota_and_backoff_settings(self):
        runner_file = self.tmp / "runner.json"
        self.s.runner_file = runner_file
        runner_file.write_text(json.dumps({
            "githubAppId": "12345",
            "githubOwner": "AdamHikl",
            "weeklySoft": 0.7,
            "tightModel": "haiku",
            "tightEffort": "low",
            "usageBackoffMinutes": 20,
        }))
        loaded = config.load_runner_file(config.Settings(runner_file=runner_file))
        self.assertEqual(loaded.weekly_soft, 0.7)
        self.assertEqual(loaded.tight_model, "haiku")
        self.assertEqual(loaded.tight_effort, "low")
        self.assertEqual(loaded.usage_backoff_minutes, 20)
        for bad in ({"weeklySoft": 1.2}, {"weeklySoft": True}, {"tightModel": "gpt-4"},
                    {"tightEffort": "turbo"}, {"usageBackoffMinutes": 0}, {"usageBackoffMinutes": True}):
            runner_file.write_text(json.dumps(bad))
            with self.assertRaises(config.ConfigError, msg=bad):
                config.load_runner_file(config.Settings(runner_file=runner_file))

    def test_bad_entries_are_refused_one_by_one(self):
        bad = {
            "a": {"repo": "AdamHikl/a", "limits": {"runsPerDay": 9}},
            "b": {"repo": "AdamHikl/b", "workDir": "/home/jorah/.ssh"},
            "c": {"repo": "AdamHikl/c", "branch": "main"},
            "d": {"repo": "someone/d"},
            "e": {"repo": "AdamHikl/e", "stateDir": "../x"},
            "f": {"repo": "AdamHikl/f", "schedule": ["25:00"]},
            "g": {"repo": "AdamHikl/g", "level": 3},
            "h": {"repo": "AdamHikl/h", "limits": {"maxTurns": 501}},
            "Upper": {"repo": "AdamHikl/upper"},
        }
        self.write({**bad, "ok": {"repo": "AdamHikl/ok"}})
        projects = config.load_registry(self.s)
        for name in bad:
            self.assertIsInstance(projects[name], config.ConfigError, name)
        self.assertIsInstance(projects["ok"], config.Project)

    def test_a_registry_others_can_read_is_refused(self):
        self.write({"robot": {"repo": "AdamHikl/robot"}}, mode=0o644)
        with self.assertRaises(config.ConfigError):
            config.load_registry(self.s)


class PathTest(unittest.TestCase):
    def test_links_and_escapes_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            (root / "project").mkdir(parents=True)
            os.symlink("/etc", root / "project/link")
            for rel in ("../x", "/etc/passwd", "project/link/passwd", "project/link"):
                with self.assertRaises(fsio.Unsafe, msg=rel):
                    fsio.read_bytes(root, rel)
            fsio.write_bytes(root, "project/new/deep.txt", b"ok")
            self.assertEqual(fsio.read_bytes(root, "project/new/deep.txt"), b"ok")
            self.assertIsNone(fsio.read_bytes(root, "project/missing.yaml"))

    def test_yaml_keeps_dates_as_text(self):
        doc = fsio.parse_yaml(b"created: 2026-11-16\nat: 2026-11-16T10:00:00+01:00\n")
        self.assertEqual(doc, {"created": "2026-11-16", "at": "2026-11-16T10:00:00+01:00"})
        self.assertEqual(fsio.parse_yaml(fsio.dump_yaml(doc)), doc)
        with self.assertRaises(ValueError):
            fsio.parse_yaml(b"a: [unclosed\n")
        with self.assertRaises(ValueError):
            fsio.parse_yaml(b"!!python/object/apply:os.system ['true']\n")


class ProjectPermissionsTest(unittest.TestCase):
    """scripts/pc/setup-project-permissions.sh: the settings it writes, from its own Python part."""

    def test_four_files_and_only_the_normal_runs_deny_the_charter(self):
        script = (REPO_ROOT / "scripts/pc/setup-project-permissions.sh").read_text()
        code = script.split("<<'PY'\n", 1)[1].rsplit("\nPY\n", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.run([sys.executable, "-I", "-", tmp], input=code, text=True, capture_output=True, check=False,
                                 env={"HOME_DIR": "/home/jorah", "UID_NUM": "1001", "PACKAGES": "1", "EGRESS": "1", "EGRESS_PORT": "43232",
                                      "SKILLS": "/home/jorah/.jorah-skills", "PATH": os.environ["PATH"]})
            self.assertEqual(out.returncode, 0, out.stderr)
            files = {name: json.loads((Path(tmp) / name).read_text()) for name in (
                "project-settings.json", "project-settings-web.json", "project-settings-setup.json", "project-settings-setup-web.json")}
            self.assertEqual(len(out.stdout.splitlines()), 4)
        charter = "Edit(//home/jorah/work/*/project/CHARTER.md)"
        intake = "Edit(//home/jorah/work/*/project/intake.md)"
        for name, data in files.items():
            rules = data["permissions"]["deny"]
            self.assertEqual(charter in rules, "setup" not in name, name)
            self.assertIn(intake, rules, name)
            self.assertFalse([r for r in rules if r.startswith("Write(")], name)  # only Edit rules match file permissions
            self.assertEqual("WebFetch" in rules, not name.endswith("-web.json"), name)
            self.assertTrue(data["sandbox"]["failIfUnavailable"])
            # ADR 0018: nothing leaves the box except through the egress proxy.
            self.assertEqual(data["sandbox"]["network"], {"allowedDomains": [], "strictAllowlist": True, "httpProxyPort": 43232}, name)
        for web in (False, True):
            normal = files["project-settings-web.json" if web else "project-settings.json"]
            setup = files["project-settings-setup-web.json" if web else "project-settings-setup.json"]
            normal["permissions"]["deny"].remove(charter)
            self.assertEqual(normal, setup)  # nothing else differs

    def test_each_pinned_skill_is_allowed_by_name_and_its_folder_is_a_working_directory(self):
        # Measured 2026-12-05: a run couldn't call a skill (no prompt to answer) or read its SKILL.md
        # (blockReadsOutsideWorkingDirectories beats a Read allow).
        script = (REPO_ROOT / "scripts/pc/setup-project-permissions.sh").read_text()
        code = script.split("<<'PY'\n", 1)[1].rsplit("\nPY\n", 1)[0]
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as skills:
            for name in ("animate", "playwright-cli", "design-taste-frontend", "bad name"):
                (Path(skills) / "skills" / name).mkdir(parents=True)
            (Path(skills) / "skills" / "stray.md").write_text("not a skill\n")
            base = {"HOME_DIR": "/home/jorah", "UID_NUM": "1001", "PACKAGES": "1", "EGRESS_PORT": "43232",
                    "SKILLS": skills, "PATH": os.environ["PATH"]}
            out = subprocess.run([sys.executable, "-I", "-", tmp], input=code, text=True, capture_output=True, check=False,
                                 env={**base, "EGRESS": "1"})
            self.assertEqual(out.returncode, 0, out.stderr)
            data = json.loads((Path(tmp) / "project-settings.json").read_text())
            allow = data["permissions"]["allow"]
            self.assertEqual([r for r in allow if r.startswith("Skill")],
                             ["Skill(animate)", "Skill(design-taste-frontend)", "Skill(playwright-cli)"])
            self.assertNotIn("Skill", data["permissions"]["deny"])
            self.assertIn(skills, data["permissions"]["additionalDirectories"])
            self.assertIn(skills, data["sandbox"]["filesystem"]["denyWrite"])
            out = subprocess.run([sys.executable, "-I", "-", tmp], input=code, text=True, capture_output=True, check=False,
                                 env={**base, "EGRESS": "0"})
            self.assertEqual(out.returncode, 0, out.stderr)
            data = json.loads((Path(tmp) / "project-settings.json").read_text())
            self.assertFalse([r for r in data["permissions"]["allow"] if r.startswith("Skill")])
            self.assertNotIn(skills, data["permissions"]["additionalDirectories"])


@unittest.skipUnless(shutil.which("node"), "node isn't installed")
class SyncCliTest(unittest.TestCase):
    """plugins/jorah-github/bin/jorah-github-sync.mjs against a stand-in GitHub API and a bare repo."""

    def test_it_syncs_into_the_mirror_and_prints_only_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            seed = tmp / "seed"
            seed.mkdir()
            git(seed, "init", "-q", "-b", "main")
            (seed / "a.txt").write_text("a\n")
            git(seed, "add", "-A")
            git(seed, "commit", "-qm", "a")
            git(tmp, "clone", "-q", "--bare", str(seed), str(tmp / "gh/AdamHikl/robot.git"))
            harness = tmp / "harness.mjs"
            cli = (REPO_ROOT / "plugins/jorah-github/bin/jorah-github-sync.mjs").as_uri()
            harness.write_text(textwrap.dedent(f"""\
                import {{ generateKeyPairSync }} from "node:crypto";
                import {{ writeFileSync }} from "node:fs";
                import {{ main }} from "{cli}";
                const key = generateKeyPairSync("rsa", {{ modulusLength: 2048 }}).privateKey.export({{ type: "pkcs8", format: "pem" }});
                writeFileSync(process.argv[2], key, {{ mode: 0o600 }});
                const calls = [];
                const fetchImpl = async (url, init = {{}}) => {{
                  calls.push(`${{init.method ?? "GET"}} ${{url}}`);
                  const body = url.endsWith("/installation") ? {{ id: 7 }} : {{ token: "ghs_standin", expires_at: new Date(Date.now() + 3600e3).toISOString() }};
                  return {{ ok: true, status: 200, json: async () => body }};
                }};
                const argv = process.argv.slice(3);
                const lines = [];
                const code = await main(argv, {{ fetchImpl, remoteBase: "file://{tmp}/gh/", write: (l) => lines.push(l) }});
                const bad = await main(["--project", "robot"], {{ fetchImpl, write: (l) => lines.push(l) }});
                console.log(JSON.stringify({{ code, bad, lines, calls }}));
            """))
            mirrors = tmp / "mirrors"
            out = subprocess.run(["node", str(harness), str(tmp / "app.pem"), "--project", "robot", "--repo", "AdamHikl/robot",
                                  "--app-id", "5686503", "--owner", "AdamHikl", "--key-file", str(tmp / "app.pem"), "--mirror-dir", str(mirrors)],
                                 capture_output=True, text=True, timeout=60, check=False)
            self.assertEqual(out.returncode, 0, out.stderr)
            got = json.loads(out.stdout.strip().splitlines()[-1])
            self.assertEqual(got["code"], 0)
            first = json.loads(got["lines"][0])
            self.assertEqual((first["ok"], first["defaultBranch"], first["branches"], first["repo"]), (True, "main", 1, "AdamHikl/robot"))
            self.assertNotIn("ghs_standin", out.stdout)
            self.assertEqual(got["calls"][1], "POST https://api.github.com/app/installations/7/access_tokens")
            self.assertEqual(got["bad"], 1)
            self.assertFalse(json.loads(got["lines"][1])["ok"])
            refs = subprocess.run(["git", "--git-dir", str(mirrors / "robot.git"), "for-each-ref", "--format=%(refname)"], capture_output=True, text=True, check=True).stdout
            self.assertIn("refs/remotes/github/main", refs)
            self.assertEqual(subprocess.run(["git", "--git-dir", str(mirrors / "robot.git"), "config", "jorah.defaultBranch"], capture_output=True, text=True).stdout.strip(), "main")

    def test_clone_makes_the_work_folder_from_the_mirror_under_the_project_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            seed = tmp / "seed"
            seed.mkdir()
            git(seed, "init", "-q", "-b", "trunk")
            (seed / "a.txt").write_text("a\n")
            git(seed, "add", "-A")
            git(seed, "commit", "-qm", "a")
            git(tmp, "clone", "-q", "--bare", str(seed), str(tmp / "gh/AdamHikl/Robot.git"))
            harness = tmp / "harness.mjs"
            cli = (REPO_ROOT / "plugins/jorah-github/bin/jorah-github-sync.mjs").as_uri()
            harness.write_text(textwrap.dedent(f"""\
                import {{ generateKeyPairSync }} from "node:crypto";
                import {{ writeFileSync }} from "node:fs";
                import {{ main }} from "{cli}";
                const key = generateKeyPairSync("rsa", {{ modulusLength: 2048 }}).privateKey.export({{ type: "pkcs8", format: "pem" }});
                writeFileSync(process.argv[2], key, {{ mode: 0o600 }});
                const fetchImpl = async (url) => {{
                  const body = url.endsWith("/installation") ? {{ id: 7 }}
                    : url.endsWith("/repos/AdamHikl/Robot") ? {{ name: "Robot", default_branch: "trunk" }}
                    : {{ token: "ghs_standin", expires_at: new Date(Date.now() + 3600e3).toISOString() }};
                  return {{ ok: true, status: 200, json: async () => body }};
                }};
                const lines = [];
                const argv = process.argv.slice(3);
                const first = await main(argv, {{ fetchImpl, remoteBase: "file://{tmp}/gh/", write: (l) => lines.push(l) }});
                const again = await main(argv, {{ fetchImpl, remoteBase: "file://{tmp}/gh/", write: (l) => lines.push(l) }});
                const unknown = await main(["fetch", "--project", "robot"], {{ fetchImpl, write: (l) => lines.push(l) }});
                console.log(JSON.stringify({{ first, again, unknown, lines }}));
            """))
            work = tmp / "work"
            mirrors = tmp / "mirrors"
            out = subprocess.run(["node", str(harness), str(tmp / "app.pem"), "clone", "--project", "robot", "--repo", "AdamHikl/Robot",
                                  "--app-id", "5686503", "--owner", "AdamHikl", "--key-file", str(tmp / "app.pem"),
                                  "--mirror-dir", str(mirrors), "--work-dir", str(work)],
                                 capture_output=True, text=True, timeout=60, check=False)
            self.assertEqual(out.returncode, 0, out.stderr)
            got = json.loads(out.stdout.strip().splitlines()[-1])
            self.assertEqual((got["first"], got["again"], got["unknown"]), (0, 1, 1))
            done = json.loads(got["lines"][0])
            self.assertEqual((done["path"], done["branch"], done["defaultBranch"]), (str(work / "robot"), "trunk", "trunk"))
            self.assertIn("already exists", json.loads(got["lines"][1])["error"])
            self.assertIn("unknown action", json.loads(got["lines"][2])["error"])
            self.assertNotIn("ghs_standin", out.stdout)
            self.assertEqual(git(work / "robot", "remote", "get-url", "github").stdout.strip(), str(mirrors / "robot.git"))
            self.assertEqual(git(work / "robot", "symbolic-ref", "--short", "HEAD").stdout.strip(), "trunk")
            self.assertIn("/.mcp.json", (work / "robot/.git/info/exclude").read_text())

    def test_a_repo_of_another_owner_is_refused(self):
        out = subprocess.run(["node", str(REPO_ROOT / "plugins/jorah-github/bin/jorah-github-sync.mjs"), "--project", "x", "--repo", "someone/x",
                              "--app-id", "1", "--owner", "AdamHikl"], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(out.returncode, 1)
        self.assertIn("isn't AdamHikl's", json.loads(out.stdout)["error"])


if __name__ == "__main__":
    unittest.main()


class LeftoverCommitTest(unittest.TestCase):
    """gitsafe.Repo.commit_leftovers on a plain repo."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "repo"
        git(self.tmp, "init", "-q", "-b", "main", str(self.path))
        (self.path / ".gitignore").write_text("secret.env\n")
        (self.path / "kept.txt").write_text("1\n")
        git(self.path, "add", "-A")
        git(self.path, "commit", "-q", "-m", "start")
        self.repo = gitsafe.Repo(self.path, home=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, text="x\n"):
        (self.path / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.path / rel).write_text(text)

    def test_junk_and_ignored_files_the_job_staged_itself_come_out(self):
        self.write("node_modules/a/index.js")
        self.write("secret.env")
        self.write("src/new.py")
        self.write("[weird]*name.txt")
        git(self.path, "add", "-f", "node_modules", "secret.env")
        (self.path / "kept.txt").write_text("2\n")
        left = self.repo.commit_leftovers("leftovers")
        self.assertIsNotNone(left.sha)
        files = sorted(git(self.path, "show", "--name-only", "--format=", "HEAD").stdout.split("\n"))
        self.assertEqual([f for f in files if f], ["[weird]*name.txt", "kept.txt", "src/new.py"])
        self.assertEqual(left.junk, 2)
        self.assertEqual(left.junk_dirs, ["node_modules", "secret.env"])
        self.assertFalse(self.repo.dirty())  # only junk and ignored files are left
        self.assertTrue((self.path / "secret.env").exists())

    def test_over_the_cap_nothing_is_committed_or_staged(self):
        head = self.repo.head()
        for i in range(4):
            self.write(f"gen/{i}.txt")
        git(self.path, "add", "gen/0.txt")
        left = self.repo.commit_leftovers("leftovers", max_files=3)
        self.assertTrue(left.refused)
        self.assertIsNone(left.sha)
        self.assertEqual(left.files, 4)
        self.assertEqual(self.repo.head(), head)
        self.assertEqual(git(self.path, "diff", "--cached", "--name-only").stdout, "")
        self.assertTrue(self.repo.dirty())

    def test_commit_all_skips_junk_too(self):
        self.write("web/dist/app.js")
        self.write("web/src/app.ts")
        self.assertIsNotNone(self.repo.commit_all("runner"))
        self.assertEqual(git(self.path, "show", "--name-only", "--format=", "HEAD").stdout.split(), ["web/src/app.ts"])

    def test_junk_dir(self):
        self.assertEqual(gitsafe.junk_dir("backend/node_modules/x/y.js"), "backend/node_modules")
        self.assertEqual(gitsafe.junk_dir("a/b.pyc"), "a/b.pyc")
        self.assertEqual(gitsafe.junk_dir("pkg.egg-info/PKG-INFO"), "pkg.egg-info")
        self.assertIsNone(gitsafe.junk_dir("src/build.py"))
        self.assertIsNone(gitsafe.junk_dir("docs/dist"))  # a file named dist, not a folder
