"""Edits hud.signedOff in the runner allowlist (ADR 0019, layer 3, rule 4). Called by
scripts/mac/hud-signoff.sh, which Adam runs with sudo; jorah-build can't write the file.

  python3 -I hud_signoff.py add <sha> <allowlist>      -> new JSON on stdout
  python3 -I hud_signoff.py remove <sha> <allowlist>   -> new JSON on stdout
  python3 -I hud_signoff.py list <allowlist>           -> one SHA per line
"""

from __future__ import annotations

import json
import re
import sys

SHA_RE = re.compile(r"^[0-9a-f]{40}\Z")  # as services/ios-runner/ios_runner/config.py


def check_sha(sha: str) -> str:
    if not isinstance(sha, str) or not SHA_RE.match(sha):
        raise ValueError("not a full commit SHA: give all 40 lower-case hex characters")
    return sha


def _hud(data) -> dict:
    if not isinstance(data, dict) or "projects" not in data:
        raise ValueError("the file is not a runner allowlist")
    hud = data.get("hud")
    if not isinstance(hud, dict):
        raise ValueError("the allowlist has no hud entry; install one first (services/ios-runner/README.md)")
    signed = hud.get("signedOff", [])
    if not isinstance(signed, list) or not all(isinstance(s, str) and SHA_RE.match(s) for s in signed):
        raise ValueError("hud.signedOff is malformed; fix it by hand before signing off")
    return hud


def listed(text: str) -> list:
    return list(_hud(json.loads(text)).get("signedOff", []))


def apply(text: str, action: str, sha: str) -> str:
    check_sha(sha)
    data = json.loads(text)
    hud = _hud(data)
    signed = list(hud.get("signedOff", []))
    if action == "add":
        if sha in signed:
            raise ValueError(f"{sha} is already signed off")
        signed.append(sha)
    elif action == "remove":
        if sha not in signed:
            raise ValueError(f"{sha} is not signed off")
        signed.remove(sha)
    else:
        raise ValueError("action must be add or remove")
    hud["signedOff"] = signed
    return json.dumps(data, indent=2) + "\n"


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        if len(argv) == 2 and argv[0] == "list":
            with open(argv[1], encoding="utf-8") as f:
                for sha in listed(f.read()):
                    print(sha)
            return 0
        if len(argv) == 3 and argv[0] in ("add", "remove"):
            with open(argv[2], encoding="utf-8") as f:
                sys.stdout.write(apply(f.read(), argv[0], argv[1]))
            return 0
    except (OSError, ValueError) as e:
        sys.stderr.write("Stopped: %s\n" % e)
        return 1
    sys.stderr.write(__doc__ or "")
    return 2


if __name__ == "__main__":
    sys.exit(main())
