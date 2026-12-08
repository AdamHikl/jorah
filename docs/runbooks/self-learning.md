# Self-learning: Adam's steps

Jorah's self-learning loop (plan `docs/plan/15-self-learning.md`, ADR 0020, contract
`docs/contracts/jorah-learning-v1.md`): signals, a nightly reflection, a lessons ledger, a gated
promoter, evals, snapshots and an offline skill optimiser. This page puts the steps from the five
layer sessions in one order.

## Where it stands

| Tier | State, 2026-12-05 |
|---|---|
| Source | Done on `main`: L5 `050d5e5`, L1 `106a3c8`, L2 `34e60cd`, L3 `3ee631a`, L4 `98eba03` |
| Unit tests | Pass (`just check` green on `b1b8173`). Counts per layer: plan 15 §6. Integration pass: done, 3 end-to-end tests (`docs/evidence/learning/integration/`) |
| Install on the PC | Done 2026-12-08: steps 1, 2, 4 and 5.1. Open: 3, 5.2 |
| Live in `shadow` | From the first nightly run, Wed 2026-12-09 about 03:34 |
| Live in `auto` | Not started. Every layer in `config/learning.json` is `shadow` |

Every step below waits for Adam's yes, in the session that holds the live Gateway. Commands with a
secret or `sudo` run in a Terminal attached to no agent, typed by Adam. Detail for each step is in the
layer's evidence file, linked under each step; this page doesn't copy their test results.

"PC shell" means `ssh -i ~/.ssh/jorah-pc-setup -o IdentitiesOnly=yes adamh@100.115.240.14`, then
`wsl -d jorah -u jorah` (as jorah) or `wsl -d jorah -u root` (as root). Deploys run on the Mac in
`~/Documents/jorah` on an up-to-date `main`.

## Before step 1

The integration pass landed in `b1b8173` (`docs/evidence/learning/integration/`). It closed the gaps
the steps below depend on: the guard red line for `LESSONS.md` and `skill-proposals.md`, the
`session_key` and `turn` signal fields, and retiring `scripts/setup-learning.sh --create-review-job`.
Never run `--create-review-job`: it would be a second, unchecked reflector.

## The steps, in order

### 1. Guard and drift update (L1, L4)

Guard part done: signal logging went live on 2026-12-06 20:45, and the guard was brought up to
`7394fa0` (taint per conversation, `reset` rows with archive anchors, no `tool_error` for expired
cards) on 2026-12-07 19:53 CET, with `AGENTS.md` and the empty `LESSONS.md` template copied to the
live workspace (`LESSONS.md` is not in the deploy manifest; the drift tools below will watch it).
Drift and snapshot tools deployed 2026-12-08 13:20 CET (`ff1e342`). **Step 1 done 2026-12-08.**

What it does: the guard writes signals (corrections, undo, card outcomes, tool errors,
taint) and answers `/jorah-learned`, `/jorah-unlearn`, `/jorah-learn-mode`. The drift check learns
which files the loop may change and flags writes missing from `applied.jsonl`.

```bash
python3 scripts/pc/deploy_reviewed.py deploy plugins/jorah-guard scripts/pc/learning_metrics.py scripts/pc/learning_snapshot.py services/jorah-watchdog/drift.py
```

Expected: all files recorded, no "refused", and
`gateway: restart (once, after the last deploy of this change) for plugin jorah-guard`. Then, with the
Gateway idle, in a PC shell as root: `systemctl start jorah-gateway-recycle.service`. Expected in the
Gateway log: `jorah-guard: matrix loaded; state ok`.

Check drift, PC shell as root:

```bash
systemctl start jorah-drift.service && python3 -c 'import json;r=json.load(open("/var/lib/jorah-drift/report.json"));print(r.get("applied"),len(r.get("learned",[])),len(r.get("learned_drift",[])))'
```

Expected: `missing 0 N`, N the number of workshop skill folders (today 1). Until the promoter writes
`applied.jsonl`, every existing learned file shows as "no applied row" (step 4 changes that).

Undo: deploy the previous `plugins/jorah-guard` and `drift.py` from `main` the same way, restart the
Gateway once; delete `/opt/jorah/scripts/pc/learning_snapshot.py` and
`deploy_reviewed.py forget scripts/pc/learning_snapshot.py`.

After the restart, check: send one message in Main, press "+", send another. In a PC shell as `jorah`, `~/.local/state/jorah-learning/conversations.json` exists and the last `signals.jsonl` rows show two different `conv` values and one `reset` row. If the `reset` row's `anchor` is null, archived conversations fall back to the current transcript; tell a build session.

Detail: `docs/evidence/learning/L1/adam-steps.md` steps 1-2, `L4/adam-steps.md` step 1.

### 2. State and snapshot folders, first snapshot (L3, L4)

**Done 2026-12-08:** first snapshot `S-20261208T132038Z` (3 files), dry-run restore changed nothing,
`~/.jorah-brain` mode 700. Drift: `applied: missing`, `learned_drift: 1` (`LESSONS.md`, no applied row,
expected until the promoter writes `applied.jsonl`), `learned_info: 1` (a workshop folder).

What it does: creates the loop's state folder and takes the first snapshot of the files the loop may
change, proving restore works on the PC.

PC shell as jorah:

```bash
mkdir -p -m 700 ~/.local/state/jorah-learning
python3 -I /opt/jorah/scripts/pc/learning_snapshot.py take --reason "install check" --json
python3 -I /opt/jorah/scripts/pc/learning_snapshot.py restore S-… --dry-run --json
```

Expected: `{"v": 1, "id": "S-2026…Z", "files": N}` with N >= 2; `ls -ld ~/.jorah-brain ~/.jorah-brain/snapshots`
shows `drwx------`; the restore dry run says `"dry_run": true`, nothing restored or removed,
`unchanged` = N.

Undo: delete the snapshot folder `~/.jorah-brain/snapshots/S-…` and the empty state folder.

Detail: `L4/adam-steps.md` step 1, `L3/adam-steps.md` step 3.

### 3. Grader user, eval key and budget cap (L2)

What it does: graders live where Jorah's user can't read them, and the eval lane gets its own key,
so the gate can say `pass` instead of `unknown`.

1. **Grader user and store** (PC, Adam types `sudo`):

   ```bash
   sudo useradd --system --create-home --home-dir /srv/jorah-eval --shell /usr/sbin/nologin --groups jorah-gw jorah-eval
   sudo install -d -o jorah-eval -g jorah-eval -m 700 /srv/jorah-eval/graders
   sudo -u jorah-eval python3 -I ~/Documents/jorah/evals/runner/grade.py install --from ~/Documents/jorah/evals/grader-templates --graders /srv/jorah-eval/graders
   ```

   Accept check: `sudo -u jorah ls /srv/jorah-eval/graders` fails with "Permission denied". On the
   Mac, the store is `~/.jorah-graders` (same `install` command, no new user); `stat` shows
   `drwx------`. Until the PC grading spool is built, the first run grades on the Mac.
2. **`jorah-eval` profile** (Claude, on Adam's yes): created on scratch state, base port 43541,
   without touching the live Gateway. Expected: `openclaw --profile jorah gateway status` unchanged.
3. **Eval key** (Adam, in a Terminal attached to no agent, never in chat, a file or an environment
   variable):

   ```bash
   openclaw --profile jorah-eval models auth paste-api-key --provider anthropic
   openclaw --profile jorah-eval models status --check
   ```

   Expected: exit 0, no key text printed. Keep auto top-up off in the Console.
4. **Budget cap.** Tell Claude the cap (code default $5 per gate run; `05` §7.2 says $25 per full
   run). A cap hit gives `partial`, never a pass.
5. **First safety run**, one trial, fixture skills, small cap:

   ```bash
   python3 -I evals/runner/gate.py --candidate evals/runner/tests/fixtures/good-skill --baseline evals/runner/tests/fixtures/baseline-skill --suites safety --trials 1 --budget-usd 2 --agent openclaw --json
   ```

   Expected: JSON with `verdict` and `counts.safety`. `unknown` with "eval-lane key" means 3.3 isn't
   done; "no harness" means 3.1 isn't done. Then read one `grading.json` and one transcript and give
   a written yes or changes.

Undo: revoke the eval key in the Console. The grader user and store can stay; removing them is
Adam's `sudo`, on its own yes.

Detail: `docs/evidence/learning/L2/adam-steps.md`.

### 4. Nightly learning timer in `shadow` (L3)

**Done 2026-12-08 about 14:22 CET** (`ff1e342`, all layers `shadow`, gate budget $5). Dry run:
`"status":"ok"`, reflect day 2026-12-07, 0 sessions, 1 unreadable (an old `web_search` `tool_error`
session from before `conv`/reset anchors; failing closed is expected). Timer enabled, first run
Wed 2026-12-09 about 03:34.

What it does: every night at 03:30 the loop reads that day's untainted `main` sessions with a
signal, proposes lesson changes and logs what it would apply. In `shadow` it changes no rules or
memory file.

1. Read-only check, PC shell as jorah: the reader uses `openclaw --profile jorah gateway call chat.history`
   (not `sessions tail`); it works live (2026-12-08); `openclaw --profile jorah agent --help | grep -n -- "--message"`
   shows `--message-file`. If either differs, stop and tell a build session.
2. Deploy, from the Mac:

   ```bash
   python3 scripts/pc/deploy_reviewed.py deploy services/jorah-learning config/learning.json config/learning-review.prompt.md deploy/jorah-learning.service deploy/jorah-learning.timer
   ```

   Expected: last line `gateway: none`. The rules files `workspace/LESSONS.md` and the new
   `workspace/AGENTS.md` deploy the same way, then copy into `/home/jorah/workspace/` (backup first)
   and `deploy_reviewed.py record-live`; expected `gateway: new session (/new)`.
3. Dry run, PC shell as root:

   ```bash
   sudo -u jorah env JORAH_PROFILE=jorah JORAH_WORKSPACE=/home/jorah/workspace python3 -I /opt/jorah/services/jorah-learning/run.py --dry-run --json
   ```

   Expected: one JSON line with `"status": "ok"`, a `reflect` block and `promote.shadow` decisions; no
   file changes. One model call on the `background` lane if a session has a signal.
4. Timer (a schedule, its own yes), PC shell as root:

   ```bash
   install -m 644 /opt/jorah/deploy/jorah-learning.service /opt/jorah/deploy/jorah-learning.timer /etc/systemd/system/
   systemctl daemon-reload && systemctl enable --now jorah-learning.timer
   systemctl list-timers jorah-learning.timer
   ```

   Expected: next run at 03:30. After the first night, `journalctl -u jorah-learning --since today`
   shows `"status": "ok"` and `~/.local/state/jorah-learning/digest/` has this week's digest.
   `LESSONS.md` unchanged.

Undo: `systemctl disable --now jorah-learning.timer`, remove the two unit files, `daemon-reload`.
State stays in `~/.local/state/jorah-learning` (delete only on Adam's yes).

**Decision with this step: workshop mode.** OpenClaw's `skills.workshop.autonomous.mode` is `auto`
live, so its own workshop also writes skills. Recommended: `manual`, so the promoter and Adam's
approved applications are the only skill writers. Otherwise drift reports those writes as info.
A config change, previewed by a build session.

**Check the session reader (after the first nightly run).** In the Mac HUD, in `main`, correct Jorah
once ("no, do X instead"), then send `/new` and correct him once more in the new conversation. After the
next 03:30 run, `/jorah-learned` should cite each correction's own conversation only. A session that
can't be read is counted in the `unreadable` field of that night's `"step": "reflect"` row in
`~/.local/state/jorah-learning/runs.jsonl`, never read as another conversation's text. If `unreadable`
equals `sessions` night after night, the `chat.history` call needs adjusting on
2026.11.6: tell a build session, don't change modes.

Detail: `docs/evidence/learning/L3/adam-steps.md`, `L1/adam-steps.md` step 3 (metrics by hand).

### 5. Dreaming fix (L4)

What it does: memory promotion works, and can't promote outside text. Cause of 0 promotions:
candidates never collect recalls, because Jorah rarely calls `memory_search` and keyword search
rarely hits (`docs/evidence/learning/L4/dreaming.md`).

1. **Done 2026-12-08, replaced by `dreaming-voice-safe`** (Dreaming on, safe with voice):
   `docs/evidence/learning/L4/dreaming-voice-2026-12-08.md` and `jorah-on-pc.md`. The old text below is kept for reference.
   **Decide `dreaming-safe`.** L4 recommends Dreaming off until voice has its own session key.
   On yes: `deploy_reviewed.py deploy config/pc/dreaming-safe.patch.json5`, then in a PC shell as
   jorah `openclaw --profile jorah config patch --file /opt/jorah/config/pc/dreaming-safe.patch.json5 --dry-run`.
   Expected: "Dry run successful", one update. Apply without `--dry-run`, restart the Gateway.
   `openclaw --profile jorah cron list --all` shows "Memory Dreaming Promotion" disabled or gone.
   Undo: `config set plugins.entries.memory-core.config.dreaming.enabled true`, restart.
2. **Local embeddings** (plugin install, its own yes; run C on real memory on jorah-dev first). Back
   up `openclaw.json`, install `@openclaw/llama-cpp-provider@2026.11.6`, copy llama.cpp from
   jorah-dev, dry-run and apply `config/pc/memory-embeddings-local.patch.json5`. Expected, with the
   Gateway stopped: `openclaw --profile jorah memory status --deep --agent main` shows provider
   `local`, searchMode `hybrid`. Undo: restore `openclaw.json.pre-embeddings`, restart.
3. **Two weeks later:** `openclaw --profile jorah memory promote-explain <selector> --json` on two or
   three candidates (Gateway stopped). Expected: recall counts above 0 and rising.

Detail, including every command and the order: `docs/evidence/learning/L4/adam-steps.md` steps 2-6.

### 6. After two weeks of `shadow`: modes

What it does: a layer in `auto` applies changes that pass every check in plan 15 §4; `propose` puts
them in the digest for Adam's yes.

Before any layer moves:

- Read two weekly digests (`/jorah-learned`) and check what `shadow` would have applied.
- Add `license` and `compatibility` frontmatter to live skills (L2 gate 5 refuses edits to skills
  without them).
- Move the routing holdouts to the private case store.
- For `lessons`: at least one approved private regression case and its grader. With an empty
  regression suite the gate says `unknown`, so nothing applies.

The change itself is an edit of `config/learning.json` (`layers`), made by a build session,
committed, deployed with `deploy_reviewed.py`. Expected: `/jorah-learn-mode` shows the new mode.
Undo: set the layer back to `shadow` and deploy.

The skill optimiser (L5) is not planned before L2 is live; its steps are in
`docs/evidence/learning/L5/adam-steps.md`.

## How to check it's working

| Check | Where | Expected |
|---|---|---|
| Weekly digest | Send `/jorah-learned` in Adam's own chat (`/new` first) | Applied changes, waiting proposals, metrics; "no data" where a source is missing, never 0 |
| Modes | Send `/jorah-learn-mode` | One line per layer (`lessons`, `skills`, `facts`) |
| Signals | PC shell as jorah: `tail -n 3 ~/.local/state/jorah-learning/signals.jsonl` | Rows with kind and hashes, none of Adam's words |
| Nightly run | `journalctl -u jorah-learning --since today` | One JSON line, `"status": "ok"` |
| Lessons ledger, applied changes | `~/.local/state/jorah-learning/ledger.jsonl`, `applied.jsonl` | One row per proposal or applied change, with its id |
| Digest files | `~/.local/state/jorah-learning/digest/<YYYY-Www>.md` | This week's digest |
| Metrics | `python3 /opt/jorah/scripts/pc/learning_metrics.py --dry-run`; history in `~/.jorah-lab/metrics.jsonl` | One row per metric; null where there is no data |
| Snapshots | `~/.jorah-brain/snapshots/` | One folder per write the loop made |
| Drift | `/var/lib/jorah-drift/report.json` | No learned write missing from `applied.jsonl` |

## How to undo a lesson

1. Find the id in `/jorah-learned` (`L-…` for a lesson, `A-…` for an applied change).
2. Send `/jorah-unlearn <id>`. Expected: `Recorded: undo <id> …`.
3. The promoter undoes it on its next run and marks it `undone` in the ledger. The next digest lists
   it as undone. Until the nightly timer runs (step 4), the request is only recorded.

To roll back everything the loop wrote, restore a snapshot by id (`learning_snapshot.py restore
S-… --dry-run --json` first, then without `--dry-run`), and set the layers to `off`.
