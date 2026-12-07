# HUD voice memo: first live test (2026-12-07)

First live use of HUD voice-memo attachments (PR #41, HUD installed at `e6c5bf1`).
The memo's content is private and is not recorded here.

## Setup

- Mac HUD, conversation `agent:main:main` (reset by Adam at 09:18:47).
- Memo: one `.m4a`, 77 s, 2 ch AAC 48 kHz, 1.2 MB. Adam attached it by drag and drop with a one-line request.
- Gateway: OpenClaw 2026.11.6, profile `jorah`, `tools.media.audio` = `jorah-transcribe` (local Parakeet on the PC's CPU).

## Result: works

| Check | Result | Evidence |
|---|---|---|
| Attachment reached the Gateway | yes | `09:20:23.206 warn gateway attachment …m4a: mime mismatch (audio/mp4 -> audio/x-m4a)`, then `Offloaded attachment (audio/x-m4a). Saved: media://inbound/…m4a` |
| Transcribed for the agent | yes | Jorah's reply quotes a mis-heard word that also appears in Claude Code's separate local transcript of the same file |
| Time from send to reply | about 22 s | user line 09:20:23, `slow chat send 5513ms stage=startup … replyInitialization=4919ms`, first output at `totalMs=15029`, reply done 09:20:45 |
| Local-only transcription | yes | Claude Code's check transcript ran `jorah-transcribe` on the PC as `jorah`: 77 s of audio in 6 s, exit 0; that temp copy was deleted afterwards |
| Cards | none | the turn needed no approval |

## Findings

1. **MIME mismatch warning.** The HUD sends `.m4a` as `audio/mp4`, and the Gateway corrects it to `audio/x-m4a`. It's harmless, but the HUD could send `audio/x-m4a` to stop the warning.
2. **No transcription log line.** At info level, the Gateway logs nothing for the `tools.media.audio` run: no start, duration or exit. It looks to be inside `replyInitialization` (4.9 s). A failed transcription would therefore be hard to diagnose from logs.
3. **History drops the file.** After a reload, the HUD history (`jorah_hud_drive.py --json read`) shows the user line with `files: []`, so the memo is not visible in the reloaded chat. Whether the 🎙 line showed live was not checked.
4. **The memo stays on the PC.** The offloaded copy remains under `media://inbound/`. No retention rule was checked.
5. Main ran this turn on `claude-haiku-5-5` (`cli live session start: provider=claude-cli model=claude-haiku-5-5`).

## Tiers

- Source, install, launch: done earlier (2026-12-06).
- Signed-in live acceptance of send → transcribe → reply: **passed once**, with one memo under 15 min.
- Not tested: memos over 15 min, `.caf`/`.wav`/`.mp3`/`.opus`, files near 18 MB, two memos in one message, a transcription failure path.
