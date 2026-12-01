# Local embeddings for memory search: A/B on jorah-dev (2026-12-01)

Approved by Adam in chat ("Yes, run the test"). **jorah-dev only; the live `jorah` profile and Gateway
were not touched.** The corpus is fiction (`evals/memory/corpus/`); no real memory was read or indexed.
Files here hold ids, ranks and numbers only.

## Tier reached

Source + dev measurement: CLI runs A/B, then (same day, Adam's "Yes, run it") a warm search through a
jorah-dev Gateway (section "Warm Gateway"). Not measured: the live Gateway, real memory (run C), an agent
turn's own `memory_search`, signed-in use.

## Setup

- OpenClaw 2026.11.6 on the PC (WSL `jorah`). Plugin `@openclaw/llama-cpp-provider` 2026.10.9 → 2026.11.6
  (published 2026-11-19, older than 7 days; installed with the explicit version because `plugins update llama-cpp`
  would pick 2026.11.13, released 2026-12-01).
- Dev config: `config/pc/dev/embeddings-eval.patch.json5`; dry run "14 update(s) validated", applied with the
  backup `openclaw.json.pre-embeddings` (sha256 prefix `3447e2157048fbff`).
- Router: existing llama.cpp b10809 `llama-server`, pinned to `127.0.0.1:43185`; preset `models-embed.ini`
  with only embeddinggemma-300m-qat-Q8_0 (existing 329 MB GGUF). `models: []`, so no chat model.
  No model or llama.cpp build was downloaded by the runs: `models/llama.cpp/` still holds only that GGUF
  (dated 2026-11-06) and the b10809 binary was reused. The plugin update itself fetched the npm package
  and its dependencies (fs-safe 0.26.13, jszip 3.10.2, lie 3.3.0, setimmediate 1.0.5; all older than 7 days).
- `memeval` agent with the fiction corpus as its workspace: 7 files, 25 chunks.
- Runner `scripts/dev/memory-eval.sh` (refuses any profile but jorah-dev); scorer `evals/memory/score.py`.
  Each question: 1 warm-up (not scored) + 3 scored runs = 60 timings per run. Hit = expected file and line in
  the top 5 of `memory search --json --max-results 5`.

## Results

| | Run A: keywords (`provider: "none"`) | Run B: local embeddings (`"local"`, hybrid) |
|---|---|---|
| Valid run (index ready, no stale/warning, no failed search) | yes | yes: vector `available`, `semanticAvailable`, state `complete`, 768 dims, searchMode `hybrid`, embedding probe ok, identity valid |
| Found in top 5 (of 20) | **9** | **16** |
| Found at rank 1 | 5 | 9 |
| fact (8, shares words with the note) | 7 | 8 |
| paraphrase (6, no shared words) | 2 | 5 |
| hard (6: four Czech↔English, two two-part/inferred) | 0 | 3 |
| Rank identical across the 3 repeats | yes | yes |
| Index rebuild (`memory index --force`) | 5.9 s | 15.2 s |

Per question (A → B; `-` = not in top 5): 1 1→1, 2 1→1, 3 1→1, 4 -→2, 5 5→2, 6 2→2, 7 3→2, 8 1→1,
9 -→1, 10 -→-, 11 3→2, 12 1→1, 13 -→2, 14 -→1, 15 -→1, 16 -→-, 17 -→-, 18 -→1, 19 -→2, 20 -→-.
No question A found was lost by B. Still missed by both: 10 (paraphrase "rude to phone him"), 16 and 17
(English question, Czech note), 20 (Czech question, English note).

### Latency

- CLI wall time per search (includes Node startup, plugin load and, in B, starting the router and loading the
  model, because the CLI stops its local service on exit: `stopping local model service: reason=host-shutdown`):
  A p50 5.51 s / p95 6.06 s; B p50 7.55 s / p95 8.35 s / max 13.7 s.
- Added by B over A, paired per question and repeat (n = 60): **p50 2.04 s, p95 2.81 s, max 8.17 s.**
- `openclaw --version`: 127-133 ms. First search after the index (cold): A 5.57 s, B 8.38 s.
- Warm router (same binary and args started once, 20 questions × 3 sent to `/v1/embeddings` with the query
  prefix): **p50 13.4 ms, p95 16.3 ms, max 22.8 ms**; first request including model load 0.50 s.
  Router ready in 280 ms (`readyMs=280`). This covers the embedding only, not the vector query or the
  Gateway path.
- One health probe timed out during the B index (`fetch timeout after 2000ms … /health`); the index completed.

### Memory (RSS, sampled every 250 ms)

- llama.cpp tree (router + model child): baseline 0; peak 591 MB during run B; 426 MB warm and idle after
  60 embeddings. jorah-dev CLI tree peak: 137 MB in both runs (no change).
- MemAvailable before the runs: 8.97 GiB (A), 9.17 GiB (B). RSS figures are MiB (kB from /proc ÷ 1024).

### Ports and firewall

- Listening ports of llama.cpp processes during B: `127.0.0.1:43185` (router) and 81 model-child ports, all in
  52835-56883, inside the ephemeral range 52810-56905 (`@ephemeral`). None outside the allowed set.
- `oifname "loopback0" counter … reject`: 3 packets before run B, 3 after, so the firewall refused nothing
  during run B. **No firewall change needed.**

## Warm Gateway (2026-12-01, 21:39-21:48)

Approved by Adam ("Yes, run it") after a preview. Gate fixed in advance: **p95 of the 60 paired differences
(memory.search ms − health ms, reps 1-3, local) under 1.5 s.**

**How.** Backup `~/backups/jorah-dev-pre-gwtest-20261201-213904.tar.gz` (mode 600, models and llama.cpp
tools excluded). Same patch (dry run "14 update(s) validated", applied), corpus re-copied (tree hash
`9a3c6e157f1b22fc`). For each phase, with the Gateway stopped: `config set memory.search.provider`,
`memory index --force --agent memeval`, `memory status --deep --json` (A: keywords, 7 files / 25 chunks, not
dirty; B: local, hybrid, vector complete, probe ok). Then the dev Gateway ran as the temporary hardened unit
`jorah-dev-memeval` (`systemd-run` recipe from `docs/runbooks/cutover.md`, pre-check narrowed to 43185/43186,
`--port 43186 --bind loopback`, `OPENCLAW_SKIP_CHANNELS=1 OPENCLAW_SKIP_CRON=1 OPENCLAW_SKIP_CANVAS_HOST=1`,
no `CLAUDE_CONFIG_DIR`). `scripts/dev/memory-eval.sh --via gateway` sent one warm-up search, then per question
rep 0 + reps 1-3 of `openclaw --profile jorah-dev gateway call memory.search --expect-url ws://127.0.0.1:43186`
(the plain RPC, agent `memeval`, top 5), each followed by `gateway call health` to the same URL. The paired
difference removes the CLI client start (~0.8 s, which is the bulk of every raw number below).

| | A: keywords | B: local embeddings |
|---|---|---|
| Valid (no failed call, no warning, no fts fallback in B) | yes, 80/80 searches and 80/80 health calls exit 0 | yes, same |
| Found in top 5 / at rank 1 | 9 / 5 | **16** / 9 |
| Per question | identical to CLI run A | identical to CLI run B |
| **Paired search − health, reps 1-3 (n = 60)** | p50 7 ms, p95 15 ms, max 31 ms | **p50 38 ms, p95 53 ms**, max 769 ms |
| Paired, first time each query is asked (rep 0, n = 20) | p50 7 ms, p95 21 ms | p50 43 ms, p95 54 ms, max 57 ms |
| Raw end to end per `gateway call` (n = 60) | p50 803 ms, p95 820 ms | p50 838 ms, p95 848 ms, max 1.57 s |
| `gateway call health` alone (n = 60) | p50 796 ms, p95 814 ms | p50 800 ms, p95 815 ms |
| Cold first search after Gateway start (warm-up) | 0.87 s | 2.08 s (router start `readyMs=265` + model load) |

**Gate: pass** (53 ms against 1500 ms). Local adds about 31 ms per search at p50 over keywords. The single
769 ms pair in B is one search; its raw time (1.57 s) sits next to a 1.53 s health call elsewhere in the run, so
it looks like client-side jitter rather than a slow search. The RPC builds a fresh memory manager per call;
an agent turn's `memory_search` reuses a cached one, so these figures are, if anything, pessimistic.

**Stayed warm.** Every one of the 80 B searches was served by the same two processes, router pid 700003 on
`127.0.0.1:43185` and model child pid 700063 on `127.0.0.1:54055`, both in `jorah-dev-memeval.service`'s
cgroup. The log shows one start (`llama-cpp local service ready: pid=700003 spawnMs=10 readyMs=265`) and one
exit, when the unit stopped. In A no llama.cpp process ran.

**Memory (RSS, MiB).** llama.cpp tree in B: 425.6 warm (peak = last). The dev Gateway itself: A 1456-1984,
B 1426-2005 (the peak is startup; it settled around 1430-1480 in both), so local embeddings added no visible
Gateway RSS. `gateway call` client peak 129 (A) / 137 (B). MemAvailable before: 6.86 GiB (A) / 6.67 GiB (B),
with the live Gateway also running. Added by embeddings: about 426 MiB (0.42 GiB), under the 1 GB gate.

**Ports and firewall.** Dev Gateway: only `127.0.0.1:43186` and `[::1]:43186`. llama.cpp: `43185` and one
child port, `54055` (inside `@ephemeral` 52810-56905). `oifname "loopback0" counter … reject`: 3 packets before
A, after A, before B and after B, so nothing was refused. The live Gateway (43181) was never contacted: every
call carried `--profile jorah-dev` and `--expect-url ws://127.0.0.1:43186` (the scheme read from
`gateway status --json`).

**Model calls and messages.** Both Gateway logs (378 / 377 lines) show channel start skipped, no cron run, no
agent run, no delivery and no error. The only `anthropic` lines are the startup lines naming the configured
default model and the plugin list. The plain RPC wrote nothing to the corpus (hash `9a3c6e157f1b22fc`
before and after both phases).

**Restored.** Unit stopped (inactive), no llama.cpp or jorah-dev process, 43185/43186 free. `openclaw.json`
copied back from `.pre-embeddings`: sha256 prefix `3447e2157048fbff`; provider `none`, `models.providers` `{}`,
no `memeval` agent, `llama-cpp` not in `plugins.allow`; `agents/memeval` removed. Raw run dirs stay in
`~/scratch-dev/memeval/gwA`, `gwB` (fiction only).

After the run, review added two guards to `memory-eval.sh` that the measured runs did not have: it now
refuses a `--unit` whose main pid is not the one listening on the dev port, and a Gateway pid that disappears
is recorded as `unknown`, not 0 kB. Neither applied here: the dev unit's pid held 43186 in both phases
(`ports.txt`) and its RSS was read every sample.

Seen in passing, not changed: the dev config has `browser.ssrfPolicy.dangerouslyAllowPrivateNetwork=true`
(Gateway startup security warning), and Node prints a `MaxListenersExceededWarning` at startup.

## Gate to propose live

| Gate | Result |
|---|---|
| B ≥ A + 3/20 | **pass** (+7: 16 vs 9) |
| p95 search < 1.5 s | **pass through a warm jorah-dev Gateway: paired p95 53 ms** (n = 60; section "Warm Gateway"). Fails only for one-shot CLI calls (+2.81 s p95, model start per call) |
| Added RSS < 1 GB | **pass** (peak 591 MB) |
| Every port allowed | **pass** (43185 + ephemeral; reject counter unchanged) |

So: all four gates pass on dev for the Gateway path. Live (and run C on real memory) each need their own yes.

## Restored

- `openclaw.json` copied back from `openclaw.json.pre-embeddings`; sha256 prefix `3447e2157048fbff` again.
  `memory.search.provider` = `none`, `models.providers` = `{}`, no `memeval` agent, `llama-cpp` not in
  `plugins.allow`, plugin listed **disabled** (installed version stays 2026.11.6; 2026.10.9 is in
  `~/backups/removed/llama-cpp`).
- `~/.openclaw-jorah-dev/agents/memeval` removed. No llama.cpp process left running.
- Left on the PC (dev only, fiction): `~/scratch-dev/memeval/` (corpus copy, raw results) and
  `~/.openclaw-jorah-dev/tools/llama.cpp/models-embed.ini`. Run B's searches may have added short-term-recall
  rows for agent `memeval` in dev's memory-core plugin state.

## Files

- `runA.score.json`, `runB.score.json`: scorer output (ids, kinds, ranks, timings; no text).
- `gateway-A.score.json`, `gateway-B.score.json`: scorer output for the warm Gateway runs, with the paired
  timings and the gate.
- `gateway-A.run.json`, `gateway-B.run.json`: RSS peaks, ports, llama.cpp pid:port:unit and run metadata.
