#!/usr/bin/env bash
# Memory recall eval on the jorah-dev profile ONLY (evals/memory/README.md).
# Runs inside WSL as jorah on the PC. Times every question once as a warm-up
# (rep 0) and 3 more times (reps 1-3). Samples RSS every 250 ms and records every
# port a llama.cpp process listens on. Writes raw output to --out for
# evals/memory/score.py.
#
# --via cli (default): sets memory.search.provider to --mode, rebuilds the
#   memeval agent's index, saves `memory status --deep`, then times
#   `openclaw memory search` (in-process; the Gateway must be stopped).
# --via gateway: a jorah-dev Gateway must already run as systemd unit --unit on
#   --expect-url, with the provider already set to --mode and the index built and
#   status.json saved into --out while it was stopped (status/index need the
#   Gateway stopped). Sends one untimed-for-scoring warm-up search, then times
#   `openclaw gateway call memory.search` (no model turn, no recall recording),
#   each followed by `gateway call health` as the paired client baseline, and
#   records which llama.cpp processes served the call.
#
# It refuses any profile but jorah-dev, refuses if the memeval agent's workspace
# isn't --workspace, and in gateway mode refuses an --expect-url that isn't
# jorah-dev's own loopback port. It never reads openclaw.json directly and never
# handles the Gateway token (gateway call reads it from the profile itself). It
# does not copy the corpus, back up or restore the config: those steps are by
# hand (config/pc/dev/embeddings-eval.patch.json5).
#
# Usage: memory-eval.sh --profile jorah-dev --mode none|local \
#          --workspace DIR --questions recall.jsonl --out DIR \
#          [--via cli|gateway --expect-url ws://127.0.0.1:PORT --unit NAME]
set -euo pipefail

profile="" mode="" workspace="" questions="" out="" via="cli" expect_url="" unit=""
while [ $# -gt 0 ]; do
  case "$1" in
    --profile) profile="$2"; shift 2 ;;
    --mode) mode="$2"; shift 2 ;;
    --workspace) workspace="$2"; shift 2 ;;
    --questions) questions="$2"; shift 2 ;;
    --out) out="$2"; shift 2 ;;
    --via) via="$2"; shift 2 ;;
    --expect-url) expect_url="$2"; shift 2 ;;
    --unit) unit="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [ "$profile" != "jorah-dev" ]; then
  echo "REFUSE: this eval runs only on the jorah-dev profile (got '${profile}')" >&2
  exit 2
fi
case "$mode" in none|local) ;; *) echo "--mode must be none or local" >&2; exit 2 ;; esac
case "$via" in cli|gateway) ;; *) echo "--via must be cli or gateway" >&2; exit 2 ;; esac
for f in "$workspace/MEMORY.md" "$questions"; do
  [ -f "$f" ] || { echo "missing: $f" >&2; exit 2; }
done
[ -n "$out" ] || { echo "--out is required" >&2; exit 2; }

oc() { openclaw --profile jorah-dev "$@"; }
now_ms() { date +%s%3N; }
cfg() { oc config get "$1" 2>/dev/null | tr -d '"[:space:]' || true; }

agent_ws="$(cfg agents.entries.memeval.workspace)"
if [ "$agent_ws" != "$workspace" ]; then
  echo "REFUSE: agents.entries.memeval.workspace is '${agent_ws}', not '${workspace}'" >&2
  exit 2
fi

gw_pid=""
if [ "$via" = gateway ]; then
  dev_port="$(cfg gateway.port)"
  if [ -z "$dev_port" ] || [ "$expect_url" != "ws://127.0.0.1:${dev_port}" ]; then
    echo "REFUSE: --expect-url must be jorah-dev's own ws://127.0.0.1:${dev_port:-?} (got '${expect_url}')" >&2
    exit 2
  fi
  [ -n "$unit" ] || { echo "--unit is required with --via gateway" >&2; exit 2; }
  provider="$(cfg memory.search.provider)"
  if [ "$provider" != "$mode" ]; then
    echo "REFUSE: memory.search.provider is '${provider}', not '${mode}' (set it with the Gateway stopped)" >&2
    exit 2
  fi
  [ -s "$out/status.json" ] || { echo "missing $out/status.json (save it with the Gateway stopped)" >&2; exit 2; }
  gw_pid="$(systemctl show -p MainPID --value "$unit" 2>/dev/null || true)"
  if [ -z "$gw_pid" ] || [ "$gw_pid" = 0 ]; then
    echo "REFUSE: unit $unit has no running main process" >&2
    exit 2
  fi
  # The unit's main process must be the one listening on the dev port, so RSS and
  # port samples describe the dev Gateway and not some other unit.
  if ! ss -ltnpH 2>/dev/null | awk -v p="pid=$gw_pid," -v port=":$dev_port" \
      'index($0, p) && substr($4, length($4) - length(port) + 1) == port { found = 1 } END { exit !found }'; then
    echo "REFUSE: unit $unit (pid $gw_pid) is not listening on port $dev_port" >&2
    exit 2
  fi
  if ! oc gateway call health --expect-url "$expect_url" --json > /dev/null 2>&1; then
    echo "gateway call health on $expect_url failed" >&2
    exit 1
  fi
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

# VmRSS (kB) of one pid, or "unknown" if it is gone: never a made-up 0.
pid_rss_kb() { awk '/^VmRSS:/ {print $2}' "/proc/$1/status" 2>/dev/null || echo unknown; }

# "pid:port:cgroup-unit" for every listening llama-server, sorted; shows whether
# the same warm processes served each call and that the dev unit owns them.
llama_procs() {
  ss -ltnpH 2>/dev/null | awk '/llama-server/ {
      split($4, a, ":"); port = a[length(a)];
      if (match($0, /pid=[0-9]+/)) print substr($0, RSTART + 4, RLENGTH - 4), port }' |
    while read -r pid port; do
      printf '%s:%s:%s\n' "$pid" "$port" "$(grep -o '[^/]*\.service' "/proc/$pid/cgroup" 2>/dev/null | tail -1 || true)"
    done | sort -u | paste -sd, -
}

sampler() {
  while :; do
    printf '%s\t%s\t%s\t%s\n' "$(now_ms)" "$(rss_kb 'llama\.cpp/b10809')" \
      "$(rss_kb 'openclaw.*--profile jorah-dev (memory|gateway call|--version)')" \
      "$( [ -n "$gw_pid" ] && pid_rss_kb "$gw_pid" || echo 0)"
    ss -ltnpH 2>/dev/null | awk '/llama-server/ {print $4}' >> "$out/ports.txt" || true
    if [ -n "$gw_pid" ]; then
      ss -ltnpH 2>/dev/null | awk -v p="pid=$gw_pid," 'index($0, p) {print "gateway " $4}' >> "$out/ports.txt" || true
    fi
    sleep 0.25
  done
}

{
  echo "via=$via"
  echo "baseline_llama_rss_kb=$(rss_kb 'llama\.cpp/b10809')"
  echo "ephemeral_range=$(tr '\t' '-' < /proc/sys/net/ipv4/ip_local_port_range)"
  echo "mem_available_kb_before=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)"
  if [ -n "$gw_pid" ]; then
    echo "gateway_pid=$gw_pid"
    echo "gateway_rss_kb_before=$(pid_rss_kb "$gw_pid")"
  fi
} > "$out/meta.env"

if [ "$via" = cli ]; then
  if ! oc config set memory.search.provider "$mode" > "$out/config-set.log" 2>&1; then
    echo "config set memory.search.provider $mode failed; see $out/config-set.log" >&2
    exit 1
  fi
fi

sampler > "$out/samples.tsv" &
sampler_pid=$!
trap 'kill "$sampler_pid" 2>/dev/null || true' EXIT

params() { # JSON params for memory.search, built by python so any query is escaped
  python3 -I -c 'import json,sys; print(json.dumps({"query": sys.argv[1], "agentId": "memeval", "maxResults": 5}, ensure_ascii=False))' "$1"
}

search() { # $1 query; prints raw JSON on stdout
  if [ "$via" = gateway ]; then
    oc gateway call memory.search --expect-url "$expect_url" --timeout 60000 --json --params "$(params "$1")"
  else
    oc memory search --json --agent memeval --max-results 5 --query "$1"
  fi
}

if [ "$via" = cli ]; then
  t0="$(now_ms)"
  oc memory index --force --agent memeval > "$out/index.log" 2>&1
  echo "index_ms=$(( $(now_ms) - t0 ))" >> "$out/meta.env"
  oc memory status --deep --json --agent memeval > "$out/status.json" 2> "$out/status.err" || true
else
  # One warm-up search with a query that is none of the questions: absorbs the
  # router spawn and model load. Its time is the cold first search.
  t0="$(now_ms)"
  set +e
  search "warm-up query unrelated to any question" > "$out/warmup.json" 2> "$out/warmup.err"
  rc=$?
  set -e
  {
    echo "cold_first_search_ms=$(( $(now_ms) - t0 ))"
    echo "cold_first_search_exit=$rc"
    echo "llama_after_warmup=$(llama_procs)"
  } >> "$out/meta.env"
fi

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
    base_ms=-1 base_rc=-1 llama=""
    t0="$(now_ms)"
    set +e
    search "$query" > "$tmp" 2>/dev/null
    rc=$?
    set -e
    ms=$(( $(now_ms) - t0 ))
    if [ "$via" = gateway ]; then
      llama="$(llama_procs)"
      t0="$(now_ms)"
      set +e
      oc gateway call health --expect-url "$expect_url" --json > /dev/null 2>&1
      base_rc=$?
      set -e
      base_ms=$(( $(now_ms) - t0 ))
    fi
    python3 -I -c 'import json,sys
rec = {"id": int(sys.argv[1]), "rep": int(sys.argv[2]), "ms": int(sys.argv[3]),
       "exit": int(sys.argv[4]), "out": open(sys.argv[5], encoding="utf-8").read()}
if int(sys.argv[7]) >= 0:
    rec.update({"base_ms": int(sys.argv[6]), "base_exit": int(sys.argv[7]), "llama": sys.argv[8]})
print(json.dumps(rec, ensure_ascii=False))' "$qid" "$rep" "$ms" "$rc" "$tmp" "$base_ms" "$base_rc" "$llama" >> "$out/results.jsonl"
  done
done < "$out/q.tsv"
rm -f "$tmp" "$out/q.tsv"

if [ -n "$gw_pid" ]; then
  {
    echo "gateway_rss_kb_after=$(pid_rss_kb "$gw_pid")"
    echo "gateway_pid_after=$(systemctl show -p MainPID --value "$unit" 2>/dev/null || echo unknown)"
  } >> "$out/meta.env"
fi
echo "llama_at_end=$(llama_procs)" >> "$out/meta.env"
sleep 1
kill "$sampler_pid" 2>/dev/null || true
wait "$sampler_pid" 2>/dev/null || true
trap - EXIT
sort -u -o "$out/ports.txt" "$out/ports.txt"
echo "done: $out"
