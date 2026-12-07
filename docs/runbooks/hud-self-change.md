# Runbook: Jorah changes the HUD (ADR 0019)

Built in source on 2026-12-06. Every step needs Adam's yes, and Adam runs each `sudo`, SSH-as-root and
`defaults` command himself, in a Terminal attached to no agent.

Tiers (2026-12-06):
- **Layer 1 (live settings): live.** Installed on the PC, HUD installed and launched, S2 accepted in
  Main (`docs/evidence/adr-0019/layer1-s2.md`). The settings menu's "Use Jorah's or the defaults
  again" vanished on hover at 894f60e; fixed in d070588 (`HUDCore/GearMenu.swift`: the gear menu is an
  AppKit menu built at the click), installed and accepted by Adam the same day.
- **Layer 2 (code on a branch): live, without the runner** (2026-12-06). Jorah wrote HUD voice memos
  (PR #41) end to end: coding job, push, draft PR. Claude Code built, tested, reviewed, added the
  protected hook on Adam's sign-off, merged and installed it (`docs/evidence/adr-0019/layer2-voice-memo-pr41.md`).
  Needs: the `jorah` project in `~/.config/jorah-projects/projects.json` (added by hand) and D9
  (own-repo `jorah/hud-*` push from a marked chat is a card).
- **Layer 3 (Mac runner): deferred by Adam on 2026-12-06** until he needs it. The one-time setup in
  `docs/runbooks/ios-builds.md` stopped after A3 (`jorah-build` exists, first login done, preflight
  15 done); A4 (signing certificate) is next. Until then a Claude Code build session builds and tests
  every HUD branch.

## What exists

| Layer | Pieces |
|---|---|
| 1 Live settings | `plugins/jorah-hud` (`hud_settings_set`, Gateway method `jorah-hud.settings.get`), `config/hud-settings.json` (the closed key list), `config/pc/hud.patch.json5` (draft), `scripts/pc/install-hud.sh`; HUD side `HUDCore/HUDSettings.swift`, `HUDModel+Settings.swift`, `HUDCore/GearMenu.swift`, `Views/GearMenuButton.swift` |
| 2 Code on a branch | `workspace/skills/hud-brief`, `config/hud-protected-paths.json`, the D7 rule in `plugins/jorah-github` (`hudBranchesCardless`, default off); `HUDModel.swift` split into `+Approvals`, `+Power`, `+Gateway` |
| 3 Build and install | runner routes `hud-sync/build/test/preview/preview-read/stage` (`services/ios-runner/ios_runner/hud.py`, 2.3.0), sandbox `hud-sandbox.sb`, `scripts/mac/hud-signoff.sh`, tools `hud_build/test/preview/stage` in `plugins/jorah-ios`, `config/pc/hud-tools.patch.json5` (draft); HUD side update card (`HUDCore/HUDUpdate.swift`, `HUDModel+Update.swift`, `Views/UpdateCardView.swift`), `clients/mac-hud/scripts/hud-swap.sh`, snapshot export (`JORAH_HUD_SNAPSHOT`) |

The runner reads only its root-owned copy of the protected list,
`/Library/Application Support/Jorah/hud-protected-paths.json`, which `setup-jorah-build.sh`
installs from `config/hud-protected-paths.json`. A commit can't shrink its own list.

## Decisions still Adam's

- **D6:** the waived-gate text in ADR 0019, "Gates". Without it, don't apply step 3 below.
- **D7:** `hudBranchesCardless` in the jorah-github plugin config. Off: every HUD branch push shows a card.
- **D8:** `hud.branchCardless` in the Mac allowlist. Off: every branch build, test and preview shows a card.

## Steps, in order

### 1. Layer 1 on the PC (settings)

1. Deploy the reviewed commit to `/opt/jorah` as usual (`scripts/pc/deploy_reviewed.py`).
2. Dry run, as root:
   `ssh -t -i ~/.ssh/jorah-pc-setup -o IdentitiesOnly=yes adamh@100.115.240.14 wsl -d jorah -u root -- bash /opt/jorah/scripts/pc/install-hud.sh --dry-run`
   Expected: every check `ok`, the config change validates, nothing written.
3. The same without `--dry-run`. The Gateway restarts.
4. **S2:** from the Mac HUD, the PC panel follows a change Jorah makes ("set the PC stats interval to
   5 seconds"). Expected: the interval changes within one poll. An unknown key is ignored. Adam's own
   choice in the HUD's settings menu still wins.
   Undo: `install-hud.sh --undo`.
   **Done 2026-12-06**, after one fix: OpenClaw 2026.11.6 loads a plugin from a copy under
   `~/.openclaw-<profile>/tmp/plugin-captures/`, so a path relative to the plugin file missed the repo
   and jorah-hud failed closed (`unknown method: jorah-hud.settings.get`). 5f66884 falls back to
   `/opt/jorah` (`lib/repo-path.js` in jorah-hud, jorah-proactive, jorah-phone) and the patch names
   `listFile` outright. Any plugin reading a repo file by default must do the same.
   Test S2 in Main (`agent:main:main`): other conversations are sandboxed.

### 2. Mac runner (build, preview, stage)

0. **First:** `dscl . -read /Users/jorah-build UniqueID` must find the user and
   `/Users/jorah-build/src/jorah` must exist. If not, do `docs/runbooks/ios-builds.md` first
   (2026-12-06: neither existed).
1. Pull `main` on the Mac.
2. `sudo scripts/mac/setup-jorah-build.sh --install-runner`. It previews, then asks. Expected in its
   check output: `root:wheel -rw-r--r-- .../hud-protected-paths.json`.
3. `sudo scripts/mac/install-ios-allowlist.sh`. Installs the `hud` entry (repo `AdamHikl/jorah`,
   clone `/Users/jorah-build/src/jorah`, `branchCardless` false). The clone must exist there.
4. Log `jorah-build` out and back in, so the runner LaunchAgent restarts on 2.3.0.

### 3. PC tools (after D6)

1. Check the live allow list first. `install-hud.sh` in step 1 added `hud_settings_set`, which the
   draft list does not have, so expect REFUSE until the list is rebuilt from the live one plus the
   four `hud_*` tools:
   `openclaw --profile jorah config get agents.entries.main.tools.sandbox.tools.alsoAllow | python3 scripts/pc/allowlist-check.py config/pc/hud-tools.patch.json5 --add hud_build --add hud_test --add hud_preview --add hud_stage`
2. Dry run, then apply, with the commands in the header of `config/pc/hud-tools.patch.json5`.

### 4. The installed HUD (update card)

1. From a clean `main`: `just mac-hud-install`. The installed HUD then carries `JorahCommit` and
   writes `/Users/Shared/jorah-hud-installed.json` (owned by adam). Without that file every stage
   counts as protected.
2. After the first stage, read the runner certificate's team ID:
   `codesign -dv --verbose=4 "/Users/Shared/jorah-handoff/hud/<run-id>/JorahHUD.app" 2>&1 | grep TeamIdentifier`
   Confirm it is `jorah-build`'s, then:
   `defaults write dev.jorah.hud hud.update.stagerTeamID <TEAMID>` (10 upper-case letters or digits).
   Until then the card says "Stager not trusted yet" and Install stays off.

### 5. End-to-end acceptance

Ask Jorah for a small, unprotected HUD change (for example a label).
- Expected: a `jorah/hud-*` branch and a draft pull request; a preview with panel images; after a
  Claude Code session reviews and fast-forwards `main`, `hud_stage` succeeds.
- Within 60 s the HUD shows "UPDATE READY" above the approval cards: short commit, subject, files,
  "Touches protected files: no". After 1.5 s, click "Install update". The HUD quits and reopens as
  the new build.
- Check: microphone and speech still work (TCC kept after the re-sign), the PC panel is paired, and
  "UPDATED · previous build … kept" shows with "Roll back". Clicking it brings back the old build.
- Check a protected change: one touching `Approvals.swift` is refused by `hud_stage` until
  `scripts/mac/hud-signoff.sh --dry-run <sha>`, then `sudo scripts/mac/hud-signoff.sh <sha>`.

## Not measured yet

- The D8 sandbox profile under real `sandbox-exec` with `swift build` and the GUI snapshot.
- Whether `codesign` from the HUD reaches Adam's key without a Keychain prompt.
- Whether TCC grants survive the re-sign (S1, `codesign -d -r-` on both builds).
- Whether `jorah-build`'s copy to `/Users/Shared/jorah-handoff/hud` is readable by adam.
- Snapshot PNGs: `ImageRenderer` draws AppKit controls (text fields, pickers, toggles) as placeholder
  boxes and scroll views empty, so previews show layout, not true screenshots. One local snapshot
  run stalled for over 60 s for an unknown reason; three more finished in 3–4 s.
