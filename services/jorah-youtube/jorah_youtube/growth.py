"""Monthly growth notes (issue #34, ADR 0013 point 8).

Built only from the stored per-video reports. Every claim carries one tag:
- [verified: channel data]  a number from the channel's own reports, computed here;
- [verified: <YouTube Help link>]  a paraphrase of a creator doc in DOCS, each read on the date shown;
- [inference]  Jorah's guess from the data, never stated as fact.
The notes end with exactly 3 things to try in the next video. Nobody outside YouTube knows the
algorithm, so nothing here comes from growth-hack posts. With too little data a section says
unknown instead of guessing a number.
"""
import re
import statistics

DATA = "[verified: channel data]"
INFER = "[inference]"
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
BEST = ("28d", "7d", "48h")

# Paraphrases of YouTube's own creator docs, each page read on 2026-11-29 (issue #34). Add a claim
# only after reading its page; the tag carries the link so Adam can check it.
DOCS = {
    "intro": ("YouTube's Intro moment is the share still watching after the first 30 seconds; a high one can mean the opening matched "
              "what the title and thumbnail promised.", "https://support.google.com/youtube/answer/9314415"),
    "dips": ("A dip in the retention curve means viewers abandoned or skipped that part; a gradual decline means they lost interest "
             "over time.", "https://support.google.com/youtube/answer/9314415"),
    "lag": ("Audience retention data typically takes 1-2 days to process.", "https://support.google.com/youtube/answer/9314415"),
    "ctr": ("Judge click-through rate only after a substantial number of impressions; a difference may come from traffic sources "
            "rather than the title or thumbnail.", "https://support.google.com/youtube/answer/7628154"),
    "titles": ("Titles should be accurate and short, with the most important words first; a title that doesn't match the video can "
               "make viewers stop watching.", "https://support.google.com/youtube/answer/12340300"),
    "recs": ("YouTube's recommendations rank videos by how well they interested and satisfied similar viewers; the system finds "
             "videos for viewers rather than promoting them.", "https://support.google.com/youtube/answer/141805"),
}


def doc(key):
    text, link = DOCS[key]
    return {"text": text, "tag": f"[verified: {link}]"}


def claim(text, tag):
    return {"text": text, "tag": tag}


def _pct(v):
    return "unknown" if v is None else f"{v * 100:.0f}%"


def _ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    for rank, i in enumerate(order):
        r[i] = float(rank)
    return r


def spearman(xs, ys):
    """Rank correlation of paired known values; None with fewer than 3 pairs or no spread."""
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 3:
        return None
    rx, ry = _ranks([p[0] for p in pairs]), _ranks([p[1] for p in pairs])
    try:
        return round(statistics.correlation(rx, ry), 3)
    except statistics.StatisticsError:
        return None


def best_reports(reports, month):
    """Per video published in or before `month`, its most mature report."""
    by_video = {}
    for r in reports:
        pub = (r.get("video") or {}).get("published") or ""
        if pub[:7] > month or r.get("milestone") not in BEST:
            continue
        cur = by_video.get(r["video_id"])
        if cur is None or BEST.index(r["milestone"]) < BEST.index(cur["milestone"]):
            by_video[r["video_id"]] = r
    return list(by_video.values())


def build(reports, month, today):
    if not MONTH.match(str(month)):
        raise ValueError("month is YYYY-MM")
    reps = best_reports(reports, month)
    this_month = [r for r in reps if ((r.get("video") or {}).get("published") or "")[:7] == month]
    findings, docs, guesses, tries = [], [], [], []
    unknown = []

    if not reps:
        unknown.append("every channel number: no per-video report is stored yet")
        docs += [doc("recs"), doc("intro"), doc("ctr")]
        tries = [
            claim("Watch the first 30 seconds of the next video against its title and thumbnail: does the opening deliver what they promise?", f"[inference] from {doc('intro')['tag']}"),
            claim("Link the next video's EDL (jorah-youtube link) so its 48 h report can show which segment lost viewers.", INFER),
            claim("Keep the next title accurate and short, the most important words first.", f"[inference] from {doc('titles')['tag']}"),
        ]
        return _out(month, today, reps, this_month, findings, docs, guesses, tries, unknown)

    for r in sorted(this_month, key=lambda r: r["video"].get("published") or ""):
        m, b = r["metrics"], r["baseline"]
        title = r["video"].get("title") or r["video_id"]
        ratio = b["views"]["ratio"]
        vs = f", {ratio:.2f}× the channel median" if ratio is not None else ", channel median unknown"
        findings.append(claim(f"\"{title}\" at {r['milestone']}: {m['views'] if m['views'] is not None else 'unknown'} views{vs}; "
                              f"{m['avg_percentage_viewed'] if m['avg_percentage_viewed'] is not None else 'unknown'}% viewed on average.", DATA))
        ctr, imp = m.get("impressions_ctr"), m.get("impressions")
        if ctr is not None:
            med = (b.get("impressions_ctr") or {}).get("channel_median")
            findings.append(claim(f"\"{title}\" at {r['milestone']}: {imp:,} thumbnail impressions, {ctr * 100:.1f}% click-through rate"
                                  + (f" (channel median {med * 100:.1f}%)." if med is not None else " (channel median unknown)."), DATA))
        ret = r["retention"]
        if ret["status"] == "ok":
            findings.append(claim(f"\"{title}\": {_pct(ret['at_30s'])} still watching at 0:30.", DATA))
            if ret["segments_status"] == "ok" and ret["biggest_drops"]:
                seg = next(s for s in ret["segments"] if s["id"] == ret["biggest_drops"][0])
                findings.append(claim(f"\"{title}\": the biggest drop was {seg['beat'] or seg['id']} ({_pct(seg['lost'])} of viewers left "
                                      f"between {seg['start_s']:.0f} s and {seg['end_s']:.0f} s).", DATA))
        else:
            unknown.append(f"retention of \"{title}\"")
    if not this_month:
        unknown.append(f"no video published in {month} has a report yet")

    # Channel-wide, over every video's most mature report.
    intros = [r["retention"]["at_30s"] if r["retention"]["status"] == "ok" else None for r in reps]
    views = [r["metrics"]["views"] for r in reps]
    known_intros = [x for x in intros if x is not None]
    if known_intros:
        findings.append(claim(f"Median still watching at 0:30 over {len(known_intros)} video(s): {_pct(statistics.median(known_intros))}.", DATA))
    rho = spearman(intros, views)
    if rho is not None:
        findings.append(claim(f"Rank correlation between still watching at 0:30 and views over {sum(1 for a, b in zip(intros, views) if a is not None and b is not None)} videos: {rho}.", DATA))
        if rho >= 0.5:
            guesses.append(claim("On this channel, videos that keep more viewers through the first 30 seconds tend to get more views; a stronger opening is the most promising lever.", INFER))
        elif rho <= -0.5:
            guesses.append(claim("On this channel, a better first 30 seconds hasn't gone with more views so far; topic or packaging may matter more right now.", INFER))
    else:
        unknown.append("whether the opening goes with views (fewer than 3 videos with both numbers)")

    sources = {}
    for r in reps:
        for s in (r["traffic"].get("sources") or []) if r["traffic"]["status"] == "ok" else []:
            if s.get("views") is not None:
                sources[s["source"]] = sources.get(s["source"], 0) + s["views"]
    total = sum(sources.values())
    top = max(sources, key=sources.get) if total else None
    if top:
        findings.append(claim(f"Top traffic source over these videos: {top}, {sources[top] / total * 100:.0f}% of views.", DATA))
    else:
        unknown.append("traffic sources")

    drops = [next(s for s in r["retention"]["segments"] if s["id"] == r["retention"]["biggest_drops"][0])
             for r in reps if r["retention"]["status"] == "ok" and r["retention"]["segments_status"] == "ok" and r["retention"]["biggest_drops"]]
    early = [d for d in drops if d["start_s"] < 60]

    docs.append(doc("recs"))
    docs.append(doc("ctr"))
    if known_intros:
        docs.append(doc("intro"))
    if drops:
        docs.append(doc("dips"))
    if any(len(r["title_and_thumbnail"]["title_history"]) > 1 for r in reps):
        docs.append(doc("titles"))
    if any(r.get("partial") for r in reps):
        docs.append(doc("lag"))
    ctrs = [r["metrics"].get("impressions_ctr") for r in reps]
    known_ctrs = [c for c in ctrs if c is not None]
    ctr_median = statistics.median(known_ctrs) if known_ctrs else None
    if known_ctrs:
        findings.append(claim(f"Median impressions click-through rate over {len(known_ctrs)} video(s): {ctr_median * 100:.1f}%.", DATA))
    else:
        unknown.append("impressions and click-through rate (no reach data for these videos yet), so titles and thumbnails can't be compared by CTR")
    # A clearly low CTR with enough impressions to mean something (Google: judge CTR only after many impressions).
    low_ctr = [r for r in reps if r["metrics"].get("impressions_ctr") is not None and (r["metrics"].get("impressions") or 0) >= 1000
               and len(known_ctrs) >= 2 and ctr_median and r["metrics"]["impressions_ctr"] <= 0.8 * ctr_median]

    # Three things to try, most grounded first.
    if low_ctr:
        r = min(low_ctr, key=lambda r: r["metrics"]["impressions_ctr"] / ctr_median)
        tries.append(claim(f"Rework the title or thumbnail of \"{r['video'].get('title') or r['video_id']}\": its click-through rate "
                           f"({r['metrics']['impressions_ctr'] * 100:.1f}%) is well below the channel median ({ctr_median * 100:.1f}%) "
                           f"over {r['metrics']['impressions']:,} impressions; traffic sources can explain part of it.", f"[inference] from {doc('ctr')['tag']}"))
    if early:
        tries.append(claim(f"Tighten the opening minute: in {len(early)} of {len(drops)} video(s) with a linked EDL, the biggest drop started before 1:00.", INFER))
    if drops:
        d = drops[0]
        tries.append(claim(f"Shorten or rework segments like {d['beat'] or d['id']}: it lost the most viewers in its video ({_pct(d['lost'])}).", INFER))
    if top == "YT_SEARCH":
        tries.append(claim("Search brings the most views: put the phrase people search for at the start of the next title.", f"[inference] from {doc('titles')['tag']}"))
    elif top == "SUBSCRIBER":
        tries.append(claim("Subscribers bring the most views: make the next video's first 30 seconds speak to people who already know Jorah.", INFER))
    elif top in ("RELATED_VIDEO", "YT_OTHER_PAGE"):
        tries.append(claim(f"{top} brings the most views: keep the next video's topic close to the best performer so it's suggested next to it.", INFER))
    fallback = [
        claim("Link the next video's EDL before its 48 h report, so the report can name the segment that lost viewers.", INFER),
        claim("Check the next video's opening against its title and thumbnail promise before export.", f"[inference] from {doc('intro')['tag']}"),
        claim("Keep the next title accurate and short, most important words first.", f"[inference] from {doc('titles')['tag']}"),
    ]
    for f in fallback:
        if len(tries) >= 3:
            break
        if f["text"] not in [t["text"] for t in tries]:
            tries.append(f)
    return _out(month, today, reps, this_month, findings, docs, guesses, tries[:3], unknown)


def _out(month, today, reps, this_month, findings, docs, guesses, tries, unknown):
    return {"v": 1, "month": month, "built_on": today.isoformat(), "videos_considered": len(reps), "videos_this_month": len(this_month),
            "findings": findings, "docs": docs, "inferences": guesses, "try_next": tries, "unknown": unknown}


def text(notes):
    out = [f"**Growth notes, {notes['month']}** ({notes['videos_this_month']} new video(s), {notes['videos_considered']} in all)", "", "What the channel's data shows:"]
    out += [f"- {c['text']} {c['tag']}" for c in notes["findings"]] or ["- Nothing yet: unknown."]
    out += ["", "What YouTube's creator docs say:"] + [f"- {c['text']} {c['tag']}" for c in notes["docs"]]
    if notes["inferences"]:
        out += ["", "Jorah's guesses:"] + [f"- {c['text']} {c['tag']}" for c in notes["inferences"]]
    if notes["unknown"]:
        out += ["", "Unknown: " + "; ".join(notes["unknown"]) + "."]
    out += ["", "Try in the next video:"] + [f"{n}. {c['text']} {c['tag']}" for n, c in enumerate(notes["try_next"], 1)]
    return "\n".join(out)
