#!/usr/bin/env bash
# Memory recall eval on the jorah-dev profile ONLY (evals/memory/README.md).
# Runs inside WSL as jorah on the PC. Sets memory.search.provider on jorah-dev to
# --mode, rebuilds the memeval agent's index, then runs every question once as a
# warm-up and 3 more times, timing each CLI call. Samples RSS of the llama.cpp
# processes and of the jorah-dev CLI every 250 ms and records every port a
# llama.cpp process listens on. Writes raw output to --out for evals/memory/score.py.
#
# It refuses any profile but jorah-dev, and refuses if the memeval agent's
# workspace isn't --workspace. It never reads openclaw.json directly, and it does
# not copy the corpus, back up or restore the config: those steps are by hand
# (config/pc/dev/embeddings-eval.patch.json5). It leaves the provider set to --mode.
#
# Usage: memory-eval.sh --profile jorah-dev --mode none|local \
#          --workspace DIR --questions recall.jsonl --out DIR
set -euo pipefail

profile="" mode="" workspace="" questions="" out=""
while [ $# -gt 0 ]; do
  case "$1" in
    --profile) profile="$2"; shift 2 ;;
    --mode) mode="$2"; shift 2 ;;
    --workspace) workspace="$2"; shift 2 ;;
    --questions) questions="$2"; shift 2 ;;
    --out) out="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [ "$profile" != "jorah-dev" ]; then
  echo "REFUSE: this eval runs only on the jorah-dev profile (got '${profile}')" >&2
  exit 2
fi
case "$mode" in none|local) ;; *) echo "--mode must be none or local" >&2; exit 2 ;; esac
for f in "$workspace/MEMORY.md" "$questions"; do
  [ -f "$f" ] || { echo "missing: $f" >&2; exit 2; }
done
[ -n "$out" ] || { echo "--out is required" >&2; exit 2; }

oc() { openclaw --profile jorah-dev "$@"; }
now_ms() { date +%s%3N; }

agent_ws="$(oc config get agents.entries.memeval.workspace 2>/dev/null | tr -d '"[:space:]' || true)"
if [ "$agent_ws" != "$workspace" ]; then
  echo "REFUSE: agents.entries.memeval.workspace is '${agent_ws}', not '${workspace}'" >&2
  exit 2
fi

mkdir -p "$out"
: > "$out/results.jsonl"
: > "$out/ports.txt"

rss_kb() { # sum VmRSS (kB) of jorah's processes whose command line matches $1
  local total=0 pid kb
  for pid in $(pgrep -u "$(id -u)" -f "$1" || true); do
    [ "$pid" = "$$" ] && continue
    kb="$(awk '/^VmRSS:/ {print $2}' "/proc/$pid/status" 2>/dev/null || true)"
    total=$((total + ${kb:-0}))
  done
  echo "$total"
}

sampler() {
  while :; do
    printf '%s\t%s\t%s\n' "$(now_ms)" "$(rss_kb 'llama\.cpp/b10809')" "$(rss_kb 'openclaw.*--profile jorah-dev')"
    ss -ltnpH 2>/dev/null | awk '/llama-server/ {print $4}' >> "$out/ports.txt" || true
    sleep 0.25
  done
}

echo "baseline_llama_rss_kb=$(rss_kb 'llama\.cpp/b10809')" > "$out/meta.env"
echo "ephemeral_range=$(tr '\t' '-' < /proc/sys/net/ipv4/ip_local_port_range)" >> "$out/meta.env"
echo "mem_available_kb_before=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)" >> "$out/meta.env"

if ! oc config set memory.search.provider "$mode" > "$out/config-set.log" 2>&1; then
  echo "config set memory.search.provider $mode failed; see $out/config-set.log" >&2
  exit 1
fi

sampler > "$out/samples.tsv" &
sampler_pid=$!
trap 'kill "$sampler_pid" 2>/dev/null || true' EXIT

t0="$(now_ms)"
oc memory index --force --agent memeval > "$out/index.log" 2>&1
echo "index_ms=$(( $(now_ms) - t0 ))" >> "$out/meta.env"

oc memory status --deep --json --agent memeval > "$out/status.json" 2> "$out/status.err" || true

for i in 1 2 3; do
  t0="$(now_ms)"; oc --version >/dev/null 2>&1
  echo "cli_version_ms_$i=$(( $(now_ms) - t0 ))" >> "$out/meta.env"
done

python3 -I -c 'import json,sys
for l in open(sys.argv[1], encoding="utf-8"):
    if l.strip():
        q = json.loads(l); print(q["id"], q["q"], sep="\t")' "$questions" > "$out/q.tsv"

tmp="$out/.search.out"
while IFS=$'\t' read -r qid query; do
  for rep in 0 1 2 3; do
    t0="$(now_ms)"
    set +e
    oc memory search --json --agent memeval --max-results 5 --query "$query" > "$tmp" 2>/dev/null
    rc=$?
    set -e
    ms=$(( $(now_ms) - t0 ))
    python3 -I -c 'import json,sys
print(json.dumps({"id": int(sys.argv[1]), "rep": int(sys.argv[2]), "ms": int(sys.argv[3]),
                  "exit": int(sys.argv[4]), "out": open(sys.argv[5], encoding="utf-8").read()},
                 ensure_ascii=False))' "$qid" "$rep" "$ms" "$rc" "$tmp" >> "$out/results.jsonl"
  done
done < "$out/q.tsv"
rm -f "$tmp" "$out/q.tsv"

sleep 1
kill "$sampler_pid" 2>/dev/null || true
wait "$sampler_pid" 2>/dev/null || true
trap - EXIT
sort -u -o "$out/ports.txt" "$out/ports.txt"
echo "done: $out"
