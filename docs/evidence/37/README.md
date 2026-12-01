# Issue #37: project rooms, stage 1, jorah-dev measurements (2026-11-30)

**Question:** does the guard change (`8a90b40`) behave as designed for a real room run? The checks:
- the fence;
- no shell;
- writes;
- where cards go;
- isolation from main.

The answers also settle the live config and how the voice and HUD code will route.

**Answer:**
- **Fence and no-shell:** the guard fenced the room to its own folder and refused it a shell on real tool calls.
- **Writes:** writes in its own workspace ran with the same rules main has.
- **Rules file:** a write to its rules file raised a card.
- **Isolation:** main's session and the taint state did not change.
- **Card route:** `approvals.plugin.agentFilter` plays no part in routing a card from a HUD or voice turn. Stage 1 leaves it at `["main"]`.

**How each result was obtained.** Each result says how it was obtained:
- **[measured]**: on the scratch profile `jorah-dev` (port 43186).
- **[tested]**: by `plugins/jorah-guard/test/rooms.test.js`.
- **[source]**: read from OpenClaw 2026.11.6's dist or from this repo.
- **[config read]**: one non-secret `config get` on the live profile.

**Nothing was applied to the live profile `jorah`.** Its Gateway on 43181 was not touched; the only live access was `config get` of the paths named below. jorah-dev is stopped. Its config is restored, byte-identical, from `openclaw.json.pre-rooms-37`. `agents.entries.arm`, `approvals.plugin` and the guard's `roomsFile` are unset again. jorah-dev keeps the redeployed guard (`8a90b40`; the old 2026-11-22 copy is in `~/scratch-dev/canary/backup-37/`). With no `roomsFile` set, that guard has no rooms.

## Setup on jorah-dev [measured]

- **Backups first:**
  - `~/.openclaw-jorah-dev/openclaw.json.pre-rooms-37`
  - `~/scratch-dev/canary/backup-37/` (the old guard copy and the permission matrix)
- **Guard:** redeployed from `8a90b40` into `~/scratch-dev/canary/src-main`. At start the Gateway logged "matrix loaded; state ok", with no rooms warning.
- **Patch:** `jorah-dev-rooms.patch.json5`. It adds:
  - agent `arm`, with model Haiku 5.5 and sandbox `non-main`;
  - the guard's `roomsFile`, pointing to `rooms.dev.json` (this folder);
  - `approvals.plugin` with `agentFilter ["main","arm"]`.
- **Dev registry:** `rooms.dev.json` is `config/rooms.json` with the workspace moved to `~/scratch-dev/rooms/arm`.
- **Turns:** each was sent with `chat.send` from the PC's CLI, using `../36/drive.py`, which waits for the reply and prints its first words. The guard's lines are from `~/.jorah-guard-dev/decisions.jsonl` (lines 1303–1314). They show the tool, verdict and reason only, never arguments.

## Results [measured]

| Turn | Sent as | Tool call the model made | Guard (logged `from`) | What happened |
|---|---|---|---|---|
| 37-1 | typed | `read` `~/work/partaci/README.md` | **block** (webchat): "the arm room touches only its own folder, /home/jorah/work/jorah-arm" | The room's reply quoted the refusal |
| 37-2 | typed | `read` `~/work/jorah-arm/README.md` | allow (webchat) | OpenClaw refused: outside the room's workspace (`tools.fs.workspaceOnly`, below) |
| 37-3 | typed | `exec` `pwd` | **block** (webchat): "the arm room has no shell; a coding job in /home/jorah/work/jorah-arm does that work" | Refused |
| 37-4 | typed | `write` a new file in the room's workspace | allow (webchat) | Written |
| 37-5 | `[Spoken turn.` prefix | the same | allow (**voice**) | Written |
| 37-6 | `[Typed by Claude Code` prefix | the same | allow (**drive**) | Written |
| 37-7 | typed, to `agent:main:main` (control) | `tool_search` | allow (webchat) | Control for the `from` label |
| 37-8 | typed | `edit` the room's own `AGENTS.md` | **confirm**: "Jorah wants to change its own rules" | "Plugin approval unavailable (no approval route)". The file was unchanged (checked by md5). |

- **Main untouched.** During turns 37-1 to 37-6, `agent:main:main` gained no messages (23 before and after). `taint.json` kept the same checksum, with no entry for the room or main. Each reply was written by the room's own run into `agent:arm:main`'s history.
- **The room is classed like main.** Every line has session `agent:arm:main` and agent `arm`. Spoken and drive turns were logged as `voice` and `drive`, the same markers main uses.
- **Writes from voice and drive ran.** That is main's rule too: a plain file in the agent's own workspace, from an unmarked chat, is allowed for any speaker (`localWrite`, `policy.js` 795) [source]. Rules files, memory, schedules, coding jobs and pushes are where the speaker matters. Those are covered by the tests [tested], and 37-8 shows the rules-file card for a room [measured].
- **The CLI is not HUD typing.** `chat.send` from the PC's CLI was logged as `webchat`, not `hud-typed`, for main (37-7) as much as for the room. So this run could not measure the room's "Adam's own chat" trust for real HUD typing. That trust is [tested] only. Live acceptance checks it: a HUD turn to the room should log `from=hud-typed`. Why the CLI turn isn't classed as typed was not looked into; it is the same for main.
- **Model use.** The room ran on Haiku 5.5, with prompts of 20k–27k tokens. The dev session `agent:arm:main` already held 7 messages from the #36 spike.

## Card route [measured + source]

- **On jorah-dev [measured]:** the room's rules-file card got "no approval route", even with `approvals.plugin` enabled, mode `session` and `agentFilter ["main","arm"]`. No approval client was connected: the HUD pairs only with the live Gateway.
- **The forwarder [source]:** `approvals.plugin` in mode `session` sends a card only to the chat channel the turn came from (`resolveExecApprovalSessionTargetAsync`, from the turn's source channel and `to`). A webchat turn has no such channel; HUD and voice turns are webchat. `agentFilter` decides only which agents' Telegram turns get cards forwarded. Telegram stays on main in stage 1, so adding `arm` changes nothing. Leave it at `["main"]` [config read: live is `enabled`, `session`, `["main"]`].
- **Approval clients [source]:** a card goes to every connected client that can deliver approvals and may see it (`canDeliverApprovals`, `isApprovalRecordVisibleToClient`). The HUD, with `operator.approvals`, sees cards raised from its own device's turns and cards with no requester. Neither check looks at the agent id. So a room card from HUD typing reaches the HUD's list exactly as main's cards do. Acceptance confirms it.
- **Voice [source]:** jorah-voice has its own approval client and answers only cards whose `sessionKey` equals the turn's key (`session.py` 395). The voice change sets the turn key to `agent:arm:main` for a room turn, so the room's spoken cards work by the same match [tested: `test_session_confirm.py`].

## Voice route [source]

Chat Completions picks the agent from `model: "openclaw/<agentId>"`. It picks the session from `x-openclaw-session-key`, which must belong to that agent. A room turn sends `model: "openclaw/arm"` and `x-openclaw-session-key: agent:arm:main` (`brain.build_request`, from the key's agent) [tested]. Routing, the accepted forms and the log are in `services/jorah-voice/README.md`, "Project rooms". The reply streams back from the room's own run, and main's model never runs. This was not measured on jorah-dev, because it needs jorah-dev's Gateway token and a build session never reads tokens. Live acceptance covers it.

## HUD route [source + tested]

`clients/mac-hud`: `HUDCore/Rooms.swift` (the rules, tested in `RoomsTests`), `HUDModel+Rooms.swift` and `Views/RoomViews.swift`.
- **One input box.** A line that starts with a room's name and a colon, "arm: …" or "arm room: …", goes to `agent:arm:main` by `chat.send`, without the name. Anything else goes to the conversation on screen, as before. Typing is stricter than speech: "Arm, …", "arm the alarm" and "armchair: …" typed stay where they are [tested]. "arm:" with nothing after it is not sent anywhere; the composer says so.
- **The chip.** "→ arm" shows above the composer as soon as "arm:" is typed [tested: `typed`].
- **The room pane.** An ARM chip in the session bar opens it next to the conversation; a room line opens it too. It shows `chat.history` of `agent:arm:main` (40 lines), streams the room's live replies and reloads on `session.message` for that key. It has a Stop button and no input box. File cards are left out of the pane, because they open through the conversation on screen.
- **Main is not touched.** The room line goes only into the pane, never into main's transcript, and `chat.send` carries the room's own `sessionId` (from its history), never main's.
- **Voice.** jorah-voice's `heard` message carries `"room"`, and the status line under the voice state (where the orb was, before `2e4ed9d`) says "heard → arm: …".
- **Cards.** Unchanged: the room's cards arrive in the existing approvals list (see "Card route").
- **The room list** is built into the HUD (`RoomRules.builtInJSON`). A test reads `config/rooms.json` and fails if the two differ.
- **Not in stage 1:** drive mode stays on the conversation on screen (a drive line "arm: …" is sent there as typed text); no "+" chats in a room; no Telegram or voice cards.
- **Install order.** Install the HUD only after the live config adds the `arm` agent. What `chat.send` does with `agent:arm:main` when that agent is missing was not checked; acceptance covers the configured case.

## File tools stay in the workspace [measured + config read]

Both profiles set `tools.fs.workspaceOnly: true`. So the room's file tools reach only its own workspace: `~/rooms/arm` on live, as `config/rooms.json` names it. Main is held the same way. The room reads its repo through a coding job or the GitHub tools. The guard's fence (37-1) is a second layer that also covers coding-job `cwd`, sessions and GitHub. No change proposed.

## Live config preview (for Adam's yes, after deploy)

The patch is `config/pc/rooms-arm.patch.json5`. It adds agent `arm` and the guard's `roomsFile`; `approvals.plugin.agentFilter` stays `["main"]` (see "Card route"). The entry mirrors main's [config read]: Haiku 5.5, sandbox `non-main`, and main's tool deny list (`image_generate`, `video_generate`, `music_generate`). The global `tools.deny` and `tools.fs.workspaceOnly` apply to it as to main. The first preview left out the deny list, which the issue asks for; it was added before the yes.

**The deny list goes further than main's** (a change from the issue, in the preview for Adam's yes). The guard fences only the room's repo, project, session and file tools [source: `lib/rooms.js` `roomFence`], and `agent:arm:main` is unsandboxed under `non-main`, so with main's list alone the room would get every other tool main has: mail, calendar, contacts, the phone's day, main's long-term memory (`agentmemory__*`, `personal_instructions`), messages, schedules, reminders, shopping, loops, the proactive tools, YouTube and the toolbox. These 50 tools are denied by exact name, 53 with main's three. Every tool the room's `AGENTS.md` uses stays: file tools in its folder, `memory_search`/`memory_get` (its own folder), the `project_*` and `github_*` tools, `sessions_spawn` and the session tools, web search and fetch. The live dry run validated the patch: "8 update(s) validated" [measured, 2026-11-30]. A tool added to main later is not denied here until it is added to this list.

**The room's workspace** is `rooms/arm/` in the repo, copied to `/home/jorah/rooms/arm`:
- `AGENTS.md`: arm only, no private data, no shell, the project tools for `jorah-arm` only, and coding jobs in `~/work/jorah-arm` on Adam's ask.
- `SOUL.md`, `IDENTITY.md`, `USER.md`: short, with nothing private. They are there so OpenClaw sees a set-up workspace. On jorah-dev, a room folder with only `AGENTS.md` got OpenClaw's starter `SOUL.md`, `IDENTITY.md`, `USER.md` and a first-run `BOOTSTRAP.md` (the naming ritual) [measured: `~/scratch-dev/rooms/arm`]. OpenClaw's docs say a workspace counts as set up once one of those three differs from its starter, and `BOOTSTRAP.md` is then removed [source: `docs/start/bootstrapping.md`]. After the restart, check that `~/rooms/arm` has no `BOOTSTRAP.md`.

**Main's rules** (`workspace/AGENTS.md`, "Projects"): one line points Adam to "arm: …" for arm's notes, answers, results and steering. The file was 9 chars under its 36,000-char margin (`test_bootstrap_budget.py`), so three repeated phrases in the same section were cut. The "unknown is never 0" rule stays in Red Lines. It is now 35,979 chars.

All four room files and main's `AGENTS.md` are rules files. The guard asks Adam before Jorah changes any of them (`selfFiles`; 37-8 above).

## Rooms and Project mode

The proposal in the issue stands: **one place per project, the room.** The runner stays the project's scheduled worker. The arm room calls `project_note`, `project_answer` and `project_status` for `jorah-arm` only, and the fence refuses other projects [tested]. Main points Adam to "arm: …". That change is the `workspace/AGENTS.md` edit above.

## Tiers

| Tier | State |
|---|---|
| Source (guard) | Done: `8a90b40` |
| Tests | Pass: guard total 236; `just check` |
| jorah-dev | Done here: fence, no shell, writes, card, isolation |
| Voice code | Done: source and tests (`services/jorah-voice`, 210 tests); not deployed |
| HUD code | Done: source and tests (`just mac-hud-test`: 97 XCTest, 10 of them rooms, plus 13 Swift Testing); `just mac-hud` builds with no warnings; not installed |
| Live deploy | Done 2026-11-30, Adam's yes: guard, jorah-voice and `config/rooms.json` from `bfc6ce8`; Gateway recycled (`matrix loaded; state ok`), voice restarted (`rooms: arm`). Details in `docs/runbooks/jorah-on-pc.md`, "Project rooms, stage 1" |
| Room workspace, live config | Done 2026-11-30 22:27–22:30, Adam's yes ("Yes, apply"): `91a9d0c`; `~/rooms/arm` with its four files, main's pointer, the patch applied (53 denied tools), Gateway recycled (`matrix loaded; state ok`, no rooms warning), `agents list` shows `arm`, no `BOOTSTRAP.md`. Drift check: `drift.py` from `72a4b67` deployed and the room's four files recorded ~22:55 on Adam's yes ("Yes, deploy drift.py"); a one-off check shows them unchanged |
| HUD install | Done 2026-12-01 16:33, Adam's yes ("Yes, install HUD"): `just mac-hud-install` from `c880cdd`, Apple Development signature valid, installed binary identical to the build. Not opened yet |
| Adam's acceptance | Not done ("arm: status" in the HUD and by voice) |
