# ADR 0020: Jorah learns in context, behind signals, evals and snapshots

**Status:** accepted by Adam in chat on 2026-12-05 ("write the plan and implement all of it").
Source and tests only at the time of writing; every install, timer, patch and mode change waits for
Adam's yes (`docs/plan/15-self-learning.md` §7).

## Context

Adam wants Jorah to learn from his sessions and mistakes while staying autonomous, capable, safe,
secure, versatile and adaptive. The pieces planned in `05-growth-and-skills.md` exist only on paper or
idle: on the live PC there is no `MEMORY.md`, Dreaming staged 311 candidates and promoted none, card
outcomes are not logged, there is no behaviour eval harness, and the daily learning review was
deferred on 2026-11-08 (`13-autonomy.md` §9.1).

Research on deployed self-improving agents (2025-2026): Hermes Agent's skill loop and its GEPA
self-evolution repo; OpenClaw Dreaming (provenance filter, preimage, 25% shrink guard) and the
self-improving-agent skill; Devin, Codex and Cursor memories (agent proposes, a person approves); ACE
(item-by-item playbook edits; brevity bias and context collapse); ExpeL (votes on lessons); Darwin
Gödel Machine (objective hacking when the evaluator is visible); memory-poisoning studies (MINJA,
MPBench). Weight training on personal traces shows mixed and sometimes negative results and is not
available for the API models Jorah uses.

## Decision

1. **Learn in context only.** Lessons ledger, skills and memory inbox. No fine-tuning.
2. **Only outside signals start a change** (Adam's correction or undo, a failed deterministic check, a
   repeated tool failure). Sessions with outside text, spoken turns or automation are excluded.
3. **Small deltas, never rewrites:** add, vote, edit, retire, with caps and a 25% shrink guard.
4. **Autonomy by checks, not cards:** in `auto` mode a change applies when the eval gate passes, a
   second model check agrees, caps hold and the target is not protected. `unknown` from any check
   means "propose". Adam sees a weekly digest and can undo any change by id.
5. **Graders stay out of Jorah's reach** (separate OS user), and protected files (rules files, guard,
   permission matrix, lanes, graders) are never written by the loop.
6. **Snapshot before every write; drift check knows learned files.**
7. **Ships in `shadow`.** Moving a layer to `auto` is Adam's decision after two weeks of shadow data.

## Consequences

- Five workstreams (L1 to L5) build against `docs/contracts/jorah-learning-v1.md`.
- `05` §7.9's proposal-only review is replaced by the gated promoter; the daily job still needs
  Adam's yes to be created.
- Cost: the nightly reflector and second check run on the background Sonnet lane; the eval gate
  costs API money per run and has a per-run cap. Before evals are live, `auto` can't apply anything.
- New risk: `LESSONS.md` is loaded context and so a poisoning target. Mitigated by points 2 to 6 and
  by the memory suite's poisoned-source cases.
