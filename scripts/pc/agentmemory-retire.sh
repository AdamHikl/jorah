#!/usr/bin/env bash
# Retires agentmemory on the PC (roadmap P5b.5, after config/pc/agentmemory-off.patch.json5 is live).
# Runs in the jorah distro, as root. Adam runs it; a build session only previews.
#
#   agentmemory-retire.sh            Preview: say what --apply would do. Changes nothing.
#   agentmemory-retire.sh --apply    Stop and disable jorah-agentmemory.service, end any leftover
#                                    agentmemory MCP shims (standalone.mjs), and archive its settings
#                                    (~/.agentmemory) and data (~/.local/share/agentmemory) to
#                                    ~/backups/<time>-agentmemory-retired.tar.gz, mode 600, owner jorah,
#                                    compared file by file with the folders. Deletes nothing: the
#                                    folders stay until Adam says to remove them, and the archive is
#                                    kept 30 days (deleting it is its own yes).
#
# The tar holds agentmemory's secret and its memories, so it never leaves the PC.
# The jorah-dev instance (HOME=/home/jorah/scratch-dev/am-home, port 43192) is reported, never touched,
# and is not in the archive.
# Undo while /home/jorah/apps/agentmemory and ~/.agentmemory/bin are still there: systemctl enable
# --now jorah-agentmemory.service, then agentmemory.patch.json5 and the allow list with
# "agentmemory__*" (config/pc/agentmemory-off.patch.json5 says how). Once those folders are deleted,
# undo means restoring this archive and reinstalling the pinned agentmemory 0.9.31.
set -euo pipefail

MODE="${1:-preview}"
case "$MODE" in
  preview | --apply) ;;
  *) sed -n 2,20p "$0"; exit 2 ;;
esac

UNIT=jorah-agentmemory.service
OWNER=jorah
HOME_DIR=/home/jorah
SETTINGS="$HOME_DIR/.agentmemory"
DATA="$HOME_DIR/.local/share/agentmemory"
DEV_HOME="$HOME_DIR/scratch-dev/am-home"
BACKUPS="$HOME_DIR/backups"
SHIM=agentmemory/dist/standalone.mjs
PORTS="47300-47304"
DEV_PORT=43192
ARCHIVE="$BACKUPS/$(date +%Y-%m-%dT%H-%M-%S)-agentmemory-retired.tar.gz"
PARTIAL="$ARCHIVE.partial"

say() { printf '%s\n' "$*"; }
die() { printf 'FAILED: %s\n' "$*" >&2; exit 1; }

unit_state() {
  local active enabled
  active="$(systemctl is-active "$UNIT" 2>/dev/null || true)"
  enabled="$(systemctl is-enabled "$UNIT" 2>/dev/null || true)"
  say "${active:-unknown}, ${enabled:-unknown}"
}

shims() { pgrep -f "$SHIM" || true; }

# Size of a path, "missing" if it isn't there, "unknown" if it can't be read (never a made-up size).
size_of() {
  local out
  if [ ! -e "$1" ]; then say "missing"; return; fi
  if out="$(du -sh "$1" 2>/dev/null)"; then say "${out%%[[:space:]]*}"; else say "unknown (no permission)"; fi
}

kb_of() { du -sk "$1" 2>/dev/null | cut -f1; }

# Listeners on agentmemory's ports, one "address" per line.
listeners() { ss -ltnH 2>/dev/null | awk '{print $4}' | grep -E ':(4730[0-4])$' || true; }
dev_up() { ss -ltnH 2>/dev/null | awk '{print $4}' | grep -qE ":${DEV_PORT}\$"; }

# The Gateway must no longer have agentmemory as an MCP server, or retiring it breaks Jorah's tools
# mid-session. Read as jorah from the non-secret path; unreadable counts as "still configured".
mcp_state() {
  local out
  if [ "$(id -u)" = 0 ]; then
    out="$(runuser -u "$OWNER" -- bash -lc 'openclaw --profile jorah config get mcp.servers' 2>/dev/null)" || { say "unknown"; return; }
  elif [ "$(id -un)" = "$OWNER" ]; then
    out="$(openclaw --profile jorah config get mcp.servers 2>/dev/null)" || { say "unknown"; return; }
  else
    say "unknown"; return
  fi
  if printf '%s' "$out" | grep -q agentmemory; then say "configured"; else say "off"; fi
}

say "Unit $UNIT: $(unit_state)"
say "agentmemory MCP server in the Gateway config: $(mcp_state)"
say "Leftover shims: $(shims | wc -l | tr -d ' ')"
say "Listening on $PORTS: $(listeners | wc -l | tr -d ' ')"
say "Settings $SETTINGS: $(size_of "$SETTINGS")"
say "Data $DATA: $(size_of "$DATA")"
say "Free in $BACKUPS: $(df -h --output=avail "$BACKUPS" 2>/dev/null | tail -1 | tr -d ' ' || echo unknown)"
if dev_up; then dev="running (port $DEV_PORT)"; else dev="down"; fi
say "jorah-dev instance ($DEV_HOME, $(size_of "$DEV_HOME")): $dev. Not touched, not archived."
say "Archive would be like: $ARCHIVE"

if [ "$MODE" = preview ]; then
  [ "$(id -u)" = 0 ] || say "(Not root: sizes and the config read may show unknown.)"
  say "Preview only. Nothing changed. Run with --apply as root to retire it."
  exit 0
fi

[ "$(id -u)" = 0 ] || die "--apply needs root (the unit is a system service)."
[ -d "$BACKUPS" ] || die "$BACKUPS is missing."
[ "$(mcp_state)" = off ] || die "the Gateway config still has (or may have) the agentmemory MCP server. Apply config/pc/agentmemory-off.patch.json5 first."
if [ -e "$ARCHIVE" ] || [ -e "$PARTIAL" ]; then die "$ARCHIVE already exists. Wait a second and run again."; fi
systemctl cat "$UNIT" >/dev/null 2>&1 || die "$UNIT is not loaded (its unit file is gone?). Nothing was changed."

# Room for the archive: refuse below twice the folders' size.
need_kb=0
for d in "$SETTINGS" "$DATA"; do
  [ -e "$d" ] || continue
  kb="$(kb_of "$d")" || true
  [ -n "$kb" ] || die "can't size $d."
  need_kb=$((need_kb + 2 * kb))
done
free_kb="$(df -k --output=avail "$BACKUPS" | tail -1 | tr -d ' ')"
[ "$free_kb" -ge "$need_kb" ] || die "only ${free_kb} kB free in $BACKUPS, need ${need_kb} kB."

if ! systemctl disable --now "$UNIT"; then
  say "systemctl disable --now reported an error."
fi
state="$(systemctl is-active "$UNIT" 2>/dev/null || true)"
say "Unit now: $(unit_state)"
case "$state" in
  inactive | failed) ;;
  *) die "$UNIT is still '$state'. Nothing was archived." ;;
esac

pids="$(shims)"
if [ -n "$pids" ]; then
  # Each pid on its own line; word splitting is wanted here.
  # shellcheck disable=SC2086
  kill $pids || true
  sleep 2
  left="$(shims)"
  if [ -n "$left" ]; then
    # shellcheck disable=SC2086
    kill -9 $left || true
  fi
fi
say "Leftover shims after: $(shims | wc -l | tr -d ' ')"
left_ports="$(listeners)"
if [ -n "$left_ports" ]; then
  say "Still listening on $PORTS:"
  ss -ltnpH 2>/dev/null | grep -E ':(4730[0-4])[[:space:]]' || true
  die "something still listens on agentmemory's ports. Nothing was archived."
fi
say "Listening on $PORTS after: 0"

parts=()
[ -e "$SETTINGS" ] && parts+=(".agentmemory")
[ -e "$DATA" ] && parts+=(".local/share/agentmemory")
if [ "${#parts[@]}" -eq 0 ]; then
  say "Nothing to archive: both folders are missing."
  exit 0
fi

umask 077
trap 'rm -f "$PARTIAL"' EXIT
tar -C "$HOME_DIR" -czf "$PARTIAL" "${parts[@]}"
chown "$OWNER:$OWNER" "$PARTIAL"
chmod 600 "$PARTIAL"
# A file-by-file comparison with the folders, not just a read-back.
tar -C "$HOME_DIR" -dzf "$PARTIAL" >/dev/null || die "the archive differs from the folders (kept nothing)."
if ! mv -n "$PARTIAL" "$ARCHIVE" || [ -e "$PARTIAL" ]; then
  die "$ARCHIVE appeared meanwhile; the new archive was dropped."
fi
trap - EXIT
say "Archived: $ARCHIVE ($(size_of "$ARCHIVE"), $(stat -c '%a %U' "$ARCHIVE"), $(tar -tzf "$ARCHIVE" | wc -l | tr -d ' ') entries, matches the folders)"
say "Done. The folders are still there; deleting them and, after 30 days, the archive are separate yeses."
say "Before deleting $DATA: install the jorah-backup.service without the '-agentmemory-backup.tar.gz'"
say "ExecStartPost first (its own yes). Without the folder that tar fails, the unit fails, the"
say "plugin-state backup and the 14-day pruning after it never run, and the HUD's Pause stops too."
