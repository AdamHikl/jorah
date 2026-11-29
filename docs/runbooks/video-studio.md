# Runbook: HUD Studio mode and its PC endpoint (#30)

Contract: `docs/contracts/jorah-studio-v1.md`. Server: `services/jorah-studiod`. Unit:
`deploy/jorah-studiod.service`. Client: Studio mode in the HUD's main
window (the top bar's ◧ STUDIO toggle).

**Status: source and unit tests only. Nothing below has been run on the PC.** The install script
(`scripts/pc/install-video-tools.sh`) has Adam's yes of 2026-11-29; Adam runs it, and every
Tailscale command. Adam runs the token step in a separate Terminal attached to
no agent.

## 0. Try it on the Mac with no PC (demo data)

```bash
just mac-hud-demo
```

Then click **◧ STUDIO** in the HUD's top bar (or Window ▸ Studio…, or the menu bar icon ▸
Studio…: both switch the main window to Studio and bring it to the front). Expected:

- The top bar stays, with ◧ STUDIO highlighted; everything below it is Studio. There is no second
  window. Click ◧ STUDIO again to get the conversation back.

- Left: the project list grouped by video, with intake labels (ready, ask with its question, and
  one unknown), free space, and a cut status per take.
- Middle: the script (or "unknown" when no teleprompter script matches), then the phrases with a
  tick for kept, a cross for cut, a grey question mark for unknown, and a time code per phrase.
  Unticking a phrase in the demo shows "demo: not saved".
- Right: the clip picker, each clip with its colour as the intake read it (`c01 · colour hlg`;
  `unknown` when take.json has none, never an assumed Apple Log), an empty player (no proxies in the demo), notes, the gates with any
  leak hits, and the pack's three titles, description and tags with Copy buttons.
- Nothing says "approve". Approvals stay cards.

## 1. Install the endpoint and make the token (Adam runs the script)

Adam said yes on 2026-11-29. The intake must be installed first (`scripts/pc/install-ingestd.sh`
makes `jorah-media`, `/srv/jorah-media` and `/etc/jorah-media`); the script refuses without them.

From the repo on the Mac, copy the reviewed files to the PC:

```bash
scripts/pc/deploy_reviewed.py deploy services/jorah-studiod deploy/jorah-studiod.service scripts/pc/install-video-tools.sh
```

Then on the PC, in a Terminal attached to no agent (the `sudo` prompt is Adam's). Preview first:

```bash
sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only studiod --dry-run
```

Expected: `would:` lines for `/srv/jorah-media/projects`, the token, the unit and `enable`, and
`Dry run: nothing written.` at the end. Then:

```bash
sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only studiod
```

What it does:

- Makes `/etc/jorah-media/studiod.token` only if it's absent: 43 random characters, owned
  `jorah-media:jorah-media`, mode `0600`. It never prints or reads the token; an existing one is
  checked by owner, mode and size only.
- Installs `deploy/jorah-studiod.service`, checks it with `systemd-analyze verify`, and enables it.
  The unit runs as `jorah-media`, binds `127.0.0.1:43240`, may read `/srv/jorah-media` and write
  only `/srv/jorah-media/projects`, and is denied every address but localhost.
- Checks that `curl` without the token gets `401`. Any other answer shows the journal, disables the
  unit and stops.

Expected: `studiod: running on 127.0.0.1:43240, token at /etc/jorah-media/studiod.token` in the
summary, then `Next, for Adam:` with the Tailscale lines for step 3.

To copy the token into the HUD (step 4), read it in that same Terminal:

```bash
sudo cat /etc/jorah-media/studiod.token
```

Never paste it into a chat, an issue, a file in the repo or an environment variable.

## 3. Put it on the tailnet (PREVIEW ONLY: needs Adam's yes)

Serve runs on Windows Tailscale and reaches the distro's loopback (mirrored networking). The Serve
port must differ from the port the service binds. In a Windows terminal:

```bash
tailscale serve --bg --yes --https=43241 http://127.0.0.1:43240
```

Check, before using it:

```bash
tailscale serve status
```

```bash
tailscale funnel status
```

Expected: `https://<pc>.<tailnet>.ts.net:43241` proxies to `http://127.0.0.1:43240`, marked
tailnet only. Funnel shows nothing for 43241. If Funnel is on for it, stop and undo.

Undo:

```bash
tailscale serve --https=43241 off
```

Firewall (answered 2026-11-29): no change is needed. `deploy/jorah-firewall.nft` has only an
output chain, and it accepts every socket not owned by uid 1000 (`jorah`); studiod runs as
`jorah-media` (uid 1104), so its replies pass. Inbound traffic to the distro isn't filtered. The
Gateway (43181) and voice (43210) Serve routes reach the distro's loopback the same way. (pcstats on
43230 runs on Windows itself, so it was not the right comparison.)

## 4. Connect the HUD (needs the HUD installed with Studio: `just mac-hud-install`, Adam's yes)

1. Click ◧ STUDIO in the top bar, then open Connection at the top left.
2. Address: `https://<pc>.<tailnet>.ts.net:43241` (no path).
3. Token: paste it into the token field, then Save. It goes into the Keychain, not a file.
4. Refresh.

Expected:

- The project list shows the PC's takes. If the intake hasn't written its status, the list says
  "intake: unknown (reason)", not empty.
- Pick a take with a rough cut: phrases appear with Jorah's selection. Click a time code: the
  proxy plays from that phrase.
- Untick a kept phrase: the header shows "saving…", then "saved to overrides.json; the next rough cut keeps it". On the PC,
  `projects/<slug>/edit/overrides.json` lists that phrase in `cut_phrases`. Tick it back: the file
  no longer lists it.
- Add a note at the player's current time: it appears in Notes with its time code, and in
  `projects/<slug>/edit/notes.json`.
- Gates and the pack show "unknown (…)" until the rough cut, the leak gate and the pack exist.
- A wrong token shows "the PC refused the studio token (401)".

## Undo everything

```bash
tailscale serve --https=43241 off
```

```bash
sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only studiod --undo
```

It disables and removes the unit and keeps the token and `projects/`. Then, in the HUD, ◧ STUDIO ▸ Connection ▸ Forget.
