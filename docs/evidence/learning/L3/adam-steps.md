# L3: steps for Adam (preview, nothing done yet)

Each step needs Adam's yes. Nothing here has run. All commands on the PC (WSL) unless named.

## 1. Check two OpenClaw calls the loop depends on (read only)

In a Terminal on the PC, as `jorah`:

```bash
openclaw --profile jorah sessions tail --help
```

```bash
openclaw --profile jorah agent --help | grep -n -- "--message"
```

Expected: `sessions tail` takes `--agent`, `--session-key` and `--tail`; `agent` takes
`--message-file` (or the loop must switch to `--message`). If either differs, tell the coordinator:
`services/jorah-learning/adapter.py` changes before step 3.

## 2. Deploy the files (no schedule yet)

From the Mac, on `main`:

```bash
scripts/pc/deploy_reviewed.py deploy services/jorah-learning config/learning.json config/learning-review.prompt.md deploy/jorah-learning.service deploy/jorah-learning.timer
```

Expected: the files listed and recorded, last line `gateway: none`.

`workspace/LESSONS.md` and the new `workspace/AGENTS.md` are rules files: deploy them the same way,
copy them into `/home/jorah/workspace/` (backup first, owner `jorah`, mode 644 for AGENTS.md, 600
for LESSONS.md; LESSONS.md must equal the repo template byte for byte), then `deploy_reviewed.py record-live workspace/AGENTS.md=/home/jorah/workspace/AGENTS.md`.
`gateway: new session (/new)`. Do this only after the guard red-line gap (tests.md open item 1) is
closed, or accept the gap in writing.

## 3. One dry run by hand

```bash
sudo -u jorah mkdir -p -m 700 /home/jorah/.local/state/jorah-learning
```

```bash
sudo -u jorah env JORAH_PROFILE=jorah JORAH_WORKSPACE=/home/jorah/workspace python3 -I /opt/jorah/services/jorah-learning/run.py --dry-run --json
```

Expected: one JSON line with `"status": "ok"`, a `reflect` block (sessions found, deltas, rejected)
and `promote.shadow` decisions. No file changes (`ls -la /home/jorah/.local/state/jorah-learning`
stays empty). This does make one model call through `openclaw agent --agent background` if a
session has a signal (Sonnet lane, plan usage). If `signals.jsonl` does not exist yet (L1 not live),
expect `sessions: 0` and no model call.

## 4. Install the timer (a schedule: needs the yes)

```bash
sudo install -m 644 /opt/jorah/deploy/jorah-learning.service /opt/jorah/deploy/jorah-learning.timer /etc/systemd/system/
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now jorah-learning.timer
```

```bash
systemctl list-timers jorah-learning.timer
```

Expected: next run at 03:30 (plus up to 5 min). After the first night:
`journalctl -u jorah-learning --since today` shows one JSON line with `"status": "ok"`, and
`/home/jorah/.local/state/jorah-learning/digest/` has this week's digest. LESSONS.md is unchanged:
every layer is `shadow`.

Undo: `sudo systemctl disable --now jorah-learning.timer`, then remove the two unit files and
`daemon-reload`. State stays in `~/.local/state/jorah-learning` (delete only on Adam's yes).

## Later (not now)

Moving a layer from `shadow` to `propose` or `auto` is an edit of `config/learning.json`, its own
change and its own yes, after a week of shadow digests and once L2's gate and L4's snapshot tool are live.
