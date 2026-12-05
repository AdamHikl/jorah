# jorah-learning

The nightly self-learning loop (ADR 0020, plan `docs/plan/15-self-learning.md` §3–§4, contract
`docs/contracts/jorah-learning-v1.md`). Python stdlib only. Ships in **shadow**: it logs what it
would do and writes nothing live.

| File | Job |
|---|---|
| `run.py` | One nightly run under a lock: reflect, promote (and undo), digest. `--dry-run`, `--json`. Exit 75 = another run holds the lock. |
| `reflect.py` | Picks yesterday's untainted `main` sessions with a signal, asks the model for ledger deltas, drops any delta whose evidence is not a selected signal turn or whose text looks copied (quote, URL, contact, injection). |
| `promote.py` | The seven conditions of plan §4, per layer mode (off/shadow/propose/auto). Snapshot, write, `applied.jsonl` row with sha256. `apply L-xxxx` = Adam's yes in propose mode. Undo from `unlearn_request` signals. |
| `digest.py` | Weekly digest in `state/digest/YYYY-Www.md`. Missing metrics show as "no data". |
| `ledger.py` | Append-only `ledger.jsonl`, folded to current items. |
| `common.py`, `sig.py`, `adapter.py`, `lock.py` | Paths and checks, signal reading, model and transcript access (OpenClaw or a fake), the run lock. |

State (`JORAH_LEARNING_STATE`, default `~/.local/state/jorah-learning`, mode 700): `ledger.jsonl`,
`applied.jsonl`, `runs.jsonl`, `digest/`. Config: `config/learning.json` (missing = everything off;
caps can only be tightened). Session text goes only to the model, never into a file.

Tests: `python3 -m unittest discover -s services/jorah-learning/tests` (part of `just unit`).
Unit files: `deploy/jorah-learning.{service,timer}` (written, not installed).
