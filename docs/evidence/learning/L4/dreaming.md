# L4: why Dreaming promotes 0, and the fix

Date: 2026-12-05. OpenClaw 2026.11.6 (06afb10) on the PC (WSL `jorah`), profile `jorah`.
Tier: **source + read-only live diagnosis.** Nothing was applied, restarted or enabled.
Private content removed: no memory, DREAMS.md or transcript text is quoted here, only counts,
dates, sizes and config values.

## Verdict

Dreaming's deep phase promotes nothing because **its candidates never collect recalls**, and they
never collect recalls because **Jorah almost never gets hits from `memory_search`**:

1. A recall is counted only when `memory_search` returns an entry (docs `concepts/dreaming.md`,
   `cli/memory.md`). Light/REM staging, reading DREAMS.md, or loading MEMORY.md into context do not
   count. Whether active-memory's `escalate` recall counts is **unknown**: the docs say
   active-memory's recall helpers are excluded from search bookkeeping, so it most likely does not.
2. The deep gates are all-of: score >= 0.75, >= 3 recalls, >= 3 distinct queries, within a 14-day
   recency half-life and 30-day max age. A candidate with 0 recalls fails every night.
3. Jorah called `memory_search` 23 times in total (guard log, 2026-11-13 to 12-05: 11-14 ×6,
   11-22 ×3, 11-24 ×1, 11-25 ×13) and **not once since 11-25**; `memory_get` once.
4. The searches it does make rarely hit. Live search is keyword-only (`memory.search.provider:
   "none"`, Adam's choice of 2026-11-06). Keyword search first requires every query term to match
   and only then retries with any term, and results under `query.minScore` 0.35 are dropped. On the
   dev A/B of 2026-12-01 (fiction corpus) keywords found the right entry in the top 5 for 9/20
   queries, local embeddings for 16/20; paraphrased queries 2 vs 5, hard ones 0 vs 3.
5. Before 2026-12-01 there was also no `MEMORY.md` at all (finding #7 of `13` §9.1): nothing had
   been promoted to create it and nobody had created it by hand. That part is fixed: the memory
   release of 12-01 created it (see "Live state").

So "0 promotions" is not a bug in Dreaming. It is the expected result of rare searches over a
keyword index. Lowering the gates without fixing recall would mostly promote the few lucky hits.

## Live state (read-only, 2026-12-05)

| What | Value | How read |
|---|---|---|
| `memory.search` | `{"provider":"none"}` | `config get` |
| `plugins.entries.memory-core.config.dreaming` | `{"enabled":true}` (defaults otherwise) | `config get` |
| `memoryPolicy` | unset (`memory-policy.patch.json5` not applied) | `config get` |
| active-memory | enabled, `mode: escalate` | `config get` |
| `skills.workshop.autonomous.mode` | `auto` | `config get` |
| Dreaming cron | "Memory Dreaming Promotion", `0 3 * * *` | `cron list` |
| `workspace/MEMORY.md` | exists since 2026-12-01, 241 bytes, 13 lines, 1 `src:` tag, differs from the `/opt/jorah` template | `ls`, `wc`, `grep -c`, `cmp` |
| `workspace/DREAMS.md` | 39 KB; latest Deep Sleep: ranked 0 candidates, promoted 0 | `grep` on headings and counts only |
| `workspace/memory/` | 94 files; 2 daily notes (2026-11-10, 2026-11-27) | `ls`, `find | wc` |
| `memory/.dreams/session-corpus` | 28 day files | `ls | wc` |
| Light and REM reports | written nightly | file dates |
| Deep reports | none since 2026-11-28 | file dates |
| `workspace/LESSONS.md` | does not exist yet | `ls` |
| llama-cpp plugin, live profile | **not installed** (only in jorah-dev); not in `plugins.allow` | `plugins list`, `config get` |
| EmbeddingGemma GGUF, live profile | already present: `models/llama.cpp/…embeddinggemma-300m-qat-Q8_0.gguf`, 329 MB | `ls -la` |
| llama-server binary, live profile | absent; jorah-dev has b10809 and `models-embed.ini` | `ls` |
| `plugins.allow` | 18 entries (copied into `memory-embeddings-local.patch.json5`) | `config get` |

### Not run, and why

- `openclaw memory status`, `memory promote`, `memory promote-explain`, `memory rem-harness`: the
  CLI says these need the Gateway stopped, and its docs say diagnostics and previews "can
  initialize writable stores". Both break the read-only rule. They are Adam steps
  (`adam-steps.md`).
- `openclaw memory search`: **it records recalls** (a CLI search counts like the tool), so running
  it would change the very numbers under diagnosis.
- Light-phase report text: contains private snippets; only file names and dates were read.

### Disclosure

One write outside the read-only rule: `config schema` output went to `/tmp/l4-schema.json` on the PC
to grep for the deep-phase keys, and the file was deleted in the same command. Nothing else was
written.

## Fix options, ranked

| # | Option | Patch | Fixes the cause? | Cost / risk |
|---|---|---|---|---|
| 1 | **Local embeddings** (EmbeddingGemma 300m via llama.cpp, hybrid search) | `config/pc/memory-embeddings-local.patch.json5` | Yes: searches hit far more often (9→16/20 on dev), so candidates collect recalls | Plugin install at 2026.11.6 into the live profile, copy the llama-server binary from jorah-dev. **No model download** (the GGUF is already there). About 426 MiB RAM while warm, p95 +53 ms per search (dev, warm Gateway). No firewall change (dev eval). Needs Adam's yes **and run C on real memory first** |
| 2 | Looser deep gates (minScore 0.65, 2 recalls, 2 queries) | `config/pc/dreaming-thresholds.patch.json5` | Partly: lets through what already got a hit; does not create hits | No install. Promotes more of what Dreaming cannot filter (spoken and outside text). Only with option 1, or as a short trial with a snapshot first |
| 3 | Hosted embeddings (OpenAI, Gemini, Voyage, …) | none written | Yes | New account and key, cost, and **memory text leaves the PC**. Not recommended for a privacy-first assistant |
| 4 | Make Jorah search memory more | recommendation only (`workspace/AGENTS.md` is not L4's file) | Needed with any option: no search, no recall | A rules line such as "before answering about Adam's past, preferences or projects, call memory_search with a short phrase". For the owner of `workspace/AGENTS.md` |

**Recommendation:** decide `dreaming-safe` first (it decides whether promotion may run at all), then
option 1 + option 4. Option 2 only if, after two weeks of option 1, `promote-explain` shows
candidates stuck just below the gates.

## dreaming-safe, made concrete

What OpenClaw 2026.11.6 can and cannot keep out of Dreaming:

| Source | Kept out? | By what |
|---|---|---|
| Cron, heartbeat, subagent, unknown sessions | yes | transcript ingestion takes interactive sessions only |
| Candidates with `untrusted` / `system` provenance | yes | structural gate before ranking |
| Whole sessions from email/gmail/webhook hooks | yes, **once** `memory-policy.patch.json5` is applied | `memoryPolicy.excludeSessions.hookExternalContentSources` |
| Spoken turns (jorah-voice) | **no** | they share `agent:main:main` with typed chat; no per-turn key |
| Outside text read by Jorah's tools (sites, files, mail read in chat) | **no** | no taint key; Jorah's readers are not marked untrusted |
| Secrets in transcripts | **no** | transcript text is not secret-masked |

The deep-phase thresholds are configurable (the live schema accepts them, contrary to
`reference/memory-config.md`), but they rank by recall and score, not by source, so they are not a
safety control.

So there are only two safe states, written into the header of `config/pc/dreaming-safe.patch.json5`:

- **(a) Dreaming off** (`dreaming.enabled: false`): nothing is promoted; MEMORY.md is written only
  by hand or by the learning promoter (L3) through its own gate. **Recommended until voice has its
  own session key**, then apply `memory-policy.patch.json5` with `excludeSessions.channels` for
  voice and turn Dreaming back on.
- **(b) Dreaming on, watched:** a `learning_snapshot.py take` before the 03:00 sweep, the SQLite
  preimage of MEMORY.md, and `learning_snapshot.py restore` if a night promotes something it
  should not. Accepts that spoken and outside text can be promoted.

The plan's L4 goal "can't promote outside text" is reachable on this OpenClaw only with (a). The
two goals pull apart: with (a), Dreaming still promotes 0, by choice; option 1 is still worth taking
because it makes Jorah's own `memory_search` find things, and promotion then works the day Dreaming
is turned back on. With (b), option 1 starts real promotions within days. Adam picks.
