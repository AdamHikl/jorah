# Video rough cut: transcript to Resolve timeline (jorah-roughcut)

Issue #27, ADR 0013. The service is `services/jorah-roughcut` (its README lists the modules, and
`PORT.md` says what came from `browser-use/video-use` at a pinned commit). It reads a ready take that
`jorah-ingestd` spooled (`spool/<take>/take.json`, `jorah-media/take@1`) and writes everything under
`/srv/jorah-media/projects/<take>/`.

```text
spool/<take>/take.json ──> prepare: 16 kHz audio, silences, transcript (cached by WAV SHA-256),
                                    phrases p0001.. → edit/takes_packed.md
Jorah or Adam ──────────> edit/selection.json   phrase IDs only, never timestamps
Adam (optional) ────────> edit/overrides.json   cut_phrases / keep_phrases
compile ──> edit/edl.json   frames computed by code, no cut inside a word, checksums checked
render  ──> render/master.mp4 (4K BT.709, HDR tone-mapped, Mac WAV, two-pass loudnorm) + render/master.srt
gates   ──> evidence/gates.json   any "unknown" or "fail" blocks ok
export  ──> render/<take>.otio    open in DaVinci Resolve 18.5+
```

`run` resumes from `state.json` and pauses at `needs_selection` until `edit/selection.json` exists.

## Status (2026-11-28, HDR 2026-11-29)

- Done: source and unit tests on `main` (`just check` runs them). Tests use fake runners and a fake
  transcriber: no model, no network, no ffmpeg.
- Install: `scripts/pc/install-video-tools.sh` (section 1): source, `bash -n` and shellcheck only, not
  run on the PC yet.
- Open: running that install, the real-ffmpeg test on the PC, a real take end to
  end, Adam's review of the port, and opening the `.otio` in Resolve (file paths are PC Linux paths,
  so relinking on the Mac is untested).
- 2026-11-29: HLG and PQ clips are tone-mapped to BT.709 in the render (`zscale`, `tonemap`
  Hable). The unit tests passed on the PC, and the master's tone-map chain ran there at 42 fps on a
  4K 10-bit HLG test clip (`docs/evidence/25/2026-11-29-hdr-pc-tests.md`). Without `zscale` the
  render fails rather than writing a washed-out master tagged BT.709.

Below, `<pc>` stands for the ssh command and target in `docs/runbooks/jorah-on-pc.md`. Run root
steps in a Terminal attached to no agent.

## 1. Install (Adam runs the script; yes of 2026-11-29)

Versions, all at least 7 days old, are in `config/video/tools.lock`; the wheels with their hashes
are in `services/jorah-roughcut/requirements.lock.txt` (23 wheels, CPU only, no NVIDIA wheels).

| What | Version | Why this one |
|---|---|---|
| faster-whisper | 1.2.1 (2025-10-31, MIT) | wheel sha256 `79a66ad5…5224a26a7` |
| ctranslate2 | 4.9.0 (2026-11-10, MIT) | 4.9.1 (2026-11-22) is under 7 days old |
| its other deps | huggingface-hub 2.4.0, tokenizers, onnxruntime, av, tqdm and the rest | pinned by hash in the lock |
| model | `Systran/faster-whisper-large-v3` at `edaa852e…` | 5 files; `model.bin` 3,087,284,237 bytes, sha256 `69f74147…2d4f1` |
| opentimelineio | 0.18.1 (Apache-2.0) | not installed: only for FCP7 XML; Resolve reads `.otio` without it |

The intake must be installed first (`scripts/pc/install-ingestd.sh`). The model needs about 5 GB
free on the PC (the script checks). From the repo on the Mac:

```bash
scripts/pc/deploy_reviewed.py deploy services/jorah-roughcut config/video/tools.lock scripts/pc/install-video-tools.sh
```

Then on the PC, in a Terminal attached to no agent:

```bash
sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only roughcut --dry-run
```

```bash
sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only roughcut
```

What it does:

- A root-owned venv at `/opt/jorah-tools/roughcut`, readable by `jorah-media`, installed with `pip
  --require-hashes --no-deps --only-binary :all:` from the lock, then `pip check`. It stops if any
  `nvidia*` package is in it. A venv built from the same lock is kept.
- The model's five files at the pinned revision, over HTTPS only, into
  `/opt/jorah-tools/models/faster-whisper-large-v3/` (root-owned, read-only). Each file's sha256 is
  checked against `config/video/tools.lock`; a mismatch deletes that file and stops. Files already
  there with the right hash are kept, so a second run downloads nothing.
- The CLI `/opt/jorah-tools/roughcut/bin/jorah-roughcut`: the venv's Python with
  `HF_HUB_OFFLINE=1` and no CUDA devices, so it runs on the CPU (`int8`) and never downloads.
- A check that the model loads offline as `jorah-media`.

Expected in the summary: `roughcut: /opt/jorah-tools/roughcut and the model at edaa852e…; CLI
/opt/jorah-tools/roughcut/bin/jorah-roughcut`, after `model loads offline: device cpu compute int8`.

The GPU path needs NVIDIA's cuBLAS/cuDNN wheels (proprietary licence, separate yes; the RTX 50-series
`sm_120` is untested with CTranslate2 4.9.0).

To undo: `sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only roughcut --undo` (removes the
venv and the model).

## 2. Use (after install)

```bash
ssh -t <pc> wsl -d jorah -u jorah-media -- /opt/jorah-tools/roughcut/bin/jorah-roughcut prepare /srv/jorah-media/spool/<take>
```

Expected: `edit/takes_packed.md` lists phrases `p0001`.. with times, retake clusters and filler
suspects, and `status` shows `needs_selection`. Then a selection goes in `edit/selection.json`, and:

```bash
ssh -t <pc> wsl -d jorah -u jorah-media -- /opt/jorah-tools/roughcut/bin/jorah-roughcut run /srv/jorah-media/spool/<take>
```

Expected: `status` shows `done`, `evidence/gates.json` has `"ok": true`, and `render/` holds
`master.mp4`, `master.srt` and `<take>.otio`. A gate that says `unknown` or `fail` stops the run
with exit code 1; read `evidence/gates.json` for which one.

Dry run without the model: add `--transcriber fake:<words.json>` to `prepare` or `run`.
