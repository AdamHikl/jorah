"""The transcript, as timed text units. A thin adapter, so it follows #27's output without
depending on its code. It reads:

- SRT (`edit/master.srt`);
- JSON with `segments`: `[{"start", "end", "text"}]`, as faster-whisper and video-use write it;
- JSON with `words`, or a bare list of words: `[{"word" or "text", "start", "end"}]`.

Words are grouped into windows, and each unit is also checked joined with the next one, so a key
read across a segment or window boundary is still one string. An unknown shape is an error, never
an empty transcript."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

WORDS_PER_WINDOW = 16


class TranscriptError(Exception):
    pass


@dataclass(frozen=True)
class Unit:
    start: float
    end: float
    text: str


_SRT_TIME = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d{1,3})")


def _secs(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def parse_srt(content: str) -> list:
    units = []
    for block in re.split(r"\n\s*\n", content.replace("\r\n", "\n").strip()):
        lines = block.strip().splitlines()
        for i, ln in enumerate(lines):
            m = _SRT_TIME.search(ln)
            if m:
                g = m.groups()
                text = " ".join(lines[i + 1:]).strip()
                units.append(Unit(_secs(*g[:4]), _secs(*g[4:]), text))
                break
    if content.strip() and not units:
        raise TranscriptError("not an SRT file: no time lines")
    return units


def _num(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise TranscriptError(f"a {what} time is missing or not a number")
    return float(v)


def _words(words: list) -> list:
    units = []
    for i in range(0, len(words), WORDS_PER_WINDOW):
        chunk = words[i:i + WORDS_PER_WINDOW]
        texts = []
        for w in chunk:
            if not isinstance(w, dict):
                raise TranscriptError("a word is not an object")
            t = w.get("word", w.get("text"))
            if not isinstance(t, str):
                raise TranscriptError("a word has no text")
            texts.append(t.strip())
        units.append(Unit(_num(chunk[0].get("start"), "word"), _num(chunk[-1].get("end"), "word"),
                          " ".join(texts)))
    return units


def parse_json(data) -> list:
    if isinstance(data, list):
        return _words(data)
    if not isinstance(data, dict):
        raise TranscriptError("the transcript JSON is not an object or a list")
    if isinstance(data.get("segments"), list):
        units = []
        for s in data["segments"]:
            if not isinstance(s, dict) or not isinstance(s.get("text"), str):
                raise TranscriptError("a segment has no text")
            units.append(Unit(_num(s.get("start"), "segment"), _num(s.get("end"), "segment"),
                              s["text"].strip()))
        return units
    if isinstance(data.get("words"), list):
        return _words(data["words"])
    raise TranscriptError("the transcript JSON has neither segments nor words")


def load(path) -> list:
    p = Path(path)
    try:
        content = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TranscriptError(f"cannot read the transcript: {type(e).__name__}") from None
    if p.suffix.lower() == ".srt":
        units = parse_srt(content)
    else:
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            raise TranscriptError("the transcript is neither .srt nor JSON") from None
        units = parse_json(data)
    if not units:
        raise TranscriptError("the transcript is empty")
    return units


def with_neighbours(units: list) -> list:
    """Each unit, then each unit joined with the next, so nothing hides on a boundary."""
    out = list(units)
    for a, b in zip(units, units[1:]):
        out.append(Unit(a.start, b.end, f"{a.text} {b.text}"))
    return out
