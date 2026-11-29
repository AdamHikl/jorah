# jorah-graphics

Overlays for Jorah videos, drawn with Pillow and numpy and encoded by ffmpeg. This is the renderer behind the approved silent 4K mock (issue #25 deliverable, 2026-11-28), moved into the repo for issue #28.

## Overlay spec (v1)

The EDL hands the engine a JSON spec:

```json
{"version": 1, "width": 3840, "height": 2160, "fps": 30, "duration": 10,
 "background": "studio",
 "footer": ["left text", "right text"],
 "overlays": [{"type": "lower_third", "start": 7, "end": 10, "name": "Adam", "role": "Building Jorah"}]}
```

- `background`: `studio` is the mock's dark gradient. `transparent` renders with alpha, for laying over camera footage (`--alpha` gives a ProRes 4444 `.mov`).
- Overlay types and their parameters are the keyword arguments in [`jorah_graphics/overlays.py`](jorah_graphics/overlays.py):
  - `title_card`: `title`, plus optional `kicker`, `subtitle` and `accent`.
  - `lower_third`: `name`, plus optional `role`, `accent` and `side`.
  - `code_callout`: `lines`, plus optional `title`, `caption`, `side` and `step`. `$ ` lines type in, `#` lines are dim, `OK`/`PASS` lines are green and `ERR`/`FAIL` lines are red.
  - `diagram`: 2 to 6 `nodes` (`label`, `sub`, `color`), plus optional `heading`, `kicker`, `accent` and `step`.
  - `captions`: `segments` (`start`, `end`, `text`, with times relative to the overlay), plus optional `size`.
- Validation fails closed. An unknown key, type, parameter or colour, or a time outside the scene, is an error.
- Sizes are the 4K values scaled by `width / 3840`, so the same spec previews at 1080p.

## Commands

```bash
python3 -I services/jorah-media/graphics/bin/jorah-graphics validate scenes/compare-10s.json
python3 -I services/jorah-media/graphics/bin/jorah-graphics render SPEC -o out.mp4 [--encoder h264_nvenc|hevc_nvenc|libx264] [--alpha]
python3 -I services/jorah-media/graphics/bin/jorah-graphics mock -o mock.mp4          # the 120 s approved mock
python3 -I services/jorah-media/graphics/bin/jorah-graphics stills SPEC -o dir --at 1.8 5.5
python3 -I services/jorah-media/graphics/bin/jorah-graphics hashes SPEC               # per-frame pixel SHA-256
python3 -I services/jorah-media/graphics/bin/jorah-graphics compare SPEC -o dir [--hf-bin ... --hf-project ... --gsap ...]
```

Exit codes: 0 means OK, 1 means an invalid spec or a failed encode, and 2 means a missing file.

## Fonts

The renderer looks for Inter and JetBrains Mono, then DejaVu, Arial and Menlo, and finally falls back to Pillow's built-in font. `compare` records which fonts it used, so a run with a fallback font is visible in the results.

## HyperFrames twin

`hyperframes/compare-10s/index.html` is the same 10 s scene written for HyperFrames, by hand, for the #28 spike. It loads GSAP from `assets/`, never from a CDN. `compare` copies a local `gsap.min.js` there and runs HyperFrames inside `unshare -rn` (no network) with telemetry, the update check and skills sync turned off. Results and the engine recommendation are in `docs/evidence/28/`.
