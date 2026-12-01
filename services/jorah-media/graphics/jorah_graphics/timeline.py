"""Timeline, compositing and colour conversion, from the approved mock.

The mock kept its elements in module globals and relied on fork(). Here a
Timeline object holds them, so a spec can be rebuilt in any worker process
(macOS spawns) and two timelines can live side by side in tests.
"""
import math

import numpy as np
from PIL import Image

from .prims import COL, rrect, text_img

# With fit_build, every element is fully built by this share of its scene window.
FIT_SHARE = 0.55


class El:
    __slots__ = ("img", "x", "y", "t0", "t1", "anim", "dur", "fo")

    def __init__(self, img, x, y, t0, t1, anim, dur, fo):
        self.img, self.x, self.y = img, int(round(x)), int(round(y))
        self.t0, self.t1, self.anim, self.dur, self.fo = t0, t1, anim, dur, fo


class Scene:
    """A time window [a, b) on a timeline; add() times are relative to a."""

    def __init__(self, tl, a, b, fo=0.45):
        self.tl, self.a, self.b, self.fo = tl, a, b, fo

    def add(self, img, x, y, t, anim="up", dur=0.7):
        self.tl.els.append(El(img, x, y, self.a + t, self.b, anim, dur, self.fo))
        return img

    def card(self, card, x, y, t, **kw):
        return self.add(card.im, x - card.m, y - card.m, t, **kw)


def clamp(v):
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def ease_out(p):
    return 1 - (1 - p) ** 3


def ease_io(p):
    return p * p * (3 - 2 * p)


def el_state(e, t):
    if t < e.t0 or t >= e.t1:
        return None
    a = ease_out(clamp((t - e.t0) / e.dur))
    b = ease_io(clamp((e.t1 - t) / e.fo))
    dx = dy = 0
    op, wipe = a * b, 1.0
    if e.anim == "up":
        dy = round((1 - a) * 46)
    elif e.anim == "left":
        dx = round(-(1 - a) * 70)
    elif e.anim == "wipe":
        op, wipe = b, a
    q = int(round(op * 255))
    if q <= 0:
        return None
    wp = e.img.width if wipe >= 1 else max(1, int(round(wipe * e.img.width)))
    return (q, e.x + dx, e.y + dy, wp)


_LUTS = {}


def lut(q):
    if q not in _LUTS:
        _LUTS[q] = [v * q // 255 for v in range(256)]
    return _LUTS[q]


class Timeline:
    def __init__(self, w=3840, h=2160, fps=30, duration=10.0, bg=None, fit_build=False):
        self.w, self.h, self.fps, self.duration = w, h, fps, float(duration)
        self.fit_build = bool(fit_build)  # spec.build calls fit() after each overlay
        self.els = []
        self.bg = bg if bg is not None else Image.new("RGBA", (w, h), (0, 0, 0, 0))

    @property
    def frames(self):
        return int(round(self.duration * self.fps))

    def fit(self, first, a, b):
        """Squeeze the build-ins of els[first:] (one overlay on [a, b)) into the first FIT_SHARE of it.

        One factor for the whole overlay, so the order and rhythm of its reveals stay the same.
        """
        new = self.els[first:]
        if not new:
            return
        end = max(e.t0 + e.dur for e in new) - a
        cap = FIT_SHARE * (b - a)
        if end <= cap:
            return
        f = cap / end
        for e in new:
            e.t0, e.dur = a + (e.t0 - a) * f, e.dur * f

    def scene(self, a, b, fo=0.45):
        return Scene(self, a, b, fo)

    def frame_key(self, t):
        out = []
        for i, e in enumerate(self.els):
            st = el_state(e, t)
            if st is not None:
                out.append((i,) + st)
        return tuple(out)

    def compose(self, key):
        fr = self.bg.copy()
        W, H = self.w, self.h
        for i, q, x, y, wp in key:
            src = self.els[i].img
            im = src if wp >= src.width else src.crop((0, 0, wp, src.height))
            if q < 255:
                im = im.copy() if im is src else im
                im.putalpha(im.getchannel("A").point(lut(q)))
            if x < 0 or y < 0:
                im = im.crop((max(0, -x), max(0, -y), im.width, im.height))
                x, y = max(0, x), max(0, y)
            if x >= W or y >= H or im.width == 0 or im.height == 0:
                continue
            fr.alpha_composite(im, (x, y))
        return fr

    def frame(self, i):
        return self.compose(self.frame_key(i / self.fps))

    def runs(self, n=None):
        """[key, count] runs of identical consecutive frames (the mock's speed trick)."""
        out = []
        for i in range(self.frames if n is None else n):
            k = self.frame_key(i / self.fps)
            if out and out[-1][0] == k:
                out[-1][1] += 1
            else:
                out.append([k, 1])
        return out


# ---------------------------------------------------------------- colour
KY = np.array([0.2126, 0.7152, 0.0722], np.float32) * (219 / 255)
KB = np.array([-0.114572, -0.385428, 0.5], np.float32) * (224 / 255)
KR = np.array([0.5, -0.454153, -0.045847], np.float32) * (224 / 255)


def to_yuv420(fr):
    """RGBA or RGB frame -> BT.709 limited-range yuv420p bytes."""
    a = np.asarray(fr)[..., :3].astype(np.float32)
    H, W = a.shape[:2]
    y = a @ KY + 16.5
    s = a.reshape(H // 2, 2, W // 2, 2, 3).mean(axis=(1, 3))
    u = s @ KB + 128.5
    v = s @ KR + 128.5
    return b"".join(np.clip(p, 0, 255).astype(np.uint8).tobytes() for p in (y, u, v))


def from_yuv420(buf, w, h):
    """BT.709 limited-range yuv420p bytes -> RGB uint8 array (for frame tests)."""
    b = np.frombuffer(buf, np.uint8)
    n = w * h
    y = b[:n].reshape(h, w).astype(np.float32)
    u = b[n:n + n // 4].reshape(h // 2, w // 2).astype(np.float32)
    v = b[n + n // 4:n + n // 2].reshape(h // 2, w // 2).astype(np.float32)
    u = u.repeat(2, 0).repeat(2, 1) - 128
    v = v.repeat(2, 0).repeat(2, 1) - 128
    yy = (y - 16) * (255 / 219)
    cb, cr = u * (255 / 224), v * (255 / 224)
    r = yy + 1.5748 * cr
    g = yy - 0.187324 * cb - 0.468124 * cr
    bb = yy + 1.8556 * cb
    return np.clip(np.stack([r, g, bb], -1) + 0.5, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- backgrounds
def studio_bg(w, h, footer_left="", footer_right="", mx=240):
    """The mock's dark gradient with glows, dot grid and fixed-seed grain."""
    rng = np.random.default_rng(7)
    yv = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    xv = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    c0, c1 = (np.array(COL[k], np.float32) for k in ("bg0", "bg1"))
    mix = (yv * 0.7 + xv * 0.3)[..., None]
    img = c0 + (c1 - c0) * mix
    k = w / 3840

    def glow(cx, cy, r, col, s):
        d2 = ((xv * w - cx) ** 2 + (yv * h - cy) ** 2) / (2 * r * r)
        return np.exp(-d2)[..., None] * (np.array(col, np.float32) * s)

    img += glow(w * 0.9, h * 0.02, 1500 * k, COL["teal"], 0.10)
    img += glow(w * 0.04, h * 1.0, 1400 * k, COL["violet"], 0.09)
    step = max(8, int(round(96 * k)))
    gx = (np.arange(w) % step - step // 2).astype(np.float32)[None, :]
    gy = (np.arange(h) % step - step // 2).astype(np.float32)[:, None]
    dots = np.clip(3.2 * k - np.sqrt(gx * gx + gy * gy), 0, 1) * 0.05
    img += dots[..., None] * (np.array(COL["text"], np.float32) - img)
    img += (rng.random((h, w, 1), dtype=np.float32) - rng.random((h, w, 1), dtype=np.float32)) * 1.2
    bg = Image.fromarray(np.clip(img + 0.5, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    if footer_left or footer_right:
        m = int(mx * k)
        bg.alpha_composite(rrect(w - 2 * m, max(1, math.ceil(2 * k)), 1, fill=(255, 255, 255, 22)),
                           (m, h - int(190 * k)))
        size = max(10, int(36 * k))
        if footer_left:
            bg.alpha_composite(text_img(footer_left, "semibold", size, COL["dim"], track=7 * k),
                               (m, h - int(150 * k)))
        if footer_right:
            r = text_img(footer_right, "semibold", size, COL["dim"], track=7 * k)
            bg.alpha_composite(r, (w - m - r.width, h - int(150 * k)))
    return bg
