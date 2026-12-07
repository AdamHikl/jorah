# ADR 0019: Jorah tunes, changes and upgrades the Mac HUD

**Status:** proposed on 2026-12-05. **Built in source on 2026-12-06** (all three layers, unit tests
pass). **Layer 1 live on 2026-12-06** (PC install, HUD 894f60e, S2 accepted in Main; fix 5f66884 for
OpenClaw's plugin copies; `docs/evidence/adr-0019/layer1-s2.md`). **Layer 2 live on 2026-12-06 without
the runner**: Jorah's PR #41 (HUD voice memos), built and merged by Claude Code, D9 decided
(`docs/evidence/adr-0019/layer2-voice-memo-pr41.md`). **Layer 3 deferred by Adam** (2026-12-06),
setup stopped at `ios-builds.md` A4. D6, D7 and D8 still wait for Adam. Adam said yes in
chat to the outline: three layers, cheapest first, with his one tap at install. Names marked
"proposed" below now exist; `docs/runbooks/hud-self-change.md` lists them and Adam's live steps.

**Question:** how can Jorah, the runtime agent on the PC under WSL, manage, tune, upgrade and change
the native Mac HUD (`clients/mac-hud`, built by `just mac-hud`, installed by `just mac-hud-install`),
without being able to change what Adam believes he approves?

**Short answer:** three layers. (1) Live settings the installed HUD reads from the PC, from a closed
list compiled into the HUD. (2) Code changes by a coding job on a `jorah/<task>` branch and a draft
pull request. (3) Build, test, preview and stage on the Mac by the existing `jorah-build` runner.
Installed code always comes from `main`, so a Claude Code build session reviewed it, and Adam's one
tap in the currently installed HUD swaps it in. No web access is needed: code goes PC to GitHub to
the Mac runner over the tailnet. The ADR 0018 egress proxy matters only if a job reads docs.

## Where the facts come from

- **[verified: source]** read in this repo at `bc5fac4`. File named.
- **[verified: docs]** read in this repo's docs. File named.
- **[inference]** reasoned, not read or measured.
- Nothing here was **measured**. No build, runner, Gateway or HUD was run.

## Adam's decisions

| # | Decision | Options | Proposed | Adam |
|---|---|---|---|---|
| D1 | **Layers to adopt** | All three; 1 only; 1 and 2 (Adam builds with `just mac-hud`); none | **All three**, built in order 1, 2, 3 | open |
| D2 | **Runner for HUD builds** | Same `jorah-build` user and runner with new routes; a second runner and user | **Same user and runner**, new routes, a separate `hud` entry in the admin allowlist (see "Layer 3") | open |
| D3 | **Signing identity of the installed HUD** | A: `jorah-build`'s own Development certificate; B: the runner stages it, the trusted HUD re-signs it as `adam` with Adam's identity at install; C: ad hoc | **Measure first** (step S1). If both identities give the same designated requirement, A. If not, B. Never C | open |
| D4 | **Protected paths and sign-off** | The list in "Protected paths"; sign-off as a commit SHA Adam adds to the admin-owned allowlist with `sudo`; or no list | **The list, sign-off by `sudo`** in the allowlist | open |
| D5 | **Install handoff** | In-HUD "Update ready" card, one tap; a manual `just mac-hud-install` | **In-HUD card**, tap only, never voice | open |
| D6 | **Waiver of hard gate 2 (spirit), amended** | Widen ADR 0002's waiver to HUD builds (text in "Gates"); refuse | **Widen**, if you want layer 3 before M3 | open |
| D7 | **Pushes of HUD branches to Jorah's own repo** | Keep today's card per push ("Jorah's own repo always asks"); a narrow cardless exception | **Narrow exception:** `jorah/hud-*` branches whose changed paths are all under `clients/mac-hud/` and none protected | open |
| D8 | **Branch builds, tests and previews without a card** | A card per branch build, as ADR 0002 requires today; cardless inside a measured macOS sandbox | **Cardless once the sandbox is measured** (no network, writes only in the run folder); a card per build until then | open |

| D9 | **Own-repo HUD push from a marked chat** (added 2026-12-06, found live) | Refuse, as jorah-guard did for every push to Jorah's own repo after outside text; a card | **A card**: `jorah/hud-<task>` pushes and their draft pull request to `main` only; any other branch or base of the own repo stays refused | **Card, Adam 2026-12-06** |

D9: hud-brief's own end-of-job check (`coding_job_status`, `github_branch_report`) is a taint read, so
the refusal made layer 2 impossible in any chat, a room included. The card shows the taint line and,
when the chat read other repos, names them. D7 is unchanged: jorah-github still asks with its own card
too, so a push from a marked chat is two cards until D7 is decided.

D1, D2, D4 and D5 are the ones Adam named. D3 and D6 to D8 come from repo facts that disagree with
the outline; each is explained where it arises.

## Context

### How the HUD talks to the PC today

- **Gateway WebSocket.** `GatewayClient` is an operator client for OpenClaw's Gateway protocol. It
  pairs as a device, keeps the device token, and never registers as a node [verified: source,
  `Sources/JorahHUD/Gateway/GatewayClient.swift`]. It calls built-in methods such as
  `sessions.list`, `chat.send`, `cron.list`, `artifacts.download`, `plugin.approval.list` and
  `plugin.approval.resolve` [verified: source, grep of `Sources/JorahHUD`].
- **A plugin's own Gateway method.** `jorah-guard` registers `jorah-guard.owner.line` with
  `api.registerGatewayMethod(..., { scope: "operator.write" })`, and `HUDCore/OwnerLine.swift` names
  it [verified: source, `plugins/jorah-guard/index.js` 222-239]. ADR 0015 calls the handler's shape on
  OpenClaw 2026.11.6 **unproven**, and the owner line is not live [verified: docs, ADR 0015
  "Unproven"; `docs/runbooks/jorah-on-pc.md` 1320]. The PC runs 2026.11.6 [verified: source,
  `config/versions.env`].
- **PC stats over HTTPS,** not through the Gateway: `pcstats.ps1` on Windows, tailnet Serve on 43231,
  polled every 2 seconds while the window shows [verified: docs, `docs/contracts/jorah-pcstats-v1.md`;
  source, `HUDModel.swift` 236-241].
- **SSH from the Mac.** The kill switch (ADR 0006) and the brain switch (ADR 0009) run bundled
  scripts (`scripts/pc/jorah-power.sh`, `jorah-brain.sh`, copied into the app by `just mac-hud`) that
  use `~/.ssh/jorah-pc-setup`, "a Windows administrator key" [verified: docs, ADR 0006 line 28;
  source, `justfile` 89-90].
- **Local settings** live in `UserDefaults` under `hud.gatewayURL`, `hud.pcStatsURL`,
  `hud.voiceURL`, `hud.commandMode`, `hud.pausedAt` and `studio.base` [verified: source]. Intervals
  are constants in code, for example approvals every 15 s (`HUDModel.swift` 874) [verified: source].

### What the HUD holds, which is why changing it matters

The HUD runs as `adam` on the Mac. Any code in it can use:

1. the Gateway device token in the login Keychain, with `operator.approvals` and possibly
   `operator.admin` (the HUD can request it since 2026-11-22; whether it is granted now is
   [inference], not checked) [verified: source, `HUDModel.swift` 418-420, 679-685; docs, ADR 0007];
2. the owner-line private key, once Adam makes it (ADR 0015), which signs lines as Adam's own;
3. the setup SSH key, a Windows administrator key on the PC (ADR 0006);
4. Adam's files, microphone and speech recognition (TCC grants), and the Drive mode socket (ADR 0012).

So a HUD Jorah wrote is Jorah running as Adam on the Mac, with an admin path to the PC. This is the
centre of the risk section.

### What exists for code and builds

- **GitHub.** `plugins/jorah-github` pushes only `jorah/<task>` branches, never forced, after a live
  check of the repo's `jorah/**` ruleset, and opens draft pull requests [verified: source,
  `github.js` 1-13, 357-364]. All of Adam's repos, `AdamHikl/jorah` included, carry that ruleset
  [verified: docs, `docs/runbooks/jorah-on-pc.md` 417; `docs/evidence/github-rulesets/2026-11-10.md`].
  `selfRepos: ["jorah"]` makes every push and pull request on Jorah's own repo ask Adam ("Jorah's own
  repo always asks") [verified: source, `github.js` 40, 510; `private-push.js` 189-194]. Rule R3.5
  keeps that block and says the guard enforces it [verified: docs, `docs/plan/13-autonomy.md` 366].
- **Coding jobs.** `plugins/jorah-projects` offers `coding_job_start` and `coding_job_status`
  [verified: source, `index.js` 53]. The coding brief forbids "Jorah's own repo" [verified: source,
  `workspace/skills/coding-brief/SKILL.md` 32]. **This disagrees with layer 2**, which needs a job to
  edit `clients/mac-hud` in that repo. See "Layer 2".
- **Swift on the PC.** Nothing in `config/`, `docs/runbooks/` or `scripts/pc/` installs a Swift
  toolchain, and CI has no Swift step [verified: source, grep]. So a job on the PC can't compile the
  HUD today [inference].
- **The Mac runner (ADR 0002).** `services/ios-runner`, run by `scripts/mac/ios-runner-agent.sh` as
  `jorah-build`, config `/Library/Application Support/Jorah/ios-projects.json` (root-owned, installed
  by `scripts/mac/install-ios-allowlist.sh`), listening on loopback only, port 47820 by default
  [verified: source, `ios-runner-agent.sh` 5, 11; `ios_runner/config.py` 293-296;
  `install-ios-allowlist.sh` 12]. The contract is `docs/contracts/jorah-ios-v1.md` (`jorah-ios/1`).
  Its verbs are iOS-shaped: `sync`, `build-sim`, `build-device`, `archive`, `install-device`, the
  `sim-*` routes, `status`, `log`, `devices`; build verbs take a commit, never a branch [verified: docs,
  contract section 4]. Allowlist entries are `xcodebuild` recipes (workspace, scheme, profiles) and
  the runner refuses unknown keys [verified: docs, contract section 6; source,
  `services/ios-runner/ios-projects.json`]. Artifacts go to `/Users/Shared/jorah-handoff/<run-id>`
  [verified: source, `config.py` 333].
- **Cards for builds.** ADR 0002: "Every build still waits for a card, a simulator build included",
  because a build runs the repo's own code on the Mac. ADR 0002's waiver holds only while Jorah has
  "exactly three tools" (`ios_build`, `ios_install`, `ios_status`) [verified: docs, ADR 0002, D4 note
  and "Waived gate" (1)]. **Both disagree with the outline's cardless branch previews and new
  verbs.** See D6 and D8.

### HUDCore on Linux

`HUDCore` has 15 files. 12 import only `Foundation`. Three do not [verified: source, grep of imports]:

| File | Extra imports |
|---|---|
| `ImagePrep.swift` | `CoreGraphics`, `ImageIO`, `UniformTypeIdentifiers` |
| `OwnerLine.swift` | `CryptoKit` |
| `TakeCard.swift` | `CryptoKit` |

The tests use `XCTest` and `Testing`, plus the same imports in one file each [verified: source].
`CoreGraphics`, `ImageIO`, `UniformTypeIdentifiers` and `CryptoKit` are Apple frameworks that Swift
on Linux does not ship, so `HUDCore` as it stands would not build on Linux [inference]. The 12
Foundation-only files might, behind `#if canImport(...)` guards or a split target [inference, not
tried]. Even then the `JorahHUD` target (SwiftUI, AppKit) can't. So the Mac stays the only real
build and test host, and a Linux `HUDCore` build would be an early warning at best.

## Decision (proposed)

### Layer 1: live settings, no rebuild

**Carrier.** A small plugin on the PC (proposed name `jorah-hud`) keeps one settings document
(proposed path `~/.jorah-hud/settings.json` under the `jorah` user) and exposes:

- a typed tool for Jorah, `hud_settings_set` (proposed), with one enum field per setting and no
  free text;
- a Gateway method `jorah-hud.settings.get` (proposed) at `operator.read`, which the HUD calls on
  connect and every 60 seconds (proposed) over its existing link.

This copies the owner line's pattern, so it waits on the same unproven point: a plugin Gateway method
on 2026.11.6. Measuring it once (step S2) settles both [inference: same API]. If it fails, the
fallback is open (see "Still open").

**The HUD decides, not the PC.** The installed HUD has a closed list of settings compiled in, with a
type, a range and a default for each. Unknown keys are ignored, values out of range are clamped, and
a missing or unreadable document means defaults, shown as "settings: defaults (PC unreadable)".
Adam's own local choice wins over Jorah's. The HUD shows the last change and who made it. Settings
are undoable, so R7 of `docs/plan/13-autonomy.md` lets them go without a card [verified: docs,
`13-autonomy.md` R7 row; inference that it applies].

| Live, safe (proposed) | Never live |
|---|---|
| Which panels show: PC panel, usage and BILLS, Studio, rooms | Approvals panel: visibility, position, poll interval, countdown, the 1.5 s disable |
| PC stats interval (1 to 60 s), usage refresh | Kill switch and brain switch: visibility, scripts, targets |
| Warning thresholds: GPU and CPU temperature, VRAM, disk | Owner line and its key |
| Layout: density, section order, text size | Drive mode and `hud.commandMode` |
| Teleprompter and Studio defaults that only change looks | `hud.gatewayURL`, `hud.pcStatsURL`, `hud.voiceURL` (where data goes) |
| | Scopes, pairing, any alert or "unknown" marker |

The approvals panel and the kill switch draw whatever the settings say. The "never" column is not in
the compiled list at all, so no document can reach it.

### Layer 2: code changes on a branch

A coding job on the PC (`coding_job_start`, or ACP for a quick fix) edits `clients/mac-hud` on a
`jorah/hud-<task>` branch, pushes it with `github_push_branch` and opens a draft pull request with
`github_open_pr`. Merging stays with a Claude Code build session, which reviews the diff, runs
`just check`, and fast-forwards `main` (`CLAUDE.md`, "Working in the repo").

Changes this needs:

- **A HUD brief.** The coding brief's "Not allowed: ... Jorah's own repo" stays for everything else.
  A separate brief (proposed `workspace/skills/hud-brief`) allows `clients/mac-hud/**` only, forbids
  the protected paths, and asks the job to call the runner's build and test (layer 3) instead of
  compiling locally.
- **Pushes.** Today each push and pull request on `AdamHikl/jorah` is a card. With build and preview
  on the Mac, a job pushes several times. D7 proposes a narrow exception in the guard and
  `jorah-github`: `jorah/hud-*`, every changed path under `clients/mac-hud/`, none protected, the
  rest of R3's checks unchanged. A branch can't reach the Mac's installed HUD without `main`, so the
  card adds little there [inference]. Refusing D7 keeps the card per push.

### Layer 3: build, test, preview, stage on the Mac

**D2: same runner, new routes.** `jorah-build` already has what HUD builds need: its own user with
`/Users/adam` closed, a Development certificate, the handoff folder, the shared key, the tailnet
grant on one port and the admin-owned allowlist [verified: docs, ADR 0002 "limits" 2, 3, 7]. A second
runner would duplicate all of that, plus a second grant and key, for no new boundary, since both
would run as `jorah-build` [inference]. The runner gains a project kind for SwiftPM apps, because
the iOS recipes are `xcodebuild` workspaces and profiles. A separate top-level `hud` entry in the
allowlist (proposed) keeps the iOS schema unchanged.

Proposed routes, each with fixed fields and no command, path or flag from the model:

| Route (proposed) | Fields | What runs | Tier |
|---|---|---|---|
| `hud-build` | `ref` (a `jorah/hud-*` branch or `main`), resolved to a commit | `swift build -c release` and the `mac-hud` bundling, as in `justfile` 82-93 | `build` |
| `hud-test` | commit | `swift test`, as `just mac-hud-test` | `test` |
| `hud-preview` | build run id, a panel name from an enum | the built app with `JORAH_HUD_DEMO=1` and a snapshot export (proposed `JORAH_HUD_SNAPSHOT=<run dir>`), returns PNGs | `preview` |
| `hud-stage` | build run id | only for a commit on `main` that passes the protected-path rule; signs (D3) and writes the `.app` plus a manifest to the handoff folder | `staged` |

Plugin tools (proposed): `hud_build`, `hud_test`, `hud_preview`, `hud_stage`, in `plugins/jorah-ios`
or a new plugin; D6's waiver text names them either way.

**Preview needs a snapshot mode.** Demo mode shows made-up data with no connection [verified: source,
`App.swift` 6, `DemoFeed.swift` 1-6]. A window screenshot by `screencapture` would need a Screen
Recording grant for the runner in `jorah-build`'s session [inference]. Rendering each panel to a PNG
inside the app (SwiftUI `ImageRenderer`) needs no grant [inference]. So the HUD gains a snapshot
export in demo mode, built through layer 2 and reviewed like any change.

**D8: running branch code.** `hud-build` compiles the branch, and `hud-test` and `hud-preview` run it,
as `jorah-build`. ADR 0002 puts a card on every build for this reason. Proposed: branch work runs
under a macOS sandbox profile with no network and writes only to the run folder, and the runner
refuses a branch whose `Package.swift` differs from `main`'s, so the manifest that SwiftPM executes is
always reviewed. The package has no dependencies and no build plugins today [verified: source,
`Package.swift`]. Until that sandbox is measured, each branch build keeps a card.

**Install handoff (D5).** `jorah-build` can't write `/Users/adam/Applications` [verified: docs, ADR
0002 limit 7, `/Users/adam` closed]. So:

1. `hud-stage` writes `/Users/Shared/jorah-handoff/<run-id>/JorahHUD.app` and a manifest: commit,
   `main` ancestry checked, sha256 of the executable, protected-path result.
2. The **installed** HUD finds it and checks it itself: bundle ID `dev.jorah.hud` [verified: source,
   `Info.plist`], a valid signature with the expected identity, the sha256 against the manifest.
3. It shows an "Update ready" card that it builds from those checks, not from text the PC sent: the
   commit, its subject, the files changed, and "touches protected files: no" or the sign-off.
4. One deliberate click swaps it: a bundled script waits for the HUD to quit, moves the old app to a
   kept `Jorah HUD (previous).app`, copies the new one with `ditto` (as `just mac-hud-install` does
   [verified: source, `justfile` 105-108]) and opens it. Rollback is one more click in the new HUD, or
   the same move by hand.

This card is **not** an ADR 0007 approval card. ADR 0007 cards are raised on the PC and carry a title
and description that the PC writes [verified: docs, ADR 0007 "Plain text only"]. The update card is
local, so nothing on the PC can word it. It keeps ADR 0007's click rules: no shortcut, not the default
button, disabled for 1.5 seconds. Voice can't confirm it (hard gate 9; ADR 0010 does not extend to it).

**Signing and TCC (D3).** `just mac-hud` signs with the first "Apple Development" identity in the
building user's keychain, so macOS keeps Microphone and Speech Recognition across rebuilds; ad hoc
loses them [verified: source, `justfile` 78-81, 91-92]. `jorah-build` signs with its own Apple
Development certificate, made inside `jorah-build` on the company team, whose key never leaves
[verified: docs, ADR 0002 D3; `docs/runbooks/ios-builds.md` 3, A1, A4]. Adam's builds use whichever
identity his keychain lists first, his personal or the company team's [inference: not checked].

TCC and Keychain "Always Allow" follow the app's designated requirement, which for a development
signature names the leaf certificate's subject [inference]. If `jorah-build`'s certificate gives a
different requirement from Adam's, the first update swaps it: Microphone and Speech Recognition are
asked again, and the Keychain asks again for the device token and the owner-line key (ADR 0015
already lists this as unproven). Adam's own `just mac-hud-install` would then flip it back. Options:

- **A.** `jorah-build`'s identity for every HUD build, Adam's included (`JORAH_SIGN_ID`). One re-grant.
- **B.** The runner stages a build signed by `jorah-build`; after Adam's tap the trusted HUD re-signs
  the checked bundle as `adam` with Adam's identity. Grants stay. Needs `codesign` to reach Adam's
  key without a prompt each time [inference].
- **C.** Ad hoc. Every update loses the grants. Rejected.

A stable requirement also means Keychain never re-prompts a changed HUD. That prompt is not a
security check here: Adam's own rebuilds rely on it staying quiet.

## The main risk: the HUD is where Adam approves

Adam approves on the HUD: approval cards (ADR 0007), voice confirmation's routing (ADR 0010), the kill
switch (ADR 0006), the owner line (ADR 0015) and typed chat counting as his (ADR 0011). If Jorah can
rewrite the HUD, he can change what Adam believes he approves, answer cards himself with the HUD's
`operator.approvals` token, sign lines as Adam with the owner-line key, or use the setup SSH key as a
Windows administrator. A protected-path list can't stop that on its own: any Swift file in the
`JorahHUD` target runs with the same rights as `Approvals.swift` [inference]. The real controls are
review before `main` and Adam's tap at install. The rules:

1. **Preview from any branch. Stage and install only from a commit on `main`.** The runner checks
   ancestry against its own fetch of GitHub. Jorah's GitHub App can't update `main` (the ruleset)
   [verified: docs, runbook 358, 417], and only Claude Code build sessions fast-forward it after
   review [verified: docs, `CLAUDE.md`]. So every installed change had a second reader.
2. **Protected paths.** The runner refuses `hud-stage` when the diff from the installed build's commit
   touches any of these, unless the commit is signed off:
   - `clients/mac-hud/Sources/HUDCore/Approvals.swift`, `VoiceConfirm.swift`, `OwnerLine.swift`,
     `Drive.swift`
   - `clients/mac-hud/Sources/JorahHUD/Views/ApprovalsPanel.swift`, `PairingView.swift`,
     `PowerView.swift`, `BrainView.swift`
   - `clients/mac-hud/Sources/JorahHUD/Model/HUDModel.swift`, `PowerControl.swift`,
     `BundledScript.swift`, `DriveServer.swift`, `HUDModel+Drive.swift`
   - everything in `clients/mac-hud/Sources/JorahHUD/Gateway/` (connection, device identity,
     Keychain, owner-line signer, profile)
   - `clients/mac-hud/Package.swift`, `Info.plist`, `clients/mac-hud/scripts/`
   - `scripts/pc/jorah-power.sh`, `scripts/pc/jorah-brain.sh` (bundled into the app), and the
     `mac-hud` recipes in `justfile`
   - the update card and the settings reader, once they exist (proposed)

   **As built:** the list lives in `config/hud-protected-paths.json`, which is the source of truth;
   the list above is the outline. It adds `App.swift`, `Voice/VoiceEngine.swift`,
   `HUDModel+Approvals/Gateway/Power/Settings/Update.swift`, `HUDCore/HUDSettings.swift`,
   `HUDCore/HUDUpdate.swift`, `Views/UpdateCardView.swift`, entitlements, the whole `justfile` and
   the list itself. `HUDModel.swift` stays listed after the split: the approvals, scopes, pause and
   voice-card state is stored there. The runner reads a root-owned copy installed by
   `setup-jorah-build.sh`, never the copy in the commit it checks.

   These files hold the approval, pairing, power, drive and owner-line code [verified: source, grep
   for `plugin.approval`, `operator.approvals`, `PowerControl`, `DriveServer`, `OwnerLine`].
   `HUDModel.swift` (1945 lines) holds approval handling among much else, so as listed most changes
   would need sign-off. Issue L2 first moves the approval, power and drive parts out of it.
3. **A capability check.** On top of paths, the runner flags a diff that adds `Process`, `ssh`,
   `SecItem`, `URLSession` to a new host, or a call to `plugin.approval.resolve` or
   `device.scopes.*`, in any file. A flag counts as a protected change. As built, the patterns also
   cover `dlopen`, `NSWorkspace`, `exec*(`, `codesign`, the update keys (`stagerTeamID`,
   `hud.update.`), `hud.signedOff`, the installed marker and `/Users/Shared`.
4. **Sign-off is Adam's `sudo`.** A signed-off commit SHA goes into the admin-owned allowlist on the
   Mac (proposed key `hud.signedOff`), by a script Adam runs (proposed
   `scripts/mac/hud-signoff.sh <sha>`). `jorah-build` can't write that file [verified: docs, contract
   section 6], so Jorah can't sign off for Adam.
5. **Layer 1 can't reach the approval path.** The "never" column is not in the compiled settings
   list.
6. **The trusted HUD shows the update card.** The new build never presents its own install card, and
   the old one checks the new bundle before it offers the swap.

**Automatic double check.** For Adam's "Jarvis" goal, the double check is the Claude Code review
before `main`, plus the runner's path and capability checks, plus a green `hud-test`. Adam sees one
card, at install, and a second step only for a protected change.

## Gates

From `docs/plan/10-roadmap.md` "Hard gates" [verified: docs, lines 391-405]:

- **Gate 8** (no native app): waived for the HUD by ADR 0005. This ADR adds no app. Covered.
- **Gate 2** (other nodes before M3): ADR 0002 waived its spirit for iOS builds, on condition (1)
  "exactly three tools". HUD routes break that condition, so the waiver ends unless amended. M3 has
  not passed [inference: the waivers in force still cite it]. **D6 text for Adam:**

  > **Waived gate: hard gate 2 (spirit), widened for HUD builds.** I accept that, before M3, the
  > `jorah-build` runner may also build, test, preview and stage the Jorah HUD by ADR 0019, through
  > the tools `hud_build`, `hud_test`, `hud_preview` and `hud_stage`, with fixed fields only. Staging
  > only from a commit on `main`; protected paths need my sign-off; installation only by my tap in the
  > installed HUD. All other conditions of ADR 0002's waiver stand.

- **Gate 9** (voice never approves; a tap is the authority): ADR 0010 already lets voice confirm some
  cards. The update card is tap only. No change to the gate.

## Consequences

- Layer 1 lets Jorah tune the HUD with no build, no card and no risk to approvals, once the plugin
  Gateway method is proven.
- Layers 2 and 3 widen what runs on the Mac as `jorah-build`: Jorah-written Swift on a branch. D8's
  sandbox is what limits it.
- The installed HUD stays as trusted as `main`. A bad change that passes review can still reach Adam,
  and it runs as `adam` with the rights listed above. Adam's tap and the protected list are the last
  line.
- `HUDModel.swift` was split (approvals, power, gateway out), but it still holds the safety state,
  so a change to it needs sign-off. Moving those stored properties out is a later step.
- If D3 lands on A, Adam's own builds move to `jorah-build`'s identity too, with one re-grant.
- Adam keeps `just mac-hud-install` as a manual path; it bypasses the runner's checks by design.

## Issues (proposed, not created)

Adam chose on 2026-12-06 to build all three layers in one session instead of issues. The table is
kept as the scope record.

| Layer | Title | Scope | Done when |
|---|---|---|---|
| 1 | HUD live settings from the PC | `jorah-hud` plugin with `hud_settings_set` and `jorah-hud.settings.get`; HUD's compiled settings list and reader | A canary Gateway serves the method; the HUD applies a PC stats interval change and ignores an unknown key; unit tests for clamping |
| 2 | HUD code by a coding job | `hud-brief` skill; split approval, power and drive code out of `HUDModel.swift`; D7 in `jorah-guard` and `jorah-github` if accepted | A job opens a draft pull request on `jorah/hud-*` touching only allowed paths; unit tests for the D7 rule |
| 3 | HUD builds on the Mac runner | `hud-*` routes, `hud` allowlist entry, snapshot export, D8 sandbox, protected-path and capability check, sign-off script, update card and swap | A `main` commit is staged and installed by one tap on Adam's Mac with grants kept; a protected change is refused without sign-off |

## Still open

- **S1:** run `codesign -d -r-` on a build signed by Adam's identity and one signed by `jorah-build`'s,
  and compare (D3).
- **S2:** prove a plugin Gateway method on 2026.11.6 on a canary profile (shared with ADR 0015). If it
  fails, layer 1 needs another carrier, for example a field on an existing method; none is chosen.
- Whether the HUD holds `operator.admin` today. If it does, the risk above includes full Gateway admin.
- The macOS sandbox profile for D8: `sandbox-exec` is used nowhere in this repo yet, and whether it
  can confine `swift build` and a GUI preview is unmeasured.
- Whether `ImageRenderer` covers every panel the preview needs. Measured locally on 2026-12-06: all
  seven panels render, but AppKit-backed controls come out as placeholder boxes and scroll views
  empty, so previews show layout only.
- Whether `codesign` started from the HUD reaches Adam's key without a Keychain prompt, and whether
  TCC grants survive the re-sign.
- Whether `jorah-projects` has `AdamHikl/jorah` registered as a project on the PC (live config, not
  read).
- ADR 0006's follow-up, a forced-command SSH key for the switches, would shrink what a changed HUD can
  do on the PC. It is a separate yes.
