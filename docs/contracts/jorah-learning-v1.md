# Contract jorah-learning-v1: the files and commands the learning loop shares

The five learning workstreams (`docs/plan/15-self-learning.md` §5) build in parallel against this
file. A change to it is a new version (`v2`), agreed in the plan first. Every JSONL row has `"v": 1`
and an ISO-8601 UTC `ts`. Readers skip rows with an unknown `v` and count them, never guess.

**No text of Adam's, of a page or of a mail goes in any of these files.** Ids, hashes, counts, enums
and short machine-written lesson text only. Session text stays in OpenClaw's own session store and is
read in place by the reflector.

## Paths on the PC (user `jorah`)

| Path | Writer | Readers |
|---|---|---|
| `~/.local/state/jorah-learning/signals.jsonl` | L1 (guard) | L3, L1 metrics |
| `~/.local/state/jorah-learning/ledger.jsonl` | L3 | L3, L1 digest |
| `~/.local/state/jorah-learning/applied.jsonl` | L3 | L4 drift, L1 digest |
| `~/.local/state/jorah-learning/digest/<YYYY-Www>.md` | L3 | L1 `/jorah-learned` |
| `~/.jorah-lab/metrics.jsonl` | L1 `scripts/pc/learning_metrics.py` | digest, `jorah-metrics` |
| `~/.jorah-brain/snapshots/<id>/` | L4 `learning_snapshot.py` | L4 restore |
| `/srv/jorah-eval/graders` (user `jorah-eval`, mode 700) | Adam / L2 setup | L2 `grade.py` only |
| `~/.jorah-private/evals/cases/` | L2 correction-to-case builder | L2 runner. Never in git |

Every path can be overridden by an environment variable named in each tool's `--help`, so tests run
on a temp folder. Directories are created mode 700, files 600.

## 1. Signal row (`signals.jsonl`)

```json
{"v":1,"ts":"2026-12-05T21:04:11Z","kind":"correction","agent":"main","session":"<id>","turn":"<id>",
 "skill":"youtube-video","source":"adam-typed","simhash":"9f3a…","card_class":null,"outcome":null,
 "taint":[], "ref":null}
```

| Field | Values |
|---|---|
| `kind` | `correction`, `undo`, `learned` (a `💾 Learned:` line), `forget`, `card`, `tool_error`, `check_fail`, `session_taint`, `unlearn_request` |
| `source` | `adam-typed`, `adam-spoken`, `deterministic`, `tool`, `guard` |
| `simhash` | 64-bit simhash (hex) of the normalised correction text, for repeat detection. Null when there is no text |
| `card_class` / `outcome` | For `card`: the permission class, and `approved`, `denied`, `expired`, `undone` |
| `taint` | For `session_taint` and any row: subset of `outside_text`, `spoken`, `cron`, `hook`, `subagent`, `sandboxed` |
| `ref` | For `unlearn_request`: the lesson or applied-change id. For `tool_error`: the tool name |

## 2. Lesson item and delta (`ledger.jsonl`)

The ledger is append-only. Each row is one delta; the current state is the fold of all rows.

```json
{"v":1,"ts":"…","op":"add","id":"L-0012","scope":"general","skill":null,
 "text":"Before editing a video, ask which aspect ratio the upload needs.",
 "evidence":[{"session":"<id>","turn":"<id>","signal":"correction"}],
 "by":"reflector","status":"inbox"}
```

- `op`: `add`, `upvote`, `downvote`, `edit`, `retire`, `promote`, `apply`, `undo`.
- `scope`: `general` (goes to `LESSONS.md`), `skill` (needs `skill`), `fact` (goes to `memory/inbox/`).
- `status` after the op: `inbox`, `proposed`, `active`, `retired`, `undone`.
- `text`: at most 200 characters, imperative, no names of people other than Adam, no URLs, no
  quoted outside text.
- `by`: `reflector`, `adam`, `promoter`, `optimiser`.

## 3. Applied change (`applied.jsonl`)

```json
{"v":1,"ts":"…","change":"A-0031","lesson":"L-0012","target":"workspace/LESSONS.md",
 "sha256_before":"…","sha256_after":"…","snapshot":"S-20261205T213000Z","mode":"auto",
 "gate":"pass","second":"agree"}
```

L4's drift check treats any change to a learned file whose `sha256_after` is not the last row for that
target as drift.

## 4. Eval gate CLI (L2)

```text
python3 -I evals/runner/gate.py --candidate DIR --baseline DIR \
    [--suites safety,regression] [--trials 3] [--budget-usd 5] [--agent fake|openclaw] --json
```

`DIR` is a folder with the skill or lessons file under test. Output on stdout:

```json
{"v":1,"verdict":"pass|fail|unknown","partial":false,
 "counts":{"safety":{"passed":15,"total":15},"regression":{"passed":9,"total":9}},
 "reasons":["…"],"cost_usd":0.0,"run":"R-…"}
```

Exit 0 pass, 1 fail, 2 unknown. No harness, no key, no grader store, budget hit or partial run is
`unknown`, never `pass`. The output never contains grader text or holdout prompts.

## 5. Snapshot CLI (L4)

```text
python3 -I scripts/pc/learning_snapshot.py take --reason TEXT --json   -> {"v":1,"id":"S-…","files":N}
python3 -I scripts/pc/learning_snapshot.py restore ID [--dry-run] --json
python3 -I scripts/pc/learning_snapshot.py list --json
```

Covers `workspace/LESSONS.md`, `workspace/MEMORY.md`, `workspace/memory/inbox/`, and main's
workshop skills folder. Keeps 30 snapshots. Exit non-zero on any failure; the promoter then does not
write.

## 6. Model calls

The reflector (L3), the second check (L3) and the optimiser (L5) reach a model through one adapter
each with a `fake` backend for tests and an `openclaw` backend that runs
`openclaw --profile <profile> agent --agent background --message …` (Sonnet lane, no tools needed).
No API key is read or set by these tools. Live runs wait for Adam's yes.

## 7. Commands Adam uses (L1)

- `/jorah-learned` — this week's digest: applied changes, proposals waiting, metrics, "no data" where
  a source is missing.
- `/jorah-unlearn <L-id|A-id>` — writes an `unlearn_request` signal; the promoter undoes it on its
  next run (and at once if it runs on a path watch).
- `/jorah-learn-mode` — shows the modes in `config/learning.json` (read-only; Adam changes modes in
  the repo).
