"""Run and parse ffmpeg silencedetect to derive silence intervals and speech regions."""
from __future__ import annotations

import re
from pathlib import Path

from . import decode_output, default_run

_SILENCE_START = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")
_SILENCE_END = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def _clamp_interval(start: float, end: float, duration: float | None) -> tuple[float, float] | None:
    s = max(0.0, start)
    e = min(duration, end) if duration is not None else end
    if e <= s:
        return None
    return s, e


def parse_duration(stderr_text: str) -> float | None:
    """Extract container duration in seconds from ffmpeg header stderr, if present."""
    m = _DURATION_RE.search(stderr_text)
    if not m:
        return None
    h, m_, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return h * 3600.0 + m_ * 60.0 + s


def parse_silencedetect(stderr_text: str, duration: float | None = None) -> list[dict]:
    """Parse ffmpeg silencedetect stderr lines into [{start, end}].

    An open silence_start at EOF is closed at `duration` (when provided).
    """
    silences: list[dict] = []
    open_start: float | None = None

    for line in stderr_text.splitlines():
        if m_start := _SILENCE_START.search(line):
            open_start = float(m_start.group(1))
        if m_end := _SILENCE_END.search(line):
            end_val = float(m_end.group(1))
            if open_start is not None:
                clamped = _clamp_interval(open_start, end_val, duration)
                if clamped is not None:
                    silences.append({"start": round(clamped[0], 6), "end": round(clamped[1], 6)})
                open_start = None

    if open_start is not None and duration is not None:
        clamped = _clamp_interval(open_start, duration, duration)
        if clamped is not None:
            silences.append({"start": round(clamped[0], 6), "end": round(clamped[1], 6)})

    return silences


def speech_regions(silences: list[dict], duration: float) -> list[dict]:
    """Return the complement of `silences` within [0, duration] as [{start, end}]."""
    if duration <= 0:
        return []
    merged: list[tuple[float, float]] = []
    for iv in sorted(silences, key=lambda x: x["start"]):
        clamped = _clamp_interval(float(iv["start"]), float(iv["end"]), duration)
        if clamped is None:
            continue
        s, e = clamped
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))

    regions: list[dict] = []
    cursor = 0.0
    for s, e in merged:
        if s - cursor > 1e-6:
            regions.append({"start": round(cursor, 6), "end": round(s, 6)})
        cursor = max(cursor, e)
    if duration - cursor > 1e-6:
        regions.append({"start": round(cursor, 6), "end": round(duration, 6)})
    return regions


def detect(
    run,
    ffmpeg: str | Path,
    audio_path: str | Path,
    noise_db: float = -35,
    min_s: float = 0.3,
    duration: float | None = None,
) -> list[dict]:
    """Run ffmpeg silencedetect on audio_path and return [{start, end}]."""
    runner = run or default_run
    cmd = [
        str(ffmpeg),
        "-nostdin",
        "-hide_banner",
        "-i",
        str(audio_path),
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_s}",
        "-f",
        "null",
        "-",
    ]
    proc = runner(cmd)
    stderr = decode_output(proc.stderr)
    if proc.returncode != 0:
        raise RuntimeError(f"silencedetect failed (exit {proc.returncode}): {stderr.strip()[-300:]}")
    resolved_dur = duration if duration is not None else parse_duration(stderr)
    return parse_silencedetect(stderr, resolved_dur)
