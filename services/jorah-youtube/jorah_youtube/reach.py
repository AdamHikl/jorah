"""Thumbnail impressions and impressions click-through rate from the YouTube Reporting API.

The Analytics API has no per-video thumbnail impressions. The Reporting API's daily
`channel_reach_basic_a1` report (since 2026-01-15) has `date, channel_id, video_id,
video_thumbnail_impressions, video_thumbnail_impressions_ctr`, one CSV per Pacific-time day, posted
about 2 days later. Google keeps reports 60 days (historical ones 30), and a new job gets about 30
days of history. The `yt-analytics.readonly` scope already granted covers jobs and downloads.

A Reporting API job is a standing resource on Adam's channel, so this module never creates one by
itself: `create_job` and `delete_job` run only from `jorah-youtube reach-job create|delete --confirm`,
which Adam runs in a Terminal attached to no agent. `import_reports` (run by `snapshot` and `daily`)
only lists the job's reports and downloads new ones.

Unknown, never 0:
- no job, a failed listing or a failed download leaves the days unimported, and a window with an
  unimported day is unknown, with its status (`no_job`, `before_job`, `pending`, `missing`);
- a day whose report was imported but has no row for a video counts as no impressions (Adam,
  2026-12-01): the report is the whole day for the channel;
- Google sometimes reissues a day's report with a newer createTime: the newest replaces the day.
"""
import csv
import datetime as dt
import gzip
import io
import math
import re

from . import reads

REPORT_TYPE = "channel_reach_basic_a1"
JOB_NAME = "jorah-reach-basic"
HISTORY_DAYS = 30        # a new job gets about 30 days of reports from before its creation
LAG_DAYS = 3             # a day's report is posted about 2 days later; until then the day is pending
MAX_DOWNLOADS = 70       # per run: covers the first backfill (30 days) plus 60 days of reports
MAX_BYTES = 20_000_000
MAX_ROWS = 200_000
DOWNLOAD_PREFIX = "https://youtubereporting.googleapis.com/v1/media/"
ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
COLUMNS = ("date", "video_id", "video_thumbnail_impressions", "video_thumbnail_impressions_ctr")


class BadReport(Exception):
    pass


# --- listing (reads) ------------------------------------------------------------------------------

def _time(value):
    if not isinstance(value, str):
        return None
    try:
        t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        return None
    return t.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _paged(call, key, **kw):
    out, token = [], None
    for _ in range(50):
        answer = call(**({**kw, "pageToken": token} if token else kw)).execute()
        if not isinstance(answer, dict):
            raise reads.Unexpected("no listing")
        items = answer.get(key) or []
        if not isinstance(items, list):
            raise reads.Unexpected("no listing")
        out += [i for i in items if isinstance(i, dict)]
        token = answer.get("nextPageToken")
        if not isinstance(token, str) or not token:
            break
    return out


def list_jobs(reporting):
    """The channel's jobs for the reach report type (any name), oldest first."""
    jobs = []
    for j in _paged(reporting.jobs().list, "jobs"):
        if j.get("reportTypeId") != REPORT_TYPE or not ID.match(str(j.get("id"))):
            continue
        jobs.append({"id": j["id"], "report_type": REPORT_TYPE, "name": reads.clean(j.get("name"), 100), "create_time": _time(j.get("createTime"))})
    return sorted(jobs, key=lambda j: j["create_time"] or "")


def list_reports(reporting, job_id):
    out = []
    for r in _paged(reporting.jobs().reports().list, "reports", jobId=job_id):
        start, created = _time(r.get("startTime")), _time(r.get("createTime"))
        url = r.get("downloadUrl")
        if not ID.match(str(r.get("id"))) or not start or not created:
            continue
        # Pacific midnight is 07:00 or 08:00 UTC, so the UTC date of startTime is the report's day.
        out.append({"id": r["id"], "job_id": job_id, "day": start[:10], "create_time": created,
                    "url": url if isinstance(url, str) and url.startswith(DOWNLOAD_PREFIX) and len(url) < 2000 else None})
    return out


# --- jobs (only from reach-job --confirm, which Adam runs) ----------------------------------------

def create_job(reporting):
    return reporting.jobs().create(body={"reportTypeId": REPORT_TYPE, "name": JOB_NAME}).execute()


def delete_job(reporting, job_id):
    reporting.jobs().delete(jobId=job_id).execute()


# --- the CSV --------------------------------------------------------------------------------------

def _day_of(value):
    v = (value or "").strip()
    if re.fullmatch(r"\d{8}", v):
        v = f"{v[:4]}-{v[4:6]}-{v[6:]}"
    try:
        return dt.date.fromisoformat(v).isoformat()
    except ValueError:
        return None


def _num(value):
    try:
        n = float((value or "").strip())
    except ValueError:
        return None
    return n if math.isfinite(n) and n >= 0 else None


def parse(raw, day):
    """→ ({video_id: (impressions, ctr_raw)}, rows skipped). Columns are found by header name, so
    added columns don't matter; a missing column refuses the whole file."""
    if raw[:2] == b"\x1f\x8b":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
                raw = f.read(MAX_BYTES + 1)
        except OSError as e:
            raise BadReport("not gzip") from e
        if len(raw) > MAX_BYTES:
            raise BadReport("too large")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise BadReport("not UTF-8") from e
    rows = csv.reader(io.StringIO(text))
    header = next(rows, None)
    if not header:
        raise BadReport("no header")
    idx = {h.strip(): n for n, h in enumerate(header)}
    if any(c not in idx for c in COLUMNS):
        raise BadReport("missing columns")
    out, clicks, skipped = {}, {}, 0
    for n, row in enumerate(rows):
        if n >= MAX_ROWS:
            raise BadReport("too many rows")
        if len(row) < len(header):
            skipped += 1
            continue
        vid = row[idx["video_id"]].strip()
        imp = _num(row[idx["video_thumbnail_impressions"]])
        ctr = _num(row[idx["video_thumbnail_impressions_ctr"]])
        if not reads.VIDEO_ID.match(vid) or _day_of(row[idx["date"]]) != day or imp is None or not float(imp).is_integer():
            skipped += 1  # a deleted video (empty id), another day, or a bad number
            continue
        old_imp, old_ctr = out.get(vid, (0, 0.0))
        total = old_imp + int(imp)
        # A repeated video/day row is combined, its CTR weighted by impressions; an unknown CTR stays unknown.
        if ctr is None or old_ctr is None or vid in clicks and clicks[vid] is None:
            clicks[vid], mixed = None, None
        else:
            clicks[vid] = clicks.get(vid, 0.0) + imp * ctr
            mixed = clicks[vid] / total if total else ctr
        out[vid] = (total, None if clicks[vid] is None else round(mixed, 6))
    return out, skipped


# --- the import (snapshot and daily) --------------------------------------------------------------

def google_fetch(reporting):
    """Downloads a report through the API client (it adds the sign-in), the way Google's sample does."""
    def fetch(url):
        from googleapiclient.http import MediaIoBaseDownload  # noqa: PLC0415

        request = reporting.media().download(resourceName=" ")
        request.uri = url
        buf = io.BytesIO()
        down, done = MediaIoBaseDownload(buf, request, chunksize=4 * 1024 * 1024), False
        while not done:
            _, done = down.next_chunk()
            if buf.tell() > MAX_BYTES:
                raise BadReport("too large")
        return buf.getvalue()
    return fetch


def import_reports(reporting, st, run_id, now, classify, fetch=None):
    """Lists the job's reports and imports the new ones. Never creates a job. Listing errors raise
    (the caller classifies them); a failed download leaves its day unimported, to retry next run."""
    fetch = fetch or google_fetch(reporting)
    jobs = list_jobs(reporting)
    st.set_reach_jobs(jobs, now)
    if not jobs:
        return {"status": "no_job", "reason": "no reach job: Adam creates it with jorah-youtube reach-job create --confirm", "imported": 0}
    newest = {}
    for j in jobs:
        for r in list_reports(reporting, j["id"]):
            if st.reach_report(r["id"]) is None and (r["day"] not in newest or r["create_time"] > newest[r["day"]]["create_time"]):
                newest[r["day"]] = r
    imported, superseded, failed, bad, fail_status = [], 0, 0, 0, None
    for day in sorted(newest, reverse=True):  # newest days first, so a capped run gets the useful ones
        r = newest[day]
        cur = st.reach_current(day)
        if cur and cur["create_time"] >= r["create_time"]:
            st.add_reach_report(r, run_id, "superseded", None, now)
            superseded += 1
            continue
        if len(imported) + failed >= MAX_DOWNLOADS:
            break
        if not r["url"]:
            st.add_reach_report(r, run_id, "bad_url", None, now)
            bad += 1
            continue
        try:
            raw = fetch(r["url"])
            rows, _ = parse(raw, day)
        except BadReport:
            st.add_reach_report(r, run_id, "bad_format", None, now)
            bad += 1
            continue
        except Exception as e:  # noqa: BLE001 - classified, never printed; retried next run
            failed += 1
            fail_status = fail_status or classify(e)[0]
            continue
        st.add_reach_report(r, run_id, "ok", len(rows), now, days=rows)
        imported.append(day)
    body = {"status": "ok", "reason": None, "imported": len(imported), "days": sorted(imported), "superseded": superseded,
            "failed_downloads": failed, "bad_reports": bad}
    if failed or bad:
        body["status"] = fail_status or "bad_format"
        body["reason"] = f"{failed} download(s) failed and {bad} report(s) couldn't be read: those days stay unknown"
    return body


# --- reading back ---------------------------------------------------------------------------------

def ctr_unit(st):
    """→ (unit, source). The docs call the CTR a percentage but define it as clicks / impressions, so
    the unit is checked: Adam's setting (after comparing with YouTube Studio) wins; a value above 1
    proves a percentage; otherwise it is assumed to be a ratio until checked. A setting of `ratio`
    contradicted by a value above 1 is a conflict, and CTR is then unknown."""
    setting, top = st.meta("ctr_unit"), st.reach_ctr_max()
    if setting == "ratio" and top is not None and top > 1:
        return "conflict", "set"
    if setting in ("percent", "ratio"):
        return setting, "set"
    if top is not None and top > 1:
        return "percent", "data"
    return "ratio", "assumed"


def to_ratio(raw, unit):
    if raw is None or unit == "conflict":
        return None
    return raw / 100 if unit == "percent" else raw


def _days(start, end):
    a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    return [(a + dt.timedelta(days=n)).isoformat() for n in range((b - a).days + 1)]


def coverage_start(st):
    """The first day the known jobs can have reports for (creation day minus the history), or None."""
    times = [j["create_time"] for j in st.reach_jobs() if j.get("create_time")]
    if not times:
        return None
    return (dt.date.fromisoformat(min(times)[:10]) - dt.timedelta(days=HISTORY_DAYS)).isoformat()


def window_covered(st, start, end):
    return set(_days(start, end)) <= st.reach_covered(start, end)


def window(st, video_id, start, end, today):
    """Impressions and CTR over the days [start, end] (inclusive), for one video."""
    days = _days(start, end)
    covered = st.reach_covered(start, end)
    rows = st.reach_rows(video_id, start, end)
    unit, unit_source = ctr_unit(st)
    first = coverage_start(st)
    has_job = bool(st.reach_jobs())
    open_days = [d for d in days if d not in covered]
    last = st.last_reach_run()
    sec = {"status": "ok", "impressions": None, "impressions_ctr": None, "days": len(days), "days_without_row": 0,
           "unknown_days": open_days, "ctr_unit": unit, "ctr_unit_source": unit_source,
           "last_import": {"status": last["status"], "at": last["at"]} if last else None, "reason": None}
    if open_days:
        if first and any(d < first for d in open_days):
            sec["status"], sec["reason"] = "before_job", f"the reach job only has days from {first} on"
        elif not has_job:
            sec["status"], sec["reason"] = "no_job", "no reach job yet (jorah-youtube reach-job create --confirm, run by Adam)"
        elif all((today - dt.date.fromisoformat(d)).days <= LAG_DAYS for d in open_days):
            sec["status"], sec["reason"] = "pending", "YouTube posts each day's reach report about 2 days later"
        else:
            sec["status"], sec["reason"] = "missing", f"{len(open_days)} day(s) of reach data were never imported"
        return sec
    imps = [rows[d][0] if d in rows else 0 for d in days]
    sec["days_without_row"] = sum(1 for d in days if d not in rows)
    sec["impressions"] = sum(imps)
    ratios = [to_ratio(rows[d][1], unit) for d in days if d in rows and rows[d][0] > 0]
    if sec["impressions"] > 0 and all(r is not None for r in ratios):
        clicks = sum(rows[d][0] * to_ratio(rows[d][1], unit) for d in days if d in rows and rows[d][0] > 0)
        sec["impressions_ctr"] = round(clicks / sec["impressions"], 4)
    return sec


def diff_section(st, run_id):
    """The reach days a snapshot run imported, per video (no row in an imported day: no impressions)."""
    rr = st.reach_run(run_id) if run_id is not None else None
    if rr is None:
        return {"status": "unknown", "reason": "this snapshot recorded no reach import", "new_days": [], "per_video": {}}
    days = st.reach_days_imported_in(run_id)
    unit, source = ctr_unit(st)
    rows = st.reach_days_rows(days)
    per_video = {vid: [{"day": d, "impressions": by_day[d][0] if d in by_day else 0,
                        "impressions_ctr": to_ratio(by_day[d][1], unit) if d in by_day else None} for d in days]
                 for vid, by_day in rows.items()}
    return {"status": rr["status"], "reason": rr["reason"], "new_days": days, "ctr_unit": unit, "ctr_unit_source": source, "per_video": per_video}
