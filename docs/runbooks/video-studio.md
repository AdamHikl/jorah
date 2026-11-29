# Runbook: HUD Studio mode and its PC endpoint (#30)

Contract: `docs/contracts/jorah-studio-v1.md`. Server: `services/jorah-studiod`. Unit:
`deploy/jorah-studiod.service`. Client: Studio mode in the HUD's main
window (the top bar's ◧ STUDIO toggle).

**Status: source and unit tests only. Nothing below has been run.** Every step on the PC and every
Tailscale change needs Adam's yes first. Adam runs the token step himself in a separate Terminal
attached to no agent.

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

## 1. Install the endpoint on the PC (needs Adam's yes)

Preview, from the repo on the Mac:

```bash
scripts/pc/deploy_reviewed.py deploy services/jorah-studiod deploy/jorah-studiod.service
```

Then on the PC, as Adam (the `sudo` prompts are his):

```bash
sudo install -m 0644 /opt/jorah/deploy/jorah-studiod.service /etc/systemd/system/jorah-studiod.service
```

```bash
sudo systemctl daemon-reload
```

The unit runs as `jorah-media`, binds `127.0.0.1:43240`, may read `/srv/jorah-media` and write
only `/srv/jorah-media/projects`, and is denied every address but localhost.

## 2. Make the token (Adam, in a separate Terminal attached to no agent)

On the PC:

```bash
sudo install -d -m 0750 -o jorah-media -g jorah-media /etc/jorah-media
```

```bash
sudo sh -c 'umask 077; python3 -c "import secrets; print(secrets.token_urlsafe(32))" > /etc/jorah-media/studiod.token; chown jorah-media:jorah-media /etc/jorah-media/studiod.token'
```

Then copy it once into the HUD (step 4) by reading it in that same Terminal. Never paste it into a
chat, an issue, a file in the repo or an environment variable.

```bash
sudo systemctl enable --now jorah-studiod
```

Expected: `systemctl status jorah-studiod` is active, and on the PC
`curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:43240/v1/projects` prints `401`
(no token).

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

Open question before this step: confirm that the distro firewall (`deploy/jorah-firewall.nft`)
lets the Windows side reach `127.0.0.1:43240` the way it does for pcstats on 43230.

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
sudo systemctl disable --now jorah-studiod
```

Then, in the HUD, ◧ STUDIO ▸ Connection ▸ Forget.
