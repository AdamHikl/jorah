"""A JORAH STORAGE card batch: incoming/card-YYYYMMDD-HHMMSS/, written by the Windows watcher.

The watcher copies the card's video, sound and .json files here, keeping their card paths, and
writes card.json last (jorah-media/card@1: each file's path, size, SHA-256 and mtime). The batch
is not a take. This module checks every file against card.json, splits the batch into takes, and
spools each take with spool.ingest_take, which checks the SHA-256 again while it copies:

1. A teleprompter take folder, one that directly holds a jorah-hud/take-audio@1 sidecar (the HUD
   copies takes to "Jorah Takes/<project>-<n>/"), is one take, named after the folder.
2. A loose clip, at the card's root or in a camera folder (DCIM, PRIVATE, AVCHD), joins the
   teleprompter take it overlaps in time (its creation time and length against the sidecar's
   start_time and the WAV's length, with card_join_slack_s of slack).
3. Every other folder on the card is one video, named after the folder.
4. The loose clips left over form one take per run of clips with gaps under card_group_gap_s,
   named clips-YYYYMMDD-HHMMSS (UTC of the first clip).

The result goes to state/cards/<card-id>.json (jorah-media/card-result@1): for each card path its
take, its path inside the take, the SHA-256 the spool holds, and a status. The watcher reads it
on a later insert and deletes a file from the card's imported/ folder only when this file says
"spooled" with the same SHA-256. The split is kept there too, so a retry (for space, say) puts
each file in the take it was given the first time. Originals leave incoming only once spooled."""
import json
import os
import re
from datetime import timedelta
from pathlib import PurePosixPath

from . import pair, probe, scan, spool

SCHEMA = "jorah-media/card@1"
RESULT_SCHEMA = "jorah-media/card-result@1"
TAKE_AUDIO = "jorah-hud/take-audio@1"
CARD_JSON_MAX = 16 << 20
_SHA = re.compile(r"^[0-9a-f]{64}$")


class CardError(ValueError):
    pass


def result_path(cfg, card_id: str):
    return cfg.state / "cards" / f"{card_id}.json"


def read_card_json(path) -> dict:
    """card.json, checked. Raises CardError with a sentence for Adam."""
    try:
        if path.stat().st_size > CARD_JSON_MAX:
            raise CardError("card.json is over 16 MB")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, UnicodeDecodeError) as e:
        if isinstance(e, CardError):
            raise
        raise CardError(f"card.json is not readable JSON ({type(e).__name__})") from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise CardError(f"card.json is not {SCHEMA}")
    files = data.get("files")
    if not isinstance(files, list):
        raise CardError("card.json has no files list")
    out, seen = [], set()
    for f in files:
        if not isinstance(f, dict):
            raise CardError("card.json has a file entry that is not an object")
        p, size, sha = f.get("path"), f.get("size"), f.get("sha256")
        if not safe_path(p):
            raise CardError(f"card.json names an unsafe path: {str(p)[:80]!r}")
        if not isinstance(size, int) or size < 0 or not isinstance(sha, str) \
                or not _SHA.match(sha.lower()):
            raise CardError(f"card.json has no size or SHA-256 for {p}")
        if p.lower() in seen:
            raise CardError(f"card.json lists {p} twice")
        seen.add(p.lower())
        out.append({"path": p, "size": size, "sha256": sha.lower(), "mtime": f.get("mtime")})
    skipped = data.get("skipped") if isinstance(data.get("skipped"), list) else []
    return {"label": _s(data.get("label")), "volume_serial": _s(data.get("volume_serial")),
            "started_at": _s(data.get("started_at")), "finished_at": _s(data.get("finished_at")),
            "files": out, "skipped": len(skipped)}


def _s(v):
    return v[:200] if isinstance(v, str) else None


def safe_path(p) -> bool:
    if not isinstance(p, str) or not p or len(p) > 1024 or "\\" in p or "\0" in p:
        return False
    parts = p.split("/")
    return not (p.startswith("/") or ":" in parts[0]
                or any(x in ("", ".", "..") for x in parts))


# ---- the split -----------------------------------------------------------------------------

def _parent(p: str) -> str:
    return str(PurePosixPath(p).parent) if "/" in p else ""


def _tid(name: str) -> str:
    return scan.take_id("dir:" + name, None)


def _window(sidecar: dict, wav: dict, local_tz):
    """(start, length_s) of a teleprompter take, or None. The sidecar has no length, so the
    WAV's probe gives it; the last line's time is the fallback."""
    start = probe.parse_time(sidecar.get("start_time"), local_tz)
    if start is None:
        return None
    length = pair._dur((wav or {}).get("probe"))
    if length is None:
        ts = [x["t"] for x in sidecar.get("lines", [])]
        length = float(max(ts)) if ts else 0.0
    return start, length


def plan(files: dict, sidecars: dict, cfg, card_id: str) -> dict:
    """files: {card_path: {"kind", "size", "probe" (video/audio), "source_mtime"}}.
    sidecars: {card_path: parsed sidecar}. Returns {card_path: (take_id, rel_in_take)}."""
    loose_dirs = {d.lower() for d in cfg.card_loose_dirs}
    slack = cfg.card_join_slack_s
    # 1. Teleprompter take folders.
    tp_dirs = {_parent(p) for p, s in sidecars.items() if s.get("schema") == TAKE_AUDIO}
    tp_dirs.discard("")  # a take-audio sidecar at the card's root is a loose file, not a folder
    groups = {}  # group key -> {"name": take name, "members": {card_path: rel}}
    def add(gkey, name, path, rel):
        groups.setdefault(gkey, {"name": name, "members": {}})["members"][path] = rel
    loose = []
    for p in sorted(files):
        d = _parent(p)
        anc = d
        while anc and anc not in tp_dirs:
            anc = _parent(anc)
        if anc:
            add("tp:" + anc, PurePosixPath(anc).name, p, p[len(anc) + 1:])
        elif d == "" or d.split("/")[0].lower() in loose_dirs:
            loose.append(p)
        else:  # 3. any other folder is one video
            add("dir:" + d, PurePosixPath(d).name, p, PurePosixPath(p).name)
    # 2. Loose clips join the teleprompter take they overlap.
    windows = {}
    for d in tp_dirs:
        for sp, s in sidecars.items():
            if _parent(sp) != d or s.get("schema") != TAKE_AUDIO:
                continue
            wav = files.get(f"{d}/{s.get('audio_file')}") if s.get("audio_file") else None
            w = _window(s, wav, cfg.local_tz)
            if w:
                windows[d] = w
    timed, undated, loose_side = [], [], []
    for p in loose:
        f = files[p]
        if f["kind"] not in ("video", "audio"):
            loose_side.append(p)
            continue
        t, _basis = pair.clip_start(f)
        length = pair._dur(f.get("probe")) or 0.0
        if t is None:
            undated.append(p)
            continue
        best, best_overlap = None, 0.0
        for d, (w0, wlen) in sorted(windows.items()):
            lo = max(t, w0 - timedelta(seconds=slack))
            hi = min(t + timedelta(seconds=length), w0 + timedelta(seconds=wlen + slack))
            overlap = (hi - lo).total_seconds()
            if overlap > best_overlap or (best is None and overlap >= 0 and length == 0):
                best, best_overlap = d, overlap
        if best is not None:
            add("tp:" + best, PurePosixPath(best).name, p, PurePosixPath(p).name)
        else:
            timed.append((t, length, p))
    # 4. The rest, chained by time.
    timed.sort()
    end = None
    gkey = None
    for t, length, p in timed:
        if end is None or (t - end).total_seconds() > cfg.card_group_gap_s:
            gkey = "clips:" + t.strftime("%Y%m%d-%H%M%S")
        add(gkey, "clips-" + t.strftime("%Y%m%d-%H%M%S"), p, PurePosixPath(p).name)
        e = t + timedelta(seconds=length)
        end = e if end is None or e > end else end
    for p in undated:
        add("card", card_id, p, PurePosixPath(p).name)
    # A loose sidecar goes with the media file of the same stem, else with the card's own take.
    where = {p: g for g, v in groups.items() for p in v["members"]}
    for p in loose_side:
        stem = PurePosixPath(p).stem.lower()
        match = next((where[q] for q in sorted(where)
                      if _parent(q) == _parent(p) and PurePosixPath(q).stem.lower() == stem), None)
        g = match or "card"
        add(g, groups[g]["name"] if g in groups else card_id, p, PurePosixPath(p).name)
    # Names: unique take ids within the card, unique rels within a take.
    out, used = {}, set()
    for gkey in sorted(groups):
        g = groups[gkey]
        tid, n = _tid(g["name"]), 2
        while tid in used:
            tid, n = f"{_tid(g['name'])}-{n}", n + 1
        used.add(tid)
        rels = {}
        for p, rel in g["members"].items():
            rels.setdefault(rel.lower(), []).append(p)
        for p, rel in g["members"].items():
            out[p] = (tid, p if len(rels[rel.lower()]) > 1 else rel)
    return out


# ---- ingest --------------------------------------------------------------------------------

def _probe_for_split(cfg, path):
    data, _err = probe.run_ffprobe(cfg.ffprobe, path)
    return probe.summarize(data) if data else None


def ingest_card(cfg, key, folder, entries, now=None, log=print, decode=None) -> dict:
    """Returns {"status", "message"} like spool.ingest_group: "refused" and "settling" mean try
    again later; "done", "question" and "error" mean this signature has been dealt with."""
    now = now or spool.utcnow()
    card_id = key.split(":", 1)[1]
    source = f"incoming/{card_id}"
    rpath = result_path(cfg, card_id)
    try:
        old = json.loads(rpath.read_text())
    except (OSError, ValueError):
        old = {}
    old_files = old.get("files", {}) if isinstance(old, dict) else {}
    result = {"schema": RESULT_SCHEMA, "card": card_id, "status": "waiting",
              "created_at": old.get("created_at") or spool.iso(now), "updated_at": None,
              "questions": [], "notes": [], "takes": {}, "files": {}}
    try:
        cj = read_card_json(folder / scan.CARD_JSON)
    except CardError as e:
        result.update(status="question", questions=[f"{e}; nothing was spooled, and the files "
                                                    "stay on the card and in incoming"])
        _write_result(cfg, rpath, result)
        return {"status": "question", "message": str(e)}
    result.update({k: cj[k] for k in ("label", "volume_serial", "started_at", "finished_at")})
    if cj["skipped"]:
        result["notes"].append(f"{cj['skipped']} file(s) stayed on the card (not video, sound "
                               "or .json); the watcher listed them")
    present = {e.rel: e for e in entries if e.rel != scan.CARD_JSON}
    listed = {f["path"]: f for f in cj["files"]}
    by_lower = {p.lower(): p for p in present}
    questions = result["questions"]
    files, sidecars, todo = {}, {}, {}
    for p, f in sorted(listed.items()):
        prev = old_files.get(p) or {}
        rec = {"take": prev.get("take"), "media": prev.get("media"), "sha256": None,
               "card_sha256": f["sha256"], "size": f["size"], "status": "missing"}
        result["files"][p] = rec
        e = present.get(p) or present.get(by_lower.get(p.lower(), ""))
        if e is None:
            if prev.get("status") == "spooled":
                rec.update(status="spooled", sha256=prev.get("sha256"))
            else:
                questions.append(f"{p}: listed in card.json but not in {source}; copy the card again")
            continue
        if e.kind in ("symlink", "special"):
            rec["status"] = "refused"
            questions.append(f"{p}: not a regular file; it was left in {source}")
            continue
        if e.size != f["size"]:
            rec["status"] = "mismatch"
            questions.append(f"{p}: {e.size} bytes in incoming but {f['size']} on the card; copy "
                             "it again from the card's imported folder")
            continue
        if prev.get("status") == "mismatch" and prev.get("mtime_ns") == e.mtime_ns:
            rec["status"] = "mismatch"  # the same bytes again: don't copy them a second time
            questions.append(f"{p}: the copy's SHA-256 differs from the card's; copy it again "
                             "from the card's imported folder")
            continue
        kind = e.kind
        if kind == "junk":
            rec["status"] = "junk"
            continue
        info = {"kind": kind, "size": e.size, "source_mtime": e.mtime_ns / 1e9}
        if kind in ("video", "audio"):
            info["probe"] = _probe_for_split(cfg, folder / e.rel)
        elif kind == "sidecar":
            sidecars[p] = spool._read_sidecar(folder / e.rel)
        files[p] = info
        todo[p] = e
    listed_lower = {p.lower() for p in listed}
    for rel, e in sorted(present.items()):
        if rel.lower() not in listed_lower:
            if e.kind == "junk":
                continue
            result["files"][rel] = {"take": None, "media": None, "sha256": None,
                                    "status": "unlisted"}
            questions.append(f"{rel}: in {source} but not in card.json, so it can't be checked; "
                             "it stays there")
    # The split, keeping what an earlier run decided.
    split = plan(files, sidecars, cfg, card_id) if files else {}
    for p in todo:
        prev = old_files.get(p) or {}
        if prev.get("take") and prev.get("media"):
            split[p] = (prev["take"], prev["media"])
    by_take = {}
    for p, (tid, rel) in split.items():
        result["files"][p].update(take=tid, media=rel)
        by_take.setdefault(tid, []).append(p)
    junk = [(e, folder / e.rel) for e in entries if e.kind == "junk"]
    retry = None
    for i, tid in enumerate(sorted(by_take)):
        items = [(scan.Entry(split[p][1], todo[p].size, todo[p].mtime_ns, files[p]["kind"]),
                  folder / todo[p].rel) for p in sorted(by_take[tid])]
        res = spool.ingest_take(cfg, tid, source, items, junk=junk if i == 0 else (),
                                now=now, log=log, decode=decode,
                                expect={split[p][1]: listed[p]["sha256"] for p in by_take[tid]},
                                origin={split[p][1]: {"card": card_id, "path": p}
                                        for p in by_take[tid]})
        result["takes"][tid] = res["status"]
        man = spool.read_manifest(cfg.spool / tid) or {"files": {}}
        for p in by_take[tid]:
            rel = split[p][1]
            st = res["files"].get(rel)
            rec = result["files"][p]
            if st == "spooled":
                rec.update(status="spooled", sha256=man["files"].get(rel, {}).get("sha256"))
            elif st == "mismatch":
                rec.update(status="mismatch", mtime_ns=todo[p].mtime_ns)
                questions.append(f"{p}: the copy's SHA-256 differs from the card's; copy it "
                                 "again from the card's imported folder")
            elif st == "conflict":
                rec["status"] = "conflict"
                questions.append(f"{p}: take {tid} already has a different {rel}; rename it on "
                                 "the card and insert it again")
            else:
                rec["status"] = "pending"
        if res["status"] in ("refused", "settling") and retry is None:
            retry = res
    left = [p for p, r in result["files"].items() if r["status"] not in ("spooled", "junk")]
    if retry:
        result["status"] = "waiting"
        result["questions"] = questions
        _write_result(cfg, rpath, result)
        return {"status": retry["status"], "message": retry["message"]}
    result["status"] = "question" if questions else "done"
    if not left:
        _write_result(cfg, rpath, result)  # the result first: it's the watcher's proof
        _keep_card_json(cfg, folder, card_id)
        spool._remove_empty_dirs(folder)
    else:
        _write_result(cfg, rpath, result)
    log(f"{card_id}: {result['status']}, {sum(1 for r in result['files'].values() if r['status'] == 'spooled')}"
        f" of {len(listed)} file(s) spooled into {len(by_take)} take(s)")
    return {"status": result["status"], "message": "; ".join(questions[:3])}


def _write_result(cfg, rpath, result):
    result["updated_at"] = spool.iso(spool.utcnow())
    rpath.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(rpath.parent, 0o755)  # the watcher reads it from Windows as the jorah user
    spool.write_json(rpath, result)  # 0644


def _keep_card_json(cfg, folder, card_id):
    src = folder / scan.CARD_JSON
    dst = cfg.state / "cards" / f"{card_id}.card.json"
    try:
        if not dst.exists():
            dst.write_bytes(src.read_bytes())
        os.unlink(src)
    except OSError:
        pass


def summary(cfg) -> list:
    out = []
    d = cfg.state / "cards"
    if not d.exists():
        return out
    for p in sorted(d.glob("card-*.json")):
        if p.name.endswith(".card.json"):
            continue
        try:
            r = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(r, dict) or r.get("schema") != RESULT_SCHEMA:
            continue
        fs = r.get("files", {}).values()
        out.append({"card": r.get("card"), "status": r.get("status"),
                    "files": len(r.get("files", {})),
                    "spooled": sum(1 for f in fs if f.get("status") == "spooled"),
                    "takes": sorted(r.get("takes", {})), "questions": r.get("questions", []),
                    "updated_at": r.get("updated_at")})
    return out
