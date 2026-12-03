"""Shared test fakes: synthetic take.json + spool tree in a tempdir, fake runner, fake transcriber."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
if str(SERVICE) not in sys.path:
    sys.path.insert(0, str(SERVICE))

IDENTITY_LUT = "LUT_3D_SIZE 2\n" + "".join(
    f"{r} {g} {b}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1)
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_word(text: str, start: float, end: float, prob: float = 0.99) -> dict:
    return {"text": text, "start": float(start), "end": float(end), "prob": float(prob)}


def make_faststart_mp4(moov_first: bool = True) -> bytes:
    """Tiny synthetic MP4-like header with moov before or after mdat inside 64 KB."""
    ftyp = b"\x00\x00\x00\x14ftypisom\x00\x00\x02\x00isom"
    moov = b"\x00\x00\x00\x08moov"
    mdat = b"\x00\x00\x00\x08mdat"
    return ftyp + (moov + mdat if moov_first else mdat + moov) + (b"\x00" * 64)


class SpoolWorld:
    """Temporary media root with spool/<take>/ and project/<slug>/ trees."""

    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="roughcut-"))
        self.spool = self.root / "spool"
        self.projects = self.root / "projects"
        self.luts = self.root / "luts"
        for d in (self.spool, self.projects, self.luts):
            d.mkdir(parents=True, exist_ok=True)
        self.lut_path = self.luts / "apple-log-to-rec709.cube"
        self.lut_path.write_text(IDENTITY_LUT, encoding="utf-8")
        self.lut_sha256 = sha256_bytes(IDENTITY_LUT.encode("utf-8"))

    def cleanup(self) -> None:
        for dirpath, _, filenames in os.walk(self.root):
            os.chmod(dirpath, 0o755)
            for fn in filenames:
                p = os.path.join(dirpath, fn)
                if not os.path.islink(p):
                    os.chmod(p, 0o644)
        shutil.rmtree(self.root, ignore_errors=True)

    def write_take(
        self,
        take_id: str = "take-001",
        status: str = "ready",
        clips: list[dict] | None = None,
        questions: list[str] | None = None,
        sidecars: dict | None = None,
        layout: str | None = None,
    ) -> Path:
        take_dir = self.spool / take_id
        media = take_dir / "media"
        media.mkdir(parents=True, exist_ok=True)
        clips = clips or [
            {
                "rel": "C001.mov",
                "wav": "mic_01.wav",
                "duration_s": 30.0,
                "wav_duration_s": 40.0,
                "fps": 29.97,
                "width": 3840,
                "height": 2160,
                "color": "apple_log",
                "offset_s": 4.0,
                "pair_status": "ok",
            }
        ]
        files: dict[str, dict] = {}
        pairs: list[dict] = []
        proxies: dict[str, dict] = {}

        for c in clips:
            rel = c["rel"]
            vid_bytes = c.get("video_bytes", f"video-{rel}".encode("utf-8"))
            vpath = media / rel
            vpath.parent.mkdir(parents=True, exist_ok=True)
            vpath.write_bytes(vid_bytes)
            files[rel] = {
                "kind": "video",
                "size": len(vid_bytes),
                "sha256": sha256_bytes(vid_bytes),
                "probe": {
                    "duration_s": c.get("duration_s", 30.0),
                    "video": {
                        "codec": c.get("codec", "hevc"),
                        "width": c.get("width", 3840),
                        "height": c.get("height", 2160),
                        "fps": c.get("fps", 29.97),
                    },
                    "audio": [] if c.get("no_audio") else [{"codec": "aac", "sample_rate": 48000, "channels": 2}],
                },
                "color": {"value": c.get("color", "apple_log"), "basis": "tag"},
            }
            for key in ("vfr", "orientation"):
                if key in c:
                    files[rel][key] = c[key]
            wav_rel = c.get("wav")
            if wav_rel and wav_rel not in files:
                wav_bytes = c.get("wav_bytes", f"wav-{wav_rel}".encode("utf-8"))
                wpath = media / wav_rel
                wpath.parent.mkdir(parents=True, exist_ok=True)
                wpath.write_bytes(wav_bytes)
                files[wav_rel] = {
                    "kind": "audio",
                    "size": len(wav_bytes),
                    "sha256": sha256_bytes(wav_bytes),
                    "probe": {
                        "duration_s": c.get("wav_duration_s", 40.0),
                        "audio": [{"codec": "pcm_s24le", "sample_rate": 48000, "channels": 1}],
                    },
                }
            if c.get("include_pair", True) and c.get("sound") == "camera":
                pairs.append({"clip": rel, "status": "camera", "sound": "camera", "wav": None, "offset_s": 0.0})
            elif c.get("include_pair", True):
                pair = {
                    "clip": rel,
                    "wav": wav_rel,
                    "status": c.get("pair_status", "ok"),
                    "offset_s": c.get("offset_s", 4.0),
                    "drift_ms": 0.5,
                }
                if pair["status"] == "ok":
                    pair["sound"] = "mac"
                else:
                    pair["reason"] = c.get("pair_reason", "low sync confidence")
                pairs.append(pair)
            if c.get("proxy_done", True):
                proxies[rel] = {
                    "status": "done",
                    "path": str(self.root / "proxies" / take_id / f"{rel}.proxy.mp4"),
                    "encoder": "h264_nvenc",
                }

        manifest = {
            "schema": "jorah-media/take@1",
            "take": take_id,
            "status": status,
            "files": files,
            "pairs": pairs,
            "proxies": proxies,
            "sidecars": sidecars or {},
            "questions": questions or [],
            "notes": [],
        }
        if layout is not None:
            manifest["layout"] = layout
        (take_dir / "take.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        return take_dir


class FakeTranscriber:
    """Deterministic fake Transcriber returning scripted WAV-time words."""

    def __init__(self, words: list[dict], name: str = "fake-whisper:v1", language: str = "en") -> None:
        self.words = words
        self.name = name
        self.language = language
        self.calls: list[tuple[Path, str | None]] = []

    def transcribe(self, audio_path: Path, language: str | None = None) -> dict:
        self.calls.append((Path(audio_path), language))
        return {"language": language or self.language, "words": list(self.words)}


class FakeRunner:
    """Fake subprocess runner matching ffmpeg/ffprobe commands by flags."""

    def __init__(
        self,
        duration_s: float = 10.0,
        fps: str = "30000/1001",
        lufs: float = -14.0,
        tp: float = -1.5,
        fail_nvenc: bool = False,
        fail_on_seg_call: int | None = None,
        silence_stderr: str = "",
        black_stderr: str = "",
        freeze_stderr: str = "",
        width: int = 3840,
        height: int = 2160,
        normalization_type: str | None = "Linear",
    ) -> None:
        self.cmds: list[list[str]] = []
        self.normalization_type = normalization_type
        self.width, self.height = width, height
        self.duration_s = duration_s
        self.fps = fps
        self.lufs = lufs
        self.tp = tp
        self.fail_nvenc = fail_nvenc
        self.fail_on_seg_call = fail_on_seg_call
        self.silence_stderr = silence_stderr
        self.black_stderr = black_stderr
        self.freeze_stderr = freeze_stderr
        self._seg_calls = 0

    def __call__(self, cmd: list[str], **kw) -> subprocess.CompletedProcess:
        self.cmds.append(list(cmd))
        joined = " ".join(cmd)

        if "ffprobe" in Path(cmd[0]).name:
            payload = {
                "format": {"duration": str(self.duration_s)},
                "streams": [
                    {
                        "codec_type": "video",
                        "codec_name": "h264",
                        "profile": "High",
                        "pix_fmt": "yuv420p",
                        "width": self.width,
                        "height": self.height,
                        "avg_frame_rate": self.fps,
                        "color_primaries": "bt709",
                        "color_transfer": "bt709",
                        "color_space": "bt709",
                        "color_range": "tv",
                    },
                    {
                        "codec_type": "audio",
                        "codec_name": "aac",
                        "sample_rate": "48000",
                        "channels": 2,
                    },
                ],
            }
            return subprocess.CompletedProcess(cmd, 0, json.dumps(payload).encode("utf-8"), b"")

        if "silencedetect=" in joined:
            return subprocess.CompletedProcess(cmd, 0, b"", self.silence_stderr.encode("utf-8"))

        if "ebur128=peak=true" in joined:
            stderr = (
                "Summary:\n"
                "  Integrated loudness:\n"
                f"    I:         {self.lufs:.1f} LUFS\n"
                "  True peak:\n"
                f"    Peak:       {self.tp:.1f} dBFS\n"
            )
            return subprocess.CompletedProcess(cmd, 0, b"", stderr.encode("utf-8"))

        if "blackdetect=" in joined:
            return subprocess.CompletedProcess(cmd, 0, b"", self.black_stderr.encode("utf-8"))

        if "freezedetect=" in joined:
            return subprocess.CompletedProcess(cmd, 0, b"", self.freeze_stderr.encode("utf-8"))

        if "loudnorm=" in joined and "print_format=json" in joined:
            ln = {
                "input_i": "-18.20",
                "input_tp": "-3.10",
                "input_lra": "6.40",
                "input_thresh": "-28.50",
                "target_offset": "0.35",
            }
            if cmd[-1] != "-":
                # pass 2 with music prints its JSON too, and writes the output
                if self.normalization_type is not None:
                    ln["normalization_type"] = self.normalization_type
                out = Path(cmd[-1])
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(make_faststart_mp4(True))
            return subprocess.CompletedProcess(cmd, 0, b"", json.dumps(ln).encode("utf-8"))

        if "-c:v" in cmd and "h264_nvenc" in cmd and self.fail_nvenc:
            return subprocess.CompletedProcess(cmd, 1, b"", b"No NVENC capable devices found")

        if "-af" in cmd and "afade=" in cmd[cmd.index("-af") + 1]:
            self._seg_calls += 1
            if self.fail_on_seg_call is not None and self._seg_calls == self.fail_on_seg_call:
                raise RuntimeError("simulated kill during segment render")

        out = Path(cmd[-1])
        if cmd[-1] != "-":
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(make_faststart_mp4(True))
        return subprocess.CompletedProcess(cmd, 0, b"", b"")
