#!/usr/bin/env bash
# Restarts the live Gateway to free the MCP stdio servers that claude-cli heartbeats leave behind.
# OpenClaw 2026.10.9 bug: each isolated heartbeat of main and deep leaves its agentmemory shim and the
# shim's anchor running (about 146 MB a pair, two pairs an hour). Neither mcp.sessionIdleTtlMs nor
# `mcp reload` retires them; a Gateway stop does. Runbook: docs/runbooks/jorah-on-pc.md, "Memory leak
# and voice warm-up, 2026-11-17". Adam chose a restart every 6 hours on 2026-11-17.
#
# Run by jorah-gateway-recycle.timer as root. It never restarts while Jorah is busy: an agent turn or
# cron run in flight (the Gateway's own status, shutdownBudget.activeWork) or a voice call (an open
# WebSocket on the voice port). An unreadable status counts as busy. It checks every 10 minutes for up
# to an hour, then skips this window. OpenClaw also drains on a requested restart and resumes
# interrupted turns, so this is the second line of care, not the only one.
#
# Since December 2026 the timer runs it with --if-needed (jorah-gateway-recycle-auto.service): with
# agentmemory retired the leak is mostly gone, and a restart every 6 hours was about half of all
# Gateway starts (48 of 87 stops, 2026-11-20 to 12-02). It restarts only when leftover MCP child
# groups or the Gateway's memory pass a threshold, or when either can't be read.
# jorah-gateway-recycle.service (by hand) still always restarts.
#
#   (no option)    Check, restart when idle, wait until the Gateway is ready again, report.
#   --if-needed    The same, but first skip when below both thresholds.
#   --dry-run      Check once and say what it would do. Restarts nothing.
set -uo pipefail
[ "$(id -u)" = 0 ] || { echo "Run this as root."; exit 3; }
MODE="${1:-run}"
case "$MODE" in run|--if-needed|--dry-run) ;; *) sed -n 2,22p "$0"; exit 2 ;; esac

UNIT=openclaw-gateway.service
VOICE_PORT=43210
TRIES="${JORAH_RECYCLE_TRIES:-7}"
WAIT="${JORAH_RECYCLE_WAIT:-600}"
OC=(runuser -u jorah -- /usr/local/bin/openclaw --profile jorah)
MAX_GROUPS="${JORAH_RECYCLE_MAX_GROUPS:-6}"
MAX_MB="${JORAH_RECYCLE_MAX_MB:-4500}"

leftovers() {
  echo "$(pgrep -fc service-child-group-anchor || true) MCP child groups, $(awk '/MemAvailable/ {printf "%d", $2/1024}' /proc/meminfo) MB available"
}

# Prints why a restart is needed and returns 0, or prints the numbers and returns 1. A value that
# can't be read counts as needed: skipping on a guess would let a real leak run on.
needed() {
  local groups cg bytes mb
  groups=$(pgrep -fc service-child-group-anchor; true)
  cg=$(systemctl show -p ControlGroup --value "$UNIT" 2>/dev/null)
  bytes=$(cat "/sys/fs/cgroup${cg:-/system.slice/$UNIT}/memory.current" 2>/dev/null)
  [[ "$groups" =~ ^[0-9]+$ ]] || { echo "MCP child groups unreadable"; return 0; }
  [[ "$bytes" =~ ^[0-9]+$ ]] || { echo "Gateway memory unreadable"; return 0; }
  mb=$((bytes / 1048576))
  if [ "$groups" -gt "$MAX_GROUPS" ]; then echo "groups=$groups over $MAX_GROUPS"; return 0; fi
  if [ "$mb" -gt "$MAX_MB" ]; then echo "mem=$mb MB over $MAX_MB MB"; return 0; fi
  echo "groups=$groups, mem=$mb MB"
  return 1
}

# Prints why Jorah is busy and returns 0, or returns 1 when idle.
busy() {
  local work
  work=$(cd /tmp && "${OC[@]}" status --json 2>/dev/null | /usr/bin/python3 -I -c '
import json, sys
try:
    work = json.load(sys.stdin)["shutdownBudget"]["activeWork"]
    busy = " ".join(f"{k}={v}" for k, v in work.items() if v)
    print(busy or "idle")
except Exception:
    print("unknown")
')
  # Anything but a clear "idle" (unreadable status, an error, nothing at all) counts as busy.
  if [ "$work" != idle ]; then echo "Gateway work: ${work:-no answer}"; return 0; fi
  if ss -Htn state established "( sport = :$VOICE_PORT )" 2>/dev/null | grep -q .; then
    echo "a voice call is open"; return 0
  fi
  return 1
}

ready() {
  local port i
  port=$(cd /tmp && "${OC[@]}" config get gateway.port 2>/dev/null | tail -1)
  [[ "$port" =~ ^[0-9]+$ ]] || port=43181
  for i in $(seq 1 60); do
    if curl -fsS -m 3 "http://127.0.0.1:$port/readyz" 2>/dev/null | grep -q '"ready":true'; then
      echo "ready after $((i * 5)) s"; return 0
    fi
    sleep 5
  done
  return 1
}

echo "before: $(leftovers)"
if [ "$MODE" = --dry-run ]; then
  if why=$(needed); then echo "--if-needed would go on: $why"; else echo "--if-needed would skip ($why)"; fi
fi
if [ "$MODE" = --if-needed ]; then
  if why=$(needed); then echo "needed: $why"
  else echo "below threshold ($why): skipping"; exit 0; fi
fi
for try in $(seq 1 "$TRIES"); do
  if why=$(busy); then
    echo "try $try of $TRIES: busy ($why)"
    if [ "$MODE" = --dry-run ]; then echo "would wait $WAIT s and check again"; exit 0; fi
    [ "$try" -lt "$TRIES" ] && sleep "$WAIT"
    continue
  fi
  if [ "$MODE" = --dry-run ]; then echo "idle: would restart $UNIT"; exit 0; fi
  echo "try $try: idle, restarting $UNIT"
  systemctl restart "$UNIT" || { echo "restart failed"; exit 1; }
  if ! ready; then echo "Gateway not ready 5 minutes after the restart"; exit 1; fi
  sleep 30
  echo "after: $(leftovers)"
  exit 0
done
echo "busy for the whole window: skipped, next window in 6 hours"
exit 0
