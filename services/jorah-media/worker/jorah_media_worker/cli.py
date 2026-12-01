"""jorah-media-worker run | once | probe | status [--json]"""
import argparse
import fcntl
import json
import os
import signal
import sys
import time
from pathlib import Path

from . import probe as probe_mod
from .worker import Worker, default_run, load_config, read_json

SYSTEM_CONFIG = Path("/etc/jorah-media/worker.json")


def _lock(root):
    """One worker at a time: a second one refuses instead of racing the first."""
    path = Path(root) / "state" / "worker.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise SystemExit("another jorah-media-worker is running") from None
    return fd


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jorah-media-worker", description=__doc__)
    ap.add_argument("--config", type=Path, default=None,
                    help=f"JSON config (default {SYSTEM_CONFIG} when it exists)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="process takes until stopped (the service)")
    sub.add_parser("once", help="one pass over the spool, then exit")
    sub.add_parser("probe", help="check NVENC and CUDA; writes state/worker-probe.json")
    st = sub.add_parser("status", help="print state/worker.json")
    st.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    path = args.config or (SYSTEM_CONFIG if SYSTEM_CONFIG.is_file() else None)
    cfg = load_config(path)
    root = Path(cfg["root"])

    if args.cmd == "status":
        state = read_json(root / "state" / "worker.json")
        if state is None:
            print("unknown: no readable state/worker.json (has the worker run?)")
            return 2
        if args.json:
            print(json.dumps(state, indent=1, sort_keys=True))
        else:
            for slug, t in sorted((state.get("takes") or {}).items()):
                print(f"{slug}: {t.get('stage')} {t.get('state')}: {t.get('message')}")
        return 0

    if args.cmd == "probe":
        res = probe_mod.probe(cfg, default_run, time.time, root)
        print(json.dumps(res, indent=1, sort_keys=True))
        return 0

    fd = _lock(root)
    try:
        w = Worker(cfg)
        if args.cmd == "once":
            w.once()
            return 0
        stopping = []
        signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
        signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
        try:
            probe_mod.probe(cfg, default_run, time.time, root)
        except Exception as e:  # the probe only informs; it never stops the worker
            print(f"probe failed: {e}", file=sys.stderr)
        w.log(f"worker started, root {root}")
        w.run_forever(lambda: bool(stopping))
        w.log("worker stopped")
        return 0
    finally:
        os.close(fd)
