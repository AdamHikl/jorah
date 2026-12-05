#!/usr/bin/env python3
"""Nightly drift check: are the reviewed files on the PC still the ones last deployed from main?

Why (docs/plan/research/openclaw-security-landscape.md, recommendation 10): Jorah's rules files and
the reviewed code in /opt/jorah can be changed by paths the guard doesn't see, such as Dreaming, a
Claude Code job or a mistake by hand. A hash baseline catches that the next night.

The manifest (/var/lib/jorah-drift/manifest.json, root-owned) maps each deployed file to the SHA-256
of its content in git and the commit it came from. Only `record` writes it, and only after checking
that each file on disk has exactly the hash git gives (scripts/pc/deploy_reviewed.py computes the
hashes on the Mac from the commit, so the manifest never just trusts what is on the PC).

  check    (root, no network; jorah-drift.service) Hash every file in the manifest, list files in
           /opt/jorah that aren't in it, write the report for the watchdog to send. The report also
           lists the versions of OpenClaw's npm-installed plugins for the advisory watch.
  record   (root) Read {"commit": ..., "files": {path: {"sha256": ..., "source": ...}}} on stdin,
           check each file on disk matches, then merge the entries into the manifest.
  forget   (root) Remove the named paths from the manifest (a file deleted from main).
  hashes   (root) Print {path: sha256} for the named files, or every file under named folders, for
           the baseline in deploy_reviewed.py. Secret names print as "refused", never hashed.
  show     Print the report.

Never reads files that hold secrets: it hashes only manifest paths, which come from git (secrets are
never committed), and refuses the name patterns in SECRET_NAMES even then. In the live workspaces
only AGENTS.md, SOUL.md, IDENTITY.md and DEEP.md may be recorded, plus main's reviewed skills
(workspace/skills/<name>/SKILL.md), DIRECTOR.md and youtube/strategy.md in main's workspace: never
USER.md, MEMORY.md or memory/. Files not in the manifest
are listed by name and never opened.

Learned files (docs/contracts/jorah-learning-v1.md section 3) are checked apart from the manifest and
are never recorded: LESSONS.md, memory/inbox/skill-proposals.md and each folder in main's workshop
skills (tree hash, same algorithm as scripts/pc/learning_snapshot.py). A learned file whose hash is
the sha256_after of the last v1 row for it in applied.jsonl is reported, not alarmed; any other
change to LESSONS.md or skill-proposals.md is learned drift and alarms. A workshop skill folder that
does not match (OpenClaw's skill_workshop writes there too) is listed in learned_info, severity info,
and never alarms. A row with a null or empty sha256_after whose target is gone is a promoter
deletion (learned, "deleted": true). Only hashes are compared; contents are never printed.
"""

import argparse
import fnmatch
import glob
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

MANIFEST = "/var/lib/jorah-drift/manifest.json"
REPORT = "/var/lib/jorah-drift/report.json"
TREE = "/opt/jorah"
# Live files that may be recorded besides /opt/jorah: the agents' reviewed rules files.
LIVE_ALLOWED = ("/home/jorah/workspace/", "/home/jorah/workspace-deep/", "/home/jorah/workspace-background/")
# DEEP.md since 2026-11-25: deep's rules, in main's workspace.
LIVE_NAMES = ("AGENTS.md", "SOUL.md", "IDENTITY.md", "DEEP.md")
# The video director's rules (ADR 0016): in main's workspace only, as is its strategy copy
# (reviewed_strategy).
MAIN_ONLY_NAMES = ("DIRECTOR.md",)
# Project rooms (#37): each room's workspace holds only reviewed rules files, USER.md among them (a
# room's USER.md is in git and holds nothing private, unlike main's).
ROOMS_ALLOWED = ("/home/jorah/rooms/arm/",)
ROOM_NAMES = ("AGENTS.md", "SOUL.md", "IDENTITY.md", "USER.md")
# Reviewed skills in main's workspace (memory-tidy, 2026-11-30): skills/<name>/SKILL.md only. Jorah's
# own skill drafts elsewhere are not recorded, so they never count as drift.
# Any change to a recorded live copy (by hand or by Jorah's file tools) shows as drift.
SKILL_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
SECRET_NAMES = ("openclaw.json", "*.token", "*.key", "*.pem", ".env", ".env.*", "*credentials*",
                "id_rsa*", "id_ed25519*")
MAX_LISTED = 20
# OpenClaw's npm-installed plugins for live Jorah (acpx, duckduckgo), in jorah's private home where
# the watchdog's user can't look. Only name and version are read from each package.json, for the
# advisory watch.
PACKAGE_GLOB = "/home/jorah/.openclaw-jorah/npm/projects/*/node_modules/@openclaw/*/package.json"
# Learned files: written only by the learning loop's promoter, which logs each write in applied.jsonl.
HOME = "/home/jorah"
APPLIED = "/home/jorah/.local/state/jorah-learning/applied.jsonl"
APPLIED_MAX = 16 * 1024 * 1024
WORKSHOP = ".openclaw-jorah/agents/main/agent/workshop-skills"
# applied.jsonl target -> (path under HOME, kind). Workshop skill folders are added per folder found.
LEARNED_TARGETS = {
    "workspace/LESSONS.md": ("workspace/LESSONS.md", "file"),
    "workspace/memory/inbox/skill-proposals.md": ("workspace/memory/inbox/skill-proposals.md", "file"),
}
TARGET_ALIASES = {"memory/inbox/skill-proposals.md": "workspace/memory/inbox/skill-proposals.md"}
LESSONS_TEMPLATE = "workspace/LESSONS.md"  # under the tree: the reviewed starting file


def log(line):
    print(line, flush=True)


def secret_name(path):
    name = os.path.basename(path)
    return any(fnmatch.fnmatch(name, pattern) for pattern in SECRET_NAMES)


def allowed_path(path, tree=TREE, live_allowed=LIVE_ALLOWED, rooms=ROOMS_ALLOWED):
    """A path the manifest may hold: under the tree, or one of the agents' or rooms' rules files."""
    path = os.path.normpath(path)
    if not os.path.isabs(path) or secret_name(path):
        return False
    if path.startswith(tree.rstrip("/") + "/"):
        return True
    folder, name = os.path.dirname(path) + "/", os.path.basename(path)
    return ((folder in live_allowed and name in LIVE_NAMES) or (folder in rooms and name in ROOM_NAMES)
            or (folder in _main_workspaces(live_allowed) and name in MAIN_ONLY_NAMES)
            or reviewed_skill(path, live_allowed) or reviewed_strategy(path, live_allowed))


def _main_workspaces(live_allowed):
    return [base for base in live_allowed if base.rstrip("/").endswith("/workspace")]


def reviewed_strategy(path, live_allowed=LIVE_ALLOWED):
    """Exactly main's workspace/youtube/strategy.md: the director's copy of the channel strategy."""
    return any(path == base.rstrip("/") + "/youtube/strategy.md" for base in _main_workspaces(live_allowed))


def reviewed_skill(path, live_allowed=LIVE_ALLOWED):
    """Main's workspace/skills/<name>/SKILL.md, nothing deeper and no other file."""
    for base in live_allowed:
        if not base.rstrip("/").endswith("/workspace") or not path.startswith(base):
            continue
        parts = path[len(base):].split("/")
        if len(parts) == 3 and parts[0] == "skills" and SKILL_NAME.fullmatch(parts[1]) and parts[2] == "SKILL.md":
            return True
    return False


def sha256_file(path):
    """The file's SHA-256, or None when it's missing, not a regular file or a symlink."""
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return None
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def tree_sha256(path):
    """SHA-256 over f"{relpath}\\0{file sha256}\\n" for each regular file under path, in sorted
    relative-path order; symlinks skipped; None when missing. A copy of
    scripts/pc/learning_snapshot.tree_sha256 (this runs from another install dir); a test keeps them equal."""
    if os.path.islink(path) or not os.path.isdir(path):
        return None
    entries = []
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
        for name in files:
            full = os.path.join(root, name)
            file_hash = sha256_file(full)
            if file_hash is not None:
                entries.append((os.path.relpath(full, path).replace(os.sep, "/"), file_hash))
    digest = hashlib.sha256()
    for rel, file_hash in sorted(entries):
        digest.update(f"{rel}\0{file_hash}\n".encode())
    return digest.hexdigest()


def canonical_target(target):
    """The learned target an applied.jsonl target names, or None when it isn't one."""
    if not isinstance(target, str):
        return None
    target = TARGET_ALIASES.get(target, target)
    if target in LEARNED_TARGETS:
        return target
    parts = target.split("/")
    if len(parts) == 2 and parts[0] == "workshop-skills" and SKILL_NAME.fullmatch(parts[1]):
        return target
    return None


def learned_targets(home=HOME):
    """{target: (absolute path, "file" | "tree")}: the fixed files and every skill folder in the workshop."""
    out = {t: (os.path.join(home, rel), kind) for t, (rel, kind) in LEARNED_TARGETS.items()}
    workshop = os.path.join(home, WORKSHOP)
    try:
        names = sorted(os.listdir(workshop)) if not os.path.islink(workshop) else []
    except OSError:
        names = []
    for name in names:
        full = os.path.join(workshop, name)
        if SKILL_NAME.fullmatch(name) and not os.path.islink(full) and os.path.isdir(full):
            out[f"workshop-skills/{name}"] = (full, "tree")
    return out


def read_applied(path=APPLIED, cap=APPLIED_MAX):
    """({target: last v1 row}, unknown rows, malformed lines), or None when the file is missing.
    Rows with another "v" or a target that isn't a learned file count as unknown. Reads at most the
    last `cap` bytes; a symlink raises OSError (never followed)."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as handle:
        size = os.fstat(handle.fileno()).st_size
        if size > cap:
            handle.seek(size - cap)
            handle.readline()
        data = handle.read(cap)
    last, unknown, malformed = {}, 0, 0
    for line in data.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            malformed += 1
            continue
        if not isinstance(row, dict):
            malformed += 1
            continue
        if row.get("v") != 1 or isinstance(row.get("v"), bool):
            unknown += 1
            continue
        target = canonical_target(row.get("target"))
        if target is None:
            unknown += 1
            continue
        last[target] = row
    return last, unknown, malformed


def learned(applied=APPLIED, home=HOME, tree=TREE):
    """The learned section of the report. Never raises on a bad or missing applied.jsonl."""
    rows = read_applied(applied)
    section = empty_learned("missing" if rows is None else "ok")
    last = {}
    if rows is not None:
        last, section["applied_unknown_rows"], section["applied_malformed_lines"] = rows
    targets = learned_targets(home)
    workshop = os.path.join(home, WORKSHOP)
    for target in last:
        if target not in targets:  # a workshop skill folder with a row but no folder now
            targets[target] = (os.path.join(workshop, target.split("/", 1)[1]), "tree")
    for target, (path, kind) in sorted(targets.items()):
        current = tree_sha256(path) if kind == "tree" else sha256_file(path)
        row = last.get(target)
        if row is not None:
            expected = row.get("sha256_after")
            change = row.get("change") if isinstance(row.get("change"), str) else None
            if current is not None and current == expected:
                section["learned"].append({"target": target, "change": change, "ts": row.get("ts")})
            elif current is None and not expected:  # null/empty sha256_after, target gone: a promoter deletion
                section["learned"].append({"target": target, "change": change, "ts": row.get("ts"), "deleted": True})
            else:
                reason = "missing" if current is None else "changed outside the promoter"
                _off_record(section, target, change, reason)
        elif current is None:
            continue
        elif target == "workspace/LESSONS.md" and current == sha256_file(os.path.join(tree, LESSONS_TEMPLATE)):
            section["learned"].append({"target": target, "change": None, "template": True})
        else:
            _off_record(section, target, None, "no applied row")
    return section


def empty_learned(applied_state):
    return {"applied": applied_state, "learned": [], "learned_drift": [], "learned_info": [],
            "applied_unknown_rows": 0, "applied_malformed_lines": 0}


def _off_record(section, target, change, reason):
    """A learned target that does not match the promoter's last row. LESSONS.md and
    skill-proposals.md are strict (alarm). Workshop skill folders are also written by OpenClaw's
    own skill_workshop, so they are listed at severity info and never alarm (2026-12-05)."""
    entry = {"target": target, "change": change, "reason": reason}
    if target.startswith("workshop-skills/"):
        section["learned_info"].append({**entry, "severity": "info"})
    else:
        section["learned_drift"].append(entry)


def tree_files(tree):
    """Every regular file under the tree, by path only. Nothing is opened."""
    out = []
    for root, dirs, files in os.walk(tree):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", "node_modules")]
        for name in files:
            if name.endswith(".pyc"):
                continue
            out.append(os.path.join(root, name))
    return out


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path, data, mode=0o644):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
    os.chmod(tmp, mode)
    with open(tmp, "rb") as handle:
        os.fsync(handle.fileno())
    tmp.replace(path)


def packages(pattern=PACKAGE_GLOB):
    """{"@openclaw/<name>": [versions]} of the plugin packages OpenClaw installed from npm."""
    found = {}
    for path in glob.glob(pattern):
        try:
            data = json.loads(Path(path).read_text())
        except (OSError, ValueError):
            continue
        name, version = data.get("name"), data.get("version")
        if isinstance(name, str) and name.startswith("@openclaw/") and isinstance(version, str):
            found.setdefault(name, set()).add(version)
    return {name: sorted(versions) for name, versions in sorted(found.items())}


def check(manifest_path, tree=TREE, now=None, applied=APPLIED, home=HOME):
    """The report: what changed, went missing or appeared outside a deploy, plus the learned files.
    Never raises. The learned section is there even when the manifest is unusable."""
    now = time.time() if now is None else now
    try:
        section = learned(applied, home, tree)
    except OSError as error:
        section = empty_learned(f"error ({type(error).__name__})")
    report = _check_manifest(manifest_path, tree, now)
    report.update(section)
    return report


def _check_manifest(manifest_path, tree, now):
    try:
        manifest = json.loads(Path(manifest_path).read_text())
        files = manifest["files"]
        if not isinstance(files, dict) or not files:
            raise ValueError("no files")
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"checked_at": now, "ok": False, "error": f"no usable manifest ({type(error).__name__})"}
    changed, missing, refused = [], [], []
    for path, entry in sorted(files.items()):
        if secret_name(path):
            refused.append(path)
            continue
        actual = sha256_file(path)
        if actual is None:
            missing.append(path)
        elif actual != entry.get("sha256"):
            changed.append({"path": path, "commit": entry.get("commit")})
    unrecorded = sorted(p for p in tree_files(tree) if p not in files)
    return {"checked_at": now, "ok": True, "files": len(files), "changed": changed, "missing": missing,
            "unrecorded": unrecorded, "refused": refused}


def record(manifest_path, payload, now=None, tree=TREE, live_allowed=LIVE_ALLOWED, rooms=ROOMS_ALLOWED):
    """Merges verified entries. Returns (ok, lines). Writes nothing unless every file matches."""
    now = time.time() if now is None else now
    commit = str(payload.get("commit") or "")
    files = payload.get("files")
    if not commit or not isinstance(files, dict) or not files:
        return False, ["expected a commit and at least one file"]
    problems = []
    for path, entry in files.items():
        if not allowed_path(path, tree, live_allowed, rooms):
            problems.append(f"not a path the manifest may hold: {path}")
            continue
        actual = sha256_file(path)
        if actual != entry.get("sha256"):
            problems.append(f"differs from {commit[:12]}: {path}" if actual else f"missing: {path}")
    if problems:
        return False, problems
    manifest = load_json(manifest_path, {"files": {}})
    manifest.setdefault("files", {})
    for path, entry in files.items():
        manifest["files"][os.path.normpath(path)] = {"sha256": entry["sha256"], "commit": commit,
                                                     "source": entry.get("source"), "recorded_at": now}
    manifest["updated_at"] = now
    write_json(manifest_path, manifest)
    return True, [f"recorded {len(files)} file(s) from {commit[:12]}"]


def forget(manifest_path, paths, now=None):
    manifest = load_json(manifest_path, {"files": {}})
    gone = [p for p in paths if manifest.get("files", {}).pop(os.path.normpath(p), None) is not None]
    manifest["updated_at"] = time.time() if now is None else now
    write_json(manifest_path, manifest)
    return gone


def hashes(paths, tree=TREE, live_allowed=LIVE_ALLOWED, rooms=ROOMS_ALLOWED):
    """{path: sha256, or "refused", or None when unreadable}. Only paths the manifest may hold are
    read: files under the tree and the agents' rules files, never a secret name, USER.md or memory."""
    out = {}
    for path in paths:
        targets = tree_files(path) if os.path.isdir(path) and not os.path.islink(path) else [path]
        for target in targets:
            ok = allowed_path(target, tree, live_allowed, rooms)
            out[target] = sha256_file(target) if ok else "refused"
    return out


def report_text(report):
    """What to tell Adam, or None when everything matches. Learned files changed by the promoter
    (matching applied.jsonl) never cause a message on their own."""
    drifted = report.get("learned_drift") or []
    learned_part = None
    if drifted:
        lines = [f"{d['target']} ({d.get('reason')}; last change {d.get('change') or 'none'})"
                 for d in drifted[:MAX_LISTED]]
        more = f" and {len(drifted) - len(lines)} more" if len(drifted) > len(lines) else ""
        learned_part = ("Learned files changed outside the promoter (no matching applied.jsonl row):\n"
                        + "\n".join(f"- {line}" for line in lines) + more)
    applied_note = (f"\nLearned changes applied by the promoter: {len(report['learned'])}"
                    if report.get("learned") else "")
    info = report.get("learned_info") or []
    if info and learned_part:  # info never sends a message on its own; it rides along with an alarm
        applied_note += ("\nWorkshop skill folders written outside the promoter (info): "
                         + ", ".join(i["target"] for i in info[:MAX_LISTED])
                         + (f" and {len(info) - MAX_LISTED} more" if len(info) > MAX_LISTED else ""))
    reviewed = _reviewed_text(report) if report.get("ok") else None
    if reviewed is None and learned_part is None:
        return None
    if reviewed is None:
        return ("Jorah's drift check: learned files on the PC changed outside the learning promoter.\n"
                + learned_part + "\nFind out who changed them; scripts/pc/learning_snapshot.py list and "
                "restore can put them back." + applied_note)
    return reviewed + ("\n" + learned_part if learned_part else "") + (applied_note if learned_part else "")


def _reviewed_text(report):
    parts = []

    def listed(label, items):
        shown = items[:MAX_LISTED]
        more = f" and {len(items) - len(shown)} more" if len(items) > len(shown) else ""
        parts.append(f"{label}:\n" + "\n".join(f"- {item}" for item in shown) + more)

    if report.get("changed"):
        listed("Changed since deployed", [f"{c['path']} (deployed from {str(c.get('commit'))[:7]})"
                                          for c in report["changed"]])
    if report.get("missing"):
        listed("Missing", report["missing"])
    if report.get("unrecorded"):
        listed("In /opt/jorah but never recorded by a deploy", report["unrecorded"])
    if not parts:
        return None
    return ("Jorah's drift check: reviewed files on the PC differ from what was last deployed from main.\n"
            + "\n".join(parts)
            + "\nIf a build session deployed without recording, it reruns scripts/pc/deploy_reviewed.py; "
              "otherwise find out who changed them.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="jorah-drift")
    parser.add_argument("command", choices=["check", "record", "forget", "hashes", "show"])
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--manifest", default=MANIFEST)
    parser.add_argument("--report", default=REPORT)
    parser.add_argument("--tree", default=TREE)
    parser.add_argument("--applied", default=APPLIED)
    parser.add_argument("--learned-home", default=HOME, help="home holding the learned files (tests)")
    args = parser.parse_args(argv)
    if args.command == "show":
        print(json.dumps(load_json(args.report, {}), indent=1))
        return 0
    if args.command == "check":
        report = check(args.manifest, args.tree, applied=args.applied, home=args.learned_home)
        report["packages"] = packages()
        write_json(args.report, report)
        learned_line = (f"; learned: {len(report['learned'])} applied, {len(report['learned_drift'])} drift, "
                        f"{len(report.get('learned_info') or [])} workshop info, "
                        f"applied.jsonl {report['applied']}, {report['applied_unknown_rows']} unknown rows")
        if report["ok"]:
            log(f"checked {report['files']} files: {len(report['changed'])} changed, {len(report['missing'])} "
                f"missing, {len(report['unrecorded'])} unrecorded" + learned_line)
        else:
            log(f"check failed: {report['error']}" + learned_line)
        return 0
    if args.command == "hashes":
        print(json.dumps(hashes(args.paths, args.tree), indent=0, sort_keys=True))
        return 0
    if args.command == "forget":
        log(f"forgot {len(forget(args.manifest, args.paths))} path(s)")
        return 0
    try:
        payload = json.loads(sys.stdin.read(16 * 1024 * 1024))
    except ValueError:
        log("stdin wasn't JSON")
        return 2
    ok, lines = record(args.manifest, payload, tree=args.tree)
    for line in lines:
        log(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
