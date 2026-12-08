# ADR 0021: Every HUD conversation is a full-trust thread; Main stays home

**Status:** accepted by Adam in chat on 2026-12-08 ("okay do C", relayed by the session that started
this build). Source and tests only at the time of writing. The live steps (Gateway config, rules
file deploy, HUD install) each wait for Adam's yes after a preview.

## Context

Adam's words (2026-12-08): "why do we have a main? why can't we make it so that each conversation
is treated as main so that it doesn't erase it".

Until now Jorah has one full-trust conversation, `agent:main:main`. OpenClaw runs agent `main` with
sandbox mode `non-main`, so every other key is sandboxed (no `deep` on the Max lane, no Claude Code
jobs), and the guard treats only `cleanSessionKeys` (default `["agent:main:main"]`) as Adam's own
chat (ADR 0011). That is why the HUD's "+" was changed to reset Main (`894f60e`): a "+" chat was
weaker. A reset keeps the session id, but the old conversation leaves the live context; the HUD
sidebar (`4fa1770`) can only show it read-only.

Facts checked on the PC, OpenClaw 2026.11.6 (read-only, 2026-12-08):

- **Per-chat sandbox opt-out.** `sessions.patch { key, sandboxMode: "off" }` turns sandboxing off
  for one idle session; `null` restores the configured policy. It needs `operator.admin` (the
  "Jorah HUD" device has it), persists across restarts and resets, isn't inherited by forks, and a
  creator role with `sandbox: "required"` still wins
  (`docs/gateway/sandboxing/modes-scope-and-backend.md`, "Per-chat sandbox opt-out"; decision in
  `dist/runtime-status-*.mjs`). There is no key-pattern or channel exemption in config.
- **Memory.** OpenClaw drops `MEMORY.md` only for subagent, cron, group and channel sessions
  (`dist/workspace-*.mjs`); an operator-created direct session gets every bootstrap file. "MEMORY.md
  in the main session only" is our own rule in `workspace/AGENTS.md`, not OpenClaw's.
- **Keys.** `sessions.create` accepts an explicit `key`; reserved endings are only `main`, `global`,
  `boot`, `sessions`. `dashboard:` keys get auto-archived after 7 days (`archiveDashboardAfter`);
  other keys don't. `sessions.list` has no key-prefix filter; clients filter by key themselves.
- **Concurrency.** One turn at a time per session; sessions run in parallel up to `maxConcurrent`
  (112 live). Each thread pays its own prompt-cache writes.
- **Resets.** `session.reset` (daily 04:00, idle 240 min, `session-reset.patch.json5`) applies to
  every direct key, so a thread would roll over too. `resetByType` can't tell a HUD thread from Main;
  `resetByChannel` keys on the session's delivery channel, which for Main can also be `webchat`.

## Options

| | Shape | Trade-off |
|---|---|---|
| A | Sandbox mode `off` for agent `main`, untrusted sources forced into a sandbox by role | Simple trust, but cron, hooks, subagents and the old dashboard chats would all run on the host. Rejected: widens far more than Adam asked. |
| B | Every conversation is Main; Telegram, voice and schedules move to threads too | No home for unattended work; heartbeat and reminders have nowhere fixed to land. |
| **C** | **Main stays home; each HUD conversation is its own full-trust thread** | **Chosen.** Needs a guard rule for the thread keys and a HUD flow that opts each thread out of the sandbox. |

## Decision

1. **Main stays home.** Telegram (`dmScope: "main"`), voice from the phone, heartbeat, reminders and
   schedules keep landing in `agent:main:main`.
2. **A thread is `agent:main:hud:<uuid>`**, lower-case RFC 4122 UUID, created by the Mac HUD with
   `sessions.create { key, agentId: "main", label }`, then `sessions.patch { key, sandboxMode: "off",
   expectedSandboxMode: null }`. Sandbox mode for agent `main` stays `non-main`, so every other
   non-main key (dashboard, cron, hooks, subagents, groups) stays sandboxed. If the patch fails, the
   HUD says so and doesn't send; it never falls back to a sandboxed thread silently.
3. **The guard treats a thread as Adam's own chat**, exactly like Main: one anchored predicate
   `^agent:main:hud:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`, run by agent
   `main`, replaces the four exact-match copies of `cleanSessionKeys`. A child of a thread
   (`agent:main:hud:<uuid>:subagent:…`) doesn't match and stays a child. All of ADR 0011's other
   checks still apply (owner flag, run id, typed line, no spoken or drive marker, not a child). Taint,
   cards, card routing and resets are already per key. The plugin setting `hudThreads: false` turns
   the rule off (only `cleanSessionKeys` count, as before).
4. **Memory.** `MEMORY.md` and `USER.md` load in threads (OpenClaw already does this). Jorah's rule
   becomes "your own chats: Main and HUD threads". Dreaming already reads every interactive session.
5. **"+" makes a new thread.** It no longer resets Main. `/new` typed inside a conversation still
   resets that conversation (OpenClaw's own behaviour). The sidebar lists Home (Main), then threads,
   newest first; opening one continues it with full history. Past Main conversations stay listed
   read-only as today. The layout installed with `4fa1770` stays; only rows for threads are added.
6. **Learning** counts a thread as Adam's chat, not as "sandboxed". Voice in an open thread goes to
   that thread (`resolve_session_key` learns the thread pattern).

## Security trade-offs

- **More unsandboxed sessions.** Each thread runs on the host like Main. The fence is the same as
  Main's: the guard's lanes, taint, cards and file-write checks apply per key; a thread that reads
  outside text is tainted on its own, without tainting Main or other threads.
- **Who can make a thread.** Creating a key needs a Gateway client that may write; opting it out of
  the sandbox needs `operator.admin`. The same clients can already type into Main today, so no new
  sender gains trust. Without the opt-out a thread would be sandboxed but still trusted by the guard,
  which is no more than Main gives the same sender.
- **Jorah can't make one for itself.** `sessions_spawn` makes subagent keys, which never match;
  `sessions_send` is limited to the chat's own coding job (`permission-matrix.json`); main has no
  shell. A brief Jorah writes never reaches a thread as Adam's typing.
- **Anchored match.** A prefix match would admit child keys, which inherit the owner flag. The
  predicate is anchored and the child check stays.
- **Less trust stays less.** Dashboard, shared, cron, hook, subagent, probe and warm-up keys, a room's
  non-main keys and any group, channel, thread or topic key keep today's treatment; the existing
  guard tests that use dashboard keys as the less-trusted case stay.
- **Cost.** Each active thread pays its own cache writes. Threads idle in the sidebar cost nothing.

## Open: resets (live step, Adam decides)

With today's config a thread rolls over at 04:00 or after 4 hours idle. The transcript stays and the
HUD shows it, but Jorah's live context starts fresh. Choices for the config step:

- **R1, keep as is.** Simplest; a thread forgets its context overnight like Main.
- **R2, `resetByChannel.webchat: { mode: "idle", idleMinutes: 10080 }`.** Threads keep context for a
  week. It also applies to Main whenever Main's last message came from the HUD, and long sessions cost
  more cache (the reason for `session-reset.patch.json5`). Test on `jorah-dev` first.

## Later steps (not in the MVP)

- A short index of open threads that Jorah can see (needs `tools.sessions.visibility` beyond `tree`,
  a guard check, and a taint decision for reading another thread).
- Rename, pin and archive a thread from the sidebar (`sessions.patch` label, pinned, archived).
- Pinned threads are exempt from `maxDiskBytes` pruning; decide whether to pin by default.

## Consequences

- ADR 0011's "a '+' chat isn't Adam's typing" is replaced by this ADR for `agent:main:hud:<uuid>`.
- ADR 0015's "agent:main:main only" for the signed line extends to threads when that line goes live.
- `HUDModel.swift` (protected under ADR 0019) changes in this reviewed build-session commit; ADR 0019
  limits Jorah's own coding jobs, not build sessions.
