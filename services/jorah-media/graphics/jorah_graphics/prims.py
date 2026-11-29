"""Drawing primitives from the approved silent mock (2026-11-28, "it's good").

Lifted from the mock's render.py with two changes: fonts are also looked up in
macOS folders, and a missing font falls back to Pillow's built-in face instead
of exiting, so tests run on the Mac too. Frames still differ by host font.
"""
import functools
import glob
import math
import os

from PIL import Image, ImageDraw, ImageFilter, ImageFont

COL = {
    "bg0": (8, 11, 22), "bg1": (16, 22, 44),
    "text": (236, 240, 247), "muted": (156, 170, 192), "dim": (98, 112, 138),
    "white": (255, 255, 255),
    "teal": (45, 212, 191), "amber": (251, 191, 36), "red": (244, 63, 94),
    "green": (52, 211, 153), "blue": (96, 165, 250), "violet": (167, 139, 250),
    "panel": (20, 27, 50), "panel2": (28, 38, 68), "line": (52, 66, 102), "code": (11, 15, 30),
}


def rgba(c, a=255):
    return (c[0], c[1], c[2], a)


# ---------------------------------------------------------------- fonts
FONT_DIRS = ["/usr/share/fonts", "/System/Library/Fonts", "/Library/Fonts",
             os.path.expanduser("~/Library/Fonts"), os.path.expanduser("~/.local/share/fonts")]
FONT_FILES = {
    "regular": ["OpenSans-Regular.ttf", "DejaVuSans.ttf", "Arial.ttf"],
    "semibold": ["OpenSans-Semibold.ttf", "OpenSans-SemiBold.ttf", "OpenSans-Bold.ttf", "DejaVuSans-Bold.ttf",
                 "Arial Bold.ttf"],
    "bold": ["OpenSans-Bold.ttf", "OpenSans-ExtraBold.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"],
    "black": ["OpenSans-ExtraBold.ttf", "OpenSans-Bold.ttf", "DejaVuSans-Bold.ttf", "Arial Black.ttf",
              "Arial Bold.ttf"],
    "mono": ["UbuntuMono-R.ttf", "DejaVuSansMono.ttf", "Menlo.ttc", "Courier New.ttf"],
}


@functools.lru_cache(maxsize=None)
def font_path(kind):
    """First matching font file, or None (Pillow's built-in face is used then)."""
    for name in FONT_FILES[kind]:
        for root in FONT_DIRS:
            hits = sorted(glob.glob(os.path.join(glob.escape(root), "**", name), recursive=True))
            if hits:
                return hits[0]
    return None


@functools.lru_cache(maxsize=None)
def F(kind, size):
    p = font_path(kind)
    return ImageFont.truetype(p, size) if p else ImageFont.load_default(size)


def fonts_used():
    return {k: (os.path.basename(font_path(k)) if font_path(k) else "pillow-default") for k in FONT_FILES}


def cap_off(f, size):
    """Distance from the top of a text_img line to the middle of its caps."""
    asc, _ = f.getmetrics()
    return asc - 0.36 * size


def text_w(s, f, track=0):
    if not track:
        return f.getlength(s)
    return sum(f.getlength(ch) for ch in s) + track * (len(s) - 1)


def wrap(s, f, max_w):
    out = []
    for para in s.split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = (cur + " " + word).strip()
            if cur and f.getlength(cand) > max_w:
                out.append(cur)
                cur = word
            else:
                cur = cand
        out.append(cur)
    return out


def text_img(s, kind, size, color, max_w=None, lh=1.32, track=0, align="left"):
    f = F(kind, size)
    lines = wrap(s, f, max_w) if max_w else s.split("\n")
    asc, desc = f.getmetrics()
    step = round(size * lh)
    widths = [text_w(ln, f, track) for ln in lines]
    w = math.ceil(max(widths)) + 6
    h = step * (len(lines) - 1) + asc + desc + 4
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, ln in enumerate(lines):
        x = 0 if align == "left" else (w - widths[i]) / 2
        if track:
            for ch in ln:
                d.text((x, i * step), ch, font=f, fill=rgba(color))
                x += f.getlength(ch) + track
        else:
            d.text((x, i * step), ln, font=f, fill=rgba(color))
    return im


def fit_text(s, kind, size, color, max_w):
    while F(kind, size).getlength(s) > max_w and size > 20:
        size -= 4
    return text_img(s, kind, size, color)


def segs_img(segs, kind, size):
    """One line made of (text, color) pieces."""
    f = F(kind, size)
    asc, desc = f.getmetrics()
    w = math.ceil(sum(f.getlength(s) for s, _ in segs)) + 6
    im = Image.new("RGBA", (w, asc + desc + 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x = 0.0
    for s, c in segs:
        d.text((x, 0), s, font=f, fill=rgba(c))
        x += f.getlength(s)
    return im


# ---------------------------------------------------------------- shapes
def ss_canvas(w, h, ss):
    im = Image.new("RGBA", (int(w * ss), int(h * ss)), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def rrect(w, h, r, fill=None, outline=None, width=0, ss=2):
    w, h = int(w), int(h)
    im, d = ss_canvas(w, h, ss)
    d.rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=int(r * ss),
                        fill=fill, outline=outline, width=int(width * ss))
    return im.resize((w, h), Image.LANCZOS)


def group(parts):
    """Merge (img, x, y) parts into one transparent image."""
    w = max(int(x) + im.width for im, x, y in parts)
    h = max(int(y) + im.height for im, x, y in parts)
    g = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for im, x, y in parts:
        g.alpha_composite(im, (int(x), int(y)))
    return g


def shadow(w, h, r, blur=36, alpha=140, m=70):
    sc = 4
    small = Image.new("L", ((w + 2 * m) // sc, (h + 2 * m) // sc), 0)
    ImageDraw.Draw(small).rounded_rectangle(
        [m // sc, m // sc, (m + w) // sc, (m + h) // sc], radius=max(1, r // sc), fill=alpha)
    small = small.filter(ImageFilter.GaussianBlur(blur / sc))
    a = small.resize((w + 2 * m, h + 2 * m), Image.BILINEAR)
    out = Image.new("RGBA", a.size, (0, 0, 0, 0))
    out.putalpha(a)
    return out


class Card:
    """A rounded panel with a soft shadow. put() coordinates are body-relative."""

    def __init__(self, w, h, fill=None, outline=None, r=36, ow=3, fill_a=238, shadow_on=True):
        self.w, self.h = int(w), int(h)
        self.m = 70 if shadow_on else 0
        self.im = Image.new("RGBA", (self.w + 2 * self.m, self.h + 2 * self.m), (0, 0, 0, 0))
        if shadow_on:
            self.im.alpha_composite(shadow(self.w, self.h, r, m=self.m), (0, 16))
        body = rrect(self.w, self.h, r, fill=rgba(fill or COL["panel"], fill_a),
                     outline=rgba(outline or COL["line"]), width=ow)
        self.im.alpha_composite(body, (self.m, self.m))

    def put(self, img, x, y):
        self.im.alpha_composite(img, (self.m + int(round(x)), self.m + int(round(y))))
        return img


def arrow_img(length, color, width=9, head=30, a=255):
    ss = 3
    h = head * 2
    im, d = ss_canvas(length, h, ss)
    cy, L, hs = h * ss / 2, length * ss, head * ss
    d.line([(0, cy), (L - hs, cy)], fill=rgba(color, a), width=int(width * ss))
    d.polygon([(L - hs * 1.25, cy - hs * 0.8), (L, cy), (L - hs * 1.25, cy + hs * 0.8)], fill=rgba(color, a))
    return im.resize((length, h), Image.LANCZOS)


def dot_img(color, d=24):
    im, dr = ss_canvas(d, d, 4)
    dr.ellipse([0, 0, d * 4 - 1, d * 4 - 1], fill=rgba(color))
    return im.resize((d, d), Image.LANCZOS)


def circle_num(n, color, d=84, size=None, fill_a=40):
    size = size or int(d * 0.48)
    im, dr = ss_canvas(d, d, 3)
    dr.ellipse([6, 6, d * 3 - 7, d * 3 - 7], fill=rgba(color, fill_a), outline=rgba(color), width=12)
    im = im.resize((d, d), Image.LANCZOS)
    t = text_img(str(n), "bold", size, COL["text"])
    im.alpha_composite(t, (int(round((d - t.width) / 2 + 2)), int(round(d / 2 - cap_off(F("bold", size), size)))))
    return im


def _rline(dr, pts, c, lw):
    dr.line(pts, fill=c, width=int(lw), joint="curve")
    for x, y in (pts[0], pts[-1]):
        dr.ellipse([x - lw / 2, y - lw / 2, x + lw / 2, y + lw / 2], fill=c)


def icon(kind, color, d=110, round_=False):
    ss = 3
    im, dr = ss_canvas(d, d, ss)
    S = d * ss
    if round_:
        dr.ellipse([3, 3, S - 4, S - 4], fill=rgba(color, 40), outline=rgba(color), width=4 * ss)
    else:
        dr.rounded_rectangle([3, 3, S - 4, S - 4], radius=int(S * 0.28), fill=rgba(color, 40),
                             outline=rgba(color), width=4 * ss)
    c, lw = rgba(color), S * 0.075
    if kind == "check":
        _rline(dr, [(S * .29, S * .52), (S * .44, S * .67), (S * .72, S * .36)], c, lw)
    elif kind == "cross":
        _rline(dr, [(S * .34, S * .34), (S * .66, S * .66)], c, lw)
        _rline(dr, [(S * .66, S * .34), (S * .34, S * .66)], c, lw)
    elif kind == "pause":
        r = int(S * .03)
        dr.rounded_rectangle([S * .34, S * .29, S * .45, S * .71], radius=r, fill=c)
        dr.rounded_rectangle([S * .55, S * .29, S * .66, S * .71], radius=r, fill=c)
    elif kind == "ring":
        dr.ellipse([S * .28, S * .28, S * .72, S * .72], outline=c, width=int(lw))
        dr.ellipse([S * .44, S * .44, S * .56, S * .56], fill=c)
    elif kind == "lines":
        for yy in (.38, .5, .62):
            _rline(dr, [(S * .3, S * yy), (S * .7, S * yy)], c, lw * 0.8)
    return im.resize((d, d), Image.LANCZOS)


def pill(s, kind, size, fg, bg, bg_a=255, outline=None, padx=None, h=None, track=0):
    f = F(kind, size)
    t = text_img(s, kind, size, fg, track=track)
    padx = int(size * 0.85) if padx is None else padx
    h = h or int(size * 2.1)
    im = rrect(t.width + 2 * padx, h, h / 2, fill=rgba(bg, bg_a),
               outline=rgba(outline) if outline else None, width=4 if outline else 0)
    im.alpha_composite(t, (padx, int(round(h / 2 - cap_off(f, size)))))
    return im


def code_box(s, w, size=44, color=None):
    h = int(size * 2.2)
    im = rrect(w, h, 18, fill=rgba(COL["code"]), outline=rgba(COL["line"]), width=3)
    t = text_img(s, "mono", size, color or COL["teal"])
    im.alpha_composite(t, (int(size * 0.7), int(round(h / 2 - cap_off(F("mono", size), size)))))
    return im
