# ADR 0019 layer 1 (live HUD settings): install and S2, 2026-12-06

Tier reached: **installed, launched, accepted live on Adam's Mac HUD** (signed in, Main conversation).
Private content removed: no conversation text beyond the test prompts, no account names, no
connection ids.

## Install (runbook step 1)

- Reviewed files deployed to `/opt/jorah` with `deploy_reviewed.py`; `install-hud.sh --dry-run`,
  then the real run (Adam, as root). Gateway restarted.
- **First result: failed closed.** The HUD's poll got `unknown method: jorah-hud.settings.get`
  every 60 s. Gateway log (trimmed):

      09:51:10 warn plugins jorah-hud: settings list refused, HUD settings are off: ENOENT: no such
        file or directory, open '/home/jorah/.openclaw-jorah/tmp/plugin-captures/<id>/captures/
        openclaw-plugin-build-<id>/package-0/config/hud-settings.json'
      09:51:16 info gateway/ws res ✗ jorah-hud.settings.get errorCode=INVALID_REQUEST
        errorMessage=unknown method: jorah-hud.settings.get

  Cause: OpenClaw 2026.11.6 loads a plugin from a copy under `~/.openclaw-<profile>/tmp/plugin-captures/`,
  so a path relative to the plugin file leaves the repo. The plugin then refuses its key list and,
  by design, registers neither the tool nor the Gateway method.
- **Fix:** 5f66884. `lib/repo-path.js` (identical in jorah-hud, jorah-proactive, jorah-phone) falls
  back to `/opt/jorah`; `config/pc/hud.patch.json5` names `listFile` outright. Deployed and applied
  live by Adam (`config patch`, then `systemctl restart openclaw-gateway`, back 10:21:46).

## S2 (HUD 894f60e, conversation agent:main:main)

| Time | Action | Result |
|---|---|---|
| 13:58 | "Set the PC stats interval in my HUD to 5 seconds." | Jorah called `hud_settings_set {pc_poll_seconds: 5}`; jorah-guard approval card (warning: the chat had read outside text). Adam: Allow once. PC state file `values: {pc_poll_seconds: 5}`, `updatedBy: jorah`. |
| 14:02 | PC panel | "As of" 14:02:00, then 14:02:05: follows within one settings poll. **Pass.** |
| 14:02 | "Test: set the HUD setting panel_glow to 3." | Jorah refused without a tool call, listed the real keys, changed nothing. **Pass** (agent level). |
| 14:03 | Adam: gear → HUD settings → PC stats every → 30 s | `hud.settings.local.pc_poll_seconds = 30`; "As of" 14:03:44, then 14:04:16 while the PC still says 5. **Adam's choice wins: pass.** |
| ~14:05 | Adam: gear → HUD settings → "Use Jorah's or the defaults again" | **Bug:** the item vanishes on hover and can't be clicked. Cleared with `defaults delete dev.jorah.hud hud.settings.local.pc_poll_seconds` and a HUD relaunch; "As of" 14:06:19, then 14:06:29 (back on Jorah's 5 s). Fixed in d070588. |
| 15:40 | HUD d070588: Adam sets 30 s, then "Use Jorah's or the defaults again" | Item stays and clicks; no `hud.settings.local.*` left; "As of" back on 5 s polls (15:41:20). **Pass.** |

Not covered live: the HUD ignoring an unknown key inside the PC's document, and the tool's own
refusal of an unknown key (Jorah didn't call it). Both have unit tests only.

State left: `pc_poll_seconds` is 5 (Jorah's, on the PC); no local override. Undo: ask Jorah to reset
it, or `install-hud.sh --undo`.
