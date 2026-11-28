"""Frames and OCR, each behind a small interface so the tests need neither ffmpeg nor an OCR engine.

- `FfmpegFrames` takes a frame every `interval_s` (0.5 s) and one at each scene change, a chunk
  of the video at a time, so a 4K render never fills the disk with PNGs.
- `TesseractOcr` reads a PNG with the `tesseract` command. RapidOCR can replace it behind the same
  interface if the fixtures show tesseract missing small text (ADR 0013, point 6).

Both fail loudly: a frame that can't be read is an error, never an empty frame. OCR text is held
in memory only and never written anywhere."""
import os
import re
import shutil
import subprocess
from pathlib import Path


class MediaError(Exception):
    pass


class OcrError(Exception):
    pass


def _run(cmd, timeout, what):
    try:
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise MediaError(f"{what} failed: {type(e).__name__}") from None
    if p.returncode != 0:
        tail = p.stderr.decode(errors="replace").strip().splitlines()[-1:] or [f"exit {p.returncode}"]
        raise MediaError(f"{what}: {tail[0][:200]}")
    return p


class FfmpegFrames:
    def __init__(self, ffmpeg, ffprobe, interval_s=0.5, scene_threshold=0.3, scale=1,
                 chunk_s=60, timeout_s=1800):
        self.ffmpeg, self.ffprobe = ffmpeg, ffprobe
        self.interval_s, self.scene_threshold = interval_s, scene_threshold
        self.scale, self.chunk_s, self.timeout_s = scale, chunk_s, timeout_s

    def _post(self):
        f = "format=gray"
        if self.scale != 1:
            f = f"scale=iw*{self.scale}:ih*{self.scale}:flags=lanczos," + f
        return f

    def duration(self, video) -> float:
        p = _run([self.ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
                  "default=nw=1:nk=1", str(video)], 120, "ffprobe")
        try:
            d = float(p.stdout.decode().strip())
        except ValueError:
            raise MediaError("ffprobe gave no duration") from None
        if not d > 0:
            raise MediaError("ffprobe gave no duration")
        return d

    def chunks(self, video, workdir, duration):
        """Yields one list of (t, path, kind) per chunk; the PNGs go when the next chunk starts."""
        start = 0.0
        while start < duration:
            d = Path(workdir) / f"chunk-{int(start):06d}"
            d.mkdir()
            length = min(self.chunk_s, duration - start)
            seek = ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(video)]
            _run([self.ffmpeg, "-nostdin", "-v", "error", *seek,
                  "-vf", f"fps=1/{self.interval_s},{self._post()}", "-start_number", "0",
                  str(d / "i%06d.png")], self.timeout_s, "ffmpeg frames")
            frames = [(start + int(p.stem[1:]) * self.interval_s, p, "interval")
                      for p in sorted(d.glob("i*.png"))]
            p = _run([self.ffmpeg, "-nostdin", "-v", "info", *seek,
                      "-vf", f"select='gt(scene,{self.scene_threshold})',showinfo,{self._post()}",
                      "-fps_mode", "vfr", "-start_number", "0", str(d / "s%06d.png")],
                     self.timeout_s, "ffmpeg scenes")
            times = [float(t) for t in re.findall(r"pts_time:\s*([0-9.]+)",
                                                  p.stderr.decode(errors="replace"))]
            scenes = sorted(d.glob("s*.png"))
            if len(times) != len(scenes):
                raise MediaError("ffmpeg's scene frames and their times don't match")
            frames += [(start + t, s, "scene") for t, s in zip(times, scenes)]
            yield sorted(frames, key=lambda f: f[0])
            shutil.rmtree(d)
            start += self.chunk_s

    def canary(self, text, out_path):
        """A 1080p frame with `text` in a small monospace font, to prove OCR reads at all."""
        font = _run(["fc-match", "-f", "%{file}", "monospace"], 30, "fc-match").stdout.decode().strip()
        if not font.startswith("/") or not os.path.isfile(font):
            raise MediaError("no monospace font for the OCR canary")
        _run([self.ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
              "color=c=black:s=1920x1080:d=1", "-frames:v", "1", "-vf",
              f"drawtext=fontfile={font}:text={text}:fontcolor=white:fontsize=24:x=40:y=40,"
              + self._post(), str(out_path)], 60, "ffmpeg canary")


class TesseractOcr:
    name = "tesseract"

    def __init__(self, binary="/usr/bin/tesseract", lang="eng", psm=11, timeout_s=120):
        self.binary, self.lang, self.psm, self.timeout_s = binary, lang, psm, timeout_s

    def version(self) -> str:
        try:
            p = subprocess.run([self.binary, "--version"], stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            raise OcrError("tesseract is not installed or does not run") from None
        first = (p.stdout or p.stderr).decode(errors="replace").splitlines()[:1]
        if p.returncode != 0 or not first:
            raise OcrError("tesseract --version failed")
        return first[0].strip()[:80]

    def read(self, image) -> str:
        cmd = [self.binary, str(image), "stdout", "-l", self.lang, "--psm", str(self.psm)]
        try:
            p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=self.timeout_s)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise OcrError(f"tesseract failed: {type(e).__name__}") from None
        if p.returncode != 0:
            raise OcrError(f"tesseract exit {p.returncode}")
        return p.stdout.decode("utf-8", errors="replace")
