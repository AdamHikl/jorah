"""HUD verbs (ADR 0019, layer 3): build, test, preview and stage the Mac HUD.

The HUD is a SwiftPM app in the Jorah repo (clients/mac-hud), not an xcodebuild
project, so it has its own allowlist entry (`hud`) and its own routes. Every
field is fixed: a ref from a pattern, a run ID, a panel from an enum. Nothing
from a request reaches a command line, a path or the environment.

D8: branch code runs as jorah-build, so build, test and preview run the
exported tree under sandbox-exec with hud-sandbox.sb (no network, writes only
in the run's work folder). That sandbox is UNMEASURED: it has not been run
against a real swift build as jorah-build. Until it is, the plugin cards every
branch build, test and preview (hud.branchCardless stays false).

hud-stage is the only route that writes to the handoff folder. It needs a
commit on the runner's own fetch of origin/main, and refuses a change to a
protected path or a flagged capability unless Adam signed the SHA off with
sudo (hud.signedOff). The protected list is the admin-owned copy, never the
commit's own."""

from __future__ import annotations

import base64
import json
import os
import plistlib
import re
import shutil
import stat
import subprocess
import tarfile
import threading
import time
from pathlib import Path
from typing import List, Optional

from .config import HUD_REF_RE, ConfigError, load_config
from .core import (COMMIT_RE, RUN_ID_RE, ApiError, StepFailed, _fields, _int, _str, envelope, kill_group,
                   now_iso, tier_note, tree_digest, write_json)

PANELS = ("all", "main", "approvals", "pc", "usage", "studio", "teleprompter", "rooms")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_FILE_PAGE = 262144
MAX_PNG = 16 * 1024 * 1024
MAX_SNAPSHOT_JSON = 64 * 1024
MAX_INSTALLED_JSON = 4096
MAX_PROTECTED_JSON = 256 * 1024
MAX_DIFF = 32 * 1024 * 1024
MAX_FILES_LISTED = 500
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
BUNDLE_ID = "dev.jorah.hud"
EXECUTABLE = "JorahHUD"
PACKAGE_DIR = "clients/mac-hud"
PC_SCRIPTS = ("scripts/pc/jorah-power.sh", "scripts/pc/jorah-brain.sh")
# Copied into Contents/Resources. hud-swap.sh is what the update card runs (ADR 0019, D3 = B).
BUNDLED_SCRIPTS = PC_SCRIPTS + (PACKAGE_DIR + "/scripts/hud-swap.sh",)
# What goes into the app, so what the build reads and the capability check scans.
APP_PATHS = (PACKAGE_DIR,) + PC_SCRIPTS
SANDBOX_PROFILE = Path(__file__).resolve().parent / "hud-sandbox.sb"
UNKNOWN_BASE = "(installed commit unknown: every path counts as protected)"


def runner_uid() -> int:
    """The runner's own user (jorah-build). A function so tests can stand in another."""
    return os.getuid()


def check_hud_ref(ref) -> str:
    if ref == "main" or (isinstance(ref, str) and HUD_REF_RE.match(ref) and not ref.endswith("-")):
        return ref
    raise ApiError("BAD_ARGUMENT", "ref must be main or jorah/hud-<name> (a-z, 0-9, -).")


def glob_regex(pattern: str):
    """Protected-path globs: `**` crosses folders, `*` and `?` stay in one, a
    trailing `/` means everything under that folder."""
    if pattern.endswith("/"):
        pattern += "**"
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile("^" + out + "$")


def read_protected(path: Path) -> dict:
    """The admin-owned list: {"schema":1,"paths":[globs],"capabilityPatterns":[regexes]}, plus an optional
    "_comment" string.
    Anything odd refuses the stage."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_PROTECTED_JSON:
            raise ValueError("not a regular file of sane size")
        # The allowlist's own rule: root (installed by setup-jorah-build.sh) or, in tests, the runner's
        # user. Live, it sits in the root-owned /Library/Application Support/Jorah, where jorah-build
        # can't create or replace a file.
        if st.st_uid not in (0, runner_uid()) or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise ValueError("owner or mode")
        data = json.loads(path.read_text())
        keys = {"schema", "paths", "capabilityPatterns"}
        if not isinstance(data, dict) or not keys <= set(data) <= keys | {"_comment"} \
                or data["schema"] != 1 or not isinstance(data.get("_comment", ""), str):
            raise ValueError("shape")
        paths, caps = data["paths"], data["capabilityPatterns"]
        if not (isinstance(paths, list) and paths and all(isinstance(p, str) and p and len(p) < 300 for p in paths)):
            raise ValueError("paths")
        if not (isinstance(caps, list) and all(isinstance(c, str) and c and len(c) < 300 for c in caps)):
            raise ValueError("capabilityPatterns")
        return {"paths": [(p, glob_regex(p)) for p in paths], "caps": [(c, re.compile(c)) for c in caps]}
    except (OSError, ValueError, re.error) as e:
        raise StepFailed("PROTECTED_LIST_UNAVAILABLE",
                         f"The runner's protected-path list can't be used ({type(e).__name__}). Stage refused.")


def read_installed(path: Path) -> Optional[str]:
    """The commit of the HUD Adam has installed, written by that HUD as adam.
    None (fail closed) when it is missing, unreadable, not a plain file, owned
    by jorah-build (this process's user), writable by others or malformed."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_INSTALLED_JSON:
            return None
        if st.st_uid == runner_uid() or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return None
        data = json.loads(path.read_text())
        commit = data.get("commit") if isinstance(data, dict) and data.get("schema") == 1 else None
        return commit if isinstance(commit, str) and COMMIT_RE.match(commit) else None
    except (OSError, ValueError):
        return None


def safe_extract(tar_path: Path, dest: Path):
    """Extracts git archive's tar: regular files and folders only, no links,
    no absolute paths, nothing outside dest, only the paths the app needs."""
    with tarfile.open(tar_path) as tar:
        members = []
        for m in tar.getmembers():
            name = m.name
            if m.type == tarfile.XGLTYPE or m.type == tarfile.XHDTYPE or name == "pax_global_header":
                continue
            parts = Path(name).parts
            if name.startswith("/") or ".." in parts or not parts:
                raise StepFailed("BUILD_FAILED", "The exported tree has an unsafe path.")
            if not (m.isreg() or m.isdir()):
                raise StepFailed("BUILD_FAILED", "The exported tree has a link or special file. Refused.")
            rel = "/".join(parts)
            if not any(rel == p or rel.startswith(p + "/") or p.startswith(rel + "/") for p in APP_PATHS):
                raise StepFailed("BUILD_FAILED", "The exported tree has an unexpected path.")
            m.mode = (0o755 if m.isdir() or m.mode & 0o100 else 0o644)
            m.uid = m.gid = 0
            m.uname = m.gname = ""
            members.append(m)
        tar.extractall(dest, members=members)  # members checked above (Python 3.9: no filter=)


class HudVerbs:
    """Mixed into Runner. Uses its quick(), take_lock(), new_run(), _work(),
    load(), reply(), env() and check_development_signature()."""

    # setup

    def hud(self):
        if self.config.hud is None:
            raise ApiError("HUD_DISABLED", "The allowlist has no hud entry.")
        return self.config.hud

    def _hud_git(self, *args):
        hud = self.config.hud
        return self.quick(["git", "-C", str(hud.path), *args], hud.path)

    def _hud_fetch(self, ref: str) -> str:
        """The runner's own fetch of GitHub: ref's tip as a commit."""
        hud = self.config.hud
        code, _ = self._hud_git("ls-remote", "--exit-code", "origin", f"refs/heads/{ref}")
        if code == 2:
            raise ApiError("REF_NOT_FOUND", f"Branch {ref} is not in {hud.repo}.")
        if code != 0:
            raise ApiError("SYNC_FAILED", f"Could not reach {hud.repo}.")
        code, _ = self._hud_git("fetch", "--no-tags", "origin", f"+refs/heads/{ref}:refs/remotes/origin/{ref}")
        if code != 0:
            raise ApiError("SYNC_FAILED", f"Fetching {ref} from {hud.repo} failed.")
        code, out = self._hud_git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{ref}^{{commit}}")
        commit = out.decode().strip()
        if code != 0 or not COMMIT_RE.match(commit):
            raise ApiError("REF_NOT_FOUND", f"Branch {ref} did not resolve to a commit.")
        return commit

    def _package_files(self, commit: str):
        """Package*.swift at the package root (SwiftPM also reads Package@swift-X.swift)."""
        code, out = self._hud_git("ls-tree", "-z", commit, f"{PACKAGE_DIR}/")
        if code != 0:
            raise ApiError("RUNNER_ERROR", "git could not list the package folder.")
        entries = {}
        for row in out.split(b"\0"):
            if not row:
                continue
            meta, _, path = row.decode("utf-8", "replace").partition("\t")
            name = path.rsplit("/", 1)[-1]
            if name.startswith("Package") or name.endswith(".resolved"):
                entries[name] = meta
        return entries

    def _hud_resolve(self, ref: str, expect: Optional[str]):
        """Under the lock: fetch main and ref, resolve ref, compare Package files with main."""
        main = self._hud_fetch("main")
        commit = main if ref == "main" else self._hud_fetch(ref)
        if expect is not None and expect != commit:
            raise ApiError("REF_MOVED", f"{ref} is at {commit[:12]} now, not the commit asked for. Sync again.")
        same_package = self._package_files(commit) == self._package_files(main)
        code, _ = self._hud_git("merge-base", "--is-ancestor", commit, "refs/remotes/origin/main")
        if code not in (0, 1):
            raise ApiError("RUNNER_ERROR", "git could not check main ancestry.")
        return commit, main, same_package, code == 0

    # routes

    def hud_sync(self, body):
        _fields(body or {}, [], ["ref"])
        hud = self.hud()
        ref = check_hud_ref((body or {}).get("ref", "main"))
        lock = self.take_lock()
        try:
            commit, main, same_package, on_main = self._hud_resolve(ref, None)
        finally:
            lock.release()
        return envelope(True, None, ref=ref, commit=commit, main_commit=main, on_main=on_main,
                        package_matches_main=same_package, branch_cardless=hud.branch_cardless, repo=hud.repo)

    def hud_build(self, body, kind="hud-build"):
        _fields(body, ["ref"], ["commit"])
        hud = self.hud()
        ref = check_hud_ref(body.get("ref"))
        expect = _str(body, "commit", COMMIT_RE, "commit (40 hex)") if "commit" in body else None
        lock = self.take_lock()
        try:
            commit, main, same_package, on_main = self._hud_resolve(ref, expect)
            if not same_package:
                # D8: the manifest SwiftPM executes is always main's, which was reviewed.
                raise ApiError("PACKAGE_CHANGED", f"{ref} changes {PACKAGE_DIR}/Package.swift (or another "
                                                  "Package file) from main's. Refused: the package manifest runs "
                                                  "at build time and only main's is reviewed.")
            ctx = self.new_run(hud.project(), kind, "release", commit, ref=ref, on_main=on_main,
                               main_commit=main, sandbox={"profile": SANDBOX_PROFILE.name, "measured": False})
        except BaseException:
            lock.release()
            raise
        if self.background:
            threading.Thread(target=self._work, args=(ctx, lock), daemon=True).start()
            time.sleep(0.05)
            return self.reply(ctx.run["run_id"])
        self._work(ctx, lock)
        return self.reply(ctx.run["run_id"])

    def hud_test(self, body):
        return self.hud_build(body, "hud-test")

    def _hud_build_run(self, body):
        build_id = _str(body, "build_run_id", RUN_ID_RE, "build_run_id")
        build = self.load(build_id)["run"]
        if build.get("kind") != "hud-build" or build.get("state") != "succeeded" or not build.get("artifact"):
            raise ApiError("NOT_INSTALLABLE", "That run is not a finished hud-build.")
        return build_id, build

    def hud_preview(self, body):
        _fields(body, ["build_run_id", "panel"], [])
        hud = self.hud()
        panel = body.get("panel")
        if panel not in PANELS:
            raise ApiError("BAD_ARGUMENT", f"panel must be one of {', '.join(PANELS)}.")
        build_id, build = self._hud_build_run(body)
        lock = self.take_lock()
        try:
            ctx = self.new_run(hud.project(), "hud-preview", "release", build["commit"], build_run_id=build_id,
                               ref=build.get("ref"), on_main=build.get("on_main"), panel=panel,
                               sandbox={"profile": SANDBOX_PROFILE.name, "measured": False})
            ctx.hud_build = build
        except BaseException:
            lock.release()
            raise
        if self.background:
            threading.Thread(target=self._work, args=(ctx, lock), daemon=True).start()
            time.sleep(0.05)
            return self.reply(ctx.run["run_id"])
        self._work(ctx, lock)
        return self.reply(ctx.run["run_id"])

    def hud_preview_read(self, body):
        _fields(body, ["run_id", "panel"], ["offset", "max_bytes"])
        run_id = _str(body, "run_id", RUN_ID_RE, "run_id")
        panel = body.get("panel")
        if panel not in PANELS or panel == "all":
            raise ApiError("BAD_ARGUMENT", "panel must be one panel name.")
        offset = _int(body, "offset", 0, 1 << 40, 0)
        max_bytes = _int(body, "max_bytes", 1, MAX_FILE_PAGE, MAX_FILE_PAGE)
        run = self.load(run_id)["run"]
        artifact = run.get("artifact") or {}
        if run.get("kind") != "hud-preview" or run.get("state") != "succeeded" or artifact.get("kind") != "png-set":
            raise ApiError("BAD_ARGUMENT", "That run is not a finished hud-preview.")
        entry = next((p for p in artifact.get("panels", []) if p.get("name") == panel), None)
        if entry is None:
            raise ApiError("ARTIFACT_MISSING", f"That preview has no {panel} panel.")
        # The path is rebuilt from the run ID and the enum, never taken from a request or the stored run.
        path = self.runs_dir / run_id / "preview" / f"{panel}.png"
        try:
            total, digest = tree_digest(path)
            if digest != entry.get("sha256"):
                raise ApiError("ARTIFACT_MISSING", "The preview changed since it was taken.")
            with open(path, "rb") as f:
                f.seek(min(offset, total))
                data = f.read(max_bytes)
        except OSError:
            raise ApiError("ARTIFACT_MISSING", "The preview image is gone.")
        start = min(offset, total)
        return envelope(True, None, run_id=run_id, panel=panel, offset=start, bytes=len(data), total_bytes=total,
                        eof=start + len(data) >= total, sha256=digest, media_type="image/png",
                        data_base64=base64.b64encode(data).decode("ascii"))

    def hud_stage(self, body):
        _fields(body, ["build_run_id"], [])
        hud = self.hud()
        build_id, build = self._hud_build_run(body)
        lock = self.take_lock()
        try:
            ctx = self.new_run(hud.project(), "hud-stage", "release", build["commit"], build_run_id=build_id,
                               ref=build.get("ref"))
            ctx.hud_build = build
        except BaseException:
            lock.release()
            raise
        self._work(ctx, lock)  # synchronous, as install is
        return self.reply(ctx.run["run_id"])

    # work

    def _hud_work(self, ctx):
        kind = ctx.run["kind"]
        if kind in ("hud-build", "hud-test"):
            self._hud_compile(ctx, kind)
        elif kind == "hud-preview":
            self._hud_preview(ctx)
        elif kind == "hud-stage":
            self._hud_stage(ctx)
        else:
            raise StepFailed("RUNNER_ERROR", "Unknown HUD run kind.")

    def _work_dir(self, ctx) -> Path:
        work = ctx.dir / "work"
        for sub in ("", "home", "tmp", "cache", "config", "security"):
            (work / sub).mkdir(mode=0o750, exist_ok=True)
        return Path(os.path.realpath(work))

    def _sandboxed(self, work: Path, argv: List[str]) -> List[str]:
        key_dir = os.path.realpath(self.config.key_file.parent)
        home = os.path.realpath(os.path.expanduser("~"))
        return ["sandbox-exec", "-f", str(SANDBOX_PROFILE), "-D", f"WORK={work}", "-D", f"KEY_DIR={key_dir}",
                "-D", f"USER_KEYCHAINS={home}/Library/Keychains", "-D", f"USER_SSH={home}/.ssh",
                "-D", f"USER_CONFIG={home}/.config", *argv]

    def _sandbox_env(self, work: Path, **extra) -> dict:
        env = self.env()
        env.update({"HOME": str(work / "home"), "TMPDIR": str(work / "tmp") + "/"})
        env.update(extra)
        return env

    def _export(self, ctx, work: Path) -> Path:
        """git archive of only what the app needs, extracted with checks."""
        hud = self.config.hud
        tar_path = ctx.dir / "src.tar"  # outside work: branch code can't swap it
        argv = ["git", "-C", str(hud.path), "archive", "--format=tar", ctx.run["commit"], "--", *APP_PATHS]
        ctx.log.note(f"\n=== export: {json.dumps(argv)} ===\n")
        with open(tar_path, "wb") as out:
            try:
                proc = subprocess.Popen(argv, cwd=str(hud.path), env=self.env(), stdin=subprocess.DEVNULL,
                                        stdout=out, stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError:
                raise StepFailed("RUNNER_ERROR", "Could not start git.")
            try:
                code = proc.wait(timeout=self.config.timeouts["git"])
            except subprocess.TimeoutExpired:
                kill_group(proc)
                raise StepFailed("TIMEOUT", "git archive took too long.")
        if code != 0:
            raise StepFailed("REF_NOT_FOUND", "git archive failed: is the commit in the runner's clone?")
        src = work / "src"
        src.mkdir(mode=0o750)
        try:
            safe_extract(tar_path, src)
        except (tarfile.TarError, OSError):
            raise StepFailed("BUILD_FAILED", "The exported tree could not be unpacked.")
        finally:
            tar_path.unlink()
        if not (src / PACKAGE_DIR / "Package.swift").is_file():
            raise StepFailed("BUILD_FAILED", f"The commit has no {PACKAGE_DIR}/Package.swift.")
        return src

    def _hud_compile(self, ctx, kind):
        work = self._work_dir(ctx)
        src = self._export(ctx, work)
        verb = "build" if kind == "hud-build" else "test"
        argv = ["swift", verb, *(["-c", "release"] if verb == "build" else []), "--disable-sandbox",
                "--package-path", str(src / PACKAGE_DIR), "--scratch-path", str(work / "spm"),
                "--cache-path", str(work / "cache"), "--config-path", str(work / "config"),
                "--security-path", str(work / "security")]
        ctx.failure_code = "BUILD_FAILED" if verb == "build" else "TEST_FAILED"
        ctx.step(f"swift-{verb}", self._sandboxed(work, argv), work, "build", scan=True,
                 env=self._sandbox_env(work))
        if verb == "test":
            ctx.set(tier="test", tier_note=tier_note(kind, "test"))
            return
        self._bundle(ctx, work, src)

    def _bundle(self, ctx, work: Path, src: Path):
        """The justfile's mac-hud bundling, done by the runner outside the sandbox."""
        binary = Path(os.path.realpath(work / "spm" / "release" / EXECUTABLE))
        if work not in binary.parents or not binary.is_file():
            raise StepFailed("BUILD_FAILED", "swift build exited 0 but there is no JorahHUD executable.")
        app = ctx.dir / "JorahHUD.app"
        if app.exists():
            shutil.rmtree(app)
        (app / "Contents" / "MacOS").mkdir(parents=True)
        (app / "Contents" / "Resources").mkdir()
        shutil.copyfile(src / PACKAGE_DIR / "Info.plist", app / "Contents" / "Info.plist", follow_symlinks=False)
        shutil.copyfile(binary, app / "Contents" / "MacOS" / EXECUTABLE)
        os.chmod(app / "Contents" / "MacOS" / EXECUTABLE, 0o755)
        for script in BUNDLED_SCRIPTS:
            target = app / "Contents" / "Resources" / script.rsplit("/", 1)[-1]
            shutil.copyfile(src / script, target, follow_symlinks=False)
            os.chmod(target, 0o755)
        plist = app / "Contents" / "Info.plist"
        commit = ctx.run["commit"]
        buddy = shutil.which("PlistBuddy", path=":".join(self.config.path + ["/usr/libexec"])) or "PlistBuddy"
        ctx.failure_code = "BUILD_FAILED"
        try:  # a commit's own JorahCommit key is replaced, never trusted
            ctx.step("plist-clear", [buddy, "-c", "Delete :JorahCommit", str(plist)], ctx.dir, "codesign")
        except StepFailed as e:
            if e.code != "STEP":
                raise
        ctx.step("plist-stamp", [buddy, "-c", f"Add :JorahCommit string {commit}", str(plist)], ctx.dir, "codesign")
        try:
            with open(plist, "rb") as f:
                info = plistlib.load(f)
        except (OSError, plistlib.InvalidFileException, ValueError):
            raise StepFailed("BUILD_FAILED", "The bundle's Info.plist can't be read.")
        if info.get("CFBundleIdentifier") != BUNDLE_ID or info.get("JorahCommit") != commit \
                or info.get("CFBundleExecutable", EXECUTABLE) != EXECUTABLE:
            raise StepFailed("BUILD_FAILED", f"The bundle is not {BUNDLE_ID} at {commit[:12]}.")
        size, digest = tree_digest(app)
        ctx.set(artifact={"kind": "hud-app", "path": str(app), "bytes": size, "sha256": digest},
                tier="build", tier_note=tier_note("hud-build", "build"))

    def _hud_preview(self, ctx):
        build = ctx.hud_build
        app = self._check_artifact(build["artifact"])
        work = self._work_dir(ctx)
        shot = work / "snapshot"
        shot.mkdir(mode=0o750)
        panel = ctx.run["panel"]
        env = self._sandbox_env(work, JORAH_HUD_DEMO="1", JORAH_HUD_SNAPSHOT=str(shot),
                                JORAH_HUD_SNAPSHOT_PANEL=panel)
        ctx.failure_code = "PREVIEW_FAILED"
        ctx.step("preview", self._sandboxed(work, [str(app / "Contents" / "MacOS" / EXECUTABLE)]), work, "preview",
                 env=env)
        panels, skipped = self._read_snapshot(shot, panel)
        out = ctx.dir / "preview"  # outside work: the app can't change them after the check
        out.mkdir(mode=0o750)
        listed = []
        for name in panels:
            target = out / f"{name}.png"
            shutil.copyfile(shot / f"{name}.png", target, follow_symlinks=False)
            size, digest = tree_digest(target)
            if size > MAX_PNG or target.read_bytes()[:8] != PNG_MAGIC:
                raise StepFailed("PREVIEW_FAILED", f"{name}.png is not a PNG of sane size.")
            listed.append({"name": name, "file": f"{name}.png", "bytes": size, "sha256": digest})
        ctx.set(artifact={"kind": "png-set", "panels": listed, "skipped": skipped},
                tier="preview", tier_note=tier_note("hud-preview", "preview"))

    def _read_snapshot(self, shot: Path, panel: str):
        """snapshot.json = {"schema":1,"panels":[{"name","file"}],"skipped":[{"name","reason"}]}.
        Only skipped names are kept: the reason is app text."""
        manifest = shot / "snapshot.json"
        try:
            st = os.lstat(manifest)
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_SNAPSHOT_JSON:
                raise ValueError
            data = json.loads(manifest.read_text())
            if not isinstance(data, dict) or data.get("schema") != 1 or set(data) - {"schema", "panels", "skipped"}:
                raise ValueError
            rows = data.get("panels")
            skipped_rows = data.get("skipped", [])
            if not isinstance(rows, list) or not isinstance(skipped_rows, list):
                raise ValueError
            if not all(isinstance(r, dict) and set(r) <= {"name", "reason"} and isinstance(r.get("name"), str)
                       and isinstance(r.get("reason", ""), str) and len(r.get("reason", "")) < 300
                       for r in skipped_rows):
                raise ValueError
            skipped = [r["name"] for r in skipped_rows]
        except (OSError, ValueError):
            raise StepFailed("PREVIEW_FAILED", "The app wrote no valid snapshot.json.")
        wanted = set(PANELS[1:]) if panel == "all" else {panel}
        names = []
        for row in rows:
            if not isinstance(row, dict) or set(row) != {"name", "file"}:
                raise StepFailed("PREVIEW_FAILED", "snapshot.json has a malformed panel entry.")
            name = row["name"]
            if name not in wanted or row["file"] != f"{name}.png" or name in names:
                raise StepFailed("PREVIEW_FAILED", "snapshot.json names a panel or file that wasn't asked for.")
            try:
                st = os.lstat(shot / row["file"])
            except OSError:
                raise StepFailed("PREVIEW_FAILED", f"{row['file']} is missing.")
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_PNG:
                raise StepFailed("PREVIEW_FAILED", f"{row['file']} is not a plain file of sane size.")
            names.append(name)
        if not all(isinstance(s, str) and s in wanted and s not in names for s in skipped):
            raise StepFailed("PREVIEW_FAILED", "snapshot.json has a malformed skipped list.")
        if not names:
            raise StepFailed("PREVIEW_FAILED", "The app rendered no panel.")
        return names, sorted(set(skipped))

    # stage

    def _hud_stage(self, ctx):
        hud = self.config.hud
        build = ctx.hud_build
        commit = ctx.run["commit"]
        app = self._check_artifact(build["artifact"])

        # 1. main only, by the runner's own fetch of GitHub
        try:
            main = self._hud_fetch("main")
        except ApiError as e:
            raise StepFailed(e.code, e.message)
        code, _ = self._hud_git("merge-base", "--is-ancestor", commit, "refs/remotes/origin/main")
        if code == 1:
            raise StepFailed("NOT_ON_MAIN", f"{commit[:12]} is not on main ({main[:12]}). Stage is main only.")
        if code != 0:
            raise StepFailed("RUNNER_ERROR", "git could not check main ancestry.")
        ctx.set(on_main=True, main_commit=main)

        # 2. the rules come from the admin-owned copy, never from the commit
        rules = read_protected(hud.protected_file)

        # 3. the base is the installed HUD's commit; unknown fails closed
        base = read_installed(hud.installed_file)
        if base is not None:
            code, _ = self._hud_git("cat-file", "-e", f"{base}^{{commit}}")
            if code != 0:
                base = None
        files = self._changed_files(base or EMPTY_TREE, commit)
        touched = sorted({f for f in files for _, rx in rules["paths"] if rx.match(f)})
        if base is None:
            touched = [UNKNOWN_BASE] + touched
        flagged = self._capability_flags(ctx, base or EMPTY_TREE, commit, rules["caps"])

        # 4. sign-off is re-read from the allowlist now, not from the copy loaded at start
        try:
            signed = commit in load_config(self.config.source).hud.signed_off
        except (ConfigError, AttributeError, TypeError):
            signed = False
        protected = {"touched": touched, "flagged": flagged, "signedOff": bool(signed and (touched or flagged))}
        ctx.set(base_commit=base, protected=protected, files_changed=len(files))
        if (touched or flagged) and not signed:
            raise StepFailed("PROTECTED_CHANGE",
                             f"{commit[:12]} touches {len(touched)} protected path(s) and has {len(flagged)} "
                             f"capability flag(s) since the installed build. Adam signs it off with "
                             f"`sudo scripts/mac/hud-signoff.sh {commit}`, then stage again.")

        # 5. copy, re-check, sign, write the manifest last
        subject = self._subject(commit)
        hud_dir = self.config.handoff_dir / "hud"
        folder = hud_dir / ctx.run["run_id"]
        try:
            self.config.handoff_dir.mkdir(parents=True, exist_ok=True)
            hud_dir.mkdir(mode=0o750, exist_ok=True)
            folder.mkdir(mode=0o750)
        except OSError as e:
            raise StepFailed("RUNNER_ERROR", f"Cannot create the HUD handoff folder ({e.strerror}).")
        staged = folder / "JorahHUD.app"
        shutil.copytree(app, staged, symlinks=True)
        if tree_digest(staged)[1] != build["artifact"]["sha256"]:
            raise StepFailed("ARTIFACT_MISSING", "The built app changed while it was copied.")
        identity = hud.sign_identity or self._development_identity(ctx)
        ctx.failure_code = "SIGNING_FAILED"
        ctx.step("codesign-sign", ["codesign", "--force", "--sign", identity, str(staged)], folder, "codesign")
        self.check_development_signature(ctx, staged)
        exe_size, exe_sha = tree_digest(staged / "Contents" / "MacOS" / EXECUTABLE)
        listed = files[:MAX_FILES_LISTED]
        manifest = {
            "schema": 1,
            "runId": ctx.run["run_id"],
            "commit": commit,
            "subject": subject,
            "baseCommit": base,
            "onMain": True,
            "executableSha256": exe_sha,
            "filesChanged": listed + ([f"(and {len(files) - len(listed)} more)"] if len(files) > len(listed) else []),
            "protected": protected,
            "stagedAt": now_iso(),
        }
        write_json(folder / "manifest.json", manifest)
        size, digest = tree_digest(staged)
        ctx.set(artifact={"kind": "hud-staged", "path": str(staged), "manifest": str(folder / "manifest.json"),
                          "bytes": size, "sha256": digest, "executable_sha256": exe_sha},
                tier="staged", tier_note=tier_note("hud-stage", "staged"))

    def _changed_files(self, base: str, commit: str) -> List[str]:
        code, out = self._hud_git("diff", "--name-only", "--no-renames", "-z", base, commit)
        if code != 0:
            raise StepFailed("RUNNER_ERROR", "git could not list the changed files.")
        return sorted({p for p in out.decode("utf-8", "replace").split("\0") if p})

    def _capability_flags(self, ctx, base: str, commit: str, caps) -> List[str]:
        """Added lines, in what goes into the app, that match a capability pattern."""
        if not caps:
            return []
        hud = self.config.hud
        diff_path = ctx.dir / "capability.diff"
        argv = ["git", "-C", str(hud.path), "diff", "--no-renames", "--no-ext-diff", "--no-textconv", "--no-color",
                "-U0", base, commit, "--", *APP_PATHS]
        with open(diff_path, "wb") as out:
            try:
                proc = subprocess.Popen(argv, cwd=str(hud.path), env=self.env(), stdin=subprocess.DEVNULL,
                                        stdout=out, stderr=subprocess.DEVNULL, start_new_session=True)
                code = proc.wait(timeout=self.config.timeouts["git"])
            except (OSError, subprocess.TimeoutExpired):
                code = None
        try:
            if code != 0:
                raise StepFailed("RUNNER_ERROR", "git could not produce the diff for the capability check.")
            if diff_path.stat().st_size > MAX_DIFF:
                return ["(diff too large to check: counts as flagged)"]
            flags, current = set(), None
            with open(diff_path, "rb") as f:
                for raw in f:
                    line = raw.decode("utf-8", "replace").rstrip("\n")
                    if line.startswith("+++ "):
                        current = line[6:] if line.startswith("+++ b/") else None
                        continue
                    if line.startswith("+") and current:
                        for name, rx in caps:
                            if rx.search(line[1:]):
                                flags.add(f"{current}: {name}")
            return sorted(flags)
        finally:
            try:
                diff_path.unlink()
            except OSError:
                pass

    def _subject(self, commit: str) -> str:
        code, out = self._hud_git("log", "-1", "--format=%s", commit)
        return out.decode("utf-8", "replace").strip()[:200] if code == 0 else ""

    def _development_identity(self, ctx) -> str:
        code, out = self.quick(["security", "find-identity", "-v", "-p", "codesigning"], ctx.dir, "codesign")
        if code == 0:
            for line in out.decode("utf-8", "replace").splitlines():
                m = re.match(r'^\s*\d+\)\s+([0-9A-F]{40})\s+"Apple Development', line)
                if m:
                    return m.group(1)
        raise StepFailed("SIGNING_FAILED", "jorah-build has no Apple Development identity.")

