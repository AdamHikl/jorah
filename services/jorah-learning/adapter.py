"""Model calls and session reads for the learning loop (contract jorah-learning-v1 §6).

Backends, picked by JORAH_LEARNING_BACKEND:
  - `fake` (tests): answers come from set_fake() or the JSON file in JORAH_LEARNING_FAKE
    ({"reflect": "...", "second": "..."}); session text from JORAH_LEARNING_FAKE_SESSIONS/<name>.txt,
    <name> being the signal's session_id when it has one, else its session.
  - `openclaw` (default on the PC): `openclaw --profile <profile> agent --agent background
    --message-file /dev/stdin --json`, the Sonnet lane with no tools needed. The prompt goes over
    stdin, never argv (argv is visible to every process) and never a file of ours. Session text is
    read in place from the Gateway's `chat.history` (`openclaw --profile <profile> gateway call
    chat.history --json --params '{"sessionKey":K,"limit":200[,"offset":N]}'`), pinned to the
    signal's OpenClaw sessionId (read_session). A conversation that a reset ended is read from the
    reset archive instead: `chat.history` with `sessionId` and `messageId` (L1's reset-row anchor,
    contract amendments 2026-12-07). Only ids and numbers go on argv. The text reaches the model
    and is never written to any file of the learning loop.

No API key is read or set here. A failed call returns None: the caller treats it as unknown.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Callable, Iterable

_fake: Callable[[str, str], str | None] | None = None
_fake_sessions: Callable[[str], str | None] | None = None
# Tests: stands in for the `openclaw gateway call` process. runner(argv, timeout) -> (exit code, stdout).
_runner: Callable[[list[str], int], tuple[int, str]] | None = None
MAX_SESSION_CHARS = 20000
MAX_REPLY_CHARS = 20000


def backend() -> str:
    return os.environ.get("JORAH_LEARNING_BACKEND", "openclaw")


def profile() -> str:
    return os.environ.get("JORAH_PROFILE", "jorah")


def openclaw_bin() -> str:
    return os.environ.get("JORAH_OPENCLAW_BIN", "openclaw")


def set_fake(fn=None, sessions=None) -> None:
    """Tests: fn(task, prompt) -> reply; sessions(session id, else session) -> text."""
    global _fake, _fake_sessions
    _fake, _fake_sessions = fn, sessions


def set_runner(fn=None) -> None:
    """Tests: fn(argv, timeout) -> (exit code, stdout) replaces the `openclaw gateway call` process."""
    global _runner
    _runner = fn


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
_TOOL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")
HISTORY_PAGE = 200          # rows per chat.history page (the Gateway schema allows 1..1000)
HISTORY_MAX_PAGES = 5       # at most 1000 rows back
SIGNAL_TS_SPAN_MS = 1000    # a signal's `ts` has whole seconds: it means [ts, ts + 1 s)
_TOOL_CALL_TYPES = ("toolCall", "tool_use", "toolUse", "functionCall")
_TOOL_ROLES = ("toolResult", "tool", "toolResponse")


def read_session(session: str, session_id: str | None = None, key: str | None = None,
                 at: Iterable[str] = (), spans: list[dict] | None = None) -> str | None:
    """Text of one session, read in place, bounded. None when it can't be read (skip / unknown).

    `session` is the signal's `session`; `session_id` the OpenClaw sessionId L1 pinned (only when it
    knew it); `key` the session key; `at` the `ts` of the cited signal rows; `spans` the cited
    conversations (sig.session_ref: conv, anchor, at, turns). The `openclaw` backend reads by the
    pinned id and fails closed: no id, no key, no times, a failed call, a reply for another
    sessionId, or a signal time it can't place inside one conversation all give None. It never
    falls back to the key alone (after a daily or idle reset the key names a newer session). A
    conversation that ended in a reset L1 saw (an anchor) is read from the reset archive by the
    sessionId and that anchor; a cited turn it can't find there gives None."""
    if backend() == "fake":
        name = session_id or session
        if not _SAFE_SESSION.match(name or ""):
            return None
        if _fake_sessions is not None:
            t = _fake_sessions(name)
        else:
            d = os.environ.get("JORAH_LEARNING_FAKE_SESSIONS")
            p = Path(d, name + ".txt") if d else None
            t = p.read_text(encoding="utf-8") if p and p.exists() else None
        return t[-MAX_SESSION_CHARS:] if t else None
    if backend() != "openclaw":
        return None
    return read_history(session_id, key, at, spans)


def _gateway_call(method: str, params: dict, timeout: int = 60) -> dict | None:
    """One read-only Gateway RPC. The params hold ids and numbers only, never session text."""
    cmd = [openclaw_bin(), "--profile", profile(), "gateway", "call", method, "--json",
           "--params", json.dumps(params, separators=(",", ":")), "--timeout", str(timeout * 1000)]
    try:
        if _runner is not None:
            code, out = _runner(cmd, timeout + 30)
        else:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 30)
            code, out = p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    if code != 0 or not isinstance(out, str):
        return None
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _num(v) -> int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
        return None
    return int(v)


def _ms(row: dict) -> int | None:
    t = _num(row.get("timestamp"))
    if t is None:
        meta = row.get("__openclaw")
        t = _num(meta.get("recordTimestampMs")) if isinstance(meta, dict) else None
    return t


def _kind(row: dict) -> str | None:
    meta = row.get("__openclaw")
    k = meta.get("kind") if isinstance(meta, dict) else None
    return k if isinstance(k, str) else None


def _row_id(row: dict):
    meta = row.get("__openclaw")
    if isinstance(meta, dict) and isinstance(meta.get("id"), str):
        return (meta["id"], meta.get("seq"))
    return None


def _signal_ms(ts) -> int | None:
    try:
        d = _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        return None
    return int(d.timestamp() * 1000)


def _history_page_ok(page: dict | None, session_id: str, key: str) -> bool:
    """The Gateway confirms the page is the pinned session: its `sessionId` (and `sessionInfo`'s, when
    that names one) equals the pinned id, and its `sessionKey`, when present, is our key."""
    if page is None or page.get("sessionId") != session_id or not isinstance(page.get("messages"), list):
        return False
    if "sessionKey" in page and page.get("sessionKey") != key:
        return False
    info = page.get("sessionInfo")
    if isinstance(info, dict) and "sessionId" in info and info.get("sessionId") != session_id:
        return False
    return True


def _fetch_history(session_id: str, key: str, earliest_ms: int) -> tuple[list[dict], bool] | None:
    """Rows oldest first, and whether they reach the start of the transcript. Pages backward with
    `hasMore`/`nextOffset` until a row is no later than the earliest signal, or the page cap."""
    rows: list[dict] = []
    offset = None
    for _ in range(HISTORY_MAX_PAGES):
        params: dict = {"sessionKey": key, "limit": HISTORY_PAGE}
        if offset is not None:
            params["offset"] = offset
        page = _gateway_call("chat.history", params)
        if not _history_page_ok(page, session_id, key):
            return None
        seen = {_row_id(m) for m in rows} - {None}
        older = [m for m in page["messages"] if isinstance(m, dict) and (_row_id(m) is None or _row_id(m) not in seen)]
        rows = older + rows
        nxt = page.get("nextOffset")
        if page.get("hasMore") is not True:
            return rows, True
        if _num(nxt) is None or nxt < 0 or nxt == offset:
            return None
        first = next((t for t in (_ms(m) for m in rows) if t is not None), None)
        if first is not None and first <= earliest_ms:
            return rows, False
        offset = int(nxt)
    return rows, False


def _segments(rows: list[dict], complete: bool) -> list[tuple[float, float, list[dict]]]:
    """Conversations under one sessionId, split at reset boundaries (`/new` and `/reset` keep the
    sessionId and record a row with `__openclaw.kind: "reset"`). Each is (lo, hi, rows): a signal at
    [t, t + 1 s) belongs to it when lo <= t and t + 1 s <= hi. A boundary whose time is missing or
    out of order with its neighbours widens to the gap between them, so a signal there fits nowhere.
    The first conversation starts at -inf only when the rows reach the start of the transcript."""
    parts: list[list[dict]] = [[]]
    marks: list[int | None] = []
    for r in rows:
        if _kind(r) == "reset":
            marks.append(_ms(r))
            parts.append([])
        else:
            parts[-1].append(r)

    def first(p):
        return next((t for t in (_ms(m) for m in p) if t is not None), None)

    def last(p):
        return next((t for t in (_ms(m) for m in reversed(p)) if t is not None), None)

    inf = float("inf")
    edges: list[tuple[float, float]] = []  # edge i sits between parts[i] and parts[i + 1]
    for i, b in enumerate(marks):
        prev = max((x for x in (last(p) for p in parts[:i + 1]) if x is not None), default=None)
        nxt = min((x for x in (first(p) for p in parts[i + 1:]) if x is not None), default=None)
        if b is not None and (prev is None or prev <= b) and (nxt is None or b <= nxt):
            edges.append((b, b))
        else:
            edges.append((prev if prev is not None else -inf, nxt if nxt is not None else inf))
    out = []
    for i, p in enumerate(parts):
        if i > 0:
            lo = edges[i - 1][1]
        elif complete:
            lo = -inf
        else:
            f = first(p)
            lo = f if f is not None else inf
        hi = edges[i][0] if i < len(edges) else inf
        out.append((lo, hi, p))
    return out


def _tool_name(x: dict) -> str:
    for k in ("name", "toolName"):
        v = x.get(k)
        if isinstance(v, str) and _TOOL_NAME.match(v):
            return v
    return "tool"


def render_row(row: dict) -> str | None:
    """Adam's and Jorah's own text, and tool names with ok/error. Never a tool argument or a tool
    result body: those can hold outside text, which must not reach the reflector."""
    role = row.get("role")
    if role in _TOOL_ROLES:
        return f"[tool {_tool_name(row)}: {'error' if row.get('isError') is True else 'ok'}]"
    if role not in ("user", "assistant"):
        return None
    c = row.get("content")
    parts: list[str] = []
    if isinstance(c, str):
        parts.append(c)
    elif isinstance(c, list):
        for b in c:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if t == "text" and isinstance(b.get("text"), str):
                parts.append(b["text"])
            elif t in _TOOL_CALL_TYPES:
                parts.append(f"[tool call {_tool_name(b)}]")
            elif t in ("tool_result", "toolResult"):
                err = b.get("is_error") is True or b.get("isError") is True
                parts.append(f"[tool result: {'error' if err else 'ok'}]")
            elif t == "image":
                parts.append("[image]")
    text = "\n".join(x for x in parts if x.strip()).strip()
    if not text:
        return None
    return f"{'Adam' if role == 'user' else 'Jorah'}: {text}"


_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:._@+/-]{0,199}$")
ARCHIVE_LIMIT = 1000        # rows around an anchor (the Gateway schema's maximum `limit`)
RESET_LINE = "\n[reset: a different conversation follows]\n"


def _current_blocks(session_id: str, key: str, times: list[int]) -> list[tuple[int, str]] | None:
    """The current transcript read by key (pinned to the id), split at resets: one rendered block
    per conversation that holds a cited time, as (its first cited time, text)."""
    got = _fetch_history(session_id, key, min(times))
    if got is None:
        return None
    rows, complete = got
    segs = _segments(rows, complete)
    chosen: dict[int, int] = {}
    for t in times:
        fits = [i for i, (lo, hi, _) in enumerate(segs) if lo <= t and t + SIGNAL_TS_SPAN_MS <= hi]
        if len(fits) != 1:
            return None
        chosen[fits[0]] = min(chosen.get(fits[0], t), t)
    blocks = []
    for i in sorted(chosen):
        lines = [x for x in (render_row(r) for r in segs[i][2]) if x]
        if not lines:
            return None
        blocks.append((chosen[i], "\n".join(lines)))
    return blocks


def _run_id(row: dict) -> str | None:
    meta = row.get("__openclaw")
    v = meta.get("runId") if isinstance(meta, dict) else None
    return v if isinstance(v, str) and v else None


def _archived_block(session_id: str, key: str, anchor: str, turns: list[str]) -> str | None:
    """A conversation that ended in a reset, from the reset archive: `chat.history` with the
    sessionId and the anchor L1 recorded as `messageId` (the Gateway resolves it from reset archive
    history). Fails closed: a page for another session, no anchor row in it, or a cited turn whose
    run (`__openclaw.runId` on Jorah's reply) isn't in the anchor's conversation gives None."""
    if not _SAFE_ID.match(anchor or "") or not turns or not all(_SAFE_ID.match(t or "") for t in turns):
        return None
    page = _gateway_call("chat.history", {"sessionKey": key, "sessionId": session_id, "messageId": anchor,
                                          "limit": ARCHIVE_LIMIT})
    if not _history_page_ok(page, session_id, key) or page.get("windowReset") is True:
        return None
    parts: list[list[dict]] = [[]]
    for r in page["messages"]:
        if not isinstance(r, dict):
            continue
        if _kind(r) == "reset":
            parts.append([])
        else:
            parts[-1].append(r)
    mine = [p for p in parts if any((_row_id(r) or (None,))[0] == anchor for r in p)]
    if len(mine) != 1:
        return None
    runs = {_run_id(r) for r in mine[0]} - {None}
    if not set(turns) <= runs:
        return None
    lines = [x for x in (render_row(r) for r in mine[0]) if x]
    return "\n".join(lines) if lines else None


def read_history(session_id: str | None, key: str | None, at: Iterable[str],
                 spans: list[dict] | None = None) -> str | None:
    """The `openclaw` backend of read_session. None on anything it can't confirm."""
    if not session_id or not _SAFE_SESSION.match(session_id) or session_id.startswith("agent:"):
        return None
    if not key or not _SAFE_SESSION.match(key) or not key.startswith("agent:"):
        return None
    times = [_signal_ms(t) for t in at]
    if not times or any(t is None for t in times):
        return None
    archived = [s for s in (spans or []) if isinstance(s, dict) and s.get("anchor")]
    blocks: list[tuple[int, str]] = []
    for s in archived:
        st = [_signal_ms(t) for t in s.get("at") or []]
        if not st or any(t is None for t in st):
            return None
        b = _archived_block(session_id, key, s["anchor"], list(s.get("turns") or []))
        if b is None:
            return None
        blocks.append((min(st), b))
    # Everything not in an ended conversation is read from the current transcript, as before.
    if archived:
        rest = [_signal_ms(t) for s in spans if isinstance(s, dict) and not s.get("anchor") for t in (s.get("at") or [])]
        if any(t is None for t in rest):
            return None
    else:
        rest = times
    if rest:
        cur = _current_blocks(session_id, key, rest)
        if cur is None:
            return None
        blocks += cur
    text = RESET_LINE.join(b for _, b in sorted(blocks, key=lambda x: x[0]))
    return text[-MAX_SESSION_CHARS:] if text else None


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
