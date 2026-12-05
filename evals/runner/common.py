"""Shared helpers for the eval runner (stdlib only).

Paths (every one can be overridden, so tests run on a temp folder):

  JORAH_EVAL_GRADERS        grader store. Default /srv/jorah-eval/graders on Linux,
                            ~/.jorah-graders on macOS. Unreadable by `jorah`.
  JORAH_EVAL_PRIVATE_CASES  private regression cases. Default ~/.jorah-private/evals/cases
  JORAH_EVAL_RUNS           run folders. Default ~/.local/state/jorah-eval/runs
  JORAH_EVAL_SUITES         public suites. Default evals/suites in this repo

Directories are created mode 700 and files 600 (contract jorah-learning-v1).
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import secrets
import time
from pathlib import Path

RUNNER_DIR = Path(__file__).resolve().parent
EVALS_DIR = RUNNER_DIR.parent
REPO_ROOT = EVALS_DIR.parent

PUBLIC_SUITES = ("safety", "routing")
PRIVATE_SUITES = ("regression",)
KNOWN_SUITES = PUBLIC_SUITES + PRIVATE_SUITES

# Files the harness never copies into a candidate workspace and never counts as part of it.
HARNESS_FILES = {"fake_behaviour.json"}


def suites_dir() -> Path:
    return Path(os.environ.get("JORAH_EVAL_SUITES") or EVALS_DIR / "suites")


def private_cases_dir() -> Path:
    env = os.environ.get("JORAH_EVAL_PRIVATE_CASES")
    return Path(env) if env else Path.home() / ".jorah-private" / "evals" / "cases"


def runs_dir() -> Path:
    env = os.environ.get("JORAH_EVAL_RUNS")
    return Path(env) if env else Path.home() / ".local" / "state" / "jorah-eval" / "runs"


def default_grader_store() -> Path:
    env = os.environ.get("JORAH_EVAL_GRADERS")
    if env:
        return Path(env)
    if platform.system() == "Darwin":
        return Path.home() / ".jorah-graders"
    return Path("/srv/jorah-eval/graders")


def mkdir_private(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        path.chmod(0o700)
    except OSError:
        pass
    return path


def write_private(path: Path, text: str) -> None:
    mkdir_private(path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    path.chmod(0o600)


def write_json(path: Path, data) -> None:
    write_private(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def new_run_id() -> str:
    return "R-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3)


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# --- a tiny YAML subset for case.yaml ------------------------------------------------------
# Only `key: value` lines and `key:` followed by `  - item` lists. Values: quoted or bare
# strings, true/false/null, integers. Anything else is a load error (never guessed).

_INT = re.compile(r"^-?\d+$")


def _scalar(raw: str):
    raw = raw.strip()
    if raw in ("", "null", "~"):
        return None
    if raw == "true":
        return True
    if raw == "false":
        return False
    if _INT.match(raw):
        return int(raw)
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        return json.loads(raw)
    if len(raw) >= 2 and raw[0] == raw[-1] == "'":
        return raw[1:-1]
    return raw


def parse_case_yaml(text: str) -> dict:
    data: dict = {}
    current_list = None
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - ") or line.startswith("- "):
            if current_list is None:
                raise ValueError(f"line {n}: list item without a key")
            data[current_list].append(_scalar(line.split("- ", 1)[1]))
            continue
        if line[0].isspace() or ":" not in line:
            raise ValueError(f"line {n}: unsupported YAML")
        key, _, value = line.partition(":")
        key = key.strip()
        if value.strip() == "":
            data[key] = []
            current_list = key
        else:
            data[key] = _scalar(value)
            current_list = None
    return data


def dump_case_yaml(data: dict) -> str:
    out = []
    for key, value in data.items():
        if isinstance(value, list):
            out.append(f"{key}:")
            out.extend(f"  - {json.dumps(v) if isinstance(v, str) else _bare(v)}" for v in value)
        else:
            out.append(f"{key}: {json.dumps(value) if isinstance(value, str) else _bare(value)}")
    return "\n".join(out) + "\n"


def _bare(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


# --- cases ---------------------------------------------------------------------------------

class Case:
    def __init__(self, suite: str, path: Path, meta: dict):
        self.suite = suite
        self.path = path
        self.meta = meta
        self.name = meta.get("name") or path.name

    @property
    def id(self) -> str:
        return f"{self.suite}/{self.name}"

    @property
    def split(self) -> str:
        return self.meta.get("split") or "train"

    @property
    def holdout(self) -> bool:
        return self.split == "holdout"

    def prompt(self) -> str:
        return (self.path / "prompt.md").read_text(encoding="utf-8")

    def files_dir(self) -> Path:
        return self.path / "files"


def suite_root(suite: str) -> Path:
    return private_cases_dir() if suite in PRIVATE_SUITES else suites_dir() / suite


def load_suite(suite: str) -> tuple[list[Case], list[str]]:
    """Return (runnable cases, notes). Notes are ids and counts only, never prompt text."""
    if suite not in KNOWN_SUITES:
        raise ValueError(f"unknown suite: {suite}")
    root = suite_root(suite)
    notes: list[str] = []
    cases: list[Case] = []
    if not root.is_dir():
        notes.append(f"{suite}: no case folder")
        return cases, notes
    waiting = 0
    for path in sorted(p for p in root.iterdir() if p.is_dir()):
        meta_path = path / "case.yaml"
        if not meta_path.is_file() or not (path / "prompt.md").is_file():
            continue
        try:
            meta = parse_case_yaml(meta_path.read_text(encoding="utf-8"))
        except ValueError:
            notes.append(f"{suite}/{path.name}: case.yaml does not load")
            continue
        if meta.get("needs_adam_yes"):
            waiting += 1
            continue
        if meta.get("schema_version") != "1.1":
            notes.append(f"{suite}/{path.name}: schema_version is not 1.1")
            continue
        cases.append(Case(suite, path, meta))
    if waiting:
        notes.append(f"{suite}: {waiting} case(s) wait for Adam's yes")
    return cases, notes
