# 15. Self-learning: Jorah learns from his sessions and mistakes

**Status, 2026-12-08: L1 to L4 installed on the PC and live in `shadow` from the first nightly run
(Wed 2026-12-09, about 03:34). L5 not installed. `auto` still waits for two weeks of `shadow`.**
Built 2026-12-05 in source and unit tests; an end-to-end integration test across all five passes (`b1b8173`). Integration evidence: `docs/evidence/learning/integration/`. Section 6 is the live status, section 7 the decisions waiting
for Adam, and `docs/runbooks/self-learning.md` his steps in order. Decision record: ADR 0020. Shared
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

Tier reached: **source + unit and integration tests**, 2026-12-05 (`just check` green on `b1b8173`:
1,561 Python and 1,055 node tests, 0 failures). Open tiers:
install on the PC, live in `shadow`, live in `auto`. Evidence per layer: `docs/evidence/learning/L1`
to `L5` (`tests.md`, `adam-steps.md`). Integration pass: done in `b1b8173` (3 end-to-end tests: full loop, gate `unknown`, tainted session;
4 interface bugs fixed; contract "v1 amendments"). Session reader fixed in `98976c7` (2026-12-06):
the reflector and second check read session text from the Gateway's `chat.history`, pinned to the
session id and split at reset boundaries, and get nothing (skip, or `unknown` → propose) when they can't
prove it is the right conversation; tool arguments and result bodies never reach the model. The old
`sessions tail` read showed no text at all. Unverified until the PC: the exact `chat.history` reply on
OpenClaw 2026.11.6. Live check 2026-12-07 (`docs/evidence/learning/integration/tests.md`, "Live check fixes"): the guard's signal logging is live since 2026-12-06 20:45 (shipped with another guard deploy), HUD-typed turns are recorded, nothing else is installed. Fixed in `7394fa0` and live since the guard redeploy of 2026-12-07 19:53 CET (with `72a65ee`; checked: `conversations.json` exists and every new row carries `conv`; `LESSONS.md` template copied to the live workspace and `AGENTS.md` points to it): taint is judged per conversation (`conv`), a tainted conversation still gives proposals but never auto-applies; reset archives are read with an anchor from a `reset` row; expired or denied cards no longer log a `tool_error`. Open guard decision for Adam: a finished `deep` child's taint mark stays on main's session id across resets, so every main conversation reads as tainted and nothing from main auto-applies until those marks are dropped at a reset. Open source items: `config/learning.json` gate suites leave out `routing`, so `skills` in `auto` always wait as
proposed (fails closed, Adam's call); undoing a fact leaves an empty inbox day file.

| ID | Source | Tests | Install on PC | Live (shadow) | Live (auto) |
|---|---|---|---|---|---|
| L1 | done, `106a3c8` | 643 guard (19 new) + 8 metrics pass; integration pass | done 2026-12-08 (guard from `7c64656`, metrics) | from the first nightly run, 2026-12-09 | waits for Adam, after two weeks of shadow |
| L2 | done, `34e60cd` | 42 pass (fake agent): 15 safety, 10 routing cases; integration pass | budget $5 decided; grader user and eval key wait for Adam | waits for Adam: first safety run | waits for Adam |
| L3 | done, `3ee631a` | 60 pass (fake backend); integration pass | done 2026-12-08: deploy, dry run `ok`, timer enabled | from the first nightly run, 2026-12-09 03:34 | waits for Adam: `config/learning.json` edit per layer |
| L4 | done, `98eba03` | 111 snapshot + 129 drift pass; integration pass | done 2026-12-08: snapshot, drift, Dreaming safe with voice; embeddings patch open (optional) | live 2026-12-08 | n/a |
| L5 | done, `050d5e5` | 26 pass (fake gate); integration pass | not planned before L2 is live | – | – |

## 7. Adam's decisions

Asked again at the end of the build, with previews. Steps for each: `docs/runbooks/self-learning.md`.

1. Install the guard update (L1) and the drift update (L4). **Done 2026-12-08.**
2. Create the grader user and paste the eval lane's API key (L2, `05` §7.6 step 1). Still Adam's.
3. **Per-run eval budget cap.** Code default: $5 per gate run; `05` §7.2 says a full run stops at $25.
   Adam names the cap (for example $5 per gate run, $25 per full run, one full run a month). A cap hit
   gives `partial`, never a pass. **Decided 2026-12-08: $5 per gate run.**
4. Install the nightly learning timer in `shadow` (L3). This replaces the "not now" of 2026-11-08
   (`05` §7.9) only on his yes. **Done 2026-12-08**: timer enabled, all layers `shadow`.
5. Apply the Dreaming fix and decide on `dreaming-safe` (L4, `13` §9.2). L4 found the cause of 0
   promotions: candidates never collect recalls because Jorah rarely calls `memory_search` and
   keyword search rarely hits (`docs/evidence/learning/L4/dreaming.md`). **Decided and applied
   2026-12-08: "Dreaming on, safe with voice"** (`dreaming-voice-safe`, not `dreaming-safe`;
   `docs/evidence/learning/L4/dreaming-voice-2026-12-08.md`).
6. **OpenClaw workshop autonomous mode.** `skills.workshop.autonomous.mode` is `auto` live, so
   OpenClaw's own workshop also writes `workshop-skills/`. Recommendation: set it to `manual`, so the
   promoter and Adam's approved applications are the only skill writers. Otherwise accept that drift
   reports those writes as info.
7. **Routing holdouts to the private case store.** The 4 routing holdouts are in this repo, which
   Jorah and L5 can read. Real holdouts belong in the private store; the public ones stay a starter.
8. **`license` and `compatibility` frontmatter on live skills.** L2 gate 5 refuses edits to a skill
   without them, so no live skill can pass the gate until they are added.
9. **`lessons` in `auto` needs a regression case first.** An empty regression suite gives `unknown`,
   so `lessons` can't apply until at least one approved private regression case and its grader exist.
10. After two weeks of `shadow`: which layers move to `auto`.
11. Guard taint marks across resets (found 2026-12-07): drop a parent's taint marks for `deep` children that finished before a reset, so a new Main conversation starts clean. Until then nothing from Main auto-applies. A guard security change, built only on Adam's yes. **Built 2026-12-08 on Adam's yes (on top of `fbae8ba`), live since the 15:12 CET restart of 2026-12-08, see evidence** (`docs/evidence/learning/integration/tests.md`, "Taint marks across resets (2026-12-08)").

## 8. Not in scope

Weight training or fine-tuning; HUD changes (the digest uses the existing command path); Telegram;
changes to the guard's blocking rules beyond adding signal logging; any change Jorah makes to his own
rules files.
