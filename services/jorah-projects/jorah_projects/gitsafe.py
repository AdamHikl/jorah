"""Git in a work repo that a sandboxed Claude Code run wrote, run by the runner outside the sandbox.

The repo is untrusted. Its .git/config could name hooks, an fsmonitor, filter or merge drivers, an
ssh command or an include: any of them would run code as jorah outside the sandbox. So:

- Before any git command, .git/config is parsed as a plain file (`git config --file`, which runs
  nothing) and every key must be on ALLOWED. Anything else refuses the run. `.git` must be a real
  folder (not a `gitdir:` file) with no `commondir`, and no `config.worktree` but an empty one:
  Claude Code's sandbox leaves an empty `.git/config.worktree` behind in every repo it works in
  (seen in all of ~/work on 2026-11-21), and git reads that file only with
  extensions.worktreeConfig, which ALLOWED refuses.
- Every git command, and every git that gitleaks starts, gets global and system config switched
  off and the dangerous keys pinned through GIT_CONFIG_COUNT (hooks to /dev/null, no fsmonitor, no
  pager, no credential helper, no editor).
"""

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

RUNNER_NAME = "Jorah runner"
RUNNER_EMAIL = "jorah@localhost"

PINNED = [
    ("core.hooksPath", "/dev/null"),
    ("core.fsmonitor", "false"),
    ("core.pager", "cat"),
    ("core.editor", "true"),
    ("core.sshCommand", "false"),
    ("core.askPass", ""),
    ("credential.helper", ""),
    ("diff.external", ""),
    ("merge.renormalize", "false"),
    ("commit.gpgSign", "false"),
    ("tag.gpgSign", "false"),
    ("gc.auto", "0"),
    ("maintenance.auto", "false"),
    ("protocol.allow", "never"),
    ("protocol.file.allow", "always"),
    ("submodule.recurse", "false"),
    ("safe.bareRepository", "explicit"),
]

ALLOWED = [
    re.compile(r"^core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks)$"),
    re.compile(r"^extensions\.objectformat$"),
    re.compile(r"^remote\.(github|origin)\.(url|fetch)$"),
    re.compile(r"^branch\..+\.(remote|merge)$"),
    re.compile(r"^jorah\.[a-z0-9]+$"),
    re.compile(r"^user\.(name|email)$"),
]


class GitError(RuntimeError):
    pass


class UnsafeRepo(RuntimeError):
    pass


def base_env(home):
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_AUTHOR_NAME": RUNNER_NAME,
        "GIT_AUTHOR_EMAIL": RUNNER_EMAIL,
        "GIT_COMMITTER_NAME": RUNNER_NAME,
        "GIT_COMMITTER_EMAIL": RUNNER_EMAIL,
        "GIT_CONFIG_COUNT": str(len(PINNED)),
    }
    for i, (key, value) in enumerate(PINNED):
        env[f"GIT_CONFIG_KEY_{i}"] = key
        env[f"GIT_CONFIG_VALUE_{i}"] = value
    return env


# Never committed by the runner's leftover commit, whatever the repo's .gitignore says: dependency,
# build and cache output. On 2026-12-07 a partaci job left backend/node_modules and web/dist in a
# repo whose .gitignore lacked them, and `git add -A` made one 30,310-file commit of them.
JUNK_DIRS = frozenset({
    "node_modules", "bower_components", "jspm_packages", ".pnpm-store", ".yarn-cache",
    "dist", "build", ".next", ".nuxt", ".svelte-kit", ".turbo", ".parcel-cache", ".vite", ".angular",
    ".expo", ".cache", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".tox", ".nox", ".eggs", ".gradle", "DerivedData", "Pods", ".build", ".dart_tool", ".terraform",
})
JUNK_SUFFIXES = (".pyc", ".pyo", ".egg-info")
JUNK_FILES = frozenset({".DS_Store", "Thumbs.db"})

# What one leftover commit may hold. Over either, the runner commits nothing and leaves the changes
# for review: a job that meant to commit that much commits it itself.
LEFTOVER_MAX_FILES = 500
LEFTOVER_MAX_BYTES = 20 << 20


def junk_dir(rel):
    """The leading part of `rel` up to its first dependency/build folder (or the junk file itself),
    or None if `rel` is none of those."""
    parts = rel.rstrip("/").split("/")
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if part in JUNK_DIRS and not last or part.endswith(".egg-info") and not last:
            return "/".join(parts[:i + 1])
        if last and (part in JUNK_FILES or part.endswith(JUNK_SUFFIXES)):
            return rel
    return None


@dataclass
class Leftovers:
    """What commit_leftovers did. sha: the new commit, or None. refused: over a cap, nothing was
    committed and the changes stay in the work tree. files/bytes: what was (or would have been)
    committed. junk: dependency/build or ignored paths left out; junk_dirs: where, at most 8."""
    sha: str | None = None
    refused: bool = False
    files: int = 0
    bytes: int = 0
    junk: int = 0
    junk_dirs: list = field(default_factory=list)

    def summary(self):
        return {"committed": self.sha is not None, "refused": self.refused, "files": self.files, "bytes": self.bytes,
                "junkLeftOut": self.junk, "junkDirs": self.junk_dirs}


def _z(text):
    return [p for p in text.split("\0") if p]


class Repo:
    def __init__(self, path, *, home, mirror=None, git="git"):
        self.path = Path(path)
        self.home = Path(home)
        self.mirror = str(mirror) if mirror else None
        self.git_bin = git

    @property
    def env(self):
        return base_env(self.home)

    def check_config(self):
        """Refuse a repo whose git setup could run code or point somewhere else."""
        dot = self.path / ".git"
        if dot.is_symlink() or not dot.is_dir():
            raise UnsafeRepo(".git isn't a plain folder")
        for name in ("config.worktree", "commondir"):
            path = dot / name
            if path.is_symlink():
                raise UnsafeRepo(f".git/{name} is a link")
            if not path.exists():
                continue
            # The sandbox's leftover: empty, so it holds nothing even if git read it.
            if name == "config.worktree" and path.is_file() and path.stat().st_size == 0:
                continue
            raise UnsafeRepo(f".git/{name} exists")
        config = dot / "config"
        if config.is_symlink() or not config.is_file():
            raise UnsafeRepo(".git/config isn't a plain file")
        out = subprocess.run(
            [self.git_bin, "config", "--file", str(config), "--no-includes", "--null", "--list"],
            capture_output=True, env=self.env, timeout=30, check=False,
        )
        if out.returncode != 0:
            raise UnsafeRepo(".git/config can't be parsed")
        bad = []
        for entry in out.stdout.decode("utf-8", "replace").split("\0"):
            if not entry:
                continue
            key, _, value = entry.partition("\n")
            key = key.lower()
            if not any(p.match(key) for p in ALLOWED):
                bad.append(key[:60])
            elif key == "remote.github.url" and self.mirror and value != self.mirror:
                bad.append("remote.github.url (not the jorah-github mirror)")
        if bad:
            raise UnsafeRepo(f".git/config has keys the runner doesn't allow: {', '.join(sorted(set(bad))[:8])}")

    def run(self, *args, check=True, timeout=600, input_bytes=None, literal=False):
        env = self.env
        if literal:  # paths from the work tree are paths, never pathspec magic or globs
            env["GIT_LITERAL_PATHSPECS"] = "1"
        result = subprocess.run(
            [self.git_bin, "-C", str(self.path), *args],
            capture_output=True, env=env, timeout=timeout, check=False, input=input_bytes,
        )
        if check and result.returncode != 0:
            message = result.stderr.decode("utf-8", "replace").strip().splitlines()
            raise GitError(f"git {args[0]} failed: {message[-1][:200] if message else result.returncode}")
        return result

    def out(self, *args, **kw):
        return self.run(*args, **kw).stdout.decode("utf-8", "replace").strip()

    # ---- queries ---------------------------------------------------------------------------------

    def head(self):
        r = self.run("rev-parse", "--verify", "-q", "HEAD", check=False)
        return r.stdout.decode().strip() or None

    def current_branch(self):
        r = self.run("symbolic-ref", "-q", "--short", "HEAD", check=False)
        return r.stdout.decode().strip() or None

    def ref_exists(self, ref):
        return self.run("rev-parse", "--verify", "-q", ref, check=False).returncode == 0

    def resolve(self, ref):
        r = self.run("rev-parse", "--verify", "-q", f"{ref}^{{commit}}", check=False)
        return r.stdout.decode().strip() or None

    def dirty(self):
        """Uncommitted changes, not counting untracked dependency/build output (which the runner
        never commits, so it would otherwise keep the folder "dirty" for good)."""
        raw = self.run("status", "--porcelain", "-z", "--untracked-files=all").stdout.decode("utf-8", "replace")
        entries = raw.split("\0")
        i = 0
        while i < len(entries):
            entry = entries[i]
            i += 1
            if not entry:
                continue
            code, rel = entry[:2], entry[3:]
            if code[0] in "RC":
                i += 1  # the rename's source follows
            if code == "??" and junk_dir(rel):
                continue
            return True
        return False

    def merging(self):
        return (self.path / ".git" / "MERGE_HEAD").exists()

    def conflicted_files(self):
        return [f for f in self.out("diff", "--name-only", "--diff-filter=U").splitlines() if f]

    def show(self, rev, rel):
        """Bytes of `rel` at `rev`, or None if absent (or a link/not a file at that commit)."""
        r = self.run("ls-tree", "-z", rev, "--", rel, check=False)
        entry = r.stdout.decode("utf-8", "replace").strip("\0")
        if r.returncode != 0 or not entry:
            return None
        mode = entry.split(" ", 1)[0]
        if mode not in ("100644", "100755"):
            return None
        return self.run("cat-file", "blob", f"{rev}:{rel}").stdout

    def is_ancestor(self, older, newer):
        return self.run("merge-base", "--is-ancestor", older, newer, check=False).returncode == 0

    def merge_base(self, a, b):
        r = self.run("merge-base", a, b, check=False)
        return r.stdout.decode().strip() or None

    def commits_since(self, start, limit=200):
        """[(sha, first line, [files])] on the first-parent line from start (exclusive) to HEAD."""
        rng = f"{start}..HEAD" if start else "HEAD"
        shas = self.out("rev-list", "--first-parent", f"--max-count={limit}", "--reverse", rng).split()
        commits = []
        for sha in shas:
            subject = self.out("log", "-1", "--format=%s", sha)
            files = self.out("diff-tree", "--no-commit-id", "--name-only", "-r", "--root", "-m", "--first-parent", sha).splitlines()
            commits.append({"sha": sha, "message": subject[:200], "files": sorted(set(f for f in files if f))[:200]})
        return commits

    # ---- changes ---------------------------------------------------------------------------------

    def commit_all(self, message):
        """Stage every change but dependency/build output and commit as the runner, with no cap (for
        the runner's own commits). Returns the new sha, or None if nothing changed."""
        return self.commit_leftovers(message, max_files=float("inf"), max_bytes=float("inf")).sha

    def commit_leftovers(self, message, *, max_files=LEFTOVER_MAX_FILES, max_bytes=LEFTOVER_MAX_BYTES):
        """Commit what a run or job left uncommitted, as the runner, but never dependency/build
        output (JUNK_DIRS, whatever .gitignore says), never an ignored file, and never more than
        max_files files or max_bytes bytes: over a cap nothing is committed, the index is put back
        to HEAD and the work tree is left as it is, for review. Returns Leftovers."""
        left = Leftovers()
        untracked = _z(self.out("ls-files", "-z", "--others", "--exclude-standard"))
        keep = [rel for rel in untracked if not junk_dir(rel)]
        self.run("add", "-u")  # changes to and deletions of tracked files
        if keep:
            self.run("add", "--pathspec-from-file=-", "--pathspec-file-nul", literal=True,
                     input_bytes="\0".join(keep).encode("utf-8"))
        # New files staged earlier (by the job itself) that are junk or ignored come out again.
        added = _z(self.out("diff", "--cached", "--name-only", "-z", "--diff-filter=A"))
        ignored = set(_z(self.out("ls-files", "-z", "--cached", "--ignored", "--exclude-standard")))
        out = [rel for rel in added if junk_dir(rel) or rel in ignored]
        if out:
            self.run("reset", "-q", "--pathspec-from-file=-", "--pathspec-file-nul", literal=True,
                     input_bytes="\0".join(out).encode("utf-8"))
        junk = {junk_dir(rel) or rel for rel in out} | {junk_dir(rel) for rel in untracked if junk_dir(rel)}
        left.junk = len(out) + len(untracked) - len(keep)
        left.junk_dirs = sorted(junk)[:8]
        staged = _z(self.out("diff", "--cached", "--name-only", "-z"))
        if not staged:
            return left
        left.files = len(staged)
        for rel in staged:
            try:
                st = os.lstat(self.path / rel)
            except OSError:
                continue  # deleted
            left.bytes += st.st_size
        if left.files > max_files or left.bytes > max_bytes:
            self.run("reset", "-q")  # unstage only; the work tree keeps every change
            left.refused = True
            return left
        self.run("commit", "--no-verify", "--no-gpg-sign", "-q", "-m", message)
        left.sha = self.head()
        return left

    def commit_paths(self, message, paths):
        self.run("add", "-A", "--", *paths)
        if self.run("diff", "--cached", "--quiet", check=False).returncode == 0:
            return None
        self.run("commit", "--no-verify", "--no-gpg-sign", "-q", "-m", message)
        return self.head()


# Hidden from `git status` in a work repo's own .git/info/exclude: the placeholder files Claude Code's
# sandbox mounts into the repo while a run goes. The same list as scripts/pc/prepare-work-repo.sh
# and jorah-github's cloneFromMirror.
EXCLUDE_MARKER = "# Claude Code sandbox placeholders (jorah prepare-work-repo.sh)"
PLACEHOLDERS = ["/.bash_profile", "/.bashrc", "/.profile", "/.zprofile", "/.zshrc", "/.gitconfig", "/.gitmodules", "/.ripgreprc",
                "/.mcp.json", "/.idea", "/.vscode", "/.claude/agents", "/.claude/commands", "/.claude/hooks",
                "/.claude/launch.json", "/.claude/loop.md", "/.claude/output-styles", "/.claude/settings.json",
                "/.claude/settings.local.json", "/.claude/skills", "/.claude/scheduled_tasks.json", "/.claude/routines",
                "/.claude/workflows"]


def init_local(path, *, home, git="git", branch="main", message):
    """A new local repo for a project with no GitHub repo yet: `git init` with no template (no
    sample hooks), the sandbox placeholders excluded, one empty first commit. Refuses an existing
    path. Returns a Repo."""
    path = Path(path)
    if os.path.lexists(path):
        raise UnsafeRepo(f"{path} already exists")
    env = base_env(home)
    done = subprocess.run([git, "init", "-q", "--template=", "-b", branch, str(path)], capture_output=True, env=env, timeout=60, check=False)
    if done.returncode != 0:
        raise GitError("git init failed")
    info = path / ".git" / "info"
    info.mkdir(exist_ok=True)
    (info / "exclude").write_text(EXCLUDE_MARKER + "\n" + "\n".join(PLACEHOLDERS) + "\n", encoding="utf-8")
    repo = Repo(path, home=home, git=git)
    repo.run("commit", "--allow-empty", "--no-verify", "--no-gpg-sign", "-q", "-m", message)
    return repo


def mirror_path(mirror_dir, work_dir):
    return os.path.join(str(mirror_dir), f"{Path(work_dir).name}.git")
