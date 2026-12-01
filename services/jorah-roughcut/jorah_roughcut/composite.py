"""Lay the EDL's overlays over render/base.mp4 in one 4K BT.709 pass.

Cards (title, lower third, number, before/after, diagram, code) are rendered by
the jorah-graphics CLI into render/gfx/, cached by a hash of their spec and the
engine's fingerprint: full-frame cards as BT.709 yuv420p h264 on the studio
background, "over" cards as ProRes 4444 with alpha. Stills and inserts come
straight from edit/assets/. RGB stills are converted with an explicit BT.709
matrix; inserts are read as BT.709 SDR. Only the base audio (the Mac WAV) is
mapped: an insert's own sound never reaches the master.
"""
from __future__ import annotations

import hashlib
import json
import os
from fractions import Fraction
from pathlib import Path

from . import decode_output, write_text_atomic
from .overlays import MEDIA_TYPES, PIL_TYPES

PIP_SCALE = 0.36
PIP_BORDER = 6  # at 4K, scaled with the width
GFX_ENCODERS = {"h264_nvenc": "h264_nvenc", "libx264": "libx264"}
GRAY = "0x808080"  # no chroma, so it is the same grey under any matrix


class CompositeError(RuntimeError):
    pass


def needs_graphics(edl: dict) -> bool:
    return any(o["type"] in PIL_TYPES for o in edl.get("overlays") or [])


def graphics_bin(cfg: dict) -> str:
    return str(cfg.get("graphics") or "jorah-graphics")


def fingerprint(cfg: dict, run) -> str:
    """The graphics engine's source fingerprint, so an engine change re-renders cards."""
    proc = run([graphics_bin(cfg), "fingerprint"])
    out = decode_output(proc.stdout).strip()
    if proc.returncode != 0 or not out:
        err = decode_output(proc.stderr).strip()[-300:] or f"exit {proc.returncode}"
        raise CompositeError(f"jorah-graphics fingerprint failed: {err}")
    return out.splitlines()[-1].strip()


def card_spec(ov: dict, fps: str, size: tuple[int, int]) -> dict:
    """The jorah-graphics spec for one card, timed from 0 to the overlay's length."""
    rate = Fraction(fps)
    dur = (ov["end_frame"] - ov["start_frame"]) / rate
    return {
        "version": 1,
        "width": size[0],
        "height": size[1],
        "fps": int(round(float(rate))),
        "duration": round(float(dur), 6),
        "background": "studio" if ov["mode"] == "full" else "transparent",
        "fit_build": True,  # a card lasts one phrase or line: finish its build-in early, hold, fade out
        "overlays": [{"type": ov["type"], "start": 0, "end": round(float(dur), 6), **ov["params"]}],
    }


def _h12(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:12]


def render_cards(edl: dict, gfx_dir: Path, cfg: dict, run, fp: str, size: tuple[int, int]) -> dict[str, Path]:
    """Render every card the EDL needs (cached). Returns {overlay id: clip path}."""
    gfx_dir.mkdir(parents=True, exist_ok=True)
    preferred = GFX_ENCODERS.get(cfg.get("encoder", "h264_nvenc"), "libx264")
    out: dict[str, Path] = {}
    for ov in edl.get("overlays") or []:
        if ov["type"] not in PIL_TYPES:
            continue
        spec = card_spec(ov, edl["fps"], size)
        alpha = ov["mode"] != "full"
        key = _h12([spec, fp, alpha])
        clip = gfx_dir / f"{ov['id']}.{key}.{'mov' if alpha else 'mp4'}"
        if clip.is_file() and clip.stat().st_size > 0:
            out[ov["id"]] = clip
            continue
        spec_path = gfx_dir / f"{ov['id']}.{key}.json"
        write_text_atomic(spec_path, json.dumps(spec, indent=1, ensure_ascii=False) + "\n")
        tmp = clip.with_name(f".{clip.stem}.part.{os.getpid()}{clip.suffix}")
        errors = []
        for enc in [preferred] + (["libx264"] if preferred != "libx264" and not alpha else []):
            tmp.unlink(missing_ok=True)
            cmd = [graphics_bin(cfg), "render", str(spec_path), "-o", str(tmp), "--encoder", enc, "--cq", "16"]
            if alpha:
                cmd.append("--alpha")
            proc = run(cmd)
            if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
                os.replace(tmp, clip)
                break
            errors.append(f"{enc}: {decode_output(proc.stderr).strip()[-300:] or f'exit {proc.returncode}'}")
            tmp.unlink(missing_ok=True)
        else:
            raise CompositeError(f"card {ov['id']} failed: {'; '.join(errors)}")
        out[ov["id"]] = clip
    return out


def _even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def _place(ov: dict, size: tuple[int, int]) -> tuple[str, str]:
    m = _even(size[0] * 240 / 3840)
    corner = ov["params"].get("corner", "bottom_right")
    x = str(m) if corner.endswith("left") else f"main_w-overlay_w-{m}"
    y = str(m) if corner.startswith("top") else f"main_h-overlay_h-{m}"
    return x, y


def _media_chain(ov: dict, k: int, fps: str, size: tuple[int, int], dur: float) -> str:
    w, h = size
    is_insert = ov["type"] == "insert"
    matrix = "in_color_matrix=bt709:" if is_insert else ""
    parts = [f"fps={fps}"] if is_insert else []
    if ov["mode"] == "full":
        parts += [
            f"scale={w}:{h}:force_original_aspect_ratio=decrease:{matrix}out_color_matrix=bt709:out_range=tv",
            "format=yuv420p",
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black",
        ]
    else:
        pw = _even(w * float(ov["params"].get("scale", PIP_SCALE)))
        b = _even(w * PIP_BORDER / 3840)
        parts += [
            f"scale={pw}:-2:{matrix}out_color_matrix=bt709:out_range=tv",
            "format=yuv420p",
            f"pad=iw+{2 * b}:ih+{2 * b}:{b}:{b}:color={GRAY}",
        ]
    parts.append("setsar=1")
    if is_insert:
        parts += [f"tpad=stop_mode=clone:stop_duration={dur:.6f}", f"trim=duration={dur:.6f}"]
    return f"[{k}:v]" + ",".join(parts)


def composite_cmd(
    ffmpeg: str,
    base: Path,
    edl: dict,
    edit_dir: Path,
    cards: dict[str, Path],
    venc: list[str],
    tags: list[str],
    out: Path,
) -> list[str]:
    """One ffmpeg pass: base video with every overlay at its window, base audio copied."""
    fps = edl["fps"]
    rate = Fraction(fps)
    size = (int(edl.get("width", 3840)), int(edl.get("height", 2160)))
    inputs: list[str] = ["-i", str(base)]
    graph: list[str] = []
    last = "0:v"
    for i, ov in enumerate(sorted(edl["overlays"], key=lambda o: o["start_frame"]), start=1):
        start = ov["start_frame"] / rate
        dur = float((ov["end_frame"] - ov["start_frame"]) / rate)
        shift = f"setpts=PTS-STARTPTS+{float(start):.6f}/TB"
        if ov["type"] in PIL_TYPES:
            inputs += ["-i", str(cards[ov["id"]])]
            fmt = "format=yuva420p," if ov["mode"] != "full" else ""
            graph.append(f"[{i}:v]{fmt}{shift}[o{i}]")
            x, y = "0", "0"
        elif ov["type"] in MEDIA_TYPES:
            src = str(edit_dir / ov["params"]["src"])
            if ov["type"] == "still":
                inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.6f}", "-i", src]
            else:
                inputs += ["-ss", f"{float(ov['params'].get('in_s', 0.0)):.6f}", "-t", f"{dur:.6f}", "-i", src]
            graph.append(_media_chain(ov, i, fps, size, dur) + f",{shift}[o{i}]")
            x, y = ("0", "0") if ov["mode"] == "full" else _place(ov, size)
        else:
            raise CompositeError(f"overlay {ov['id']}: unknown type {ov['type']}")
        s, e = float(start), float(ov["end_frame"] / rate)
        graph.append(
            f"[{last}][o{i}]overlay=x={x}:y={y}:eof_action=pass:repeatlast=0"
            f":enable='between(t,{s:.6f},{e:.6f})'[v{i}]"
        )
        last = f"v{i}"
    graph.append(f"[{last}]format=yuv420p[vout]")
    return [
        str(ffmpeg),
        "-nostdin",
        "-hide_banner",
        "-v", "error",
        "-y",
        *inputs,
        "-filter_complex", ";".join(graph),
        "-map", "[vout]",
        "-map", "0:a:0",
        "-c:a", "copy",
        *venc,
        *tags,
        "-movflags", "+faststart",
        "-f", "mp4",
        str(out),
    ]
