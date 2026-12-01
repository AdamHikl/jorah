#!/usr/bin/env bash
# Installs the video tools on the PC (issues #26, #27, #28, #29, #30, #31, #34; ADR 0013). Adam said yes to
# all of them on 2026-11-29. Run as root, in a Terminal attached to no agent, after
# scripts/pc/install-ingestd.sh (it makes user jorah-media, /srv/jorah-media and /etc/jorah-media)
# and after /opt/jorah holds the reviewed commit. The ssh line into the PC is in
# docs/runbooks/jorah-on-pc.md; from there:
#   wsl -d jorah -u root -- bash /opt/jorah/scripts/pc/install-video-tools.sh --dry-run
#
# Parts, all by default (pick with --only studiod,leakgate,roughcut,graphics,youtube,timer,worker):
#   studiod   #30. /srv/jorah-media/projects (jorah-media 755). /etc/jorah-media/studiod.token
#             (jorah-media 600), made here once from Python's secrets module and never printed.
#             jorah-studiod.service installed, verified, enabled and started; a request without
#             the token must get 401. Tailscale Serve is on Windows: the lines are printed for Adam.
#   leakgate  #29. apt: tesseract-ocr, tesseract-ocr-eng, tesseract-ocr-osd. The repo's
#             .gitleaks.toml as /etc/jorah-media/gitleaks.toml, and an empty
#             /etc/jorah-media/leak-denylist.txt unless it exists (both root:jorah-media 640).
#             The gate says "unknown" until Adam fills the denylist.
#   roughcut  #27. A venv at /opt/jorah-tools/roughcut from services/jorah-roughcut/requirements.lock.txt
#             (pip --require-hashes, wheels only, CPU only, no NVIDIA wheels). The large-v3 model at
#             the revision in config/video/tools.lock, 3.1 GB over HTTPS from Hugging Face, into
#             /opt/jorah-tools/models/faster-whisper-large-v3; a file whose SHA-256 differs from the
#             lock stops it. The CLI /opt/jorah-tools/roughcut/bin/jorah-roughcut runs offline on
#             the CPU with that model.
#   graphics  #28. apt, only those missing: python3-pil, python3-numpy, fonts-open-sans, fonts-ubuntu
#             (recorded in /var/lib/jorah-video-tools/apt-added-graphics.txt for --undo). No pip.
#             The wrapper /opt/jorah-tools/graphics/bin/jorah-graphics (system python3 -I on the
#             reviewed services/jorah-media/graphics). Stops if a card would use a fallback font.
#             Checked as jorah-media: fingerprint, fonts, one 1 s card through ffmpeg.
#   youtube   #31. A venv at /opt/jorah-tools/youtube from services/jorah-youtube/requirements.lock.txt
#             and the CLI /opt/jorah-tools/youtube/bin/jorah-youtube. /srv/jorah-media/outbox
#             (jorah 755). Not the Gateway plugin, and no Gateway restart.
#   timer     #34. jorah-youtube-snapshot.service and .timer installed and verified, not enabled.
#   worker    #26, its own block. Uses the graphics part's jorah-graphics for thumbnails when it is
#             there (and edit/thumbnail.json exists); without it, renders carry no thumbnails.
#             /srv/jorah-media/renders (jorah-media 755) and /srv/jorah-media/requests (jorah 755,
#             where Jorah's video_select writes). jorah-media-worker.service installed, verified,
#             enabled and started; it must write state/worker.json within 60 s. Needs the roughcut
#             and leakgate parts installed. Not the jorah-video Gateway plugin.
#
#   --dry-run               checks everything and says what it would do. Writes nothing.
#   --only LIST             the parts to run, comma-separated.
#   --enable-youtube-timer  with the timer part, after Adam's YouTube sign-in: runs one snapshot,
#                           then enables the daily timer. Refuses while the sign-in is missing.
#   --undo                  removes what the chosen parts installed. Keeps the studio token, the
#                           denylist, projects/, outbox/, renders/, requests/ and the YouTube
#                           sign-in and store (Adam's data); the runbooks say how to remove those.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run this as root."; exit 3; }
cd /   # runuser below: a process started in /root can't read its own working folder
umask 022

SRC=/opt/jorah
ROOT=/srv/jorah-media
ETC=/etc/jorah-media
TOOLS=/opt/jorah-tools
MODELS=$TOOLS/models
LOCK=$SRC/config/video/tools.lock
STATE=/var/lib/jorah-video-tools          # apt packages this script added, for --undo
UIDN=1104
ALL_PARTS="studiod leakgate roughcut graphics youtube timer worker"

STUDIO_UNIT=jorah-studiod.service
TOKEN=$ETC/studiod.token
STUDIO_URL=http://127.0.0.1:43240/v1/projects
APT_PACKAGES=(tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd)
DENY=$ETC/leak-denylist.txt
GLCONF=$ETC/gitleaks.toml
RC_VENV=$TOOLS/roughcut
RC_LOCK=$SRC/services/jorah-roughcut/requirements.lock.txt
MODEL_REPO=Systran/faster-whisper-large-v3
MODEL_DIR=$MODELS/faster-whisper-large-v3
GFX_DIR=$TOOLS/graphics
GFX_APT=(python3-pil python3-numpy fonts-open-sans fonts-ubuntu)
YT_VENV=$TOOLS/youtube
YT_LOCK=$SRC/services/jorah-youtube/requirements.lock.txt
SNAP=jorah-youtube-snapshot
YT_TOKEN=/home/jorah/.config/jorah-youtube/token.json
YT_STORE_DIR=/home/jorah/.local/share/jorah-youtube
WORKER_UNIT=jorah-media-worker.service
WORKER_BIN=$SRC/services/jorah-media/worker/bin/jorah-media-worker

DRY=0; UNDO=0; ENABLE_TIMER=0; ONLY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1 ;;
    --undo) UNDO=1 ;;
    --enable-youtube-timer) ENABLE_TIMER=1 ;;
    --only)
      [ $# -gt 1 ] || { echo "--only needs a list, e.g. --only studiod,leakgate"; exit 2; }
      ONLY=$2; shift ;;
    --only=*) ONLY=${1#--only=} ;;
    *) echo "Unknown option: $1"; awk 'NR > 1 && /^set -euo/ { exit } NR > 1' "$0"; exit 2 ;;
  esac
  shift
done
PARTS=""
for p in ${ONLY//,/ }; do
  case " $ALL_PARTS " in
    *" $p "*) PARTS="$PARTS $p" ;;
    *) echo "Unknown part: $p (parts: ${ALL_PARTS// /, })"; exit 2 ;;
  esac
done
PARTS=${PARTS:-" $ALL_PARTS"}
want() { case "$PARTS " in *" $1 "*) return 0 ;; esac; return 1; }
if [ "$ENABLE_TIMER" = 1 ] && ! want timer; then echo "--enable-youtube-timer needs the timer part."; exit 2; fi

say() { echo "$*"; }
do_() { if [ "$DRY" = 1 ]; then echo "would: $*"; else "$@"; fi; }
SUMMARY=()
done_() { SUMMARY+=("$*"); }
owner_mode() { stat -c '%U:%G %a' "$1"; }

tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

# ---- undo -----------------------------------------------------------------------------------------
if [ "$UNDO" = 1 ]; then
  say "Undo:$PARTS"
  if want youtube && ! want timer && [ -f "/etc/systemd/system/$SNAP.service" ]; then
    echo "The snapshot timer runs the YouTube CLI: undo it too (--only timer,youtube). Stopping."; exit 1
  fi
  if want timer; then
    do_ systemctl disable --now "$SNAP.timer" 2>/dev/null || true
    do_ rm -f "/etc/systemd/system/$SNAP.timer" "/etc/systemd/system/$SNAP.service"
    say "timer: removed. Kept: $YT_TOKEN and $YT_STORE_DIR."
  fi
  if want worker; then
    do_ systemctl disable --now "$WORKER_UNIT" 2>/dev/null || true
    do_ rm -f "/etc/systemd/system/$WORKER_UNIT"
    say "worker: removed. Kept: $ROOT/renders, $ROOT/requests and $ROOT/state/worker.json."
  fi
  if want studiod; then
    do_ systemctl disable --now "$STUDIO_UNIT" 2>/dev/null || true
    do_ rm -f "/etc/systemd/system/$STUDIO_UNIT"
    say "studiod: removed. Kept: $TOKEN and $ROOT/projects. On Windows: tailscale serve --https=43241 off"
  fi
  if want leakgate; then
    do_ rm -f "$GLCONF"
    added=()
    if [ -f "$STATE/apt-added.txt" ]; then
      mapfile -t added < <(sort -u "$STATE/apt-added.txt" \
        | comm -12 - <(dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' | awk '$1 ~ /^ii/ {print $2}' | sort -u))
    fi
    if [ "${#added[@]}" -gt 0 ]; then
      do_ apt-get purge -y "${added[@]}"
      do_ rm -f "$STATE/apt-added.txt"
    fi
    say "leakgate: $GLCONF and ${#added[@]} apt packages this script added removed. Kept: $DENY."
  fi
  if want roughcut; then
    do_ rm -rf "$RC_VENV" "$MODEL_DIR" "$MODELS/.faster-whisper-large-v3.partial"
    [ "$DRY" = 1 ] || rmdir "$MODELS" 2>/dev/null || true
    say "roughcut: venv and model removed."
  fi
  if want youtube; then
    do_ rm -rf "$YT_VENV"
    say "youtube: venv removed. Kept: $ROOT/outbox."
  fi
  if want graphics; then
    do_ rm -rf "$GFX_DIR"
    added=()
    if [ -f "$STATE/apt-added-graphics.txt" ]; then
      mapfile -t added < <(sort -u "$STATE/apt-added-graphics.txt" \
        | comm -12 - <(dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' | awk '$1 ~ /^ii/ {print $2}' | sort -u))
    fi
    if [ "${#added[@]}" -gt 0 ]; then
      do_ apt-get purge -y "${added[@]}"
    fi
    do_ rm -f "$STATE/apt-added-graphics.txt"
    say "graphics: $GFX_DIR and ${#added[@]} apt packages this script added removed. Rough cuts with overlays stop until it is back; plain cuts still render."
  fi
  do_ systemctl daemon-reload
  [ "$DRY" = 1 ] && say "Dry run: nothing removed."
  exit 0
fi

# ---- checks ---------------------------------------------------------------------------------------
say "Parts:$PARTS$([ "$DRY" = 1 ] && echo ' (dry run: nothing is written)')"
fail=0
need() { if ! "$@" >/dev/null 2>&1; then echo "MISSING: $*"; fail=1; fi; }
reviewed() {   # a file or folder from the reviewed commit, root-owned throughout
  if [ ! -e "$SRC/$1" ]; then echo "MISSING: $SRC/$1 (deploy the reviewed commit with scripts/pc/deploy_reviewed.py first)"; fail=1
  elif [ -n "$(find "$SRC/$1" ! -user root -print -quit)" ]; then echo "NOT ROOT-OWNED: something in $SRC/$1"; fail=1; fi
}
if have=$(id -u jorah-media 2>/dev/null); then
  [ "$have" = "$UIDN" ] || { echo "jorah-media has uid $have, not $UIDN: stopping."; fail=1; }
else
  echo "MISSING: user jorah-media. Install the intake first: scripts/pc/install-ingestd.sh"; fail=1
fi
need id -u jorah
[ -d "$ROOT" ] || { echo "MISSING: $ROOT. Install the intake first: scripts/pc/install-ingestd.sh"; fail=1; }
if [ ! -d "$ETC" ] || [ -L "$ETC" ]; then echo "MISSING: $ETC. Install the intake first: scripts/pc/install-ingestd.sh"; fail=1
elif [ "$(owner_mode "$ETC")" != "root:jorah-media 750" ]; then echo "$ETC is $(owner_mode "$ETC"), not root:jorah-media 750: stopping."; fail=1; fi
need test -x /usr/bin/python3
need systemd-analyze --version
need curl --version
need sha256sum --version
reviewed config/video/tools.lock
if want studiod; then reviewed services/jorah-studiod; reviewed "deploy/$STUDIO_UNIT"; fi
if want leakgate; then
  reviewed services/jorah-leakgate; reviewed .gitleaks.toml
  need test -x /usr/local/bin/gitleaks
  need test -x /usr/bin/ffmpeg
fi
if want roughcut || want youtube; then
  need /usr/bin/python3 -I -c 'import ensurepip, venv'
fi
if want roughcut; then reviewed services/jorah-roughcut; reviewed services/jorah-roughcut/requirements.lock.txt; fi
if want graphics; then
  reviewed services/jorah-media/graphics
  need test -x /usr/bin/ffmpeg
fi
if want youtube; then reviewed services/jorah-youtube; reviewed services/jorah-youtube/requirements.lock.txt; fi
if want timer; then
  reviewed "deploy/$SNAP.service"; reviewed "deploy/$SNAP.timer"
  if ! want youtube && [ ! -x "$YT_VENV/bin/jorah-youtube" ]; then
    echo "MISSING: $YT_VENV/bin/jorah-youtube (the timer runs it): add the youtube part."; fail=1
  fi
fi
if want worker; then
  reviewed services/jorah-media/worker; reviewed services/jorah-media/graphics; reviewed services/jorah-leakgate
  reviewed "deploy/$WORKER_UNIT"
  need test -x /usr/bin/ffmpeg
  if ! want roughcut && [ ! -x "$RC_VENV/bin/jorah-roughcut" ]; then
    echo "MISSING: $RC_VENV/bin/jorah-roughcut (the worker runs it): add the roughcut part."; fail=1
  fi
  if ! want leakgate && [ ! -f "$GLCONF" ]; then
    echo "MISSING: $GLCONF (the worker's leak gate needs it): add the leakgate part."; fail=1
  fi
fi
if [ "$fail" = 1 ]; then
  echo "Stopping: fix the lines above first. Nothing was written."
  exit 1
fi
say "checks: ok (user jorah-media $UIDN, $ROOT, $ETC root:jorah-media 750, reviewed files root-owned)"

verify_unit() {   # systemd-analyze on a copy, before anything is installed
  cp "$SRC/deploy/$1" "$tmp/$1"
  if systemd-analyze verify "$tmp/$1"; then say "  systemd-analyze verify $1: ok"; return 0; fi
  if [ "$DRY" = 1 ]; then
    say "  systemd-analyze verify $1: see above. In a dry run, a program it names may not be installed yet; the real run verifies again and stops."
    return 0
  fi
  echo "systemd-analyze verify $1 failed: stopping."; exit 1
}
locked() {   # name -> "version<TAB>sha256<TAB>source" from tools.lock
  awk -F'\t' -v n="$1" '$1 == n { print $2 "\t" $3 "\t" $4; found = 1 } END { exit !found }' "$LOCK"
}

# A venv from a hash-pinned lock: wheels only, no dependency resolution, the stamp says which lock
# built it, so a rerun with the same lock keeps it.
build_venv() {   # dir lockfile label
  local dir=$1 lockf=$2 label=$3 sha
  sha=$(sha256sum "$lockf" | cut -d' ' -f1)
  if [ -x "$dir/bin/python" ] && [ "$(cat "$dir/.lock-sha256" 2>/dev/null || true)" = "$sha" ]; then
    say "  keep: $dir (built from this lock)"; return 0
  fi
  if [ "$DRY" = 1 ]; then
    say "would: rebuild $dir: python3 -m venv, then pip install --require-hashes --no-deps --only-binary :all: -r $lockf ($(grep -c '^[A-Za-z0-9].*==' "$lockf") packages), pip check"
    return 0
  fi
  say "  building $dir ($label)"
  rm -rf "$dir"
  /usr/bin/python3 -m venv "$dir"
  PIP_CONFIG_FILE=/dev/null PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_NO_INPUT=1 \
    "$dir/bin/python" -I -m pip install -q --index-url https://pypi.org/simple \
      --require-hashes --no-deps --only-binary :all: -r "$lockf"
  PIP_CONFIG_FILE=/dev/null PIP_DISABLE_PIP_VERSION_CHECK=1 "$dir/bin/python" -I -m pip check
  if "$dir/bin/python" -I -m pip list --format=freeze 2>/dev/null | grep -qi '^nvidia'; then
    echo "An NVIDIA wheel is in $dir: the lock must be CPU only. Stopping."; exit 1
  fi
  printf '%s\n' "$sha" > "$dir/.lock-sha256"
  chown -R root:root "$dir"
  chmod -R u+rwX,go+rX,go-w "$dir"
  say "  $dir: $("$dir/bin/python" -I -m pip list --format=freeze 2>/dev/null | wc -l) packages, pip check ok"
}
wrapper() {   # path, then the lines of a /bin/sh script
  local path=$1; shift
  if [ "$DRY" = 1 ]; then say "would: write the wrapper $path (root 755)"; return 0; fi
  printf '%s\n' '#!/bin/sh' "# Written by scripts/pc/install-video-tools.sh; a rerun rewrites it." "$@" > "$path.new"
  chmod 755 "$path.new"; chown root:root "$path.new"; mv -f "$path.new" "$path"
}

# ---- studiod (#30) --------------------------------------------------------------------------------
part_studiod() {
  say "== studiod (#30)"
  verify_unit "$STUDIO_UNIT"
  if [ -d "$ROOT/projects" ]; then say "  keep: $ROOT/projects ($(owner_mode "$ROOT/projects"))"
  else do_ install -d -o jorah-media -g jorah-media -m 755 "$ROOT/projects"; fi
  # The token: checked by its metadata only, never read or printed here.
  if [ -L "$TOKEN" ]; then echo "$TOKEN is a link: stopping. Remove it, then rerun."; exit 1
  elif [ -e "$TOKEN" ]; then
    if [ "$(owner_mode "$TOKEN")" != "jorah-media:jorah-media 600" ] || [ ! -f "$TOKEN" ] || [ "$(stat -c %s "$TOKEN")" -lt 32 ]; then
      echo "$TOKEN is $(owner_mode "$TOKEN"), $(stat -c %s "$TOKEN") bytes: it must be a jorah-media:jorah-media 600 file of 32+ bytes. Stopping."; exit 1
    fi
    say "  keep: $TOKEN (jorah-media 600, not read)"
  elif [ "$DRY" = 1 ]; then
    say "would: make $TOKEN (jorah-media 600, 43 random characters, never printed)"
  else
    t=$(umask 077; mktemp "$ETC/.studiod.token.XXXXXX")
    (umask 077; /usr/bin/python3 -I -c 'import secrets, sys; sys.stdout.write(secrets.token_urlsafe(32) + "\n")' > "$t")
    chown jorah-media:jorah-media "$t"; chmod 600 "$t"; mv -T "$t" "$TOKEN"
    say "  made: $TOKEN (jorah-media 600; not printed)"
  fi
  if [ "$DRY" = 1 ]; then
    if systemctl is-active -q "$STUDIO_UNIT"; then say "  $STUDIO_UNIT is already running"
    elif ss -Hltn 'sport = :43240' 2>/dev/null | grep -q .; then echo "Something else listens on 43240: the service would fail. Stopping."; exit 1; fi
    say "would: install $STUDIO_UNIT, daemon-reload, verify, enable --now; then expect 401 from $STUDIO_URL"
    done_ "studiod: dry run"
    return 0
  fi
  install -o root -g root -m 644 "$SRC/deploy/$STUDIO_UNIT" "/etc/systemd/system/$STUDIO_UNIT"
  systemctl daemon-reload
  systemd-analyze verify "/etc/systemd/system/$STUDIO_UNIT"
  systemctl enable "$STUDIO_UNIT"
  systemctl restart "$STUDIO_UNIT"
  code=000
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "$STUDIO_URL" || true)
    [ "$code" = 000 ] || break
    sleep 1
  done
  systemctl is-active "$STUDIO_UNIT" | sed 's/^/  /'
  if [ "$code" != 401 ]; then
    journalctl -u "$STUDIO_UNIT" -n 5 --no-pager -o cat || true
    echo "A request without the token got HTTP $code, not 401: stopping the service."
    systemctl disable --now "$STUDIO_UNIT"; exit 1
  fi
  say "  no-token request: HTTP 401 (refused, as it should be)"
  done_ "studiod: running on 127.0.0.1:43240, token at $TOKEN"
}

# ---- leakgate (#29) -------------------------------------------------------------------------------
installed_packages() { dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' | awk '$1 ~ /^ii/ {print $2}' | sort -u; }
part_leakgate() {
  say "== leakgate (#29)"
  local missing=() p
  for p in "${APT_PACKAGES[@]}"; do installed_packages | grep -qx "$p" || missing+=("$p"); done
  if [ "${#missing[@]}" = 0 ]; then say "  keep: ${APT_PACKAGES[*]} (installed)"
  elif [ "$DRY" = 1 ]; then
    say "would: apt-get install --no-install-recommends ${missing[*]}"
    apt-get -s install --no-install-recommends "${missing[@]}" > "$tmp/apt-sim" 2>&1 \
      || { tail -3 "$tmp/apt-sim"; echo "apt can't install ${missing[*]} (see above): stopping."; exit 1; }
    awk '$1 == "Inst" { n++; l = l " " $2 } END { print "  apt simulation: " n+0 " packages:" l }' "$tmp/apt-sim"
  else
    installed_packages > "$tmp/apt-before"
    apt-get -qq update
    apt-get install -y --no-install-recommends "${missing[@]}"
    install -d -o root -g root -m 755 "$STATE"
    { [ -f "$STATE/apt-added.txt" ] && cat "$STATE/apt-added.txt"; comm -13 "$tmp/apt-before" <(installed_packages); } | sort -u > "$STATE/apt-added.txt.new"
    mv "$STATE/apt-added.txt.new" "$STATE/apt-added.txt"
    say "  apt: $(wc -l < "$STATE/apt-added.txt") packages added by this script (kept for --undo)"
  fi
  if [ -f "$GLCONF" ] && cmp -s "$SRC/.gitleaks.toml" "$GLCONF"; then say "  keep: $GLCONF (same as the repo's)"
  else do_ install -o root -g jorah-media -m 0640 "$SRC/.gitleaks.toml" "$GLCONF"; fi
  # The denylist: Adam's private values. Checked by its metadata only, never read here.
  if [ -L "$DENY" ]; then echo "$DENY is a link: stopping."; exit 1
  elif [ -e "$DENY" ]; then
    [ "$(owner_mode "$DENY")" = "root:jorah-media 640" ] || { echo "$DENY is $(owner_mode "$DENY"), not root:jorah-media 640: stopping."; exit 1; }
    if [ -s "$DENY" ]; then say "  keep: $DENY (has entries; not read)"; else say "  keep: $DENY (still empty)"; fi
  else
    do_ install -o root -g jorah-media -m 0640 /dev/null "$DENY"
  fi
  if [ "$DRY" = 0 ]; then
    langs=$(/usr/bin/tesseract --list-langs 2>/dev/null | tail -n +2 | tr '\n' ' ')
    case " $langs " in *" eng "*) say "  tesseract $(/usr/bin/tesseract --version 2>/dev/null | head -1 | cut -d' ' -f2), languages: $langs" ;;
      *) echo "tesseract has no eng language data (has: $langs): stopping."; exit 1 ;; esac
    runuser -u jorah-media -- test -r "$DENY" || { echo "jorah-media can't read $DENY: stopping."; exit 1; }
    if runuser -u jorah -- test -r "$DENY" 2>/dev/null; then echo "jorah can read $DENY: stopping."; exit 1; fi
    say "  $DENY: readable by jorah-media, not by jorah"
  fi
  if [ "$DRY" = 1 ]; then done_ "leakgate: dry run"
  elif [ -s "$DENY" ]; then done_ "leakgate: tesseract, gitleaks config and the denylist in place"
  else done_ "leakgate: tesseract and gitleaks config in place; the denylist is empty, so the gate says unknown until Adam fills it"; fi
}

# ---- roughcut (#27) -------------------------------------------------------------------------------
part_roughcut() {
  say "== roughcut (#27)"
  local rev names=() n line sha size url part total=0 free
  rev=$(locked whisper-large-v3 | cut -f1) || { echo "$LOCK has no whisper-large-v3 line: stopping."; exit 1; }
  [[ "$rev" =~ ^[0-9a-f]{40}$ ]] || { echo "The model revision in $LOCK isn't a commit hash: stopping."; exit 1; }
  mapfile -t names < <(awk -F'\t' '$1 ~ /^whisper-large-v3\// { sub(/^whisper-large-v3\//, "", $1); print $1 }' "$LOCK")
  names+=(model.bin)
  for n in "${names[@]}"; do
    line=$(if [ "$n" = model.bin ]; then locked whisper-large-v3; else locked "whisper-large-v3/$n"; fi)
    sha=$(cut -f2 <<<"$line"); size=$(cut -f3 <<<"$line" | grep -oE '[0-9]+ bytes' | cut -d' ' -f1)
    [[ "$sha" =~ ^[0-9a-f]{64}$ && -n "$size" ]] || { echo "$LOCK has no SHA-256 and size for $n: stopping."; exit 1; }
    total=$((total + size))
  done
  free=$(df -B1 --output=avail "$(dirname "$TOOLS")" | tail -1 | tr -d ' ')
  if [ "$free" -lt $((total + (2 << 30))) ]; then
    echo "$(dirname "$TOOLS") has $((free >> 20)) MB free; the model ($((total >> 20)) MB) and the venv need $(((total >> 20) + 2048)) MB. Stopping."; exit 1
  fi
  build_venv "$RC_VENV" "$RC_LOCK" "faster-whisper on CPU"
  if [ "$DRY" = 0 ]; then
    CUDA_VISIBLE_DEVICES='' "$RC_VENV/bin/python" -I -c 'import faster_whisper, ctranslate2
print("  faster-whisper", faster_whisper.__version__, "ctranslate2", ctranslate2.__version__, "CUDA devices seen:", ctranslate2.get_cuda_device_count())'
  fi

  # The model: each file at the pinned revision, its SHA-256 checked against the lock before it
  # goes in. A partial download resumes on a rerun.
  part=$MODELS/.faster-whisper-large-v3.partial
  local fetch=()
  for n in "${names[@]}"; do
    line=$(if [ "$n" = model.bin ]; then locked whisper-large-v3; else locked "whisper-large-v3/$n"; fi)
    sha=$(cut -f2 <<<"$line")
    if [ -f "$MODEL_DIR/$n" ] && [ ! -L "$MODEL_DIR/$n" ] && [ "$(sha256sum "$MODEL_DIR/$n" | cut -d' ' -f1)" = "$sha" ]; then continue; fi
    fetch+=("$n")
  done
  if [ "${#fetch[@]}" = 0 ]; then say "  keep: $MODEL_DIR (every file matches the lock, revision $rev)"
  elif [ "$DRY" = 1 ]; then
    say "would: download ${fetch[*]} from https://huggingface.co/$MODEL_REPO at $rev ($((total >> 20)) MB in all), check each SHA-256 against $LOCK, then install them in $MODEL_DIR (root, read-only for others)"
  else
    install -d -o root -g root -m 700 "$MODELS" "$part"
    chmod 755 "$MODELS"
    for n in "${fetch[@]}"; do
      line=$(if [ "$n" = model.bin ]; then locked whisper-large-v3; else locked "whisper-large-v3/$n"; fi)
      sha=$(cut -f2 <<<"$line"); size=$(cut -f3 <<<"$line" | grep -oE '[0-9]+ bytes' | cut -d' ' -f1)
      url="https://huggingface.co/$MODEL_REPO/resolve/$rev/$n"
      [ -f "$part/$n" ] && [ "$(stat -c %s "$part/$n")" -gt "$size" ] && rm -f "$part/$n"
      if [ ! -f "$part/$n" ] || [ "$(stat -c %s "$part/$n")" -lt "$size" ]; then
        say "  downloading $n ($((size >> 20)) MB)"
        curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --tlsv1.2 \
          --retry 3 --retry-delay 5 --continue-at - -o "$part/$n" "$url"
      fi
      got=$(sha256sum "$part/$n" | cut -d' ' -f1)
      if [ "$got" != "$sha" ]; then
        rm -f "$part/$n"
        echo "$n: SHA-256 $got, but the lock says $sha. Removed it; stopping. Nothing was installed."; exit 1
      fi
      say "  $n: SHA-256 matches the lock"
    done
    install -d -o root -g root -m 755 "$MODEL_DIR"
    for n in "${fetch[@]}"; do chmod 644 "$part/$n"; chown root:root "$part/$n"; mv -f "$part/$n" "$MODEL_DIR/$n"; done
    printf '%s %s\n' "$MODEL_REPO" "$rev" > "$MODEL_DIR/REVISION"; chmod 644 "$MODEL_DIR/REVISION"
    rmdir "$part"
    sync
  fi
  wrapper "$RC_VENV/bin/jorah-roughcut" \
    "# The rough cut on the CPU, offline, with the pinned large-v3 model (docs/runbooks/video-roughcut.md)." \
    "export HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 CUDA_VISIBLE_DEVICES=" \
    "exec $RC_VENV/bin/python -I $SRC/services/jorah-roughcut/bin/jorah-roughcut \"\$@\""
  if [ "$DRY" = 0 ]; then
    say "  loading the model as jorah-media (CPU, about a minute)"
    runuser -u jorah-media -- env HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 CUDA_VISIBLE_DEVICES= \
      "$RC_VENV/bin/python" -I -c 'import sys
from faster_whisper import WhisperModel
m = WhisperModel(sys.argv[1], device="cpu", compute_type="int8", local_files_only=True)
print("  model loads offline: device", getattr(m.model, "device", "?"), "compute", getattr(m.model, "compute_type", "?"))' "$MODEL_DIR"
    runuser -u jorah-media -- "$RC_VENV/bin/jorah-roughcut" --help >/dev/null && say "  $RC_VENV/bin/jorah-roughcut --help: ok"
    done_ "roughcut: $RC_VENV and the model at $rev; CLI $RC_VENV/bin/jorah-roughcut"
  else
    done_ "roughcut: dry run"
  fi
}

# ---- graphics (#28) ------------------------------------------------------------------------------
# Cards and thumbnails with Pillow and numpy from Ubuntu's archive (no pip, no new wheels), and the
# fonts the cards are designed for. Its own block and its own apt record, apart from leakgate's.
part_graphics() {
  say "== graphics (#28)"
  local missing=() p bin=$GFX_DIR/bin/jorah-graphics gtmp
  for p in "${GFX_APT[@]}"; do installed_packages | grep -qx "$p" || missing+=("$p"); done
  if [ "${#missing[@]}" = 0 ]; then say "  keep: ${GFX_APT[*]} (installed)"
  elif [ "$DRY" = 1 ]; then
    say "would: apt-get install --no-install-recommends ${missing[*]}"
    apt-get -s install --no-install-recommends "${missing[@]}" > "$tmp/apt-sim-gfx" 2>&1 \
      || { tail -3 "$tmp/apt-sim-gfx"; echo "apt can't install ${missing[*]} (see above): stopping."; exit 1; }
    awk '$1 == "Inst" { n++; l = l " " $2 } END { print "  apt simulation: " n+0 " packages:" l }' "$tmp/apt-sim-gfx"
  else
    installed_packages > "$tmp/apt-before-gfx"
    apt-get -qq update
    apt-get install -y --no-install-recommends "${missing[@]}"
    install -d -o root -g root -m 755 "$STATE"
    { [ -f "$STATE/apt-added-graphics.txt" ] && cat "$STATE/apt-added-graphics.txt"; comm -13 "$tmp/apt-before-gfx" <(installed_packages); } | sort -u > "$STATE/apt-added-graphics.txt.new"
    mv "$STATE/apt-added-graphics.txt.new" "$STATE/apt-added-graphics.txt"
    say "  apt: $(wc -l < "$STATE/apt-added-graphics.txt") packages added for graphics (kept for --undo)"
  fi
  do_ install -d -o root -g root -m 755 "$GFX_DIR" "$GFX_DIR/bin"
  wrapper "$bin" \
    "# Cards and thumbnails (docs/runbooks/video-roughcut.md). Offline; system Python, isolated." \
    "exec /usr/bin/python3 -I $SRC/services/jorah-media/graphics/bin/jorah-graphics \"\$@\""
  if [ "$DRY" = 1 ]; then done_ "graphics: dry run"; return 0; fi
  runuser -u jorah-media -- /usr/bin/python3 -I -c 'import PIL, numpy; print("  Pillow", PIL.__version__, "numpy", numpy.__version__)'
  # The fonts the cards are drawn with: a fallback (DejaVu, Arial) or Pillow's bitmap default stops it.
  runuser -u jorah-media -- /usr/bin/python3 -I -c 'import sys
sys.path.insert(0, sys.argv[1])
from jorah_graphics.prims import fonts_used
used = fonts_used()
print("  fonts:", ", ".join(f"{k} {v}" for k, v in sorted(used.items())))
bad = {k: v for k, v in used.items() if not v.startswith(("OpenSans-", "UbuntuMono-"))}
sys.exit(f"graphics: fallback fonts {bad}: stopping." if bad else 0)' "$SRC/services/jorah-media/graphics"
  say "  fingerprint $(runuser -u jorah-media -- "$bin" fingerprint | cut -c1-16)…"
  gtmp=$(runuser -u jorah-media -- mktemp -d)
  printf '%s' '{"width":640,"height":360,"fps":30,"duration":1,"background":"studio","footer":[],"overlays":[{"type":"number_card","start":0,"end":1,"figure":"28","caption":"install check"}]}' \
    | runuser -u jorah-media -- tee "$gtmp/spec.json" >/dev/null
  if runuser -u jorah-media -- "$bin" render "$gtmp/spec.json" -o "$gtmp/card.mp4" --encoder libx264 >/dev/null \
     && [ -s "$gtmp/card.mp4" ]; then
    say "  a 1 s number card rendered through ffmpeg as jorah-media: ok"
    rm -rf "$gtmp"
  else
    rm -rf "$gtmp"; echo "graphics: the test card did not render: stopping."; exit 1
  fi
  done_ "graphics: $bin (Pillow, numpy, Open Sans, Ubuntu Mono); rough cuts can carry overlays"
}

# ---- youtube (#31) --------------------------------------------------------------------------------
part_youtube() {
  say "== youtube (#31)"
  build_venv "$YT_VENV" "$YT_LOCK" "read-only YouTube APIs"
  wrapper "$YT_VENV/bin/jorah-youtube" \
    "# Jorah's read-only YouTube CLI (docs/runbooks/youtube.md)." \
    "exec $YT_VENV/bin/python -I $SRC/services/jorah-youtube/bin/jorah-youtube \"\$@\""
  if [ -d "$ROOT/outbox" ]; then say "  keep: $ROOT/outbox ($(owner_mode "$ROOT/outbox"))"
  else do_ install -d -o jorah -g jorah -m 755 "$ROOT/outbox"; fi
  if [ "$DRY" = 0 ]; then
    "$YT_VENV/bin/python" -I -c 'import googleapiclient, google.auth, google_auth_oauthlib
from importlib.metadata import version   # googleapiclient has no __version__
print("  google-api-python-client", version("google-api-python-client"), "google-auth", version("google-auth"))'
    runuser -u jorah -- "$YT_VENV/bin/jorah-youtube" --help >/dev/null && say "  $YT_VENV/bin/jorah-youtube --help as jorah: ok"
    done_ "youtube: $YT_VENV and the CLI; outbox $ROOT/outbox. Not done: the Gateway plugin and restart"
  else
    done_ "youtube: dry run"
  fi
}

# ---- timer (#34) ----------------------------------------------------------------------------------
part_timer() {
  say "== timer (#34)"
  verify_unit "$SNAP.service"; verify_unit "$SNAP.timer"
  local u
  for u in "$SNAP.service" "$SNAP.timer"; do
    if cmp -s "$SRC/deploy/$u" "/etc/systemd/system/$u"; then say "  keep: /etc/systemd/system/$u"
    else do_ install -o root -g root -m 644 "$SRC/deploy/$u" "/etc/systemd/system/$u"; fi
  done
  do_ systemctl daemon-reload
  [ "$DRY" = 1 ] || systemd-analyze verify "/etc/systemd/system/$SNAP.service" "/etc/systemd/system/$SNAP.timer"
  if [ "$ENABLE_TIMER" = 0 ]; then
    if systemctl is-enabled -q "$SNAP.timer" 2>/dev/null; then done_ "timer: units current; the timer stays enabled"
    else done_ "timer: units installed, not enabled (needs Adam's YouTube sign-in, then --only timer --enable-youtube-timer)"; fi
    return 0
  fi
  # Only whether the sign-in file exists; it isn't read here.
  if [ ! -f "$YT_TOKEN" ] || [ -L "$YT_TOKEN" ]; then
    echo "No YouTube sign-in at $YT_TOKEN: the timer stays off. Sign in first (docs/runbooks/youtube.md), then rerun with --only timer --enable-youtube-timer."
    exit 1
  fi
  if [ "$DRY" = 1 ]; then
    say "would: make $YT_STORE_DIR (jorah 700), run $SNAP.service once, and enable --now $SNAP.timer if it succeeds"
    done_ "timer: dry run"
    return 0
  fi
  runuser -u jorah -- mkdir -p -m 700 "$YT_STORE_DIR"
  say "  one snapshot now"
  if ! systemctl start "$SNAP.service"; then
    journalctl -u "$SNAP.service" -n 5 --no-pager -o cat || true
    echo "The snapshot failed: the timer stays off."; exit 1
  fi
  journalctl -u "$SNAP.service" -n 1 --no-pager -o cat || true
  systemctl enable --now "$SNAP.timer"
  systemctl list-timers "$SNAP.timer" --no-pager | head -3
  done_ "timer: one snapshot ran, the daily timer is on"
}

# ---- worker (#26) ---------------------------------------------------------------------------------
part_worker() {
  say "== worker (#26)"
  verify_unit "$WORKER_UNIT"
  if [ -L "$ROOT/renders" ] || [ -L "$ROOT/requests" ]; then echo "$ROOT/renders or requests is a link: stopping."; exit 1; fi
  if [ -d "$ROOT/renders" ]; then say "  keep: $ROOT/renders ($(owner_mode "$ROOT/renders"))"
  else do_ install -d -o jorah-media -g jorah-media -m 755 "$ROOT/renders"; fi
  if [ -d "$ROOT/requests" ]; then say "  keep: $ROOT/requests ($(owner_mode "$ROOT/requests"))"
  else do_ install -d -o jorah -g jorah -m 755 "$ROOT/requests"; fi
  if [ "$DRY" = 1 ]; then
    systemctl is-active -q "$WORKER_UNIT" && say "  $WORKER_UNIT is already running"
    say "would: install $WORKER_UNIT, daemon-reload, verify, enable --now; then expect $ROOT/state/worker.json with a heartbeat within 60 s (after its GPU check)"
    done_ "worker: dry run"
    return 0
  fi
  install -o root -g root -m 644 "$SRC/deploy/$WORKER_UNIT" "/etc/systemd/system/$WORKER_UNIT"
  systemctl daemon-reload
  systemd-analyze verify "/etc/systemd/system/$WORKER_UNIT"
  systemctl enable "$WORKER_UNIT"
  local ok=0 t0
  t0=$(date +%s)   # a heartbeat from before this restart doesn't count
  systemctl restart "$WORKER_UNIT"
  for _ in $(seq 1 60); do
    if runuser -u jorah-media -- /usr/bin/python3 -I "$WORKER_BIN" status --json 2>/dev/null \
        | /usr/bin/python3 -I -c 'import json, sys, datetime as dt
h = (json.load(sys.stdin).get("worker") or {}).get("heartbeat_at")
sys.exit(0 if h and dt.datetime.fromisoformat(h.replace("Z", "+00:00")).timestamp() >= float(sys.argv[1]) - 1 else 1)' "$t0"; then
      ok=1; break
    fi
    sleep 1
  done
  systemctl is-active "$WORKER_UNIT" | sed 's/^/  /'
  if [ "$ok" != 1 ]; then
    journalctl -u "$WORKER_UNIT" -n 8 --no-pager -o cat || true
    echo "The worker wrote no heartbeat in 60 s: stopping the service."
    systemctl disable --now "$WORKER_UNIT"; exit 1
  fi
  say "  heartbeat in $ROOT/state/worker.json: ok"
  done_ "worker: running as jorah-media; renders in $ROOT/renders, Jorah's cuts in $ROOT/requests. Not done: the jorah-video Gateway plugin"
}

for p in $PARTS; do
  case "$p" in
    studiod) part_studiod ;; leakgate) part_leakgate ;; roughcut) part_roughcut ;;
    graphics) part_graphics ;; youtube) part_youtube ;; timer) part_timer ;;
    worker) part_worker ;;
  esac
done

# ---- summary --------------------------------------------------------------------------------------
say ""
say "Summary$([ "$DRY" = 1 ] && echo ' (dry run: nothing written)'):"
for s in "${SUMMARY[@]}"; do say "  - $s"; done
say ""
say "Next, for Adam:"
if want studiod; then
  say "  * Studio on the tailnet, in a Windows terminal (docs/runbooks/video-studio.md step 3):"
  say "      tailscale serve --bg --yes --https=43241 http://127.0.0.1:43240"
  say "      tailscale serve status      (expect :43241 proxying http://127.0.0.1:43240, tailnet only)"
  say "      tailscale funnel status     (expect nothing for 43241; if Funnel is on, undo)"
  say "    Then the token into the HUD, read in a Terminal attached to no agent:"
  say "      sudo cat $TOKEN"
fi
if want leakgate; then
  say "  * Fill the leak gate's denylist, in a Terminal attached to no agent:"
  say "      sudoedit $DENY"
  say "    Format and made-up examples: services/jorah-leakgate/denylist.example.txt"
fi
if want youtube; then
  say "  * YouTube sign-in as jorah, in a Terminal attached to no agent (docs/runbooks/youtube.md):"
  say "      $YT_VENV/bin/jorah-youtube sign-in --client-secrets /home/jorah/client.json"
  say "    The Gateway plugin and its restart are a separate step with their own yes."
fi
if want timer && [ "$ENABLE_TIMER" = 0 ]; then
  say "  * After the sign-in, the daily snapshot:"
  say "      wsl -d jorah -u root -- bash $SRC/scripts/pc/install-video-tools.sh --only timer --enable-youtube-timer"
fi
if want worker; then
  say "  * The media worker's GPU check (NVENC for the 4K encode, CUDA for the transcript):"
  say "      sudo -u jorah-media /usr/bin/python3 -I $WORKER_BIN probe"
  say "    The jorah-video Gateway plugin (video_status, video_transcript, video_select) is a separate step with its own yes."
fi
[ "$DRY" = 1 ] && say "Dry run: nothing written."
exit 0
