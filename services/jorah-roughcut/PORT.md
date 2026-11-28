# Port notes: `browser-use/video-use`

- **Upstream repository:** `https://github.com/browser-use/video-use` (MIT)
- **Pinned commit:** `43cfc566833548093455c9d4a46bd69913b7e552`
- **Plan references:** `docs/plan/05-growth-and-skills.md` §§8.4–8.7, `docs/adr/0013-video-studio-and-youtube.md`

## File-by-file disposition

| Upstream file | Disposition | What was kept | What changed or was dropped, and why |
|---|---|---|---|
| `SKILL.md` | Ideas ported to design/docs (`drive.py`, `compile_edl.py`, `render.py`) | Core production correctness rules: per-segment extract then `-c copy` concat, 30 ms audio fades at every cut, never cut inside a word, padding (30–200 ms), output-timeline captions built last, transcript caching, wait for user confirmation before cutting (`needs_selection`). | Dropped ElevenLabs `.env` key prompt, `npx --yes` auto-installs, "do not wait for permission" behavior, Remotion/Manim animation orchestration, and burned-in subtitle defaults. |
| `helpers/transcribe.py` | Replaced by `jorah_roughcut/transcribe.py` | 16 kHz mono PCM WAV extraction (`-ac 1 -ar 16000 -c:a pcm_s16le`), word-level verbatim timestamps, transcript caching. | Dropped `requests` and ElevenLabs Scribe API calls (`audio stays on the PC`, ADR 0013). Added lazy `FasterWhisperTranscriber` (`vad_filter=False`, filler `initial_prompt`), SHA-256 `(wav_sha256, transcriber.name, language)` cache key, `offset_s` WAV-to-clip time shift, and two-signal `filler_suspects`. |
| `helpers/transcribe_batch.py` | Subsumed by `jorah_roughcut/drive.py` | Iterating clips in a take with per-source transcript caching. | Dropped `ThreadPoolExecutor` Scribe batching and `videos_dir` scanning; `take.py` loads validated `jorah-ingestd` manifests and `drive.py` iterates clips deterministically with `state.json` stage tracking. |
| `helpers/pack_transcripts.py` | Ported to `jorah_roughcut/pack.py` | Grouping word-level transcripts into phrases on silences `>= 0.5 s` and formatting compact `[start-end]` lines into `takes_packed.md`. | Replaced raw-file stem headers with global phrase IDs (`p0001`..), clip IDs, inclusive `word_range` indices, `difflib` retake clustering (`r01`.., `last_in_cluster`), and teleprompter sidecar script line tagging (`L<n>`). Also emits structured `edit/phrases.json`. |
| `helpers/render.py` | Ported to `jorah_roughcut/render.py` | Per-segment extract -> lossless `-c copy` concat -> two-pass `loudnorm` (`I=-14`, `LRA=11`, stderr JSON parsing, `linear=true`), `chunk_words` SRT cue builder in output time, exact rational FPS preservation (`Fraction`). | Dropped burned-in subtitles (`subtitles` filter), overlay compositing (`setpts`), `grade.py` integration, and portrait/preview branches. Added 4K BT.709 `h264_nvenc` (with `libx264` fallback), pinned Apple Log `lut3d` validation (and unsafe-char rejection), Mac WAV `-ss in+offset_s` mapping, 30 ms `afade` (`320k` AAC 48 kHz), `-1.5 dBTP` loudnorm target, per-segment command-hash resume cache, and sidecar-only `master.srt` (<=7 words / 2.5 s) written last. |
| `helpers/grade.py` | Dropped | None (replaced by fixed Apple LUT). | Dropped preset grades and `signalstats` `auto_grade_for_clip`; ADR 0013 uses Apple's pinned 3D LUT via `lut3d` for Apple Log and straight Rec.709 tags otherwise. |
| `helpers/timeline_view.py` | Dropped | None (not part of rough-cut service). | Dropped `numpy`/`PIL` filmstrip+waveform rendering; `services/jorah-roughcut` uses stdlib only, and HUD Studio mode / `gates.py` handle inspection and boundary pop/picture checks. |
| `tests/test_render_captions.py`, `test_render_fps.py`, `test_render_orientation.py` | Ported/adapted into `tests/test_render.py` | Output-timeline SRT cue tests, pause/punctuation chunking tests, exact rational FPS preservation tests. | Replaced portrait/burned-caption tests with 4K BT.709, NVENC->libx264 fallback, LUT pinning, Mac WAV offset, and segment resume tests using injected fake runners. |

## Modules added beyond upstream

- `jorah_roughcut/take.py`: consumes `services/jorah-ingestd` `take.json` (`jorah-media/take@1`).
- `jorah_roughcut/silence.py`: `silencedetect` runner/parser for `filler_suspects`.
- `jorah_roughcut/compile_edl.py`: enforces phrase-ID-only `selection.json`, persistent `overrides.json`, word-boundary safety after frame snapping, and duration tolerances.
- `jorah_roughcut/gates.py`: automated verification gates (`duration`, `word_integrity`, `loudness`, `picture`, `pops`, `format`, `captions`, `content_match`, `av_sync`) with fail-closed `"unknown"` handling.
- `jorah_roughcut/export_otio.py`: pure-JSON `.otio` (`Timeline.1`, `Clip.2`) and optional lazy FCP7 XML export.
- `jorah_roughcut/drive.py` and `jorah_roughcut/cli.py`: resumable, PID-locked CLI driver.
