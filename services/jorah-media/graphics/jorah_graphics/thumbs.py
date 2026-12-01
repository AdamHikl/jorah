"""Three YouTube thumbnails from one frame of the master (or a still) and a short line of text.

Deterministic and offline: local fonts only (prims.F), no network, no random
input. Each file is a 1920x1080 JPEG of at most 2 MB, the YouTube pack's limit.
The three layouts differ on purpose so the pick is a real choice:

  1 bleed  the whole frame, a dark gradient from the left, big text on it
  2 panel  a studio panel on the left with the text, the frame on the right
  3 zoom   a closer crop around the focus point, the text on a band below

The text must stay short (MAX_WORDS, MAX_CHARS) and is never set smaller than
MIN_SIZE at 1920 wide, about 22 px tall when YouTube shows it 360 wide.

Nothing here clears a thumbnail for publishing. `check_video_cmd` and
`check_srt` give a short clip of the three plus a transcript of their words,
so jorah-leakgate can read them like any render.
"""
import hashlib
import io
import json
import os
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .prims import COL, F, fonts_used, pill, rgba, rrect
from .timeline import studio_bg

W, H = 1920, 1080
MAX_BYTES = 2 * 1024 * 1024
MAX_WORDS = 8
MAX_CHARS = 40
MIN_SIZE = 120
LAYOUTS = ("bleed", "panel", "zoom")


class ThumbError(ValueError):
    pass


def check_text(text, highlight=None, kicker=""):
    t = " ".join((text or "").split())
    if not t:
        raise ThumbError("text is empty")
    if len(t) > MAX_CHARS or len(t.split()) > MAX_WORDS:
        raise ThumbError(f"text is too long for a thumbnail: at most {MAX_WORDS} words and {MAX_CHARS} characters")
    if highlight is not None and _norm(highlight) not in {_norm(w) for w in t.split()}:
        raise ThumbError(f"highlight {highlight!r} is not a word of the text")
    if len(kicker or "") > 24:
        raise ThumbError("kicker is longer than 24 characters")
    return t


def _norm(w):
    return re.sub(r"[^\w]+", "", w.lower())


def cover(img, w, h, focus=(0.5, 0.5), zoom=1.0):
    """Scale to cover w x h (times zoom) and crop around the focus point (0-1 each way)."""
    sc = max(w / img.width, h / img.height) * zoom
    rw, rh = max(w, round(img.width * sc)), max(h, round(img.height * sc))
    big = img.resize((rw, rh), Image.LANCZOS)
    x = min(max(0, round(focus[0] * rw - w / 2)), rw - w)
    y = min(max(0, round(focus[1] * rh - h / 2)), rh - h)
    return big.crop((x, y, x + w, y + h))


def _lines(words, f, max_w):
    lines, cur = [], []
    for w in words:
        if cur and f.getlength(" ".join(cur + [w])) > max_w:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def text_block(text, max_w, max_h, start, highlight=None, color=COL["white"], hi=COL["amber"],
               align="left", stroke=0):
    """The largest size from `start` down to MIN_SIZE where the text fits a max_w x max_h box."""
    words = text.split()
    size = start
    while size >= MIN_SIZE:
        f = F("black", size)
        lines = _lines(words, f, max_w)
        asc, desc = f.getmetrics()
        step = round(size * 1.08)
        fits_h = step * (len(lines) - 1) + asc + desc <= max_h
        if fits_h and all(f.getlength(" ".join(ln)) <= max_w for ln in lines):
            break
        size -= 8
    else:
        raise ThumbError(f"text does not fit at {MIN_SIZE}px or larger: shorten it")
    # balance the lines: the narrowest width that keeps the same line count (no lone last word)
    lo, top = 1, max_w
    while lo < top:
        mid = (lo + top) // 2
        if len(_lines(words, f, mid)) <= len(lines) and all(f.getlength(w) <= mid for w in words):
            top = mid
        else:
            lo = mid + 1
    lines = _lines(words, f, top)
    widths = [f.getlength(" ".join(ln)) for ln in lines]
    pad = stroke + 4
    im = Image.new("RGBA", (int(max(widths)) + 2 * pad, step * (len(lines) - 1) + asc + desc + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    space = f.getlength(" ")
    key = _norm(highlight) if highlight else None
    for i, ln in enumerate(lines):
        x = pad + (0 if align == "left" else (im.width - 2 * pad - widths[i]) / 2)
        for w in ln:
            c = hi if key and _norm(w) == key else color
            d.text((x, pad + i * step), w, font=f, fill=rgba(c), stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
            x += f.getlength(w) + space
    return im, size


def _left_shade(w, h, a0, until):
    """bg0 at alpha a0 on the left edge, fading linearly to clear at until*w."""
    x = np.arange(w, dtype=np.float32) / max(1.0, until * w)
    a = np.clip(a0 * (1.0 - x), 0, 255).astype(np.uint8)
    out = Image.new("RGBA", (w, h), rgba(COL["bg0"]))
    out.putalpha(Image.fromarray(np.repeat(a[None, :], h, axis=0), "L"))
    return out


def layout_bleed(frame, text, highlight, kicker, focus):
    im = cover(frame, W, H, focus).convert("RGBA")
    im.alpha_composite(_left_shade(W, H, 235, 0.62))
    m = 96
    y = 150
    if kicker:
        k = pill(kicker.upper(), "bold", 46, COL["bg0"], COL["amber"], track=4)
        im.alpha_composite(k, (m, y))
        y += k.height + 40
    bar_y = H - 120
    t, _ = text_block(text, int(W * 0.52), bar_y - 50 - y, 220, highlight, stroke=4)
    im.alpha_composite(t, (m - 8, y if kicker else max(y, (bar_y - t.height) // 2)))
    im.alpha_composite(rrect(220, 18, 9, fill=rgba(COL["amber"])), (m, bar_y))
    return im.convert("RGB")


def layout_panel(frame, text, highlight, kicker, focus):
    pw = int(W * 0.44)
    im = studio_bg(W, H).convert("RGBA")
    right = cover(frame, W - pw, H, focus).convert("RGBA")
    im.alpha_composite(right, (pw, 0))
    im.alpha_composite(Image.new("RGBA", (14, H), rgba(COL["teal"])), (pw - 7, 0))
    m = 90
    t, _ = text_block(text, pw - 2 * m, H - 2 * 200, 190, highlight, color=COL["text"], hi=COL["teal"])
    y = (H - t.height) // 2
    if kicker:
        k = pill(kicker.upper(), "bold", 44, COL["bg0"], COL["teal"], track=4)
        im.alpha_composite(k, (m, y - k.height - 44))
    im.alpha_composite(t, (m - 6, y))
    return im.convert("RGB")


def layout_zoom(frame, text, highlight, kicker, focus):
    im = cover(frame, W, H, focus, zoom=1.6).convert("RGBA")
    band_h = int(H * 0.36)
    vign = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(vign).rectangle((0, 0, W, H), outline=(0, 0, 0, 150), width=60)
    im.alpha_composite(vign.filter(ImageFilter.GaussianBlur(60)))
    im.alpha_composite(Image.new("RGBA", (W, band_h), rgba(COL["bg0"], 232)), (0, H - band_h))
    im.alpha_composite(Image.new("RGBA", (W, 10), rgba(COL["amber"])), (0, H - band_h))
    t, _ = text_block(text, W - 2 * 110, band_h - 60, 200, highlight, align="center")
    im.alpha_composite(t, ((W - t.width) // 2, H - band_h + (band_h - t.height) // 2 + 6))
    if kicker:
        k = pill(kicker.upper(), "bold", 44, COL["bg0"], COL["amber"], track=4)
        im.alpha_composite(k, (90, 80))
    return im.convert("RGB")


BUILDERS = {"bleed": layout_bleed, "panel": layout_panel, "zoom": layout_zoom}


def encode_jpeg(img, limit=MAX_BYTES):
    """Highest quality from 92 down to 60 that fits the limit; no metadata."""
    for q in range(92, 59, -4):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=True, subsampling="4:2:0")
        if buf.tell() <= limit:
            return buf.getvalue(), q
    raise ThumbError("a thumbnail does not fit 2 MB even at quality 60")


def make(frame, text, out_dir, highlight=None, kicker="", focus=(0.5, 0.5)):
    """Write thumbnail-1..3.jpg and thumbnails.json into out_dir. Returns the manifest."""
    text = check_text(text, highlight, kicker)
    if not (0 <= focus[0] <= 1 and 0 <= focus[1] <= 1):
        raise ThumbError("focus must be two numbers from 0 to 1")
    frame = frame.convert("RGB")
    if frame.width < 640 or frame.height < 360:
        raise ThumbError(f"the source is {frame.width}x{frame.height}; at least 640x360")
    os.makedirs(out_dir, exist_ok=True)
    files = []
    for i, name in enumerate(LAYOUTS, start=1):
        img = BUILDERS[name](frame, text, highlight, kicker, focus)
        data, q = encode_jpeg(img)
        p = os.path.join(out_dir, f"thumbnail-{i}.jpg")
        tmp = p + ".part"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, p)
        files.append({"file": os.path.basename(p), "layout": name, "width": W, "height": H, "bytes": len(data),
                      "quality": q, "sha256": hashlib.sha256(data).hexdigest()})
    if len({f["sha256"] for f in files}) != len(files):
        raise ThumbError("two thumbnails came out the same")
    man = {"schema": "jorah-video/thumbnails@1", "text": text, "highlight": highlight, "kicker": kicker,
           "focus": list(focus), "fonts": fonts_used(), "files": files}
    with open(os.path.join(out_dir, "thumbnails.json.part"), "w", encoding="utf-8") as fh:
        json.dump(man, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    os.replace(os.path.join(out_dir, "thumbnails.json.part"), os.path.join(out_dir, "thumbnails.json"))
    return man


def frame_cmd(ffmpeg, master, at, out_png):
    """One frame of the master as RGB, read with the BT.709 limited-range matrix explicitly."""
    return [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y", "-ss", f"{float(at):.3f}", "-i", str(master),
            "-frames:v", "1", "-vf", "scale=in_color_matrix=bt709:in_range=tv:out_range=pc,format=rgb24",
            "-f", "image2", "-c:v", "png", str(out_png)]


def check_srt(text, seconds):
    """The thumbnails' words as a transcript, so the leak gate reads them as well as OCR does."""
    return f"1\n00:00:00,000 --> 00:00:{seconds:02d},000\n{text}\n"


def check_video_cmd(ffmpeg, out_dir, out_mp4, hold=2):
    """thumbnail-1..3 held `hold` seconds each, as an h264 clip for jorah-leakgate render."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y"]
    for i in (1, 2, 3):
        cmd += ["-loop", "1", "-framerate", "30", "-t", str(hold), "-i", os.path.join(out_dir, f"thumbnail-{i}.jpg")]
    cmd += ["-filter_complex",
            "".join(f"[{i}:v]scale={W}:{H}:out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1[t{i}];"
                    for i in range(3)) + "[t0][t1][t2]concat=n=3:v=1:a=0[v]",
            "-map", "[v]", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
            "-movflags", "+faststart", str(out_mp4)]
    return cmd
