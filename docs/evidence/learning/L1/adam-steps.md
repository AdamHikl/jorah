# L1: Adam's steps (preview, nothing done yet)

Nothing here has run. Each step waits for Adam's yes, in the session that holds the live Gateway.
Plan `15` §7 decision 1 (install the guard update).

## 1. Deploy the guard (needs a yes; one Gateway restart)

On the PC, from an up-to-date `main` in the session that owns the live Gateway:

```bash
scripts/pc/deploy_reviewed.py deploy plugins/jorah-guard scripts/pc/learning_metrics.py
```

Expected: the guard's files deployed and recorded; the tool prints
`gateway: restart (once, after the last deploy of this change) for plugin jorah-guard`.
Then, with the Gateway idle:

```bash
sudo systemctl start jorah-gateway-recycle.service
```

Expected in the Gateway log: `jorah-guard: matrix loaded; state ok`. No config change is needed: the
defaults are the contract paths (`/home/jorah/.local/state/jorah-learning/`, `/home/jorah/.jorah-lab/`).

Undo: deploy the previous `plugins/jorah-guard` from `main` the same way and restart once.

## 2. Check it in Telegram or the HUD (signed in, Adam's own chat, `/new` first)

1. Send `/jorah-learned`. Expected: `Digest: no data yet …` and `Metrics: no data yet.` (never 0).
2. Send `/jorah-learn-mode`. Expected: `Learning modes: not configured …` until L3's
   `config/learning.json` is deployed, then one line per layer, all `shadow`.
3. Ask something, then reply `no, I meant the other one`. Then on the PC, as `jorah`:
   ```bash
   tail -n 3 ~/.local/state/jorah-learning/signals.jsonl
   ```
   Expected: a `correction` row with `source` `adam-typed`, a 16-hex `simhash`, and none of your words.
   `stat -c %a ~/.local/state/jorah-learning ~/.local/state/jorah-learning/signals.jsonl` prints `700` and `600`.
4. Send `/jorah-unlearn L-0001`. Expected: `Recorded: undo L-0001 …` and an `unlearn_request` row.
   (Nothing is rolled back until L3's nightly run exists.)

## 3. Metrics (no timer; run by hand)

As `jorah` on the PC:

```bash
python3 /opt/jorah/scripts/pc/learning_metrics.py --dry-run
```

Expected: one JSON row per metric; `undo_rate_learned` null with `no applied.jsonl` until L3 applies
something. Without `--dry-run` it appends to `~/.jorah-lab/metrics.jsonl` (mode 600). A nightly timer
for it belongs with L3's learning timer and waits for that yes.
