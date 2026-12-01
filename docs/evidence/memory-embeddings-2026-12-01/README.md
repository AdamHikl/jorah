# Local embeddings for memory search: A/B on jorah-dev (2026-12-01)

Approved by Adam in chat ("Yes, run the test"). **jorah-dev only; the live `jorah` profile and Gateway
were not touched.** The corpus is fiction (`evals/memory/corpus/`); no real memory was read or indexed.
Files here hold ids, ranks and numbers only.

## Tier reached

Source + dev measurement (CLI, no Gateway). Not measured: the live Gateway, real memory (run C),
a warm search end to end through the Gateway, signed-in use.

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

## Gate to propose live

| Gate | Result |
|---|---|
| B ≥ A + 3/20 | **pass** (+7: 16 vs 9) |
| p95 search < 1.5 s | **fail as measured through the CLI** (+2.81 s p95, model start per call). Warm embedding p95 16 ms suggests a running Gateway passes; **unmeasured end to end** |
| Added RSS < 1 GB | **pass** (peak 591 MB) |
| Every port allowed | **pass** (43185 + ephemeral; reject counter unchanged) |

So: recall, memory and ports pass; latency is **unknown for the Gateway path** and fails for one-shot CLI calls.
Before live, measure a warm search through a jorah-dev Gateway (separate preview).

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
