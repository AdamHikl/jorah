#!/bin/bash
# Signs off a HUD commit for staging (ADR 0019, layer 3, rule 4). Adam runs it; no agent does.
#   scripts/mac/hud-signoff.sh --list                      # what is signed off, no sudo
#   scripts/mac/hud-signoff.sh --dry-run <sha>             # preview, no sudo
#   sudo scripts/mac/hud-signoff.sh <sha>                  # preview, then asks
#   sudo scripts/mac/hud-signoff.sh [--dry-run] --remove <sha>
# Adds (or removes) the full 40-hex commit SHA in hud.signedOff of the runner allowlist,
# /Library/Application Support/Jorah/ios-projects.json, root:wheel 0644, replaced atomically.
# The runner re-reads it at every hud-stage, so no restart is needed.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
DEST="/Library/Application Support/Jorah/ios-projects.json"
HELPER="$REPO/scripts/mac/hud_signoff.py"

usage() { sed -n '2,9p' "$0" >&2; exit 2; }
die() { echo "Stopped: $*" >&2; exit 1; }

DRY_RUN=0
ACTION=add
SHA=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --list) ACTION=list ;;
    --remove) ACTION=remove ;;
    -*) usage ;;
    *) [ -z "$SHA" ] || usage; SHA="$1" ;;
  esac
  shift
done

if [ "$ACTION" = "list" ]; then
  [ -z "$SHA" ] && [ "$DRY_RUN" = "0" ] || usage
  [ -r "$DEST" ] || die "$DEST is missing or not readable."
  /usr/bin/python3 -I "$HELPER" list "$DEST"
  exit 0
fi

[ -n "$SHA" ] || usage
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || die "not a full commit SHA: give all 40 lower-case hex characters."
[ "$DRY_RUN" = "1" ] || [ "$(id -u)" = "0" ] || die "run it with sudo (or --dry-run to preview)."
[ -f "$DEST" ] && [ ! -L "$DEST" ] || die "$DEST is missing: install the allowlist first (scripts/mac/install-ios-allowlist.sh)."

dir="$(dirname "$DEST")"
if [ "$DRY_RUN" = "1" ]; then
  tmp="$(mktemp -t hud-signoff)"
else
  tmp="$(mktemp "$dir/.ios-projects.XXXXXX")"
fi
trap 'rm -f "$tmp"' EXIT
/usr/bin/python3 -I "$HELPER" "$ACTION" "$SHA" "$DEST" > "$tmp"

echo "Commit: $SHA"
if subject="$(git -c safe.directory="$REPO" -C "$REPO" log -1 --format='%h %an, %ad: %s' --date=short "$SHA" 2>/dev/null)"; then
  echo "        $subject"
else
  echo "        (not in this checkout; check it on GitHub before signing off)"
fi
echo "Change to $DEST:"
diff -u "$DEST" "$tmp" || true
[ "$DRY_RUN" = "1" ] && { echo "Dry run: nothing changed."; exit 0; }

read -r -p "Type yes to $ACTION this sign-off: " answer
[ "$answer" = "yes" ] || die "nothing changed."
chown root:wheel "$tmp"
chmod 0644 "$tmp"
mv -f "$tmp" "$DEST"
trap - EXIT
stat -f '%Su:%Sg %Sp %N' "$DEST"
echo "Done. The runner reads hud.signedOff at the next hud-stage."
