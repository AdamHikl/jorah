"""Settings for the leak gate. The live file is /etc/jorah-media/leakgate.json, root-owned, so the
service can't loosen its own gate. Unknown keys are refused, so a typo can't pass silently."""
import json
from pathlib import Path

DEFAULTS = {
    # The private denylist (denylist.py). Root-owned, group jorah-media, 0640.
    "denylist_path": "/etc/jorah-media/leak-denylist.txt",
    # Only the tests turn this off: a denylist the service user owns, it could also empty.
    "denylist_require_root": True,
    "gitleaks": "/usr/local/bin/gitleaks",
    # A copy of the repo's .gitleaks.toml, deployed with the service.
    "gitleaks_config": "/etc/jorah-media/gitleaks.toml",
    "ffmpeg": "/usr/bin/ffmpeg",
    "ffprobe": "/usr/bin/ffprobe",
    "ocr_engine": "tesseract",
    "tesseract": "/usr/bin/tesseract",
    "ocr_lang": "eng",
    # 11: sparse text, which suits a terminal or code editor among other things on screen.
    "ocr_psm": 11,
    # Frames are upscaled this many times before OCR; raise it if 12 px text is missed.
    "ocr_scale": 1,
    # OCR a frame with a made-up word first. If it can't read that, the gate is unknown.
    "ocr_canary": True,
    # Issue #29: a frame every 0.5 s and at each scene change. It may be tighter, never looser.
    "frame_interval_s": 0.5,
    "scene_threshold": 0.3,
    "chunk_s": 60,
    # Where frames and gitleaks' input go while the gate runs. None is the system temp folder.
    "tmp_dir": None,
}


class Config(dict):
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None


def load(path=None, overrides=None) -> Config:
    values = dict(DEFAULTS)
    if path:
        data = json.loads(Path(path).read_text())
        if not isinstance(data, dict):
            raise ValueError(f"{path}: not a JSON object")
        unknown = sorted(set(data) - set(DEFAULTS))
        if unknown:
            raise ValueError(f"{path}: unknown keys {', '.join(unknown)}")
        values.update(data)
    if overrides:
        values.update(overrides)
    if not 0 < values["frame_interval_s"] <= 0.5:
        raise ValueError("frame_interval_s must be above 0 and at most 0.5 (issue #29)")
    if not 0 < values["scene_threshold"] < 1:
        raise ValueError("scene_threshold must be between 0 and 1")
    if values["ocr_engine"] != "tesseract":
        raise ValueError("ocr_engine must be tesseract (RapidOCR comes only if the fixtures need it)")
    if not 1 <= values["ocr_scale"] <= 4 or values["chunk_s"] < 5:
        raise ValueError("ocr_scale must be 1 to 4, and chunk_s at least 5")
    return Config(values)


def default_path():
    p = Path("/etc/jorah-media/leakgate.json")
    return p if p.exists() else None
