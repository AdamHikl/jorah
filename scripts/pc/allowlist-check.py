#!/usr/bin/env python3
"""Refuse an alsoAllow patch that would drop or add tools other than the ones it means to.

A merge patch replaces main's whole alsoAllow list, so a list copied from an older read silently
removes tools added since (2026-11-30: the 7 youtube_* tools). Run on the PC before the dry run:

  openclaw --profile jorah config get agents.entries.main.tools.sandbox.tools.alsoAllow \
    | python3 scripts/pc/allowlist-check.py config/pc/agentmemory-off.patch.json5 --drop 'agentmemory__*'

Exit 0 when the live list minus the --drop entries (plus any --add entries) equals the patch's list
as a set; otherwise exit 1 and print the tool names that differ (names only, no config values).
"""
import argparse
import json
import re
import sys
from pathlib import Path


def patch_list(text):
    text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
    m = re.search(r"alsoAllow:\s*\[(.*?)\]", text, flags=re.S)
    if not m:
        raise ValueError("no alsoAllow array in the patch")
    return re.findall(r'"([^"]+)"', m.group(1))


def compare(live, patch, drop=(), add=()):
    expected = (set(live) - set(drop)) | set(add)
    got = set(patch)
    return sorted(expected - got), sorted(got - expected)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("patch")
    ap.add_argument("--drop", action="append", default=[])
    ap.add_argument("--add", action="append", default=[])
    args = ap.parse_args(argv)
    live = json.load(sys.stdin)
    plist = patch_list(Path(args.patch).read_text(encoding="utf-8"))
    dupes = sorted({t for t in plist if plist.count(t) > 1})
    missing, extra = compare(live, plist, args.drop, args.add)
    if missing or extra or dupes:
        if missing:
            print("REFUSE: the patch would remove live tools:", ", ".join(missing))
        if extra:
            print("REFUSE: the patch would add tools not asked for:", ", ".join(extra))
        if dupes:
            print("REFUSE: duplicate entries in the patch:", ", ".join(dupes))
        return 1
    print(f"OK: live {len(live)} entries, patch {len(plist)} entries, "
          f"dropped {', '.join(args.drop) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
