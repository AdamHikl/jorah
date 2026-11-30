# #31: the jorah-youtube Gateway plugin, live on the PC (2026-11-30)

Tier reached: **install** (plugin loaded by the live Gateway, tools on main's list, guard matrix
loaded). Open: signed-in use through Jorah's main chat (Adam's test, below), then the final test
pass.

Earlier the same day: Adam's Google sign-in (read-only scopes), `channel` and `reporting-check`
ok, and the daily snapshot timer installed and enabled (first snapshot ok).

## Order and approvals

- Adam's yes to the install as previewed: "Yes, after Rooms". Adam then chose "Rooms first"; the
  #37 rooms session reported the live Gateway free at 22:30 (restarted, healthy, matrix loaded).
- Install allowlist: `/etc/jorah/install-allowlist.json` got one entry, `jorah-youtube`,
  `plugin`, `local-path`, note "Adam's yes, 2026-11-30". Adam's own edit hadn't saved (the file
  was unchanged since 2026-11-20), and Adam asked the build session to add it ("can you add it?").
  It was added as root, root:root 644 kept, backup `install-allowlist.json.pre-youtube`.

## Steps (from main at 91a9d0c)

1. `scripts/pc/deploy_reviewed.py deploy plugins/jorah-youtube config/permission-matrix.json`:
   7 files deployed and recorded.
2. As root: config backup `openclaw.json.pre-youtube` (cp -p, never read).
3. Patches built from the live lists, as `install-phone.sh` does: `plugins.allow` 16 -> 17
   (+ `jorah-youtube`); main's `tools.sandbox.tools.alsoAllow` 42 -> 49 (+ the seven `youtube_*`
   tools). Both dry runs: `Dry run successful: 1 update(s) validated`.
4. `openclaw plugins install --link /opt/jorah/plugins/jorah-youtube --force --accept-capabilities`:
   `Linked plugin path`, `Applied in Gateway generation 3`. Both patches applied.
5. `gateway-recycle.sh --dry-run`: `idle: would restart`. Then
   `systemctl start jorah-gateway-recycle.service`: `ready after 15 s`.

## Checks after the restart

- Gateway log: `jorah-guard: matrix loaded; state ok`, and `http server listening (17 plugins: ...
  jorah-youtube ...)`.
- `plugins list`: `Jorah YouTube | jorah-youtube | enabled | /opt/jorah/plugins/jorah-youtube`.
- `security audit`: `Summary: 0 critical · 5 warn · 2 info`.
- `plugins.allow`: 17 entries, includes `jorah-youtube`. Main's alsoAllow: 49, with all seven
  `youtube_*` tools.
- Live `permission-matrix.json`: `taintRead` has the six read tools; `localWrite` has
  `youtube_pack`.

## Undo

As root on the PC, restore `/home/jorah/.openclaw-jorah/openclaw.json.pre-youtube` over
`openclaw.json` (owner jorah, mode 600), then
`systemctl start jorah-gateway-recycle.service`. The allowlist backup is
`/etc/jorah/install-allowlist.json.pre-youtube`.

## Adam's test (signed-in use)

In the HUD's main conversation (agent:main:main), ask: "How is my channel doing?" Expected: Jorah
calls `youtube_channel` (and maybe `youtube_videos`) and answers with the channel's title,
subscriber count and video count matching YouTube Studio. A failed read shows as unknown, never 0.
