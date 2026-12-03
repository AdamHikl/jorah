"""The upload pack (ADR 0013 point 7, phase A): everything Adam needs to upload one video by hand in
YouTube Studio, in one outbox folder he opens from Windows Explorer.

It runs only after the leak gate (#29) passed for this exact file: the render folder's gates.json
must be the gate's own record (`jorah-media/leak-gate@1`, what `jorah-leakgate render --out` writes)
with status "pass", no hits and the sha256 of the final file in `render.sha256`, the same checks as
`jorah-leakgate cleared`. Anything else stops the pack; nothing works around a failed gate. Every name in the spec is a plain file name
inside the render folder, so the model can't point the pack at any other file.

A pack holds the final file, titles.txt (3 options), description.txt with chapters, tags.txt,
captions.srt, thumbnail-1..3, disclosure-checklist.md and pack.json (sizes and sha256 of each).

Music (ADR 0016): when the render folder holds the worker's music record (`music.json`,
`jorah-media/render-music@1`), the pack adds music.txt (each track's title, artist, licence, source
and sha256, the proof for a claim), the Creative Commons credit in the description, a checklist
line or two and a "music" list in pack.json. With no record the pack is exactly what it was.

Spec v2 (ADR 0016, the director): the plugin sends the director's pack step (titles, description,
tags), plan.md's text and the sha256 of the pack.json bytes it read. The files are the worker's fixed
names (master.mp4, master.srt, thumbnail-1..3.jpg) and the chapters come from render.json: none
(no chapters key) or 3 and more, as the cut step allows; with none the description has no chapter
list. Each title is at most 60 characters (code points). The step's own text gets the text rules
(text_rules.py), TEXT_LEAKS on the raw and the NFKC form, and every number in the titles and
description must be in plan.md's Proof; then every v1 check runs as before. pack.md (the step's sha
first) is added. A v1 spec gives exactly the pack it always gave (titles 1-100, at least 3 chapters),
for a build session to run by hand; the youtube_pack tool sends only v2.
"""
import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import stat
import unicodedata
from pathlib import Path

from . import text_rules

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
VIDEO_EXT = {".mp4", ".mov", ".mkv"}
SRT_TIME = re.compile(r"^(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})$")
CHAPTER_AT = re.compile(r"^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})$")
# Belt and braces on the text Adam will paste into Studio. The leak gate checks the frames and the
# transcript; this only catches the obvious in titles, description and tags.
TEXT_LEAKS = (
    ("an email address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("an IP address", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("a tailnet name", re.compile(r"\b[\w-]+\.ts\.net\b", re.I)),
    ("a key-like string", re.compile(r"\b(?:sk|ghp|gho|xox[abp]|AIza)[-_A-Za-z0-9]{16,}")),
)
MAX_THUMB = 2 * 1024 * 1024  # YouTube's limit for a custom thumbnail
CHECKLIST = """# Before you press Publish

Pack {name}, built {built}. Leak gate passed for sha256 {sha12}.

- [ ] I watched the final file end to end. The leak gate only checks what OCR and the transcript can read.
- [ ] Upload as **Private** first; check the processed video, then change visibility yourself.
- [ ] Studio → Details → **Altered or synthetic content**: answer **Yes** if the video shows a realistic
      AI-made voice, person or scene (for example Jorah's synthetic voice presented as a real person,
      or generated footage that looks real). Plain screen recordings of Jorah's chat need no label.
- [ ] Studio → Audience: **No, it's not made for kids.**
- [ ] Paid promotion: tick it only if a brand paid for or gave something for this video.
- [ ] Title: one of the 3 in titles.txt. Description: description.txt (chapters included). Tags: tags.txt.
- [ ] Subtitles: upload captions.srt (English). Thumbnail: one of thumbnail-1..3.
- [ ] Nothing in the description links to a private page, an IP address or the tailnet.
"""
MUSIC_SCHEMA = "jorah-media/render-music@1"   # the worker's publish writes it (ADR 0016)
MUSIC_MAX = 256 * 1024
MUSIC_SOURCES = {"audio-library-no-attribution": "YouTube Audio Library", "incompetech-cc-by-4": "incompetech.com"}
CC_BY = "incompetech-cc-by-4"
CC_BY_URL = "creativecommons.org/licenses/by/4.0"
SHA256 = re.compile(r"^[0-9a-f]{64}\Z")
MUSIC_EDITED = "Edited: trimmed, faded and mixed under narration."
CHECK_MUSIC = "- [ ] Music: {n} track(s), listed in music.txt. I listened to the start and the end.\n"
V2_KEYS = {"v", "slug", "render", "pack", "plan", "pack_step_sha256"}
STEP_KEYS = {"titles", "description", "tags"}
V2_FILES = {"video": "master.mp4", "captions": "master.srt", "thumbnails": ["thumbnail-1.jpg", "thumbnail-2.jpg", "thumbnail-3.jpg"]}
PLAN_MAX = 64 * 1024
PROOF = "## 2. Proof"
CHAPTER_T_MAX = 100 * 3600   # chapter_seconds reads at most 99:59:59
V2_TITLE_MAX = 60   # the director's titles (lead's ruling B); a v1 spec keeps 1-100
CHECK_CC = ("- [ ] A Creative Commons track is in this video: check Studio for a copyright claim within 5 days"
            " of uploading (a dispute filed in that time keeps the revenue held).\n")


class PackRefused(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _inside(folder, name, what):
    if not isinstance(name, str) or not NAME.match(name) or ".." in name:
        raise PackRefused(f"{what} must be a plain file name in the render folder")
    p = folder / name
    try:
        info = os.lstat(p)
    except FileNotFoundError:
        raise PackRefused(f"{what} {name} isn't in the render folder") from None
    if not stat.S_ISREG(info.st_mode):
        raise PackRefused(f"{what} {name} isn't a regular file")
    return p


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


LEAK_GATE_SCHEMA = "jorah-media/leak-gate@1"   # jorah_leakgate.gate.SCHEMA (#29)


def leak_gate(folder, video_sha):
    """gates.json → None if the leak gate passed for this file, else raises PackRefused.
    The record is the gate's own, unwrapped; checked as `jorah-leakgate cleared` checks it."""
    try:
        gates = json.loads((folder / "gates.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PackRefused("the leak gate hasn't run on this render (no gates.json)") from None
    except (OSError, ValueError, UnicodeDecodeError):
        raise PackRefused("gates.json can't be read") from None
    if not isinstance(gates, dict) or gates.get("schema") != LEAK_GATE_SCHEMA:
        raise PackRefused("gates.json has no leak gate result")
    if gates.get("status") != "pass":
        raise PackRefused("the leak gate didn't pass for this render; the pack stops here")
    if gates.get("hits") != []:
        raise PackRefused("the leak gate lists hits; the pack stops here")
    render = gates.get("render")
    if not isinstance(render, dict) or render.get("sha256") != video_sha:
        raise PackRefused("the leak gate passed for a different file than this final video")


def text_leak(text):
    for what, pattern in TEXT_LEAKS:
        if pattern.search(text):
            return what
    return None


def _one_line(value, cap, what):
    if not isinstance(value, str):
        raise PackRefused(f"{what} must be text")
    t = re.sub(r"\s+", " ", value).strip()
    if not t or len(t) > cap or "<" in t or ">" in t:
        raise PackRefused(f"{what} must be 1-{cap} characters without < or >")
    return t


def chapter_seconds(at):
    m = CHAPTER_AT.match(at) if isinstance(at, str) else None
    if not m:
        raise PackRefused("a chapter time must look like 0:00, 4:05 or 1:02:03")
    h, mi, s = int(m.group(1) or 0), int(m.group(2)), int(m.group(3))
    if s > 59 or (m.group(1) and mi > 59):
        raise PackRefused("a chapter time has more than 59 minutes or seconds")
    return h * 3600 + mi * 60 + s


def check_chapters(chapters, none_ok=False):
    """YouTube's rules: the first at 0:00, at least 3, ascending, each at least 10 s long.
    none_ok (a v2 spec only): an empty list is a video without chapters."""
    if none_ok and chapters == []:
        return []
    if not isinstance(chapters, list) or not 3 <= len(chapters) <= 50:
        raise PackRefused("chapters: 3 to 50 of them")
    out, last = [], None
    for c in chapters:
        if not isinstance(c, dict):
            raise PackRefused("each chapter is {at, title}")
        at = chapter_seconds(c.get("at"))
        title = _one_line(c.get("title"), 80, "a chapter title")
        if last is None and at != 0:
            raise PackRefused("the first chapter must start at 0:00")
        if last is not None and at - last < 10:
            raise PackRefused("chapters must be at least 10 seconds apart, in order")
        out.append((at, title))
        last = at
    return out


def fmt_time(s):
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def check_srt(path):
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        raise PackRefused("captions must be a UTF-8 .srt file") from None
    cues = 0
    for block in re.split(r"\r?\n\s*\r?\n", text.strip()):
        lines = block.splitlines()
        if len(lines) < 3 or not lines[0].strip().isdigit() or not SRT_TIME.match(lines[1].strip()):
            raise PackRefused(f"captions: cue {cues + 1} isn't valid SRT (number, time line, text)")
        cues += 1
    if not cues:
        raise PackRefused("captions are empty")
    return cues


def check_thumbnail(path):
    if path.stat().st_size > MAX_THUMB:
        raise PackRefused(f"thumbnail {path.name} is over YouTube's 2 MB limit")
    head = path.read_bytes()[:8]
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    raise PackRefused(f"thumbnail {path.name} must be a JPEG or PNG")


def _plain(value, cap):
    """A one-line text field from the music record: 1-cap characters, no control characters, no < or >."""
    return (isinstance(value, str) and 0 < len(value) <= cap and value.strip() == value
            and not any(ord(ch) < 32 or ch in "<>\x7f" for ch in value))


def cc_by_credit(title, artist):
    """The exact credit the lock rule builds for a CC BY track (roughcut music.credit_for)."""
    return (f"\"{title}\" {artist} (incompetech.com)\n"
            "Licensed under Creative Commons: By Attribution 4.0 License\n"
            f"http://{CC_BY_URL}/")


def _credit_ok(track):
    """A CC BY credit must be exactly the lock rule's three lines for this title and artist."""
    credit = track["credit"]
    if not isinstance(credit, str) or len(credit) > 1000 or "<" in credit or ">" in credit:
        return False
    return credit == cc_by_credit(track["title"], track["artist"])


def music_record(folder):
    """renders/<take>/music.json → None when there is none (or it lists no track), else the tracks.
    Raises PackRefused with a fixed reason for anything else; no link is followed."""
    path = folder / "music.json"
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError:
        raise PackRefused("music.json can't be read") from None
    if not stat.S_ISREG(info.st_mode):
        raise PackRefused("music.json isn't a regular file")
    if info.st_size > MUSIC_MAX:
        raise PackRefused("music.json is over 256 KB")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as f:
            raw = f.read(MUSIC_MAX + 1)
        if len(raw) > MUSIC_MAX:
            raise PackRefused("music.json is over 256 KB")
        record = json.loads(raw.decode("utf-8"))
    except PackRefused:
        raise
    except (OSError, ValueError, UnicodeDecodeError):
        raise PackRefused("music.json can't be read") from None
    if not isinstance(record, dict) or record.get("schema") != MUSIC_SCHEMA:
        raise PackRefused("music.json isn't a render music record")
    tracks, cues = record.get("tracks"), record.get("cues")
    if not isinstance(tracks, list) or not isinstance(cues, list) or len(tracks) > 50:
        raise PackRefused("music.json isn't a render music record")
    out, seen = [], set()
    for t in tracks:
        if not isinstance(t, dict) or not all(k in t for k in ("sha256", "title", "artist", "licence", "source", "credit", "file")):
            raise PackRefused("music.json: a track is malformed")
        if t["licence"] not in MUSIC_SOURCES:
            raise PackRefused("music.json: a track has an unknown licence")
        if (not isinstance(t["sha256"], str) or not SHA256.match(t["sha256"]) or not _plain(t["title"], 200)
                or not _plain(t["artist"], 200) or t["source"] != MUSIC_SOURCES[t["licence"]]
                or not isinstance(t["file"], str)):
            raise PackRefused("music.json: a track is malformed")
        if t["licence"] == CC_BY:
            if not _credit_ok(t):
                raise PackRefused("music.json: a Creative Commons track has no valid credit")
        elif t["credit"] is not None:
            raise PackRefused("music.json: a no-attribution track has a credit")
        if t["sha256"] in seen:
            raise PackRefused("music.json lists a track twice")
        seen.add(t["sha256"])
        out.append({k: t[k] for k in ("sha256", "title", "artist", "licence", "source", "credit")})
    return out or None


def render_json(folder):
    """renders/<take>/render.json → its JSON, or None when there is none. One that is a link, not a
    regular file, over 256 KB or can't be parsed is refused."""
    path = folder / "render.json"
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError:
        raise PackRefused("render.json can't be read") from None
    if not stat.S_ISREG(info.st_mode):
        raise PackRefused("render.json isn't a regular file")
    if info.st_size > MUSIC_MAX:
        raise PackRefused("render.json is over 256 KB")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as f:
            return json.loads(f.read(MUSIC_MAX + 1).decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        raise PackRefused("render.json can't be read") from None


def music_claim(folder):
    """What the worker's render.json says about music: None when it says nothing (every render
    without music, and renders from before music), else its {"cues", "record", "sha256"}.
    A missing render.json says nothing, as before music. One that is a link, not a regular file,
    over 256 KB or can't be parsed is refused: unknown is never "no music"."""
    doc = render_json(folder)
    if not isinstance(doc, dict) or "music" not in doc:
        return None
    claim = doc["music"]
    if not isinstance(claim, dict) or not isinstance(claim.get("sha256"), str) or not SHA256.match(claim["sha256"]):
        raise PackRefused("render.json says the video has music but its record is malformed")
    return claim


def check_music_claim(folder, tracks):
    """A render whose render.json says it has music needs the very music.json it named."""
    claim = music_claim(folder)
    if claim is None:
        return
    if not tracks:
        raise PackRefused("render.json says the video has music but music.json is missing")
    if sha256_of(folder / "music.json") != claim["sha256"]:
        raise PackRefused("music.json changed after the render")


def music_text(tracks):
    """music.txt: one block per track, what Adam shows if a claim arrives."""
    blocks = [f"Title: {t['title']}\nArtist: {t['artist']}\nLicence: {t['licence']}\nSource: {t['source']}\nsha256: {t['sha256']}\n"
              for t in tracks]
    return "\n".join(blocks)


def proof_section(plan):
    """The text between plan.md's `## 2. Proof` heading and the next `## ` heading, or None."""
    lines = [line[:-1] if line.endswith("\r") else line for line in plan.split("\n")]
    start = None
    for i, line in enumerate(lines):
        if start is None:
            if line.rstrip() == PROOF:
                start = i + 1
        elif line.startswith("## "):
            return "\n".join(lines[start:i])
    return None if start is None else "\n".join(lines[start:])


def _numbers(text):
    # NFKC so a fullwidth digit is a number too. A token echoed in a reason is digits, `,`, `.` and
    # `%` only (any script's digits), and pack_step has refused an IP address before it gets here.
    return text_rules.number_tokens(unicodedata.normalize("NFKC", text))


def pack_step(spec):
    """A v2 spec → the step's titles, description and tags after the text rules and the number check,
    plus the sha256 of plan.md and of the pack step. Raises PackRefused with a fixed reason."""
    if set(spec) != V2_KEYS:
        raise PackRefused("the v2 pack spec has a missing or unknown key")
    step_sha = spec["pack_step_sha256"]
    if not isinstance(step_sha, str) or not SHA256.match(step_sha):
        raise PackRefused("pack_step_sha256 must be 64 hex characters")
    plan = spec["plan"]
    try:
        plan_bytes = plan.encode("utf-8") if isinstance(plan, str) else None
    except UnicodeEncodeError:
        plan_bytes = None
    if plan_bytes is None or len(plan_bytes) > PLAN_MAX:
        raise PackRefused("plan must be plan.md's text, at most 64 KB")
    step = spec["pack"]
    if not isinstance(step, dict) or not STEP_KEYS <= set(step):
        raise PackRefused("the pack step must hold titles, description and tags")
    if set(step) != STEP_KEYS:
        raise PackRefused("the pack step has an unknown key")
    titles, desc, tags = step["titles"], step["description"], step["tags"]
    if not isinstance(titles, list) or len(titles) != 3:
        raise PackRefused("titles: exactly 3 options")
    if not isinstance(tags, list) or not 1 <= len(tags) <= 30:
        raise PackRefused("tags: 1 to 30 of them")
    try:
        titles = [text_rules.text(t, f"titles[{i}]", V2_TITLE_MAX, "pack") for i, t in enumerate(titles)]
        desc = text_rules.description(desc)
        tags = [text_rules.text(t, f"tags[{i}]", 100, "pack") for i, t in enumerate(tags)]
    except text_rules.TextRefused as e:
        raise PackRefused(e.reason) from None
    # Before the number check, which repeats a token in its reason: an IP must stop here, silently.
    joined = "\n".join([*titles, desc, *tags])
    leak = text_leak(joined) or text_leak(unicodedata.normalize("NFKC", joined))
    if leak:
        raise PackRefused(f"the titles, description or tags contain {leak}; the pack stops here")
    proof = proof_section(plan)
    if proof is None:
        raise PackRefused("plan.md has no ## 2. Proof section")
    allowed = set(_numbers(proof))
    for field, value in [*((f"titles[{i}]", t) for i, t in enumerate(titles)), ("description", desc)]:
        for tok in _numbers(value):
            if len(tok) > text_rules.NUMBER_MAX:
                raise PackRefused(f"{field} uses a number longer than 16 characters")
            if tok not in allowed:
                raise PackRefused(f"{field} uses the number {tok}, which isn't in plan.md's Proof")
    return {"titles": titles, "description": desc, "tags": tags,
            "plan_sha256": hashlib.sha256(plan_bytes).hexdigest(), "pack_step_sha256": step_sha}


def render_chapters(folder):
    """render.json's chapters ({t: seconds, title}) as the v1 spec's [{at: "m:ss", title}], t floored.
    No chapters key (the worker writes none when the cut step has 0 chapters) or an empty list is a video
    without chapters, []; 1 or 2 are refused, as the cut step allows 0 or 3 to 30."""
    doc = render_json(folder)
    if not isinstance(doc, dict):   # a director render always has one; none is not "no chapters"
        raise PackRefused("render.json can't be read")
    chapters = doc.get("chapters")
    if chapters is None or chapters == []:
        return []
    if isinstance(chapters, list) and len(chapters) < 3:
        raise PackRefused("this render has fewer than 3 chapters")
    if not isinstance(chapters, list):
        raise PackRefused("render.json's chapters are malformed")
    out = []
    for i, c in enumerate(chapters):
        t = c.get("t") if isinstance(c, dict) else None
        if (isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t)
                or not 0 <= t < CHAPTER_T_MAX or not isinstance(c.get("title"), str)):
            raise PackRefused("render.json's chapters are malformed")
        # video_apply checked these titles (2.1); render.json is checked again, as it reaches
        # description.txt and never the approval card. Numbers stay exempt here.
        try:
            title = text_rules.text(c["title"], f"chapters[{i}].title", 80, "step")
        except text_rules.TextRefused as e:
            raise PackRefused(e.reason) from None
        out.append({"at": fmt_time(math.floor(t)), "title": title})
    return out


def pack_md(step, chapters, desc):
    """pack.md: the pack step's sha first (the same 12 hex as the approval card), then the chapters."""
    return (f"pack step {step['pack_step_sha256'][:12]}\n\n## Chapters\n"
            + ("".join(f"{fmt_time(at)} {t}\n" for at, t in chapters) or "none\n")
            + "\n## Titles\n" + "".join(f"{i}. {t}\n" for i, t in enumerate(step["titles"], 1))
            + "\n## Description\n" + desc + "\n"
            + "\n## Tags\n" + ", ".join(step["tags"]) + "\n"
            + f"\nplan.md sha256 {step['plan_sha256']}\n")


def build(spec, renders_dir, outbox_dir, now=None):
    """Checks everything first, writes into a hidden .partial folder, then renames it into place.
    Returns the result dict; raises PackRefused with a reason that holds no file contents."""
    now = now or dt.datetime.now(dt.timezone.utc)
    v = spec.get("v") if isinstance(spec, dict) else None
    if v != 1 and not (type(v) is int and v == 2):
        raise PackRefused("the pack spec must be {v: 1, ...} or {v: 2, ...}")
    step = None
    renders, outbox = Path(renders_dir), Path(outbox_dir)
    render = spec.get("render")
    if not isinstance(render, str) or not NAME.match(render):
        raise PackRefused("render must be the name of one folder in the renders folder")
    folder = renders / render
    if not folder.is_dir() or folder.is_symlink():
        raise PackRefused(f"there is no render folder {render}")
    slug = spec.get("slug")
    if not isinstance(slug, str) or not SLUG.match(slug):
        raise PackRefused("slug: lowercase letters, digits and -, up to 48")
    if v != 1:
        step = pack_step(spec)
        spec = {**V2_FILES, "titles": step["titles"], "description": step["description"], "tags": step["tags"],
                "chapters": render_chapters(folder)}

    video = _inside(folder, spec.get("video"), "video")
    if video.suffix.lower() not in VIDEO_EXT:
        raise PackRefused("video must be .mp4, .mov or .mkv")
    video_sha = sha256_of(video)
    leak_gate(folder, video_sha)

    titles = spec.get("titles")
    if not isinstance(titles, list) or len(titles) != 3:
        raise PackRefused("titles: exactly 3 options")
    titles = [_one_line(t, 100, "a title") for t in titles]
    desc = spec.get("description")
    if not isinstance(desc, str) or not desc.strip() or "<" in desc or ">" in desc:
        raise PackRefused("description: text without < or >")
    desc = re.sub(r"\n{3,}", "\n\n", desc.replace("\r\n", "\n")).strip()
    chapters = check_chapters(spec.get("chapters"), none_ok=step is not None)
    if chapters:
        full_desc = desc + "\n\nChapters\n" + "\n".join(f"{fmt_time(at)} {t}" for at, t in chapters) + "\n"
    else:   # a v2 video without chapters
        full_desc = desc + "\n"
    music = music_record(folder)
    check_music_claim(folder, music)
    credited = [t for t in music or () if t["credit"] is not None]
    for t in credited:
        full_desc += "\nMusic\n" + t["credit"] + "\n" + MUSIC_EDITED + "\n"
    if len(full_desc.encode("utf-8")) > 5000:
        raise PackRefused("description with chapters and the music credit is over YouTube's 5000 bytes" if credited
                          else "description with chapters is over YouTube's 5000 bytes")
    tags = spec.get("tags")
    if not isinstance(tags, list) or not tags:
        raise PackRefused("tags: a list of at least one")
    tags = [_one_line(t, 100, "a tag").replace(",", " ") for t in tags]
    if len(",".join(tags)) > 500:
        raise PackRefused("tags are over YouTube's 500 characters in all")
    leak = text_leak("\n".join([*titles, full_desc, *tags]))
    if leak:
        raise PackRefused(f"the titles, description or tags contain {leak}; the pack stops here")

    captions = _inside(folder, spec.get("captions"), "captions")
    if captions.suffix.lower() != ".srt":
        raise PackRefused("captions must be an .srt file")
    cues = check_srt(captions)
    thumbs = spec.get("thumbnails")
    if not isinstance(thumbs, list) or len(thumbs) != 3:
        raise PackRefused("thumbnails: exactly 3")
    thumbs = [(_inside(folder, t, "thumbnail"), None) for t in thumbs]
    thumbs = [(p, check_thumbnail(p)) for p, _ in thumbs]

    if not outbox.is_dir():
        raise PackRefused("the outbox folder doesn't exist on the PC")
    name = f"{now.date().isoformat()}-{slug}"
    final = outbox / name
    if final.exists():
        raise PackRefused(f"a pack named {name} is already in the outbox")
    partial = outbox / f".{name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(mode=0o755)
    try:
        files = {}
        out_video = partial / f"{slug}{video.suffix.lower()}"
        shutil.copyfile(video, out_video)
        if sha256_of(out_video) != video_sha:
            raise PackRefused("the copied video doesn't match the gated file")
        files[out_video.name] = video_sha
        (partial / "titles.txt").write_text("\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1)) + "\n", encoding="utf-8")
        (partial / "description.txt").write_text(full_desc, encoding="utf-8")
        (partial / "tags.txt").write_text(", ".join(tags) + "\n", encoding="utf-8")
        shutil.copyfile(captions, partial / "captions.srt")
        for i, (p, ext) in enumerate(thumbs, 1):
            shutil.copyfile(p, partial / f"thumbnail-{i}{ext}")
        checklist = CHECKLIST.format(name=name, built=now.strftime("%Y-%m-%d %H:%M UTC"), sha12=video_sha[:12])
        if not chapters:
            checklist = checklist.replace(" (chapters included)", "")
        if music:
            checklist += CHECK_MUSIC.format(n=len(music)) + (CHECK_CC if credited else "")
            (partial / "music.txt").write_text(music_text(music), encoding="utf-8")
        (partial / "disclosure-checklist.md").write_text(checklist, encoding="utf-8")
        if step:
            (partial / "pack.md").write_text(pack_md(step, chapters, desc), encoding="utf-8")
        listing = []
        for f in sorted(partial.iterdir()):
            listing.append({"name": f.name, "bytes": f.stat().st_size, "sha256": files.get(f.name) or sha256_of(f)})
        manifest = {"v": 1, "pack": name, "built": now.isoformat(timespec="seconds"), "render": render,
                    "leak_gate": {"status": "pass", "sha256": video_sha}, "caption_cues": cues, "chapters": len(chapters), "files": listing}
        if music:
            manifest["music"] = [{k: t[k] for k in ("title", "artist", "licence", "sha256")} for t in music]
        if step:
            manifest["plan_sha256"], manifest["pack_step_sha256"] = step["plan_sha256"], step["pack_step_sha256"]
        (partial / "pack.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
        os.rename(partial, final)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    result = {"status": "ok", "pack": name, "files": [f["name"] for f in listing] + ["pack.json"], "caption_cues": cues,
              "chapters": len(chapters), "video_sha256": video_sha}
    if music:
        result["music"] = len(music)
    if step:
        result["pack_step_sha256"] = step["pack_step_sha256"]
    return result
