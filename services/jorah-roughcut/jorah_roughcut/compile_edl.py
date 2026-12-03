"""Compile phrase-ID selection and hand overrides into a frame-accurate EDL."""
from __future__ import annotations

import math
from fractions import Fraction
from pathlib import Path

from . import overlays as overlays_mod
from . import write_json_atomic
from .take import Take

PAD_MIN_MS = 30
PAD_MAX_MS = 200
DEFAULT_PAD_MS = (80, 120)
WORD_EDGE_EPS = 1e-6


class EdlError(ValueError):
    """Raised when selection, overrides, or source checksums fail validation."""


def _clamp_pad(val: int | float) -> int:
    return max(PAD_MIN_MS, min(PAD_MAX_MS, int(round(val))))


def _validate_pad_entry(pid: str, raw) -> tuple[int, int]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise EdlError(f"pad_ms override for {pid!r} must be [in_ms, out_ms]")
    a, b = raw
    if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        raise EdlError(f"pad_ms override for {pid!r} must contain numbers")
    return _clamp_pad(a), _clamp_pad(b)


def _check_transcript_checksums(take: Take, transcript_meta: dict | None) -> None:
    if not transcript_meta:
        return
    for clip in take.clips:
        meta = transcript_meta.get(clip.id)
        if not meta:
            continue
        if meta.get("clip_sha256") != clip.sha256:
            raise EdlError(
                f"{clip.id}: source clip checksum changed since transcription "
                f"(transcript {meta.get('clip_sha256')!r} != take {clip.sha256!r})"
            )
        if meta.get("wav_sha256") != clip.wav_sha256:
            raise EdlError(
                f"{clip.id}: source wav checksum changed since transcription "
                f"(transcript {meta.get('wav_sha256')!r} != take {clip.wav_sha256!r})"
            )


def _check_not_inside_word(words: list[dict], edge_s: float, clip_id: str, label: str) -> None:
    for w in words:
        ws = float(w["start"])
        we = float(w["end"])
        if ws + WORD_EDGE_EPS < edge_s < we - WORD_EDGE_EPS:
            raise EdlError(
                f"{clip_id}: cut inside a word ({w.get('text', '')!r} {ws:.3f}-{we:.3f}s, {label}={edge_s:.3f}s)"
            )


def compile_edl(
    phrases: list[dict],
    words_by_clip: dict[str, list[dict]],
    take: Take,
    selection: dict,
    overrides: dict | None = None,
    transcript_meta: dict | None = None,
    overlays_doc: dict | None = None,
    script_text: str | None = None,
    assets: dict[str, str] | None = None,
) -> dict:
    """Compile model phrase selection + optional overrides into edl.json data.

    overlays_doc is edit/overlays.json (see overlays.py); None or empty gives a plain cut.
    """
    if not isinstance(selection, dict) or selection.get("schema") != "jorah-video/selection@1":
        raise EdlError(f"invalid selection schema {selection.get('schema') if isinstance(selection, dict) else None!r}")

    target_seconds = selection.get("target_seconds")
    if isinstance(target_seconds, bool) or not isinstance(target_seconds, (int, float)) or target_seconds <= 0:
        raise EdlError(f"invalid target_seconds {target_seconds!r}")
    hard_length = bool(selection.get("hard_length", False))

    _check_transcript_checksums(take, transcript_meta)

    phrase_by_id: dict[str, dict] = {}
    phrase_order: dict[str, int] = {}
    clip_phrase_pos: dict[str, int] = {}
    per_clip_counts: dict[str, int] = {}
    for idx, p in enumerate(phrases):
        pid = p["id"]
        phrase_by_id[pid] = p
        phrase_order[pid] = idx
        cid = p["clip"]
        pos = per_clip_counts.get(cid, 0)
        clip_phrase_pos[pid] = pos
        per_clip_counts[cid] = pos + 1

    raw_segments = selection.get("segments")
    if not isinstance(raw_segments, list) or not raw_segments:
        raise EdlError("selection must contain at least one segment")

    seen_in_selection: set[str] = set()
    validated_segments: list[dict] = []
    for seg in raw_segments:
        pids = seg.get("phrase_ids") if isinstance(seg, dict) else None
        if not isinstance(pids, list) or not pids:
            raise EdlError("each segment must have a non-empty phrase_ids list")
        first_clip = None
        prev_pos = None
        for pid in pids:
            if pid not in phrase_by_id:
                raise EdlError(f"unknown phrase ID {pid!r} in selection")
            if pid in seen_in_selection:
                raise EdlError(f"phrase ID {pid!r} listed twice in selection")
            seen_in_selection.add(pid)
            p = phrase_by_id[pid]
            if first_clip is None:
                first_clip = p["clip"]
                prev_pos = clip_phrase_pos[pid]
            else:
                if p["clip"] != first_clip or clip_phrase_pos[pid] != prev_pos + 1:
                    raise EdlError(f"phrases {pids} are not consecutive in the same clip")
                prev_pos = clip_phrase_pos[pid]
        validated_segments.append(
            {
                "phrase_ids": list(pids),
                "reason": str(seg.get("reason") or ""),
                "beat": str(seg.get("beat") or ""),
                "override": False,
            }
        )

    chapters_in = selection.get("chapters") or []
    for ch in chapters_in:
        at_p = ch.get("at_phrase") if isinstance(ch, dict) else None
        if not at_p or at_p not in phrase_by_id:
            raise EdlError(f"unknown phrase ID {at_p!r} in chapters")
        if at_p not in seen_in_selection:
            raise EdlError(f"chapter phrase {at_p!r} is not in selection")

    # Validate overrides.
    cut_phrases: list[str] = []
    keep_phrases: list[str] = []
    pad_overrides: dict[str, tuple[int, int]] = {}
    if overrides is not None:
        if not isinstance(overrides, dict):
            raise EdlError("overrides must be a JSON object")
        if "schema" in overrides and overrides["schema"] != "jorah-video/overrides@1":
            raise EdlError(f"invalid overrides schema {overrides.get('schema')!r}")
        for pid in overrides.get("cut_phrases") or []:
            if pid not in phrase_by_id:
                raise EdlError(f"unknown phrase ID {pid!r} in overrides cut_phrases")
            cut_phrases.append(pid)
        for pid in overrides.get("keep_phrases") or []:
            if pid not in phrase_by_id:
                raise EdlError(f"unknown phrase ID {pid!r} in overrides keep_phrases")
            keep_phrases.append(pid)
        overlap_ov = sorted(set(cut_phrases) & set(keep_phrases))
        if overlap_ov:
            raise EdlError(f"phrase(s) {overlap_ov} appear in both cut_phrases and keep_phrases")
        for pid, raw_pad in (overrides.get("pad_ms") or {}).items():
            if pid not in phrase_by_id:
                raise EdlError(f"unknown phrase ID {pid!r} in overrides pad_ms")
            pad_overrides[pid] = _validate_pad_entry(pid, raw_pad)

    cut_set = set(cut_phrases)

    # Apply cut_phrases: split segments around cut phrases.
    working_segments: list[dict] = []
    for seg in validated_segments:
        run: list[str] = []
        had_cut = any(pid in cut_set for pid in seg["phrase_ids"])
        for pid in seg["phrase_ids"]:
            if pid in cut_set:
                if run:
                    working_segments.append(
                        {
                            "phrase_ids": run,
                            "reason": seg["reason"],
                            "beat": seg["beat"],
                            "override": had_cut,
                        }
                    )
                    run = []
            else:
                run.append(pid)
        if run:
            working_segments.append(
                {
                    "phrase_ids": run,
                    "reason": seg["reason"],
                    "beat": seg["beat"],
                    "override": had_cut,
                }
            )

    # Apply keep_phrases: already selected stays; unselected becomes its own segment in source order.
    currently_selected = {pid for seg in working_segments for pid in seg["phrase_ids"]}
    for pid in sorted(dict.fromkeys(keep_phrases), key=lambda x: phrase_order[x]):
        if pid in currently_selected:
            continue
        target_ord = phrase_order[pid]
        insert_idx = 0
        for idx, seg in enumerate(working_segments):
            if phrase_order[seg["phrase_ids"][-1]] < target_ord:
                insert_idx = idx + 1
        working_segments.insert(
            insert_idx,
            {
                "phrase_ids": [pid],
                "reason": "kept by override",
                "beat": "override",
                "override": True,
            },
        )
        currently_selected.add(pid)

    if not working_segments:
        raise EdlError("no segments remain after applying overrides")

    # Resolve frame edges, word integrity, overlaps, and chapter timings.
    # One constant timeline rate for every clip (VFR or mixed rates are conformed at render).
    edl_fps = take.timeline_fps
    fps_val = float(Fraction(edl_fps))
    compiled_segments: list[dict] = []
    seg_frames_by_clip: dict[str, list[tuple[int, int, str]]] = {}
    phrase_to_out_start: dict[str, float] = {}
    output_cursor = 0.0

    for idx, seg in enumerate(working_segments, start=1):
        seg_id = f"s{idx:03d}"
        pids = seg["phrase_ids"]
        first_p = phrase_by_id[pids[0]]
        last_p = phrase_by_id[pids[-1]]
        clip_id = first_p["clip"]
        clip = take.clip_by_id(clip_id)
        words = words_by_clip.get(clip_id)
        if words is None:
            raise EdlError(f"missing word transcript for {clip_id}")

        first_idx = int(first_p["word_range"][0])
        last_idx = int(last_p["word_range"][1])
        first_word = words[first_idx]
        last_word = words[last_idx]

        pad_in_ms = DEFAULT_PAD_MS[0]
        pad_out_ms = DEFAULT_PAD_MS[1]
        has_pad_override = False
        if pids[0] in pad_overrides:
            pad_in_ms = pad_overrides[pids[0]][0]
            has_pad_override = True
        if pids[-1] in pad_overrides:
            pad_out_ms = pad_overrides[pids[-1]][1]
            has_pad_override = True

        raw_in = float(first_word["start"]) - (pad_in_ms / 1000.0)
        if first_idx > 0:
            prev_end = float(words[first_idx - 1]["end"])
            gap_mid = (prev_end + float(first_word["start"])) / 2.0
            raw_in = max(raw_in, gap_mid)
        raw_in = max(0.0, min(clip.duration_s, raw_in))

        raw_out = float(last_word["end"]) + (pad_out_ms / 1000.0)
        if last_idx + 1 < len(words):
            next_start = float(words[last_idx + 1]["start"])
            gap_mid = (float(last_word["end"]) + next_start) / 2.0
            raw_out = min(raw_out, gap_mid)
        raw_out = max(0.0, min(clip.duration_s, raw_out))

        in_frame = math.floor(round(raw_in * fps_val, 9))
        out_frame = math.ceil(round(raw_out * fps_val, 9))
        if out_frame <= in_frame:
            raise EdlError(f"{seg_id} ({clip_id}): non-positive frame range {in_frame}..{out_frame}")

        t_in = in_frame / fps_val
        t_out = out_frame / fps_val
        _check_not_inside_word(words, t_in, clip_id, "in")
        _check_not_inside_word(words, t_out, clip_id, "out")

        for prev_in, prev_out, prev_id in seg_frames_by_clip.get(clip_id, []):
            if in_frame < prev_out and prev_in < out_frame:
                raise EdlError(
                    f"overlapping segments in {clip_id}: {prev_id} ({prev_in}-{prev_out}) "
                    f"and {seg_id} ({in_frame}-{out_frame})"
                )
        seg_frames_by_clip.setdefault(clip_id, []).append((in_frame, out_frame, seg_id))

        for pid in pids:
            phrase_to_out_start[pid] = output_cursor

        seg_dur = (out_frame - in_frame) / fps_val
        output_cursor += seg_dur

        compiled_segments.append(
            {
                "id": seg_id,
                "source": clip_id,
                "clip_rel": clip.rel,
                "clip_sha256": clip.sha256,
                "phrase_ids": list(pids),
                "in_frame": in_frame,
                "out_frame": out_frame,
                "pad_ms": [pad_in_ms, pad_out_ms],
                "reason": seg["reason"],
                "beat": seg["beat"],
                "override": bool(seg["override"] or has_pad_override),
            }
        )

    computed_seconds = round(output_cursor, 4)
    if hard_length:
        if abs(computed_seconds - float(target_seconds)) > 1.0:
            raise EdlError(
                f"computed duration {computed_seconds:.2f}s outside hard target {float(target_seconds):.2f}s (±1.0s)"
            )
    else:
        tol = 0.10 * float(target_seconds)
        if abs(computed_seconds - float(target_seconds)) > tol:
            raise EdlError(
                f"computed duration {computed_seconds:.2f}s outside target {float(target_seconds):.2f}s (±10%)"
            )

    chapters_out: list[dict] = []
    for ch in chapters_in:
        at_p = ch["at_phrase"]
        if at_p in phrase_to_out_start:
            chapters_out.append({"title": str(ch.get("title") or ""), "at": round(phrase_to_out_start[at_p], 4)})

    try:
        kept = overlays_mod.kept_words(compiled_segments, phrase_by_id, words_by_clip, Fraction(edl_fps))
        overlays_out = overlays_mod.compile_overlays(
            overlays_doc, kept, edl_fps, computed_seconds, script_text=script_text, assets=assets
        )
    except overlays_mod.OverlayError as e:
        raise EdlError(str(e)) from None

    return {
        "schema": 1,
        "fps": edl_fps,
        "layout": take.layout,
        "width": take.size[0],
        "height": take.size[1],
        "master": "sdr709",
        "target_seconds": target_seconds,
        "hard_length": hard_length,
        "computed_seconds": computed_seconds,
        "segments": compiled_segments,
        "chapters": chapters_out,
        "captions": {"mode": "sidecar", "burn": False},
        "music": [],
        "overlays": overlays_out,
        "overrides_applied": {
            "cut_phrases": cut_phrases,
            "keep_phrases": keep_phrases,
            "pad_ms": {k: list(v) for k, v in pad_overrides.items()},
        },
    }


def phrase_starts(edl: dict) -> dict[str, float]:
    """Kept phrase id -> its segment's start in output time, as chapters compute it (for music cues)."""
    fps_val = float(Fraction(edl["fps"]))
    out: dict[str, float] = {}
    cursor = 0.0
    for seg in edl.get("segments") or []:
        for pid in seg.get("phrase_ids") or []:
            out[pid] = round(cursor, 4)
        cursor += (seg["out_frame"] - seg["in_frame"]) / fps_val
    return out


def write_edl(edit_dir: str | Path, edl: dict) -> Path:
    """Atomically write edit/edl.json."""
    out = Path(edit_dir) / "edl.json"
    write_json_atomic(out, edl)
    return out
