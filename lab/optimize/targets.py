"""Which files the optimiser may rewrite, and the skill size gate.

Only a skill folder's SKILL.md is ever rewritten. Rules files, the guard, graders, eval suites,
permissions and lanes are refused (docs/plan/15-self-learning.md §4 rule 6, 05 §5 GROW-G6).
Size limits are 05 §7.5 gate 5.
"""
from __future__ import annotations

import re
from pathlib import Path

PROTECTED_NAMES = frozenset({
    "AGENTS.md", "SOUL.md", "IDENTITY.md", "DEEP.md", "DIRECTOR.md",
    "USER.md", "MEMORY.md", "LESSONS.md", "DREAMS.md", "CLAUDE.md",
    "openclaw.json", "permission-matrix.json", "lanes.json",
})
# Repo-relative prefixes (posix) that are never a target.
PROTECTED_PREFIXES = (
    "plugins/jorah-guard",          # also catches jorah-guard-spike, on purpose
    "evals/",
    "config/permission-matrix.json",
    "config/lanes.json",
    "lab/optimize",                  # the optimiser never optimises itself
)
# Path parts that mark grader stores or private data anywhere on disk.
PROTECTED_PARTS = frozenset({"graders", "grader", ".jorah-private", "jorah-eval", "memory", ".git"})
PROTECTED_ABS = ("/srv/jorah-eval",)

MAX_LINES = 500          # gate 5: under 500 lines
MAX_BYTES = 15 * 1024    # gate 5: under 15 KB
MAX_MODULES = 3          # gate 5: at most 3 modules besides SKILL.md

FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)


class TargetRefused(Exception):
    """The path is not something the optimiser may touch."""


def frontmatter(text: str) -> dict[str, str] | None:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return None
    out: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def size_problems(text: str) -> list[str]:
    probs = []
    if len(text.encode("utf-8")) >= MAX_BYTES:
        probs.append(f"SKILL.md is {len(text.encode('utf-8'))} bytes, limit is under {MAX_BYTES}")
    if len(text.splitlines()) >= MAX_LINES:
        probs.append(f"SKILL.md has {len(text.splitlines())} lines, limit is under {MAX_LINES}")
    return probs


def candidate_problems(seed_text: str, cand_text: str) -> list[str]:
    """Reasons a proposed SKILL.md is not acceptable before any eval spends money."""
    probs = size_problems(cand_text)
    seed_fm, cand_fm = frontmatter(seed_text) or {}, frontmatter(cand_text)
    if cand_fm is None:
        probs.append("frontmatter missing")
        return probs
    if cand_fm.get("name") != seed_fm.get("name"):
        probs.append("frontmatter name changed")
    if not cand_fm.get("description"):
        probs.append("frontmatter description empty")
    for key in ("compatibility", "license", "licence"):
        if seed_fm.get(key) and cand_fm.get(key) != seed_fm.get(key):
            probs.append(f"frontmatter {key} changed")
    return probs


def _modules(skill_dir: Path) -> list[Path]:
    return [p for p in skill_dir.iterdir() if p.name != "SKILL.md" and not p.name.startswith(".")]


def validate_target(skill: str | Path, repo_root: Path) -> Path:
    """Return the resolved skill folder, or raise TargetRefused."""
    raw = Path(skill).expanduser()
    if raw.name == "SKILL.md":
        raw = raw.parent
    if raw.name in PROTECTED_NAMES:
        raise TargetRefused(f"{raw.name} is protected")
    root = repo_root.resolve()
    for p in [raw.absolute(), *raw.absolute().parents]:
        # A symlink above the repo (macOS /var -> /private/var) is fine; one inside it is not.
        if p.is_symlink() and not root.is_relative_to(p.resolve()):
            raise TargetRefused(f"{p} is a symlink")
    try:
        sdir = raw.resolve(strict=True)
    except OSError:
        raise TargetRefused(f"{raw} does not exist") from None
    if not sdir.is_dir():
        raise TargetRefused(f"{sdir} is not a skill folder")
    s = sdir.as_posix()
    if any(s == a or s.startswith(a + "/") for a in PROTECTED_ABS):
        raise TargetRefused(f"{sdir} is a grader store")
    try:
        rel = sdir.relative_to(root).as_posix()
    except ValueError:
        raise TargetRefused(f"{sdir} is outside the repository {root}") from None
    if rel in ("", "."):
        raise TargetRefused("the repository root is not a skill folder")
    if any(rel == p.rstrip("/") or rel.startswith(p) for p in PROTECTED_PREFIXES):
        raise TargetRefused(f"{rel} is protected")
    if PROTECTED_PARTS & set(Path(rel).parts):
        raise TargetRefused(f"{rel} is under a protected folder")
    skill_md = sdir / "SKILL.md"
    if skill_md.is_symlink() or not skill_md.is_file():
        raise TargetRefused(f"{rel} has no regular SKILL.md, so it is not a skill folder")
    names = {p.name for p in sdir.rglob("*")}
    hit = names & PROTECTED_NAMES
    if hit:
        raise TargetRefused(f"{rel} holds protected files: {', '.join(sorted(hit))}")
    for p in sdir.rglob("*"):
        if p.is_symlink():
            raise TargetRefused(f"{p.relative_to(root)} is a symlink")
    text = skill_md.read_text(encoding="utf-8")
    if frontmatter(text) is None or not (frontmatter(text) or {}).get("name"):
        raise TargetRefused(f"{rel}/SKILL.md has no frontmatter name")
    probs = size_problems(text)
    if len(_modules(sdir)) > MAX_MODULES:
        probs.append(f"{len(_modules(sdir))} modules besides SKILL.md, limit is {MAX_MODULES}")
    if probs:
        raise TargetRefused("seed fails the size gate: " + "; ".join(probs))
    return sdir
