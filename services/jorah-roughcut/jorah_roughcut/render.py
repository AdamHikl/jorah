"""4K per-segment render, lossless concat, two-pass loudnorm, and output-timeline SRT."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from fractions import Fraction
from pathlib import Path

from . import composite, decode_output, default_run, sha256_file, write_json_atomic, write_text_atomic
from . import music as music_mod
from .take import Clip, Take

BAD_LUT_CHARS = set("':\\,[];")
PUNCT_BREAK = set(".,!?;:")
LOUDNORM_I = -14.0
LOUDNORM_TP = -1.5
LOUDNORM_LRA = 11.0
SRT_MAX_WORDS = 7
SRT_MAX_S = 2.5
SRT_PAUSE_S = 0.3

TAGS_709 = [
    "-colorspace",
    "bt709",
    "-color_primaries",
    "bt709",
    "-color_trc",
    "bt709",
    "-color_range",
    "tv",
]


class RenderError(RuntimeError):
    """Raised when rendering refuses an unsafe LUT, invalid geometry, or ffmpeg fails."""


def graphics_fingerprint(cfg: dict, run, edl: dict) -> str:
    """The graphics engine's fingerprint when the EDL has cards, else "none" (for the render hash)."""
    if not composite.needs_graphics(edl):
        return "none"
    try:
        return composite.fingerprint(cfg, run or default_run)
    except composite.CompositeError as e:
        raise RenderError(str(e)) from None


def validate_lut(cfg: dict) -> str:
    """Check that Apple Log LUT exists, has safe path chars, and matches lut_sha256 pin."""
    lut_path = cfg.get("lut_path")
    if not lut_path or not isinstance(lut_path, str):
        raise RenderError("Apple Log clip requires a configured lut_path")
    if any(ch in BAD_LUT_CHARS for ch in lut_path):
        raise RenderError(f"LUT path {lut_path!r} contains characters unsafe for ffmpeg filter syntax")
    p = Path(lut_path)
    if p.is_symlink() or not p.is_file():
        raise RenderError(f"LUT file missing at {lut_path}")
    pinned = cfg.get("lut_sha256")
    if not pinned:
        raise RenderError("LUT is unpinned (lut_sha256 is null); pin the LUT before rendering Apple Log")
    actual = sha256_file(p)
    if actual != pinned:
        raise RenderError(f"LUT sha256 mismatch ({actual} != {pinned})")
    return lut_path


# HLG or PQ (Rec.2020 HDR, Adam's format since 2026-11-29) to the BT.709 SDR master: linear light,
# BT.709 primaries, Hable, then BT.709 again. Needs ffmpeg's zscale (libzimg); without it the
# render fails rather than make a washed-out master tagged BT.709.
HDR_TRANSFER = {"hlg": "arib-std-b67", "pq": "smpte2084"}


def tonemap_filter(color: str) -> str:
    return (f"zscale=tin={HDR_TRANSFER[color]}:pin=bt2020:min=bt2020nc:rin=limited:t=linear:npl=100,"
            "format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=limited")


# Masters this renderer can make. Publishing is SDR BT.709 (ADR 0013, 2026-11-29); an HDR master for a
# video Adam picks is a later addition here (its own filter chain and tags), not built yet.
MASTERS = ("sdr709",)


def _video_filter(clip: Clip, lut_path: str | None, fps: str = "30/1", size: tuple[int, int] = (3840, 2160)) -> str:
    parts: list[str] = []
    if clip.vfr or clip.fps != fps:
        # Conform a variable or different rate to the constant timeline rate.
        parts.append(f"fps=fps={fps}")
    w, h = size
    if (clip.width, clip.height) != (w, h):
        if clip.width * h == clip.height * w:
            parts.append(f"scale={w}:{h}:flags=lanczos")
        else:
            # Other shapes fit inside the frame with black bars (a portrait clip in a wide video
            # is pillarboxed; a landscape clip in a Short is letterboxed).
            parts.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos")
            parts.append(f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black")
        parts.append("setsar=1")
    if clip.color == "apple_log":
        if not lut_path or not isinstance(lut_path, str):
            raise RenderError(f"{clip.id}: apple_log clip requires a LUT path")
        if any(ch in BAD_LUT_CHARS for ch in lut_path):
            raise RenderError(f"LUT path {lut_path!r} contains forbidden characters")
        parts.append(f"lut3d=file='{lut_path}'")
    elif clip.color in HDR_TRANSFER:
        parts.append(tonemap_filter(clip.color))
    parts.append("format=yuv420p")
    parts.append("setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv")
    return ",".join(parts)


def video_enc_args(encoder: str, fps: str) -> list[str]:
    """Video encoder settings shared by segments and the overlay composite."""
    gop = str(2 * round(float(Fraction(fps))))
    if encoder == "h264_nvenc":
        venc = [
            "-c:v", "h264_nvenc",
            "-preset", "p5",
            "-tune", "hq",
            "-rc", "vbr",
            "-cq", "19",
            "-b:v", "45M",
            "-maxrate", "68M",
            "-bufsize", "90M",
            "-profile:v", "high",
            "-pix_fmt", "yuv420p",
            "-r", str(fps),
            "-g", gop,
        ]
    elif encoder == "libx264":
        venc = [
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-profile:v", "high",
            "-pix_fmt", "yuv420p",
            "-r", str(fps),
            "-g", gop,
        ]
    else:
        raise RenderError(f"unsupported video encoder {encoder!r}")

    return venc


def segment_cmd(
    ffmpeg: str | Path,
    clip: Clip,
    seg: dict,
    fps: str,
    lut_path: str | None,
    out: str | Path,
    encoder: str = "h264_nvenc",
    size: tuple[int, int] = (3840, 2160),
) -> list[str]:
    """Build ffmpeg command to render one 4K BT.709 segment (Mac WAV or the clip's own sound, 30 ms fades)."""
    fps_val = float(Fraction(fps))
    in_s = float(seg["in_frame"]) / fps_val
    out_s = float(seg["out_frame"]) / fps_val
    dur_s = out_s - in_s
    if dur_s <= 0:
        raise RenderError(f"{seg.get('id', '?')}: segment duration must be positive")

    # offset_s is where the clip's first sample sits in the WAV (ingestd sync.py), so WAV time is
    # clip time + offset_s. When the segment starts before the WAV does, read from the WAV's start
    # and delay it by the gap, so sound stays in sync instead of shifting early.
    wav_t = in_s + clip.offset_s
    lead_s = max(0.0, -wav_t)
    wav_in_s = max(0.0, wav_t)
    vf = _video_filter(clip, lut_path, fps, size)
    fade_out_st = max(0.0, dur_s - 0.03)
    af = f"afade=t=in:st=0:d=0.03,afade=t=out:st={fade_out_st:.6f}:d=0.03"
    if lead_s > 0:
        af = f"adelay={lead_s * 1000:.3f}:all=1,apad,atrim=0:{dur_s:.6f}," + af
    venc = video_enc_args(encoder, fps)

    return [
        str(ffmpeg),
        "-nostdin",
        "-hide_banner",
        "-v", "error",
        "-y",
        "-ss", f"{in_s:.6f}",
        "-t", f"{dur_s:.6f}",
        "-i", str(clip.media_path),
        "-ss", f"{wav_in_s:.6f}",
        "-t", f"{max(0.001, dur_s - lead_s):.6f}",
        "-i", str(clip.wav_path),
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-vf", vf,
        "-af", af,
        *venc,
        *TAGS_709,
        "-ar", "48000",
        "-ac", "2",
        "-c:a", "aac",
        "-b:a", "320k",
        "-movflags", "+faststart",
        "-f", "mp4",
        str(out),
    ]


def segment_hash(cmd: list[str]) -> str:
    """Hash the segment render command (excluding output filename) into 12 hex chars."""
    payload = json.dumps(cmd[:-1], separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:12]


def concat_cmd(ffmpeg: str | Path, concat_list: str | Path, out: str | Path) -> list[str]:
    """Build lossless concat demuxer command."""
    return [
        str(ffmpeg),
        "-nostdin",
        "-hide_banner",
        "-v", "error",
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_list),
        "-c", "copy",
        "-movflags", "+faststart",
        "-f", "mp4",
        str(out),
    ]


def _loudnorm_target() -> str:
    return f"loudnorm=I={LOUDNORM_I:g}:TP={LOUDNORM_TP:g}:LRA={LOUDNORM_LRA:g}"


def loudnorm_pass1_cmd(
    ffmpeg: str | Path,
    input_path: str | Path,
    music: tuple[list[str], str, str] | None = None,
) -> list[str]:
    """Build first-pass loudnorm measurement command.

    With music=(inputs, graph, label) it measures the voice mixed with the music cues instead.
    """
    if music is not None:
        inputs, graph, label = music
        return [
            str(ffmpeg),
            "-nostdin",
            "-hide_banner",
            "-nostats",
            "-y",
            "-i", str(input_path),
            *inputs,
            "-filter_complex", f"{graph};{label}{_loudnorm_target()}:print_format=json[out]",
            "-map", "[out]",
            "-f", "null",
            "-",
        ]
    return [
        str(ffmpeg),
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-y",
        "-i", str(input_path),
        "-af", f"loudnorm=I={LOUDNORM_I:g}:TP={LOUDNORM_TP:g}:LRA={LOUDNORM_LRA:g}:print_format=json",
        "-vn",
        "-f", "null",
        "-",
    ]


def parse_loudnorm_json(stderr_text: str) -> dict[str, str]:
    """Parse ffmpeg loudnorm print_format=json block from stderr."""
    start = stderr_text.rfind("{")
    end = stderr_text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise RenderError("loudnorm pass 1 produced no JSON block")
    try:
        data = json.loads(stderr_text[start : end + 1])
    except ValueError as e:
        raise RenderError(f"invalid loudnorm JSON: {e}") from e
    needed = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    missing = [k for k in needed if k not in data]
    if missing:
        raise RenderError(f"loudnorm JSON missing keys: {', '.join(missing)}")
    return {k: str(data[k]) for k in needed}


def loudnorm_pass2_cmd(
    ffmpeg: str | Path,
    input_path: str | Path,
    out_path: str | Path,
    measured: dict[str, str],
    music: tuple[list[str], str, str] | None = None,
) -> list[str]:
    """Build second-pass linear loudnorm command copying video stream.

    With music=(inputs, graph, label) the music cues are mixed under the voice first, and
    loudnorm prints its JSON so the normalization type can be recorded.
    """
    af = (
        f"loudnorm=I={LOUDNORM_I:g}:TP={LOUDNORM_TP:g}:LRA={LOUDNORM_LRA:g}"
        f":measured_I={measured['input_i']}"
        f":measured_TP={measured['input_tp']}"
        f":measured_LRA={measured['input_lra']}"
        f":measured_thresh={measured['input_thresh']}"
        f":offset={measured['target_offset']}"
        f":linear=true"
    )
    if music is not None:
        inputs, graph, label = music
        return [
            str(ffmpeg),
            "-nostdin",
            "-hide_banner",
            "-nostats",
            "-y",
            "-i", str(input_path),
            *inputs,
            "-filter_complex", f"{graph};{label}{af}:print_format=json[out]",
            "-map", "0:v:0",
            "-map", "[out]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "320k",
            "-ar", "48000",
            "-ac", "2",
            "-movflags", "+faststart",
            "-f", "mp4",
            str(out_path),
        ]
    return [
        str(ffmpeg),
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-y",
        "-i", str(input_path),
        "-c:v", "copy",
        "-af", af,
        "-c:a", "aac",
        "-b:a", "320k",
        "-ar", "48000",
        "-ac", "2",
        "-movflags", "+faststart",
        "-f", "mp4",
        str(out_path),
    ]


def _srt_timestamp_ms(total_ms: int) -> str:
    total_ms = max(0, total_ms)
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def chunk_words_srt(words: list[dict]) -> list[list[dict]]:
    """Group words into SRT cues of at most 7 words, 2.5s duration, or ending at punctuation."""
    clean = [w for w in words if (w.get("text") or "").strip()]
    chunks: list[list[dict]] = []
    current: list[dict] = []
    for idx, w in enumerate(clean):
        current.append(w)
        text = w["text"].strip()
        nxt = clean[idx + 1] if idx + 1 < len(clean) else None
        if nxt is None:
            chunks.append(current)
            current = []
            continue
        gap = float(nxt["start"]) - float(w["end"])
        next_span = float(nxt["end"]) - float(current[0]["start"])
        if (
            (text and text[-1] in PUNCT_BREAK)
            or gap >= SRT_PAUSE_S
            or len(current) >= SRT_MAX_WORDS
            or next_span > SRT_MAX_S
        ):
            chunks.append(current)
            current = []
    return chunks


def build_srt(edl: dict, words_by_clip: dict[str, list[dict]]) -> str:
    """Build non-overlapping master.srt in output timeline from EDL segments and clip words."""
    fps_val = float(Fraction(edl["fps"]))
    raw_cues: list[tuple[int, int, str]] = []
    seg_offset = 0.0

    for seg in edl.get("segments") or []:
        cid = seg["source"]
        seg_start = float(seg["in_frame"]) / fps_val
        seg_end = float(seg["out_frame"]) / fps_val
        seg_dur = seg_end - seg_start
        words = words_by_clip.get(cid) or []
        seg_words = [
            w
            for w in words
            if (w.get("text") or "").strip()
            and float(w["end"]) > seg_start
            and float(w["start"]) < seg_end
        ]
        for chunk in chunk_words_srt(seg_words):
            local_start = max(seg_start, float(chunk[0]["start"]))
            local_end = min(seg_end, float(chunk[-1]["end"]))
            out_start = max(0.0, local_start - seg_start) + seg_offset
            out_end = max(out_start + 0.05, min(seg_dur, local_end - seg_start) + seg_offset)
            text = re.sub(r"\s+", " ", " ".join(w["text"].strip() for w in chunk)).strip()
            if not text:
                continue
            start_ms = int(round(out_start * 1000))
            end_ms = int(round(out_end * 1000))
            if raw_cues and start_ms < raw_cues[-1][1]:
                start_ms = raw_cues[-1][1]
            if end_ms <= start_ms:
                end_ms = start_ms + 50
            raw_cues.append((start_ms, end_ms, text))
        seg_offset += seg_dur

    max_ms = int(round(seg_offset * 1000))
    lines: list[str] = []
    for idx, (s_ms, e_ms, text) in enumerate(raw_cues, start=1):
        if max_ms > 0 and e_ms > max_ms:
            e_ms = max(s_ms + 1, max_ms)
        lines.append(str(idx))
        lines.append(f"{_srt_timestamp_ms(s_ms)} --> {_srt_timestamp_ms(e_ms)}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines)


def _concat_quote(path: Path) -> str:
    """Escape a path for a single-quoted line of the ffmpeg concat demuxer list."""
    return str(path).replace("'", "'\\''")


def _run_to_atomic(run, cmd: list[str], final_path: Path, tmp_path: Path) -> tuple[bool, str]:
    proc = run(cmd)
    if proc.returncode == 0 and tmp_path.exists() and tmp_path.stat().st_size > 0:
        os.replace(tmp_path, final_path)
        return True, ""
    err = decode_output(proc.stderr).strip()[-300:] or f"exit {proc.returncode}"
    tmp_path.unlink(missing_ok=True)
    return False, err


def parse_normalization_type(stderr_text: str) -> str | None:
    """loudnorm's normalization_type from pass 2's JSON, lower-cased; None when absent."""
    start = stderr_text.rfind("{")
    end = stderr_text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(stderr_text[start : end + 1])
    except ValueError:
        return None
    value = data.get("normalization_type") if isinstance(data, dict) else None
    return value.strip().lower() if isinstance(value, str) and value.strip() else None


def _num_or_none(text) -> float | None:
    try:
        v = float(text)
    except (TypeError, ValueError):
        return None
    return round(v, 2) if math.isfinite(v) else None


def _render_with_music(runner, ffmpeg, cfg, edl_music, video_path, final_path, tmp_final, measured, evidence) -> None:
    """Mix the music cues under the voice in pass 2 (measured again over the mix) and write the evidence."""
    music_dir = cfg.get("music_dir")
    if not music_dir:
        raise RenderError("the EDL has music but no music_dir is configured")
    try:
        lock = music_mod.load_lock(cfg.get("music_lock"))
        plan = music_mod.mix_plan(edl_music, _num_or_none(measured["input_i"]))
        inputs = music_mod.mix_inputs(edl_music, music_dir, lock)
        graph, label = music_mod.mix_filter(edl_music, plan)
    except music_mod.MusicError as e:
        raise RenderError(str(e)) from None
    mix = (inputs, graph, label)

    p1 = runner(loudnorm_pass1_cmd(ffmpeg, video_path, music=mix))
    p1_err = decode_output(p1.stderr)
    if p1.returncode != 0:
        raise RenderError(f"loudnorm pass 1 over the music mix failed: {p1_err.strip()[-300:]}")
    mixed = parse_loudnorm_json(p1_err)

    tmp_final.unlink(missing_ok=True)
    proc = runner(loudnorm_pass2_cmd(ffmpeg, video_path, tmp_final, mixed, music=mix))
    p2_err = decode_output(proc.stderr)
    if proc.returncode != 0 or not tmp_final.exists() or tmp_final.stat().st_size == 0:
        tmp_final.unlink(missing_ok=True)
        raise RenderError(f"loudnorm pass 2 failed: {p2_err.strip()[-300:] or f'exit {proc.returncode}'}")
    os.replace(tmp_final, final_path)

    write_json_atomic(evidence, {
        "schema": music_mod.SCHEMA_MIX,
        "voice_i": _num_or_none(measured["input_i"]),
        "cues": plan["cues"],
        "duck": plan["duck"],
        "mixed": {
            "input_i": _num_or_none(mixed["input_i"]),
            "input_lra": _num_or_none(mixed["input_lra"]),
            "input_tp": _num_or_none(mixed["input_tp"]),
        },
        "normalization_type": parse_normalization_type(p2_err),
    })


def render(
    project: str | Path,
    take: Take,
    edl: dict,
    run,
    cfg: dict,
    words_by_clip: dict[str, list[dict]] | None = None,
) -> dict:
    """Render all segments (resumable), concat, two-pass loudnorm, and write master.srt last."""
    runner = run or default_run
    proj = Path(project)
    render_dir = proj / "render"
    seg_dir = render_dir / "seg"
    seg_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = cfg.get("ffmpeg", "ffmpeg")
    preferred_enc = cfg.get("encoder", "h264_nvenc")
    fps = edl["fps"]
    size = (int(edl.get("width", 3840)), int(edl.get("height", 2160)))
    master = edl.get("master", "sdr709")
    if master not in MASTERS:
        raise RenderError(f"master {master!r} is not built yet; only {', '.join(MASTERS)}")

    needs_lut = any(take.clip_by_id(s["source"]).color == "apple_log" for s in edl["segments"])
    lut_path = validate_lut(cfg) if needs_lut else None

    seg_paths: list[Path] = []
    encoders_used: dict[str, str] = {}

    for seg in edl["segments"]:
        clip = take.clip_by_id(seg["source"])
        probe_cmd = segment_cmd(ffmpeg, clip, seg, fps, lut_path, Path("OUT"), encoder=preferred_enc, size=size)
        h12 = segment_hash(probe_cmd)
        seg_out = seg_dir / f"{seg['id']}.{h12}.mp4"
        if seg_out.is_file() and seg_out.stat().st_size > 0:
            seg_paths.append(seg_out)
            encoders_used[seg["id"]] = "cached"
            continue

        tmp_seg = seg_out.with_name(f".{seg_out.stem}.part.{os.getpid()}.mp4")
        tmp_seg.unlink(missing_ok=True)
        tried = [preferred_enc, "libx264"] if preferred_enc != "libx264" else ["libx264"]
        errors: list[str] = []
        ok = False
        for enc in tried:
            cmd = segment_cmd(ffmpeg, clip, seg, fps, lut_path, tmp_seg, encoder=enc, size=size)
            ok, err = _run_to_atomic(runner, cmd, seg_out, tmp_seg)
            if ok:
                encoders_used[seg["id"]] = enc
                break
            errors.append(f"{enc}: {err}")
        if not ok:
            raise RenderError(f"segment {seg['id']} failed: {'; '.join(errors)}")
        seg_paths.append(seg_out)

    concat_list = seg_dir / "_concat.txt"
    write_text_atomic(concat_list, "".join(f"file '{_concat_quote(p.resolve())}'\n" for p in seg_paths))

    base_path = render_dir / "base.mp4"
    tmp_base = base_path.with_name(f".base.part.{os.getpid()}.mp4")
    ok, err = _run_to_atomic(runner, concat_cmd(ffmpeg, concat_list, tmp_base), base_path, tmp_base)
    if not ok:
        raise RenderError(f"concat failed: {err}")

    p1_proc = runner(loudnorm_pass1_cmd(ffmpeg, base_path))
    p1_err = decode_output(p1_proc.stderr)
    if p1_proc.returncode != 0:
        raise RenderError(f"loudnorm pass 1 failed: {p1_err.strip()[-300:]}")
    measured = parse_loudnorm_json(p1_err)

    # Overlays: cards from jorah-graphics, stills and muted inserts, in one pass over base.mp4.
    # Pass 1 measured base.mp4, whose audio the composite copies unchanged.
    video_path = base_path
    comp_path = render_dir / "comp.mp4"
    if edl.get("overlays"):
        try:
            cards = {}
            if composite.needs_graphics(edl):
                fp = composite.fingerprint(cfg, runner)
                cards = composite.render_cards(edl, render_dir / "gfx", cfg, runner, fp, size)
        except composite.CompositeError as e:
            raise RenderError(str(e)) from None
        tmp_comp = comp_path.with_name(f".comp.part.{os.getpid()}.mp4")
        errors = []
        for enc in [preferred_enc, "libx264"] if preferred_enc != "libx264" else ["libx264"]:
            cmd = composite.composite_cmd(
                ffmpeg, base_path, edl, proj / "edit", cards, video_enc_args(enc, fps), TAGS_709, tmp_comp
            )
            ok, err = _run_to_atomic(runner, cmd, comp_path, tmp_comp)
            if ok:
                encoders_used["overlays"] = enc
                break
            errors.append(f"{enc}: {err}")
        else:
            raise RenderError(f"overlay composite failed: {'; '.join(errors)}")
        video_path = comp_path
    else:
        comp_path.unlink(missing_ok=True)

    final_path = render_dir / "final.mp4"
    tmp_final = final_path.with_name(f".final.part.{os.getpid()}.mp4")
    mix_evidence = proj / "evidence" / "music-mix.json"
    edl_music = edl.get("music") or []
    if edl_music:
        _render_with_music(runner, ffmpeg, cfg, edl_music, video_path, final_path, tmp_final, measured, mix_evidence)
    else:
        mix_evidence.unlink(missing_ok=True)
        ok, err = _run_to_atomic(
            runner,
            loudnorm_pass2_cmd(ffmpeg, video_path, tmp_final, measured),
            final_path,
            tmp_final,
        )
        if not ok:
            raise RenderError(f"loudnorm pass 2 failed: {err}")

    srt_path = render_dir / "master.srt"
    if words_by_clip is not None:
        write_text_atomic(srt_path, build_srt(edl, words_by_clip))

    result = {
        "final": final_path,
        "base": base_path,
        "srt": srt_path if words_by_clip is not None else None,
        "segments": seg_paths,
        "encoders": encoders_used,
        "overlays": len(edl.get("overlays") or []),
    }
    if edl_music:
        result["music"] = len(edl_music)
    return result
