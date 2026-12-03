# jorah-roughcut: Jorah's transcript rough-cut pipeline

Turns a ready spooled take from `services/jorah-ingestd` into a phrase-packed transcript, compiles
the model's phrase-ID selection and Adam's hand overrides into a frame-accurate EDL, renders 4K
BT.709 MP4 with Mac WAV audio and sidecar captions, verifies quality gates, and exports an
OpenTimelineIO timeline for DaVinci Resolve (ADR 0013, issue #27).

Python 3.12+ standard library only (`dependencies = []`). `faster-whisper` and `opentimelineio`
are optional and imported lazily when needed.

- `jorah_roughcut/take.py`: validates `take.json` (`jorah-media/take@1`, `status == "ready"`, `pair.status == "ok"`)
  into typed `Clip` records with exact ffmpeg fraction rates (`30000/1001`, `24000/1001`, `60000/1001`,
  or `N/1`) and teleprompter sidecar script lines.
- `jorah_roughcut/silence.py`: runs and parses `ffmpeg silencedetect` to compute silence intervals and
  speech regions.
- `jorah_roughcut/transcribe.py`: `Transcriber` protocol, lazy `FasterWhisperTranscriber` (`vad_filter=False`,
  filler-preserving `initial_prompt`), 16 kHz mono WAV extraction, SHA-256 WAV transcript cache,
  WAV-to-clip time shifting, and two-signal filler suspects (explicit filler words plus
  un-transcribed speech regions).
- `jorah_roughcut/pack.py`: groups words into phrases across silences `>= 0.5 s` with global IDs (`p0001`..),
  tags near-duplicate retake clusters (`r01`.. with `last_in_cluster`), attaches teleprompter script
  lines (`L<n>`), and writes `edit/phrases.json` and `edit/takes_packed.md`.
- `jorah_roughcut/compile_edl.py`: compiles `edit/selection.json` (phrase IDs only, never model timestamps)
  and optional `edit/overrides.json` into `edit/edl.json`, enforcing word-boundary integrity after
  frame snapping, source checksums, non-overlapping clip frames, and duration tolerances.
- `jorah_roughcut/render.py`: builds and runs per-segment 4K BT.709 renders (HLG or PQ tone-mapped with
  `zscale` and `tonemap` (Hable), pinned Apple Log `lut3d`, or Rec.709, Mac WAV audio shifted by `offset_s`, 30 ms `afade` at both edges, `h264_nvenc` with
  `libx264` fallback), lossless `-c copy` concat, two-pass `loudnorm` (`I=-14 TP=-1.5 LRA=11`), and
  output-timeline `render/master.srt` written last.
- `jorah_roughcut/gates.py`: runs automated quality gates (duration, word integrity, loudness, picture
  black/freeze, audio boundary pops, format/faststart, captions/sync, optional re-transcript
  content match & A/V sync) into `evidence/gates.json`; any `"unknown"` or `"fail"` gate blocks `ok`
  and exits non-zero.
- `jorah_roughcut/export_otio.py`: writes pure-JSON `render/<slug>.otio` (`Timeline.1`, `Clip.2`) for
  Resolve 18.5+ and optional FCP7 XML when `opentimelineio` is installed.
- `jorah_roughcut/drive.py`: resumable stage driver (`take`..`export`) with input-hash state in
  `state.json`, pause at missing `edit/selection.json` (`needs_selection`), and exclusive PID lock
  (`project/.lock`).
- `jorah_roughcut/cli.py`: `argparse` entrypoint (`bin/jorah-roughcut`).

## Any video (ADR 0013, 2026-11-29)

- A clip with no Mac WAV (`pairs[].status == "camera"`, `sound == "camera"`) uses its own audio track
  for transcription, silences, render and the OTIO audio; Mac pairs are `status "ok"`, `sound "mac"`.
- One constant timeline rate: the clips' rate when they all agree, else 30 fps. VFR clips and clips at
  another rate get an `fps=` conform at render; EDL frames are timeline frames.
- `layout` "short" renders a 9:16 master (2160x3840); in "wide" (3840x2160) a portrait clip is
  pillarboxed. Any other shape is fitted with black bars instead of refused. Without a `layout` key, a
  take made only of portrait clips is a Short.
- The EDL records `layout`, `width`, `height` and `master` (`sdr709`). The format gate checks that size.
  Only the SDR BT.709 master is built; an HDR master is a later `MASTERS` entry in `render.py`.

## Commands

Run as `python3 -I bin/jorah-roughcut [--root DIR] [--config FILE] <command>`. Default root comes
from `/etc/jorah-media/ingest.json` if present, else `/srv/jorah-media`. Project outputs live under
`<root>/projects/<slug>/` (`cache/`, `edit/`, `evidence/`, `render/`, `state.json`).

| Command | What it does |
|---|---|
| `prepare TAKE_DIR` | runs `take`, `audio`, `silence`, `transcribe`, `pack` to produce `takes_packed.md` |
| `compile TAKE_DIR` | compiles `selection.json` + optional `overrides.json` into `edit/edl.json` |
| `render TAKE_DIR` | renders segments, concats, runs two-pass loudnorm, writes `render/master.srt` |
| `gates [FINAL] [EDL]` | measures final MP4 and writes `evidence/gates.json` (exits 1 unless `ok`) |
| `export TAKE_DIR` | writes `render/<slug>.otio` (and `.xml` if `opentimelineio` is installed) |
| `run TAKE_DIR` | resumes through all stages (pauses at `needs_selection` if `selection.json` missing) |
| `status [--json]` | prints project `state.json` and `gates.json` summary |
| `music-scan [--out PATH]` | proposes licence records for the music shelf in `<root>/state/music-scan.json`; wrap its `tracks` list as `{"schema": "jorah-video/music-lock@1", "tracks": [...]}` to make `config/video/music.lock` |
| `music-rank TAKE_DIR` | measures (cached in `<root>/state/music-tracks/`) and ranks the shelf for `edit/music-brief.json` into `edit/music-candidates.json`; a `fake:` transcriber measures into a throwaway folder |

Dry runs without a model: pass `--transcriber fake:<path.json>` to `prepare` or `run`. The real transcriber loads a local model directory only (default `/opt/jorah-tools/models/faster-whisper-large-v3`, CPU `int8`, never downloaded); `--model DIR` picks another.

## Optional runtime tools (install preview)

Only Python 3.12+ stdlib is declared in `pyproject.toml`. Pinned versions and the install preview are in `docs/runbooks/video-roughcut.md` and `config/video/tools.lock`. On the media PC (with Adam's approval):
- `ffmpeg` / `ffprobe` (system package)
- `faster-whisper` (local GPU/CPU transcription; follow the 7-day dependency rule and tool lock)
- `opentimelineio` (optional, only for FCP7 XML fallback; Resolve 18.5+ reads `.otio` directly)

## Tests

```bash
python3 -m unittest discover -s services/jorah-roughcut/tests
```

All tests run with injected fake subprocess runners, synthetic transcripts, and temporary spools
(no `ffmpeg`, no Whisper model, no network). One optional `RealFfmpegTest` renders two tiny `lavfi`
segments with `libx264` when `ffmpeg` and `ffprobe` are on `PATH`, and is skipped otherwise.
