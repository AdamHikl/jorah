# Memory recall eval (fiction only)

Measures whether Jorah's memory search finds the right line: keyword search
(`memory.search.provider: "none"`) against local embeddings (`"local"`, the
llama.cpp plugin with embeddinggemma-300m).

- `corpus/`: a made-up person ("Viktor") in the shape of Jorah's memory:
  `MEMORY.md` with the five headings, dated `memory/*.md` notes, one
  `memory/inbox/` file with observed/inferred lines, Czech and English mixed.
  **Everything in it is fiction.** Never add real memory here.
- `recall.jsonl`: 20 questions. Each names the file and a unique `anchor`
  phrase on the expected line. Kinds: `fact` (8, shares keywords with the
  line), `paraphrase` (6, no shared content words), `hard` (6: four
  Czech↔English, q15-17 and q20; two two-part or inferred, q18-19).
- `score.py`: scores raw `memory search --json` output: a hit is a result in
  the top 5 whose path is the expected file and whose line range covers the
  anchor's line (or whose snippet contains the anchor). A run with any
  `stale`/`warning` field, or a failed search, is marked `invalid`, never 0.
- `scripts/dev/memory-eval.sh` runs it on the `jorah-dev` profile only.
  `--via gateway` times `gateway call memory.search` against a jorah-dev
  Gateway already running as a systemd unit (index built and `status.json`
  saved while it was stopped), pairs every search with a `gateway call health`
  and records which llama.cpp processes served it. `score.py` then reports the
  paired difference (search − health) and the latency gate: paired p95 under
  1.5 s over reps 1-3 of a local run, unknown (null) if any pair is missing.
