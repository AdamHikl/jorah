"""Load a validated, ready spooled take manifest into typed Clip records."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath


class TakeError(ValueError):
    """Raised when a spooled take is not ready or fails contract validation."""


@dataclass(frozen=True)
class Clip:
    id: str
    rel: str
    media_path: Path
    sha256: str
    duration_s: float
    fps: str
    width: int
    height: int
    color: str
    wav_rel: str
    wav_path: Path
    wav_sha256: str
    offset_s: float
    proxy_path: Path | None
    sidecar_lines: list[dict] = field(default_factory=list)
    wav_duration_s: float | None = None
    # "mac": the paired Mac WAV. "camera": the clip's own audio track, so wav_* point at the clip
    # itself and offset_s is 0 (ingestd pair {"status": "camera", "sound": "camera"}).
    sound: str = "mac"
    vfr: bool = False
    orientation: str = "landscape"  # upright, after the clip's rotation is applied


# Output frame per layout (ADR 0013, 2026-11-29): "short" is a 9:16 vertical master, "wide" is 16:9.
LAYOUT_SIZE = {"wide": (3840, 2160), "short": (2160, 3840)}
DEFAULT_TIMELINE_FPS = "30/1"


@dataclass(frozen=True)
class Take:
    take_id: str
    spool_dir: Path
    clips: list[Clip]
    layout: str = "wide"

    @property
    def size(self) -> tuple[int, int]:
        return LAYOUT_SIZE[self.layout]

    @property
    def timeline_fps(self) -> str:
        """One constant rate for the whole video: the clips' rate if they all agree, else 30 fps."""
        rates = {c.fps for c in self.clips}
        return rates.pop() if len(rates) == 1 else DEFAULT_TIMELINE_FPS

    def clip_by_id(self, clip_id: str) -> Clip:
        for c in self.clips:
            if c.id == clip_id:
                return c
        raise TakeError(f"unknown clip id {clip_id!r}")


def fps_to_fraction(fps) -> str:
    """Map numeric fps from probe metadata to an exact ffmpeg fraction string."""
    if isinstance(fps, bool) or not isinstance(fps, (int, float)):
        raise TakeError(f"fps is {fps!r}, expected positive number")
    val = float(fps)
    if val <= 0:
        raise TakeError(f"fps must be positive, got {fps!r}")
    for target, frac in (
        (29.97, "30000/1001"),
        (23.976, "24000/1001"),
        (59.94, "60000/1001"),
    ):
        if abs(val - target) < 0.01:
            return frac
    rounded = round(val)
    if rounded <= 0:
        raise TakeError(f"fps rounds to non-positive value: {fps!r}")
    return f"{rounded}/1"


def _sidecar_lines_for(wav_rel: str, sidecars: dict) -> list[dict]:
    """Return sorted teleprompter script lines for wav_rel, if a sidecar names it."""
    if not isinstance(sidecars, dict):
        return []
    wav_name = PurePosixPath(wav_rel).name
    stem = PurePosixPath(wav_rel).stem
    for name, data in sorted(sidecars.items()):
        if not isinstance(data, dict):
            continue
        matched = (
            data.get("audio_file") in (wav_rel, wav_name)
            or PurePosixPath(name).name in (f"{stem}.json", f"{wav_name}.json")
        )
        if not matched:
            continue
        lines = data.get("lines")
        if not isinstance(lines, list):
            return []
        cleaned = [
            {"line": int(x["line"]), "t": float(x["t"])}
            for x in lines
            if isinstance(x, dict)
            and isinstance(x.get("line"), int)
            and not isinstance(x.get("line"), bool)
            and isinstance(x.get("t"), (int, float))
            and not isinstance(x.get("t"), bool)
        ]
        cleaned.sort(key=lambda x: x["t"])
        return cleaned
    return []


def load_take(spool_take_dir: str | Path) -> Take:
    """Load and validate a spooled take directory (schema jorah-media/take@1)."""
    spool_dir = Path(spool_take_dir)
    manifest_file = spool_dir / "take.json"
    if not manifest_file.is_file():
        raise TakeError(f"missing take.json in {spool_dir}")
    try:
        man = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise TakeError(f"unreadable take.json in {spool_dir}: {e}") from e
    if not isinstance(man, dict):
        raise TakeError("take.json is not a JSON object")
    if man.get("schema") != "jorah-media/take@1":
        raise TakeError(f"unsupported take schema {man.get('schema')!r}")

    status = man.get("status")
    questions = [str(q) for q in (man.get("questions") or [])]
    if status != "ready":
        detail = f"; questions: {'; '.join(questions)}" if questions else ""
        raise TakeError(f"take {man.get('take', spool_dir.name)!r} is {status!r}, not 'ready'{detail}")

    files = man.get("files") or {}
    pairs_by_clip = {}
    for p in man.get("pairs") or []:
        if isinstance(p, dict) and "clip" in p:
            pairs_by_clip[p["clip"]] = p

    proxies = man.get("proxies") or {}
    sidecars = man.get("sidecars") or {}
    media_root = spool_dir / "media"

    video_rels = sorted(
        rel for rel, info in files.items() if isinstance(info, dict) and info.get("kind") == "video"
    )
    if not video_rels:
        raise TakeError(f"take {man.get('take', spool_dir.name)!r} has no video clips")

    clips: list[Clip] = []
    for idx, rel in enumerate(video_rels, start=1):
        info = files[rel]
        pair = pairs_by_clip.get(rel)
        if not pair:
            raise TakeError(f"{rel}: no sound pair recorded")
        pstatus = pair.get("status")
        if pstatus == "ok":
            sound = pair.get("sound", "mac")
            if sound != "mac":
                raise TakeError(f"{rel}: pair status 'ok' with sound {sound!r}, expected 'mac'")
        elif pstatus == "camera":
            sound = pair.get("sound")
            if sound != "camera":
                raise TakeError(f"{rel}: pair status 'camera' with sound {sound!r}, expected 'camera'")
        else:
            reason = pair.get("reason") or f"pair status is {pstatus!r}"
            raise TakeError(f"{rel}: {reason}")

        probe = info.get("probe") or {}
        if sound == "camera":
            if pair.get("wav") is not None:
                raise TakeError(f"{rel}: camera sound pair names a wav {pair.get('wav')!r}")
            if not probe.get("audio"):
                raise TakeError(f"{rel}: uses its own sound but has no audio track")
            wav_rel, offset_s = rel, 0.0
        else:
            wav_rel = pair.get("wav")
            offset_s = pair.get("offset_s")
            if not wav_rel or wav_rel not in files:
                raise TakeError(f"{rel}: paired wav {wav_rel!r} missing from files")
            if not isinstance(offset_s, (int, float)) or isinstance(offset_s, bool):
                raise TakeError(f"{rel}: invalid offset_s {offset_s!r}")

        vid = probe.get("video") or {}
        dur = probe.get("duration_s")
        if not isinstance(dur, (int, float)) or dur <= 0:
            raise TakeError(f"{rel}: video duration is unknown")
        width, height = vid.get("width"), vid.get("height")
        if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
            raise TakeError(f"{rel}: video dimensions are unknown ({width!r}x{height!r})")
        fps = fps_to_fraction(vid.get("fps"))
        vfr = info.get("vfr", False)
        if not isinstance(vfr, bool):
            raise TakeError(f"{rel}: vfr is {vfr!r}, expected true or false")
        orientation = info.get("orientation")
        if orientation is None:
            orientation = "portrait" if height > width else "landscape"
        if orientation not in ("portrait", "landscape"):
            raise TakeError(f"{rel}: orientation is {orientation!r}")
        # Probe sizes can be the stored (unrotated) frame; ffmpeg decodes upright, so use upright sizes.
        if (orientation == "portrait") != (height > width) and width != height:
            width, height = height, width

        color = (info.get("color") or {}).get("value")
        if not isinstance(color, str) or not color:
            color = "unknown"

        wav_info = files[wav_rel]
        wav_sha = wav_info.get("sha256")
        clip_sha = info.get("sha256")
        if not isinstance(clip_sha, str) or not clip_sha:
            raise TakeError(f"{rel}: missing clip sha256")
        if not isinstance(wav_sha, str) or not wav_sha:
            raise TakeError(f"{wav_rel}: missing wav sha256")

        wav_dur = (wav_info.get("probe") or {}).get("duration_s")
        wav_dur_val = float(wav_dur) if isinstance(wav_dur, (int, float)) and wav_dur > 0 else None
        sidecar_lines = _sidecar_lines_for(wav_rel, sidecars) if sound == "mac" else []

        proxy_rec = proxies.get(rel) or {}
        proxy_path = (
            Path(proxy_rec["path"])
            if proxy_rec.get("status") == "done" and isinstance(proxy_rec.get("path"), str)
            else None
        )

        clips.append(
            Clip(
                id=f"c{idx:02d}",
                rel=rel,
                media_path=media_root / rel,
                sha256=clip_sha,
                duration_s=float(dur),
                fps=fps,
                width=width,
                height=height,
                color=color,
                wav_rel=wav_rel,
                wav_path=media_root / wav_rel,
                wav_sha256=wav_sha,
                offset_s=float(offset_s),
                proxy_path=proxy_path,
                sidecar_lines=sidecar_lines,
                wav_duration_s=wav_dur_val,
                sound=sound,
                vfr=vfr,
                orientation=orientation,
            )
        )

    take_id = man.get("take")
    if not isinstance(take_id, str) or not take_id:
        take_id = spool_dir.name
    layout = man.get("layout")
    if layout is None:
        layout = "short" if all(c.orientation == "portrait" for c in clips) else "wide"
    if layout not in LAYOUT_SIZE:
        raise TakeError(f"take layout is {layout!r}, expected 'short' or 'wide'")
    return Take(take_id=take_id, spool_dir=spool_dir, clips=clips, layout=layout)
