# Issue #26: the media worker, source and tests (2026-12-01)

**Tier reached: source and unit tests.** Nothing was installed, started or changed on the PC or the
live Gateway. Open: install (`--only worker`), launch (heartbeat), the GPU probe on the PC, the
end-to-end run on a synthetic take in scratch, the `jorah-video` Gateway plugin, and Adam's first
real take reviewed in Studio.

## What was built

- **The worker**, `services/jorah-media/worker` (user `jorah-media`, `deploy/jorah-media-worker.service`).
  For each take the intake marked ready: `jorah-roughcut prepare`, the cut (Jorah's request, else the
  existing selection, else the default cut: last take of each retake, filler-only phrases dropped),
  `jorah-roughcut run`, `jorah-leakgate render` on the final file with its transcript, then
  `renders/<take>/` as the pack reads it, checked with `jorah-leakgate cleared` before it is moved
  into place. Thumbnails: with `edit/thumbnail.json` (text and frame time), #28's
  `jorah-graphics thumbnails --check-video` makes `thumbnail-1..3.jpg` and a 6 s check clip; the leak
  gate must pass that clip before they are copied (else `blocked`); without a spec or the graphics
  part, `render.json` records them as missing. `overlays.json` is an input (a change re-runs the take) and
  `render.json` records whether it exists and how many overlays the EDL applied.
- **The contract fix.** `pack.py` read a nested `{"leak": {…}}` gates file that the leak gate never
  writes. It now reads the leak gate's own flat `jorah-media/leak-gate@1` record (status pass, no
  hits, `render.sha256` equal to the file). `services/jorah-leakgate/tests/test_pack_contract.py`
  writes a record with the real `gate.check`/`gate.write` and reads it with the real `pack.leak_gate`.
- **Jorah's tools**, `plugins/jorah-video`: `video_status` (shaped: no messages or file names),
  `video_transcript` (capped, marks the chat) and `video_select` (phrase IDs only, written to
  `requests/<take>/selection.json`). Guard classes in `config/permission-matrix.json`; the arm room
  denies all three.
- **Status for Adam.** `jorah-studiod` adds each take's worker record and the worker's liveness
  (`docs/contracts/jorah-studio-v1.md`); the HUD's Studio list shows "render: …" per take, the stop
  or failure message, "thumbnails: missing", and "Media worker: …" when the worker isn't running.
  Green only for a render ready for review. No Telegram or voice notification.
- **Install**: `scripts/pc/install-video-tools.sh --only worker` (its own block), with `--dry-run`
  and `--undo`. Runbook: `docs/runbooks/youtube.md`, "The media worker (#26)".

## Tests (this machine, macOS; `just check` passed)

| Suite | Result |
|---|---|
| `services/jorah-media/worker/tests` | 31 passed: intake states, the full path with the real `gate.cleared` and `pack.leak_gate`, Jorah's cut replacing the default, every stop (roughcut checks, leak fail and unknown, a record for another file, `cleared` saying no, the file changing after the gate), thumbnails (published only after their check clip passes the leak gate; blocked on fail or unknown; missing without a spec), failures and their retry limit, selection checks, the probe, config |
| `services/jorah-studiod/tests` | 18 passed, among them a stop never shown as ready and a dead worker said so |
| `services/jorah-youtube/tests` | 66 passed |
| `services/jorah-leakgate/tests` | 52 passed, 4 skipped (as before), the 3 new contract tests among them |
| `plugins/jorah-video/test` | 7 passed: no free text in status, unknown never success, links refused on every path, IDs checked, nothing written on refusal |
| `plugins/jorah-youtube/test` | 14 passed (the pack test's gates file moved to the flat record) |
| HUD `swift test --filter StudioTests` | 14 passed |

## Known limits

- The roughcut venv is CPU-only, so the worker's CUDA probe will report failed on the PC. NVENC is
  probed separately with a 1-second 4K encode.
- Overlays are composited by roughcut since #28 (63c46fa), so the worker's leak gate OCR covers them.
  Nothing writes `edit/thumbnail.json` yet: Adam or a later tool must (Jorah's tools don't).
- A stopped take waits for a changed input (a new cut, a denylist or gate config change, a hand edit,
  overlays). It isn't retried on a timer.
