"""The daily snapshot and its diff (issue #34).

`take` reads every upload (the uploads playlist, paged) with its public counters, then the channel's
lifetime Analytics totals per video in one query, then each video's traffic sources. It uses the
same read-only scopes and service objects as phase A, so tests pass fakes.

Unknown is never 0:
- if the video list can't be read, the run is stored with its failure status and no videos;
- if the analytics query fails, each video's analytics numbers are NULL and analytics_status says why;
- a video the analytics answer leaves out (too new, or no views yet in YouTube's eyes) is unknown,
  not zero, because YouTube omits rows rather than sending zeros we could trust.
"""
import re

from . import reads, store

MAX_VIDEOS = 200          # the Analytics API's maxResults for dimensions=video
SOURCES_FOR = 50          # per-video traffic-source reads per run, newest first
THUMB = re.compile(r"^https://i\.ytimg\.com/vi/[A-Za-z0-9_-]{11}/[a-z_]+\.(jpg|webp)$")


def _thumbnail(item):
    thumbs = (item.get("snippet") or {}).get("thumbnails") or {}
    for size in ("maxres", "standard", "high", "medium", "default"):
        url = (thumbs.get(size) or {}).get("url")
        if isinstance(url, str) and THUMB.match(url):
            return url
    return None


def all_videos(youtube):
    """Every upload: phase A's mapping plus the thumbnail URL. Raises on a failed read."""
    ch = reads.channel(youtube)
    if ch["status"] != "ok":
        return ch, []
    if not ch["_uploads"]:
        raise reads.Unexpected("no uploads playlist")
    ids, token = [], None
    while len(ids) < MAX_VIDEOS:
        kw = {"part": "contentDetails", "playlistId": ch["_uploads"], "maxResults": 50}
        if token:
            kw["pageToken"] = token
        answer = youtube.playlistItems().list(**kw).execute()
        for i in reads.items_of(answer):
            vid = (i.get("contentDetails") or {}).get("videoId")
            if isinstance(vid, str) and reads.VIDEO_ID.match(vid) and vid not in ids:
                ids.append(vid)
        token = answer.get("nextPageToken")
        if not isinstance(token, str) or not token:
            break
    out = []
    for n in range(0, len(ids), 50):
        batch = ids[n:n + 50]
        for item in reads.items_of(youtube.videos().list(part="snippet,statistics,contentDetails,status", id=",".join(batch)).execute()):
            v = reads._video(item)  # noqa: SLF001 - the same mapping phase A uses
            if v["id"]:
                v["thumbnail_url"] = _thumbnail(item)
                out.append(v)
    out.sort(key=lambda v: v["published"] or "", reverse=True)
    return ch, out


def _lifetime(analytics, start, end):
    """{video_id: {metric: value}} for the whole channel in one query."""
    answer = analytics.reports().query(ids="channel==MINE", startDate=start, endDate=end, dimensions="video",
                                       metrics=",".join(reads.VIDEO_METRICS), sort="-views", maxResults=MAX_VIDEOS).execute()
    out = {}
    for r in reads.rows_by_name(answer):
        vid = r.get("video")
        if isinstance(vid, str) and reads.VIDEO_ID.match(vid):
            out[vid] = {our: reads.number(r.get(api)) for api, our in reads.METRIC_NAMES.items()}
    return out


def _sources(analytics, vid, start, end):
    rows = reads.rows_by_name(analytics.reports().query(ids="channel==MINE", startDate=start, endDate=end, metrics="views,estimatedMinutesWatched",
                                                        dimensions="insightTrafficSourceType", filters=f"video=={vid}", sort="-views", maxResults=25).execute())
    return [{"source": r.get("insightTrafficSourceType") if r.get("insightTrafficSourceType") in reads.TRAFFIC_SOURCES else "OTHER_UNLISTED",
             "views": reads.number(r.get("views")), "watch_minutes": reads.number(r.get("estimatedMinutesWatched"))} for r in rows]


def take(youtube, analytics, classify, now=None):
    """→ (status, reason, rows). `classify` maps an exception to (status, reason), as the CLI does."""
    now = now or store.now_utc()
    try:
        ch, vids = all_videos(youtube)
    except Exception as e:  # noqa: BLE001 - classified, never printed
        status, reason = classify(e)
        return status, reason, []
    if ch["status"] != "ok":
        return ch["status"], ch.get("reason"), []
    start = (ch["channel"].get("created") or "2005-04-23")[:10]
    end = now.date().isoformat()
    try:
        lifetime, a_status = _lifetime(analytics, start, end), "ok"
    except Exception as e:  # noqa: BLE001
        lifetime, a_status = {}, classify(e)[0]
    rows = []
    for n, v in enumerate(vids):
        m = lifetime.get(v["id"])
        sources = None
        if a_status == "ok" and n < SOURCES_FOR and v["privacy"] in ("public", "unlisted"):
            try:
                sources = _sources(analytics, v["id"], (v["published"] or start)[:10], end)
            except Exception:  # noqa: BLE001 - this video's sources stay unknown
                sources = None
        rows.append({
            "video_id": v["id"], "title": v["title"], "published": v["published"], "privacy": v["privacy"],
            "duration_s": v["duration_s"], "thumbnail_url": v.get("thumbnail_url"),
            "public_views": v["views"], "likes": v["likes"], "comments": v["comments"],
            "analytics_views": m["views"] if m else None,
            **{k: (m[k] if m else None) for k in store.METRICS},
            # "missing": the query worked but YouTube sent no row for this video. Unknown, not zero.
            "analytics_status": a_status if a_status != "ok" else ("ok" if m else "missing"),
            "traffic_sources": sources,
        })
    return "ok", None, rows


def save(st, status, reason, rows, now=None):
    now = now or store.now_utc()
    return st.add_run(now, status, reason, rows if status == "ok" else ())


def _delta(a, b):
    if a is None or b is None:
        return None
    return round(b - a, 4)


def diff(prev_run, prev_rows, cur_run, cur_rows):
    """What changed between two runs, per video and number. A failed run on either side makes every
    change unknown (None) and says so; a number unknown on either side is an unknown change."""
    out = {"status": "ok", "from": None, "to": None, "videos": [], "new_videos": [], "gone_videos": [], "unknown_reason": None}
    if cur_run is None:
        return {**out, "status": "not_found", "unknown_reason": "no snapshot has been taken yet"}
    out["to"] = {"run_id": cur_run["run_id"], "day": cur_run["day"], "status": cur_run["status"]}
    if prev_run is not None:
        out["from"] = {"run_id": prev_run["run_id"], "day": prev_run["day"], "status": prev_run["status"]}
    if prev_run is None:
        out["unknown_reason"] = "only one snapshot: no earlier day to compare with"
        return out
    bad = [r for r in (prev_run, cur_run) if r["status"] != "ok"]
    if bad:
        out["unknown_reason"] = f"the snapshot of {bad[0]['day']} failed ({bad[0]['status']}): changes are unknown, not zero"
        ids = sorted(set(prev_rows) | set(cur_rows))
        out["videos"] = [{"video_id": i, "title": (cur_rows.get(i) or prev_rows.get(i) or {}).get("title"),
                          "changes": dict.fromkeys(store.NUMBERS)} for i in ids]
        return out
    out["new_videos"] = sorted(set(cur_rows) - set(prev_rows))
    out["gone_videos"] = sorted(set(prev_rows) - set(cur_rows))
    for vid in sorted(set(prev_rows) & set(cur_rows)):
        a, b = prev_rows[vid], cur_rows[vid]
        changes = {k: _delta(a.get(k), b.get(k)) for k in store.NUMBERS}
        entry = {"video_id": vid, "title": b.get("title"), "changes": changes,
                 "unknown": [k for k, v in changes.items() if v is None]}
        if a.get("title") != b.get("title"):
            entry["title_changed_from"] = a.get("title")
        if a.get("thumbnail_url") != b.get("thumbnail_url"):
            entry["thumbnail_url_changed"] = True
        out["videos"].append(entry)
    return out
