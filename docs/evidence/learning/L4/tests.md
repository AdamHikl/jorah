# L4: tests

Date: 2026-12-05, on the Mac (Python stdlib only). Tier reached: **source + unit tests**. Nothing
installed or run on the PC except the read-only diagnosis in `dreaming.md`.

| Suite | Command | Result |
|---|---|---|
| Snapshot tool | `python3 -m unittest discover -s scripts/pc/tests` | 111 tests OK (17 new in `test_learning_snapshot.py`) |
| Drift check | `python3 -m unittest discover -s services/jorah-watchdog/tests` | 129 tests OK (16 new in `LearnedDrift`; the 113 existing tests unchanged and passing) |
| Whole repo | `just check` | exit 0 (re-run after rebase before the push) |

## What the new tests cover

`scripts/pc/learning_snapshot.py` (contract §5):
- take / list / restore round trip; ids `S-<UTC>Z`, with a `-N` suffix on a clash; list newest first.
- A restore removes a covered file created after the snapshot; files outside the covered set are
  never touched.
- `--dry-run` writes nothing and reports what would change.
- Keeps 30; pruning never deletes the snapshot being restored.
- Modes: folders 700, snapshot copies and manifest 600; restored files get their recorded mode.
- Refused, with nothing written: manifest paths with `..`, absolute paths, paths outside the
  covered roots, paths through a symlinked folder; a stored copy whose sha256 differs from the
  manifest; restoring over a symlink; an id that doesn't match the pattern (e.g. `../x`).
- Symlinks are skipped on take.
- A failure mid-restore rolls back the files already replaced and exits non-zero.
- A real restore first takes a `pre-restore <ID>` snapshot (returned as `pre_restore`); a restore
  with nothing to change takes none.
- CLI through `python3 -I` in a subprocess: JSON shapes and non-zero exit with
  `{"v":1,"ok":false,"error":…}`.

`services/jorah-watchdog/drift.py`, learned section:
- Hash equal to the last v1 row's `sha256_after` → in `learned` (reported, no message).
- Different → `learned_drift`, "changed outside the promoter"; an older matching row does not
  excuse it (last row wins).
- Rows with another `v` skipped and counted (`applied_unknown_rows`); malformed lines counted
  (`applied_malformed_lines`).
- Alias target `memory/inbox/skill-proposals.md`.
- `LESSONS.md` with no row but equal to the reviewed template in `/opt/jorah` → reported.
- Workshop skill folders by tree hash, match and mismatch; `.archive` ignored; row for a folder
  that is gone → "missing".
- Missing `applied.jsonl` → `applied: "missing"`, no crash; symlinked one is not followed.
- `report_text` alarms only on learned drift; learned matches alone return None as before.
- Drift's tree hash equals `learning_snapshot.tree_sha256` (the test loads the script by path).
- Reviewed-file behaviour: all existing tests pass unchanged; alarm text without learned drift is
  byte for byte the same.

## Not tested

- Nothing on the PC: the root drift unit (ProtectHome=read-only, so reading `/home/jorah` works by
  design), the jorah user's real home, real workshop folders. Those are `adam-steps.md` step 1.
- The config patches: no dry run was run (a dry run reads the live config through the CLI and is an
  Adam step). Their keys were checked read-only against `config schema` and the dev eval.

## Contract questions (for the coordinator)

1. **Deletions in `applied.jsonl`.** §3 does not say how a removal is logged (e.g. a skill
   archived). L4 treats a row with an empty or null `sha256_after` and the file gone as a promoter
   deletion (reported, not alarmed). L3 should write it that way, or the contract should say.
2. **The workshop folder has two writers.** `skills.workshop.autonomous.mode` is `auto` live, so
   OpenClaw's own workshop writes `workshop-skills/` too, not only the promoter. Every such change,
   and the existing `claude-code-git-task` folder (no row yet), will alarm as "no applied row".
   Either the promoter becomes the only writer (workshop mode off or `manual`), or the contract
   accepts these alarms, or a baseline row is written once by hand. L4 left the rule strict.
3. **Workshop targets are per folder** (`workshop-skills/<name>`, tree hash, as in the shared note),
   not per file. The contract should state it, with the tree-hash definition.
4. **`memory/inbox/skill-proposals.md`** alarms on any write without a row. If Jorah or another
   writer may append there, it should not be a learned target, or those writers must log rows.
5. **No reviewed `workspace/LESSONS.md` template exists in the repo yet**, so the template baseline
   only works once one is deployed to `/opt/jorah/workspace/LESSONS.md`.
6. **Deep-phase thresholds are configurable** on 2026.11.6 (the live schema accepts
   `phases.deep.minScore`, `minRecallCount`, `minUniqueQueries`, `recencyHalfLifeDays`,
   `maxAgeDays`), contrary to `reference/memory-config.md`. Plan text that says they are internal
   can be corrected.
7. **MEMORY.md is in the snapshot set but not a drift target**: Dreaming writes it nightly, outside
   the promoter. Correct per the contract's paths table, noted so nobody expects drift to watch it.
8. **`list` order with suffixed ids** is not specified; L4 sorts by timestamp, then suffix as a
   number (`-10` after `-2`).
