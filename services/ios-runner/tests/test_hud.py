"""HUD routes (ADR 0019, layer 3) with stand-ins for swift, sandbox-exec,
PlistBuddy, codesign and security. Real git runs against throwaway
repositories. The sandbox itself is not exercised here: the stand-in only
checks the argv and runs the rest (the real profile is UNMEASURED)."""

import base64
import json
import os
import plistlib
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_runner import Case, git  # noqa: E402
from ios_runner import hud as hudmod  # noqa: E402
from ios_runner.config import ConfigError, load_config  # noqa: E402
from ios_runner.core import ApiError, Runner, StepFailed, tree_digest  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4

# swift, sandbox-exec, PlistBuddy and security. Records argv and a few env values.
HUD_STUB = r'''#!{python}
import json, os, plistlib, sys
from pathlib import Path
here = Path(__file__).resolve().parent
tool = Path(sys.argv[0]).name
args = sys.argv[1:]
keep = ("HOME", "TMPDIR", "JORAH_HUD_DEMO", "JORAH_HUD_SNAPSHOT", "JORAH_HUD_SNAPSHOT_PANEL")
with open(here / "calls.jsonl", "a") as f:
    f.write(json.dumps({"argv": [tool] + args, "cwd": os.getcwd(), "env": {k: os.environ.get(k) for k in keep}}) + "\n")
mode = json.loads((here / "behaviour.json").read_text()).get(tool if tool != "swift" else "swift-" + args[0], "ok")
if tool == "sandbox-exec":
    rest = list(args)
    while rest and rest[0] in ("-f", "-D"):
        rest = rest[2:]
    os.execvp(rest[0], rest)
elif tool == "swift":
    if mode == "fail":
        print("error: cannot find 'x' in scope")
        sys.exit(1)
    if args[0] == "build" and mode != "nobinary":
        scratch = Path(args[args.index("--scratch-path") + 1])
        out = scratch / "arm64-apple-macosx" / "release"
        out.mkdir(parents=True, exist_ok=True)
        exe = out / "JorahHUD"
        exe.write_text(APP.replace("{python}", sys.executable).replace("{stubs}", str(here)))
        exe.chmod(0o755)
        (scratch / "release").symlink_to(out)
elif tool == "PlistBuddy":
    command, plist = args[1], Path(args[2])
    data = plistlib.loads(plist.read_bytes())
    key = command.split(":", 1)[1].split(" ")[0]
    if command.startswith("Delete"):
        if key not in data:
            sys.exit(1)
        del data[key]
    else:
        data[key] = command.split(" ")[-1]
    plist.write_bytes(plistlib.dumps(data))
elif tool == "security":
    print('  1) ' + "AB" * 20 + ' "Apple Development: Someone (ABCDE12345)"')
'''

# The fake JorahHUD: in snapshot mode it writes PNGs and snapshot.json.
APP = r"""#!{python}
import json, os
from pathlib import Path
mode = json.loads(Path("{stubs}/behaviour.json").read_text()).get("app", "ok")
shot = Path(os.environ["JORAH_HUD_SNAPSHOT"])
panel = os.environ["JORAH_HUD_SNAPSHOT_PANEL"]
names = ["main", "approvals"] if panel == "all" else [panel]
png = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4
if mode == "nothing":
    raise SystemExit(0)
for n in names:
    (shot / (n + ".png")).write_bytes(png if mode != "notpng" else b"junk")
rows = [{"name": n, "file": n + ".png"} for n in names]
if mode == "wrongfile":
    rows[0]["file"] = "../evil.png"
skipped = [{"name": "pc", "reason": "no such view in this build"}] if panel == "all" else []
text = "{not json" if mode == "badjson" else json.dumps({"schema": 1, "panels": rows, "skipped": skipped})
(shot / "snapshot.json").write_text(text)
"""

INFO_PLIST = plistlib.dumps({"CFBundleIdentifier": "dev.jorah.hud", "CFBundleExecutable": "JorahHUD"})
APPROVALS = "clients/mac-hud/Sources/HUDCore/Approvals.swift"
NOTE = "clients/mac-hud/Sources/JorahHUD/Views/Note.swift"


class HudCase(Case):
    def setUp(self):
        super().setUp()
        for tool in ("swift", "sandbox-exec", "PlistBuddy", "security"):
            path = self.stubs / tool
            path.write_text(HUD_STUB.replace("APP.replace", repr(APP) + ".replace").replace("{python}", sys.executable))
            path.chmod(0o755)

        seed = self.hud_seed = self.tmp / "hud-seed"
        seed.mkdir()
        git("init", "-q", "-b", "main", cwd=seed)
        git("config", "user.email", "t@example.invalid", cwd=seed)
        git("config", "user.name", "t", cwd=seed)
        files = {
            "clients/mac-hud/Package.swift": "// swift-tools-version:5.9\n",
            "clients/mac-hud/Info.plist": INFO_PLIST.decode(),
            APPROVALS: "// approvals\n",
            "clients/mac-hud/Sources/JorahHUD/App.swift": "// app\n",
            NOTE: "// note\n",
            "scripts/pc/jorah-power.sh": "#!/bin/sh\n",
            "scripts/pc/jorah-brain.sh": "#!/bin/sh\n",
            "clients/mac-hud/scripts/hud-swap.sh": "#!/bin/bash\n",
            "docs/README.md": "Process in prose is not a flag outside the app paths.\n",
        }
        for rel, text in files.items():
            (seed / rel).parent.mkdir(parents=True, exist_ok=True)
            (seed / rel).write_text(text)
        self.c1 = self.commit("one")
        self.c2 = self.commit("approvals change", {APPROVALS: "// approvals v2\n"})
        self.c3 = self.commit("harmless view change", {NOTE: "// note v2\n"})
        git("switch", "-q", "-c", "jorah/hud-ok", cwd=seed)
        self.ok_sha = self.commit("branch view", {NOTE: "// branch note\n"})
        git("switch", "-q", "-c", "jorah/hud-pkg", "main", cwd=seed)
        self.commit("pkg", {"clients/mac-hud/Package.swift": "// swift-tools-version:5.9\n// changed\n"})
        git("switch", "-q", "-c", "jorah/hud-ver", "main", cwd=seed)
        self.commit("pkg ver", {"clients/mac-hud/Package@swift-6.0.swift": "// other manifest\n"})
        git("switch", "-q", "main", cwd=seed)
        self.hud_origin = self.tmp / "hud-origin.git"
        git("clone", "-q", "--bare", str(seed), str(self.hud_origin), cwd=self.tmp)
        self.hud_clone = self.tmp / "hud-clone"
        git("clone", "-q", str(self.hud_origin), str(self.hud_clone), cwd=self.tmp)

        self.protected = self.tmp / "admin" / "hud-protected-paths.json"
        self.protected.parent.mkdir()
        self.write_protected({"schema": 1, "paths": ["clients/mac-hud/Sources/HUDCore/Approvals.swift",
                                                     "clients/mac-hud/Package*.swift"],
                              "capabilityPatterns": [r"\bProcess\b"]})
        self.installed = self.tmp / "shared" / "jorah-hud-installed.json"
        self.installed.parent.mkdir()
        self.config["hud"] = {"repo": "AdamHikl/jorah", "path": str(self.hud_clone), "branchCardless": False,
                              "signedOff": [], "protectedPathsFile": str(self.protected),
                              "installedFile": str(self.installed)}
        self.config["timeouts"] = {"build": 30, "git": 30}
        self.write_config()

    def commit(self, message, changes=None):
        for rel, text in (changes or {}).items():
            (self.hud_seed / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.hud_seed / rel).write_text(text)
        git("add", ".", cwd=self.hud_seed)
        git("commit", "-q", "-m", message, cwd=self.hud_seed)
        return git("rev-parse", "HEAD", cwd=self.hud_seed)

    def push_main(self, message, changes):
        sha = self.commit(message, changes)
        git("push", "-q", str(self.hud_origin), "main", cwd=self.hud_seed)
        return sha

    def write_protected(self, data, mode=0o644):
        self.protected.write_text(json.dumps(data))
        self.protected.chmod(mode)

    def write_installed(self, commit, mode=0o644):
        self.installed.write_text(json.dumps({"schema": 1, "commit": commit}))
        self.installed.chmod(mode)

    def hud_build(self, ref="main", **extra):
        return self.call("hud-build", {"ref": ref, **extra})

    def built(self, ref="main"):
        out = self.hud_build(ref)
        self.assertTrue(out["ok"], out)
        return out["run"]

    def runner(self):
        return Runner(load_config(self.config_path), background=False)

    def stage_in_process(self, build_id):
        """Stage with the installed file treated as Adam's (another user), as live."""
        real = hudmod.read_installed

        def as_adam(path):
            with mock.patch("ios_runner.hud.runner_uid", return_value=99999):
                return real(path)

        with mock.patch("ios_runner.hud.read_installed", as_adam):
            return self.runner().dispatch("hud-stage", {"build_run_id": build_id})


class Helpers(HudCase):
    def test_ref_validation(self):
        for ok in ("main", "jorah/hud-ok", "jorah/hud-a-1"):
            self.assertEqual(hudmod.check_hud_ref(ok), ok)
        for bad in ("master", "jorah/task-1", "jorah/hud-", "jorah/hud-Up", "jorah/hud-a/b", "jorah/hud-a..b",
                    "-main", "jorah/hud-a\n", None, 1, "jorah/hud-" + "a" * 60, "refs/heads/main"):
            with self.assertRaises(ApiError, msg=bad):
                hudmod.check_hud_ref(bad)

    def test_glob_rules(self):
        cases = [("clients/mac-hud/Gateway/", "clients/mac-hud/Gateway/a/b.swift", True),
                 ("clients/mac-hud/Package*.swift", "clients/mac-hud/Package@swift-6.0.swift", True),
                 ("clients/mac-hud/Package*.swift", "clients/mac-hud/sub/Package.swift", False),
                 ("**/Info.plist", "clients/mac-hud/Info.plist", True),
                 ("justfile", "justfile.bak", False),
                 ("a/*.swift", "a/b/c.swift", False)]
        for pattern, path, expected in cases:
            self.assertEqual(bool(hudmod.glob_regex(pattern).match(path)), expected, (pattern, path))

    def test_read_installed_fails_closed(self):
        sha = "a" * 40
        with mock.patch("ios_runner.hud.runner_uid", return_value=99999):
            self.assertIsNone(hudmod.read_installed(self.installed))  # missing
            self.write_installed(sha)
            self.assertEqual(hudmod.read_installed(self.installed), sha)
            self.write_installed(sha, 0o666)
            self.assertIsNone(hudmod.read_installed(self.installed))  # others can write
            self.installed.write_text('{"schema": 2, "commit": "%s"}' % sha)
            self.installed.chmod(0o644)
            self.assertIsNone(hudmod.read_installed(self.installed))
            self.installed.write_text('{"schema": 1, "commit": "main"}')
            self.assertIsNone(hudmod.read_installed(self.installed))
            self.installed.unlink()
            self.installed.symlink_to(self.protected)
            self.assertIsNone(hudmod.read_installed(self.installed))  # not a plain file
            self.installed.unlink()
        self.write_installed(sha)
        self.assertIsNone(hudmod.read_installed(self.installed))  # owned by the runner's own user

    def test_read_protected_refuses_odd_files(self):
        good = {"schema": 1, "paths": ["a/"], "capabilityPatterns": ["x"]}
        self.write_protected(good)
        self.assertEqual(len(hudmod.read_protected(self.protected)["paths"]), 1)
        self.write_protected({**good, "_comment": "why"})
        self.assertEqual(len(hudmod.read_protected(self.protected)["paths"]), 1)
        for data, mode in ((good, 0o666), ({**good, "extra": 1}, 0o644), ({**good, "_comment": 1}, 0o644), ({**good, "paths": []}, 0o644),
                           ({**good, "capabilityPatterns": ["("]}, 0o644), ({**good, "schema": 2}, 0o644)):
            self.write_protected(data, mode)
            with self.assertRaises(StepFailed) as e:
                hudmod.read_protected(self.protected)
            self.assertEqual(e.exception.code, "PROTECTED_LIST_UNAVAILABLE")
        self.protected.unlink()
        with self.assertRaises(StepFailed):
            hudmod.read_protected(self.protected)
        self.write_protected(good)
        with mock.patch("ios_runner.hud.runner_uid", return_value=99999):  # someone else's file
            with self.assertRaises(StepFailed):
                hudmod.read_protected(self.protected)

    def test_repo_list_loads(self):
        data = json.loads((HERE.parents[2] / "config" / "hud-protected-paths.json").read_text())
        self.assertEqual(set(data), {"schema", "_comment", "paths", "capabilityPatterns"})
        self.protected.write_text(json.dumps(data))
        loaded = hudmod.read_protected(self.protected)
        names = [p for p, rx in loaded["paths"] if rx.match(APPROVALS)]
        self.assertEqual(names, [APPROVALS])


class Allowlist(HudCase):
    def test_hud_disabled_without_an_entry(self):
        del self.config["hud"]
        self.write_config()
        for verb, body in (("hud-sync", {}), ("hud-build", {"ref": "main"}),
                           ("hud-stage", {"build_run_id": "20261206T000000Z-hud-abcdef"})):
            self.assertEqual(self.code(self.call(verb, body)), "HUD_DISABLED", verb)

    def test_hud_keys_are_fixed(self):
        original = dict(self.config["hud"])
        load_config(self.config_path)
        for mutate in (lambda h: h.update(prepare="x"), lambda h: h.update(signedOff=["abc"]),
                       lambda h: h.update(protectedPathsFile=str(self.hud_clone / "list.json")),
                       lambda h: h.update(signIdentity="ab" * 20), lambda h: h.update(path="relative"),
                       lambda h: h.update(branchCardless="yes")):
            hud = dict(original)
            mutate(hud)
            self.config["hud"] = hud
            self.write_config()
            with self.assertRaises(ConfigError):
                load_config(self.config_path)

    def test_unknown_fields_are_refused(self):
        self.assertEqual(self.code(self.call("hud-build", {"ref": "main", "scheme": "x"})), "BAD_ARGUMENT")
        self.assertEqual(self.code(self.call("hud-build", {"ref": "jorah/task-1"})), "BAD_ARGUMENT")
        self.assertEqual(self.code(self.call("hud-build", {"ref": "main", "commit": "abc"})), "BAD_ARGUMENT")
        self.assertEqual(self.calls(), [])


class Build(HudCase):
    def test_sync_reports_ancestry_and_package(self):
        out = self.call("hud-sync", {"ref": "jorah/hud-ok"})
        self.assertTrue(out["ok"], out)
        self.assertEqual((out["commit"], out["main_commit"], out["on_main"], out["package_matches_main"],
                          out["branch_cardless"]), (self.ok_sha, self.c3, False, True, False))
        main = self.call("hud-sync", {})
        self.assertEqual((main["ref"], main["commit"], main["on_main"]), ("main", self.c3, True))
        self.assertEqual(self.code(self.call("hud-sync", {"ref": "jorah/hud-missing"})), "REF_NOT_FOUND")

    def test_build_main_bundles_and_stamps_the_commit(self):
        run = self.built()
        self.assertEqual((run["state"], run["tier"], run["kind"], run["commit"], run["on_main"]),
                         ("succeeded", "build", "hud-build", self.c3, True))
        self.assertEqual(run["sandbox"], {"profile": "hud-sandbox.sb", "measured": False})
        app = Path(run["artifact"]["path"])
        self.assertEqual(run["artifact"]["sha256"], tree_digest(app)[1])
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        self.assertEqual((info["JorahCommit"], info["CFBundleIdentifier"]), (self.c3, "dev.jorah.hud"))
        for name in ("jorah-power.sh", "jorah-brain.sh", "hud-swap.sh"):
            self.assertTrue(os.access(app / "Contents" / "Resources" / name, os.X_OK))
        sandbox = self.calls("sandbox-exec")[0]["argv"]
        self.assertEqual(sandbox[1:3], ["-f", str(hudmod.SANDBOX_PROFILE)])
        work = next(a[5:] for a in sandbox if a.startswith("WORK="))
        swift = self.calls("swift")[0]
        self.assertEqual(swift["argv"][1:4], ["build", "-c", "release"])
        self.assertIn("--disable-sandbox", swift["argv"])
        self.assertTrue(swift["env"]["HOME"].startswith(work) and swift["env"]["TMPDIR"].startswith(work))
        for flag in ("--scratch-path", "--cache-path", "--config-path", "--security-path"):
            self.assertTrue(swift["argv"][swift["argv"].index(flag) + 1].startswith(work), flag)
        self.assertFalse(list(self.handoff.glob("hud")))  # a build never writes to the handoff folder

    def test_branch_build_records_ref_and_not_on_main(self):
        run = self.built("jorah/hud-ok")
        self.assertEqual((run["commit"], run["ref"], run["on_main"]), (self.ok_sha, "jorah/hud-ok", False))

    def test_a_changed_package_is_refused_before_anything_runs(self):
        for ref in ("jorah/hud-pkg", "jorah/hud-ver"):
            self.assertEqual(self.code(self.hud_build(ref)), "PACKAGE_CHANGED", ref)
        self.assertEqual(self.calls(), [])

    def test_ref_moved_since_sync(self):
        out = self.hud_build("jorah/hud-ok", commit=self.c3)
        self.assertEqual(self.code(out), "REF_MOVED")
        self.assertTrue(self.hud_build("jorah/hud-ok", commit=self.ok_sha)["ok"])

    def test_build_failure_and_missing_binary(self):
        self.behave(swift_build="fail")
        out = self.hud_build()
        self.assertEqual((self.code(out), out["run"]["state"], out["run"]["tier"]), ("BUILD_FAILED", "failed", "none"))
        self.behave(swift_build="nobinary")
        self.assertEqual(self.code(self.hud_build()), "BUILD_FAILED")

    def test_hud_test_pass_and_fail(self):
        out = self.call("hud-test", {"ref": "jorah/hud-ok"})
        self.assertTrue(out["ok"], out)
        self.assertEqual((out["run"]["tier"], out["run"]["artifact"]), ("test", None))
        self.assertEqual(self.calls("swift")[0]["argv"][1], "test")
        self.behave(swift_test="fail")
        self.assertEqual(self.code(self.call("hud-test", {"ref": "main"})), "TEST_FAILED")


class Preview(HudCase):
    def test_preview_all_and_read_a_panel(self):
        build = self.built("jorah/hud-ok")
        out = self.call("hud-preview", {"build_run_id": build["run_id"], "panel": "all"})
        self.assertTrue(out["ok"], out)
        run = out["run"]
        self.assertEqual((run["tier"], run["ref"], run["on_main"]), ("preview", "jorah/hud-ok", False))
        art = run["artifact"]
        self.assertEqual([p["name"] for p in art["panels"]], ["main", "approvals"])
        self.assertEqual(art["skipped"], ["pc"])
        env = self.calls("sandbox-exec")[-1]["env"]
        self.assertEqual((env["JORAH_HUD_DEMO"], env["JORAH_HUD_SNAPSHOT_PANEL"]), ("1", "all"))
        self.assertTrue(env["JORAH_HUD_SNAPSHOT"].endswith("/work/snapshot"))
        page = self.call("hud-preview-read", {"run_id": run["run_id"], "panel": "approvals"})
        self.assertTrue(page["ok"], page)
        self.assertEqual((page["media_type"], page["eof"], base64.b64decode(page["data_base64"])),
                         ("image/png", True, PNG))
        self.assertEqual(self.code(self.call("hud-preview-read", {"run_id": run["run_id"], "panel": "pc"})),
                         "ARTIFACT_MISSING")
        self.assertEqual(self.code(self.call("hud-preview-read", {"run_id": run["run_id"], "panel": "all"})),
                         "BAD_ARGUMENT")

    def test_bad_snapshots_fail_the_preview(self):
        build = self.built()
        for mode in ("badjson", "wrongfile", "nothing", "notpng"):
            self.behave(app=mode)
            out = self.call("hud-preview", {"build_run_id": build["run_id"], "panel": "main"})
            self.assertEqual(self.code(out), "PREVIEW_FAILED", mode)

    def test_bad_panel_and_not_a_build(self):
        build = self.built()
        self.assertEqual(self.code(self.call("hud-preview", {"build_run_id": build["run_id"], "panel": "x"})),
                         "BAD_ARGUMENT")
        test = self.call("hud-test", {"ref": "main"})["run"]
        self.assertEqual(self.code(self.call("hud-preview", {"build_run_id": test["run_id"], "panel": "main"})),
                         "NOT_INSTALLABLE")


class Stage(HudCase):
    def test_branch_build_is_not_on_main(self):
        build = self.built("jorah/hud-ok")
        out = self.call("hud-stage", {"build_run_id": build["run_id"]})
        self.assertEqual(self.code(out), "NOT_ON_MAIN")
        self.assertFalse((self.handoff / "hud").exists())

    def test_unknown_installed_commit_counts_every_path_as_protected(self):
        build = self.built()
        for setup in (lambda: None, lambda: self.write_installed(self.c2)):  # missing; owned by the runner
            setup()
            out = self.call("hud-stage", {"build_run_id": build["run_id"]})
            self.assertEqual(self.code(out), "PROTECTED_CHANGE")
            self.assertEqual(out["run"]["protected"]["touched"][0], hudmod.UNKNOWN_BASE)
            self.assertIn(f"sudo scripts/mac/hud-signoff.sh {self.c3}", out["error"]["message"])
        self.assertFalse((self.handoff / "hud").exists())

    def test_signed_off_commit_stages_with_the_manifest(self):
        build = self.built()
        self.config["hud"]["signedOff"] = [self.c3]  # what hud-signoff.sh writes
        self.write_config()
        out = self.call("hud-stage", {"build_run_id": build["run_id"]})
        self.assertTrue(out["ok"], out)
        run = out["run"]
        self.assertEqual(run["tier"], "staged")
        folder = self.handoff / "hud" / run["run_id"]
        self.assertEqual(oct(folder.stat().st_mode & 0o777), "0o750")
        manifest = json.loads((folder / "manifest.json").read_text())
        self.assertEqual(set(manifest), {"schema", "runId", "commit", "subject", "baseCommit", "onMain",
                                         "executableSha256", "filesChanged", "protected", "stagedAt"})
        self.assertEqual((manifest["schema"], manifest["runId"], manifest["commit"], manifest["subject"],
                          manifest["baseCommit"], manifest["onMain"]),
                         (1, run["run_id"], self.c3, "harmless view change", None, True))
        exe = folder / "JorahHUD.app" / "Contents" / "MacOS" / "JorahHUD"
        self.assertEqual(manifest["executableSha256"], tree_digest(exe)[1])
        self.assertEqual(manifest["protected"]["signedOff"], True)
        self.assertIn(APPROVALS, manifest["protected"]["touched"])
        self.assertIn(NOTE, manifest["filesChanged"])
        sign = [c["argv"] for c in self.calls("codesign") if "--sign" in c["argv"]][0]
        self.assertEqual(sign[sign.index("--sign") + 1], "AB" * 20)
        self.assertEqual(run["artifact"]["executable_sha256"], manifest["executableSha256"])

    def test_harmless_change_since_the_installed_build_stages_unsigned(self):
        build = self.built()
        self.write_installed(self.c2)
        out = self.stage_in_process(build["run_id"])
        self.assertTrue(out["ok"], out)
        manifest = json.loads(Path(out["run"]["artifact"]["manifest"]).read_text())
        self.assertEqual((manifest["baseCommit"], manifest["filesChanged"], manifest["protected"]),
                         (self.c2, [NOTE], {"touched": [], "flagged": [], "signedOff": False}))

    def test_protected_path_since_the_installed_build_is_refused(self):
        build = self.built()
        self.write_installed(self.c1)
        out = self.stage_in_process(build["run_id"])
        self.assertEqual(self.code(out), "PROTECTED_CHANGE")
        self.assertEqual(out["run"]["protected"]["touched"], [APPROVALS])

    def test_installed_commit_not_in_the_clone_fails_closed(self):
        build = self.built()
        self.write_installed("e" * 40)
        out = self.stage_in_process(build["run_id"])
        self.assertEqual(out["run"]["protected"]["touched"][0], hudmod.UNKNOWN_BASE)

    def test_added_capability_line_is_flagged(self):
        c4 = self.push_main("spawn", {NOTE: "// note v2\nlet p = Process()\n",
                                      "docs/README.md": "Process again, outside the app.\n"})
        build = self.built()
        self.write_installed(self.c3)
        out = self.stage_in_process(build["run_id"])
        self.assertEqual(self.code(out), "PROTECTED_CHANGE")
        self.assertEqual(out["run"]["protected"], {"touched": [], "flagged": [f"{NOTE}: \\bProcess\\b"],
                                                   "signedOff": False})
        self.config["hud"]["signedOff"] = [c4]
        self.write_config()
        self.assertTrue(self.stage_in_process(build["run_id"])["ok"])

    def test_missing_or_bad_protected_list_refuses(self):
        build = self.built()
        self.write_installed(self.c2)
        self.protected.unlink()
        out = self.stage_in_process(build["run_id"])
        self.assertEqual(self.code(out), "PROTECTED_LIST_UNAVAILABLE")
        self.write_protected({"schema": 1, "paths": ["x"], "capabilityPatterns": []}, 0o666)
        self.assertEqual(self.code(self.stage_in_process(build["run_id"])), "PROTECTED_LIST_UNAVAILABLE")
        self.assertFalse((self.handoff / "hud").exists())

    def test_distribution_signature_is_refused(self):
        build = self.built()
        self.config["hud"]["signedOff"] = [self.c3]
        self.write_config()
        self.behave(codesign="distribution")
        self.assertEqual(self.code(self.call("hud-stage", {"build_run_id": build["run_id"]})), "SIGNING_FAILED")


if __name__ == "__main__":
    unittest.main()
