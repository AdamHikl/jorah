#!/usr/bin/env bash
# Retires agentmemory on the PC (roadmap P5b.5, after config/pc/agentmemory-off.patch.json5 is live).
# Runs in the jorah distro. Adam runs it; a build session only previews.
#
#   agentmemory-retire.sh            Preview: say what --apply would do. Changes nothing. Any user.
#   agentmemory-retire.sh --apply    As root: stop and disable jorah-agentmemory.service, end any
#                                    leftover agentmemory MCP shims (standalone.mjs), and archive its
#                                    settings (~/.agentmemory) and data (~/.local/share/agentmemory)
#                                    to ~/backups/<date>-agentmemory-retired.tar.gz, mode 600, owner
#                                    jorah. Deletes nothing: the folders stay until Adam says to remove
#                                    them, and the archive is kept 30 days (deleting it is its own yes).
#
# The tar holds agentmemory's secret and its memories, so it never leaves the PC.
# Undo: systemctl enable --now jorah-agentmemory.service, then agentmemory.patch.json5 and the allow
# list with "agentmemory__*" (config/pc/agentmemory-off.patch.json5 says how).
set -euo pipefail

MODE="${1:-preview}"
case "$MODE" in
  preview | --apply) ;;
  *) sed -n 2,15p "$0"; exit 2 ;;
esac

UNIT=jorah-agentmemory.service
OWNER=jorah
HOME_DIR=/home/jorah
SETTINGS="$HOME_DIR/.agentmemory"
DATA="$HOME_DIR/.local/share/agentmemory"
BACKUPS="$HOME_DIR/backups"
SHIM=agentmemory/dist/standalone.mjs
ARCHIVE="$BACKUPS/$(date +%Y-%m-%dT%H-%M)-agentmemory-retired.tar.gz"

say() { printf '%s\n' "$*"; }
die() { printf 'FAILED: %s\n' "$*" >&2; exit 1; }

unit_state() {
  local active enabled
  active="$(systemctl is-active "$UNIT" 2>/dev/null || true)"
  enabled="$(systemctl is-enabled "$UNIT" 2>/dev/null || true)"
  say "${active:-unknown}, ${enabled:-unknown}"
}

shims() { pgrep -f "$SHIM" || true; }

size_of() { if [ -e "$1" ]; then du -sh "$1" 2>/dev/null | cut -f1; else say "missing"; fi; }

say "Unit $UNIT: $(unit_state)"
say "Leftover shims: $(shims | wc -l | tr -d ' ')"
say "Settings $SETTINGS: $(size_of "$SETTINGS")"
say "Data $DATA: $(size_of "$DATA")"
say "Archive would be: $ARCHIVE"

if [ "$MODE" = preview ]; then
  say "Preview only. Nothing changed. Run with --apply as root to retire it."
  exit 0
fi

[ "$(id -u)" = 0 ] || die "--apply needs root (the unit is a system service)."
[ -d "$BACKUPS" ] || die "$BACKUPS is missing."

systemctl disable --now "$UNIT"
say "Unit now: $(unit_state)"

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

parts=()
[ -e "$SETTINGS" ] && parts+=(".agentmemory")
[ -e "$DATA" ] && parts+=(".local/share/agentmemory")
if [ "${#parts[@]}" -eq 0 ]; then
  say "Nothing to archive: both folders are missing."
  exit 0
fi

umask 077
tar -C "$HOME_DIR" -czf "$ARCHIVE" "${parts[@]}"
chown "$OWNER:$OWNER" "$ARCHIVE"
chmod 600 "$ARCHIVE"
tar -tzf "$ARCHIVE" >/dev/null || die "the archive doesn't read back: $ARCHIVE"
say "Archived: $ARCHIVE ($(size_of "$ARCHIVE"), $(stat -c '%a %U' "$ARCHIVE"))"
say "Done. The folders are still there; deleting them and, after 30 days, the archive are separate yeses."
say "Before deleting $DATA: drop the agentmemory tar ExecStartPost line from jorah-backup.service"
say "first (its own yes). Without the folder that tar fails, the unit fails, and the plugin-state"
say "backup and the 14-day pruning after it never run."
