#!/usr/bin/env bash
# Installs the skills and tools pinned in config/agent-skills.lock for coding jobs (issue #40,
# ADR 0018): Taste (design-taste-frontend), Emil Kowalski's skills, @playwright/cli and its
# chromium-headless-shell. Runs as jorah, no sudo, from the reviewed tree after
# scripts/pc/deploy_reviewed.py put the lock and this script in /opt/jorah:
#   bash /opt/jorah/scripts/pc/install-agent-skills.sh --dry-run
#
# Everything is fetched by pin and checked before use: git sources by commit and by a SHA-256 of
# the skill folder's files, npm tarballs and the headless-shell zip by SHA-256. No npm, no install
# scripts, no install.sh. The result, ~/.jorah-skills, is made read-only (a-w), and each skill is
# linked into $CLAUDE_CONFIG_DIR/skills so Claude Code loads it from outside the job's box; the
# job settings (setup-permissions.sh, setup-project-permissions.sh) deny writes there as well.
#
#   --dry-run   prints what it would fetch and link. Writes nothing.
#   --verify    checks the installed copy against the lock (tree hashes, wrappers, read-only).
#               Exit 0 clean, 1 drift. Writes nothing.
#   --undo      removes the links and ~/.jorah-skills.
# Testing only: JORAH_SKILLS_DIR and JORAH_CLAUDE_CONFIG_DIR point it at scratch folders.
set -euo pipefail

MODE=install
for arg in "$@"; do
  case "$arg" in
    --dry-run) MODE=dry ;;
    --verify) MODE=verify ;;
    --undo) MODE=undo ;;
    -h|--help) awk 'NR > 1 && /^#/ {print; next} NR > 1 {exit}' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (see --help)"; exit 2 ;;
  esac
done
[ "$(id -u)" != 0 ] || { echo "Run this as jorah, not root."; exit 3; }

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
LOCK="$REPO/config/agent-skills.lock"
HERE="$REPO/scripts/pc/agent-skills"
SKILLS="${JORAH_SKILLS_DIR:-$HOME/.jorah-skills}"
CONFIG_DIR="${JORAH_CLAUDE_CONFIG_DIR:-$HOME/.claude-jorah}"
LINKS="$CONFIG_DIR/skills"

# lock <python expression over L> prints one line per item.
lock() { /usr/bin/python3 -I -c "import json,sys; L=json.load(open(sys.argv[1])); [print(x) for x in ($1)]" "$LOCK"; }
treehash() { (cd "$1" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-64); }
skill_names() { lock '[s["name"] if isinstance(s, dict) else s for src in L["sources"] for s in src.get("skills", [])]'; }

unlink_skills() {
  [ -d "$LINKS" ] || return 0
  for link in "$LINKS"/*; do
    [ -L "$link" ] || continue
    case "$(readlink "$link")" in "$SKILLS"/*) rm -f "$link"; echo "unlinked $link" ;; esac
  done
}

if [ "$MODE" = undo ]; then
  unlink_skills
  if [ -d "$SKILLS" ]; then chmod -R u+w "$SKILLS"; rm -rf "$SKILLS"; echo "removed $SKILLS"; fi
  exit 0
fi

if [ "$MODE" = verify ]; then
  bad=0
  check() { if [ "$2" = "$3" ]; then echo "ok    $1"; else echo "DRIFT $1"; bad=1; fi; }
  check "design-taste-frontend" "$(treehash "$SKILLS/skills/design-taste-frontend" 2>/dev/null || true)" \
    "$(lock '[s["treeSha256"] for src in L["sources"] if src["id"]=="taste-skill" for s in src["skills"]]')"
  emil_dir="$(mktemp -d)"
  for n in $(lock '[s for src in L["sources"] if src["id"]=="emil-skills" for s in src["skills"]]'); do
    cp -r "$SKILLS/skills/$n" "$emil_dir/" 2>/dev/null || true
  done
  check "emil skills (20)" "$(treehash "$emil_dir")" "$(lock '[src["skillsTreeSha256"] for src in L["sources"] if src["id"]=="emil-skills"]')"
  chmod -R u+w "$emil_dir"; rm -rf "$emil_dir"
  for f in unix-to-tcp.cjs:lib playwright-cli:bin chrome-headless:bin; do
    check "${f%%:*}" "$(sha256sum < "$SKILLS/${f#*:}/${f%%:*}" 2>/dev/null | cut -c1-64)" "$(sha256sum < "$HERE/${f%%:*}" | cut -c1-64)"
  done
  check "playwright packages" "$(cat "$SKILLS/.npm-sha256" 2>/dev/null || true)" "$(lock '[p["sha256"] for src in L["sources"] if src["id"]=="playwright-cli" for p in src["packages"]]' | sha256sum | cut -c1-64)"
  if [ -n "$(find "$SKILLS" -perm /222 -print -quit 2>/dev/null)" ]; then echo "DRIFT something in $SKILLS is writable"; bad=1; else echo "ok    read-only"; fi
  for n in $(skill_names); do
    [ "$(readlink "$LINKS/$n" 2>/dev/null)" = "$SKILLS/skills/$n" ] || { echo "DRIFT link $LINKS/$n"; bad=1; }
  done
  exit "$bad"
fi

for t in git curl sha256sum tar unzip /usr/local/bin/node; do
  command -v "$t" >/dev/null || { echo "missing: $t"; exit 1; }
done

if [ "$MODE" = dry ]; then
  echo "Would install into $SKILLS (read-only) and link into $LINKS:"
  lock '["  git " + s["url"] + " @ " + s["commit"] for s in L["sources"] if s["kind"]=="git"]'
  lock '["  npm " + p["name"] + "@" + p["version"] + " sha256 " + p["sha256"][:12] for s in L["sources"] if s["kind"]=="npm" for p in s["packages"]]'
  lock '["  zip " + s["id"] + " " + s["version"] + " sha256 " + s["sha256"][:12] for s in L["sources"] if s["kind"]=="zip"]'
  echo "Skills: $(skill_names | tr '\n' ' ')"
  [ -e "$SKILLS" ] && echo "$SKILLS exists: it will be replaced."
  exit 0
fi

STAGE="$(mktemp -d "${SKILLS%/*}/.jorah-skills.new.XXXXXX")"
DL="$(mktemp -d)"
trap 'chmod -R u+w "$STAGE" 2>/dev/null; rm -rf "$STAGE" "$DL"' EXIT
mkdir -p "$STAGE"/{skills,bin,lib,playwright-cli/node_modules,ms-playwright}

fetch_git() { # name url commit -> $DL/name
  git init -q "$DL/$1"
  git -C "$DL/$1" fetch -q --depth 1 "$2" "$3"
  git -C "$DL/$1" -c advice.detachedHead=false checkout -q FETCH_HEAD
  [ "$(git -C "$DL/$1" rev-parse HEAD)" = "$3" ] || { echo "$1: wrong commit"; exit 1; }
}
verify_file() { # file sha256
  [ "$(sha256sum < "$1" | cut -c1-64)" = "$2" ] || { echo "$1: SHA-256 mismatch, stopping."; exit 1; }
}

# Taste: one skill, under the name its SKILL.md gives.
read -r url commit sum <<<"$(lock '[" ".join([s["url"], s["commit"], s["skills"][0]["treeSha256"]]) for s in L["sources"] if s["id"]=="taste-skill"]')"
fetch_git taste "$url" "$commit"
[ "$(treehash "$DL/taste/skills/taste-skill")" = "$sum" ] || { echo "taste: tree hash mismatch, stopping."; exit 1; }
cp -r "$DL/taste/skills/taste-skill" "$STAGE/skills/design-taste-frontend"
echo "taste-skill v2.5.1 ($commit) ok"

# Emil: the listed skills, checked together.
read -r url commit sum <<<"$(lock '[" ".join([s["url"], s["commit"], s["skillsTreeSha256"]]) for s in L["sources"] if s["id"]=="emil-skills"]')"
fetch_git emil "$url" "$commit"
[ "$(treehash "$DL/emil/skills")" = "$sum" ] || { echo "emil: tree hash mismatch, stopping."; exit 1; }
for n in $(lock '[s for src in L["sources"] if src["id"]=="emil-skills" for s in src["skills"]]'); do
  cp -r "$DL/emil/skills/$n" "$STAGE/skills/$n"
done
echo "emil skills ($commit) ok"

# playwright-cli and its two packages, unpacked from the registry tarballs.
while read -r name url sum; do
  curl -fsSL --proto '=https' -o "$DL/pkg.tgz" "$url"
  verify_file "$DL/pkg.tgz" "$sum"
  mkdir -p "$STAGE/playwright-cli/node_modules/$name"
  tar -xzf "$DL/pkg.tgz" -C "$STAGE/playwright-cli/node_modules/$name" --strip-components=1 --no-same-owner
  echo "$name ok"
done < <(lock '[" ".join([p["name"], p["url"], p["sha256"]]) for s in L["sources"] if s["id"]=="playwright-cli" for p in s["packages"]]')
lock '[p["sha256"] for src in L["sources"] if src["id"]=="playwright-cli" for p in src["packages"]]' | sha256sum | cut -c1-64 > "$STAGE/.npm-sha256"
cp -r "$STAGE/playwright-cli/node_modules/@playwright/cli/skills/playwright-cli" "$STAGE/skills/playwright-cli"

# The headless shell, where playwright-core looks for its pinned revision.
read -r url sum dir <<<"$(lock '[" ".join([s["url"], s["sha256"], s["installTo"]]) for s in L["sources"] if s["id"]=="chromium-headless-shell"]')"
curl -fsSL --proto '=https' -o "$DL/shell.zip" "$url"
verify_file "$DL/shell.zip" "$sum"
mkdir -p "$STAGE/$dir"
unzip -q "$DL/shell.zip" -d "$STAGE/$dir"
: > "$STAGE/$dir/INSTALLATION_COMPLETE"
echo "chromium-headless-shell ok ($(sha256sum < "$STAGE/$dir/chrome-headless-shell-linux64/chrome-headless-shell" | cut -c1-12))"

install -m 0555 "$HERE/playwright-cli" "$HERE/chrome-headless" "$STAGE/bin/"
install -m 0444 "$HERE/unix-to-tcp.cjs" "$STAGE/lib/"
cp "$LOCK" "$STAGE/agent-skills.lock"

# Swap in, read-only, then link.
chmod -R a-w "$STAGE"
unlink_skills
if [ -d "$SKILLS" ]; then chmod -R u+w "$SKILLS"; rm -rf "$SKILLS"; fi
chmod u+w "$STAGE" && mv "$STAGE" "$SKILLS" && chmod a-w "$SKILLS"
trap 'rm -rf "$DL"' EXIT
mkdir -p "$LINKS"
for n in $(skill_names); do
  if [ -e "$LINKS/$n" ] && [ ! -L "$LINKS/$n" ]; then echo "$LINKS/$n exists and isn't ours: left alone."; continue; fi
  ln -sfn "$SKILLS/skills/$n" "$LINKS/$n"
done
echo "Installed $(skill_names | wc -l) skills into $SKILLS (read-only), linked in $LINKS."
if bash "$0" --verify >/dev/null; then echo "verify: clean"; else bash "$0" --verify; exit 1; fi
