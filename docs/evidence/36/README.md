# Issue #36: project rooms behind `agent:main:main` (spike, 2026-11-29)

**Question:** can Jorah give each project its own persistent room session, and keep the one front door? Adam keeps talking to main. "arm: …" goes verbatim to the arm room. The room works only in its own repo, starts that project's coding jobs and raises its own push card. Digests land in the room, with a one-line notice in main.

**Answer:** yes, with one OpenClaw agent per project (`agent:arm:main`). Routing must be done in code, and the room's reply must come back in code too, never through main's model. Today's plugin API can do the routing (measured). It can't yet return the reply without running main's model (measured). The guard also needs a previewed change before rooms can be autonomous, because today it treats every room as not Adam's own chat (tested and measured).

**How each result was obtained.** Each result says how it was obtained:
- **[measured]**: on the scratch profile `jorah-dev`.
- **[tested]**: `plugins/jorah-guard/test/rooms.test.js`, against the worktree's guard.
- **[source]**: read from OpenClaw 2026.11.6's dist.
- **[docs]**: from OpenClaw's own docs only.
- **[config read]**: one non-secret `config get` on the live profile.

**Nothing was applied to the live profile `jorah`.** Its Gateway on 43181 was not touched. jorah-dev is stopped, and its config is restored from `openclaw.json.pre-rooms-36`; validation passes, and `agents.entries.arm` is unset again.

## Setup on jorah-dev [measured]

- **Patch:** `jorah-dev-rooms.patch.json5`, applied to jorah-dev only, after a backup. It adds:
  - agent `arm`, with workspace `~/scratch-dev/rooms/arm` (a one-line `AGENTS.md`), model Haiku 5.5 and sandbox `non-main`;
  - the spike plugin;
  - `agent:arm:main` in the guard's `cleanSessionKeys`.

  The new agent worked with no credential change.
- **Plugin:** `rooms-spike-plugin/` is a `before_dispatch` router. A turn in `agent:main:main` that starts with `arm:` is claimed and sent verbatim to `agent:arm:main` with `api.runtime.subagent.run`. It logs shapes, lengths and timings, never text.
- **Runtime:** models ran through the claude-cli runtime. Channels and cron were off (`dev-gateway.sh`). Turns were driven by `chat.send` from the CLI device, using `drive.py`.
- **Guard copy:** the dev copy is older than this worktree's (dated 2026-11-22, different md5). Where dev and the tests both give a verdict, they agree.

## Results by question

### 1. Can a room start coding jobs and use jorah-github, push card included? Not today

**Coding jobs**
- A coding job from the arm room got a guard **confirm** card [measured]. The guard decision was `agent:arm:main arm other sessions_spawn confirm`. The same job from main is allowed [tested].
- The reason is that `speaker()` requires agent id `main` before a key in `cleanSessionKeys` counts as Adam's own chat. So `agent:arm:main` is "not Adam's own chat", and therefore tainted from its first turn, even when it is listed as clean [tested and measured: `from: "other"`].
- **The card then had nowhere to go** [measured]. OpenClaw failed the spawn with "Plugin approval unavailable (no approval route)", so the job never started.
- A run started by `subagent.run` has no turn-source channel, so there is no same-chat `/approve` [source: `buildPluginApprovalFailureReason`]. jorah-dev also had no approval-capable client connected.
- On live, plugin approvals are forwarded only for agent `main` (`approvals.plugin`: `mode: "session"`, `agentFilter: ["main"]`) [config read]. So a room agent's cards would not reach Telegram either.

**jorah-github**
- jorah-github isn't loaded on jorah-dev, so no push was tried [unknown].
- Its push card uses the same `requireApproval` route (`plugins/jorah-github/index.js:89`) [source]. It would therefore hit the same missing route.
- The guard itself allows a push from a room that read only its own repo, and jorah-github then shows its own card [tested].

### 2. Does the guard keep read repos and taint per room? Yes, with one difference between the two shapes [tested]

- Read repos are kept per session key, in both shapes. Main inherits nothing.
- **The cross-repo block fires per room.** It is the `github` case in `policy.js`. If the arm room also clones partaci, a push to either repo is blocked ("also read partaci"). The partaci room stays free to push partaci.
- Jorah's own repo can't be pushed from an agent room at all, because the room counts as tainted under the selfRepos rule.
- **Taint, (b) agent rooms:** a room never marks main, because there is no parent link. That is good for main. The catch is that the room starts tainted (see 1).
- **Taint, (a) deep rooms:** a deep room spawned from Adam's clean chat starts clean, so its first coding job needs no card. But its coding job or outside read **marks main** as a worker result, for main's current session id. Main's next coding job then needs a card, whatever the project. `/new` resets it.

That breaks "main stays free of project taint", which is the main reason (a) is not recommended.

### 3. Can jorah-projects route a digest to its room? Probably, untested [docs and source]

- The digest is built in code: `project_digest` gives counts and ids only. The daily Project digest automation sends one code-written line for all projects (`config/proactive/types.json`).
- Automations can be retargeted to an agent and a session [docs, `cli/cron.md`]:

  ```text
  openclaw automations edit <id> --agent arm --session "session:<name>"
  ```

- So the plan is one digest automation per project with `--agent <project>`, which keeps the digest turn in the room. The existing one-line Telegram notice stays as it is.
- Cron is off on jorah-dev, so none of this ran. Which session key `session:<name>` resolves to under agent `arm` is not known yet.

### 4. Does a verbatim relay keep main free of project content and taint? Only if the reply comes back in code; today it can't [measured]

The router works. On every claimed turn, `subagent.run` was accepted and the room run started within about 135-235 ms. The Gateway raised no allowlist objection to a cross-agent `:main` key.

The reply can't come back without main's model. Three ways were tried:

| Attempt | What happened |
|---|---|
| 1. Wait for the room inside `before_dispatch` (`waitForRun`) | Failed: "agent.wait observation cancelled" |
| 2. Poll the room's transcript (`getSessionMessages`) | Failed: `sessions.get` "completed without a response" |
| 3. `completionDelivery: "current-requester"` | Works, but OpenClaw's announce path **runs main's model** on the room's result |

**Why attempts 1 and 2 fail** [source: `runWithGatewayObservationScope`]. The Gateway aborts passive waits and reads when the `chat.send` request's work scope closes. That happens as soon as `chat.send` answers "started". The helper that would escape it, `runOutsideAsyncWorkScope`, is internal and not offered to plugins.

**What attempt 3 costs**
- Main's announce turn cost about **17k prompt tokens and 361-459 output tokens** per relayed turn.
- The room's answer then sits in main's transcript **as main's own words, with no taint mark**. That is a laundering path: the guard doesn't mark main for it.
- It also changed the meaning once. The room said the spawn was refused for lack of an approval route. Main restated that as "The rooms plugin spike didn't start", which was wrong: the spike ran, the job didn't.

**Even a zero-token router leaves a trace in main.** The `handled` text from `before_dispatch` (the acknowledgement) is stored in main's transcript, together with Adam's own words. That is small, and the words are Adam's own, but it isn't zero.

**Prompt tokens per turn** [measured, Haiku 5.5 on jorah-dev]

| Turn | Session | Prompt tokens | Output tokens |
|---|---|---|---|
| Plain main turn, cold (baseline) | main | 22,145 | 8 |
| Router acknowledgement ("Passed to the arm room.") | main | 0 (no model run) | 0 |
| Room turn, cold | arm | 17,808 | 140 |
| Room turns, later | arm | 18,373 / 19,724 / 24,954 | 10 / 217 / 297 |
| Announce of the room's result (completionDelivery) | main | 16,986 / 16,989 / 17,021 | 361 / 458 / 459 |
| Plain main turn after 4 relays | main | 23,369 (+1,224 over baseline) | 9 |

For scale, live main's cold voice turn is about 25.5k prompt tokens, and live main has sat at about 78k.

### 5. HUD and cost

**HUD**
- An agent room's key, `agent:<project>:main`, is that agent's main session, so it is **not sandboxed** under sandbox mode `non-main`. That makes it unlike a "+" HUD chat (`agent:main:dashboard:<uuid>`), which is sandboxed and can't run coding jobs.
- A room therefore needs no "+" chat. The HUD keeps one input box, the front door, and shows a room's transcript (`chat.history` of its key) next to main's acknowledgement.
- Rooms add no Telegram or voice cards to the HUD.
- Not yet known: whether the HUD's approval list shows a room agent's approvals.

**Cost**
- **Main side:** a relayed turn costs main nothing in model tokens when the reply returns in code. It costs a full main turn, about 17k prompt plus about 400 output, when the reply returns through announce.
- **Room side:** each room carries its own bootstrap and its own prompt cache. That was about 17.8k cold here with a one-file workspace; a real room with project rules will be larger.
- **Net:** project work stops growing main's 78k context, at the price of N caches that go cold separately.

## Recommendation: (b), one agent per project, routed and answered in code

**Why not (a), deep rooms:**
- A deep room's coding jobs and outside reads taint main [tested]. That is exactly what rooms are meant to prevent.
- A deep room is a child of main's current session, not a long-lived project room.

**Why not relaying through main's model:**
- completionDelivery and `sessions_send` both run main's model on project content. `sessions_send` is also blocked by the permission matrix [tested].
- completionDelivery measured about 17k prompt tokens per turn, laundered content into main and misreported a result once.

**What (b) gives**
- **Isolation:** read repos, taint and the cross-repo block stay per room [tested], and the room is unsandboxed for coding jobs.
- **Routing:**
  - Our own clients (voice service, HUD) route "<project>: …" straight to the room's key, which leaves main untouched.
  - Telegram, which is bound to main, goes through the `before_dispatch` router.

## Config preview (not applied; each item needs Adam's yes, and the guard change needs its own issue)

1. **Agent**: `agents.entries.<project>`, one per project, shaped as in `jorah-dev-rooms.patch.json5`:
   - `workspace`: a room workspace whose `AGENTS.md` says "only ~/work/<project>";
   - `model`: main's model;
   - `sandbox`: `{ mode: "non-main" }`.
2. **Guard settings**: add `agent:<project>:main` to `plugins.entries.jorah-guard.config.cleanSessionKeys`. On its own this changes nothing today [tested]. It only takes effect together with item 3.
3. **Guard change (code; not done here, because the brief keeps the rule unchanged)**:
   - **New setting:** `rooms: { <project>: { repo: "<project>" } }`.
   - **Trust:** a room run counts as Adam's own words only when the router started it for an owner turn. The router writes a one-time relay record keyed by run id into guard state, which the model can't write. With that in place, a room's first coding job needs no card, the same as main's.
   - **Repo limit:** a room may read only its own repo. Cloning or syncing another repo from a room is refused, so the cross-repo block becomes a backstop.
   - **Unchanged:** a room never marks main.
4. **Approvals**: add `<project>` to `approvals.plugin.agentFilter` (today it is `["main"]`), so that room cards reach Telegram.
5. **Router plugin**: `jorah-rooms`, built from `rooms-spike-plugin/`:
   - rooms come from the jorah-projects registry;
   - the acknowledgement costs 0 model tokens;
   - **no completionDelivery**;
   - the reply returns in code (open question 1).
6. **Voice**: the `resolve_session_key` allowlist (`services/jorah-voice/jorah_voice/core.py:468`) adds the registered `agent:<project>:main` keys, and the voice brain chooses the room key when a turn starts with a project name.
7. **Digests**: one Project digest automation per project, with `--agent <project>` (see question 3). The code-written one-line notice to Telegram stays.

## Open questions

1. **How the reply returns in code (this blocks Telegram rooms).** Two paths are worth a spike:
   - a plugin service (`registerService`) that waits for room runs outside any request scope and sends the room's text to the channel in code;
   - an upstream OpenClaw change: offer plugins `runOutsideAsyncWorkScope` or a plain-delivery mode for `subagent.run`.

   `chat.inject`, which appends a note to a transcript with no agent run, is only in the docs, and plugins can't call it.
2. **The approval route for room cards on live.** What does `mode: "session"` do for a run with no channel once the agent is in `agentFilter`? Does the HUD's approval list show room agents' approvals?
3. **A coding job from a room was never reached**: it was refused before it started. jorah-github is not loaded on jorah-dev.
4. **Cron retargeting** (`automations edit --agent/--session`) is docs-only, and the session key it resolves to is unknown.
5. **Telegram inbound through the router**: channels are off on jorah-dev, so the event fields for Telegram are expected but not measured.
6. **Voice prefix**: how "arm: …" reads after transcription (likely "Arm, …"), and so what the voice prefix match must accept.
7. **Overlap with Project mode.** `project_note` already passes Adam's verbatim words to a started project's runner. Is a room the project runner's chat, or a second channel next to it?
8. **The dev guard copy is stale** (2026-11-22). Redeploy it before the next jorah-dev run.

## Files

- `../../../plugins/jorah-guard/test/rooms.test.js`: 10 guard tests that pin today's rules for both shapes. They change no rule.
- `rooms-spike-plugin/`: the router used on jorah-dev, final version (attempt 3); the comments describe attempts 1 and 2.
- `jorah-dev-rooms.patch.json5`: the jorah-dev patch, now reverted.
- `drive.py`: the turn driver. It prints roles, short heads of the probe turns and usage numbers, and never config or secrets.
