"""jorah-youtube: phase A of Jorah on YouTube (ADR 0013 point 7, issue #31). Read-only scopes.

  sign-in --client-secrets FILE   Adam only, in a Terminal attached to no agent: saves the token
  channel                         the channel summary
  videos [--max N]                the newest uploads with public counters
  analytics [--video ID|latest]   per-video analytics and traffic sources
  retention [--video ID|latest]   the retention curve
  reporting-check                 which Reporting API report types the channel is offered
  pack                            the upload pack; reads its spec as JSON on stdin

Issue #34, the private analytics store (--store, default ~/.local/share/jorah-youtube/analytics.sqlite):
  snapshot                        every video's numbers into the store (a failed pull is stored as such)
  diff                            what changed between the two newest snapshots
  link --video ID --edl FILE      ties a video to its rough-cut edit/edl.json (segment times and beats)
  report --video ID --milestone M the 48h, 7d or 28d report; --stored only reads the stored one
  due                             which reports are due and not built yet
  growth --month YYYY-MM          the monthly growth notes; --stored only reads the stored ones
  daily                           what the daily timer runs: snapshot, reach import, due reports, last month's notes
  reach-job status|create|delete  the Reporting API job for thumbnail impressions and CTR; create and delete
                                  change Adam's channel, so they only act with --confirm (Adam runs them)
  ctr-unit [--set percent|ratio]  how the reach report's CTR column is read (after a check against Studio)

Every read prints one JSON object on stdout: {"v": 1, "status": ...}. Failures are classified
(signed_out, not_set_up, quota, unavailable, refused, not_found); no traceback, Google error text,
token or client secret is ever printed.
"""
import argparse
import json
import os
import sys

import datetime as dt
from pathlib import Path

from . import auth, growth, pack, reach, reads, report, snapshot, store

DEFAULT_TOKEN = os.path.expanduser("~/.config/jorah-youtube/token.json")
SIGNED_OUT_HINT = "the YouTube sign-in needs renewing: Adam runs jorah-youtube sign-in"


def classify(error):
    """A Google library error → (status, reason). Read by class name and HTTP status only, so tests
    need no Google libraries and no error text reaches the output."""
    kind = type(error).__name__
    if isinstance(error, auth.TokenProblem):
        return error.status, error.reason
    if isinstance(error, ImportError):
        return "not_set_up", "the YouTube CLI's Google libraries aren't installed on the PC"
    if kind == "RefreshError":
        return "signed_out", SIGNED_OUT_HINT
    if kind == "HttpError":
        code = getattr(getattr(error, "resp", None), "status", None)
        try:
            code = int(code)
        except (TypeError, ValueError):
            code = None
        reasons = ""
        try:
            details = getattr(error, "error_details", None) or []
            reasons = " ".join(str(d.get("reason", "")) for d in details if isinstance(d, dict))
        except Exception:  # noqa: BLE001
            reasons = ""
        if code == 401:
            return "signed_out", SIGNED_OUT_HINT
        if code == 403 and ("quota" in reasons.lower() or "rateLimit" in reasons):
            return "quota", "the YouTube API quota for today is used up"
        if code == 403:
            return "not_set_up", "YouTube refused the read: check the APIs are enabled in the Cloud project"
        if code == 404:
            return "not_found", "YouTube has no such item"
        return "unavailable", "YouTube couldn't be read just now"
    if kind in ("TimeoutError", "timeout", "ConnectionError", "TransportError", "ServerNotFoundError"):
        return "unavailable", "YouTube didn't answer in time"
    if isinstance(error, reads.Unexpected):
        return "unavailable", "YouTube's answer had an unexpected shape"
    return "unavailable", "YouTube couldn't be read just now"


def real_services(token_path):
    """Builds the three API clients from the token. The discovery documents ship with
    google-api-python-client (static_discovery), so building makes no network call."""
    creds = auth.load_credentials(token_path)
    from googleapiclient.discovery import build  # noqa: PLC0415

    def make(name, version):
        return build(name, version, credentials=creds, cache_discovery=False, static_discovery=True)

    return {
        "youtube": lambda: make("youtube", "v3"),
        "analytics": lambda: make("youtubeAnalytics", "v2"),
        "reporting": lambda: make("youtubereporting", "v1"),
    }


def emit(body, out):
    out.write(json.dumps({"v": 1, **body}, ensure_ascii=False) + "\n")
    out.flush()


def parser():
    p = argparse.ArgumentParser(prog="jorah-youtube", description="Jorah's read-only YouTube CLI (phase A)")
    p.add_argument("--token", default=os.environ.get("JORAH_YOUTUBE_TOKEN", DEFAULT_TOKEN), help="the token file (mode 600)")
    p.add_argument("--store", default=os.environ.get("JORAH_YOUTUBE_STORE", store.DEFAULT_STORE), help="the private analytics store (mode 600, outside every repo)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sign-in")
    s.add_argument("--client-secrets", required=True, help="the Desktop OAuth client JSON, outside every repo")
    s.add_argument("--port", type=int, default=0, help="localhost port for Google's redirect (0: any free one)")
    sub.add_parser("channel")
    v = sub.add_parser("videos")
    v.add_argument("--max", type=int, default=10)
    for name in ("analytics", "retention"):
        a = sub.add_parser(name)
        a.add_argument("--video", default="latest")
        a.add_argument("--start")
        a.add_argument("--end")
    sub.add_parser("reporting-check")
    k = sub.add_parser("pack")
    k.add_argument("--renders", required=True)
    k.add_argument("--outbox", required=True)
    sub.add_parser("snapshot")
    sub.add_parser("diff")
    ln = sub.add_parser("link")
    ln.add_argument("--video", required=True)
    ln.add_argument("--edl", required=True)
    r = sub.add_parser("report")
    r.add_argument("--video", default="latest")
    r.add_argument("--milestone", required=True, choices=sorted(report.MILESTONES))
    r.add_argument("--stored", action="store_true", help="only read the stored report; no YouTube call")
    sub.add_parser("due")
    g = sub.add_parser("growth")
    g.add_argument("--month", required=True)
    g.add_argument("--stored", action="store_true", help="only read the stored notes")
    sub.add_parser("daily")
    j = sub.add_parser("reach-job")
    j.add_argument("action", choices=("status", "create", "delete"))
    j.add_argument("--confirm", action="store_true", help="really create or delete the job on YouTube (Adam only)")
    c = sub.add_parser("ctr-unit")
    c.add_argument("--set", dest="unit", choices=("percent", "ratio"))
    return p


def run(argv, services=None, stdin=None, out=None, now=None):
    out = out or sys.stdout
    args = parser().parse_args(argv)
    if args.cmd == "sign-in":
        return auth.sign_in(args.client_secrets, args.token, port=args.port)
    if args.cmd == "pack":
        try:
            spec = json.loads((stdin or sys.stdin).read(200_000))
        except ValueError:
            emit({"status": "refused", "reason": "the pack spec isn't JSON"}, out)
            return 2
        try:
            emit(pack.build(spec, args.renders, args.outbox), out)
            return 0
        except pack.PackRefused as e:
            emit({"status": "refused", "reason": e.reason}, out)
            return 3
        except OSError:
            emit({"status": "unavailable", "reason": "the pack couldn't be written to the outbox"}, out)
            return 1
    if args.cmd in INSIGHTS:
        return insights(args, services, out, now)
    try:
        services = services or real_services(args.token)
        if args.cmd == "channel":
            body = reads.channel(services["youtube"]())
            body.pop("_uploads", None)
        elif args.cmd == "videos":
            body = reads.videos(services["youtube"](), args.max)
        elif args.cmd in ("analytics", "retention"):
            fn = reads.video_analytics if args.cmd == "analytics" else reads.retention
            body = fn(services["youtube"](), services["analytics"](), args.video, args.start, args.end)
        else:
            body = reads.reporting_check(services["reporting"]())
    except ValueError as e:
        body = {"status": "refused", "reason": str(e)[:120]} if str(e).startswith("dates") else {"status": "unavailable", "reason": "YouTube's answer had an unexpected shape"}
    except Exception as e:  # noqa: BLE001 - classified, never printed
        status, reason = classify(e)
        body = {"status": status, "reason": reason}
    emit(body, out)
    return 0 if body.get("status") == "ok" else 1


def main():
    return run(sys.argv[1:])


# --- issue #34: snapshots, reports and growth notes ------------------------------------------------

INSIGHTS = {"snapshot", "diff", "link", "report", "due", "growth", "daily", "reach-job", "ctr-unit"}
EDL_MAX = 5_000_000


def _link(st, args, now):
    if not reads.VIDEO_ID.match(args.video):
        return {"status": "refused", "reason": "video must be an 11-character YouTube id"}
    p = Path(args.edl)
    if p.is_symlink() or not p.is_file() or p.stat().st_size > EDL_MAX:
        return {"status": "refused", "reason": "the EDL must be a plain file under 5 MB"}
    raw = p.read_bytes()
    try:
        segs = report.edl_segments(json.loads(raw))
    except ValueError as e:
        return {"status": "refused", "reason": str(e)[:120]}
    st.link_edl(args.video, report.edl_sha256(raw), segs, now)
    return {"status": "ok", "video_id": args.video, "segments": len(segs), "seconds": segs[-1]["end_s"]}


def _due(st, now):
    out = []
    for v in st.known_videos():
        if v["privacy"] not in ("public", "unlisted"):
            continue
        for m in report.MILESTONES:
            if not report.is_due(v["published"], m, now):
                continue
            rep = st.report(v["video_id"], m)
            # A partial report (built before Analytics caught up) is rebuilt once, when its window is complete.
            complete = rep is not None and rep.get("partial") and \
                now.date() >= dt.date.fromisoformat(rep["window"]["end"]) + dt.timedelta(days=report.LAG_DAYS)
            # A report built before its reach days were imported is rebuilt once they all are.
            reach_now = rep is not None and not complete and (rep.get("reach") or {}).get("status") not in (None, "ok", "before_job") \
                and reach.window_covered(st, rep["window"]["start"], rep["window"]["end"])
            if rep is None or complete or reach_now:
                out.append({"video_id": v["video_id"], "milestone": m, "title": v["title"], "rebuild": rep is not None})
    return out


def _report(st, services, video_id, milestone, now):
    vid = video_id
    if vid != "latest" and not reads.VIDEO_ID.match(vid):
        return {"status": "refused", "reason": "video must be \"latest\" or an 11-character YouTube id"}
    yt, an = services["youtube"](), services["analytics"]()
    if vid == "latest":
        v = reads.one_video(yt, "latest")
        if v["status"] != "ok":
            return v
        vid = v["video"]["id"]
    snap = st.latest_video(vid) or {}
    link = st.edl(vid)
    body = report.fetch_and_build(yt, an, vid, milestone, link["segments"] if link else None, st.titles(vid),
                                  st.reports(milestone), snap.get("thumbnail_url"), now.date(),
                                  reach_lookup=lambda v, a, b, today: reach.window(st, v, a, b, today))
    if body.get("status") == "ok":
        st.save_report(body["report"], now)
        body["text"] = report.text(body["report"])
    return body


def _reach_import(st, services, run_id, now):
    """Downloads new reach reports. Never creates a job; a failure never fails the snapshot."""
    try:
        if "reporting" not in services:
            raise auth.TokenProblem("not_set_up", "the Reporting API client isn't set up")
        body = reach.import_reports(services["reporting"](), st, run_id, now, classify)
    except reach.BadReport:
        body = {"status": "bad_format", "reason": "a reach report couldn't be read", "imported": 0}
    except Exception as e:  # noqa: BLE001 - classified, never printed
        status, reason = classify(e)
        body = {"status": status, "reason": reason, "imported": 0}
    st.add_reach_run(run_id, body["status"], body.get("reason"), body.get("imported", 0), now)
    return {**body, **st.reach_summary()}


def _reach_job(st, services, action, confirm, now):
    rep = services["reporting"]()
    jobs = reach.list_jobs(rep)
    st.set_reach_jobs(jobs, now)
    shown = [{"id": j["id"], "name": j["name"], "create_time": j["create_time"]} for j in jobs]
    base = {"report_type": reach.REPORT_TYPE, "jobs": shown, **st.reach_summary()}
    if action == "status":
        return {"status": "ok", **base, "coverage_from": reach.coverage_start(st), "last_import": st.last_reach_run()}
    if action == "create":
        if jobs:
            return {"status": "refused", "reason": "a reach job already exists; nothing was created", **base}
        if not confirm:
            return {"status": "ok", "dry_run": True, **base,
                    "would": f"create a Reporting API job for {reach.REPORT_TYPE} named {reach.JOB_NAME} on Adam's channel",
                    "undo": "jorah-youtube reach-job delete --confirm"}
        made = reach.create_job(rep)
        jobs = reach.list_jobs(rep)
        st.set_reach_jobs(jobs, now)
        return {"status": "ok", "created": {"id": reads.clean((made or {}).get("id"), 128), "name": reach.JOB_NAME},
                "jobs": [{"id": j["id"], "name": j["name"], "create_time": j["create_time"]} for j in jobs],
                "note": "the first reports arrive within about 2 days, with about 30 days of history; daily imports them",
                "undo": "jorah-youtube reach-job delete --confirm"}
    ours = [j for j in jobs if j["name"] == reach.JOB_NAME]
    if not ours:
        return {"status": "not_found", "reason": f"no reach job named {reach.JOB_NAME}; jobs with other names are left alone", **base}
    if not confirm:
        return {"status": "ok", "dry_run": True, **base, "would": f"delete {len(ours)} job(s) named {reach.JOB_NAME}",
                "keeps": "the reach days already in the store"}
    for j in ours:
        reach.delete_job(rep, j["id"])
    jobs = reach.list_jobs(rep)
    st.set_reach_jobs(jobs, now)
    return {"status": "ok", "deleted": [j["id"] for j in ours], "jobs": [{"id": j["id"], "name": j["name"]} for j in jobs],
            "keeps": "the reach days already in the store", "redo": "jorah-youtube reach-job create --confirm"}


def _ctr_unit(st, unit):
    if unit:
        st.set_meta("ctr_unit", unit)
    got, source = reach.ctr_unit(st)
    top = st.reach_ctr_max()
    return {"status": "ok", "ctr_unit": got, "source": source, "largest_raw_ctr": top,
            "check": "compare one video's impressions click-through rate in YouTube Studio (Analytics > Reach) with "
                     "jorah-youtube report for the same days, then set percent or ratio"}


def _growth(st, month, now):
    notes = growth.build(st.reports(), month, now.date())
    st.save_growth(month, notes, now)
    return {"status": "ok", "notes": notes, "text": growth.text(notes)}


def insights(args, services, out, now=None):
    now = now or store.now_utc()
    try:
        st = store.Store(args.store)
    except store.StoreRefused as e:
        emit({"status": "refused", "reason": e.reason}, out)
        return 3
    except OSError:
        emit({"status": "unavailable", "reason": "the analytics store couldn't be opened"}, out)
        return 1
    try:
        body = _insights(st, args, services, now)
    except ValueError as e:
        msg = str(e)
        body = {"status": "refused", "reason": msg[:120]} if msg.startswith(("month", "milestone", "dates")) else \
            {"status": "unavailable", "reason": "YouTube's answer had an unexpected shape"}
    except Exception as e:  # noqa: BLE001 - classified, never printed
        status, reason = classify(e)
        body = {"status": status, "reason": reason}
    finally:
        st.close()
    emit(body, out)
    return 0 if body.get("status") == "ok" else 1


def _insights(st, args, services, now):
    cmd = args.cmd
    if cmd == "diff":
        cur, prev = st.latest_two_runs()
        body = snapshot.diff(prev, st.run_videos(prev["run_id"]) if prev else {}, cur, st.run_videos(cur["run_id"]) if cur else {})
        body["reach"] = reach.diff_section(st, cur["run_id"] if cur else None)
        return body
    if cmd == "ctr-unit":
        return _ctr_unit(st, args.unit)
    if cmd == "link":
        return _link(st, args, now)
    if cmd == "due":
        due = _due(st, now)
        return {"status": "ok", "count": len(due), "due": due}
    if cmd == "report" and args.stored:
        if args.video == "latest" or not reads.VIDEO_ID.match(args.video):
            return {"status": "refused", "reason": "a stored report needs an 11-character video id"}
        rep = st.report(args.video, args.milestone)
        return {"status": "ok", "report": rep, "text": report.text(rep)} if rep else {"status": "not_found", "reason": "no stored report for that video and milestone yet"}
    if cmd == "growth" and args.stored:
        if not growth.MONTH.match(args.month):
            raise ValueError("month is YYYY-MM")
        notes = st.growth(args.month)
        return {"status": "ok", "notes": notes, "text": growth.text(notes)} if notes else {"status": "not_found", "reason": "no growth notes stored for that month"}
    if cmd == "growth":
        return _growth(st, args.month, now)
    services = services or real_services(args.token)
    if cmd == "report":
        return _report(st, services, args.video, args.milestone, now)
    if cmd == "reach-job":
        return _reach_job(st, services, args.action, args.confirm, now)
    # snapshot and daily
    status, reason, rows = snapshot.take(services["youtube"](), services["analytics"](), classify, now)
    run_id = snapshot.save(st, status, reason, rows, now)
    body = {"status": "ok", "snapshot": {"run_id": run_id, "status": status, "reason": reason, "videos": len(rows),
                                         "analytics_unknown": sum(1 for r in rows if r["analytics_status"] != "ok")}}
    body["reach"] = _reach_import(st, services, run_id, now)
    if cmd == "snapshot":
        return body if status == "ok" else {**body, "status": status, "reason": reason}
    built, failed = [], []
    for d in _due(st, now) if status == "ok" else []:
        r = _report(st, services, d["video_id"], d["milestone"], now)
        (built if r.get("status") == "ok" else failed).append({"video_id": d["video_id"], "milestone": d["milestone"], "status": r.get("status")})
    body["reports_built"], body["reports_failed"] = built, failed
    last_month = (now.date().replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    if st.growth(last_month) is None and st.reports():
        _growth(st, last_month, now)
        body["growth_notes"] = last_month
    if status != "ok":
        body["status"], body["reason"] = status, reason
    return body
