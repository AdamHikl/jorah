"""Automated quality gates (05 §8.7); unknown measurements never pass and block `ok`."""
from __future__ import annotations

import argparse
import array
import difflib
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path

from . import decode_output, default_run, write_json_atomic
from .overlays import full_windows

UNKNOWN = "unknown"

_BLACK_RE = re.compile(
    r"black_start:\s*(-?\d+(?:\.\d+)?)\s+black_end:\s*(-?\d+(?:\.\d+)?)"
)
_FREEZE_START_RE = re.compile(r"freeze_start:\s*(-?\d+(?:\.\d+)?)")
_FREEZE_END_RE = re.compile(r"freeze_end:\s*(-?\d+(?:\.\d+)?)")
_EBUR_I_RE = re.compile(r"^\s*I:\s*(-?\d+(?:\.\d+)?)\s+LUFS", re.M)
_EBUR_TP_RE = re.compile(r"Peak:\s*(-?\d+(?:\.\d+)?)\s+dB(?:FS|TP)")
_SRT_TIME_RE = re.compile(
    r"^(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2}),(\d{3})$"
)


def _gate(name: str, status: str, detail: str) -> dict:
    return {"name": name, "status": status, "detail": detail}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def check_faststart(path: str | Path) -> bool | None:
    """Return True if moov atom precedes mdat in the first 64 KB, False if not, None if unreadable."""
    try:
        with open(path, "rb") as f:
            head = f.read(65536)
    except OSError:
        return None
    moov = head.find(b"moov")
    mdat = head.find(b"mdat")
    if moov == -1:
        return False
    return mdat == -1 or moov < mdat


def parse_ebur128(stderr_text: str) -> dict:
    """Parse integrated LUFS and true peak from ffmpeg ebur128=peak=true stderr summary."""
    summary_idx = stderr_text.rfind("Summary:")
    tail = stderr_text[summary_idx:] if summary_idx != -1 else stderr_text
    m_i = _EBUR_I_RE.search(tail)
    m_tp = _EBUR_TP_RE.search(tail)
    return {
        "integrated_lufs": float(m_i.group(1)) if m_i else UNKNOWN,
        "true_peak_dbtp": float(m_tp.group(1)) if m_tp else UNKNOWN,
    }


def parse_blackdetect(stderr_text: str) -> list[dict]:
    """Parse blackdetect intervals from ffmpeg stderr."""
    return [
        {"start": float(m.group(1)), "end": float(m.group(2))}
        for m in _BLACK_RE.finditer(stderr_text)
    ]


def parse_freezedetect(stderr_text: str) -> list[dict]:
    """Parse freezedetect intervals from ffmpeg stderr."""
    out: list[dict] = []
    open_start: float | None = None
    for line in stderr_text.splitlines():
        if ms := _FREEZE_START_RE.search(line):
            open_start = float(ms.group(1))
        if me := _FREEZE_END_RE.search(line):
            if open_start is not None:
                out.append({"start": open_start, "end": float(me.group(1))})
                open_start = None
    if open_start is not None:
        out.append({"start": open_start, "end": None})
    return out


def _srt_to_s(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600.0 + int(m) * 60.0 + int(s) + int(ms) / 1000.0


def parse_srt(text: str) -> list[dict]:
    """Parse SRT subtitle text into [{index, start, end, text}]."""
    cues: list[dict] = []
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        time_idx = 1 if lines[0].isdigit() else 0
        if time_idx >= len(lines):
            continue
        m = _SRT_TIME_RE.match(lines[time_idx])
        if not m:
            raise ValueError(f"malformed SRT timestamp line: {lines[time_idx]!r}")
        start_s = _srt_to_s(*m.groups()[:4])
        end_s = _srt_to_s(*m.groups()[4:])
        cues.append(
            {
                "index": int(lines[0]) if lines[0].isdigit() else len(cues) + 1,
                "start": start_s,
                "end": end_s,
                "text": " ".join(lines[time_idx + 1 :]),
            }
        )
    return cues


def pop_gate(
    samples,
    rate: int,
    boundaries_s: list[float],
    window_ms: float = 10.0,
    context_ms: float = 200.0,
    max_db: float = 6.0,
) -> dict:
    """Check each output cut boundary for amplitude spikes > max_db over local context RMS."""
    if samples is None or rate <= 0:
        return _gate("pops", UNKNOWN, "no decoded audio samples available")
    n = len(samples)
    if n == 0:
        return _gate("pops", UNKNOWN, "decoded audio is empty")
    if not boundaries_s:
        return _gate("pops", "pass", "0 cut boundaries")

    win = max(1, int(round((window_ms / 1000.0) * rate)))
    ctx = max(win + 1, int(round((context_ms / 1000.0) * rate)))
    worst_db = float("-inf")
    worst_t = 0.0

    for t_s in boundaries_s:
        center = int(round(t_s * rate))
        w0 = max(0, center - win)
        w1 = min(n, center + win)
        c0 = max(0, center - ctx)
        c1 = min(n, center + ctx)
        win_slice = samples[w0:w1]
        if not win_slice:
            continue
        peak = max(abs(float(x)) for x in win_slice)
        ctx_sq = 0.0
        ctx_cnt = 0
        for i in range(c0, w0):
            v = float(samples[i])
            ctx_sq += v * v
            ctx_cnt += 1
        for i in range(w1, c1):
            v = float(samples[i])
            ctx_sq += v * v
            ctx_cnt += 1
        if ctx_cnt == 0:
            continue
        rms = math.sqrt(ctx_sq / ctx_cnt)
        if rms == 0.0:
            db = float("inf") if peak > 0.0 else 0.0
        else:
            db = 20.0 * math.log10(peak / rms) if peak > 0.0 else float("-inf")
        if db > worst_db:
            worst_db = db
            worst_t = t_s
        if db > max_db:
            return _gate(
                "pops",
                "fail",
                f"spike {db:.2f} dB (> {max_db:g} dB) at boundary {t_s:.3f}s",
            )

    detail = f"max boundary peak/rms {worst_db:.2f} dB at {worst_t:.3f}s" if worst_db > float("-inf") else "silent boundaries"
    return _gate("pops", "pass", detail)


def _edl_boundaries(edl: dict) -> list[float]:
    fps_val = float(Fraction(edl["fps"]))
    boundaries: list[float] = []
    acc = 0.0
    segs = edl.get("segments") or []
    for seg in segs[:-1]:
        acc += (float(seg["out_frame"]) - float(seg["in_frame"])) / fps_val
        boundaries.append(acc)
    return boundaries


def _expected_kept_words(edl: dict, words_by_clip: dict[str, list[dict]]) -> list[dict]:
    fps_val = float(Fraction(edl["fps"]))
    out: list[dict] = []
    offset = 0.0
    for seg in edl.get("segments") or []:
        s_in = float(seg["in_frame"]) / fps_val
        s_out = float(seg["out_frame"]) / fps_val
        for w in words_by_clip.get(seg["source"]) or []:
            if not (w.get("text") or "").strip():
                continue
            if float(w["end"]) > s_in and float(w["start"]) < s_out:
                out.append(
                    {
                        "text": str(w["text"]),
                        "norm": _norm(str(w["text"])),
                        "out_start": max(0.0, float(w["start"]) - s_in) + offset,
                    }
                )
        offset += s_out - s_in
    return [w for w in out if w["norm"]]


def _parse_rate_float(rate_str) -> float | None:
    if isinstance(rate_str, (int, float)) and not isinstance(rate_str, bool):
        return float(rate_str)
    if isinstance(rate_str, str) and "/" in rate_str:
        a, _, b = rate_str.partition("/")
        try:
            fa, fb = float(a), float(b)
            return fa / fb if fb > 0 else None
        except ValueError:
            return None
    try:
        return float(rate_str)
    except (TypeError, ValueError):
        return None


POP_RATE = 48000


def ffmpeg_decoder(run, ffmpeg: str | Path, rate: int = POP_RATE):
    """Return a decoder that reads final.mp4's audio as mono 16-bit samples through ffmpeg.

    The decoder returns (samples, rate), or None when ffmpeg fails or yields no audio, so the
    pops gate reports unknown instead of passing.
    """
    runner = run or default_run

    def decode(path: Path):
        proc = runner([
            str(ffmpeg), "-nostdin", "-hide_banner", "-v", "error",
            "-i", str(path), "-vn", "-ac", "1", "-ar", str(rate),
            "-f", "s16le", "-c:a", "pcm_s16le", "-",
        ])
        raw = proc.stdout if isinstance(proc.stdout, bytes) else b""
        if proc.returncode != 0 or len(raw) < 2:
            return None
        samples = array.array("h")
        samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
        if sys.byteorder != "little":
            samples.byteswap()
        return samples, rate

    return decode


def measure(
    run,
    ffmpeg: str | Path,
    ffprobe: str | Path,
    final: str | Path,
    decoder=None,
) -> dict:
    """Gather raw measurements from final.mp4 using ffprobe, ffmpeg filters, and optional decoder."""
    runner = run or default_run
    final_path = Path(final)
    out: dict = {
        "ffprobe": UNKNOWN,
        "loudness": {"integrated_lufs": UNKNOWN, "true_peak_dbtp": UNKNOWN},
        "black": UNKNOWN,
        "freeze": UNKNOWN,
        "faststart": UNKNOWN,
        "samples": None,
        "sample_rate": None,
    }

    p_probe = runner([
        str(ffprobe), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", "--", str(final_path),
    ])
    if p_probe.returncode == 0:
        try:
            out["ffprobe"] = json.loads(decode_output(p_probe.stdout))
        except ValueError:
            out["ffprobe"] = UNKNOWN

    p_ebur = runner([
        str(ffmpeg), "-nostdin", "-hide_banner", "-nostats",
        "-i", str(final_path), "-af", "ebur128=peak=true", "-vn", "-f", "null", "-",
    ])
    if p_ebur.returncode == 0:
        out["loudness"] = parse_ebur128(decode_output(p_ebur.stderr))

    p_black = runner([
        str(ffmpeg), "-nostdin", "-hide_banner", "-nostats",
        "-i", str(final_path), "-vf", "blackdetect=d=0.1:pix_th=0.10", "-an", "-f", "null", "-",
    ])
    if p_black.returncode == 0:
        out["black"] = parse_blackdetect(decode_output(p_black.stderr))

    p_freeze = runner([
        str(ffmpeg), "-nostdin", "-hide_banner", "-nostats",
        "-i", str(final_path), "-vf", "freezedetect=n=-60dB:d=2", "-an", "-f", "null", "-",
    ])
    if p_freeze.returncode == 0:
        out["freeze"] = parse_freezedetect(decode_output(p_freeze.stderr))

    fs = check_faststart(final_path)
    out["faststart"] = fs if fs is not None else UNKNOWN

    if decoder is not None:
        decoded = decoder(final_path)
        if decoded is not None:
            out["samples"], out["sample_rate"] = decoded

    return out


def gate_duration(edl: dict, ffprobe_data) -> dict:
    if not isinstance(ffprobe_data, dict):
        return _gate("duration", UNKNOWN, "ffprobe duration unknown")
    fmt_dur = (ffprobe_data.get("format") or {}).get("duration")
    try:
        actual = float(fmt_dur)
    except (TypeError, ValueError):
        return _gate("duration", UNKNOWN, "ffprobe duration unknown")

    fps_val = float(Fraction(edl["fps"]))
    segs = edl.get("segments") or []
    computed = float(edl["computed_seconds"])
    frame_tol = max(1, len(segs)) / fps_val
    if abs(actual - computed) > frame_tol:
        return _gate(
            "duration",
            "fail",
            f"actual {actual:.3f}s differs from EDL computed {computed:.3f}s by > {frame_tol:.3f}s",
        )
    target = float(edl["target_seconds"])
    if edl.get("hard_length"):
        if abs(actual - target) > 1.0:
            return _gate("duration", "fail", f"actual {actual:.3f}s outside hard target {target:.3f}s ±1s")
    else:
        if abs(actual - target) > 0.10 * target:
            return _gate("duration", "fail", f"actual {actual:.3f}s outside target {target:.3f}s ±10%")
    return _gate("duration", "pass", f"actual {actual:.3f}s, computed {computed:.3f}s, target {target:.3f}s")


def gate_word_integrity(edl: dict, words_by_clip: dict[str, list[dict]] | None) -> dict:
    if words_by_clip is None:
        return _gate("word_integrity", UNKNOWN, "no transcript words provided")
    fps_val = float(Fraction(edl["fps"]))
    violations: list[str] = []
    for seg in edl.get("segments") or []:
        words = words_by_clip.get(seg["source"])
        if words is None:
            return _gate("word_integrity", UNKNOWN, f"missing words for {seg['source']}")
        t_in = float(seg["in_frame"]) / fps_val
        t_out = float(seg["out_frame"]) / fps_val
        for w in words:
            ws, we = float(w["start"]), float(w["end"])
            if ws + 1e-6 < t_in < we - 1e-6:
                violations.append(f"{seg['id']} in={t_in:.3f}s inside {w.get('text')!r}")
            if ws + 1e-6 < t_out < we - 1e-6:
                violations.append(f"{seg['id']} out={t_out:.3f}s inside {w.get('text')!r}")
    if violations:
        return _gate("word_integrity", "fail", "; ".join(violations[:5]))
    return _gate("word_integrity", "pass", "0 boundary violations")


def gate_loudness(loudness: dict) -> dict:
    lufs = (loudness or {}).get("integrated_lufs", UNKNOWN)
    tp = (loudness or {}).get("true_peak_dbtp", UNKNOWN)
    if lufs == UNKNOWN or tp == UNKNOWN or lufs is None or tp is None:
        return _gate("loudness", UNKNOWN, "ebur128 measurement unavailable")
    lufs = float(lufs)
    tp = float(tp)
    if not (-15.0 <= lufs <= -13.0):
        return _gate("loudness", "fail", f"integrated loudness {lufs:.2f} LUFS outside -14 ±1 LUFS")
    if tp > -1.0:
        return _gate("loudness", "fail", f"true peak {tp:.2f} dBTP exceeds -1.0 dBTP")
    return _gate("loudness", "pass", f"I={lufs:.2f} LUFS, TP={tp:.2f} dBTP")


EXEMPT_TOL_S = 0.1


def _inside(iv: dict, windows, end_s: float | None) -> str | None:
    """The id of the full-frame overlay window that holds this interval, if any."""
    a, b = iv.get("start"), iv.get("end")
    for ws, we, oid in windows:
        reaches_end = end_s is not None and we >= end_s - EXEMPT_TOL_S
        if a is None or a < ws - EXEMPT_TOL_S:
            continue
        if (b is None and reaches_end) or (b is not None and b <= we + EXEMPT_TOL_S):
            return oid
    return None


def gate_picture(black, freeze, windows=(), end_s: float | None = None) -> dict:
    """Black or frozen frames fail, except inside a full-frame overlay the EDL declares.

    A card on the dark studio background holds still on purpose, so a black or
    freeze interval wholly inside its window is exempt and named in the detail.
    """
    if black == UNKNOWN or freeze == UNKNOWN or black is None or freeze is None:
        return _gate("picture", UNKNOWN, "blackdetect/freezedetect measurement unavailable")
    exempt: list[str] = []
    left = {"black": [], "freeze": []}
    for kind, ivs in (("black", black), ("freeze", freeze)):
        for iv in ivs:
            oid = _inside(iv, windows, end_s)
            if oid:
                exempt.append(f"{kind} in {oid}")
            else:
                left[kind].append(iv)
    note = f"; exempt inside full-frame overlays: {', '.join(exempt)}" if exempt else ""
    if left["black"]:
        return _gate("picture", "fail", f"{len(left['black'])} black interval(s) detected: {left['black'][0]}{note}")
    if left["freeze"]:
        return _gate("picture", "fail", f"{len(left['freeze'])} freeze interval(s) detected: {left['freeze'][0]}{note}")
    return _gate("picture", "pass", "no black or frozen frames" + note)


def gate_format(edl: dict, ffprobe_data, faststart) -> dict:
    if not isinstance(ffprobe_data, dict) or faststart in (UNKNOWN, None):
        return _gate("format", UNKNOWN, "ffprobe or faststart check unavailable")
    streams = ffprobe_data.get("streams") or []
    vid = next((s for s in streams if s.get("codec_type") == "video"), None)
    aud = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not vid or not aud:
        return _gate("format", UNKNOWN, "missing video or audio stream in ffprobe")

    edl_fps = float(Fraction(edl["fps"]))
    want_w, want_h = int(edl.get("width", 3840)), int(edl.get("height", 2160))
    actual_fps = _parse_rate_float(vid.get("avg_frame_rate")) or _parse_rate_float(vid.get("r_frame_rate"))
    checks = [
        ("codec", vid.get("codec_name") == "h264", vid.get("codec_name")),
        ("profile", str(vid.get("profile", "")).lower() == "high", vid.get("profile")),
        ("pix_fmt", vid.get("pix_fmt") == "yuv420p", vid.get("pix_fmt")),
        ("resolution", vid.get("width") == want_w and vid.get("height") == want_h, f"{vid.get('width')}x{vid.get('height')}"),
        ("fps", actual_fps is not None and abs(actual_fps - edl_fps) < 0.02, actual_fps),
        ("audio_codec", aud.get("codec_name") == "aac", aud.get("codec_name")),
        ("sample_rate", str(aud.get("sample_rate")) == "48000", aud.get("sample_rate")),
        ("color_primaries", vid.get("color_primaries") == "bt709", vid.get("color_primaries")),
        ("color_transfer", vid.get("color_transfer") == "bt709", vid.get("color_transfer")),
        ("color_space", vid.get("color_space") == "bt709", vid.get("color_space")),
        ("faststart", faststart is True, faststart),
    ]
    missing = [name for name, _, val in checks if val in (None, UNKNOWN, "")]
    if missing:
        return _gate("format", UNKNOWN, f"missing format fields: {', '.join(missing)}")
    bad = [f"{name}={val}" for name, ok, val in checks if not ok]
    if bad:
        return _gate("format", "fail", "; ".join(bad))
    return _gate("format", "pass", f"h264 High yuv420p {want_w}x{want_h} bt709 aac 48kHz faststart")


def gate_captions(
    edl: dict,
    srt_text: str | None,
    duration: float | None,
    words_by_clip: dict[str, list[dict]] | None = None,
) -> dict:
    if srt_text is None:
        return _gate("captions", UNKNOWN, "no SRT provided")
    if duration is None or duration == UNKNOWN:
        return _gate("captions", UNKNOWN, "duration unknown for caption range check")
    try:
        cues = parse_srt(srt_text)
    except ValueError as e:
        return _gate("captions", "fail", str(e))

    prev_end = 0.0
    for c in cues:
        if c["start"] < 0 or c["end"] <= c["start"] or c["end"] > float(duration) + 0.05:
            return _gate("captions", "fail", f"cue {c['index']} out of range [0, {float(duration):.3f}]")
        if c["start"] < prev_end:
            return _gate("captions", "fail", f"cue {c['index']} overlaps previous cue ({c['start']:.3f} < {prev_end:.3f})")
        prev_end = c["end"]

    if words_by_clip is not None and cues:
        expected = _expected_kept_words(edl, words_by_clip)
        cursor = 0
        for c in cues:
            cue_words = [_norm(t) for t in c["text"].split() if _norm(t)]
            if not cue_words:
                continue
            first_norm = cue_words[0]
            matched_pos = None
            for pos in range(cursor, len(expected)):
                if expected[pos]["norm"] == first_norm:
                    matched_pos = pos
                    break
            if matched_pos is None:
                return _gate("captions", "fail", f"cue {c['index']} word {first_norm!r} not found in EDL words")
            drift = abs(c["start"] - expected[matched_pos]["out_start"])
            if drift > 0.100:
                return _gate("captions", "fail", f"cue {c['index']} start drift {drift * 1000:.1f}ms > 100ms")
            cursor = matched_pos + len(cue_words)

    return _gate("captions", "pass", f"{len(cues)} cue(s) in range, ordered, synced")


def gate_content_and_sync(
    edl: dict,
    words_by_clip: dict[str, list[dict]] | None,
    retranscript_words: list[dict] | None,
) -> tuple[dict, dict]:
    if retranscript_words is None or words_by_clip is None:
        reason = "no re-transcript provided" if retranscript_words is None else "no source transcript words provided"
        return _gate("content_match", UNKNOWN, reason), _gate("av_sync", UNKNOWN, reason)

    expected = _expected_kept_words(edl, words_by_clip)
    actual = [
        {"norm": _norm(str(w.get("text", ""))), "start": float(w["start"])}
        for w in retranscript_words
        if _norm(str(w.get("text", "")))
    ]
    exp_norms = [w["norm"] for w in expected]
    act_norms = [w["norm"] for w in actual]
    sm = difflib.SequenceMatcher(None, exp_norms, act_norms)
    ratio = sm.ratio()
    if ratio >= 0.98:
        content_gate = _gate("content_match", "pass", f"word match ratio {ratio:.4f}")
    else:
        content_gate = _gate("content_match", "fail", f"word match ratio {ratio:.4f} < 0.98")

    matched_pairs: list[tuple[int, int]] = []
    for block in sm.get_matching_blocks():
        for k in range(block.size):
            matched_pairs.append((block.a + k, block.b + k))

    if not matched_pairs:
        av_gate = _gate("av_sync", "fail", "no matched words to measure A/V sync")
    else:
        samples_idx = [0, len(matched_pairs) // 2, len(matched_pairs) - 1]
        drifts = [
            abs(actual[b]["start"] - expected[a]["out_start"])
            for a, b in (matched_pairs[i] for i in samples_idx)
        ]
        max_drift = max(drifts)
        if max_drift <= 0.100:
            av_gate = _gate("av_sync", "pass", f"max start/mid/end drift {max_drift * 1000:.1f}ms")
        else:
            av_gate = _gate("av_sync", "fail", f"max start/mid/end drift {max_drift * 1000:.1f}ms > 100ms")

    return content_gate, av_gate


MUSIC_MIX_SCHEMA = "jorah-video/music-mix@1"


MUSIC_DOC_SCHEMA = "jorah-video/music@1"
_TRACK_FIELDS = ("file", "licence", "title", "artist", "source", "credit")


def _music_doc_matches(cues: list, lock: dict, doc) -> str | None:
    """edit/music.json's track must be the cues' track and say exactly what its lock record says
    (licence, names, source, credit): the pack's credit comes from it. None when it does, else
    the reason; "unknown" when there is no music doc to check."""
    if doc is None:
        return "unknown"
    t = doc.get("track") if isinstance(doc, dict) and doc.get("schema") == MUSIC_DOC_SCHEMA else None
    if not isinstance(t, dict) or any(not isinstance(c, dict) or c.get("track") != t.get("sha256") for c in cues):
        return "edit/music.json and the EDL disagree"
    rec = lock.get(t.get("sha256"))
    if isinstance(rec, dict) and any(t.get(k) != rec.get(k) for k in _TRACK_FIELDS):
        return "edit/music.json differs from the track's lock record"
    return None


def gate_music(edl: dict, lock: dict | None, mix, lock_error: str | None = None, doc=None) -> dict:
    """Music cues need a licence record each, a music doc that matches it, mix evidence for each cue
    and a linear normalise.

    lock is None when no lock path was given (unknown); mix is the evidence doc or None; doc is
    edit/music.json or None (unknown). A cue with no record, a doc that disagrees with the lock or
    a dynamic normalise fails; anything missing is unknown.
    """
    cues = edl.get("music") or []
    n = len(cues)
    fails: list[str] = []
    unknowns: list[str] = []
    if lock_error is not None:
        fails.append("the music lock can't be read")
    elif lock is None:
        unknowns.append("no music lock given")
    else:
        missing = sum(1 for c in cues if not isinstance(c, dict) or c.get("track") not in lock)
        if missing:
            fails.append(f"{missing} of {n} cues have no licence record")
        why = _music_doc_matches(cues, lock, doc)
        if why == "unknown":
            unknowns.append("no music doc")
        elif why is not None:
            fails.append(why)
    lra = None
    if not isinstance(mix, dict) or mix.get("schema") != MUSIC_MIX_SCHEMA or not isinstance(mix.get("cues"), list):
        unknowns.append("no mix evidence")
    else:
        if len(mix["cues"]) != n:
            fails.append(f"mix evidence has {len(mix['cues'])} cues, the EDL {n}")
        mixed = mix.get("mixed") if isinstance(mix.get("mixed"), dict) else {}
        lra = mixed.get("input_lra")
        norm = mix.get("normalization_type")
        if norm == "dynamic":
            fails.append("loudness normalise was dynamic")
        elif norm is None:
            unknowns.append("normalization type unknown")
        elif norm != "linear":
            fails.append("loudness normalise was not linear")
    lra_txt = f"{float(lra):.1f} LU" if isinstance(lra, (int, float)) and not isinstance(lra, bool) else "unknown"
    detail = f"{n} cues; mixed loudness range {lra_txt}"
    if fails:
        return _gate("music", "fail", f"{detail}; " + "; ".join(fails + unknowns))
    if unknowns:
        return _gate("music", UNKNOWN, f"{detail}; " + "; ".join(unknowns))
    return _gate("music", "pass", detail)


def evaluate(
    edl: dict,
    measurements: dict,
    words_by_clip: dict[str, list[dict]] | None = None,
    srt_text: str | None = None,
    retranscript_words: list[dict] | None = None,
    music: dict | None = None,
) -> dict:
    """Evaluate all gates purely from measurements and EDL. `ok` is True iff every gate passes."""
    ffprobe_data = measurements.get("ffprobe", UNKNOWN)
    dur_val: float | None = None
    if isinstance(ffprobe_data, dict):
        try:
            dur_val = float((ffprobe_data.get("format") or {}).get("duration"))
        except (TypeError, ValueError):
            dur_val = None

    content_gate, av_gate = gate_content_and_sync(edl, words_by_clip, retranscript_words)
    gates = [
        gate_duration(edl, ffprobe_data),
        gate_word_integrity(edl, words_by_clip),
        gate_loudness(measurements.get("loudness") or {}),
        gate_picture(
            measurements.get("black", UNKNOWN),
            measurements.get("freeze", UNKNOWN),
            full_windows(edl),
            edl.get("computed_seconds"),
        ),
        pop_gate(
            measurements.get("samples"),
            measurements.get("sample_rate") or 0,
            _edl_boundaries(edl),
        ),
        gate_format(edl, ffprobe_data, measurements.get("faststart", UNKNOWN)),
        gate_captions(edl, srt_text, dur_val, words_by_clip),
        content_gate,
        av_gate,
    ]
    if edl.get("music"):
        m = music or {}
        gates.append(gate_music(edl, m.get("lock"), m.get("mix"), m.get("lock_error"), m.get("doc")))
    ok = all(g["status"] == "pass" for g in gates)
    return {"schema": "jorah-video/gates@1", "ok": ok, "gates": gates}


def _load_words_for_edl(project_dir: Path, edl: dict) -> dict[str, list[dict]] | None:
    tdir = project_dir / "edit" / "transcripts"
    if not tdir.is_dir():
        return None
    out: dict[str, list[dict]] = {}
    for seg in edl.get("segments") or []:
        cid = seg["source"]
        if cid in out:
            continue
        p = tdir / f"{cid}.json"
        if not p.is_file():
            return None
        out[cid] = json.loads(p.read_text(encoding="utf-8")).get("words") or []
    return out


def _music_inputs(proj: Path, music_lock) -> dict:
    """The lock records and the mix evidence for gate_music; nothing is followed through a link."""
    from .music import MusicError, load_lock  # noqa: PLC0415  (lazy: music imports gates lazily)

    out: dict = {"lock": None, "mix": None, "lock_error": None, "doc": None}
    if music_lock:
        try:
            out["lock"] = load_lock(music_lock)
        except MusicError as e:
            out["lock_error"] = str(e)
    for key, path in (("mix", proj / "evidence" / "music-mix.json"), ("doc", proj / "edit" / "music.json")):
        if path.is_file() and not path.is_symlink():
            try:
                out[key] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                out[key] = None
    return out


def run_gates(
    final: str | Path,
    edl_path: str | Path,
    project_dir: str | Path,
    run=None,
    ffmpeg: str | Path = "ffmpeg",
    ffprobe: str | Path = "ffprobe",
    decoder=None,
    retranscript_words: list[dict] | None = None,
    words_by_clip: dict[str, list[dict]] | None = None,
    srt_path: str | Path | None = None,
    music_lock: str | Path | None = None,
) -> dict:
    """Measure `final`, evaluate all gates, and atomically write evidence/gates.json."""
    proj = Path(project_dir)
    edl = json.loads(Path(edl_path).read_text(encoding="utf-8"))
    words = words_by_clip if words_by_clip is not None else _load_words_for_edl(proj, edl)
    resolved_srt = Path(srt_path) if srt_path else (proj / "render" / "master.srt")
    srt_text = resolved_srt.read_text(encoding="utf-8") if resolved_srt.is_file() else None
    if decoder is None:
        decoder = ffmpeg_decoder(run, ffmpeg)
    meas = measure(run, ffmpeg, ffprobe, final, decoder=decoder)
    music = _music_inputs(proj, music_lock) if edl.get("music") else None
    report = evaluate(
        edl, meas, words_by_clip=words, srt_text=srt_text, retranscript_words=retranscript_words, music=music
    )
    write_json_atomic(proj / "evidence" / "gates.json", report)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run quality gates on final render against EDL")
    ap.add_argument("final", type=Path, help="Path to final.mp4")
    ap.add_argument("edl", type=Path, help="Path to edl.json")
    ap.add_argument("--project", type=Path, required=True, help="Project directory")
    ap.add_argument("--retranscript", type=Path, default=None, help="Optional re-transcript JSON in output time")
    ap.add_argument("--srt", type=Path, default=None, help="Optional SRT path (default <project>/render/master.srt)")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--ffprobe", default="ffprobe")
    ap.add_argument("--music-lock", type=Path, default=None, help="Music licence lock (needed when the EDL has music)")
    args = ap.parse_args(argv)

    retranscript = None
    if args.retranscript is not None:
        data = json.loads(args.retranscript.read_text(encoding="utf-8"))
        retranscript = data.get("words") if isinstance(data, dict) else data

    report = run_gates(
        args.final,
        args.edl,
        args.project,
        ffmpeg=args.ffmpeg,
        ffprobe=args.ffprobe,
        retranscript_words=retranscript,
        srt_path=args.srt,
        music_lock=args.music_lock,
    )
    print(json.dumps(report, indent=1))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
