"""Build OpenTimelineIO (.otio) timeline for Resolve 18.5+ and optional FCP7 XML fallback."""
from __future__ import annotations

import os
from fractions import Fraction
from pathlib import Path

from . import write_json_atomic
from .take import Take


def _rational(value: float, rate: float) -> dict:
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": rate, "value": float(value)}


def _time_range(start_value: float, duration_value: float, rate: float) -> dict:
    return {
        "OTIO_SCHEMA": "TimeRange.1",
        "start_time": _rational(start_value, rate),
        "duration": _rational(duration_value, rate),
    }


def _clip_item(
    name: str,
    target_url: str,
    start_value: float,
    duration_value: float,
    available_duration_value: float,
    rate: float,
) -> dict:
    return {
        "OTIO_SCHEMA": "Clip.2",
        "metadata": {},
        "name": name,
        "source_range": _time_range(start_value, duration_value, rate),
        "effects": [],
        "markers": [],
        "enabled": True,
        "media_references": {
            "DEFAULT_MEDIA": {
                "OTIO_SCHEMA": "ExternalReference.1",
                "metadata": {},
                "name": "",
                "available_image_bounds": None,
                "available_range": _time_range(0.0, available_duration_value, rate),
                "target_url": target_url,
            }
        },
        "active_media_reference_key": "DEFAULT_MEDIA",
    }


def timeline(edl: dict, take: Take, project: str | Path) -> dict:
    """Build an OTIO Timeline.1 dict from the compiled EDL and Take."""
    proj = Path(project)
    fps_float = float(Fraction(edl["fps"]))
    video_children: list[dict] = []
    audio_children: list[dict] = []

    for seg in edl.get("segments") or []:
        clip = take.clip_by_id(seg["source"])
        in_f = float(seg["in_frame"])
        dur_f = float(seg["out_frame"] - seg["in_frame"])

        vid_avail = clip.duration_s * fps_float
        video_children.append(
            _clip_item(
                name=seg["id"],
                target_url=clip.media_path.resolve().as_uri(),
                start_value=in_f,
                duration_value=dur_f,
                available_duration_value=vid_avail,
                rate=fps_float,
            )
        )

        wav_start_f = in_f + (clip.offset_s * fps_float)
        wav_dur_s = clip.wav_duration_s if clip.wav_duration_s is not None else (clip.duration_s + max(0.0, clip.offset_s))
        wav_avail = wav_dur_s * fps_float
        audio_children.append(
            _clip_item(
                name=seg["id"],
                target_url=clip.wav_path.resolve().as_uri(),
                start_value=wav_start_f,
                duration_value=dur_f,
                available_duration_value=wav_avail,
                rate=fps_float,
            )
        )

    tracks = [
        {
            "OTIO_SCHEMA": "Track.1",
            "metadata": {},
            "name": "Video",
            "source_range": None,
            "effects": [],
            "markers": [],
            "enabled": True,
            "children": video_children,
            "kind": "Video",
        },
        {
            "OTIO_SCHEMA": "Track.1",
            "metadata": {},
            "name": "Audio",
            "source_range": None,
            "effects": [],
            "markers": [],
            "enabled": True,
            "children": audio_children,
            "kind": "Audio",
        },
    ]
    if edl.get("music"):
        tracks.append(_music_track(edl["music"], fps_float))

    return {
        "OTIO_SCHEMA": "Timeline.1",
        "metadata": {},
        "name": proj.name,
        "global_start_time": None,
        "tracks": {
            "OTIO_SCHEMA": "Stack.1",
            "metadata": {},
            "name": "tracks",
            "source_range": None,
            "effects": [],
            "markers": [],
            "enabled": True,
            "children": tracks,
        },
    }


def _gap(duration_value: float, rate: float) -> dict:
    return {
        "OTIO_SCHEMA": "Gap.1",
        "metadata": {},
        "name": "",
        "source_range": _time_range(0.0, duration_value, rate),
        "effects": [],
        "markers": [],
        "enabled": True,
    }


def _music_track(cues: list[dict], rate: float) -> dict:
    """A second audio track, Music: one clip per cue at its start, a gap before each."""
    children: list[dict] = []
    cursor = 0.0
    for cue in sorted(cues, key=lambda c: float(c["start_s"])):
        start = float(cue["start_s"]) * rate
        length = (float(cue["end_s"]) - float(cue["start_s"])) * rate
        track_in = float(cue["track_in_s"]) * rate
        if start > cursor:
            children.append(_gap(start - cursor, rate))
        children.append(
            _clip_item(
                name=str(cue["id"]),
                target_url=str(cue["file"]),
                start_value=track_in,
                duration_value=length,
                available_duration_value=track_in + length,
                rate=rate,
            )
        )
        cursor = max(cursor, start) + length
    return {
        "OTIO_SCHEMA": "Track.1",
        "metadata": {},
        "name": "Music",
        "source_range": None,
        "effects": [],
        "markers": [],
        "enabled": True,
        "children": children,
        "kind": "Audio",
    }


def fcp7(otio_path: str | Path, out: str | Path, log=None) -> Path | None:
    """Convert .otio to FCP7 XML if opentimelineio is installed, else return None with a note."""
    try:
        import opentimelineio as otio  # type: ignore
    except ImportError:
        if log:
            log("opentimelineio is not installed; skipping FCP7 XML (Resolve 18.5+ imports .otio directly)")
        return None
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(f".{out_path.name}.tmp.{os.getpid()}")
    try:
        tl = otio.adapters.read_from_file(str(otio_path))
        otio.adapters.write_to_file(tl, str(tmp), adapter_name="fcp_xml")
        os.replace(tmp, out_path)
    finally:
        tmp.unlink(missing_ok=True)
    return out_path


def export(edl: dict, take: Take, project: str | Path, slug: str | None = None, log=None) -> tuple[Path, Path | None]:
    """Write render/<slug>.otio and optional FCP7 XML fallback."""
    proj = Path(project)
    name = slug or proj.name
    otio_path = proj / "render" / f"{name}.otio"
    write_json_atomic(otio_path, timeline(edl, take, proj))
    xml_path = fcp7(otio_path, proj / "render" / f"{name}.xml", log=log)
    return otio_path, xml_path
