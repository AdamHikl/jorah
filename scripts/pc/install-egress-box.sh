#!/usr/bin/env bash
# Installs the coding jobs' egress proxy (ADR 0018, issue #40): the root half of "coding jobs get an
# open internet box". Run as root, in a Terminal attached to no agent, after /opt/jorah holds the
# reviewed commit:
#   ssh -t -i ~/.ssh/jorah-pc-setup -o IdentitiesOnly=yes adamh@100.115.240.14 wsl -d jorah -u root -- bash /opt/jorah/scripts/pc/install-egress-box.sh --dry-run
# What it does, in order:
#   1. user jorah-egress (uid 1105), no login, no home;
#   2. the firewall (deploy/jorah-firewall.nft): jorah-egress may reach DNS and public hosts on tcp
#      80/443 and udp 443 only, never loopback, the LAN, the tailnet or Windows; jorah (uid 1000) may
#      reach the proxy on 127.0.0.1:43232. The old file stays as /etc/nftables.conf.pre-egress;
#   3. jorah-egress-proxy.service (services/jorah-egress-proxy/proxy.mjs as jorah-egress), started;
#   4. checks: a public page through the proxy answers, loopback through it is refused, and
#      jorah-egress itself can't reach the Gateway's port.
# Nothing in OpenClaw changes and the Gateway isn't restarted. Jobs keep their current settings
# until the second, non-sudo step (scripts/pc/apply-egress-box.sh as jorah).
#   --dry-run  checks the firewall file with nft -c, shows the firewall diff and what it would do.
#   --undo     stops and removes the service and restores /etc/nftables.conf.pre-egress. The user
#              stays (harmless: no login, no home). Run apply-egress-box.sh --undo as jorah first.
set -euo pipefail

MODE=install
DRY=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    --undo) MODE=undo ;;
    -h|--help) awk 'NR > 1 && /^#/ {print; next} NR > 1 {exit}' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (see --help)"; exit 2 ;;
  esac
done
[ "$(id -u)" = 0 ] || { echo "Run this as root."; exit 3; }

SRC=/opt/jorah
UID_EGRESS=1105
PORT=43232
UNIT=jorah-egress-proxy.service
NFT=/etc/nftables.conf
BACKUP=/etc/nftables.conf.pre-egress

reload_firewall() {
  # Not `systemctl restart nftables`: the Gateway Requires= it, so that restarts the Gateway too.
  nft -f "$NFT"
  systemctl restart jorah-firewall-ports.service
}

if [ "$MODE" = undo ]; then
  if [ "$DRY" = 1 ]; then
    echo "Would stop and disable $UNIT, remove /etc/systemd/system/$UNIT, and restore $BACKUP to $NFT ($( [ -f "$BACKUP" ] && echo present || echo 'missing: the firewall would stay as it is'))."
    exit 0
  fi
  systemctl disable --now "$UNIT" 2>/dev/null || true
  rm -f "/etc/systemd/system/$UNIT"
  systemctl daemon-reload
  if [ -f "$BACKUP" ]; then cp -p "$BACKUP" "$NFT"; reload_firewall; echo "firewall restored from $BACKUP"; fi
  echo "Egress proxy off. User jorah-egress stays. Jobs on the new settings now have no network at all (fail closed)."
  exit 0
fi

for f in services/jorah-egress-proxy/proxy.mjs deploy/jorah-egress-proxy.service deploy/jorah-firewall.nft; do
  [ -f "$SRC/$f" ] || { echo "Missing $SRC/$f: deploy the reviewed commit to $SRC first."; exit 1; }
  [ "$(stat -c %U "$SRC/$f")" = root ] || { echo "$SRC/$f isn't root-owned."; exit 1; }
done
[ -x /usr/local/bin/node ] || { echo "node is missing at /usr/local/bin/node (the unit runs it from there)."; exit 1; }
if have=$(id -u jorah-egress 2>/dev/null); then
  [ "$have" = "$UID_EGRESS" ] || { echo "jorah-egress exists with uid $have, not $UID_EGRESS: stopping."; exit 1; }
elif getent passwd "$UID_EGRESS" >/dev/null; then
  echo "uid $UID_EGRESS is taken by $(getent passwd "$UID_EGRESS" | cut -d: -f1): stopping."; exit 1
fi
if ss -Hltn "sport = :$PORT" | grep -q . && ! systemctl is-active --quiet "$UNIT"; then
  echo "Something already listens on port $PORT: stopping."; ss -Hltnp "sport = :$PORT"; exit 1
fi

if [ "$DRY" = 1 ]; then
  nft -c -f "$SRC/deploy/jorah-firewall.nft" && echo "firewall file: valid (nft -c)"
  diff <(grep -v '^\s*#' "$NFT") <(grep -v '^\s*#' "$SRC/deploy/jorah-firewall.nft") || true
  echo "Would create user jorah-egress ($UID_EGRESS) unless present, load the firewall above (keeping $BACKUP),"
  echo "install and start $UNIT on 127.0.0.1:$PORT, then check it. Nothing in OpenClaw, no Gateway restart."
  echo "Dry run only: nothing written."
  exit 0
fi

# 1. The user.
id jorah-egress >/dev/null 2>&1 || useradd --system --uid "$UID_EGRESS" --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin jorah-egress
# 2. The firewall (the old file is kept for undo, once).
[ -f "$BACKUP" ] || cp -p "$NFT" "$BACKUP"
cp "$SRC/deploy/jorah-firewall.nft" "$NFT"
reload_firewall
echo "firewall: $(nft list chain inet jorah_out output | grep -c "skuid $UID_EGRESS") jorah-egress rules loaded"
# 3. The service.
install -m 644 "$SRC/deploy/$UNIT" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now "$UNIT"
systemctl restart "$UNIT" # picks up a newer proxy.mjs on a re-run
for _ in $(seq 1 20); do ss -Hltn "sport = :$PORT" | grep -q . && break; sleep 0.5; done
echo "service: $(systemctl is-active "$UNIT"), listening: $(ss -Hltn "sport = :$PORT" | awk '{print $4}' | paste -sd' ')"

# 4. Checks. Expected: 200, 403, refused.
pub=$(runuser -u jorah -- curl -sS -o /dev/null -w '%{http_code}' --max-time 20 -x "http://127.0.0.1:$PORT" https://example.com/ 2>&1 || true)
loop=$(runuser -u jorah -- curl -sS -o /dev/null -w '%{http_code}' --max-time 10 -x "http://127.0.0.1:$PORT" http://127.0.0.1:43181/ 2>&1 || true)
own=$(runuser -u jorah-egress -- curl -sS -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:43181/ 2>&1 || true)
echo "check: public page through the proxy: $pub (expected 200)"
echo "check: Gateway port through the proxy: $loop (expected 403)"
echo "check: Gateway port straight from jorah-egress: ${own//$'\n'/ } (expected 000 and a refused or timed-out connection)"
ok=1
[ "$pub" = 200 ] || ok=0
[ "$loop" = 403 ] || ok=0
# curl prints its error before the code, so the code is matched at the end.
case "$own" in *000) ;; *) ok=0 ;; esac
if [ "$ok" = 1 ]; then
  echo "Egress proxy installed. Next, as jorah (not root): bash /opt/jorah/scripts/pc/apply-egress-box.sh --dry-run"
else
  echo "A check failed: don't run the apply step. Undo: bash $0 --undo"
  exit 1
fi
