#!/usr/bin/env bash
# Step 2 of the coding-job egress box (issue #40, ADR 0018), after Adam's root step
# (scripts/pc/install-egress-box.sh). Runs as jorah, no sudo:
#   bash /opt/jorah/scripts/pc/apply-egress-box.sh --dry-run
#
# Installs the pinned skills (install-agent-skills.sh), then rewrites the coding-job settings
# (setup-permissions.sh: ~/.claude-jorah/settings.json and CLAUDE.md) and the project-run settings
# (setup-project-permissions.sh: ~/.claude-jorah/project-settings*.json) for the egress proxy.
# Running jobs keep their old settings; the next job picks up the new ones. No Gateway change.
#
#   --dry-run   builds the new settings in a temporary folder and prints the diff against the live
#               ones, plus what the skill install would fetch. Writes nothing live.
#   --undo      writes the settings from before #40 (JORAH_EGRESS=0: npm and PyPI only) and
#               removes the skills. Run it before install-egress-box.sh --undo.
set -euo pipefail

MODE=apply
for arg in "$@"; do
  case "$arg" in
    --dry-run) MODE=dry ;;
    --undo) MODE=undo ;;
    -h|--help) awk 'NR > 1 && /^#/ {print; next} NR > 1 {exit}' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (see --help)"; exit 2 ;;
  esac
done
[ "$(id -un)" = jorah ] || { echo "Run this as jorah."; exit 3; }

HERE="$(cd "$(dirname "$0")" && pwd)"
LIVE="$HOME/.claude-jorah"
FILES=(settings.json CLAUDE.md project-settings.json project-settings-web.json project-settings-setup.json project-settings-setup-web.json)

if [ "$MODE" = undo ]; then
  JORAH_EGRESS=0 bash "$HERE/setup-permissions.sh"
  JORAH_EGRESS=0 bash "$HERE/setup-project-permissions.sh"
  bash "$HERE/install-agent-skills.sh" --undo
  echo "Undone: jobs are back to npm and PyPI only. Next: install-egress-box.sh --undo as root."
  exit 0
fi

[ "$(id -u jorah-egress 2>/dev/null)" = 1105 ] || { echo "User jorah-egress (1105) is missing: run install-egress-box.sh as root first."; exit 3; }
systemctl is-active --quiet jorah-egress-proxy || { echo "jorah-egress-proxy.service isn't running: run install-egress-box.sh as root first."; exit 3; }
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 -x http://127.0.0.1:43232 https://example.com || true)"
[ "$code" = 200 ] || { echo "The proxy doesn't answer as jorah (example.com through it: $code). Is the firewall rule for 43232 loaded?"; exit 1; }
echo "proxy ok: example.com 200 through 127.0.0.1:43232"

if [ "$MODE" = dry ]; then
  bash "$HERE/install-agent-skills.sh" --dry-run
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  JORAH_CLAUDE_CONFIG_DIR="$tmp" bash "$HERE/setup-permissions.sh" >/dev/null
  JORAH_CLAUDE_CONFIG_DIR="$tmp" bash "$HERE/setup-project-permissions.sh" >/dev/null
  for f in "${FILES[@]}"; do
    echo "=== $f"
    # The temporary folder's own path stands in for ~/.claude-jorah in the new files.
    sed "s#$tmp#$LIVE#g" "$tmp/$f" | diff -u "$LIVE/$f" - || true
  done
  echo "Dry run: nothing live changed."
  exit 0
fi

bash "$HERE/install-agent-skills.sh"
bash "$HERE/setup-permissions.sh"
bash "$HERE/setup-project-permissions.sh"
echo "Applied. The next coding job and project run use the egress proxy and the pinned skills."
