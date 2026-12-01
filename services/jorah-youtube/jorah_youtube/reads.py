"""Phase A reads: the channel, its videos, per-video analytics and the retention curve.

Each function takes the Google API service objects (youtube v3, youtubeAnalytics v2), so tests pass
fakes and no call leaves the machine. Answers are mapped to fixed, capped fields here. A value
YouTube didn't send, hid or that failed to read is None ("unknown"), never 0.
"""
import datetime as dt
import re

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CONTROL = re.compile(r"[\u0000-\u0008\u000b-\u001f\u007f​-‏‪-‮⁦-⁩]")
DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")

# The analytics metrics phase A asks for, in this order (ADR 0013 point 7).
VIDEO_METRICS = ("views", "estimatedMinutesWatched", "averageViewDuration", "averageViewPercentage", "subscribersGained")
METRIC_NAMES = {
    "views": "views",
    "estimatedMinutesWatched": "watch_minutes",
    "averageViewDuration": "avg_view_duration_s",
    "averageViewPercentage": "avg_percentage_viewed",
    "subscribersGained": "subscribers_gained",
}
# YouTube's traffic-source type enum, as the Analytics API names them. Anything else is "OTHER_UNLISTED".
TRAFFIC_SOURCES = {
    "ADVERTISING", "ANNOTATION", "CAMPAIGN_CARD", "END_SCREEN", "EXT_URL", "HASHTAGS", "LIVE_REDIRECT",
    "NO_LINK_EMBEDDED", "NO_LINK_OTHER", "NOTIFICATION", "PLAYLIST", "PROMOTED", "RELATED_VIDEO",
    "SHORTS", "SHORTS_CONTENT_LINKS", "SOUND_PAGE", "SUBSCRIBER", "VIDEO_REMIXES", "YT_CHANNEL",
    "YT_OTHER_PAGE", "YT_PLAYLIST_PAGE", "YT_SEARCH", "IMMERSIVE_LIVE", "PRODUCT_PAGE",
}
PRIVACY = {"public", "unlisted", "private"}
REACH_NOTE = ("Impressions and click-through rate aren't in the Analytics API: they come from the Reporting API's reach report, "
              "which snapshot and daily import once Adam has created the reach job (jorah-youtube reach-job); see report.")
LAG_NOTE = "YouTube Analytics lags by about 2-3 days; the newest days may still be missing."


class Unexpected(Exception):
    """YouTube's answer didn't have the shape we know."""


def clean(value, cap):
    if not isinstance(value, str):
        return None
    t = re.sub(r"\s+", " ", CONTROL.sub("", value)).strip()
    if not t:
        return None
    return t if len(t) <= cap else t[: cap - 1] + "…"


def count(value):
    """YouTube sends counts as strings. Anything that isn't a whole, non-negative number is unknown."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float("inf"), float("-inf")):  # NaN, infinity
        return None
    return round(float(value), 4) if isinstance(value, float) else value


def iso_time(value):
    if not isinstance(value, str):
        return None
    try:
        dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value


def duration_s(value):
    m = DURATION.match(value) if isinstance(value, str) else None
    if not m or not any(m.groups()):
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def items_of(answer):
    if not isinstance(answer, dict) or not isinstance(answer.get("items", []), list):
        raise Unexpected("no items list")
    return [i for i in answer.get("items", []) if isinstance(i, dict)]


# --- channel and videos -----------------------------------------------------------------------------

def channel(youtube):
    items = items_of(youtube.channels().list(part="snippet,statistics,contentDetails", mine=True, maxResults=1).execute())
    if not items:
        return {"status": "not_set_up", "reason": "this Google account has no YouTube channel"}
    c = items[0]
    sn, st = c.get("snippet") or {}, c.get("statistics") or {}
    uploads = ((c.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    hidden = st.get("hiddenSubscriberCount") is True
    return {
        "status": "ok",
        "channel": {
            "id": clean(c.get("id"), 40),
            "title": clean(sn.get("title"), 100),
            "handle": clean(sn.get("customUrl"), 60),
            "created": iso_time(sn.get("publishedAt")),
            "subscribers": None if hidden else count(st.get("subscriberCount")),
            "subscribers_hidden": hidden,
            "views": count(st.get("viewCount")),
            "videos": count(st.get("videoCount")),
        },
        "_uploads": uploads if isinstance(uploads, str) and re.fullmatch(r"[A-Za-z0-9_-]{10,64}", uploads) else None,
    }


def _video(v):
    sn, st, cd, status = (v.get(k) or {} for k in ("snippet", "statistics", "contentDetails", "status"))
    privacy = status.get("privacyStatus")
    return {
        "id": v.get("id") if isinstance(v.get("id"), str) and VIDEO_ID.match(v["id"]) else None,
        "title": clean(sn.get("title"), 100),
        "published": iso_time(sn.get("publishedAt")),
        "privacy": privacy if privacy in PRIVACY else None,
        "scheduled": iso_time(status.get("publishAt")),
        "duration_s": duration_s(cd.get("duration")),
        "views": count(st.get("viewCount")),
        "likes": count(st.get("likeCount")),
        "comments": count(st.get("commentCount")),
    }


def videos(youtube, max_results=10):
    """The newest uploads, newest first, with public counters."""
    max_results = max(1, min(25, int(max_results)))
    ch = channel(youtube)
    if ch["status"] != "ok":
        return ch
    if not ch["_uploads"]:
        raise Unexpected("no uploads playlist")
    listing = items_of(youtube.playlistItems().list(part="contentDetails", playlistId=ch["_uploads"], maxResults=max_results).execute())
    ids = [i.get("contentDetails", {}).get("videoId") for i in listing]
    ids = [i for i in ids if isinstance(i, str) and VIDEO_ID.match(i)][:max_results]
    if not ids:
        return {"status": "ok", "count": 0, "videos": []}
    found = {v.get("id"): _video(v) for v in items_of(youtube.videos().list(part="snippet,statistics,contentDetails,status", id=",".join(ids)).execute())}
    out = [found[i] for i in ids if i in found and found[i]["id"]]
    out.sort(key=lambda v: v["published"] or "", reverse=True)
    return {"status": "ok", "count": len(out), "videos": out}


def one_video(youtube, video_id):
    """("latest" or an id) → the mapped video, or None if there is none."""
    if video_id == "latest":
        r = videos(youtube, 5)
        if r["status"] != "ok":
            return r
        # The newest one that is out (public or unlisted); a private draft has no audience yet.
        out = [v for v in r["videos"] if v["privacy"] in ("public", "unlisted")] or r["videos"]
        return {"status": "ok", "video": out[0]} if out else {"status": "not_found", "reason": "the channel has no videos yet"}
    if not VIDEO_ID.match(str(video_id)):
        return {"status": "refused", "reason": "video must be \"latest\" or an 11-character YouTube id"}
    items = items_of(youtube.videos().list(part="snippet,statistics,contentDetails,status", id=video_id).execute())
    if not items:
        return {"status": "not_found", "reason": "no video with that id on this channel"}
    return {"status": "ok", "video": _video(items[0])}


# --- analytics -------------------------------------------------------------------------------------

def date_range(video, start=None, end=None, today=None):
    """Default: from the publish date (or 28 days back) to today, in UTC dates."""
    today = today or dt.datetime.now(dt.timezone.utc).date()
    for d in (start, end):
        if d is not None and not DATE.match(str(d)):
            raise ValueError("dates are YYYY-MM-DD")
    pub = (video.get("published") or "")[:10]
    s = start or (pub if DATE.match(pub) else (today - dt.timedelta(days=28)).isoformat())
    e = end or today.isoformat()
    if s > e:
        s = e
    return s, e


def rows_by_name(answer):
    """An Analytics reports.query answer → list of {column: value}. Columns are read by name, never by position."""
    if not isinstance(answer, dict):
        raise Unexpected("not an object")
    headers = answer.get("columnHeaders")
    rows = answer.get("rows", [])
    if not isinstance(headers, list) or not isinstance(rows, list):
        raise Unexpected("no columnHeaders")
    names = [h.get("name") if isinstance(h, dict) else None for h in headers]
    return [dict(zip(names, r)) for r in rows if isinstance(r, list) and len(r) == len(names)]


def video_analytics(youtube, analytics, video_id="latest", start=None, end=None, today=None):
    v = one_video(youtube, video_id)
    if v["status"] != "ok":
        return v
    video = v["video"]
    s, e = date_range(video, start, end, today)
    filters = f"video=={video['id']}"
    unknown = []
    metrics = dict.fromkeys(METRIC_NAMES.values())
    try:
        rows = rows_by_name(analytics.reports().query(ids="channel==MINE", startDate=s, endDate=e,
                                                       metrics=",".join(VIDEO_METRICS), filters=filters).execute())
        if rows:
            for api_name, our in METRIC_NAMES.items():
                metrics[our] = number(rows[0].get(api_name))
    except Unexpected:
        pass
    unknown += [k for k, val in metrics.items() if val is None]
    sources, sources_status = None, "unknown"
    try:
        srows = rows_by_name(analytics.reports().query(ids="channel==MINE", startDate=s, endDate=e, metrics="views,estimatedMinutesWatched",
                                                        dimensions="insightTrafficSourceType", filters=filters, sort="-views", maxResults=25).execute())
        sources = []
        for r in srows:
            kind = r.get("insightTrafficSourceType")
            sources.append({"source": kind if kind in TRAFFIC_SOURCES else "OTHER_UNLISTED",
                            "views": number(r.get("views")), "watch_minutes": number(r.get("estimatedMinutesWatched"))})
        sources_status = "ok"
    except Unexpected:
        unknown.append("traffic_sources")
    unknown += ["impressions", "impressions_ctr"]
    return {
        "status": "ok",
        "video": video,
        "range": {"start": s, "end": e},
        "metrics": {**metrics, "impressions": None, "impressions_ctr": None},
        "traffic_sources": sources,
        "traffic_sources_status": sources_status,
        "unknown": unknown,
        "notes": [REACH_NOTE, LAG_NOTE],
    }


def retention(youtube, analytics, video_id="latest", start=None, end=None, today=None):
    """audienceWatchRatio and relativeRetentionPerformance by elapsedVideoTimeRatio (0.01 to 1.0)."""
    v = one_video(youtube, video_id)
    if v["status"] != "ok":
        return v
    video = v["video"]
    s, e = date_range(video, start, end, today)
    rows = rows_by_name(analytics.reports().query(ids="channel==MINE", startDate=s, endDate=e,
                                                   metrics="audienceWatchRatio,relativeRetentionPerformance",
                                                   dimensions="elapsedVideoTimeRatio", filters=f"video=={video['id']}",
                                                   sort="elapsedVideoTimeRatio").execute())
    points = []
    for r in rows[:100]:
        at = number(r.get("elapsedVideoTimeRatio"))
        if at is None or not 0 <= at <= 1:
            continue
        points.append({"at": at, "watch_ratio": number(r.get("audienceWatchRatio")), "relative": number(r.get("relativeRetentionPerformance"))})
    seconds = video.get("duration_s")
    for p in points:
        p["at_s"] = round(p["at"] * seconds) if seconds else None
    return {"status": "ok", "video": video, "range": {"start": s, "end": e}, "count": len(points), "points": points,
            "notes": [LAG_NOTE] + ([] if points else ["YouTube sent no retention data for this range: unknown, not zero."])}


def reporting_check(reporting):
    """Lists the Reporting API's report types (a read; no job is created) and says whether a reach
    report, the one that would carry impressions and click-through rate, is offered. Offered isn't
    proven: the numbers stay unknown until a report with them has been downloaded once."""
    answer = reporting.reportTypes().list().execute()
    types = answer.get("reportTypes") if isinstance(answer, dict) else None
    if not isinstance(types, list):
        raise Unexpected("no reportTypes")
    ids = sorted({t.get("id") for t in types if isinstance(t, dict) and isinstance(t.get("id"), str)})
    ids = [i for i in ids if re.fullmatch(r"[a-z0-9_]{3,64}", i)]
    reach = [i for i in ids if "reach" in i]
    return {"status": "ok", "report_types": ids, "reach_reports": reach, "reach_offered": bool(reach),
            "impressions": "unknown", "notes": ["A reach report being offered isn't proof: impressions stay unknown until one is downloaded and read.",
                                                "This creates no job. jorah-youtube reach-job status shows the job; Adam creates it with reach-job create --confirm."]}
