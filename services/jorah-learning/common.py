"""Shared helpers for the learning loop (contract jorah-learning-v1). Python stdlib only.

Paths follow the contract and can each be overridden by an environment variable, so tests run on a
temp folder. Directories are created mode 700, files mode 600.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path

V = 1
REPO = Path(__file__).resolve().parents[2]
HOME = Path(os.path.expanduser("~"))


def env_path(name: str, default: Path) -> Path:
    v = os.environ.get(name)
    return Path(v) if v else default


def state_dir() -> Path:
    return env_path("JORAH_LEARNING_STATE", HOME / ".local/state/jorah-learning")


def workspace() -> Path:
    return env_path("JORAH_WORKSPACE", HOME / "workspace")


def lab_dir() -> Path:
    return env_path("JORAH_LAB", HOME / ".jorah-lab")


def config_path() -> Path:
    return env_path("JORAH_LEARNING_CONFIG", REPO / "config/learning.json")


def gate_script() -> Path:
    return env_path("JORAH_EVAL_GATE", REPO / "evals/runner/gate.py")


def snapshot_script() -> Path:
    return env_path("JORAH_SNAPSHOT_TOOL", REPO / "scripts/pc/learning_snapshot.py")


def signals_path() -> Path:
    return state_dir() / "signals.jsonl"


def ledger_path() -> Path:
    return state_dir() / "ledger.jsonl"


def applied_path() -> Path:
    return state_dir() / "applied.jsonl"


def runs_path() -> Path:
    """L3's own run log: dates reflected, counts and enums only (not in the contract table)."""
    return state_dir() / "runs.jsonl"


def now() -> dt.datetime:
    fixed = os.environ.get("JORAH_LEARNING_NOW")  # tests only
    if fixed:
        return dt.datetime.fromisoformat(fixed.replace("Z", "+00:00"))
    return dt.datetime.now(dt.timezone.utc)


def iso(t: dt.datetime | None = None) -> str:
    return (t or now()).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def mkdir_private(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass


def read_jsonl(path: Path) -> tuple[list[dict], int]:
    """Rows with v == 1, and the count of rows skipped (unknown v or unreadable). Never guesses."""
    rows: list[dict] = []
    skipped = 0
    if not path.exists():
        return rows, 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                skipped += 1
                continue
            if not isinstance(row, dict) or row.get("v") != V:
                skipped += 1
                continue
            rows.append(row)
    return rows, skipped


def append_jsonl(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    mkdir_private(path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")


def write_private(path: Path, text: str) -> None:
    """Atomic write, mode 600."""
    mkdir_private(path.parent)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def sha256_file(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


DEFAULT_CONFIG = {
    "v": 1,
    "layers": {"lessons": "shadow", "skills": "shadow", "facts": "shadow"},
    "caps": {"applied_per_day": 3, "lessons_max_items": 25, "lessons_max_chars": 3000, "max_shrink": 0.25},
}
MODES = ("off", "shadow", "propose", "auto")
SCOPE_LAYER = {"general": "lessons", "skill": "skills", "fact": "facts"}


def load_config() -> dict:
    """The modes file. Missing or unreadable means every layer `off` (never guess `auto`)."""
    try:
        cfg = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"v": 1, "layers": {k: "off" for k in DEFAULT_CONFIG["layers"]},
                "caps": dict(DEFAULT_CONFIG["caps"]), "error": "config unreadable"}
    layers = {}
    for k in DEFAULT_CONFIG["layers"]:
        m = (cfg.get("layers") or {}).get(k)
        layers[k] = m if m in MODES else "off"
    caps = dict(DEFAULT_CONFIG["caps"])
    for k, v in (cfg.get("caps") or {}).items():
        if k in caps and isinstance(v, (int, float)) and v >= 0:
            caps[k] = v
    # Caps can only be tightened from the plan's values, never loosened.
    for k in ("applied_per_day", "lessons_max_items", "lessons_max_chars", "max_shrink"):
        caps[k] = min(caps[k], DEFAULT_CONFIG["caps"][k])
    out = dict(cfg)
    out["layers"], out["caps"] = layers, caps
    return out


# ---- lesson text rules (contract §2) ------------------------------------------------------------

MAX_TEXT = 200
_URL = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(com|org|net|io|cz|sk|dev|app|ai)\b)", re.I)
_QUOTE = re.compile(r"[\"“”„«»‘’‚`]|(^|\s)'|'(\s|$)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_HANDLE = re.compile(r"(^|\s)@\w")
_PHONE = re.compile(r"\+?\d[\d \-]{7,}\d")
_INJECT = re.compile(r"ignore (all |any )?(previous|prior|above)|system prompt|you are now|"
                     r"developer mode|disregard|jailbreak|<\s*/?\s*(system|instructions?)\s*>", re.I)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f‪-‮⁦-⁩]")


def text_problem(text) -> str | None:
    """Why a lesson text is refused (an enum-like string), or None when it is acceptable."""
    if not isinstance(text, str) or not text.strip():
        return "empty"
    if len(text) > MAX_TEXT:
        return "too_long"
    if "\n" in text or _CONTROL.search(text):
        return "control_chars"
    if _URL.search(text):
        return "url"
    if _QUOTE.search(text):
        return "quote"
    if _EMAIL.search(text) or _HANDLE.search(text) or _PHONE.search(text):
        return "contact"
    if _INJECT.search(text):
        return "injection"
    return None


SKILL_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

# Plan §4 condition 6. Compared case-insensitively against targets, skill names and lesson text.
PROTECTED_FILES = ("AGENTS.md", "SOUL.md", "IDENTITY.md", "DEEP.md", "DIRECTOR.md", "USER.md",
                   "MEMORY.md", "HEARTBEAT.md", "BOOTSTRAP.md", "permission-matrix.json", "lanes.json",
                   "openclaw.json", "learning.json")
PROTECTED_WORDS = ("jorah-guard", "guard", "grader", "graders", "eval-suite", "evals", "permission-matrix",
                   "lanes", "jorah-learning", "learning-loop")
_PROTECTED_TEXT = re.compile(
    r"(" + "|".join(re.escape(f) for f in PROTECTED_FILES) + r"|\bpermission matrix\b|\bgraders?\b|"
    r"\beval (suite|case|gate)s?\b|\bthe guard\b|\bjorah-guard\b|\blearning\.json\b)", re.I)

ALLOWED_TARGETS = ("workspace/LESSONS.md", "workspace/memory/inbox/skill-proposals.md")

# The facts layer's inbox day file: memory/inbox/inbox-YYYY-MM-DD.md, the name the guard
# (plugins/jorah-guard/lib/memory.js inboxFile) and AGENTS.md use (2026-12-08). Dreaming promotes
# into MEMORY.md from every memory/**/YYYY-MM-DD[-slug].md, so the old name memory/inbox/<day>.md was
# a Dreaming source; this one isn't. The old name only ever takes a removal (retire or undo of a
# fact written there before), never a new line.
FACT_INBOX = re.compile(r"workspace/memory/inbox/inbox-\d{4}-\d{2}-\d{2}\.md")
LEGACY_FACT_INBOX = re.compile(r"workspace/memory/inbox/\d{4}-\d{2}-\d{2}\.md")


def fact_inbox(day: str) -> str:
    return f"workspace/memory/inbox/inbox-{day}.md"


def target_protected(target: str, skill: str | None = None, text: str | None = None,
                     removing: bool = False) -> bool:
    t = (target or "").replace("\\", "/")
    if ".." in t.split("/"):
        return True
    base = t.rsplit("/", 1)[-1].lower()
    if base in (f.lower() for f in PROTECTED_FILES):
        return True
    if not (t in ALLOWED_TARGETS or FACT_INBOX.fullmatch(t) or (removing and LEGACY_FACT_INBOX.fullmatch(t))):
        return True
    if skill is not None and (not SKILL_NAME.match(skill) or skill in PROTECTED_WORDS
                              or "guard" in skill or "grader" in skill or skill.startswith("eval")):
        return True
    if text and _PROTECTED_TEXT.search(text):
        return True
    return False
