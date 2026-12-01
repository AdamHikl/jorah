"""Scene specs: the JSON the EDL hands the graphics engine.

    {"version": 1, "width": 3840, "height": 2160, "fps": 30, "duration": 10,
     "background": "studio" | "transparent",
     "footer": ["left text", "right text"],            # studio only, optional
     "fit_build": false,       # true: squeeze build-ins into the first 55% of each window (short cards)
     "overlays": [{"type": "lower_third", "start": 0.5, "end": 4.5, "name": "..."}]}

Validation fails closed: an unknown key, overlay type or parameter, or a time
outside the scene, is an error rather than being ignored.
"""
import inspect
import json

from . import overlays
from .timeline import Timeline, studio_bg

TOP = {"version", "width", "height", "fps", "duration", "background", "footer", "overlays", "fit_build"}


class SpecError(ValueError):
    pass


def _num(d, key, lo, hi, default=None, integer=False):
    v = d.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (integer and not isinstance(v, int)):
        raise SpecError(f"{key} must be a number" + (" (whole)" if integer else ""))
    if not lo <= v <= hi:
        raise SpecError(f"{key} must be between {lo} and {hi}")
    return v


def validate(spec):
    if not isinstance(spec, dict):
        raise SpecError("spec must be an object")
    extra = set(spec) - TOP
    if extra:
        raise SpecError(f"unknown keys: {sorted(extra)}")
    if spec.get("version", 1) != 1:
        raise SpecError("only version 1 is known")
    w = _num(spec, "width", 320, 7680, 3840, True)
    h = _num(spec, "height", 180, 4320, 2160, True)
    if w % 2 or h % 2:
        raise SpecError("width and height must be even (yuv420)")
    _num(spec, "fps", 1, 120, 30, True)
    dur = _num(spec, "duration", 0.1, 3600, None)
    if spec.get("background", "studio") not in ("studio", "transparent"):
        raise SpecError("background must be studio or transparent")
    if not isinstance(spec.get("fit_build", False), bool):
        raise SpecError("fit_build must be true or false")
    foot = spec.get("footer", [])
    if not (isinstance(foot, list) and len(foot) <= 2 and all(isinstance(x, str) for x in foot)):
        raise SpecError("footer must be a list of up to 2 strings")
    ovs = spec.get("overlays")
    if not isinstance(ovs, list):
        raise SpecError("overlays must be a list")
    for i, ov in enumerate(ovs):
        where = f"overlays[{i}]"
        if not isinstance(ov, dict) or ov.get("type") not in overlays.TYPES:
            raise SpecError(f"{where}: type must be one of {sorted(overlays.TYPES)}")
        fn = overlays.TYPES[ov["type"]]
        params = inspect.signature(fn).parameters
        allowed = set(list(params)[3:])
        required = {n for n in allowed if params[n].default is inspect.Parameter.empty}
        given = set(ov) - {"type", "start", "end"}
        if given - allowed:
            raise SpecError(f"{where}: unknown parameters {sorted(given - allowed)}")
        if required - given:
            raise SpecError(f"{where}: missing parameters {sorted(required - given)}")
        a, b = ov.get("start"), ov.get("end")
        if not all(isinstance(t, (int, float)) and not isinstance(t, bool) for t in (a, b)) or not 0 <= a < b <= dur:
            raise SpecError(f"{where}: needs 0 <= start < end <= duration")
    return spec


def build(spec):
    """Validated spec -> Timeline. Raises SpecError on bad input."""
    validate(spec)
    w, h = spec.get("width", 3840), spec.get("height", 2160)
    bg = None
    if spec.get("background", "studio") == "studio":
        foot = spec.get("footer", []) + ["", ""]
        bg = studio_bg(w, h, foot[0], foot[1])
    tl = Timeline(w, h, spec.get("fps", 30), spec["duration"], bg=bg, fit_build=spec.get("fit_build", False))
    for i, ov in enumerate(spec["overlays"]):
        kw = {k: v for k, v in ov.items() if k not in ("type", "start", "end")}
        first = len(tl.els)
        try:
            overlays.TYPES[ov["type"]](tl, float(ov["start"]), float(ov["end"]), **kw)
        except (ValueError, TypeError) as e:
            raise SpecError(f"overlays[{i}]: {e}") from None
        if tl.fit_build:
            tl.fit(first, float(ov["start"]), float(ov["end"]))
    return tl


def load(path):
    with open(path, encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError as e:
            raise SpecError(f"{path}: not JSON ({e})") from None
