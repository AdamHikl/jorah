"""Which script lines the rendered cut keeps (the director's plan check, contract 2.8).

Read-only. The kept words of edit/edl.json are matched to edit/script.txt with the same line map
overlay `{"line": n}` anchors use (overlays._Resolver, LINE_MATCH), so a line counts as kept
exactly when an overlay could be anchored on it."""
from __future__ import annotations

import json
import re
from fractions import Fraction
from pathlib import Path

from . import overlays as overlays_mod

CLIP = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")


class PlanLinesError(Exception):
    pass


def _read_json(path: Path, what: str):
    if path.is_symlink() or not path.is_file():
        raise PlanLinesError(f"{what} is missing or not a regular file")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise PlanLinesError(f"{what} is not JSON") from None


def plan_lines(proj: Path) -> dict:
    """{"status": "ok", total, kept, kept_lines} or {"status": "no_script"} without edit/script.txt."""
    edit = Path(proj) / "edit"
    sp = edit / "script.txt"
    if not sp.exists() and not sp.is_symlink():
        return {"status": "no_script"}
    if sp.is_symlink() or not sp.is_file():
        raise PlanLinesError("edit/script.txt must be a regular file")
    try:
        script_text = sp.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise PlanLinesError("edit/script.txt is not UTF-8") from None
    edl = _read_json(edit / "edl.json", "edit/edl.json")
    phrases = _read_json(edit / "phrases.json", "edit/phrases.json")
    if not isinstance(edl, dict) or not isinstance(edl.get("segments"), list) or not isinstance(phrases, dict):
        raise PlanLinesError("edit/edl.json or edit/phrases.json has the wrong shape")
    phrase_by_id = {p["id"]: p for p in phrases.get("phrases") or [] if isinstance(p, dict) and "id" in p}
    words_by_clip: dict[str, list[dict]] = {}
    try:
        for seg in edl["segments"]:
            clip = seg["source"]
            if not isinstance(clip, str) or not CLIP.match(clip):
                raise PlanLinesError("edit/edl.json names a bad clip")
            if clip not in words_by_clip:
                tr = _read_json(edit / "transcripts" / f"{clip}.json", f"the transcript of {clip}")
                words_by_clip[clip] = (tr.get("words") if isinstance(tr, dict) else None) or []
            for pid in seg["phrase_ids"]:
                if pid not in phrase_by_id:
                    raise PlanLinesError(f"edit/edl.json keeps phrase {str(pid)[:20]} that phrases.json lacks")
        kept = overlays_mod.kept_words(edl["segments"], phrase_by_id, words_by_clip, Fraction(edl["fps"]))
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        raise PlanLinesError("edit/edl.json has the wrong shape") from None
    line_map = overlays_mod._Resolver(kept, script_text)._map_lines()
    kept_lines = sorted(n for n, idx in line_map.items() if idx)
    return {"status": "ok", "total": len(overlays_mod.script_lines(script_text)), "kept": len(kept_lines),
            "kept_lines": kept_lines}
