# Draft: ACP coding runs are killed at about 6 minutes while still working

Status: draft, not posted. Adam decides whether to post it. Read "Checked in newer releases" first: this is probably fixed in 2026.11.10, so the better step may be an upgrade test, not a new issue.

## Summary

A Claude Code run started with `sessions_spawn` (runtime `"acp"`, mode `"run"`) is stopped by the session-controller watchdog about 360 s after it starts, even while the agent is calling tools, streaming text and making commits. The watchdog never sees the ACP run's activity as progress. There is no config key to lengthen the limit or exempt ACP runs, so any coding job longer than about 6 minutes is always lost.

## Version

OpenClaw 2026.11.6 (npm global install, Linux under WSL2). ACP backend: acpx with Claude Code.

## Steps to reproduce

1. From a main agent session, call `sessions_spawn` with `runtime: "acp"`, `mode: "run"` and a coding task that takes longer than 6 minutes (for example: make several commits in a repo, running a typecheck between them).
2. Watch the run. The agent keeps calling tools and writing files.
3. At start + 120 s the watchdog warns. At start + 360 s the run is stopped.

## Observed

- The child run ends with `cancelled: subagent run terminated`. The acpx record shows `[Request interrupted by user]` exactly 360 s after the prompt, then the session closes.
- The warning fires at exactly +120 s, so none of the tool calls, streamed text or commits before it counted as progress.
- Work in progress is cut off mid-file, and the run's final report never reaches the parent.
- Seen on two separate days with the same timing.

## Where in the code (2026.11.6 dist)

`dist/session-controller.operation-ChKFXfGt.mjs`:

- lines 513-516: `SESSION_WATCHDOG_WARNING_MS = 12e4`, `SESSION_WATCHDOG_ABORT_FLOOR_MS = 3e5`, `SESSION_WATCHDOG_QUIET_TOOL_MS = 9e5`, `SESSION_WATCHDOG_CLEANUP_MS = 6e4`
- line 584: abort window `Math.max(ABORT_FLOOR_MS, 3 * WARNING_MS)` = 300 s, plus 60 s cleanup = about 360 s
- line 853: the stop is raised with code `OPENCLAW_SESSION_WATCHDOG`

`dist/subagent-registry-DDY5YvCz.mjs` lines 152 and 366 turn the cancellation into `subagent run terminated`.

These are constants. `$(npm root -g)/openclaw/docs` has no setting for them.

## Expected

An ACP run that is still producing tool calls or text keeps running until its own timeout (acpx has one). Either:

1. ACP output events (text deltas, tool call results) count as progress for the watchdog of the run that owns them, or
2. a per-runtime setting, for example `acp.watchdog.abortMs`, lets an operator raise the limit for ACP runs.

## Proposed fix

Option 1. In the ACP turn runner, report each non-empty text delta and each tool call's terminal event to the reply operation's watchdog `progress()`. Keep the current stall detection for runs that only repeat status or empty events. Do the same for runs started through `sessions_spawn` and through the acpx harness, so both paths are covered.

## Checked in newer releases

Checked on 2026-12-02 with `npm view openclaw versions`, the GitHub release notes and `CHANGELOG/<version>.md` for 2026.11.7 to 2026.12.1, and the upstream source at tag `v2026.12.1`. Nothing was installed or run.

- **2026.11.10 (released 2026-11-25) says it fixes this for one path.** Its changelog: "Fixes active ACP replies being cut off by the 6-minute reply watchdog while tools are still streaming results", PR openclaw/openclaw#202276 (merged 2026-11-20). The PR makes the ACP session manager (`src/acp/control-plane/manager.turn-runner.ts`) report text, thought and tool-result events as watchdog progress. It names `/acp` sessions and bound ACP chats. At `v2026.12.1` the runner still has this (`createAcpTurnProgressReporter`). The installed 2026.11.6 does not (no match in its dist), as expected: 2026.11.6 came out on 2026-11-19, a day before the merge.
- **The acpx harness path is still open.** Issue openclaw/openclaw#195520 ("ACPX: the stalled-run watchdog stops long ACP turns after about six minutes") and its fix PR #195584 (`extensions/acpx/src/harness-attempt.ts`) were both open on 2026-12-02.
- **Not verified:** which of the two paths a `sessions_spawn` run with runtime `"acp"` and mode `"run"` takes. So it is unknown whether upgrading to 2026.11.10 or later fixes this case. Only a test run longer than 6 minutes on the newer version would show it.
- **No config key was added.** At `v2026.12.1`, `src/sessions/session-controller.watchdog-state.ts` still has the same constants (120 s warning, 5 min floor, 60 s cleanup) and the same `Math.max(floor, 3 * warning)`.

Suggested next step: test a 7-minute ACP run on 2026.11.10 (released 2026-11-25, so past the 7-day wait on 2026-12-02; 2026.11.11 and later are not yet). Upgrading needs Adam's yes. If it still stops at 360 s, post this draft, or comment on #195520 with the timings above, rather than opening a duplicate.
