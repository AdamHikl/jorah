"""Music, the worker's side (ADR 0016 sections 5 to 7): the brief and pick requests checked, the
avoid list, and the record of the tracks a render used.

Roughcut's `music.check_brief` is the authority and checks the brief again; this module refuses
early what it would refuse anyway, so the reason shows in the take's state instead of a failed
render. It does not import roughcut, the way selection.py doesn't for the cut. A refusal names a
fixed reason and never echoes the request's content."""
import json
import os
import re
from pathlib import Path

BRIEF_SCHEMA = "jorah-video/music-brief@1"
PICK_SCHEMA = "jorah-video/music-pick@1"
MUSIC_SCHEMA = "jorah-video/music@1"
RENDER_MUSIC_SCHEMA = "jorah-media/render-music@1"
LICENCES = ("audio-library-no-attribution", "incompetech-cc-by-4")
BRIEF_KEYS = {"schema", "mood", "energy", "intro_max_s", "outro", "author"}
PICK_KEYS = {"schema", "pick"}
MOOD = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}\Z")
PID = re.compile(r"^p[0-9]{4,6}\Z")
SHA = re.compile(r"^[0-9a-f]{64}\Z")
DEFAULT_INTRO_MAX_S = 20
DEFAULT_OUTRO = {"last_s": 15}
MAX_PICK = 5
MAX_FILE_BYTES = 256 * 1024


class MusicError(ValueError):
    pass


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def mood_slug(v):
    """A mood as the shelf's folder names are compared: lower case, spaces as '-'. None if bad."""
    if not isinstance(v, str):
        return None
    s = v.strip().lower().replace(" ", "-")
    return s if MOOD.match(s) else None


def _outro(v):
    if v == "none":
        return "none"
    if not isinstance(v, dict) or len(v) != 1:
        return None
    (k, x), = v.items()
    if k == "chapter" and _int(x) and x >= 2:
        return {"chapter": x}
    if k == "phrase" and isinstance(x, str) and PID.match(x):
        return {"phrase": x}
    if k == "last_s" and _num(x) and 3 <= x <= 60:
        return {"last_s": x}
    return None


def check_request(brief_obj, pick_obj):
    """requests/<take>/music.json and music-pick.json (None when there is no pick) → the checked
    brief with defaults filled and `pick` (default 1). The caller adds `avoid`. MusicError with a
    fixed reason otherwise."""
    b = brief_obj
    if not isinstance(b, dict) or b.get("schema") != BRIEF_SCHEMA:
        raise MusicError(f"the brief is not {BRIEF_SCHEMA}")
    if set(b) - BRIEF_KEYS:
        raise MusicError("the brief has unknown keys")
    mood = mood_slug(b.get("mood"))
    if mood is None:
        raise MusicError("mood must be a short slug (letters, digits, '-')")
    energy = b.get("energy")
    if not _int(energy) or not 1 <= energy <= 5:
        raise MusicError("energy must be a whole number from 1 to 5")
    intro = b.get("intro_max_s", DEFAULT_INTRO_MAX_S)
    if not _num(intro) or not 0 <= intro <= 60:
        raise MusicError("intro_max_s must be 0 to 60 seconds")
    outro = _outro(b.get("outro", DEFAULT_OUTRO))
    if outro is None:
        raise MusicError('outro must be {"chapter": n >= 2}, {"phrase": id}, {"last_s": 3-60} or "none"')
    out = {"schema": BRIEF_SCHEMA, "mood": mood, "energy": energy, "intro_max_s": intro,
           "outro": outro}
    if "author" in b:
        a = b["author"]
        if not isinstance(a, str) or len(a) > 40 or not a.isprintable():
            raise MusicError("author must be text of at most 40 characters")
        out["author"] = a
    pick = 1
    if pick_obj is not None:
        p = pick_obj
        if not isinstance(p, dict) or p.get("schema") != PICK_SCHEMA:
            raise MusicError(f"the pick is not {PICK_SCHEMA}")
        if set(p) - PICK_KEYS:
            raise MusicError("the pick has unknown keys")
        pick = p.get("pick")
        if not (pick == "none" or (_int(pick) and 1 <= pick <= MAX_PICK)):
            raise MusicError('pick must be a whole number from 1 to 5 or "none"')
    out["pick"] = pick
    return out


def _read_small(path):
    """A regular file, not a link, at most 256 KB of JSON; None for anything else."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if st.st_mode & 0o170000 != 0o100000 or st.st_size > MAX_FILE_BYTES:
                return None
            return json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def _hashes(rec):
    """The track hashes of a renders/<take>/music.json; None if malformed."""
    if not isinstance(rec, dict) or rec.get("schema") != RENDER_MUSIC_SCHEMA:
        return None
    tracks = rec.get("tracks")
    if not isinstance(tracks, list):
        return None
    out = []
    for t in tracks:
        h = t.get("sha256") if isinstance(t, dict) else None
        if not isinstance(h, str) or not SHA.match(h):
            return None
        out.append(h)
    return out


def frozen_avoid(brief_path, checked):
    """The avoid list of the edit/music-brief.json already written for this take, when that file is
    a small regular file of the right schema whose fields other than `pick` and `avoid` equal the
    newly checked request's; None otherwise (compute it fresh). So a re-run after newer videos were
    published keeps the track of a video Adam already watched, and only a changed brief (mood,
    energy, intro, outro, author) refreshes the list. A changed pick alone keeps it."""
    prev = _read_small(brief_path)
    if not isinstance(prev, dict) or prev.get("schema") != checked.get("schema"):
        return None
    avoid = prev.get("avoid")
    if not isinstance(avoid, list) or not all(isinstance(h, str) and SHA.match(h) for h in avoid):
        return None
    rest = lambda d: {k: v for k, v in d.items() if k not in ("pick", "avoid")}   # noqa: E731
    if rest(prev) != rest(checked):
        return None
    return sorted(set(avoid))


def recent_hashes(renders_dir, exclude_take, n=2):
    """The tracks used by the `n` newest renders (by render.json's created_at) other than this
    take that have a music record, sorted. No links followed; a malformed file is skipped."""
    renders_dir = Path(renders_dir)
    try:
        entries = list(os.scandir(renders_dir))
    except OSError:
        return []
    found = []
    for e in entries:
        if e.name.startswith(".") or e.name == exclude_take:
            continue
        try:
            if not e.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        render = _read_small(Path(e.path) / "render.json")
        created = render.get("created_at") if isinstance(render, dict) else None
        if not isinstance(created, str):
            continue
        hashes = _hashes(_read_small(Path(e.path) / "music.json"))
        if not hashes:
            continue
        found.append((created, e.name, hashes))
    found.sort(reverse=True)
    return sorted({h for _, _, hs in found[:n] for h in hs})


def render_record(slug, doc):
    """edit/music.json → renders/<take>/music.json (`jorah-media/render-music@1`), or None when it
    has no cue. MusicError when it has cues but is malformed: the video has music then, and the
    pack must not go out without its records."""
    if not isinstance(doc, dict) or not doc.get("cues"):
        return None
    if doc.get("schema") != MUSIC_SCHEMA:
        raise MusicError(f"edit/music.json is not {MUSIC_SCHEMA}")
    t, cues = doc.get("track"), doc.get("cues")
    if (not isinstance(t, dict) or not isinstance(t.get("sha256"), str) or not SHA.match(t["sha256"])
            or t.get("licence") not in LICENCES
            or not all(isinstance(t.get(k), str) and t[k] for k in ("title", "artist", "source", "file"))
            or not (t.get("credit") is None or isinstance(t.get("credit"), str))):
        raise MusicError("edit/music.json has a malformed track")
    if not isinstance(cues, list):
        raise MusicError("edit/music.json has malformed cues")
    out = []
    for c in cues:
        if (not isinstance(c, dict) or not isinstance(c.get("id"), str) or not c["id"]
                or not _num(c.get("start_s")) or not _num(c.get("end_s"))
                or not 0 <= c["start_s"] < c["end_s"]):
            raise MusicError("edit/music.json has a malformed cue")
        out.append({"id": c["id"][:40], "track": t["sha256"], "start_s": c["start_s"],
                    "end_s": c["end_s"]})
    track = {k: t[k] for k in ("sha256", "title", "artist", "licence", "source", "credit", "file")}
    return {"schema": RENDER_MUSIC_SCHEMA, "take": slug, "edited": True, "tracks": [track],
            "cues": out}
