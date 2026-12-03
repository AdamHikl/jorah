"""edit/overlays.json: graphics over the rough cut, addressed by phrase IDs or script lines.

    {"schema": "jorah-video/overlays@1",
     "script": "script.txt",                       # optional, relative to edit/; the default
     "overlays": [
       {"id": "o01", "type": "number_card",
        "from": {"line": 1}, "to": {"line": 2},    # or {"phrase": "p0003"}
        "lead_s": 0.0, "tail_s": 0.3,              # optional, 0-1 and 0-2
        "figure": "81 / 81", "caption": "attack runs blocked"}]}

An anchor never holds a timestamp. Code turns it into output time through the
kept segments, so a recut moves the overlay with its words, and an anchor whose
words were cut is an error, not a silent drift. `to` is optional: without it
the overlay ends with its `from` anchor; `duration_s` instead fixes the length.
A line is the Nth non-blank line of the script, as in the video's shot list.

Modes: "full" covers the frame (the voice carries on), "over" is a transparent
card over the talking head, "pip" is a smaller picture in a corner. Inserts
are muted: only the base audio (the Mac WAV) reaches the master.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import math
import os
import re
from fractions import Fraction
from pathlib import Path

SCHEMA = "jorah-video/overlays@1"
COMMON = {"id", "type", "from", "to", "duration_s", "lead_s", "tail_s"}
ACCENTS = {"teal", "blue", "green", "amber", "red", "violet"}
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
PHRASE_RE = re.compile(r"^p\d{4,}$")
ASSET_EXT = {
    "still": {".png", ".jpg", ".jpeg"},
    "insert": {".mp4", ".mov", ".m4v"},
}
MIN_S = 1.0
MAX_S = 60.0
LINE_MATCH = 0.5

# type -> (mode(s), required params, optional params). The PIL types mirror the
# signatures in jorah_graphics.overlays; tests/test_overlays.py keeps them equal.
TYPES: dict[str, tuple[tuple[str, ...], set[str], set[str]]] = {
    "title_card": (("full",), {"title"}, {"kicker", "subtitle", "accent"}),
    "lower_third": (("over",), {"name"}, {"role", "accent", "side"}),
    "number_card": (("full",), {"figure", "caption"}, {"kicker", "note", "accent"}),
    "before_after": (
        ("full",),
        set(),
        {"title", "before", "after", "rows", "before_label", "after_label", "show", "note", "accent"},
    ),
    "diagram": (("full",), {"nodes"}, {"heading", "kicker", "accent", "step"}),
    "code_callout": (("full",), {"lines"}, {"title", "caption", "side", "step"}),
    "still": (("full", "pip"), {"src"}, {"mode", "corner", "scale"}),
    "insert": (("full", "pip"), {"src"}, {"mode", "corner", "scale", "in_s"}),
}
PIL_TYPES = {"title_card", "lower_third", "number_card", "before_after", "diagram", "code_callout"}
MEDIA_TYPES = {"still", "insert"}
CORNERS = {"top_left", "top_right", "bottom_left", "bottom_right"}


class OverlayError(ValueError):
    """overlays.json is invalid or an anchor cannot be placed in the cut."""


def _norm(word: str) -> str:
    return re.sub(r"[^\w]+", "", word.lower().replace("’", "'"))


def script_lines(text: str) -> list[str]:
    """The non-blank lines of a script, as numbered in the shot list (1-based)."""
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def _num(ov: dict, key: str, lo: float, hi: float, where: str):
    v = ov[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise OverlayError(f"{where}: {key} must be a number from {lo} to {hi}")
    return float(v)


def safe_asset(rel, where: str) -> str:
    """A path inside edit/assets/: relative, no '..', no backslash, a known extension checked by type."""
    if not isinstance(rel, str) or not rel.startswith("assets/") or "\\" in rel or "\x00" in rel:
        raise OverlayError(f"{where}: src must be a path under assets/ (relative to edit/)")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise OverlayError(f"{where}: src {rel!r} must not contain empty, '.' or '..' parts")
    return rel


def _anchor(raw, where: str, key: str) -> dict:
    if not isinstance(raw, dict) or len(raw) != 1:
        raise OverlayError(f"{where}: {key} must be {{\"phrase\": \"p0001\"}} or {{\"line\": 3}}")
    (kind, val), = raw.items()
    if kind == "phrase":
        if not isinstance(val, str) or not PHRASE_RE.match(val):
            raise OverlayError(f"{where}: {key}.phrase must look like p0001")
    elif kind == "line":
        if isinstance(val, bool) or not isinstance(val, int) or val < 1:
            raise OverlayError(f"{where}: {key}.line must be a whole number from 1")
    else:
        raise OverlayError(f"{where}: {key} must use phrase or line, not {kind!r} (no timestamps)")
    return {kind: val}


def validate(doc) -> list[dict]:
    """Check the document's shape. Returns the overlays list. Unknown keys are errors."""
    if not isinstance(doc, dict):
        raise OverlayError("overlays.json must be an object")
    extra = set(doc) - {"schema", "script", "overlays"}
    if extra:
        raise OverlayError(f"overlays.json: unknown keys {sorted(extra)}")
    if doc.get("schema") != SCHEMA:
        raise OverlayError(f"overlays.json: schema must be {SCHEMA}")
    script = doc.get("script", "script.txt")
    if not isinstance(script, str) or "/" in script or "\\" in script or script in ("", ".", ".."):
        raise OverlayError("overlays.json: script must be a file name in edit/")
    ovs = doc.get("overlays")
    if not isinstance(ovs, list):
        raise OverlayError("overlays.json: overlays must be a list")
    seen: set[str] = set()
    for i, ov in enumerate(ovs):
        where = f"overlays[{i}]"
        if not isinstance(ov, dict):
            raise OverlayError(f"{where}: must be an object")
        oid = ov.get("id")
        if not isinstance(oid, str) or not ID_RE.match(oid):
            raise OverlayError(f"{where}: id must be 1-32 of a-z, 0-9, _ or -")
        if oid in seen:
            raise OverlayError(f"{where}: duplicate id {oid}")
        seen.add(oid)
        where = f"overlay {oid}"
        typ = ov.get("type")
        if not isinstance(typ, str) or typ not in TYPES:
            raise OverlayError(f"{where}: type must be one of {sorted(TYPES)}")
        modes, required, optional = TYPES[typ]
        params = set(ov) - COMMON
        if params - required - optional:
            raise OverlayError(f"{where}: unknown parameters {sorted(params - required - optional)}")
        if required - params:
            raise OverlayError(f"{where}: missing parameters {sorted(required - params)}")
        if "from" not in ov:
            raise OverlayError(f"{where}: needs from")
        _anchor(ov["from"], where, "from")
        if "to" in ov and "duration_s" in ov:
            raise OverlayError(f"{where}: give to or duration_s, not both")
        if "to" in ov:
            _anchor(ov["to"], where, "to")
        if "duration_s" in ov:
            _num(ov, "duration_s", MIN_S, MAX_S, where)
        if "lead_s" in ov:
            _num(ov, "lead_s", 0.0, 1.0, where)
        if "tail_s" in ov:
            _num(ov, "tail_s", 0.0, 2.0, where)
        if "accent" in ov and (not isinstance(ov["accent"], str) or ov["accent"] not in ACCENTS):
            raise OverlayError(f"{where}: accent must be one of {sorted(ACCENTS)}")
        mode = ov.get("mode", modes[0])
        if mode not in modes:
            raise OverlayError(f"{where}: mode must be one of {list(modes)}")
        if typ in MEDIA_TYPES:
            safe_asset(ov["src"], where)
            if Path(ov["src"]).suffix.lower() not in ASSET_EXT[typ]:
                raise OverlayError(f"{where}: a {typ} must be one of {sorted(ASSET_EXT[typ])}")
            if "corner" in ov and ov["corner"] not in CORNERS:
                raise OverlayError(f"{where}: corner must be one of {sorted(CORNERS)}")
            if "scale" in ov:
                _num(ov, "scale", 0.2, 0.6, where)
            if "in_s" in ov:
                _num(ov, "in_s", 0.0, 36000.0, where)
            if mode == "full" and ("corner" in ov or "scale" in ov):
                raise OverlayError(f"{where}: corner and scale are for mode pip")
        if typ == "before_after":
            _check_before_after(ov, where)
        for k, v in ov.items():
            if k not in COMMON and isinstance(v, str) and len(v) > 200:
                raise OverlayError(f"{where}: {k} is longer than 200 characters")
    return ovs


def _check_before_after(ov: dict, where: str) -> None:
    has_pair = "before" in ov or "after" in ov
    has_rows = "rows" in ov
    if has_pair == has_rows:
        raise OverlayError(f"{where}: before_after needs before and after, or rows, not both")
    if has_pair:
        for side in ("before", "after"):
            v = ov.get(side)
            if not isinstance(v, dict) or not isinstance(v.get("value"), str) or set(v) - {"value", "sub"}:
                raise OverlayError(f"{where}: {side} must be {{\"value\": str, \"sub\": str (optional)}}")
    else:
        rows = ov["rows"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 6:
            raise OverlayError(f"{where}: rows must be a list of 1 to 6")
        for j, r in enumerate(rows):
            if not isinstance(r, dict) or set(r) != {"label", "before", "after"} or not all(
                isinstance(r[k], str) for k in r
            ):
                raise OverlayError(f"{where}: rows[{j}] must have label, before and after strings")
    if ov.get("show", "both") not in ("both", "before"):
        raise OverlayError(f"{where}: show must be both or before")


def kept_words(edl_segments: list[dict], phrase_by_id: dict, words_by_clip: dict, fps: Fraction) -> list[dict]:
    """Every word the cut keeps, in output order, with output times and its phrase."""
    out: list[dict] = []
    cursor = 0.0
    f = float(fps)
    for seg in edl_segments:
        t_in = seg["in_frame"] / f
        t_out = seg["out_frame"] / f
        words = words_by_clip[seg["source"]]
        for pid in seg["phrase_ids"]:
            a, b = phrase_by_id[pid]["word_range"]
            for w in words[int(a) : int(b) + 1]:
                s = max(t_in, float(w["start"]))
                e = min(t_out, float(w["end"]))
                out.append(
                    {
                        "text": str(w["text"]),
                        "norm": _norm(str(w["text"])),
                        "phrase": pid,
                        "start": cursor + (s - t_in),
                        "end": cursor + (max(s, e) - t_in),
                    }
                )
        cursor += t_out - t_in
    return out


class _Resolver:
    def __init__(self, kept: list[dict], script_text: str | None):
        self.kept = kept
        self.by_phrase: dict[str, tuple[float, float]] = {}
        for w in kept:
            a, b = self.by_phrase.get(w["phrase"], (w["start"], w["end"]))
            self.by_phrase[w["phrase"]] = (min(a, w["start"]), max(b, w["end"]))
        self.lines = script_lines(script_text) if script_text is not None else None
        self._line_map: dict[int, list[int]] | None = None

    def _map_lines(self) -> dict[int, list[int]]:
        if self._line_map is not None:
            return self._line_map
        toks: list[tuple[int, str]] = []
        for n, ln in enumerate(self.lines or [], start=1):
            for raw in ln.split():
                t = _norm(raw)
                if t:
                    toks.append((n, t))
        a = [t for _, t in toks]
        b = [w["norm"] for w in self.kept]
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
        hit: dict[int, int] = {}
        for blk in sm.get_matching_blocks():
            for k in range(blk.size):
                hit[blk.a + k] = blk.b + k
        per_line: dict[int, list[int]] = {}
        total: dict[int, int] = {}
        for idx, (n, _) in enumerate(toks):
            total[n] = total.get(n, 0) + 1
            if idx in hit:
                per_line.setdefault(n, []).append(hit[idx])
        self._line_map = {
            n: per_line.get(n, []) if len(per_line.get(n, [])) >= LINE_MATCH * total[n] else [] for n in total
        }
        return self._line_map

    def span(self, anchor: dict, where: str) -> tuple[float, float]:
        if "phrase" in anchor:
            pid = anchor["phrase"]
            if pid not in self.by_phrase:
                raise OverlayError(f"{where}: phrase {pid} is not in the cut (cut, or unknown)")
            return self.by_phrase[pid]
        n = anchor["line"]
        if self.lines is None:
            raise OverlayError(f"{where}: line anchors need the script file in edit/")
        if n > len(self.lines):
            raise OverlayError(f"{where}: line {n} is past the script's {len(self.lines)} lines")
        idx = self._map_lines().get(n) or []
        if not idx:
            raise OverlayError(
                f"{where}: line {n} is not in the cut (under {int(LINE_MATCH * 100)}% of its words were found)"
            )
        return self.kept[min(idx)]["start"], self.kept[max(idx)]["end"]


def compile_overlays(
    doc: dict | None,
    kept: list[dict],
    fps: str,
    duration_s: float,
    script_text: str | None = None,
    assets: dict[str, str] | None = None,
) -> list[dict]:
    """overlays.json -> the EDL's overlays: times in seconds and frames, mode, params, asset sha256.

    A missing or empty document gives []. Overlays may not overlap in time.
    """
    if not doc:
        return []
    ovs = validate(doc)
    if not ovs:
        return []
    rate = Fraction(fps)
    f = float(rate)
    total_frames = int(round(duration_s * f))
    res = _Resolver(kept, script_text)
    out: list[dict] = []
    for ov in ovs:
        where = f"overlay {ov['id']}"
        a0, a1 = res.span(ov["from"], where)
        if "to" in ov:
            b0, b1 = res.span(ov["to"], where)
            if b1 <= a0:
                raise OverlayError(f"{where}: to comes before from")
            end = b1
        elif "duration_s" in ov:
            end = a0 + float(ov["duration_s"])
        else:
            end = a1
        start = a0 - float(ov.get("lead_s", 0.0))
        end = end + float(ov.get("tail_s", 0.0))
        sf = max(0, int(round(start * f)))
        ef = min(total_frames, int(round(end * f)))
        if (ef - sf) / f < MIN_S:
            raise OverlayError(f"{where}: lasts {(ef - sf) / f:.2f}s; at least {MIN_S}s (use tail_s or duration_s)")
        if (ef - sf) / f > MAX_S:
            raise OverlayError(f"{where}: lasts {(ef - sf) / f:.1f}s; at most {MAX_S}s")
        typ = ov["type"]
        modes = TYPES[typ][0]
        params = {k: v for k, v in ov.items() if k not in COMMON and k != "mode"}
        item = {
            "id": ov["id"],
            "type": typ,
            "mode": ov.get("mode", modes[0]),
            "start_frame": sf,
            "end_frame": ef,
            "start": round(sf / f, 4),
            "end": round(ef / f, 4),
            "params": params,
        }
        if typ in MEDIA_TYPES:
            sha = (assets or {}).get(ov["src"])
            if not sha:
                raise OverlayError(f"{where}: {ov['src']} is missing from edit/")
            item["asset_sha256"] = sha
        out.append(item)
    out.sort(key=lambda o: (o["start_frame"], o["id"]))
    for prev, cur in zip(out, out[1:]):
        if cur["start_frame"] < prev["end_frame"]:
            raise OverlayError(f"overlays {prev['id']} and {cur['id']} overlap; one at a time")
    return out


def load(edit_dir: str | Path) -> tuple[dict | None, str | None, dict[str, str], str]:
    """Read edit/overlays.json, its script and assets.

    Returns (doc, script_text, {asset rel: sha256}, fingerprint). The fingerprint
    covers all three, so the compile stage reruns when any of them changes.
    No file gives (None, None, {}, "none"). Assets must be regular files inside
    edit/assets/, not symlinks.
    """
    ed = Path(edit_dir)
    p = ed / "overlays.json"
    if not p.exists():
        return None, None, {}, "none"
    if p.is_symlink() or not p.is_file():
        raise OverlayError("edit/overlays.json must be a regular file")
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise OverlayError(f"edit/overlays.json is not JSON: {e}") from None
    ovs = validate(doc)
    h = hashlib.sha256()
    h.update(hashlib.sha256(p.read_bytes()).hexdigest().encode())
    script_text = None
    sp = ed / doc.get("script", "script.txt")
    if sp.exists():
        if sp.is_symlink() or not sp.is_file():
            raise OverlayError(f"edit/{sp.name} must be a regular file")
        script_text = sp.read_text(encoding="utf-8")
        h.update(b"script" + hashlib.sha256(script_text.encode()).hexdigest().encode())
    assets: dict[str, str] = {}
    root = (ed / "assets").resolve()
    for ov in ovs:
        rel = ov.get("src")
        if ov["type"] not in MEDIA_TYPES or rel in assets:
            continue
        ap = ed / rel
        cur = ed
        for part in rel.split("/"):
            cur = cur / part
            if cur.is_symlink():
                raise OverlayError(f"overlay {ov['id']}: {rel} goes through a symlink")
        if not ap.is_file():
            raise OverlayError(f"overlay {ov['id']}: {rel} is missing from edit/")
        if os.path.commonpath([str(ap.resolve()), str(root)]) != str(root):
            raise OverlayError(f"overlay {ov['id']}: {rel} is outside edit/assets/")
        dig = hashlib.sha256()
        with ap.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                dig.update(chunk)
        assets[rel] = dig.hexdigest()
        h.update(f"{rel}:{assets[rel]}".encode())
    return doc, script_text, assets, h.hexdigest()


def full_windows(edl: dict) -> list[tuple[float, float, str]]:
    """(start, end, id) of every full-frame overlay: the gates' black/freeze exemption."""
    return [(float(o["start"]), float(o["end"]), o["id"]) for o in edl.get("overlays") or [] if o["mode"] == "full"]
