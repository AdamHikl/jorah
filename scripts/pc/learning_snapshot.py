#!/usr/bin/env python3
"""Snapshots of the files the learning loop writes, so any learned change can be undone (L4).

Contract: docs/contracts/jorah-learning-v1.md section 5. The promoter takes a snapshot before every
write and doesn't write when this exits non-zero.

  take --reason TEXT [--json]      Copy the covered files into a new snapshot. Keeps the newest 30.
  restore ID [--dry-run] [--json]  Put the covered files back as they were in snapshot ID: changed
                                   files rewritten, files created since then removed. A restore first
                                   takes a snapshot ("pre-restore ID") so it can itself be undone.
  list [--json]                    The snapshots, newest first.

Covered, and nothing else: <workspace>/LESSONS.md, <workspace>/MEMORY.md, <workspace>/memory/inbox/
and main's workshop skills folder. Symlinks are never followed or copied, and a restore refuses to
write over one. A restore checks every path and every stored copy's SHA-256 before it writes
anything, writes each file atomically and rolls back the files it already wrote if a step fails.
Never prints file contents.

Environment (for tests): JORAH_WORKSPACE (default ~/workspace), JORAH_WORKSHOP_SKILLS (default
~/.openclaw-jorah/agents/main/agent/workshop-skills), JORAH_SNAPSHOTS (default ~/.jorah-brain/snapshots).
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time

KEEP = 30
REASON_MAX = 200
MAX_RESTORE_BYTES = 256 * 1024 * 1024
ID_PATTERN = re.compile(r"S-\d{8}T\d{6}Z(-\d+)?")
# Logical path -> (anchor, path under the anchor, kind). Anchors are "workspace" and "workshop".
COVERED = (
    ("workspace/LESSONS.md", "workspace", "LESSONS.md", "file"),
    ("workspace/MEMORY.md", "workspace", "MEMORY.md", "file"),
    ("workspace/memory/inbox", "workspace", "memory/inbox", "dir"),
    ("workshop-skills", "workshop", "", "dir"),
)


class SnapshotError(Exception):
    pass


def default_paths():
    home = os.path.expanduser("~")
    return {
        "workspace": os.environ.get("JORAH_WORKSPACE") or os.path.join(home, "workspace"),
        "workshop": os.environ.get("JORAH_WORKSHOP_SKILLS")
        or os.path.join(home, ".openclaw-jorah/agents/main/agent/workshop-skills"),
        "snapshots": os.environ.get("JORAH_SNAPSHOTS") or os.path.join(home, ".jorah-brain/snapshots"),
    }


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
    relative-path order. Symlinks are skipped. None when path is missing or not a folder.
    services/jorah-watchdog/drift.py has a copy of this; a test keeps them the same."""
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


def _anchor_dir(paths, anchor):
    return paths["workspace"] if anchor == "workspace" else paths["workshop"]


def covered_files(paths):
    """({logical path: absolute path} of the covered regular files, [covered roots absent])."""
    found, absent = {}, []
    for logical, anchor, rel, kind in COVERED:
        full = os.path.join(_anchor_dir(paths, anchor), rel) if rel else _anchor_dir(paths, anchor)
        if kind == "file":
            if not os.path.islink(full) and os.path.isfile(full):
                found[logical] = full
            else:
                absent.append(logical)
            continue
        if os.path.islink(full) or not os.path.isdir(full):
            absent.append(logical)
            continue
        for root, dirs, files in os.walk(full):
            dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(root, d)))
            for name in files:
                path = os.path.join(root, name)
                if os.path.islink(path) or not os.path.isfile(path):
                    continue
                found[logical + "/" + os.path.relpath(path, full).replace(os.sep, "/")] = path
    return found, absent


def target_for(paths, logical):
    """The absolute path a manifest's logical path restores to. Raises SnapshotError when the path
    isn't in the covered set, or anything on the way to it is a symlink or not a folder."""
    if not isinstance(logical, str) or not logical or "\\" in logical or "\0" in logical:
        raise SnapshotError("bad path in manifest")
    parts = logical.split("/")
    if logical.startswith("/") or any(p in ("", ".", "..") for p in parts) or os.path.normpath(logical) != logical:
        raise SnapshotError(f"path outside the covered set: {logical[:120]}")
    for root, anchor, rel, kind in COVERED:
        if (kind == "file" and logical == root) or (kind == "dir" and logical.startswith(root + "/")):
            base = _anchor_dir(paths, anchor)
            rest = (rel.split("/") if rel else []) + ([] if kind == "file" else parts[len(root.split("/")):])
            break
    else:
        raise SnapshotError(f"path outside the covered set: {logical[:120]}")
    current = base
    for part in rest[:-1]:
        current = os.path.join(current, part)
        if os.path.islink(current) or (os.path.lexists(current) and not os.path.isdir(current)):
            raise SnapshotError(f"not a plain folder on the way to {logical}")
    target = os.path.join(current, rest[-1])
    if os.path.islink(target):
        raise SnapshotError(f"refusing to restore over a symlink: {logical}")
    if os.path.lexists(target) and not os.path.isfile(target):
        raise SnapshotError(f"not a regular file: {logical}")
    real_base = os.path.realpath(base)
    if not os.path.realpath(target).startswith(real_base.rstrip("/") + "/"):
        raise SnapshotError(f"path outside the covered set: {logical[:120]}")
    return target


def _read_nofollow(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as handle:
        return handle.read()


def _mkdirs(path):
    """Creates missing folders mode 700. Returns those it created, outermost first."""
    created = []
    current = path
    while not os.path.isdir(current):
        created.append(current)
        current = os.path.dirname(current)
    for folder in reversed(created):
        os.mkdir(folder, 0o700)
        os.chmod(folder, 0o700)
    return list(reversed(created))


def _write_atomic(path, data, mode=0o600):
    """Temp file in the target's folder, fsync, then os.replace."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".snap-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise


def clean_reason(reason):
    text = "".join(ch for ch in str(reason or "") if ch.isprintable())
    return text[:REASON_MAX]


def _id_key(snap_id):
    suffix = snap_id.partition("Z-")[2]
    return (snap_id[:18], int(suffix) if suffix else 1)


def snapshot_ids(snapshots):
    try:
        names = os.listdir(snapshots)
    except FileNotFoundError:
        return []
    ids = [n for n in names if ID_PATTERN.fullmatch(n) and not os.path.islink(os.path.join(snapshots, n))
           and os.path.isdir(os.path.join(snapshots, n))]
    return sorted(ids, key=_id_key)


def _new_id(snapshots, now):
    base = "S-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now))
    snap_id, n = base, 1
    while os.path.lexists(os.path.join(snapshots, snap_id)) or os.path.lexists(
            os.path.join(snapshots, ".tmp-" + snap_id)):
        n += 1
        snap_id = f"{base}-{n}"
    return snap_id


def prune(snapshots, keep=KEEP, protect=()):
    """Deletes the oldest snapshots beyond `keep`, never one in `protect`."""
    ids = snapshot_ids(snapshots)
    extra = len(ids) - keep
    for snap_id in [i for i in ids if i not in protect][:max(extra, 0)]:
        shutil.rmtree(os.path.join(snapshots, snap_id))


def take(paths, reason, now=None, protect=()):
    """Takes a snapshot. Returns {"v":1,"id":...,"files":N}. Raises on any failure."""
    now = time.time() if now is None else now
    snapshots = paths["snapshots"]
    _mkdirs(snapshots)
    if os.path.islink(snapshots):
        raise SnapshotError("snapshots folder is a symlink")
    snap_id = _new_id(snapshots, now)
    tmp = os.path.join(snapshots, ".tmp-" + snap_id)
    os.mkdir(tmp, 0o700)
    try:
        found, absent = covered_files(paths)
        entries = {}
        for logical, source in sorted(found.items()):
            data = _read_nofollow(source)
            dest = os.path.join(tmp, "files", logical)
            _mkdirs(os.path.dirname(dest))
            _write_atomic(dest, data)
            entries[logical] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
                                "mode": os.lstat(source).st_mode & 0o777}
        manifest = {"v": 1, "id": snap_id, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                    "reason": clean_reason(reason), "files": entries, "absent": absent}
        _write_atomic(os.path.join(tmp, "manifest.json"), json.dumps(manifest, indent=1, sort_keys=True).encode())
        os.rename(tmp, os.path.join(snapshots, snap_id))
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    prune(snapshots, protect=protect)
    return {"v": 1, "id": snap_id, "files": len(entries)}


def load_manifest(paths, snap_id):
    if not isinstance(snap_id, str) or not ID_PATTERN.fullmatch(snap_id):
        raise SnapshotError("not a snapshot id")
    folder = os.path.join(paths["snapshots"], snap_id)
    if os.path.islink(folder) or not os.path.isdir(folder):
        raise SnapshotError(f"no snapshot {snap_id}")
    try:
        manifest = json.loads(_read_nofollow(os.path.join(folder, "manifest.json")))
    except (OSError, ValueError) as error:
        raise SnapshotError(f"unreadable manifest ({type(error).__name__})") from None
    if not isinstance(manifest, dict) or manifest.get("v") != 1 or manifest.get("id") != snap_id \
            or not isinstance(manifest.get("files"), dict):
        raise SnapshotError("manifest isn't a v1 snapshot manifest")
    return folder, manifest


def restore(paths, snap_id, dry_run=False, now=None):
    """Restores snapshot snap_id. Verifies everything first; rolls back on a failure mid-way."""
    folder, manifest = load_manifest(paths, snap_id)
    wanted, total = {}, 0
    for logical, entry in sorted(manifest["files"].items()):
        target = target_for(paths, logical)
        if not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str):
            raise SnapshotError(f"bad manifest entry: {logical}")
        try:
            data = _read_nofollow(os.path.join(folder, "files", logical))
        except OSError as error:
            raise SnapshotError(f"stored copy unreadable ({type(error).__name__}): {logical}") from None
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise SnapshotError(f"stored copy doesn't match its hash: {logical}")
        total += len(data)
        if total > MAX_RESTORE_BYTES:
            raise SnapshotError("snapshot too large to restore")
        mode = entry.get("mode")
        mode = mode & 0o777 if isinstance(mode, int) and not isinstance(mode, bool) else 0o600
        wanted[logical] = (target, data, mode, entry["sha256"])
    current, _ = covered_files(paths)
    restored = [lg for lg, (target, _, _, digest) in wanted.items() if sha256_file(target) != digest]
    removed = sorted(lg for lg in current if lg not in wanted)
    for logical in removed:
        target_for(paths, logical)
    result = {"v": 1, "id": snap_id, "dry_run": bool(dry_run), "restored": restored, "removed": removed,
              "unchanged": len(wanted) - len(restored)}
    if dry_run or not (restored or removed):
        return result
    result["pre_restore"] = take(paths, f"pre-restore {snap_id}", now=now, protect=(snap_id,))["id"]
    done, created = [], []
    try:
        for logical in restored:
            target, data, mode, _ = wanted[logical]
            pre = (_read_nofollow(target), os.lstat(target).st_mode & 0o777) if os.path.lexists(target) else None
            created += _mkdirs(os.path.dirname(target))
            _write_atomic(target, data, mode)
            done.append((target, pre))
        for logical in removed:
            target = current[logical]
            pre = (_read_nofollow(target), os.lstat(target).st_mode & 0o777)
            os.unlink(target)
            done.append((target, pre))
    except BaseException as error:
        problems = _rollback(done, created)
        detail = f"; rollback failed for {problems} file(s)" if problems else "; rolled back"
        raise SnapshotError(f"restore failed ({type(error).__name__}){detail}") from None
    return result


def _rollback(done, created):
    problems = 0
    for target, pre in reversed(done):
        try:
            if pre is None:
                if os.path.lexists(target):
                    os.unlink(target)
            else:
                _write_atomic(target, pre[0], pre[1])
        except OSError:
            problems += 1
    for folder in reversed(created):
        try:
            os.rmdir(folder)
        except OSError:
            pass
    return problems


def list_snapshots(paths):
    out = []
    for snap_id in reversed(snapshot_ids(paths["snapshots"])):
        try:
            _, manifest = load_manifest(paths, snap_id)
            out.append({"id": snap_id, "ts": manifest.get("ts"), "reason": manifest.get("reason"),
                        "files": len(manifest["files"])})
        except SnapshotError:
            out.append({"id": snap_id, "ts": None, "reason": None, "files": None})
    return {"v": 1, "snapshots": out}


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(
        prog="learning_snapshot.py", description=__doc__.split("\n\n")[0],
        epilog="Environment: JORAH_WORKSPACE, JORAH_WORKSHOP_SKILLS, JORAH_SNAPSHOTS override the paths.")
    sub = parser.add_subparsers(dest="command", required=True)
    p_take = sub.add_parser("take")
    p_take.add_argument("--reason", required=True)
    p_take.add_argument("--json", action="store_true")
    p_restore = sub.add_parser("restore")
    p_restore.add_argument("id")
    p_restore.add_argument("--dry-run", action="store_true")
    p_restore.add_argument("--json", action="store_true")
    p_list = sub.add_parser("list")
    p_list.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    paths = default_paths()
    try:
        if args.command == "take":
            out = take(paths, args.reason)
            text = f"took {out['id']} ({out['files']} files)"
        elif args.command == "restore":
            out = restore(paths, args.id, args.dry_run)
            verb = "would restore" if args.dry_run else "restored"
            text = (f"{verb} {len(out['restored'])}, removed {len(out['removed'])}, "
                    f"unchanged {out['unchanged']} from {out['id']}")
        else:
            out = list_snapshots(paths)
            text = "\n".join(f"{s['id']}  {s['files']} files  {s['reason']}" for s in out["snapshots"])
    except (SnapshotError, OSError, ValueError) as error:
        message = str(error) if isinstance(error, SnapshotError) else f"{type(error).__name__}"
        if args.json:
            print(json.dumps({"v": 1, "ok": False, "error": message}))
        else:
            print(f"error: {message}", file=sys.stderr)
        return 1
    print(json.dumps(out) if args.json else text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
