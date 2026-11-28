"""The leak gate itself (issue #29, ADR 0013 point 6).

`check()` reads one render's frames and its transcript, and returns the `gates.json` record
(`jorah-media/leak-gate@1`):

- `pass`: every frame and the transcript were read and nothing matched.
- `fail`: something matched. Each hit is a rule id, a time code and a redacted hint.
- `unknown`: something could not be checked (no denylist, no OCR engine, gitleaks broken, frames
  missing, no transcript). Unknown is never pass.

Only `pass` with the same SHA-256 as the file being uploaded clears the upload pack (`cleared()`).
Nothing works around a failed gate: a new render gets a new gate run."""
import hashlib
import json
import math
import os
import secrets
import shutil
import tempfile
import time
from pathlib import Path

from . import denylist as dl
from . import text as tx
from . import transcript as tr
from .leaks import Gitleaks, LeaksError
from .media import FfmpegFrames, MediaError, OcrError, TesseractOcr

SCHEMA = "jorah-media/leak-gate@1"
EXIT = {"pass": 0, "fail": 1, "unknown": 2}


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def default_deps(cfg):
    return {
        "frames": FfmpegFrames(cfg.ffmpeg, cfg.ffprobe, cfg.frame_interval_s, cfg.scene_threshold,
                               cfg.ocr_scale, cfg.chunk_s),
        "ocr": TesseractOcr(cfg.tesseract, cfg.ocr_lang, cfg.ocr_psm),
        "gitleaks": Gitleaks(cfg.gitleaks, cfg.gitleaks_config, tmp_root=cfg.tmp_dir),
        "denylist": lambda: dl.load(cfg.denylist_path, cfg.denylist_require_root),
    }


def _canary_word() -> str:
    # Letters OCR doesn't confuse, so a miss means the engine is broken, not a look-alike.
    return "LEAKGATE" + "".join(secrets.choice("ACDEFHJKMNPRTUVWXY") for _ in range(6))


def _merge(raw, gap):
    """Frame hits of one rule within `gap` seconds of each other become one time range."""
    out = []
    for h in sorted(raw, key=lambda h: (h["rule"], h["source"], h["at"])):
        last = out[-1] if out else None
        if (last and last["rule"] == h["rule"] and last["source"] == h["source"] == "frame"
                and h["at"] - last["until"] <= gap):
            last["until"] = max(last["until"], h["until"])
            last["frames"] += 1
            continue
        out.append(dict(h))
    return sorted(out, key=lambda h: (h["at"], h["rule"]))


def check(video, transcript_path, cfg, deps=None) -> dict:
    deps = deps or default_deps(cfg)
    rec = {"schema": SCHEMA, "status": "unknown",
           "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "render": {"path": str(video), "sha256": None, "duration_s": None},
           "transcript": {"path": str(transcript_path) if transcript_path else None,
                          "sha256": None, "units": None},
           "tools": {}, "denylist": {"path": cfg.denylist_path, "entries": None},
           "coverage": {"interval_s": cfg.frame_interval_s, "frames_expected": None,
                        "frames_read": 0, "scene_frames": 0},
           "hits": [], "problems": []}
    problems = rec["problems"]

    # 1. Everything the gate depends on, before reading a single frame.
    deny = None
    try:
        deny = deps["denylist"]()
        rec["denylist"]["entries"] = len(deny)
    except dl.DenylistError as e:
        problems.append(f"denylist: {e}")
    for name in ("ocr", "gitleaks"):
        try:
            rec["tools"][name] = deps[name].version()
        except (OcrError, LeaksError) as e:
            problems.append(f"{name}: {e}")
    if not Path(video).is_file():
        problems.append("the render is not a file")
    if problems:
        return rec
    rec["render"]["sha256"] = sha256_file(video)

    frames, ocr = deps["frames"], deps["ocr"]
    raw_hits, gl_units, gl_where = [], {}, {}
    tmp = tempfile.mkdtemp(prefix="leakgate-", dir=cfg.tmp_dir)
    os.chmod(tmp, 0o700)
    try:
        # 2. Proof that OCR reads at all.
        if cfg.ocr_canary:
            word = _canary_word()
            try:
                frames.canary(word, Path(tmp) / "canary.png")
                if tx.fold(word) not in tx.fold(ocr.read(Path(tmp) / "canary.png")):
                    problems.append("ocr: the engine did not read the canary frame")
            except (MediaError, OcrError) as e:
                problems.append(f"ocr canary: {e}")
            if problems:
                return rec

        # 3. Frames: every interval_s and at each scene change.
        try:
            duration = frames.duration(video)
            rec["render"]["duration_s"] = round(duration, 3)
            expected = math.ceil(duration / cfg.frame_interval_s - 1e-9)
            rec["coverage"]["frames_expected"] = expected
            for chunk in frames.chunks(video, tmp, duration):
                for t, path, kind in chunk:
                    text = ocr.read(path)
                    if kind == "interval":
                        rec["coverage"]["frames_read"] += 1
                    else:
                        rec["coverage"]["scene_frames"] += 1
                    t = round(t, 2)
                    for h in tx.scan(text, deny):
                        raw_hits.append({"rule": h.rule, "source": "frame", "at": t, "until": t,
                                         "frames": 1, "hint": h.hint})
                    key = f"f{len(gl_units)}"
                    gl_units[key] = tx.forms(text)
                    gl_where[key] = ("frame", t, t)
            if rec["coverage"]["frames_read"] < expected - 1:
                problems.append(f"only {rec['coverage']['frames_read']} of {expected} frames "
                                "were read")
        except (MediaError, OcrError) as e:
            problems.append(f"frames: {e}")

        # 4. The transcript.
        if not transcript_path:
            problems.append("transcript: none given, so speech was not checked")
        else:
            try:
                units = tr.load(transcript_path)
                rec["transcript"]["sha256"] = sha256_file(transcript_path)
                rec["transcript"]["units"] = len(units)
                for u in tr.with_neighbours(units):
                    a, b = round(u.start, 2), round(u.end, 2)
                    for h in tx.scan(u.text, deny, speech=True):
                        raw_hits.append({"rule": h.rule, "source": "transcript", "at": a,
                                         "until": b, "frames": 0, "hint": h.hint})
                    key = f"t{len(gl_units)}"
                    gl_units[key] = tx.forms(u.text, speech=True)
                    gl_where[key] = ("transcript", a, b)
            except tr.TranscriptError as e:
                problems.append(f"transcript: {e}")

        # 5. gitleaks over everything read, in one run.
        try:
            for key, rules in deps["gitleaks"].scan(gl_units).items():
                source, a, b = gl_where[key]
                for r in rules:
                    raw_hits.append({"rule": f"gitleaks-{r}", "source": source, "at": a, "until": b,
                                     "frames": 1 if source == "frame" else 0,
                                     "hint": "gitleaks finding, redacted"})
        except LeaksError as e:
            problems.append(f"gitleaks: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # Transcript windows overlap their neighbours, so one spoken value can hit twice.
    seen, hits = set(), []
    for h in _merge(raw_hits, cfg.frame_interval_s * 2 + 0.01):
        k = (h["rule"], h["source"], h["at"])
        if k not in seen:
            seen.add(k)
            hits.append(h)
    rec["hits"] = hits
    rec["status"] = "fail" if hits else ("unknown" if problems else "pass")
    return rec


def check_take(take_dir, transcript_path, cfg, deps=None) -> dict:
    """An early check of a take's 1080p proxies from #25's spool (`take.json`, `take@1`).
    The gate that clears an upload runs on the final render; this only warns sooner."""
    rec = {"schema": SCHEMA + "/take", "status": "unknown", "take": str(take_dir), "clips": {},
           "problems": []}
    try:
        man = json.loads((Path(take_dir) / "take.json").read_text())
    except (OSError, json.JSONDecodeError):
        rec["problems"].append("no readable take.json")
        return rec
    if man.get("schema") != "jorah-media/take@1":
        rec["problems"].append("take.json is not jorah-media/take@1")
        return rec
    videos = [r for r, f in sorted(man.get("files", {}).items()) if f.get("kind") == "video"]
    if not videos:
        rec["problems"].append("the take has no video")
    for rel in videos:
        p = man.get("proxies", {}).get(rel, {})
        if p.get("status") != "done" or not p.get("path"):
            rec["clips"][rel] = {"status": "unknown", "problems": ["no finished proxy"]}
            continue
        rec["clips"][rel] = check(p["path"], transcript_path, cfg, deps)
    states = [c["status"] for c in rec["clips"].values()]
    if "fail" in states:
        rec["status"] = "fail"
    elif states and all(s == "pass" for s in states) and not rec["problems"]:
        rec["status"] = "pass"
    return rec


def write(rec, out_path):
    """gates.json, written whole or not at all, readable by owner and group only."""
    out = Path(out_path)
    tmp = out.with_name(out.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w") as f:
        json.dump(rec, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, out)


def cleared(gates_path, video) -> tuple:
    """(True, "") only for a `pass` record of this exact file. What the upload pack calls."""
    try:
        rec = json.loads(Path(gates_path).read_text())
    except (OSError, json.JSONDecodeError):
        return False, "no readable gates.json"
    if rec.get("schema") != SCHEMA:
        return False, "gates.json is not a leak-gate record"
    if rec.get("status") != "pass":
        return False, f"the leak gate is {rec.get('status', 'missing')}"
    if not Path(video).is_file() or rec.get("render", {}).get("sha256") != sha256_file(video):
        return False, "the gate was run on a different file"
    return True, ""
