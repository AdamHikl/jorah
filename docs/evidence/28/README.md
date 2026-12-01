# #28 evidence: overlays and thumbnails on the PIL engine

Date: 2026-12-01. Code: 63c46fa (overlays, thumbnails, install part) and 0ce6330 (short cards build in
fully, format gate fix), deployed to the PC with `scripts/pc/deploy_reviewed.py` from 0ce6330.

## Tiers

| tier | state |
|---|---|
| source + unit tests | pass (`just check`, graphics 41 tests, roughcut 73) |
| install on the PC | done: `install-video-tools.sh --only graphics` (Adam's yes); wrapper `/opt/jorah-tools/graphics/bin/jorah-graphics` runs the deployed code |
| real ffmpeg render on the PC | pass: synthetic scratch take, every overlay type, 3 thumbnails (run 3 below) |
| a real take of Adam's | **open**: no real footage has gone through overlays yet |
| leak gate inside the pipeline | **open**: belongs to #26 (the worker runs it; this test ran it by hand) |

## What ran

[`scratch28.py`](scratch28.py) ran as `jorah-media` in a `/tmp/roughcut-*` folder (never
`/srv/jorah-media`), with the deployed roughcut and graphics, the real ffmpeg (encoder `h264_nvenc`)
and a fake transcriber (synthetic words, so no Whisper). The source was 20 s of 3840x2160 BT.709 synthetic
video with a sine tone, eight script lines, one segment per line, and eight overlays: title card, number
card, lower third, before/after (rows), still full, still pip, insert full, insert pip (`in_s` 1.0).
The scratch folders were deleted afterwards.

## Run 3 (the result): all measurable gates pass, leak gate passes

- Master `render/final.mp4`: 15.805 s, h264 High 3840x2160 yuv420p 30/1, bt709 primaries, transfer
  and matrix, tv range, one AAC 48 kHz stereo stream (inserts are muted), 8.2 MB.
- Roughcut gates ([`result.json`](result.json)): duration, word_integrity, loudness (I -14.10 LUFS, TP
  -9.80 dBTP), picture, pops, **format** and captions pass. content_match and av_sync are **unknown**:
  the test did not re-transcribe the render (no Whisper on synthetic tones). Unknown, not pass.
- Overlay windows (from `edit/edl.json`): t1 0.10-1.83, t2 2.07-3.80, t3 4.03-5.80, t4 6.03-7.77,
  t5 8.00-9.73, t6 9.97-11.70, t7 11.93-13.67, t8 13.90-15.63 s.
- Stills ([`stills/`](stills), sheet [`stills-sheet.png`](stills-sheet.png)), each 70% into its
  window, 960x540: every card fully built (the number card's caption, all three before/after rows
  in both columns); the lower third sits over the picture; pips in the right corners.
- Thumbnails ([`thumbnails/`](thumbnails), sheet [`thumbnails-sheet.png`](thumbnails-sheet.png)) from
  the frame at 1.95 s: three layouts (bleed, panel, close), 1920x1080 JPEG, 122048 / 102461 / 117249
  bytes, distinct SHA-256 in `thumbnails.json`.
- Leak gate (`jorah-leakgate render`, tesseract 5.3.4, 32 of 32 frames read, 6 denylist entries):
  **pass** on the master with `master.srt` ([`leakgate-master.json`](leakgate-master.json)) and on the
  thumbnails' check clip ([`leakgate-thumbnails.json`](leakgate-thumbnails.json)).

## Earlier runs, and what they changed

- **Run 1** (testsrc2 background, code 63c46fa): stills at mid-window caught cards mid-animation; a
  1.7 s window ended before the before/after "after" column and the number card's caption had come
  in. Fixed in 0ce6330: rough-cut card specs set `fit_build`, which squeezes each card's build-in into
  the first 55% of its window. The format gate was **unknown** because it looked for ffprobe's
  `color_trc` field, which ffprobe JSON calls `color_transfer` (a #27 bug, fixed in 0ce6330; it
  affects every real render, not just overlays). Leak gate passed.
- **Run 2** (testsrc2 again, after the fix; [`run2-leakgate-fail/`](run2-leakgate-fail)): all
  roughcut gates with data passed, format included, but the **leak gate failed on the master**: rule
  `email-address`, one frame at 5.50 s. The frame ([`frame-5.50s.png`](run2-leakgate-fail/frame-5.50s.png))
  holds only the synthetic lower third and testsrc2's pattern. Tesseract on testsrc2 frames around
  5.5 s returns stray `@` characters from the moving lines and checkerboard, so the hit is OCR noise
  on the test pattern, not a card. The gate was not changed or bypassed. Run 3 repeated the test on a
  calmer moving background (`gradients`), and it passed.

What run 2 means for real takes: a busy background (patterned shirt, screen, texture) can make the
OCR see an address that is not there, and the gate then stops the upload. That is the safe
direction, but Adam may meet it; the hint names only the rule, the time and the length.

## Not covered

- No real take, no re-transcript (content_match, av_sync unknown), no Resolve import of the `.otio`
  with overlays, no upload. HyperFrames was not installed (PIL engine only, as briefed).
