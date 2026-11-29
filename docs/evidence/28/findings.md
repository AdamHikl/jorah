# #28 graphics engine spike: findings (2026-11-29)

Status: the PIL side was measured on the PC. The HyperFrames side has **not run**, because its install is waiting for Adam's yes. Every HyperFrames number below is unknown, not zero.

## What was built

- `services/jorah-media/graphics/`: the PIL mock renderer, moved into the repo as a package (`jorah_graphics`).
  - Overlay spec v1, with validation that fails closed.
  - Five overlays: title card, lower third, code callout, diagram and captions.
  - Opaque mp4 output through NVENC or libx264, and transparent ProRes 4444 `.mov` output.
  - The 120 s approved mock (`mock`), plus stills, frame hashes and the `compare` harness.
- `scenes/compare-10s.json`: the 10 s comparison scene at 3840 × 2160 and 30 fps. A title card runs 0-3.6 s, a code callout 3.6-7.6 s and a lower third 7-10 s.
- `hyperframes/compare-10s/index.html`: the same scene, hand-written as a HyperFrames composition. It loads GSAP locally and has no remote URLs; a test checks this.
- 25 unit tests in `just unit`. They pass on the Mac (where the ffmpeg test is skipped, since there is no ffmpeg) and on the PC (25 of 25, the ffmpeg decode test included).

## PIL measurements (PC, WSL, 28 threads, 6 workers, h264_nvenc)

| | Result |
|---|---|
| 10 s compare scene at 4K/30 (300 frames, 172 unique) | 10.4 s and 9.6 s wall time, so about real time |
| Peak RAM of the process tree | 2.9 GB and 3.6 GB |
| Determinism | Pixel hashes of all 300 frames were the same across two builds, and the two mp4 files were byte-identical (`a6ea4275…`) |
| Hashing all 300 frames | 9.0 s |
| 120 s approved mock, rebuilt from repo code | 93.2 s for 3600 frames (1555 unique), against the 95 s baseline from #25 |
| Fonts on the PC | Open Sans and Ubuntu Mono, the same as the mock. Inter and JetBrains Mono are not installed there. |

The raw results are in `pil-4k-10s.result.json`, and `pil-stills.jpg` shows the stills at 1.8 s, 5.5 s and 8.8 s.

## HyperFrames (0.9.80): what is known without installing it

- **Licence:** Apache-2.0. The tree has 126 packages, mostly MIT, Apache and ISC. sharp's prebuilt libvips binaries are LGPL-3.0, linked dynamically, which is fine for our own use.
- **GSAP** (the animation library its compositions use) is **not open source**. It is free under GSAP's own standard licence, which has terms of its own. Adopting it means accepting that licence.
- **Network at runtime:**
  - PostHog telemetry is on by default and turned off with `HYPERFRAMES_NO_TELEMETRY=1`.
  - It checks for updates and syncs skills.
  - Its templates load GSAP from jsdelivr and fonts from Google.
  - The harness turns all of that off and runs it in `unshare -rn`, but every new composition would need the same care.
- **Pace of change:** 0.9.80 came out on 2026-11-22, and 0.9.106 came out on 2026-11-29. About 26 releases in a week means the 7-day dependency rule always lags behind, and the API may move.
- **Weight:** about 26 MB of npm packages plus a pinned headless Chrome of about 100-150 MB. Each render starts Chrome workers, so RAM use is likely higher than PIL's, but that is unmeasured.
- **Still unknown until the install:** 4K render time, peak RAM, whether two runs give identical frames, and whether it renders at all with the network off.

## Risks compared

| | PIL (in repo now) | HyperFrames |
|---|---|---|
| Dependencies | Pillow and numpy, already licence-checked | Node, Chrome, 126 npm packages, GSAP's own licence |
| Network | None | Off only with env vars and `unshare` |
| Determinism | Proven (identical hashes and mp4s) | Unknown |
| Speed at 4K | About real time for overlays, 120 s in 93 s | Unknown |
| Look and feel | The approved mock, but hand-drawn: no CSS layout, blur or real typography features | Full CSS and HTML, so layouts are easier to iterate on |
| Who edits scenes | JSON spec, so Jorah can write it | HTML and JS, more expressive but a larger surface to review |

## Recommendation (the choice is Adam's)

**Keep PIL as the engine for #29-#34.** It is in the repo, offline, deterministic, and fast enough that the 120 s mock renders faster than real time. Its five overlay types cover what the EDL needs now.

Run HyperFrames as a **measured spike only**, on Adam's yes: the install preview is ready, and `jorah-graphics compare --hf-bin …` fills in the unknowns above without other changes. Reconsider it only if it renders offline, gives identical frames across runs, and brings something PIL can't do cheaply, such as rich layout or animated charts. Even then, GSAP's licence and the release pace argue for pinning a version and wrapping it behind the same JSON spec rather than letting scenes become free-form HTML.
