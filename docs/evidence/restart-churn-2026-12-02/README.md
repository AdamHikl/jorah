# Deploy: ACP follow-ups, dependency fetches, fewer Gateway restarts (2026-12-02)

Adam's yes: "Yes, steps 1-3" (deploy and one idle restart; recycle units; backup unit).
Commits: ee55425 (guard), bdfbd2a (agentmemory retirement source, recycle `--if-needed`).

## 1. Deploy and one restart

- `scripts/pc/deploy_reviewed.py deploy` from bdfbd2a: 43 files deployed and recorded.
  The advisory line said: `gateway: restart (once ...) for plugin jorah-guard, plugin jorah-guard (matrix)`.
- Live `/opt/jorah/config/permission-matrix.json` sha256 prefix `b7f29a88f178a5c4` (was `a8a103791b43a184`, 391917d's).
  This also made f35b778's matrix lines live (#26 `video_status`, `video_select`, `video_transcript`).
  The jorah-video plugin is not loaded, so these names have no effect yet.
- Modes: `gateway-recycle.sh` and `agentmemory-retire.sh` 755 root; matrix and guard files 644 root.
- `systemctl start jorah-gateway-recycle.service` at about 12:15 CET: "try 1: idle, restarting", "ready after 30 s".
  It finished with Result=success. The Gateway has been active since 12:15:58.
- Gateway log after the restart: `jorah-guard: matrix loaded; state ok`, and 17 plugins listening.

## 2. Recycle units

- `install-gateway-recycle.sh --dry-run` said "--if-needed would skip (groups=1, mem=3197 MB)".
- After the install, the timer has `Unit=jorah-gateway-recycle-auto.service`, with the next run Wed 2026-12-02 14:20 CET.

## 3. Backup unit

- The old unit file was kept as `/etc/systemd/system/jorah-backup.service.pre-agentmemory-retire`.
- `systemctl show jorah-backup.service -p ExecStartPost` lists 2 commands: the plugin-state tar and the 14-day prune.
  The agentmemory tar is gone.

## Tiers

- Reached: source, tests (520), install, Gateway launch with plugins loaded.
- Open:
  - The first timer run deciding "below threshold … skipping" (14:20).
  - The next nightly backup.
  - A live chat test of `sessions_send` to Jorah's own coding job.
- Not done (each needs its own yes):
  - `agentmemory-retire.sh --apply`, which Adam runs.
  - The firewall reload.
  - The HUD rebuild.
  - Deleting the agentmemory folders and unit file.
