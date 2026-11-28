# #29 video leak gate: source and tests (2026-11-28)

Tier reached: **source and unit tests.** Not installed, not deployed, not run on a real render.

| Where | Result |
|---|---|
| Mac, `just check` | pass; `services/jorah-leakgate/tests`: 49 tests OK, 4 skipped (no ffmpeg, no tesseract) |
| PC WSL `jorah`, copied to a temp folder, removed after | 49 tests OK, 2 skipped (`RealOcrTest`: tesseract not installed) |
| PC, real ffmpeg | interval frames at 0, 0.5 … 2.5 s, one scene frame at ~1.7 s across 1.5 s chunks, every PNG deleted, canary frame drawn |
| PC and Mac, real gitleaks 8.30.1 with `.gitleaks.toml` | run-time keys found when wrapped across lines and split by spaces; clean text passes; an empty config fails the canary (unknown, not pass) |

Fail-closed cases covered by fakes (`FailsClosed`, 13): no denylist, unsafe denylist modes, a
symlinked denylist, an empty or malformed denylist, OCR missing, the OCR canary not read, an OCR error
on one frame, too few frames, gitleaks missing, gitleaks missing its canary, a missing or bad
transcript, a missing render. Each one is `unknown`, exit 2, never `pass`.

Planted fixtures (`PlantedFixtures`): a 4K terminal key, 12 px text with OCR look-alikes, a
tailnet host, a spaced IP, a scene-only frame, a key spoken across segments, a spoken IP and chat id.
Every value is made up at run time; the tests check that no value appears in `gates.json`.

Open: the tesseract install (Adam's yes), `RealOcrTest` recall on the PC, `/etc/jorah-media`
config and the private denylist (Adam), and the gate in the #31 upload pack.
