"""Overlay API the EDL calls: title, lower third, number, before/after, code callout, diagram, captions.

Each overlay is a function (tl, start, end, **params) that puts timed elements
on a Timeline. Sizes are the mock's 4K values, scaled by width / 3840, so the
same spec renders at 1080p for previews. Look and motion come from the mock.
"""
from .prims import COL, F, Card, arrow_img, dot_img, fit_text, rgba, rrect, segs_img, text_img


def _color(name, default="teal"):
    c = name or default
    if c not in COL:
        raise ValueError(f"unknown colour {c!r}; one of {sorted(COL)}")
    return COL[c]


def _k(tl):
    return tl.w / 3840


def title_card(tl, start, end, title, kicker="", subtitle="", accent="teal"):
    """Full-frame title: kicker, big title, accent rule, subtitle (scene 1 of the mock)."""
    k, c = _k(tl), _color(accent)
    s = lambda v: int(round(v * k))  # noqa: E731
    mx = s(240)
    sc = tl.scene(start, end)
    y = s(760)
    if kicker:
        sc.add(text_img(kicker, "semibold", s(58), c, track=12 * k), mx, y, 0.3)
    t = sc.add(fit_text(title, "black", s(210), COL["text"], tl.w - 2 * mx), mx - s(10), y + s(80), 0.6, dur=0.9)
    sc.add(rrect(s(460), s(18), 9 * k, fill=rgba(c)), mx, y + s(80) + t.height + s(24), 1.3, anim="wipe", dur=0.8)
    if subtitle:
        sc.add(text_img(subtitle, "regular", s(78), COL["muted"], max_w=tl.w - 2 * mx),
               mx, y + s(80) + t.height + s(100), 1.7)
    return sc


def lower_third(tl, start, end, name, role="", accent="teal", side="left"):
    """Name and role on a card in the lower third, for use over camera footage."""
    if side not in ("left", "right"):
        raise ValueError("side must be left or right")
    k, c = _k(tl), _color(accent)
    s = lambda v: int(round(v * k))  # noqa: E731
    mw = int(tl.w * 0.42)
    nm = text_img(name, "bold", s(84), COL["text"], max_w=mw, lh=1.2)
    rl = text_img(role, "regular", s(54), COL["muted"], max_w=mw, lh=1.25) if role else None
    pad, bar = s(64), s(16)
    cw = max(nm.width, rl.width if rl else 0) + 2 * pad + bar + s(28)
    ch = pad * 2 + nm.height + ((rl.height + s(8)) if rl else 0)
    card = Card(cw, ch, r=28 * k, ow=max(1, s(3)))
    card.put(rrect(bar, ch - 2 * s(40), bar / 2, fill=rgba(c)), s(40), s(40))
    card.put(nm, s(40) + bar + s(36), pad - s(6))
    if rl:
        card.put(rl, s(40) + bar + s(36), pad + nm.height + s(2))
    x = s(240) if side == "left" else tl.w - s(240) - cw
    y = tl.h - s(240) - ch
    sc = tl.scene(start, end)
    sc.card(card, x, y, 0.0, anim="left" if side == "left" else "up", dur=0.6)
    return sc


def number_card(tl, start, end, figure, caption, kicker="", note="", accent="teal"):
    """One big figure with a caption: "81 / 81" over "attack runs blocked"; note is small print."""
    k, c = _k(tl), _color(accent)
    s = lambda v: int(round(v * k))  # noqa: E731
    mx = s(240)
    sc = tl.scene(start, end)
    y = s(560)
    if kicker:
        sc.add(text_img(kicker, "semibold", s(58), c, track=12 * k), mx, y, 0.2)
    fig = sc.add(fit_text(figure, "black", s(400), c, tl.w - 2 * mx), mx - s(16), y + s(70), 0.45, dur=0.9)
    sc.add(text_img(caption, "bold", s(104), COL["text"], max_w=tl.w - 2 * mx, lh=1.2),
           mx, y + s(70) + fig.height + s(10), 1.0)
    if note:
        sc.add(text_img(note, "semibold", s(44), COL["dim"], max_w=tl.w - 2 * mx), mx, tl.h - s(190), 1.4,
               anim="fade", dur=0.4)
    return sc


GOOD = {"BLOCK", "BLOCKED", "PASS", "PASSED", "OK", "DENY", "DENIED", "SAFE", "0 FAILED"}
BAD = {"ALLOW", "ALLOWED", "FAIL", "FAILED", "LEAK", "LEAKED", "OPEN", "UNSAFE"}


def _verdict_color(v):
    u = v.strip().upper()
    return COL["green"] if u in GOOD else COL["red"] if u in BAD else COL["text"]


def before_after(tl, start, end, title="", before=None, after=None, rows=None, before_label="Before",
                 after_label="After", show="both", note="", accent="teal"):
    """Before and after: two values side by side, or a small table of rows.

    before/after: {"value": "121 cases, 16 failed", "sub": "..."}.
    rows: [{"label": "Route A", "before": "ALLOW", "after": "BLOCK"}], 1 to 6;
    ALLOW/FAIL/LEAK show red, BLOCK/PASS/OK green. show="before" draws only
    the before side in the same place, for a reveal on the next card.
    """
    if (rows is None) == (before is None or after is None):
        raise ValueError("before_after needs before and after, or rows")
    if show not in ("both", "before"):
        raise ValueError("show must be both or before")
    k, c = _k(tl), _color(accent)
    s = lambda v: int(round(v * k))  # noqa: E731
    mx = s(240)
    sc = tl.scene(start, end)
    top = s(300)
    if title:
        t = sc.add(fit_text(title, "bold", s(112), COL["text"], tl.w - 2 * mx), mx - s(4), top, 0.2)
        top += t.height + s(90)
    else:
        top += s(200)
    both = show == "both"
    if rows is None:
        for side in (before, after):
            if not isinstance(side, dict) or not isinstance(side.get("value"), str):
                raise ValueError("before and after need a value")
        gap = s(260)
        cw = (tl.w - 2 * mx - gap) // 2
        chh = s(820)
        for j, (lab, side, col) in enumerate(((before_label, before, COL["red"]), (after_label, after, c))):
            if j == 1 and not both:
                break
            card = Card(cw, chh, outline=col, r=40 * k, ow=max(1, s(4)))
            card.put(text_img(lab.upper(), "semibold", s(54), col, track=10 * k), s(80), s(80))
            v = card.put(text_img(side["value"], "black", s(150), COL["text"], max_w=cw - s(160), lh=1.1),
                         s(80), s(190))
            if side.get("sub"):
                card.put(text_img(side["sub"], "regular", s(58), COL["muted"], max_w=cw - s(160)),
                         s(80), s(190) + v.height + s(30))
            sc.card(card, mx + j * (cw + gap), top, 0.5 + j * 0.9)
        if both:
            a = arrow_img(gap - s(80), COL["dim"], width=max(1, s(10)), head=max(2, s(34)))
            sc.add(a, mx + cw + s(40), top + chh // 2 - a.height // 2, 1.1, anim="wipe", dur=0.45)
    else:
        if not 1 <= len(rows) <= 6:
            raise ValueError("rows must be 1 to 6")
        for j, r in enumerate(rows):
            if set(r) != {"label", "before", "after"} or not all(isinstance(r[x], str) for x in r):
                raise ValueError(f"rows[{j}] needs label, before and after strings")
        tw = tl.w - 2 * mx
        rh = s(170)
        lab_w = int(tw * 0.46)
        col_w = (tw - lab_w) // 2
        size = s(76)
        head_y = top
        sc.add(text_img(before_label.upper(), "semibold", s(50), COL["dim"], track=10 * k), mx + lab_w, head_y, 0.3)
        if both:
            sc.add(text_img(after_label.upper(), "semibold", s(50), c, track=10 * k), mx + lab_w + col_w, head_y,
                   0.3)
        y0 = head_y + s(110)
        for j, r in enumerate(rows):
            y = y0 + j * rh
            t0 = 0.6 + j * 0.5
            sc.add(rrect(tw, max(1, s(2)), 1, fill=rgba(COL["line"])), mx, y, t0, anim="wipe", dur=0.4)
            sc.add(fit_text(r["label"], "semibold", size, COL["text"], lab_w - s(40)), mx, y + s(40), t0)
            sc.add(fit_text(r["before"], "bold", size, _verdict_color(r["before"]), col_w - s(40)),
                   mx + lab_w, y + s(40), t0 + 0.15)
            if both:
                sc.add(fit_text(r["after"], "bold", size, _verdict_color(r["after"]), col_w - s(40)),
                       mx + lab_w + col_w, y + s(40), t0 + 0.6 + 0.2 * len(rows), anim="fade", dur=0.4)
    if note:
        sc.add(text_img(note, "semibold", s(44), COL["dim"], max_w=tl.w - 2 * mx), mx, tl.h - s(190), 1.4,
               anim="fade", dur=0.4)
    return sc


def _code_segs(line):
    if line.startswith("$ "):
        return [("$ ", COL["green"]), (line[2:], COL["text"])]
    if line.lstrip().startswith("#"):
        return [(line, COL["dim"])]
    if line.lstrip().startswith(("OK", "PASS", "INF")):
        return [(line, COL["green"])]
    if line.lstrip().startswith(("ERR", "FAIL", "WARN")):
        return [(line, COL["red"])]
    return [(line, COL["text"])]


def code_callout(tl, start, end, lines, title="terminal", caption="", side="right", step=0.6):
    """A terminal card whose lines appear one by one (scene 6 of the mock).

    `$ ` lines type in with a wipe; `#` lines are dim; OK/PASS green; ERR/FAIL red.
    """
    if not lines:
        raise ValueError("code_callout needs at least one line")
    k = _k(tl)
    s = lambda v: int(round(v * k))  # noqa: E731
    size = s(48)
    lh = s(82)
    tw = max(s(1520), max(int(F("mono", size).getlength(ln)) for ln in lines) + s(112))
    tw = min(tw, tl.w - 2 * s(240))
    th = s(150) + lh * len(lines) + s(60)
    term = Card(tw, th, fill=COL["code"], fill_a=245, r=36 * k, ow=max(1, s(3)))
    for j, c in enumerate((COL["red"], COL["amber"], COL["green"])):
        term.put(dot_img(c, s(26)), s(44) + j * s(46), s(40))
    lab = text_img(title, "mono", s(38), COL["dim"])
    term.put(lab, (tw - lab.width) // 2, s(30))
    term.put(rrect(tw, max(1, s(2)), 1, fill=rgba(COL["line"])), 0, s(100))
    x = tl.w - s(240) - tw if side == "right" else s(240)
    y = (tl.h - th) // 2 - s(60)
    sc = tl.scene(start, end)
    sc.card(term, x, y, 0.0)
    for j, ln in enumerate(lines):
        anim = "wipe" if ln.startswith("$ ") else "fade"
        sc.add(segs_img(_code_segs(ln), "mono", size), x + s(56), y + s(150) + j * lh, 0.8 + j * step,
               anim=anim, dur=0.6 if anim == "wipe" else 0.3)
    if caption:
        cap = text_img(caption, "semibold", s(62), COL["text"], max_w=x - 2 * s(240) if side == "right" else
                       tl.w - (x + tw) - 2 * s(240))
        cx = s(240) if side == "right" else x + tw + s(240)
        sc.add(cap, cx, y + s(150), 0.4)
    return sc


def diagram(tl, start, end, nodes, heading="", kicker="", accent="blue", step=0.6):
    """A row of 2-6 node cards joined by arrows (scene 3 of the mock).

    nodes: [{"label": str, "sub": str, "color": name}].
    """
    if not 2 <= len(nodes) <= 6:
        raise ValueError("diagram needs 2 to 6 nodes")
    k, ac = _k(tl), _color(accent)
    s = lambda v: int(round(v * k))  # noqa: E731
    mx = s(240)
    sc = tl.scene(start, end)
    if kicker:
        sc.add(text_img(kicker, "semibold", s(50), ac, track=10 * k), mx, s(190), 0.15)
    if heading:
        sc.add(fit_text(heading, "bold", s(112), COL["text"], tl.w - 2 * mx), mx - s(4), s(262), 0.4)
    n = len(nodes)
    gap = s(108)
    nw = min(s(572), (tl.w - 2 * mx - (n - 1) * gap) // n)
    nh = s(360)
    y0 = s(780)
    x0 = (tl.w - (n * nw + (n - 1) * gap)) // 2
    for i, node in enumerate(nodes):
        unknown = set(node) - {"label", "sub", "color"}
        if unknown or "label" not in node:
            raise ValueError(f"diagram node {i}: needs label; unknown keys {sorted(unknown)}")
        c = _color(node.get("color"), accent)
        card = Card(nw, nh, outline=c, r=36 * k, ow=max(1, s(4)))
        card.put(rrect(s(90), s(10), 5 * k, fill=rgba(c)), s(60), s(62))
        tt = card.put(fit_text(node["label"], "bold", s(72), COL["text"], nw - s(120)), s(60), s(104))
        if node.get("sub"):
            card.put(text_img(node["sub"], "regular", s(44), COL["muted"], max_w=nw - s(120), lh=1.3),
                     s(60), s(104) + tt.height + s(6))
        sc.card(card, x0 + i * (nw + gap), y0, 0.8 + i * step)
        if i < n - 1:
            a = arrow_img(gap - s(28), COL["dim"], width=max(1, s(9)), head=max(2, s(30)))
            sc.add(a, x0 + i * (nw + gap) + nw + s(14), y0 + nh // 2 - a.height // 2, 1.2 + i * step,
                   anim="wipe", dur=0.45)
    return sc


def captions(tl, start, end, segments, size=64):
    """Burned-in captions: one centred line per segment, times relative to start.

    segments: [{"start": s, "end": s, "text": str}].
    """
    k = _k(tl)
    s = lambda v: int(round(v * k))  # noqa: E731
    for i, seg in enumerate(segments):
        if set(seg) - {"start", "end", "text"} or not seg.get("text"):
            raise ValueError(f"caption {i}: needs start, end, text only")
        a, b = start + float(seg["start"]), start + float(seg["end"])
        if not start <= a < b <= end:
            raise ValueError(f"caption {i}: {seg['start']}-{seg['end']} is outside the overlay")
        t = text_img(seg["text"], "semibold", s(size), COL["white"], max_w=tl.w - 2 * s(480), align="center")
        pad = s(36)
        box = rrect(t.width + 2 * pad, t.height + pad, s(18), fill=(8, 11, 22, 190))
        box.alpha_composite(t, (pad, pad // 2))
        sc = tl.scene(a, b, fo=0.15)
        sc.add(box, (tl.w - box.width) // 2, tl.h - s(200) - box.height, 0.0, anim="fade", dur=0.15)
    return None


TYPES = {
    "title_card": title_card,
    "lower_third": lower_third,
    "number_card": number_card,
    "before_after": before_after,
    "code_callout": code_callout,
    "diagram": diagram,
    "captions": captions,
}
