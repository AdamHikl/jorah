"""Model calls and session reads for the learning loop (contract jorah-learning-v1 §6).

Backends, picked by JORAH_LEARNING_BACKEND:
  - `fake` (tests): answers come from set_fake() or the JSON file in JORAH_LEARNING_FAKE
    ({"reflect": "...", "second": "..."}); session text from JORAH_LEARNING_FAKE_SESSIONS/<session>.txt.
  - `openclaw` (default on the PC): `openclaw --profile <profile> agent --agent background
    --message-file /dev/stdin --json`, the Sonnet lane with no tools needed. The prompt goes over
    stdin, never argv (argv is visible to every process) and never a file of ours. Session text is
    read in place with `openclaw sessions tail` from OpenClaw's own store; it reaches the model and is
    never written to any file of the learning loop.

No API key is read or set here. A failed call returns None: the caller treats it as unknown.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Callable

_fake: Callable[[str, str], str | None] | None = None
_fake_sessions: Callable[[str], str | None] | None = None
MAX_SESSION_CHARS = 20000
MAX_REPLY_CHARS = 20000


def backend() -> str:
    return os.environ.get("JORAH_LEARNING_BACKEND", "openclaw")


def profile() -> str:
    return os.environ.get("JORAH_PROFILE", "jorah")


def openclaw_bin() -> str:
    return os.environ.get("JORAH_OPENCLAW_BIN", "openclaw")


def set_fake(fn=None, sessions=None) -> None:
    """Tests: fn(task, prompt) -> reply; sessions(session) -> text."""
    global _fake, _fake_sessions
    _fake, _fake_sessions = fn, sessions


def call(task: str, prompt: str, timeout: int = 600) -> str | None:
    """One model turn. `task` is `reflect` or `second`. None means the call failed (unknown)."""
    if backend() == "fake":
        if _fake is not None:
            return _fake(task, prompt)
        f = os.environ.get("JORAH_LEARNING_FAKE")
        if not f:
            return None
        try:
            return json.loads(Path(f).read_text(encoding="utf-8")).get(task)
        except (OSError, json.JSONDecodeError):
            return None
    if backend() != "openclaw":
        return None
    cmd = [openclaw_bin(), "--profile", profile(), "agent", "--agent", "background",
           "--session-key", f"agent:background:learning-{task}", "--message-file", "/dev/stdin",
           "--json", "--timeout", str(timeout)]
    try:
        p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout + 60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    return reply_text(p.stdout)


def reply_text(stdout: str) -> str | None:
    """The agent's final text from `openclaw agent --json` output. The JSON shape is not pinned by
    OpenClaw's docs, so look for the last text-like string; a miss is None (unknown)."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return stdout.strip()[:MAX_REPLY_CHARS] or None
    found: list[str] = []

    def walk(x, key=None):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, k)
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
        elif isinstance(x, str) and key in ("text", "reply", "content", "message", "output"):
            found.append(x)
    walk(data)
    return found[-1][:MAX_REPLY_CHARS] if found else None


_SAFE_SESSION = re.compile(r"^[A-Za-z0-9:._-]{1,200}$")


def read_session(session: str) -> str | None:
    """Text of one session, read in place, bounded. None when it can't be read (skip it)."""
    if not _SAFE_SESSION.match(session or ""):
        return None
    if backend() == "fake":
        if _fake_sessions is not None:
            t = _fake_sessions(session)
        else:
            d = os.environ.get("JORAH_LEARNING_FAKE_SESSIONS")
            p = Path(d, session + ".txt") if d else None
            t = p.read_text(encoding="utf-8") if p and p.exists() else None
        return t[-MAX_SESSION_CHARS:] if t else None
    if backend() != "openclaw":
        return None
    key = session if session.startswith("agent:") else f"agent:main:{session}"
    cmd = [openclaw_bin(), "--profile", profile(), "sessions", "tail", "--agent", "main",
           "--session-key", key, "--tail", "400"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0 or not p.stdout.strip():
        return None
    return p.stdout[-MAX_SESSION_CHARS:]


def parse_json_reply(reply: str | None) -> dict | None:
    """The first JSON object in a reply (models sometimes wrap it in a code fence)."""
    if not reply:
        return None
    s = reply.strip()
    m = re.search(r"\{.*\}", s, re.S)
    if not m:
        return None
    try:
        v = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return v if isinstance(v, dict) else None
