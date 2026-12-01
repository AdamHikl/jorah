"""The upload pack (ADR 0013 point 7, phase A): everything Adam needs to upload one video by hand in
YouTube Studio, in one outbox folder he opens from Windows Explorer.

It runs only after the leak gate (#29) passed for this exact file: the render folder's gates.json
must be the gate's own record (`jorah-media/leak-gate@1`, what `jorah-leakgate render --out` writes)
with status "pass", no hits and the sha256 of the final file in `render.sha256`, the same checks as
`jorah-leakgate cleared`. Anything else stops the pack; nothing works around a failed gate. Every name in the spec is a plain file name
inside the render folder, so the model can't point the pack at any other file.

A pack holds the final file, titles.txt (3 options), description.txt with chapters, tags.txt,
captions.srt, thumbnail-1..3, disclosure-checklist.md and pack.json (sizes and sha256 of each).
"""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import stat
from pathlib import Path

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


def check_chapters(chapters):
    """YouTube's rules: the first at 0:00, at least 3, ascending, each at least 10 s long."""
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


def build(spec, renders_dir, outbox_dir, now=None):
    """Checks everything first, writes into a hidden .partial folder, then renames it into place.
    Returns the result dict; raises PackRefused with a reason that holds no file contents."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if not isinstance(spec, dict) or spec.get("v") != 1:
        raise PackRefused("the pack spec must be {v: 1, ...}")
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
    chapters = check_chapters(spec.get("chapters"))
    full_desc = desc + "\n\nChapters\n" + "\n".join(f"{fmt_time(at)} {t}" for at, t in chapters) + "\n"
    if len(full_desc.encode("utf-8")) > 5000:
        raise PackRefused("description with chapters is over YouTube's 5000 bytes")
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
        (partial / "disclosure-checklist.md").write_text(CHECKLIST.format(name=name, built=now.strftime("%Y-%m-%d %H:%M UTC"), sha12=video_sha[:12]), encoding="utf-8")
        listing = []
        for f in sorted(partial.iterdir()):
            listing.append({"name": f.name, "bytes": f.stat().st_size, "sha256": files.get(f.name) or sha256_of(f)})
        manifest = {"v": 1, "pack": name, "built": now.isoformat(timespec="seconds"), "render": render,
                    "leak_gate": {"status": "pass", "sha256": video_sha}, "caption_cues": cues, "chapters": len(chapters), "files": listing}
        (partial / "pack.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
        os.rename(partial, final)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return {"status": "ok", "pack": name, "files": [f["name"] for f in listing] + ["pack.json"], "caption_cues": cues,
            "chapters": len(chapters), "video_sha256": video_sha}
