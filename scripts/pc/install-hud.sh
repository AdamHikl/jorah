#!/usr/bin/env bash
# Installs the HUD settings plugin on live Jorah (docs/adr/0019-jorah-changes-the-hud.md, layer 1).
# Run as root, in a Terminal attached to no agent, after /opt/jorah holds the reviewed commit
# (jorah-guard's permission list and lanes file from that same commit, since the guard blocks tools
# it doesn't list):
#   ssh -t -i ~/.ssh/jorah-pc-setup -o IdentitiesOnly=yes adamh@100.115.240.14 wsl -d jorah -u root -- bash /opt/jorah/scripts/pc/install-hud.sh --dry-run
# What it does: the state folder /home/jorah/.jorah-hud (mode 700); links plugins/jorah-hud; adds
# hud_settings_set to main's live tool list and the plugin to plugins.allow; applies
# config/pc/hud.patch.json5; restarts the Gateway (the guard reads its lists at start).
#   --dry-run  checks files and validates the config changes against the live config; writes nothing.
#   --undo     removes the plugin and restores the config from before. The state folder stays.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run this as root."; exit 3; }
OC=(runuser -u jorah -- /usr/local/bin/openclaw --profile jorah)
CFG=/home/jorah/.openclaw-jorah/openclaw.json
SRC=/opt/jorah
STATE=/home/jorah/.jorah-hud
MODE="${1:-}"
case "$MODE" in ""|--dry-run|--undo) ;; *) sed -n 2,14p "$0"; exit 2 ;; esac
TOOLS=(hud_settings_set)

restart() {
  systemctl restart openclaw-gateway
  for _ in $(seq 1 45); do "${OC[@]}" health >/dev/null 2>&1 && break; sleep 2; done
  "${OC[@]}" health 2>&1 | tail -1
}

if [ "$MODE" = --undo ]; then
  "${OC[@]}" plugins uninstall jorah-hud --force --keep-files || true
  [ -f "$CFG.pre-hud" ] && { cp "$CFG.pre-hud" "$CFG"; chown jorah:jorah "$CFG"; chmod 600 "$CFG"; }
  restart
  echo "HUD settings off; config restored from $CFG.pre-hud. $STATE stays; the HUD shows its defaults."
  exit 0
fi

for f in plugins/jorah-hud/index.js plugins/jorah-hud/openclaw.plugin.json plugins/jorah-hud/package.json \
         plugins/jorah-hud/lib/settings.js plugins/jorah-hud/lib/repo-path.js config/hud-settings.json config/pc/hud.patch.json5 \
         config/permission-matrix.json config/lanes.json; do
  [ -f "$SRC/$f" ] || { echo "Missing $SRC/$f: copy the reviewed commit to $SRC first."; exit 1; }
  [ "$(stat -c %U "$SRC/$f")" = root ] || { echo "$SRC/$f isn't root-owned."; exit 1; }
done
grep -q '"hud_settings_set"' "$SRC/config/permission-matrix.json" || { echo "The permission list has no hud_settings_set: copy this commit's config/permission-matrix.json first."; exit 1; }
grep -q '"hud_settings_set"' "$SRC/config/lanes.json" || { echo "The lanes file has no hud_settings_set: copy this commit's config/lanes.json first."; exit 1; }

# main's live tool list plus the new tool, and plugins.allow plus jorah-hud, as patches.
TMP=$(mktemp -d /tmp/hud.XXXXXX); trap 'rm -rf "$TMP"' EXIT
chmod 755 "$TMP"
MAIN=$("${OC[@]}" config get agents.entries.main.tools.sandbox.tools.alsoAllow 2>/dev/null || echo null)
ALLOW=$("${OC[@]}" config get plugins.allow 2>/dev/null || echo null)
python3 -I - "$MAIN" "$ALLOW" "$TMP" "${TOOLS[*]}" <<'P'
import json, sys
main, allow, out = json.loads(sys.argv[1]), json.loads(sys.argv[2]), sys.argv[3]
tools = sys.argv[4].split()
if not isinstance(main, list) or not main:
    sys.exit("main's tool list (tools.sandbox.tools.alsoAllow) isn't a list; stopping")
if not isinstance(allow, list) or not allow:
    sys.exit("plugins.allow isn't a list; stopping")
main += [t for t in tools if t not in main]
if "jorah-hud" not in allow:
    allow.append("jorah-hud")
json.dump({"agents": {"entries": {"main": {"tools": {"sandbox": {"tools": {"alsoAllow": main}}}}}}}, open(f"{out}/tools.json5", "w"))
json.dump({"plugins": {"allow": allow}}, open(f"{out}/allow.json5", "w"))
P
chmod 644 "$TMP"/*.json5

if [ "$MODE" = --dry-run ]; then
  "${OC[@]}" config patch --file "$TMP/allow.json5" --dry-run
  "${OC[@]}" config patch --file "$TMP/tools.json5" --dry-run
  "${OC[@]}" config patch --file "$SRC/config/pc/hud.patch.json5" --dry-run
  python3 -I -c 'import json,sys; print("main tools would be: " + ", ".join(json.load(open(sys.argv[1]))["agents"]["entries"]["main"]["tools"]["sandbox"]["tools"]["alsoAllow"]))' "$TMP/tools.json5"
  echo "Would create $STATE (mode 700, owner jorah), link plugins/jorah-hud, apply the three patches above and restart the Gateway."
  echo "Dry run only: nothing written."
  exit 0
fi

[ -f "$CFG.pre-hud" ] || cp -p "$CFG" "$CFG.pre-hud"
install -d -o jorah -g jorah -m 700 "$STATE"
"${OC[@]}" plugins install --link "$SRC/plugins/jorah-hud" --force --accept-capabilities
"${OC[@]}" config patch --file "$TMP/allow.json5"
"${OC[@]}" config patch --file "$TMP/tools.json5"
"${OC[@]}" config patch --file "$SRC/config/pc/hud.patch.json5"
restart
"${OC[@]}" plugins list 2>&1 | grep -E "jorah-" || true
"${OC[@]}" security audit 2>&1 | grep -E "^Summary" || true
echo "Done. Config backup: $CFG.pre-hud. Undo: the same command with --undo."
