"""The cut: Jorah's selection checked and normalised, or the default cut code makes (issue #26).

A selection is phrase IDs only (`jorah-video/selection@1`, issue #27). Roughcut's compile step is
the authority and checks it again with the word timings; this module refuses early what it would
refuse anyway, so Jorah gets the reason in its tool result instead of a failed render.

`target_seconds` is always recomputed here from the phrases kept: the selection decides the length,
and compile only checks that the two agree (within 10%). A model guessing a number would only make
compile fail."""
import json
import re

SCHEMA = "jorah-video/selection@1"
PHRASES_SCHEMA = "jorah-video/phrases@1"
PID = re.compile(r"^p\d{4,6}$")
PAD_S = 0.08 + 0.12          # jorah_roughcut.compile_edl.DEFAULT_PAD_MS, in and out
MAX_REQUEST_BYTES = 256 * 1024
MAX_TEXT = 200
FILLER = {"um", "umm", "uh", "uhm", "erm", "er", "ah", "eh", "hmm", "mm", "mhm"}


class SelectionError(ValueError):
    pass


def load_phrases(path):
    """edit/phrases.json → the phrase list, or SelectionError."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        raise SelectionError("the take has no readable edit/phrases.json yet") from None
    if not isinstance(data, dict) or data.get("schema") != PHRASES_SCHEMA:
        raise SelectionError("edit/phrases.json is not jorah-video/phrases@1")
    out = []
    for p in data.get("phrases") or []:
        if (not isinstance(p, dict) or not isinstance(p.get("id"), str) or not PID.match(p["id"])
                or not isinstance(p.get("clip"), str)
                or not all(isinstance(p.get(k), (int, float)) and not isinstance(p.get(k), bool)
                           for k in ("start", "end"))):
            raise SelectionError("edit/phrases.json holds a malformed phrase")
        out.append(p)
    if not out:
        raise SelectionError("the transcript has no phrases (nothing was said?)")
    return out


class Phrases:
    def __init__(self, phrases):
        self.by_id, self.pos = {}, {}
        counts = {}
        for p in phrases:
            self.by_id[p["id"]] = p
            self.pos[p["id"]] = counts.get(p["clip"], 0)
            counts[p["clip"]] = self.pos[p["id"]] + 1
        self.order = [p["id"] for p in phrases]

    def follows(self, a, b):
        """b comes straight after a in the same clip."""
        pa, pb = self.by_id[a], self.by_id[b]
        return pa["clip"] == pb["clip"] and self.pos[b] == self.pos[a] + 1

    def runs(self, pids):
        """An ordered list of phrase IDs → segments of consecutive phrases of one clip."""
        segs = []
        for pid in pids:
            if segs and self.follows(segs[-1][-1], pid):
                segs[-1].append(pid)
            else:
                segs.append([pid])
        return segs

    def seconds(self, segments):
        """About what compile will compute: each segment from its first word to its last, plus the
        default pads. Frame rounding and pads clamped at clip edges make it differ by well under 10%."""
        return sum(float(self.by_id[s[-1]]["end"]) - float(self.by_id[s[0]]["start"]) + PAD_S
                   for s in segments)


def _text(v):
    v = v if isinstance(v, str) else ""
    return "".join(c for c in v if c.isprintable())[:MAX_TEXT]


def normalise(sel, phrases, author):
    """A selection from anyone → the selection roughcut gets, with only known keys. Raises
    SelectionError with a reason that names phrase IDs only."""
    ph = Phrases(phrases)
    if not isinstance(sel, dict) or sel.get("schema") != SCHEMA:
        raise SelectionError("the selection is not jorah-video/selection@1")
    raw = sel.get("segments")
    if not isinstance(raw, list) or not raw:
        raise SelectionError("the selection has no segments")
    seen, segments = set(), []
    for seg in raw:
        pids = seg.get("phrase_ids") if isinstance(seg, dict) else None
        if not isinstance(pids, list) or not pids:
            raise SelectionError("each segment needs a non-empty phrase_ids list")
        for i, pid in enumerate(pids):
            if not isinstance(pid, str) or pid not in ph.by_id:
                raise SelectionError(f"unknown phrase ID {str(pid)[:12]!r}")
            if pid in seen:
                raise SelectionError(f"phrase {pid} is listed twice")
            seen.add(pid)
            if i and not ph.follows(pids[i - 1], pid):
                raise SelectionError(f"segment {pids[0]}..{pids[-1]} is not consecutive phrases of one clip")
        segments.append({"phrase_ids": list(pids), "beat": _text(seg.get("beat")),
                         "reason": _text(seg.get("reason"))})
    chapters = []
    for ch in sel.get("chapters") or []:
        at = ch.get("at_phrase") if isinstance(ch, dict) else None
        if at not in seen:
            raise SelectionError(f"chapter at {str(at)[:12]!r} is not a selected phrase")
        chapters.append({"at_phrase": at, "title": _text(ch.get("title"))})
    seconds = ph.seconds([s["phrase_ids"] for s in segments])
    return {"schema": SCHEMA, "author": author, "target_seconds": round(max(seconds, 0.1), 2),
            "hard_length": False, "segments": segments, "chapters": chapters}


def from_ids(pids, phrases, author="jorah"):
    """An ordered list of phrase IDs (what Jorah's tool takes) → a normalised selection."""
    if not isinstance(pids, list) or not pids:
        raise SelectionError("phrase_ids must be a non-empty list")
    ph = Phrases(phrases)
    for pid in pids:
        if not isinstance(pid, str) or pid not in ph.by_id:
            raise SelectionError(f"unknown phrase ID {str(pid)[:12]!r}")
    if len(set(pids)) != len(pids):
        raise SelectionError("a phrase is listed twice")
    segs = [{"phrase_ids": r} for r in ph.runs(pids)]
    return normalise({"schema": SCHEMA, "segments": segs}, phrases, author)


def filler_only(text):
    words = [w.strip(".,!?;:-…\"'").lower() for w in str(text).split()]
    words = [w for w in words if w]
    return bool(words) and all(w in FILLER for w in words)


def default_cut(phrases):
    """The cut code makes when nobody has chosen one: every phrase in recorded order, except the
    earlier takes of a retake cluster (the last one is kept) and phrases that are only filler."""
    keep = [p["id"] for p in phrases
            if (not p.get("cluster") or p.get("last_in_cluster")) and not filler_only(p.get("text", ""))]
    if not keep:
        raise SelectionError("the default cut keeps nothing (only filler or retakes)")
    sel = from_ids(keep, phrases, author="auto")
    for s in sel["segments"]:
        s["beat"], s["reason"] = "auto", "default cut: last take of each retake, filler dropped"
    return sel
