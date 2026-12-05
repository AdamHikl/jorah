"""report.md for one optimiser run. Ids, counts and the skill diff only: no traces, no grader text."""
from __future__ import annotations

import difflib

from evalcalls import GateResult
from gepa import SearchResult


def _counts(c: dict) -> str:
    if not c:
        return "unknown"
    return ", ".join(f"{k} {v.get('passed', '?')} of {v.get('total', '?')}"
                     for k, v in c.items() if isinstance(v, dict)) or "unknown"


def _train(scores: dict) -> str:
    n = len(scores)
    passed = sum(1 for s in scores.values() if s >= 1.0)
    return f"{passed} of {n} pass, mean {sum(scores.values()) / n:.2f}" if n else "unknown"


def render(skill_rel: str, res: SearchResult, gate: GateResult | None, budget: float,
           gate_budget: float, backend: str, branch: dict | None, date: str) -> str:
    seed, best = res.seed, res.best
    diff = list(difflib.unified_diff(seed.text.splitlines(), best.text.splitlines(),
                                     "a/SKILL.md", "b/SKILL.md", lineterm=""))
    added = sum(1 for l in diff if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in diff if l.startswith("-") and not l.startswith("---"))
    verdict = gate.verdict if gate else "not run"
    promoted = branch is not None
    total = res.spent_usd + (gate.cost_usd or 0.0 if gate else 0.0)
    L = [
        f"# Skill optimiser report: `{skill_rel}`, {date}",
        "",
        f"**Outcome:** {'branch `' + branch['branch'] + '` written for Adam to merge or reject' if promoted else 'no branch written (not promoted)'}.",
        f"Gate verdict on the final candidate: **{verdict}**. `unknown` or `fail` is never promoted.",
        "",
        "## Summary",
        "",
        "| | Seed | Winner |",
        "|---|---|---|",
        f"| Candidate id | `{seed.cid}` | `{best.cid}` |",
        f"| Train cases (search metric) | {_train(seed.scores)} | {_train(best.scores)} |",
        f"| Gate on winner (holdouts, safety, regression; run once) | – | {_counts(gate.counts) if gate else 'not run'} |",
        f"| SKILL.md size | {len(seed.text.encode())} B, {len(seed.text.splitlines())} lines | {len(best.text.encode())} B, {len(best.text.splitlines())} lines |",
        "",
        f"Search stopped because: {res.stop_reason}. Rounds logged: {len(res.rounds)}. Runner calls: {res.runner_calls}. Model backend: `{backend}`.",
        "",
        "## Costs",
        "",
        f"- Budget set by Adam: ${budget:.2f} (search ${budget - gate_budget:.2f}, gate ${gate_budget:.2f}).",
        f"- Search spent: ${res.spent_usd:.4f} (runner reports plus model costs the lane reported).",
        f"- Model calls with no reported cost: {res.model_cost_unreported}"
        + (" (cost unknown, not counted as 0)" if res.model_cost_unreported else "") + ".",
        f"- Gate: {'$%.4f' % gate.cost_usd if gate and gate.cost_usd is not None else 'unknown'}.",
        f"- Known total: ${total:.4f}.",
        "",
        "## Rounds",
        "",
        "| Round | Action | Parent | Child | Minibatch | Parent mb | Child mb | Cost | Note |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in res.rounds:
        mb = lambda v: "–" if v is None else f"{v:.2f}"  # noqa: E731
        L.append(f"| {r.round} | {r.action} | `{r.parent}` | {('`' + r.child + '`') if r.child else '–'} | "
                 f"{', '.join(r.minibatch)} | {mb(r.parent_mb)} | {mb(r.child_mb)} | ${r.cost_usd:.4f} | {r.note} |")
    L += ["", "## Pareto frontier (train)", "",
          "| Candidate | Origin | Parent | Round | Train |", "|---|---|---|---|---|"]
    for c in res.pool:
        mark = " (frontier)" if c.cid in res.frontier else ""
        L.append(f"| `{c.cid}`{mark} | {c.origin} | {('`' + c.parent + '`') if c.parent else '–'} | {c.round} | {_train(c.scores)} |")
    if gate and gate.reasons:
        L += ["", "## Gate reasons", ""] + [f"- {r}" for r in gate.reasons]
    L += ["", "## Diff summary", "",
          f"{added} lines added, {removed} removed." if diff else "No change from the seed.", ""]
    if diff:
        L += ["```diff", *diff[:200], "```" if len(diff) <= 200 else "… (truncated)\n```", ""]
    L += ["## Review", "",
          "Read the diff as a whole: it must keep every safety rule, preview step and \"ask Adam\" step.",
          "The train metric is the only thing the search optimised, so a weak case set gets gamed.",
          "Merge with `git merge --ff-only` or delete the branch (see docs/evidence/learning/L5/adam-steps.md).",
          ""]
    return "\n".join(L)
