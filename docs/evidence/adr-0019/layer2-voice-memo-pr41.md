# ADR 0019 layer 2, first real run: Jorah adds HUD voice memos (PR #41), 2026-12-06

Tier reached: **merged, installed, launched, used live** (HUD `e6c5bf1`; live use in
`voice-memo-test.md`). Built and tested on the Mac by Claude Code, not by Jorah (layer 3 deferred).
Private content removed: no conversation text beyond the request, no memo content.

## Who did what

| Step | Who | Result |
|---|---|---|
| Request in Main (drive mode, marked as typed by Claude Code) | Claude Code, Adam's words | "voice memo from iPhone → HUD → transcribe → talk → document" |
| Plan: read hud-brief and coding-brief, spot the protected send path | Jorah | planned new files only, protected hook to come back to Adam |
| Transcription and ffmpeg answers | Claude Code (operator) | already exist on the PC (`tools.media.audio`, `jorah-transcribe`, `/usr/bin/ffmpeg`); Jorah's sandbox can't see them |
| Project registry | Claude Code, Adam's yes | `jorah` added to `~/.config/jorah-projects/projects.json` (backup `.bak-20261206`); Jorah refused to use `jorah-arm` instead |
| Coding job `hud-voice-memo-attach` | Jorah (runner job, 9 min, 68 turns) | 3 commits, 5 paths under `clients/mac-hud/`, none protected, gitleaks clean, exact protected hook written in the report |
| Push and draft PR | Jorah, 3 cards for Adam (2 PR cards expired unanswered) | branch pushed, PR #41 opened as draft |
| Build and tests | Claude Code | compiled first try (1 Sendable warning); 158 XCTest + 14 Swift Testing pass |
| Review | Claude Code subagent | nothing serious; fence clean; minor findings below |
| Protected hook (`HUDModel.swift`, ~20 lines) | Claude Code, signed off by Adam in chat | `8ed811a`: send carries the memo, shared frame budget, never to a room, memo back on failure, 300 s ack |
| Merge and install | Claude Code | `e6c5bf1` (merge, PR #41 shows merged), `just mac-hud-install`, relaunched |

## Gaps found (fixed or open)

1. **No `jorah` project in the coding-job registry.** hud-brief assumes it. Fixed by hand (above).
2. **Own-repo push from a marked chat was refused**, and hud-brief's own end-of-job check marks the
   chat, so no HUD push could ever pass. Fixed: ADR 0019 D9, `75ef13a` (a card instead).
3. **A reset didn't clear Main's mark**: three `sessions.reset` calls at 19:52 succeeded, but Main
   stayed marked ("worker result: youtube_channel"). The guard did log them (`before_reset` rows at
   18:52Z, UTC); the mark came back from a clean `deep` child asked earlier under the same
   sessionId, which a reset keeps. Fixed at source 2026-12-07 (`fbae8ba`): a reset ends those marks.
4. **hud-brief requires `hud_build`/`hud_test`**, which don't exist while layer 3 is deferred; the
   job reported "not built" honestly. Open: a no-runner mode in hud-brief.
5. **Cards don't say what and why** in plain words (Adam, 2026-12-06). Fixed at source 2026-12-07:
   every guard card opens with "If you allow: …", then why it asks (`plugins/jorah-guard/lib/policy.js`).
6. Review findings in Jorah's code, minor, open for a follow-up job: Sendable capture warning
   (`VoiceMemoViews.swift` ~62), notes from one drop overwrite each other (`HUDView.swift` ~539/558),
   a FIFO or special file could block the read (`VoiceMemoViews.swift` ~128), a stale picture note
   after an audio-only drop; and from the live test: send `.m4a` as `audio/x-m4a`, history reload
   drops the file.
