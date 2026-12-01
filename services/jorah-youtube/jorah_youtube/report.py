"""Per-video reports at 48 h, 7 days and 28 days (issue #34, ADR 0013 point 8).

`build` is pure: it takes phase A's analytics and retention answers for the milestone's window, the
EDL segments linked to the video, its title history from the snapshots, and the same-milestone
reports of the channel's other videos, and returns one report. `fetch_and_build` does the two live
reads. Every number YouTube didn't give stays None and is listed under `unknown`; a comparison
with an unknown side is unknown; a median of no known values is unknown, never 0.
"""
import datetime as dt
import hashlib
import json
import re
import statistics
from fractions import Fraction

from . import reads

MILESTONES = {"48h": 2, "7d": 7, "28d": 28}
LAG_DAYS = 3  # YouTube Analytics lags about 2-3 days; a window ending later than this is partial
COMPARED = ("views", "watch_minutes", "avg_view_duration_s", "avg_percentage_viewed", "subscribers_gained")
REACH = ("impressions", "impressions_ctr")  # from the Reporting API's reach report (reach.py); ctr is a ratio
NO_REACH = {"status": "not_read", "impressions": None, "impressions_ctr": None,
            "reason": "the reach report wasn't read for this report"}
BEAT = re.compile(r"[^\w .,:;!?'()/&+-]", re.UNICODE)


def window(published, milestone):
    """Publish day to publish day + N days (Analytics is daily, in the channel's time zone)."""
    if milestone not in MILESTONES:
        raise ValueError("milestone is 48h, 7d or 28d")
    day = dt.date.fromisoformat(published[:10])
    return day.isoformat(), (day + dt.timedelta(days=MILESTONES[milestone])).isoformat()


def is_due(published, milestone, now):
    """Due once the milestone has passed. Before LAG_DAYS more, the report is marked partial."""
    if not published:
        return False
    try:
        pub = dt.datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return False
    return now >= pub + dt.timedelta(days=MILESTONES[milestone])


# --- EDL segments ---------------------------------------------------------------------------------

def edl_segments(edl):
    """jorah-roughcut's edit/edl.json → [{id, beat, start_s, end_s}] in output time. Only ids, beats
    and times are kept; the model's reasons stay in the render folder."""
    if not isinstance(edl, dict) or not isinstance(edl.get("segments"), list) or not edl["segments"]:
        raise ValueError("the EDL has no segments")
    try:
        fps = float(Fraction(str(edl["fps"])))
    except (KeyError, ValueError, ZeroDivisionError) as e:
        raise ValueError("the EDL has no valid fps") from e
    if fps <= 0:
        raise ValueError("the EDL has no valid fps")
    out, t = [], 0.0
    for n, seg in enumerate(edl["segments"][:400]):
        try:
            length = (float(seg["out_frame"]) - float(seg["in_frame"])) / fps
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError("an EDL segment has no in/out frame") from e
        if length <= 0:
            raise ValueError("an EDL segment has no length")
        beat = reads.clean(BEAT.sub("", str(seg.get("beat") or "")), 60)
        sid = seg.get("id") if isinstance(seg.get("id"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", seg["id"]) else f"s{n + 1:02d}"
        out.append({"id": sid, "beat": beat, "start_s": round(t, 3), "end_s": round(t + length, 3)})
        t += length
    return out


def edl_sha256(raw_bytes):
    return hashlib.sha256(raw_bytes).hexdigest()


# --- retention ------------------------------------------------------------------------------------

def watch_at(points, t):
    """Share still watching at t seconds, linearly between the two nearest points. None without points."""
    pts = sorted((p["at_s"], p["watch_ratio"]) for p in points if p.get("at_s") is not None and p.get("watch_ratio") is not None)
    if not pts:
        return None
    if t <= pts[0][0]:
        return pts[0][1]
    for (t0, w0), (t1, w1) in zip(pts, pts[1:]):
        if t0 <= t <= t1:
            return w0 if t1 == t0 else round(w0 + (w1 - w0) * (t - t0) / (t1 - t0), 4)
    return pts[-1][1]


def retention_section(ret, segments, duration_s):
    points = (ret or {}).get("points") or []
    known = [p for p in points if p.get("at_s") is not None and p.get("watch_ratio") is not None]
    sec = {"status": "ok" if known else "unknown", "points": len(known),
           "at_30s": watch_at(known, 30) if known else None,
           "at_half": watch_at(known, duration_s / 2) if known and duration_s else None,
           "at_end": watch_at(known, duration_s) if known and duration_s else None,
           "segments": None, "biggest_drops": [], "segments_status": None}
    if not known:
        sec["segments_status"] = "unknown: YouTube sent no retention data for this window"
        return sec
    if not segments:
        sec["segments_status"] = "unknown: no EDL is linked to this video (jorah-youtube link)"
        return sec
    if duration_s and abs(segments[-1]["end_s"] - duration_s) > 2.0:
        sec["segments_status"] = f"unknown: the linked EDL is {segments[-1]['end_s']:.0f} s long, the video {duration_s} s; wrong EDL?"
        return sec
    rows = []
    for s in segments:
        w0, w1 = watch_at(known, s["start_s"]), watch_at(known, s["end_s"])
        lost = round(w0 - w1, 4) if w0 is not None and w1 is not None else None
        minutes = (s["end_s"] - s["start_s"]) / 60
        rows.append({**s, "watch_start": w0, "watch_end": w1, "lost": lost,
                     "lost_per_min": round(lost / minutes, 4) if lost is not None and minutes > 0 else None})
    sec["segments"] = rows
    sec["segments_status"] = "ok"
    sec["biggest_drops"] = [r["id"] for r in sorted((r for r in rows if r["lost"] is not None), key=lambda r: r["lost"], reverse=True)[:3]]
    return sec


# --- traffic and the channel median ---------------------------------------------------------------

def traffic_section(analytics):
    sources = analytics.get("traffic_sources")
    if sources is None:
        return {"status": "unknown", "sources": None}
    total = sum(s["views"] for s in sources if s.get("views") is not None)
    return {"status": "ok", "sources": [{**s, "share": round(s["views"] / total, 4) if s.get("views") is not None and total > 0 else None} for s in sources]}


def median_of(values):
    known = [v for v in values if v is not None]
    return (round(statistics.median(known), 4), len(known)) if known else (None, 0)


def baseline(metrics, others):
    """This video against the median of the channel's other videos at the same milestone."""
    out = {}
    for k in COMPARED + REACH:
        med, n = median_of([(o.get("metrics") or {}).get(k) for o in others])
        mine = metrics.get(k)
        out[k] = {"this": mine, "channel_median": med, "videos_in_median": n,
                  "ratio": round(mine / med, 3) if mine is not None and med not in (None, 0) else None}
    return out


# --- the report -----------------------------------------------------------------------------------

def build(video, analytics, ret, segments, titles, others, milestone, today, reach_sec=None):
    start, end = window(video["published"], milestone)
    reach_sec = reach_sec or NO_REACH
    metrics = {k: (analytics.get("metrics") or {}).get(k) for k in COMPARED}
    metrics.update({k: reach_sec.get(k) for k in REACH})
    unknown = [k for k, v in metrics.items() if v is None]
    traffic = traffic_section(analytics)
    if traffic["status"] != "ok":
        unknown.append("traffic_sources")
    retention = retention_section(ret, segments, video.get("duration_s"))
    if retention["status"] != "ok":
        unknown.append("retention")
    elif retention["segments_status"] != "ok":
        unknown.append("retention_segments")
    others = [o for o in others if o.get("video_id") != video["id"] and o.get("milestone") == milestone]
    partial = (today - dt.date.fromisoformat(end)).days < LAG_DAYS or reach_sec.get("status") == "pending"
    notes = []
    if reach_sec.get("status") != "ok":
        notes.append(f"Impressions and click-through rate are unknown ({reach_sec.get('status')}: {reach_sec.get('reason')}), "
                     "so the title and thumbnail can't be judged by click-through rate.")
    elif metrics["impressions_ctr"] is None:
        notes.append("Click-through rate is unknown: " + ("the CTR unit conflicts with the data; check it against YouTube Studio (jorah-youtube ctr-unit)."
                                                         if reach_sec.get("ctr_unit") == "conflict" else
                                                         "no impressions, or a day's report had impressions without a rate."))
    elif reach_sec.get("ctr_unit_source") == "assumed":
        notes.append("Click-through rate assumes the report sends a ratio (0.05 = 5%); not checked against YouTube Studio yet (jorah-youtube ctr-unit).")
    if partial:
        notes.append(f"Partial: the window ends {end} and Analytics lags about {LAG_DAYS} days; rebuild this report later for full numbers.")
    if not others:
        notes.append("No other video has a report at this milestone yet, so the channel median is unknown.")
    return {
        "v": 1, "video_id": video["id"], "milestone": milestone, "window": {"start": start, "end": end}, "partial": partial,
        "built_on": today.isoformat(),
        "video": {k: video.get(k) for k in ("id", "title", "published", "privacy", "duration_s")},
        "title_and_thumbnail": {"title": video.get("title"), "title_history": titles or [], "thumbnail_url": video.get("thumbnail_url"),
                                "impressions": metrics["impressions"], "impressions_ctr": metrics["impressions_ctr"]},
        "metrics": metrics,
        "traffic": traffic,
        "retention": retention,
        "reach": reach_sec,
        "baseline": baseline(metrics, others),
        "unknown": unknown,
        "notes": notes,
    }


def fetch_and_build(youtube, analytics, video_id, milestone, segments, titles, others, thumbnail_url=None, today=None, reach_lookup=None):
    today = today or dt.datetime.now(dt.timezone.utc).date()
    v = reads.one_video(youtube, video_id)
    if v["status"] != "ok":
        return v
    video = {**v["video"], "thumbnail_url": thumbnail_url}
    if not video.get("published"):
        return {"status": "not_found", "reason": "the video has no publish time yet"}
    start, full_end = window(video["published"], milestone)
    end = min(full_end, today.isoformat())
    a = reads.video_analytics(youtube, analytics, video["id"], start, end, today)
    try:
        r = reads.retention(youtube, analytics, video["id"], start, end, today)
    except reads.Unexpected:
        r = None
    if a.get("status") != "ok":
        return a
    # Reach covers the whole window: days not imported yet stay unknown (pending), never 0.
    reach_sec = reach_lookup(video["id"], start, full_end, today) if reach_lookup else None
    return {"status": "ok", "report": build(video, a, r, segments, titles, others, milestone, today, reach_sec)}


# --- text for chat and Studio mode ----------------------------------------------------------------

def _n(v, unit="", pct=False):
    if v is None:
        return "unknown"
    if pct == "api":  # the Analytics API already sends a percentage (46.9 means 46.9%)
        return f"{v:.1f}%"
    if pct:  # a ratio: 0.41 means 41%
        return f"{v * 100:.0f}%"
    return f"{v:,.0f}{unit}" if isinstance(v, (int, float)) and float(v).is_integer() else f"{v:,.1f}{unit}"


def _t(s):
    s = int(round(s))
    return f"{s // 60}:{s % 60:02d}"


def _reach_line(rep):
    rs = rep.get("reach") or NO_REACH
    if rs.get("status") != "ok":
        return f"- Impressions and click-through rate: unknown ({rs.get('status')}: {rs.get('reason')})."
    b = rep["baseline"]
    imp, ctr = b.get("impressions") or {}, b.get("impressions_ctr") or {}
    c = "unknown" if ctr.get("this") is None else f"{ctr['this'] * 100:.1f}%"
    cm = "unknown" if ctr.get("channel_median") is None else f"{ctr['channel_median'] * 100:.1f}%"
    return (f"- Thumbnail impressions {_n(imp.get('this'))} (channel median {_n(imp.get('channel_median'))}), "
            f"click-through rate {c} (median {cm}).")


def text(rep):
    """Markdown for chat and the HUD's Studio mode. Every number is the report's own; unknown says so."""
    m, b, r = rep["metrics"], rep["baseline"], rep["retention"]
    lines = [f"**{rep['video']['title'] or rep['video_id']}**, {rep['milestone']} report ({rep['window']['start']} to {rep['window']['end']})"
             + (" (partial)" if rep["partial"] else "")]
    lines.append(f"- Views {_n(m['views'])} (channel median {_n(b['views']['channel_median'])}), watch time {_n(m['watch_minutes'])} min, "
                 f"average view {_n(m['avg_view_duration_s'], ' s')}, {_n(m['avg_percentage_viewed'], pct='api')} viewed "
                 f"(median {_n(b['avg_percentage_viewed']['channel_median'], pct='api')}), {_n(m['subscribers_gained'])} subscribers gained.")
    if r["status"] == "ok":
        lines.append(f"- Still watching: {_n(r['at_30s'], pct=True)} at 0:30, {_n(r['at_half'], pct=True)} at half, {_n(r['at_end'], pct=True)} at the end.")
        if r["segments_status"] == "ok":
            by_id = {s["id"]: s for s in r["segments"]}
            for sid in r["biggest_drops"]:
                s = by_id[sid]
                lines.append(f"  - Lost {_n(s['lost'], pct=True)} in {s['beat'] or s['id']} ({_t(s['start_s'])}-{_t(s['end_s'])}).")
        else:
            lines.append(f"  - Segments: {r['segments_status']}.")
    else:
        lines.append("- Retention: unknown (YouTube sent none for this window).")
    t = rep["traffic"]
    if t["status"] == "ok" and t["sources"]:
        top = ", ".join(f"{s['source']} {_n(s['share'], pct=True)}" for s in t["sources"][:4])
        lines.append(f"- Traffic: {top}.")
    else:
        lines.append("- Traffic sources: unknown.")
    tt = rep["title_and_thumbnail"]
    if len(tt["title_history"]) > 1:
        lines.append("- Title changed: " + " → ".join(f"\"{h['title']}\" ({h['first_seen']})" for h in tt["title_history"]) + ".")
    lines.append(_reach_line(rep))
    return "\n".join(lines)


def dumps(rep):
    return json.dumps(rep, ensure_ascii=False, sort_keys=True)
