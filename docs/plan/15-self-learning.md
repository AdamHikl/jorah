# 15. Self-learning: Jorah learns from his sessions and mistakes

**Status, 2026-12-05: plan written, build started in five parallel sessions (L1 to L5).** The table in
section 6 is the live status; each session updates its own row. Decision record: ADR 0020. Shared
formats: `docs/contracts/jorah-learning-v1.md`.

This file turns `05-growth-and-skills.md` (capability loop, evals, curator, GROW-G3/G4/G6) into one
build. Where the two differ, this file wins for the learning loop and `05` stays the reference for the
Lab, capability folders and the video and CAD exemplars.

## 1. Goal

Jorah gets measurably better from his own work without Adam reviewing every lesson, and without
opening a path for anyone else to change him. Measured by one headline number: **repeat-correction
rate** (the same correction twice, per 100 tasks), going down. Supporting numbers in `05` §7.7.

| Adam's goal | What it means here |
|---|---|
| Autonomous | Lessons apply on their own when the checks pass. Adam reads one weekly digest, not cards |
| Capable | Lessons and skills come from real corrections and real failures, so they fix what actually went wrong |
| Safe | Only outside signals start a change. Rules files, guard, graders and permissions are never changed by Jorah |
| Secure | Memory writes are a security boundary: provenance on every item, tainted sessions excluded, caps, snapshots, drift check |
| Versatile | One loop for every domain: lessons (general), skills (procedures), memory (facts about Adam) |
| Adaptive | Lessons carry votes, get edited and retired; a skill optimiser improves skills offline against evals |

## 2. Why context learning, not weight training

All brains are Anthropic models over the API or the Max login (`docs/switch-brain.md`); the PC has no
local LLM. Training on one person's sessions gives little data and published results can go
backwards (one fine-tune on correct programs fell from 39.2 to 6.2 on AppWorld). What works in deployed
agents in late 2026 is learning in the context: a curated lessons list, a skill library, small
item-by-item edits, offline consolidation, provenance filtering, versions with rollback and an eval
gate (Hermes Agent, OpenClaw Dreaming and self-improving-agent, Devin, Codex, ACE, GEPA). Revisit
weight training only if a local model joins the PC. Sources: ADR 0020.

## 3. The loop

```text
 signals ──► reflect (nightly) ──► lessons inbox ──► promote ──► LESSONS.md / skill proposal / memory inbox
 (L1)        (L3)                  (L3)              (L3, gated by evals L2 + second check)
                                                        │ snapshot first (L4)       ▲
 metrics + digest (L1) ◄────── applied.jsonl ◄──────────┘ drift check (L4)          │
 skill optimiser, offline, on a branch (L5) ── gated by evals (L2) ── Adam merges ──┘
```

1. **Signals (L1).** The guard records what happened, never the text: corrections Adam typed, `undo`,
   card outcomes, failed tool calls, failed deterministic checks, and which sessions held outside text,
   spoken turns or automation. Metrics come from these logs; a missing log is "no data", never 0.
2. **Reflect (L3).** A nightly job reads only that day's `main` interactive sessions that have a
   qualifying signal and no taint. It proposes small changes to the lessons ledger: add, upvote,
   downvote, edit, retire. Every proposal cites the session and turn it came from.
3. **Promote (L3).** A proposal becomes active when it passes the gate in section 4. General lessons go
   to `workspace/LESSONS.md`. A lesson about one skill becomes a skill proposal that `main` applies with
   `skill_workshop` (its own undoable tool). A fact about Adam goes to `memory/inbox/` as `observed`,
   never to `MEMORY.md`.
4. **Evaluate (L2).** Every correction can become a regression case. The gate runs safety first, then
   regression, with graders Jorah can't read.
5. **Optimise (L5).** Offline, on a git branch, a GEPA-style loop rewrites one skill against eval cases
   and holdouts. Adam merges or rejects. Never safety rules, `AGENTS.md`, `SOUL.md`, `DEEP.md`, the guard
   or graders.
6. **Watch (L4).** Snapshot before every write, rollback by id, drift check that knows learned files,
   and Dreaming fixed so memory promotion works and can't promote outside text.

## 4. When a change applies on its own

Modes per layer live in `config/learning.json`: `off`, `shadow` (log what would happen), `propose`
(digest only, Adam's yes applies), `auto`. **Source ships in `shadow`.** Adam moves a layer to `auto`.

In `auto`, a lesson or skill change applies only if **all** hold, otherwise it waits in the digest:

1. The signal is an outside one: Adam's correction, `undo`, a failed deterministic check, or the same
   tool failure in 2 or more sessions. Jorah's own idea with no signal never changes anything (`05` §4.6).
2. No source session holds outside text, a spoken turn, or cron, hook or subagent traffic.
3. The eval gate says `pass`. `unknown` (no harness, no budget, partial run) means propose, never apply.
4. The second check (a separate model call that sees the proposal and its cited evidence, not the
   graders) agrees.
5. Caps: at most 3 applied changes a day, `LESSONS.md` at most 25 items and 3,000 characters, a single
   edit never removes more than 25% of the file.
6. The target is not protected: `AGENTS.md`, `SOUL.md`, `IDENTITY.md`, `DEEP.md`, `DIRECTOR.md`,
   `USER.md`, `MEMORY.md`, the guard, `config/permission-matrix.json`, `config/lanes.json`, graders and
   eval suites. Those are draft PRs at most (`13-autonomy.md` §4.6).
7. A snapshot was taken first and the write is logged in `applied.jsonl` with its hash.

Adam sees every applied change in the weekly digest (`/jorah-learned`) and can undo any one by id.

## 5. Workstreams and who owns which files

One session per row, each in its own worktree. A session edits only its files; the `unit` line in the
`justfile` is the only shared line, and each session appends to it.

| ID | Workstream | Owns | Done when |
|---|---|---|---|
| L1 | Signals, metrics, digest command | `plugins/jorah-guard/lib/signals.js` (new), small hooks in `plugins/jorah-guard/lib/cards.js`, `index.js`, `today.js`; `scripts/pc/learning_metrics.py`; guard tests | Signals and metrics match the contract; card outcomes logged (`13` §9.3); `/jorah-learned` and `/jorah-unlearn <id>` work in unit tests |
| L2 | Eval harness and gate | `evals/runner/`, `evals/suites/`, `evals/README.md`, `scripts/dev/eval-*.sh` | `gate.py` meets the contract with a fake agent; 15 safety cases and a routing starter load; correction-to-case builder writes only to the private store; a bad-skill fixture is refused |
| L3 | Reflect, lessons ledger, promotion | `services/jorah-learning/`, `config/learning.json`, `config/learning-review.prompt.md`, `workspace/LESSONS.md` (template), the lessons rule in `workspace/AGENTS.md`, `deploy/jorah-learning.*` | Nightly run in `shadow` works end to end on fixtures; every rule in section 4 has a test; undo works |
| L4 | Memory repair, snapshots, drift | `config/pc/*memory*`/`*dreaming*` patches, `scripts/pc/learning_snapshot.py`, `services/jorah-watchdog/drift.py` | Cause of Dreaming's 0 promotions written down with a fix ready as a patch; snapshot and restore tested; drift knows learned files and flags writes missing from `applied.jsonl` |
| L5 | Offline skill optimiser | `lab/optimize/` | Optimises a fixture skill against a fake gate, stays in budget, refuses protected targets, writes a branch and a report |

## 6. Status

| ID | Source | Tests | Install on PC | Live (shadow) | Live (auto) |
|---|---|---|---|---|---|
| L1 | building | – | waits for Adam | – | – |
| L2 | building | – | waits for Adam (grader user, eval key) | – | – |
| L3 | building | – | waits for Adam (timer) | – | – |
| L4 | building | – | waits for Adam (patches) | – | – |
| L5 | building | – | not planned before L2 is live | – | – |

## 7. Adam's decisions

Asked again at the end of the build, with previews:

1. Install the guard update (L1) and the drift update (L4).
2. Create the grader user and paste the eval lane's API key (L2, `05` §7.6 step 1), and the per-run cap.
3. Install the nightly learning timer in `shadow` (L3). This replaces the "not now" of 2026-11-08
   (`05` §7.9) only on his yes.
4. Apply the Dreaming fix and decide on `dreaming-safe` (L4, `13` §9.2).
5. After two weeks of `shadow`: which layers move to `auto`.

## 8. Not in scope

Weight training or fine-tuning; HUD changes (the digest uses the existing command path); Telegram;
changes to the guard's blocking rules beyond adding signal logging; any change Jorah makes to his own
rules files.
