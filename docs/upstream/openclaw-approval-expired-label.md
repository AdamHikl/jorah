# Draft: an expired plugin approval is reported as "no approval route"

Status: draft, not posted. Adam decides. An open upstream issue already covers this (see "Checked in newer releases"), so a comment there with this evidence is probably better than a new issue.

## Summary

When a plugin's `before_tool_call` asks for approval and nobody answers before the timeout, the tool call fails with `Plugin approval unavailable (no approval route)`. That is the same text as a real missing route. The agent then tells the user that approvals can't reach them, when the card was shown and simply expired. The plugin's `onResolution` also gets `cancelled`, not `timeout`, so a plugin can't tell the two apart either.

## Version

OpenClaw 2026.11.6 (npm global install, Linux under WSL2). Main agent on the claude-cli backend. Approval cards shown in a paired desktop client.

## Steps to reproduce

1. A plugin's `before_tool_call` returns `requireApproval` with `timeoutMs: 300000` (5 minutes).
2. Trigger the tool from an agent turn. The approval card appears in the client.
3. Don't answer it.

## Observed

- After 5 minutes the tool result is `Plugin approval unavailable (no approval route)`.
- The Gateway's approval store records the same request as `status=expired`, `terminal_reason=timeout`, not as a missing route.
- The plugin's `onResolution` is called with `cancelled`.
- Three separate cards behaved this way. Only one real missing-route case was ever seen on this install.

## Where in the code (2026.11.6 dist)

`dist/agent-tools.before-tool-call.wrapper-CtOXPH5l.mjs` lines ~662-672: when the request response carries a `decision` field and it is `null`, the code always calls `notifyPluginApprovalResolution(..., CANCELLED)` and returns the failure with `fallbackReason: "Plugin approval unavailable (no approval route)"` and `noRoute: true`. A timed-out request also comes back as `decision: null`, so it takes this branch.

Related limit: `MAX_PLUGIN_APPROVAL_TIMEOUT_MS = 6e5` (10 minutes) in `dist/plugin-approvals-DAqwCYQr.mjs` line 6 (default `12e4`, line 5). The wrapper clamps `timeoutMs` to it (line 480). So a card can never wait longer than 10 minutes, which makes timeouts common when the user is away.

## Expected

- A request that expired unanswered fails with the plugin's `timeoutReason` if set, or a clear default such as `Plugin approval expired after 5 min with no answer`.
- `onResolution` gets `timeout`.
- `no approval route` is used only when no client or channel could show the card.

## Proposed fix

In `requestPluginToolApprovalDecision` (upstream `src/agents/agent-tools.before-tool-call.approval.ts`), when the immediate decision is `null`, check why: if the approval record ended with `terminal_reason: timeout` (or the gateway returns an explicit `expired`/`timed_out` state), resolve as timeout, use `timeoutReason`, and call `onResolution("timeout")`. Keep the no-route text for the real no-route case only. Optionally, let the gateway return the terminal reason with the null decision so the wrapper doesn't need a second lookup.

## Checked in newer releases

Checked on 2026-12-02 with `npm view openclaw versions`, the GitHub release notes and `CHANGELOG/<version>.md` for 2026.11.7 to 2026.12.1, upstream source and the upstream issue tracker. Nothing was installed or run.

- **Not fixed in 2026.12.1 or on `main`.** `src/agents/agent-tools.before-tool-call.approval.ts` lines 398-410, at both tag `v2026.12.1` and `main`, still map an immediate `decision === null` to `CANCELLED` and the "no approval route" text.
- **Already reported upstream:** openclaw/openclaw#205267, "An in-process plugin approval that times out reports 'no approval route' and drops the plugin's timeoutReason" (opened 2026-11-25, open). A maintainer review comment says current main still has the defect and a repair candidate exists but has conflicts.
- **Nearby changes that do not fix it:** 2026.11.10 (also listed in 2026.12.1), PR #201968, stops node plugin approvals from being turned into null decisions by re-checks partway through (a different cause of `null`). 2026.11.10 stops expired approval pages from claiming a decision was recorded (the web page, not the tool result).
- **Not verified:** whether the open repair candidate for #205267 would also call `onResolution("timeout")`. The 10-minute cap is unchanged in the changelogs read; the constant itself was not re-checked in newer source.

Suggested next step: add the evidence above as a comment on #205267 (the store showing `terminal_reason=timeout`, and `onResolution` getting `cancelled`), rather than filing a duplicate.
