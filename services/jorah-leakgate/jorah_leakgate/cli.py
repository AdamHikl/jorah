"""Command line for the leak gate. Exit 0 only on pass; 1 on a hit; 2 when anything is unknown."""
import argparse
import sys

from . import config, gate


def _print(rec, out):
    print(f"leak gate: {rec['status']}")
    for h in rec.get("hits", []):
        span = f"{h['at']:.2f}s" if h["until"] == h["at"] else f"{h['at']:.2f}-{h['until']:.2f}s"
        print(f"  HIT {h['rule']} in {h['source']} at {span} ({h['hint']})", file=out)
    for p in rec.get("problems", []):
        print(f"  UNKNOWN {p}", file=out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jorah-leakgate")
    ap.add_argument("--config", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render", help="gate a final render and its transcript")
    r.add_argument("video")
    r.add_argument("--transcript", required=True)
    r.add_argument("--out", required=True, help="where gates.json goes")
    t = sub.add_parser("take", help="early check of a take's proxies from the intake spool")
    t.add_argument("take_dir")
    t.add_argument("--transcript")
    t.add_argument("--out", required=True)
    c = sub.add_parser("cleared", help="exit 0 only if gates.json passed this exact file")
    c.add_argument("gates")
    c.add_argument("video")
    a = ap.parse_args(argv)

    try:
        cfg = config.load(a.config or config.default_path())
    except (OSError, ValueError) as e:
        print(f"leak gate: unknown\n  UNKNOWN config: {e}", file=sys.stderr)
        return 2
    if a.cmd == "cleared":
        ok, why = gate.cleared(a.gates, a.video)
        print("cleared" if ok else f"not cleared: {why}")
        return 0 if ok else 1
    if a.cmd == "render":
        rec = gate.check(a.video, a.transcript, cfg)
    else:
        rec = gate.check_take(a.take_dir, a.transcript, cfg)
    gate.write(rec, a.out)
    _print(rec, sys.stdout)
    for name, clip in rec.get("clips", {}).items():
        print(f" clip {name}:")
        _print(clip, sys.stdout)
    return gate.EXIT.get(rec["status"], 2)
