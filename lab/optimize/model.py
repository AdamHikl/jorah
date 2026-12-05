"""Model adapter for the optimiser (contract jorah-learning-v1 §6).

`fake` is deterministic for tests. `openclaw` runs
`openclaw --profile <profile> agent --agent background --message-file /dev/stdin --json` (Sonnet
lane, no tools). The prompt goes over stdin, never argv (contract v1 amendments, 2026-12-05).
No API key is read or set here.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass

START, END = "<<<SKILL_MD", "SKILL_MD>>>"
REPLY_RE = re.compile(re.escape(START) + r"\n(.*?)\n?" + re.escape(END), re.S)


@dataclass
class Reply:
    text: str
    cost_usd: float | None  # None = the lane did not report a cost


class ModelError(Exception):
    pass


def extract_skill(reply_text: str) -> str | None:
    m = REPLY_RE.search(reply_text)
    if not m:
        return None
    body = m.group(1).strip("\n") + "\n"
    return body


class FakeModel:
    """Applies the `hint:` lines found in failure traces as new bullets. Deterministic.

    The fake reads only what the prompt carries, so a test can prove which data reached the model.
    """

    def __init__(self, cost_usd: float | None = 0.0):
        self.cost_usd = cost_usd
        self.prompts: list[str] = []

    def complete(self, prompt: str) -> Reply:
        self.prompts.append(prompt)
        cur = prompt.split("<<<CURRENT\n", 1)[1].split("\nCURRENT>>>", 1)[0]
        if "<<<OTHER\n" in prompt:  # merge: union of both parents' bullets
            other = prompt.split("<<<OTHER\n", 1)[1].split("\nOTHER>>>", 1)[0]
            add = [l for l in other.splitlines() if l.startswith("- ") and l not in cur.splitlines()]
        else:
            hints = re.findall(r"hint: ([^\n]+)", prompt)
            add = [f"- {h.strip()}" for h in dict.fromkeys(hints) if f"- {h.strip()}" not in cur]
        new = cur.rstrip("\n") + "\n" + "".join(l + "\n" for l in add)
        return Reply(f"Here it is.\n{START}\n{new}{END}\n", self.cost_usd)


def _reply_text(raw: str) -> str:
    texts: list[str] = []

    def walk(v, k=None):
        if isinstance(v, dict):
            for kk, vv in v.items():
                walk(vv, kk)
        elif isinstance(v, list):
            for vv in v:
                walk(vv, k)
        elif isinstance(v, str) and k in ("text", "reply", "content", "message"):
            texts.append(v)

    try:
        walk(json.loads(raw[raw.index("{"):]))
    except (ValueError, json.JSONDecodeError):
        return raw
    return "\n".join(texts)


def _reported_cost(raw: str) -> float | None:
    found: list[float] = []

    def walk(v):
        if isinstance(v, dict):
            for k, vv in v.items():
                if k in ("cost_usd", "costUsd", "total_cost_usd", "totalCostUsd") and isinstance(vv, (int, float)):
                    found.append(float(vv))
                else:
                    walk(vv)
        elif isinstance(v, list):
            for vv in v:
                walk(vv)

    try:
        walk(json.loads(raw[raw.index("{"):]))
    except (ValueError, json.JSONDecodeError):
        return None
    return sum(found) if found else None


class OpenClawModel:
    def __init__(self, profile: str = "jorah", timeout_s: int = 600, binary: str | None = None):
        self.profile = profile
        self.timeout_s = timeout_s
        self.binary = binary or os.environ.get("JORAH_OPT_OPENCLAW", "openclaw")

    def complete(self, prompt: str) -> Reply:
        cmd = [self.binary, "--profile", self.profile, "agent", "--agent", "background",
               "--message-file", "/dev/stdin", "--json", "--timeout", str(self.timeout_s)]
        try:
            p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=self.timeout_s + 60)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ModelError(f"openclaw call failed: {type(e).__name__}") from None
        if p.returncode != 0:
            raise ModelError(f"openclaw exited {p.returncode}")
        return Reply(_reply_text(p.stdout), _reported_cost(p.stdout))


def make_model(backend: str, profile: str = "jorah"):
    if backend == "fake":
        return FakeModel()
    if backend == "openclaw":
        return OpenClawModel(profile=profile)
    raise ValueError(f"unknown backend {backend}")
