#!/usr/bin/env python3
"""Data-boundary report (issue #38): what leaves the PC, and to where.

Read-only. For each model, plugin, channel and service in config/boundaries.json it prints
whether data leaves the PC (local / leaves / unknown), where it goes, what kind of data, and
whether it is live, installed-off, source-only or unknown.

Modes:
  (default)         repo only: boundary from the registry, status "not checked".
  --values FILE     status from a JSON map of config path -> value (fixtures, a saved scratch run).
  --live            status from `openclaw --profile P config get <path> --json`, non-secret paths
                    only. Running it against the live profile waits for Adam's yes.

Rules: a value that can't be read is unknown, never local. Never reads openclaw.json or secrets.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
REGISTRY = REPO / "config" / "boundaries.json"

# Paths the script refuses to ask for, even redacted.
SECRET_RE = re.compile(r"(token|secret|password|passwd|apikey|api_key|key$|\.key\b|auth|credential|cookie)", re.I)
UNREADABLE = "<unreadable>"  # in a --values file: the read failed


class Unset:
    """A path the config doesn't set (config get exits 1)."""


UNSET = Unset()


class ReadError(Exception):
    pass


def check_path(path: str) -> None:
    if SECRET_RE.search(path):
        raise ValueError(f"refusing a secret-looking config path: {path}")


class ValuesSource:
    """Config values from a JSON file. A missing key is unset; "<unreadable>" is a failed read."""

    basis = "values"

    def __init__(self, values: dict):
        self.values = values

    def get(self, path: str):
        check_path(path)
        if path not in self.values:
            return UNSET
        v = self.values[path]
        if v == UNREADABLE:
            raise ReadError(path)
        return v


class LiveSource:
    """Config values through `openclaw --profile P config get <path> --json` (redacted snapshot)."""

    basis = "live"

    def __init__(self, openclaw: str, profile: str, timeout: float = 30.0):
        self.cmd = shlex.split(openclaw) + ["--profile", profile, "config", "get"]
        self.timeout = timeout
        self.cache: dict = {}

    def get(self, path: str):
        check_path(path)
        if path in self.cache:
            return self.cache[path]
        try:
            p = subprocess.run(self.cmd + [path, "--json"], capture_output=True, text=True,
                               timeout=self.timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ReadError(f"{path}: {type(e).__name__}") from None
        if p.returncode == 1 and _is_unset(p.stdout):
            v = UNSET
        elif p.returncode != 0:
            raise ReadError(f"{path}: exit {p.returncode}")
        else:
            try:
                v = json.loads(p.stdout)
            except json.JSONDecodeError:
                raise ReadError(f"{path}: not JSON") from None
            if isinstance(v, dict) and "path" in v and "value" in v:
                v = v["value"]
        self.cache[path] = v
        return v


def _is_unset(stdout: str) -> bool:
    """config get --json exits 1 with a failure envelope for unset and unknown paths."""
    try:
        env = json.loads(stdout)
    except json.JSONDecodeError:
        return False
    text = json.dumps(env).lower()
    return any(w in text for w in ("unset", "not set", "not found", "unknown path", "no value"))


def _id_on_paths(pid: str, paths) -> bool:
    return isinstance(paths, list) and any(isinstance(p, str) and os.path.basename(p.rstrip("/")) == pid for p in paths)


def probe(entry: dict, src, providers: dict) -> dict:
    """Returns {status, boundary, destination, why} for one entry."""
    pr = entry.get("probe", {"type": "outside"})
    t = pr.get("type")
    out = {"status": "unknown", "boundary": entry["boundary"], "destination": entry["destination"], "why": ""}
    try:
        if t == "outside":
            out["why"] = "not in OpenClaw config"
        elif t == "plugin":
            pid = pr["id"]
            allow = src.get("plugins.allow")
            paths = src.get("plugins.load.paths")
            enabled = src.get(f"plugins.entries.{pid}.enabled")
            if isinstance(allow, Unset):
                out["why"] = "plugins.allow unset: any found plugin may load"
            elif not isinstance(allow, list):
                raise ReadError("plugins.allow is not a list")
            elif pid not in allow and not _id_on_paths(pid, paths):
                out["status"], out["why"] = "source-only", "not in plugins.allow or plugins.load.paths"
            elif enabled is False:
                out["status"], out["why"] = "installed-off", f"plugins.entries.{pid}.enabled = false"
            elif pid in allow:
                out["status"], out["why"] = "live", "in plugins.allow"
            else:
                out["status"], out["why"] = "installed-off", "on a load path, not in plugins.allow"
        elif t == "section":
            path = pr["path"]
            enabled = src.get(f"{path}.enabled")
            marker = src.get(f"{path}.{pr['marker']}") if pr.get("marker") else UNSET
            if enabled is False:
                out["status"], out["why"] = "installed-off", f"{path}.enabled = false"
            elif enabled is True or not isinstance(marker, Unset):
                out["status"], out["why"] = "live", f"{path} configured"
            else:
                out["status"], out["why"] = "source-only", f"{path} not configured"
        elif t == "flag":
            v = src.get(pr["path"])
            if v is True:
                out["status"], out["why"] = "live", f"{pr['path']} = true"
            elif v is False or isinstance(v, Unset):
                out["status"], out["why"] = "installed-off", f"{pr['path']} off or unset"
            else:
                raise ReadError(f"{pr['path']}: not a boolean")
        elif t == "set":
            v = src.get(pr["path"])
            if isinstance(v, Unset) or v in ("", None):
                out["status"], out["why"] = "source-only", f"{pr['path']} unset"
            else:
                out["status"], out["why"] = "live", f"{pr['path']} set"
        elif t == "model":
            v = src.get(pr["path"])
            if isinstance(v, Unset) or not isinstance(v, str) or "/" not in v:
                out["boundary"], out["why"] = "unknown", f"{pr['path']} unset or unreadable"
            else:
                provider, model = v.split("/", 1)
                p = providers.get(provider)
                out["status"], out["why"] = "live", v
                if p:
                    out["boundary"], out["destination"] = p["boundary"], p["destination"]
                else:
                    out["boundary"], out["destination"] = "unknown", f"provider {provider!r} not in registry"
        elif t == "provider":
            v = src.get(pr["path"])
            if isinstance(v, Unset) or not isinstance(v, str):
                out["boundary"], out["why"] = "unknown", f"{pr['path']} unset or unreadable"
            else:
                out["status"], out["why"] = "live", f"{pr['path']} = {v}"
                if v not in pr.get("local", []):
                    out["boundary"], out["destination"] = "unknown", f"provider {v!r} not known local"
        else:
            out["why"] = f"unknown probe type {t!r}"
    except ReadError as e:
        out["status"], out["why"] = "unknown", f"read failed: {e}"
    # A failed read never shows as local.
    if out["status"] == "unknown" and out["boundary"] == "local":
        out["boundary"] = "unknown"
    return out


def build(registry: dict, src, repo: Path = REPO) -> list[dict]:
    providers = registry.get("providers", {})
    rows = []
    for e in registry["entries"]:
        missing = [s for s in e.get("source", []) if not (repo / s).exists()]
        row = {k: e.get(k) for k in ("id", "kind", "name", "data", "note")}
        row["private"] = bool(e.get("private"))
        if missing:
            row.update(status="unknown", boundary="unknown", destination=e["destination"],
                       why=f"source missing: {', '.join(missing)}")
        elif src is None:
            row.update(status="not checked", boundary=e["boundary"], destination=e["destination"],
                       why="repo only")
        else:
            row.update(probe(e, src, providers))
        rows.append(row)
    return rows


def summary(rows: list[dict]) -> dict:
    leaves_live = [r["id"] for r in rows if r["boundary"] == "leaves" and r["status"] == "live"]
    unknown = [r["id"] for r in rows if "unknown" in (r["boundary"], r["status"])]
    private_live = [r["id"] for r in rows if r["private"] and r["status"] == "live"]
    private_unknown = [r["id"] for r in rows if r["private"] and r["status"] in ("unknown", "not checked")]
    if private_live:
        gate = "private connector live: " + ", ".join(private_live)
    elif private_unknown:
        gate = "unknown: " + ", ".join(private_unknown) + " not read"
    else:
        gate = "no private connector live"
    if any(r["boundary"] == "unknown" for r in rows):
        overall = "unknown"
    elif any(r["boundary"] == "leaves" for r in rows):
        overall = "mixed" if any(r["boundary"] == "local" for r in rows) else "cloud"
    else:
        overall = "local-only"
    return {"overall": overall, "leaves_live": leaves_live, "unknown": unknown, "m3_gate": gate}


def render(rows: list[dict], basis: str) -> str:
    s = summary(rows)
    lines = [
        "# Data-boundary report",
        "",
        f"Basis: {basis}. Overall: **{s['overall']}**. M3 gate (nothing private connects): **{s['m3_gate']}**.",
        f"Leaves the PC and live: {', '.join(s['leaves_live']) or 'none'}.",
        f"Unknown: {', '.join(s['unknown']) or 'none'}.",
        "",
        "| Kind | Name | Leaves PC | Destination | Data | Status | Why |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        name = r["name"] + (" (private)" if r["private"] else "")
        why = r["why"] + (f"; {r['note']}" if r.get("note") else "")
        lines.append(f"| {r['kind']} | {name} | {r['boundary']} | {r['destination']} | "
                     f"{', '.join(r['data'])} | {r['status']} | {why} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--registry", type=Path, default=REGISTRY)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--values", type=Path, help="JSON map of config path -> value")
    g.add_argument("--live", action="store_true", help="read through openclaw config get")
    ap.add_argument("--profile", default="jorah-dev")
    ap.add_argument("--openclaw", default="openclaw", help="command that runs openclaw (may include ssh)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    registry = json.loads(a.registry.read_text())
    if a.values:
        src = ValuesSource(json.loads(a.values.read_text()))
        basis = f"values file {a.values.name}"
    elif a.live:
        src = LiveSource(a.openclaw, a.profile)
        basis = f"live, profile {a.profile}"
    else:
        src, basis = None, "repo only, nothing read live"
    rows = build(registry, src)
    if a.json:
        print(json.dumps({"basis": basis, "summary": summary(rows), "rows": rows}, indent=2))
    else:
        sys.stdout.write(render(rows, basis))
    return 0


if __name__ == "__main__":
    sys.exit(main())
