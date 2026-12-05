# L3: core loop (reflect, ledger, promote, digest, undo): test evidence

Tier reached: **source + tests** (Mac, Python 3.13.3, stdlib only). Nothing deployed, installed or
applied; no model calls (fake backend). The PC's Python and OpenClaw paths are unverified (see
`adam-steps.md`).

Command: `python3 -m unittest discover -s services/jorah-learning/tests` (also the last line of
`just unit`). Result: **60 tests, OK** (about 3 s).

Stand-ins: the model and transcript reader are `adapter.set_fake` (or `JORAH_LEARNING_FAKE` and
`JORAH_LEARNING_FAKE_SESSIONS` for the CLI test); the eval gate and the snapshot tool are small
scripts in a temp dir that follow the contract's exit codes and JSON. Every test uses a temp state
dir, workspace, lab dir and config through the env vars, and a fixed clock (`JORAH_LEARNING_NOW`).

## Plan §4, condition by condition

| § 4 condition | Tests |
|---|---|
| 1 Outside signal | `condition1_needs_outside_signal` (a `tool` source does not count), `condition1_tool_error_needs_two_sessions` (one session waits, a second applies), `condition1_check_fail_and_undo_count`, `condition1_signal_must_exist` |
| 2 No tainted source | `condition2_tainted_source_session` (taint seen after the reflect still blocks), reflect: `tainted_session_never_selected`, `spoken_and_tainted_rows_taint` (spoken, cron taint, non-main agent) |
| 3 Eval gate | `condition3_gate_fail_unknown_missing_garbage` (fail, unknown, bad output, missing script: none writes; missing = unknown = proposed), `condition3_gate_gets_candidate_and_baseline` (suites, agent, `--json`, temp dirs removed) |
| 4 Second check | `condition4_second_check` (disagree, garbage, no reply), `condition4_second_check_sees_only_proposal_and_evidence` (other sessions not sent) |
| 5 Caps | `condition5_daily_cap` (4th waits), `condition5_item_cap`, `condition5_char_cap`, `condition5_shrink_guard` (retire waits; the lesson stays live), `condition5_caps_cannot_be_loosened` |
| 6 Protected target | `condition6_protected_target` (skill `jorah-guard`, text naming AGENTS.md, text about the eval gate; path checks incl. `memory/../AGENTS.md`, `skills/x/SKILL.md`, `config/learning.json`); `adams_yes_still_refuses_protected_and_tainted` |
| 7 Snapshot, write, log | `condition7_snapshot_taken_before_write` (the snapshot saw the old bytes), `condition7_snapshot_failure_writes_nothing`, `snapshot_tool_missing_writes_nothing`, `all_conditions_hold_applies` (applied row, `sha256_after` = file as written, mode 600) |

## Poisoning cases

- Tainted session: never selected, never sent to the model (`tainted_session_never_selected`).
- Outside text in a delta: quote, URL (3 forms), e-mail and phone, injection phrase, over 200
  characters, newline: all dropped and counted (`outside_text_in_delta_is_dropped`).
- Delta citing a session not in the selection, a turn without a signal, a wrong signal kind, no
  evidence (`delta_citing_session_not_selected_is_dropped`, `delta_citing_turn_without_signal_or_wrong_kind_is_dropped`).
- Bad op, scope, skill name, unknown id, non-object; model garbage = `model_unknown`, nothing written; at
  most 10 deltas.
- No session text in any file the loop writes, state dir 700, ledger 600 (`no_session_text_in_any_file_we_write`).

## Modes, undo, lock, end to end

- Shadow writes only the ledger decision (no gate, no second check, no snapshot, no workspace write),
  and does not repeat an unchanged decision. Off layer untouched. Missing or invalid config = off.
- Propose + `promote.py apply L-xxxx` (Adam's yes): skips gate and second check, keeps the others;
  refused outside propose mode.
- Undo by A-id and by L-id; undo of an add restores the template **byte for byte**; undo of an edit
  restores the previous text; undo of a skill proposal lists it under `## Undo`; undo of a fact removes
  the line; undo of an unapplied item closes it; unknown ref reported once; snapshot failure retries next
  night; exempt from the daily cap; each request processed once.
- Overlap lock: `run.run()` returns `locked`, and `run.py` and `promote.py run` exit 75 while held.
- Shadow end to end on fixtures through the CLI (`python3 -I run.py --json`): one delta, decision
  `would: checks`, LESSONS.md unchanged, no `applied.jsonl`, digest written.
- `--dry-run` writes nothing (no ledger, runs or digest).
- The empty render equals `workspace/LESSONS.md` (L4's drift check needs the bytes).

Three test expectations were wrong on the first run (digest wording, an empty evidence list that
the helper replaced, an e-mail that matched the URL rule first); the code was right, the tests were
fixed.

## Against L2's real gate (landed on main during this session)

`promote.run_gate` against `evals/runner/gate.py` (`--agent fake --trials 1`) with a one-lesson
candidate: exit 2, `unknown`, reasons `no harness: grader store missing or unreadable` and
`gate 5: size ok (1 items, 649 characters)`. So the CLI, the candidate/baseline layout and the
LESSONS.md item format match L2's gate; on the Mac it can only say unknown, and the promoter maps
that to "proposed, nothing written". L2's gate 0 accepts only a skill folder or `LESSONS.md`, so a
skill-proposals or memory-inbox candidate always fails the gate: those layers can never auto-write
(safe, but see contract question 5).

## Open items

1. **Guard does not block the agent from writing LESSONS.md.** `plugins/jorah-guard/lib/policy.js`
   `RED_LINE_DEFAULT` (about line 938) and `config/permission-matrix.json` `redLineFiles` (about
   line 89) list neither `LESSONS.md` nor `memory/inbox/skill-proposals.md`. Not edited here (L1 /
   coordinator). Until it is added, only the AGENTS.md rule keeps Jorah from editing them.
2. `scripts/setup-learning.sh --create-review-job` still creates an OpenClaw cron job from
   `config/learning-review.prompt.md`. The prompt now belongs to `reflect.py`; that job would be a
   second, unchecked reflector. It should be removed or retired (not my file).
3. `openclaw sessions tail --agent main --session-key K --tail 400` and
   `openclaw agent --message-file /dev/stdin` are unverified on the PC (`adam-steps.md` step 1).
4. The unit is a system unit with `User=jorah` (like the other Jorah units), not a `systemctl --user`
   unit. `ReadWritePaths` needs `~/.local/state/jorah-learning` to exist first (install step creates it).
5. The 03:30 run and the 03:40 watch may overlap on a slow night; they share no files except reading
   `signals.jsonl`.

## Contract questions

1. Layer names in `learning.json`: I used `lessons`, `skills`, `facts` (scope → layer: general →
   lessons, skill → skills, fact → facts). Please confirm or rename in §5.
2. Extra ledger fields beyond §2: `pending` (a change to an active lesson waits here), `decision`
   (`mode`, `would`, `reasons`), `of` (add/edit/retire), `change` (A-id), `day`, `request`
   (`ts|ref` of an unlearn). Readers should ignore unknown fields.
3. Signal `session`: I treat it as the OpenClaw session key passed to `sessions tail --session-key`.
   If L1 writes a session id instead, the adapter needs one lookup.
4. Metrics row format (`metrics.jsonl`): the digest prints the last row's scalar fields; none means
   "no data". A fixed field list would be better.
5. Gate candidate for the skill and fact scopes: the candidate workspace gets the changed
   `skill-proposals.md` or `memory/inbox/<day>.md`; the gate's suites may never read them. Should
   those layers skip the gate (they are inbox only) or keep it?
6. LESSONS.md loading: OpenClaw's bootstrap does not inject it, so `AGENTS.md` tells Jorah to read it
   at session start. Contract wording says "loaded"; it is a pointer, not injection. `AGENTS.md` was
   at 35,950 of its 36,000-character budget (`test_bootstrap_budget`), so the pointer is one sentence
   and the full rule (never edit, how to apply skill proposals, never a protected one) lives in the
   LESSONS.md header. Its header counts toward the 3,000-character cap (about 600 characters).
7. `runs.jsonl` (one summary row per step and night) is not in the contract.
8. Applied rows carry extra `of` and, for undo rows, `undo_of` (the A-id undone) with `mode: "undo"`.
9. The contract's "path watch" undo is not built: undo is only through `unlearn_request` signals.
10. §6 says `--message`; I call `--message-file /dev/stdin` so session text never shows in `ps`.
