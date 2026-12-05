"""Write the winning SKILL.md to a new local branch through a temporary worktree.

Never pushes, never checks out anything in the caller's worktree, never moves its branch.
The commit may touch only the skill's SKILL.md and the report under docs/evidence/learning/optimize/.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


class BranchError(Exception):
    pass


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env)
    if check and p.returncode != 0:
        raise BranchError(f"git {args[0]} failed: {p.stderr.strip()[:300]}")
    return p


def repo_root(path: Path) -> Path:
    return Path(_git(path, "rev-parse", "--show-toplevel").stdout.strip()).resolve()


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    return s[:60] or "skill"


def free_branch_name(repo: Path, base: str) -> str:
    name, n = base, 1
    while _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}", check=False).returncode == 0:
        n += 1
        name = f"{base}-{n}"
    return name


def write_branch(repo: Path, skill_rel: str, skill_text: str, report_text: str, date: str) -> dict:
    skill_name = slug(Path(skill_rel).name)
    branch = free_branch_name(repo, f"jorah-opt/{skill_name}-{date}")
    report_rel = f"docs/evidence/learning/optimize/{skill_name}-{date}/report.md"
    if _git(repo, "check-ref-format", f"refs/heads/{branch}", check=False).returncode != 0:
        raise BranchError(f"bad branch name {branch}")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    tmp = Path(tempfile.mkdtemp(prefix="jorah-opt-wt-"))
    wt = tmp / "wt"
    _git(repo, "worktree", "add", "--quiet", "-b", branch, str(wt), base)
    try:
        (wt / skill_rel / "SKILL.md").write_text(skill_text, encoding="utf-8")
        rp = wt / report_rel
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(report_text, encoding="utf-8")
        _git(wt, "add", "--", f"{skill_rel}/SKILL.md", report_rel)
        staged = set(_git(wt, "diff", "--cached", "--name-only").stdout.split())
        allowed = {f"{skill_rel}/SKILL.md", report_rel}
        if not staged or not staged <= allowed:
            raise BranchError(f"unexpected paths staged: {sorted(staged - allowed)}")
        _git(wt, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m",
             f"Optimised {skill_name} skill (lab/optimize, not merged)\n\n"
             f"Candidate from the offline GEPA optimiser. Adam merges or rejects.\n"
             f"Report: {report_rel}\n")
        head = _git(wt, "rev-parse", "HEAD").stdout.strip()
    except Exception:
        _git(repo, "worktree", "remove", "--force", str(wt), check=False)
        _git(repo, "branch", "-D", branch, check=False)
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    _git(repo, "worktree", "remove", "--force", str(wt), check=False)
    shutil.rmtree(tmp, ignore_errors=True)
    return {"branch": branch, "commit": head, "base": base, "report_path": report_rel}
