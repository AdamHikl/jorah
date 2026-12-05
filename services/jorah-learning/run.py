"""Nightly learning run (plan 15 §3): reflect, then promote, then the weekly digest. One run at a
time (a flock on <state>/run.lock; a second run exits 75 at once). `--dry-run` writes nothing.

Usage: python3 -I run.py [--dry-run] [--date YYYY-MM-DD] [--json]
Exit: 0 ok, 1 a step reported an error or unknown, 75 another run holds the lock.
"""
from __future__ import annotations

import sys as _sys, pathlib as _pl; _sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))  # -I drops it

import argparse
import json
import sys

import common
import digest
import lock
import promote
import reflect


def run(dry_run: bool = False, day: str | None = None) -> dict:
    out = {"v": 1, "ts": common.iso(), "dry_run": dry_run}
    with lock.held() as ok:
        if not ok:
            out["status"] = "locked"
            return out
        cfg = common.load_config()
        if all(m == "off" for m in cfg["layers"].values()):
            out["reflect"] = {"status": "skipped_all_off"}
        else:
            out["reflect"] = reflect.run(day, dry_run)
        out["promote"] = promote.Promoter(dry_run).run()
        out["digest"] = digest.run(None, dry_run) if not dry_run else {"status": "ok", "dry_run": True}
    bad = [k for k in ("reflect", "promote", "digest")
           if out[k].get("status") not in ("ok", "skipped_already_done", "skipped_all_off")]
    out["status"] = "ok" if not bad else "errors"
    out["steps_with_errors"] = bad
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--date")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    out = run(a.dry_run, a.date)
    if out["status"] == "locked":
        print(json.dumps({"status": "locked"}))
        return 75
    print(json.dumps(out, ensure_ascii=False) if a.json else
          f"learning run: {out['status']} (reflect {out['reflect'].get('status')}, "
          f"promote {out['promote'].get('status')}, digest {out['digest'].get('status')})")
    return 0 if out["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
