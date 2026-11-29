# #25 and #27: Rec.2020 HDR tests on the PC, 2026-11-29

Adam, 2026-11-29: "I changed it and I will use the rec.2020 hdr". The intake now reads HLG and PQ
from the clip's tags, tone-maps their proxies to Rec.709, and no longer needs the Apple Log LUT;
the rough cut tone-maps the 4K master the same way (ADR 0013, the 2026-11-29 line).

## Tier reached: tests on the PC (as jorah, from a temporary folder, nothing installed)

The uncommitted source was copied to a `mktemp -d` folder as the `jorah` user and run there. Nothing
under `/opt/jorah` changed, and nothing was installed.

```text
services/jorah-ingestd:  Ran 39 tests ... OK
{"encoder": "h264_nvenc", "fallback": null}
{"hlg_encoder": "h264_nvenc", "fallback": null}
services/jorah-roughcut: Ran 39 tests ... OK
```

- `RealFfmpegTest.test_hlg_proxy_is_tone_mapped` ran, not skipped: a 4K 10-bit HLG `testsrc2` clip
  went through the real `zscale` and `tonemap` (Hable) chain to a 1080p H.264 proxy tagged BT.709
  (primaries and transfer), on NVENC, with no fallback.
- The PC's ffmpeg is 6.1.1 (Ubuntu 24.04's build) and lists `zscale`, `tonemap`, `tonemap_opencl`,
  `libplacebo` and `colorspace`.
- Speed on a 4 s 4K 10-bit HLG test clip:
  - the proxy chain (scale to 1080p, then the tone-map): 88 fps, 2.83x real time;
  - the master chain (the tone-map at 4K): 42 fps, 1.35x real time, so a 10-minute take renders in
    about 7.5 minutes.

On the Mac (no ffmpeg) the same suites pass with the real-ffmpeg tests skipped.

## Still open

- Real footage from Blackmagic Camera set to Rec.2020 HDR: whether it tags HLG or PQ, whether it
  carries Dolby Vision side data, and how the Hable tone-map looks on skin and sky.
- The install (`scripts/pc/install-ingestd.sh`), the unit's sandbox, and the device gate in
  `docs/runbooks/video-intake.md` (part 4 step 4).
