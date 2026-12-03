"""Music for videos (ADR 0016 sections 5 to 7): shelf scan, licence lock, brief, measure, rank, cues, mix.

A take with no brief never reaches this module. Unknown is never 0 and never passes; refusals
name a fixed reason and never echo file contents; nothing follows a symlink.
"""
from __future__ import annotations

import json
import math
import os
import re
import stat
from pathlib import Path

from . import decode_output, default_run, sha256_file, sha256_json, write_json_atomic

SCHEMA_LOCK = "jorah-video/music-lock@1"
SCHEMA_SCAN = "jorah-video/music-scan@1"
SCHEMA_BRIEF = "jorah-video/music-brief@1"
SCHEMA_PICK = "jorah-video/music-pick@1"
SCHEMA_TRACK = "jorah-video/music-track@1"
SCHEMA_CANDIDATES = "jorah-video/music-candidates@1"
SCHEMA_MUSIC = "jorah-video/music@1"
SCHEMA_MIX = "jorah-video/music-mix@1"

LICENCES = ("audio-library-no-attribution", "incompetech-cc-by-4")
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".flac")
UNDER_VOICE_DB = 20.0      # music sits this far under the voice while the voice plays
ALONE_DB = 10.0            # and this far under it where it plays alone
# knee_db measured with ffmpeg 6.1.1 (PC, 2026-12-03): voice = stereo pink noise at -20 LUFS,
# music = steady 220+330 Hz tone at -15 LUFS. knee 16.0 ducked 12.1 dB; knee 12.5 ducks 9.9 dB
# (music -30.0 LUFS alone, -39.9 LUFS under the voice). Real speech has not been measured.
DUCK = {"ratio": 2.67, "attack_ms": 15, "release_ms": 600, "knee_db": 12.5}
VOCAL_WORDS_MAX = 9        # more confident words than this in a track means vocals

VOCAL_WORD_PROB = 0.6
MIN_TRACK_S = 30.0
MIN_CUE_S = 3.0
TOP_N = 5
BUSY_RATE = 11025
DEFAULT_INTRO_MAX_S = 20
DEFAULT_OUTRO = {"last_s": 15}

# \Z, not $: "$" also matches before a trailing newline. [0-9], not \d: \d takes other digits.
MOOD_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}\Z")
SHA_RE = re.compile(r"^[0-9a-f]{64}\Z")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
PHRASE_RE = re.compile(r"^p[0-9]{4,}\Z")
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")

SOURCES = {"audio-library-no-attribution": "YouTube Audio Library", "incompetech-cc-by-4": "incompetech.com"}

R_LICENCE = "unknown licence folder"
R_MOOD = "bad mood folder"
R_NOT_REGULAR = "not a regular file"
R_LINK = "a link"
R_TYPE = "unsupported file type"
R_NAME = 'name is not "Title - Artist"'
R_DUP = "duplicate of another track"
R_DEPTH = "too deep or too shallow"

REJECT_KEYS = ("no_record", "missing_file", "hash_mismatch", "vocals", "vocals_unknown", "unmeasured", "too_short", "recent")


class MusicError(ValueError):
    """A music input failed a check. The message is a fixed reason, never file contents."""


# --- small helpers -------------------------------------------------------------------------------

def mood_slug(name: str) -> str:
    """Folder name to mood slug: lower-case, spaces to '-'."""
    return name.lower().replace(" ", "-")


def credit_for(licence: str, title: str, artist: str) -> str | None:
    """The credit text a licence requires, or None."""
    if licence == "incompetech-cc-by-4":
        return (
            f"\"{title}\" {artist} (incompetech.com)\n"
            "Licensed under Creative Commons: By Attribution 4.0 License\n"
            "http://creativecommons.org/licenses/by/4.0/"
        )
    return None


def _has_control(text: str) -> bool:
    return any(ord(c) < 32 or 127 <= ord(c) < 160 for c in text)


def _good_name(text) -> bool:
    # No < or >: the upload pack refuses them in a title, artist or credit, so the shelf does too.
    return (isinstance(text, str) and 0 < len(text) <= 120 and text.strip() == text and not _has_control(text)
            and "<" not in text and ">" not in text)


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _float_or_none(x, places: int) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, places) if math.isfinite(v) else None


def _lstat(path: Path):
    try:
        return os.lstat(path)
    except OSError:
        return None


def _ls(path: Path) -> list[str]:
    """Folder entries, sorted; dot files (macOS ._* and .DS_Store) are never shelf entries."""
    try:
        return sorted(n for n in os.listdir(path) if not n.startswith("."))
    except OSError:
        return []


# --- scan ----------------------------------------------------------------------------------------

def _split_name(stem: str) -> tuple[str, str] | None:
    if " - " not in stem:
        return None
    title, artist = (p.strip() for p in stem.rsplit(" - ", 1))
    if not _good_name(title) or not _good_name(artist):
        return None
    return title, artist


def scan(music_dir, today: str) -> dict:
    """Propose lock records for the shelf. A pure function of the folder plus the date; never raises on a bad file."""
    root = Path(music_dir)
    found: list[dict] = []
    refused: list[dict] = []

    def refuse(rel: str, reason: str) -> None:
        refused.append({"file": rel[:200], "reason": reason})

    root_st = _lstat(root)
    if root_st is not None and stat.S_ISLNK(root_st.st_mode):
        # track_path refuses a linked root, so the scan proposes nothing from one.
        refuse(".", R_LINK)
        return {"schema": SCHEMA_SCAN, "scanned_at": today, "tracks": [], "refused": refused}

    for lic in _ls(root):
        lic_path = root / lic
        st = _lstat(lic_path)
        if st is None:
            continue
        if stat.S_ISLNK(st.st_mode):
            refuse(lic, R_LINK)
            continue
        if not stat.S_ISDIR(st.st_mode):
            refuse(lic, R_DEPTH)
            continue
        if lic not in LICENCES:
            refuse(lic, R_LICENCE)
            continue
        for mood_dir in _ls(lic_path):
            mood_path = lic_path / mood_dir
            rel_mood = f"{lic}/{mood_dir}"
            st = _lstat(mood_path)
            if st is None:
                continue
            if stat.S_ISLNK(st.st_mode):
                refuse(rel_mood, R_LINK)
                continue
            if not stat.S_ISDIR(st.st_mode):
                refuse(rel_mood, R_DEPTH)
                continue
            mood = mood_slug(mood_dir)
            if not MOOD_RE.match(mood):
                refuse(rel_mood, R_MOOD)
                continue
            for name in _ls(mood_path):
                fpath = mood_path / name
                rel = f"{rel_mood}/{name}"
                st = _lstat(fpath)
                if st is None:
                    continue
                if stat.S_ISLNK(st.st_mode):
                    refuse(rel, R_LINK)
                    continue
                if stat.S_ISDIR(st.st_mode):
                    refuse(rel, R_DEPTH)
                    continue
                if not stat.S_ISREG(st.st_mode):
                    refuse(rel, R_NOT_REGULAR)
                    continue
                stem, ext = os.path.splitext(name)
                if ext.lower() not in AUDIO_EXT:
                    refuse(rel, R_TYPE)
                    continue
                parts = _split_name(stem)
                if parts is None:
                    refuse(rel, R_NAME)
                    continue
                try:
                    digest = sha256_file(fpath)
                except OSError:
                    refuse(rel, R_NOT_REGULAR)
                    continue
                title, artist = parts
                found.append({
                    "sha256": digest, "file": rel, "licence": lic, "mood": mood,
                    "title": title, "artist": artist, "source": SOURCES[lic], "added": today,
                    "credit": credit_for(lic, title, artist),
                })

    tracks: list[dict] = []
    seen: set[str] = set()
    for rec in sorted(found, key=lambda r: r["file"]):
        if rec["sha256"] in seen:
            refuse(rec["file"], R_DUP)
            continue
        seen.add(rec["sha256"])
        tracks.append(rec)
    refused.sort(key=lambda r: (r["file"], r["reason"]))
    return {"schema": SCHEMA_SCAN, "scanned_at": today, "tracks": tracks, "refused": refused}


# --- lock ----------------------------------------------------------------------------------------

_RECORD_KEYS = {"sha256", "file", "licence", "mood", "title", "artist", "source", "added", "credit"}
_RECORD_OPTIONAL = {"approver", "terms"}


def _check_rel_file(rel) -> list[str]:
    if not isinstance(rel, str) or not rel or len(rel) > 600 or _has_control(rel):
        raise MusicError("bad file path")
    if rel.startswith("/") or "\\" in rel:
        raise MusicError("bad file path")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise MusicError("bad file path")
    return parts


def _check_record(rec) -> None:
    if not isinstance(rec, dict):
        raise MusicError("record is not an object")
    keys = set(rec)
    if not _RECORD_KEYS <= keys or keys - _RECORD_KEYS - _RECORD_OPTIONAL:
        raise MusicError("record has wrong fields")
    if not isinstance(rec["sha256"], str) or not SHA_RE.match(rec["sha256"]):
        raise MusicError("bad sha256")
    lic = rec["licence"]
    if lic not in LICENCES:
        raise MusicError("unknown licence")
    parts = _check_rel_file(rec["file"])
    if len(parts) != 3 or parts[0] != lic or os.path.splitext(parts[2])[1].lower() not in AUDIO_EXT:
        raise MusicError("bad file path")
    if not isinstance(rec["mood"], str) or not MOOD_RE.match(rec["mood"]) or mood_slug(parts[1]) != rec["mood"]:
        raise MusicError("bad mood")
    if not _good_name(rec["title"]) or not _good_name(rec["artist"]):
        raise MusicError("bad title or artist")
    if rec["source"] != SOURCES[lic]:
        raise MusicError("bad source")
    if not isinstance(rec["added"], str) or not DATE_RE.match(rec["added"]):
        raise MusicError("bad date")
    if rec["credit"] != credit_for(lic, rec["title"], rec["artist"]):
        raise MusicError("credit does not follow the licence rule")
    for k in _RECORD_OPTIONAL & keys:
        if not isinstance(rec[k], str) or len(rec[k]) > 200 or _has_control(rec[k]):
            raise MusicError("record has wrong fields")


def load_lock(path) -> dict[str, dict]:
    """Read the lock: {sha256: record}. {} if path is None or missing; MusicError if malformed."""
    if path is None:
        return {}
    p = Path(path)
    st = _lstat(p)
    if st is None:
        return {}
    if stat.S_ISLNK(st.st_mode):
        raise MusicError("music lock is a link")
    if not stat.S_ISREG(st.st_mode):
        raise MusicError("music lock is not a regular file")
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise MusicError("music lock is not valid JSON") from None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA_LOCK or not isinstance(doc.get("tracks"), list):
        raise MusicError("music lock has the wrong schema")
    out: dict[str, dict] = {}
    for i, rec in enumerate(doc["tracks"]):
        try:
            _check_record(rec)
        except MusicError as e:
            raise MusicError(f"music lock record {i}: {e}") from None
        if rec["sha256"] in out:
            raise MusicError(f"music lock record {i}: duplicate sha256")
        out[rec["sha256"]] = dict(rec)
    return out


# --- brief ---------------------------------------------------------------------------------------

_BRIEF_KEYS = {"schema", "mood", "energy", "intro_max_s", "outro", "author", "pick", "avoid"}


def _check_outro(outro):
    if outro == "none":
        return "none"
    if not isinstance(outro, dict) or len(outro) != 1:
        raise MusicError("bad outro")
    (k, v), = outro.items()
    if k == "chapter" and type(v) is int and v >= 2:
        return {"chapter": v}
    if k == "phrase" and isinstance(v, str) and PHRASE_RE.match(v):
        return {"phrase": v}
    if k == "last_s" and _is_num(v) and 3 <= v <= 60:
        return {"last_s": v}
    raise MusicError("bad outro")


def check_brief(obj) -> dict:
    """Check a brief request (or a checked brief) and fill defaults. MusicError with a fixed reason."""
    if not isinstance(obj, dict):
        raise MusicError("brief is not an object")
    if obj.get("schema") != SCHEMA_BRIEF:
        raise MusicError("brief has the wrong schema")
    if set(obj) - _BRIEF_KEYS:
        raise MusicError("brief has unknown keys")
    mood = obj.get("mood")
    if not isinstance(mood, str) or not MOOD_RE.match(mood):
        raise MusicError("bad mood")
    energy = obj.get("energy")
    if type(energy) is not int or not 1 <= energy <= 5:
        raise MusicError("bad energy")
    intro = obj.get("intro_max_s", DEFAULT_INTRO_MAX_S)
    if not _is_num(intro) or not 0 <= intro <= 60:
        raise MusicError("bad intro_max_s")
    outro = _check_outro(obj.get("outro", dict(DEFAULT_OUTRO)))
    out = {"schema": SCHEMA_BRIEF, "mood": mood, "energy": energy, "intro_max_s": intro, "outro": outro}
    if "author" in obj:
        author = obj["author"]
        if not isinstance(author, str) or len(author) > 40:
            raise MusicError("bad author")
        out["author"] = author
    pick = obj.get("pick", 1)
    if not (pick == "none" or (type(pick) is int and 1 <= pick <= TOP_N)):
        raise MusicError("bad pick")
    out["pick"] = pick
    avoid = obj.get("avoid", [])
    if not isinstance(avoid, list) or not all(isinstance(a, str) and SHA_RE.match(a) for a in avoid):
        raise MusicError("bad avoid list")
    out["avoid"] = list(avoid)
    return out


# --- paths ---------------------------------------------------------------------------------------

def track_path(music_dir, record) -> Path:
    """Resolve record["file"] under music_dir without following a link anywhere."""
    if not isinstance(record, dict):
        raise MusicError("bad record")
    parts = _check_rel_file(record.get("file"))
    cur = Path(music_dir)
    st = _lstat(cur)
    if st is None or stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise MusicError("music folder is missing or a link")
    for i, part in enumerate(parts):
        cur = cur / part
        st = _lstat(cur)
        if st is None:
            raise MusicError("track file is missing")
        if stat.S_ISLNK(st.st_mode):
            raise MusicError("track path has a link")
        last = i == len(parts) - 1
        if last and not stat.S_ISREG(st.st_mode):
            raise MusicError("track is not a regular file")
        if not last and not stat.S_ISDIR(st.st_mode):
            raise MusicError("track path is not a folder")
    return cur


# --- measure -------------------------------------------------------------------------------------

def _parse_loudnorm(stderr_text: str) -> dict | None:
    start = stderr_text.rfind("{")
    end = stderr_text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(stderr_text[start: end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def loudness_cmd(ffmpeg, path) -> list[str]:
    """The loudnorm measuring run for one track."""
    return [
        str(ffmpeg), "-nostdin", "-hide_banner", "-nostats", "-y",
        "-i", str(path),
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
        "-vn", "-f", "null", "-",
    ]


def _busyness(samples, rate: int) -> tuple[float | None, float | None]:
    """(onsets_per_s, treble_share) from mono 16-bit samples; (None, None) without numpy or audio."""
    try:
        import numpy as np  # noqa: PLC0415
    except ImportError:
        return None, None
    x = np.asarray(samples, dtype=np.float64) / 32768.0
    frame, hop = 1024, 512
    if x.size < frame * 2 or rate <= 0:
        return None, None
    n = 1 + (x.size - frame) // hop
    idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(frame)[None, :]
    mag = np.abs(np.fft.rfft(frames, axis=1))
    power = mag ** 2
    freqs = np.fft.rfftfreq(frame, 1.0 / rate)
    total = float(power.sum())
    treble = float(power[:, freqs > 2000.0].sum()) / total if total > 0 else None
    flux = np.maximum(mag[1:] - mag[:-1], 0.0).sum(axis=1)
    onsets = None
    if flux.size >= 3:
        thr = flux.mean() + 1.5 * flux.std()
        mid = flux[1:-1]
        peaks = (mid > flux[:-2]) & (mid >= flux[2:]) & (mid > thr)
        onsets = float(peaks.sum()) / (x.size / rate)
    return (
        round(onsets, 4) if onsets is not None else None,
        round(treble, 4) if treble is not None else None,
    )


def _vocal_words(path: Path, sha256: str, run, ffmpeg, transcriber, cache_dir: Path) -> int | None:
    from .transcribe import extract_audio  # noqa: PLC0415  (lazy: keep this module light)

    wav = cache_dir / f".{sha256}.16k.wav"
    try:
        extract_audio(run, ffmpeg, path, wav)
        result = transcriber.transcribe(wav, language=None)
        words = (result or {}).get("words") or []
        count = 0
        for w in words:
            text = str(w.get("text", ""))
            prob = w.get("prob", 0.0)
            if _is_num(prob) and prob >= VOCAL_WORD_PROB and sum(c.isalpha() for c in text) >= 2:
                count += 1
        return count
    except Exception:  # noqa: BLE001  unknown, never "no vocals"
        return None
    finally:
        wav.unlink(missing_ok=True)


def _cached(cache_file: Path, sha256: str) -> dict | None:
    st = _lstat(cache_file)
    if st is None or not stat.S_ISREG(st.st_mode):
        return None
    try:
        doc = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    keys = {"schema", "sha256", "duration_s", "loudness_i", "lra", "true_peak", "vocal_words", "vocals",
            "onsets_per_s", "treble_share"}
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA_TRACK or doc.get("sha256") != sha256:
        return None
    if set(doc) != keys or doc["vocals"] not in (True, False, None):
        return None
    for k in ("duration_s", "loudness_i", "lra", "true_peak", "onsets_per_s", "treble_share", "vocal_words"):
        v = doc[k]
        if v is not None and (type(v) not in (int, float) or not math.isfinite(v)):
            return None  # measure again
    if doc["vocal_words"] is not None and doc["vocals"] != (doc["vocal_words"] > VOCAL_WORDS_MAX):
        return None
    if doc["loudness_i"] is None or doc["duration_s"] is None:
        return None  # a failed measurement is never kept: measure again
    return doc


def measure_track(path, sha256, *, run, ffmpeg, transcriber, cache_dir, decoder=None) -> dict:
    """Measure one track (SCHEMA_TRACK), cached at cache_dir/<sha256>.json. Unmeasurable numbers are null."""
    if not isinstance(sha256, str) or not SHA_RE.match(sha256):
        raise MusicError("bad sha256")
    path = Path(path)
    cache_dir = Path(cache_dir)
    cache_file = cache_dir / f"{sha256}.json"
    runner = run or default_run

    doc = _cached(cache_file, sha256)
    if doc is not None:
        if doc["vocals"] is None and transcriber is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
            count = _vocal_words(path, sha256, runner, ffmpeg, transcriber, cache_dir)
            doc["vocal_words"] = count
            doc["vocals"] = None if count is None else count > VOCAL_WORDS_MAX
            write_json_atomic(cache_file, doc)
        return doc

    cache_dir.mkdir(parents=True, exist_ok=True)
    loud: dict = {}
    stderr_text = ""
    try:
        proc = runner(loudness_cmd(ffmpeg, path))
        stderr_text = decode_output(proc.stderr)
        if proc.returncode == 0:
            loud = _parse_loudnorm(stderr_text) or {}
    except OSError:
        loud = {}

    if decoder is None:
        from .gates import ffmpeg_decoder  # noqa: PLC0415  (lazy: avoid an import cycle)

        decoder = ffmpeg_decoder(runner, ffmpeg, rate=BUSY_RATE)
    decoded = None
    try:
        decoded = decoder(path)
    except Exception:  # noqa: BLE001
        decoded = None

    duration = None
    onsets = treble = None
    if decoded:
        samples, rate = decoded
        if rate and len(samples) > 0:
            duration = round(len(samples) / float(rate), 3)
            try:
                onsets, treble = _busyness(samples, int(rate))
            except Exception:  # noqa: BLE001
                onsets = treble = None
    if duration is None:
        m = _DURATION_RE.search(stderr_text)
        if m:
            duration = round(int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)), 3)

    count = None
    if transcriber is not None:
        count = _vocal_words(path, sha256, runner, ffmpeg, transcriber, cache_dir)

    doc = {
        "schema": SCHEMA_TRACK,
        "sha256": sha256,
        "duration_s": duration,
        "loudness_i": _float_or_none(loud.get("input_i"), 2),
        "lra": _float_or_none(loud.get("input_lra"), 2),
        "true_peak": _float_or_none(loud.get("input_tp"), 2),
        "vocal_words": count,
        "vocals": None if count is None else count > VOCAL_WORDS_MAX,
        "onsets_per_s": onsets,
        "treble_share": treble,
    }
    write_json_atomic(cache_file, doc)
    return doc


# --- rank ----------------------------------------------------------------------------------------

def _shelf_files(music_dir: Path) -> list[str]:
    """Relative paths of audio files exactly two levels down, links skipped."""
    out: list[str] = []
    for lic in _ls(music_dir):
        st = _lstat(music_dir / lic)
        if st is None or not stat.S_ISDIR(st.st_mode):
            continue
        for mood in _ls(music_dir / lic):
            st = _lstat(music_dir / lic / mood)
            if st is None or not stat.S_ISDIR(st.st_mode):
                continue
            for name in _ls(music_dir / lic / mood):
                st = _lstat(music_dir / lic / mood / name)
                if st is None or not stat.S_ISREG(st.st_mode):
                    continue
                if os.path.splitext(name)[1].lower() in AUDIO_EXT:
                    out.append(f"{lic}/{mood}/{name}")
    return out


def _scaled_ranks(values: list, n: int) -> list[float]:
    """Rank on a 0..n-1 scale; ties share the mean position; None sits in the middle."""
    middle = (n - 1) / 2.0
    known = sorted((v, i) for i, v in enumerate(values) if v is not None)
    k = len(known)
    ranks = [middle] * n
    pos = 0
    while pos < k:
        end = pos
        while end + 1 < k and known[end + 1][0] == known[pos][0]:
            end += 1
        mean_pos = (pos + end) / 2.0
        scaled = mean_pos * (n - 1) / (k - 1) if k > 1 else middle
        for j in range(pos, end + 1):
            ranks[known[j][1]] = scaled
        pos = end + 1
    return ranks


def _energies(tracks: list[dict]) -> list[int]:
    n = len(tracks)
    if n == 1:
        return [3]
    on = _scaled_ranks([t["onsets_per_s"] for t in tracks], n)
    tr = _scaled_ranks([t["treble_share"] for t in tracks], n)
    order = sorted(range(n), key=lambda i: ((on[i] + tr[i]) / 2.0, tracks[i]["sha256"]))
    energy = [3] * n
    for position, i in enumerate(order):
        energy[i] = 1 + int(math.floor(4 * position / (n - 1) + 0.5))
    return energy


def rank(brief, lock, music_dir, measure) -> dict:
    """Rank the shelf for a brief (SCHEMA_CANDIDATES). measure(path, sha256) -> track doc."""
    music_dir = Path(music_dir)
    rejected = {k: 0 for k in REJECT_KEYS}
    known_files = {rec["file"] for rec in lock.values()}
    rejected["no_record"] = sum(1 for f in _shelf_files(music_dir) if f not in known_files)
    moods: dict[str, int] = {}
    for rec in lock.values():
        moods[rec["mood"]] = moods.get(rec["mood"], 0) + 1
    avoid = set(brief.get("avoid") or [])

    eligible: list[dict] = []
    for sha in sorted(lock):
        rec = lock[sha]
        try:
            path = track_path(music_dir, rec)
        except MusicError:
            rejected["missing_file"] += 1
            continue
        try:
            if sha256_file(path) != sha:
                rejected["hash_mismatch"] += 1
                continue
        except OSError:
            rejected["missing_file"] += 1
            continue
        try:
            doc = measure(path, sha)
        except Exception:  # noqa: BLE001  unmeasured, never passes
            doc = None
        if not isinstance(doc, dict) or doc.get("loudness_i") is None or doc.get("duration_s") is None:
            rejected["unmeasured"] += 1
            continue
        if doc.get("vocals") is True:
            rejected["vocals"] += 1
            continue
        if doc.get("vocals") is not False:
            rejected["vocals_unknown"] += 1
            continue
        if doc["duration_s"] < MIN_TRACK_S:
            rejected["too_short"] += 1
            continue
        if sha in avoid:
            rejected["recent"] += 1
            continue
        eligible.append({**rec, **{k: doc.get(k) for k in (
            "duration_s", "loudness_i", "lra", "true_peak", "onsets_per_s", "treble_share")}})

    for t, e in zip(eligible, _energies(eligible) if eligible else []):
        t["energy"] = e
    want_mood, want_energy = brief["mood"], brief["energy"]
    eligible.sort(key=lambda t: (t["mood"] != want_mood, abs(t["energy"] - want_energy), t["title"], t["sha256"]))

    candidates = []
    for i, t in enumerate(eligible[:TOP_N]):
        mood_part = (f"mood {t['mood']} matches" if t["mood"] == want_mood
                     else f"mood {t['mood']}, asked {want_mood}")
        candidates.append({
            "rank": i + 1, "sha256": t["sha256"], "file": t["file"], "title": t["title"],
            "artist": t["artist"], "licence": t["licence"], "mood": t["mood"], "energy": t["energy"],
            "duration_s": t["duration_s"], "loudness_i": t["loudness_i"], "lra": t["lra"],
            "true_peak": t["true_peak"],
            "reason": f"{mood_part}; energy {t['energy']}, asked {want_energy}",
        })
    return {
        "schema": SCHEMA_CANDIDATES,
        "brief": {"mood": want_mood, "energy": want_energy},
        "shelf": {"tracks": len(lock), "moods": dict(sorted(moods.items()))},
        "rejected": rejected,
        "candidates": candidates,
    }


# --- cues ----------------------------------------------------------------------------------------

def _none_doc(reason: str) -> dict:
    return {"schema": SCHEMA_MUSIC, "pick": "none", "track": None, "cues": [], "reason": reason}


def _cue(cid: str, start: float, end: float, fade_in: float, anchor: dict) -> dict:
    length = end - start
    return {
        "id": cid, "start_s": round(start, 3), "end_s": round(end, 3), "track_in_s": 0.0,
        "fade_in_s": round(min(fade_in, length / 3.0), 3),
        "fade_out_s": round(min(3.0, length / 3.0), 3),
        "anchor": anchor,
    }


def build_music(edl, brief, candidates, phrase_starts=None) -> dict:
    """Pick a track and build its intro and outro cues from a compiled EDL (SCHEMA_MUSIC)."""
    pick = brief.get("pick", 1)
    if pick == "none":
        return _none_doc("asked for no music")
    cands = (candidates or {}).get("candidates") or []
    if not cands:
        return _none_doc("no track passed")
    if type(pick) is not int or pick < 1 or pick > len(cands):
        return _none_doc(f"pick {pick} of {len(cands)} candidates")
    c = cands[pick - 1]
    track_len = float(c["duration_s"])
    total = float(edl["computed_seconds"])
    chapters = edl.get("chapters") or []
    notes: list[str] = []
    cues: list[dict] = []

    intro_max = brief.get("intro_max_s", DEFAULT_INTRO_MAX_S)
    if intro_max > 0:
        end, anchor = min(float(intro_max), total), {"intro_max_s": intro_max}
        if len(chapters) >= 2 and float(chapters[1]["at"]) < end:
            end, anchor = float(chapters[1]["at"]), {"chapter": 2}
        if track_len < end:
            end = track_len
            notes.append("intro cut at the track's end")
        if end >= MIN_CUE_S:
            cues.append(_cue("intro", 0.0, end, 1.0, anchor))
        else:
            notes.append("intro under 3 s, skipped")

    outro = brief.get("outro", dict(DEFAULT_OUTRO))
    if outro != "none":
        start = None
        anchor = outro
        if "chapter" in outro:
            n = outro["chapter"]
            if len(chapters) >= n:
                start = float(chapters[n - 1]["at"])
            else:
                notes.append(f"chapter {n} missing, outro is the last {DEFAULT_OUTRO['last_s']} s")
        elif "phrase" in outro:
            pid = outro["phrase"]
            if phrase_starts and pid in phrase_starts:
                start = float(phrase_starts[pid])
            else:
                notes.append(f"phrase {pid} missing, outro is the last {DEFAULT_OUTRO['last_s']} s")
        else:
            start = total - float(outro["last_s"])
        if start is None:
            anchor = dict(DEFAULT_OUTRO)
            start = total - float(DEFAULT_OUTRO["last_s"])
        if total - track_len > max(start, 0.0):
            notes.append("outro starts later, the track is shorter")
        start = max(start, 0.0, total - track_len)
        if total - start < MIN_CUE_S:
            notes.append("outro under 3 s, skipped")
        elif cues and cues[0]["end_s"] > round(start, 3):
            notes.append("outro overlaps the intro, dropped")
        else:
            cues.append(_cue("outro", start, total, 2.0, dict(anchor)))

    reason = f"rank {pick} of {len(cands)}: {c['reason']}"
    if notes:
        reason += "; " + "; ".join(notes)
    if not cues:
        return _none_doc(f"no cue fits: {'; '.join(notes) or 'none asked'}")
    return {
        "schema": SCHEMA_MUSIC,
        "pick": pick,
        "track": {
            "sha256": c["sha256"], "file": c["file"], "title": c["title"], "artist": c["artist"],
            "licence": c["licence"], "source": SOURCES.get(c["licence"]),
            "credit": credit_for(c["licence"], c["title"], c["artist"]),
            "duration_s": c["duration_s"], "loudness_i": c["loudness_i"],
        },
        "cues": cues,
        "reason": reason,
    }


def edl_cues(music_doc) -> list[dict]:
    """The EDL "music" entries for a music doc; [] when no track is used."""
    track = (music_doc or {}).get("track")
    if not track:
        return []
    return [
        {
            "id": cue["id"], "track": track["sha256"], "file": track["file"],
            "start_s": cue["start_s"], "end_s": cue["end_s"], "track_in_s": cue["track_in_s"],
            "fade_in_s": cue["fade_in_s"], "fade_out_s": cue["fade_out_s"],
            "loudness_i": track["loudness_i"],
        }
        for cue in music_doc.get("cues") or []
    ]


def fingerprint(brief, candidates) -> str:
    """sha256 of the brief and candidates (canonical JSON); "none" without a brief."""
    if brief is None:
        return "none"
    return sha256_json({"brief": brief, "candidates": candidates})


# --- mix -----------------------------------------------------------------------------------------

def mix_plan(edl_music, voice_i: float) -> dict:
    """Per-cue gains and the duck settings for a measured voice loudness."""
    if not _is_num(voice_i):
        raise MusicError("voice loudness is unknown")
    cues = []
    for cue in edl_music:
        if not _is_num(cue.get("loudness_i")):
            raise MusicError("track loudness is unknown")
        cues.append({
            "id": cue["id"], "track": cue["track"],
            "gain_db": round(voice_i - ALONE_DB - cue["loudness_i"], 2),
            "start_s": cue["start_s"], "end_s": cue["end_s"],
        })
    duck = {
        "threshold_db": round(voice_i - DUCK["knee_db"], 2),
        "ratio": DUCK["ratio"], "attack_ms": DUCK["attack_ms"], "release_ms": DUCK["release_ms"],
    }
    return {"cues": cues, "duck": duck}


def mix_inputs(edl_music, music_dir, lock) -> list[str]:
    """ffmpeg input args per cue. Refuses a track with no record or whose file does not match its hash."""
    args: list[str] = []
    checked: dict[str, Path] = {}
    for cue in edl_music:
        sha = cue.get("track")
        rec = lock.get(sha) if isinstance(sha, str) else None
        if rec is None:
            raise MusicError("track has no licence record")
        if sha not in checked:
            path = track_path(music_dir, rec)
            try:
                digest = sha256_file(path)
            except OSError:
                raise MusicError("track file cannot be read") from None
            if digest != sha:
                raise MusicError("track file does not match its hash")
            checked[sha] = path
        length = float(cue["end_s"]) - float(cue["start_s"])
        args += ["-ss", f"{float(cue['track_in_s']):.3f}", "-t", f"{length:.3f}", "-i", str(checked[sha])]
    return args


def mix_filter(edl_music, plan, first_input: int = 1) -> tuple[str, str]:
    """The filter_complex text mixing the cues under the voice ([0:a]), and its output label."""
    if not edl_music:
        raise MusicError("no music cues to mix")
    if len(plan["cues"]) != len(edl_music):
        raise MusicError("mix plan does not match the cues")
    parts = ["[0:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit=2[voice][key]"]
    for k, (cue, planned) in enumerate(zip(edl_music, plan["cues"])):
        length = float(cue["end_s"]) - float(cue["start_s"])
        fi, fo = float(cue["fade_in_s"]), float(cue["fade_out_s"])
        start_ms = int(round(float(cue["start_s"]) * 1000))
        parts.append(
            f"[{first_input + k}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"volume={float(planned['gain_db']):.2f}dB,"
            f"afade=t=in:st=0:d={fi:.3f},"
            f"afade=t=out:st={max(length - fo, 0.0):.3f}:d={fo:.3f},"
            f"adelay={start_ms}:all=1[m{k}]"
        )
    if len(edl_music) >= 2:
        labels = "".join(f"[m{k}]" for k in range(len(edl_music)))
        parts.append(f"{labels}amix=inputs={len(edl_music)}:normalize=0:duration=longest[bed]")
        bed = "[bed]"
    else:
        bed = "[m0]"
    duck = plan["duck"]
    linear = min(1.0, max(0.000976, 10 ** (float(duck["threshold_db"]) / 20.0)))
    parts.append(
        f"{bed}[key]sidechaincompress=threshold={linear:.6f}:ratio={float(duck['ratio']):.2f}"
        f":attack={int(duck['attack_ms'])}:release={int(duck['release_ms'])}[duck]"
    )
    parts.append("[voice][duck]amix=inputs=2:normalize=0:duration=first[mix]")
    return ";".join(parts), "[mix]"
