"""jorah-youtube: phase A of Jorah on YouTube (ADR 0013 point 7, issue #31). Read-only scopes.

  sign-in --client-secrets FILE   Adam only, in a Terminal attached to no agent: saves the token
  channel                         the channel summary
  videos [--max N]                the newest uploads with public counters
  analytics [--video ID|latest]   per-video analytics and traffic sources
  retention [--video ID|latest]   the retention curve
  reporting-check                 which Reporting API report types the channel is offered
  pack                            the upload pack; reads its spec as JSON on stdin

Every read prints one JSON object on stdout: {"v": 1, "status": ...}. Failures are classified
(signed_out, not_set_up, quota, unavailable, refused, not_found); no traceback, Google error text,
token or client secret is ever printed.
"""
import argparse
import json
import os
import sys

from . import auth, pack, reads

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
    return p


def run(argv, services=None, stdin=None, out=None):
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
