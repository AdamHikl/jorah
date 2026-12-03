"""Resumable stage driver with input-hash caching and exclusive PID lock."""
from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import default_run, sha256_file, sha256_json, write_json_atomic
from . import compile_edl, export_otio, overlays as overlays_mod, gates, pack, render as render_mod, silence, take as take_mod, transcribe
from . import music as music_mod

STAGES = (
    "take",
    "audio",
    "silence",
    "transcribe",
    "pack",
    "select",
    "compile",
    "render",
    "gates",
    "export",
)


class LockError(RuntimeError):
    """Raised when another active driver holds the project lock."""


@dataclass
class Deps:
    run: Callable[..., Any] | None = None
    transcriber: Any = None
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    cfg: dict = field(default_factory=lambda: {"lut_path": None, "lut_sha256": None, "encoder": "h264_nvenc"})
    decoder: Callable[[Path], tuple[Sequence[float], int]] | None = None
    retranscript: list[dict] | None = None
    # Transcribe final.mp4 again for the content_match and av_sync gates. Off by default so a
    # library caller decides; the CLI turns it on. Without it those two gates stay unknown.
    retranscribe: bool = False
    language: str | None = None
    model: str | None = None  # faster-whisper model directory; None is transcribe.DEFAULT_MODEL
    silence_threshold: float = 0.5
    noise_db: float = -35.0
    min_silence_s: float = 0.3
    log: Callable[[str], None] = lambda _m: None


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _acquire_lock(lock_path: Path) -> None:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            try:
                pid_str = lock_path.read_text(encoding="utf-8").strip()
                pid = int(pid_str)
            except (OSError, ValueError):
                pid = -1
            if _pid_alive(pid):
                raise LockError(f"project is already locked by active pid {pid} ({lock_path})")
            lock_path.unlink(missing_ok=True)
            continue
        try:
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        finally:
            os.close(fd)
        return
    raise LockError(f"could not acquire project lock at {lock_path}")


def _release_lock(lock_path: Path) -> None:
    try:
        pid = int(lock_path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return
    if pid == os.getpid():
        lock_path.unlink(missing_ok=True)


def _ensure_dirs(proj: Path) -> None:
    for sub in ("cache", "edit", "evidence", "render"):
        (proj / sub).mkdir(parents=True, exist_ok=True)


def _load_state(state_path: Path, take_id: str) -> dict:
    if state_path.is_file():
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("stages"), dict):
                return data
        except (OSError, ValueError):
            pass
    return {
        "schema": "jorah-roughcut/state@1",
        "take": take_id,
        "status": "running",
        "stages": {},
    }


def _stage_fresh(state: dict, name: str, input_hash: str, invalidated: bool) -> bool:
    if invalidated:
        return False
    rec = state["stages"].get(name)
    if not isinstance(rec, dict) or rec.get("input_hash") != input_hash:
        return False
    outputs = rec.get("outputs")
    if not isinstance(outputs, list):
        return False
    return all(Path(p).exists() for p in outputs)


def _record_stage(state_path: Path, state: dict, name: str, input_hash: str, outputs: list[Path]) -> None:
    state["stages"][name] = {
        "input_hash": input_hash,
        "outputs": [str(p) for p in outputs],
        "done_at": _utcnow(),
    }
    write_json_atomic(state_path, state)


def _shift_silences_to_clip(silences: list[dict], offset_s: float, duration_s: float) -> list[dict]:
    shifted: list[dict] = []
    for iv in silences:
        s = max(0.0, float(iv["start"]) - offset_s)
        e = min(duration_s, float(iv["end"]) - offset_s)
        if e > s:
            shifted.append({"start": round(s, 6), "end": round(e, 6)})
    return shifted


def _read_json_file(path: Path):
    """A regular file's JSON (never through a link); None when absent. MusicError when unreadable."""
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_file():
        raise music_mod.MusicError(f"{path.name} is not a regular file")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise music_mod.MusicError(f"{path.name} is not valid JSON") from None


def _load_music(edit_dir: Path) -> tuple[dict | None, dict | None]:
    """(checked brief, candidates) from edit/; (None, None) without a brief, candidates None without a file."""
    raw = _read_json_file(edit_dir / "music-brief.json")
    if raw is None:
        return None, None
    brief = music_mod.check_brief(raw)
    candidates = _read_json_file(edit_dir / "music-candidates.json")
    if candidates is not None and (
        not isinstance(candidates, dict)
        or candidates.get("schema") != music_mod.SCHEMA_CANDIDATES
        or not isinstance(candidates.get("candidates"), list)
    ):
        raise music_mod.MusicError("music-candidates.json has the wrong schema")
    return brief, candidates


def _lock_sha(lock_path) -> str:
    """sha256 of the music lock file, or "none" when there is no regular file."""
    if not lock_path:
        return "none"
    p = Path(lock_path)
    if p.is_symlink() or not p.is_file():
        return "none"
    return sha256_file(p)


def _retranscribe_final(proj: Path, final_path: Path, deps: Deps, run_fn) -> list[dict] | None:
    """Transcribe final.mp4 in output time; None (gates unknown) when no transcriber can run."""
    transcriber = deps.transcriber
    if transcriber is None:
        try:
            transcriber = transcribe.FasterWhisperTranscriber(model=deps.model)
        except transcribe.TranscribeError as e:
            deps.log(f"re-transcript skipped: {e}")
            return None
    wav = transcribe.extract_audio(run_fn, deps.ffmpeg, final_path, proj / "cache" / "audio" / "final.16k.wav")
    words = list((transcriber.transcribe(wav, language=deps.language) or {}).get("words") or [])
    write_json_atomic(proj / "evidence" / "retranscript.json", {"transcriber": transcriber.name, "words": words})
    return words


def drive(
    project_dir: str | Path,
    spool_take_dir: str | Path,
    deps: Deps | None = None,
    stop_after: str | None = None,
) -> dict:
    """Run the rough-cut pipeline through all stages, resuming from state.json."""
    deps = deps or Deps()
    run_fn = deps.run or default_run
    proj = Path(project_dir)
    spool_dir = Path(spool_take_dir)
    _ensure_dirs(proj)
    lock_path = proj / ".lock"
    _acquire_lock(lock_path)

    state_path = proj / "state.json"
    state = _load_state(state_path, proj.name)
    state["status"] = "running"
    write_json_atomic(state_path, state)

    try:
        invalidated = False
        take_json_path = spool_dir / "take.json"
        take_hash = sha256_file(take_json_path) if take_json_path.is_file() else "missing"

        # 1. take
        take = take_mod.load_take(spool_dir)
        state["take"] = take.take_id
        take_stage_hash = sha256_json(["take", take_hash])
        if not _stage_fresh(state, "take", take_stage_hash, invalidated):
            invalidated = True
            _record_stage(state_path, state, "take", take_stage_hash, [take_json_path])
        if stop_after == "take":
            state["status"] = "prepared"
            write_json_atomic(state_path, state)
            return {"status": "prepared", "take": take.take_id, "project": str(proj)}

        # 2. audio (16 kHz mono WAVs in cache/audio/)
        audio_paths: dict[str, Path] = {}
        audio_hash = sha256_json(["audio", take_stage_hash, [c.wav_sha256 for c in take.clips]])
        audio_outputs = [proj / "cache" / "audio" / f"{c.wav_sha256[:16]}.16k.wav" for c in take.clips]
        if not _stage_fresh(state, "audio", audio_hash, invalidated):
            invalidated = True
            for clip, out_wav in zip(take.clips, audio_outputs):
                if not out_wav.is_file():
                    transcribe.extract_audio(run_fn, deps.ffmpeg, clip.wav_path, out_wav)
                audio_paths[clip.id] = out_wav
            _record_stage(state_path, state, "audio", audio_hash, audio_outputs)
        else:
            for clip, out_wav in zip(take.clips, audio_outputs):
                audio_paths[clip.id] = out_wav
        if stop_after == "audio":
            state["status"] = "prepared"
            write_json_atomic(state_path, state)
            return {"status": "prepared", "take": take.take_id, "project": str(proj)}

        # 3. silence
        silence_hash = sha256_json(["silence", audio_hash, deps.noise_db, deps.min_silence_s])
        silence_files = [proj / "cache" / "silence" / f"{c.id}.json" for c in take.clips]
        speech_by_clip: dict[str, list[dict]] = {}
        if not _stage_fresh(state, "silence", silence_hash, invalidated):
            invalidated = True
            for clip, sfile in zip(take.clips, silence_files):
                wav_dur = clip.wav_duration_s if clip.wav_duration_s is not None else (clip.duration_s + clip.offset_s)
                raw_sil = silence.detect(
                    run_fn,
                    deps.ffmpeg,
                    audio_paths[clip.id],
                    noise_db=deps.noise_db,
                    min_s=deps.min_silence_s,
                    duration=wav_dur,
                )
                clip_sil = _shift_silences_to_clip(raw_sil, clip.offset_s, clip.duration_s)
                regs = silence.speech_regions(clip_sil, clip.duration_s)
                speech_by_clip[clip.id] = regs
                write_json_atomic(sfile, {"silences": clip_sil, "speech_regions": regs})
            _record_stage(state_path, state, "silence", silence_hash, silence_files)
        else:
            for clip, sfile in zip(take.clips, silence_files):
                speech_by_clip[clip.id] = json.loads(sfile.read_text(encoding="utf-8")).get("speech_regions") or []
        if stop_after == "silence":
            state["status"] = "prepared"
            write_json_atomic(state_path, state)
            return {"status": "prepared", "take": take.take_id, "project": str(proj)}

        # 4. transcribe
        t_name = deps.transcriber.name if deps.transcriber is not None else f"faster-whisper:{deps.model or transcribe.DEFAULT_MODEL}"
        transcribe_hash = sha256_json(["transcribe", silence_hash, t_name, deps.language or ""])
        tr_files = [proj / "edit" / "transcripts" / f"{c.id}.json" for c in take.clips]
        words_by_clip: dict[str, list[dict]] = {}
        transcript_meta: dict[str, dict] = {}
        if not _stage_fresh(state, "transcribe", transcribe_hash, invalidated):
            invalidated = True
            transcriber = deps.transcriber
            if transcriber is None:
                transcriber = transcribe.FasterWhisperTranscriber(model=deps.model)
            for clip, tfile in zip(take.clips, tr_files):
                rec = transcribe.transcribe_clip(
                    clip,
                    transcriber,
                    proj / "cache",
                    run_fn,
                    deps.ffmpeg,
                    language=deps.language,
                    audio_path=audio_paths[clip.id],
                )
                rec["filler_suspects"] = transcribe.filler_suspects(rec["words"], speech_by_clip[clip.id])
                write_json_atomic(tfile, rec)
                words_by_clip[clip.id] = rec["words"]
                transcript_meta[clip.id] = rec
            _record_stage(state_path, state, "transcribe", transcribe_hash, tr_files)
        else:
            for clip, tfile in zip(take.clips, tr_files):
                rec = json.loads(tfile.read_text(encoding="utf-8"))
                words_by_clip[clip.id] = rec.get("words") or []
                transcript_meta[clip.id] = rec
        if stop_after == "transcribe":
            state["status"] = "prepared"
            write_json_atomic(state_path, state)
            return {"status": "prepared", "take": take.take_id, "project": str(proj)}

        # 5. pack
        pack_hash = sha256_json(["pack", transcribe_hash, deps.silence_threshold])
        phrases_path = proj / "edit" / "phrases.json"
        packed_md_path = proj / "edit" / "takes_packed.md"
        if not _stage_fresh(state, "pack", pack_hash, invalidated):
            invalidated = True
            phrases = pack.pack(words_by_clip, silence=deps.silence_threshold)
            pack.retake_clusters(phrases)
            for clip in take.clips:
                pack.script_lines(phrases, clip)
            pack.write_packed(proj / "edit", phrases)
            _record_stage(state_path, state, "pack", pack_hash, [phrases_path, packed_md_path])
        else:
            phrases = json.loads(phrases_path.read_text(encoding="utf-8")).get("phrases") or []
        if stop_after == "pack":
            state["status"] = "needs_selection"
            write_json_atomic(state_path, state)
            return {
                "status": "needs_selection",
                "take": take.take_id,
                "project": str(proj),
                "takes_packed": str(packed_md_path),
                "message": "prepared edit/takes_packed.md; waiting for edit/selection.json",
            }

        # 6. select
        selection_path = proj / "edit" / "selection.json"
        if not selection_path.is_file():
            state["status"] = "needs_selection"
            write_json_atomic(state_path, state)
            return {
                "status": "needs_selection",
                "take": take.take_id,
                "project": str(proj),
                "takes_packed": str(packed_md_path),
                "message": "missing edit/selection.json; generate selection and run again",
            }
        sel_sha = sha256_file(selection_path)
        select_hash = sha256_json(["select", pack_hash, sel_sha])
        if not _stage_fresh(state, "select", select_hash, invalidated):
            invalidated = True
            _record_stage(state_path, state, "select", select_hash, [selection_path])

        # 7. compile
        overrides_path = proj / "edit" / "overrides.json"
        ov_sha = sha256_file(overrides_path) if overrides_path.is_file() else "none"
        # overlays.json, its script and assets; absent leaves the hash as it was before overlays existed
        ovl_doc, ovl_script, ovl_assets, ovl_fp = overlays_mod.load(proj / "edit")
        compile_key = ["compile", select_hash, ov_sha] + ([["overlays", ovl_fp]] if ovl_fp != "none" else [])
        # music brief and candidates; absent leaves the hash as it was before music existed
        brief, candidates = _load_music(proj / "edit")
        if brief is not None:
            compile_key.append(["music", music_mod.fingerprint(brief, candidates)])
        compile_hash = sha256_json(compile_key)
        edl_path = proj / "edit" / "edl.json"
        music_doc_path = proj / "edit" / "music.json"
        if brief is None:
            music_doc_path.unlink(missing_ok=True)
        if not _stage_fresh(state, "compile", compile_hash, invalidated):
            invalidated = True
            selection = json.loads(selection_path.read_text(encoding="utf-8"))
            overrides = json.loads(overrides_path.read_text(encoding="utf-8")) if overrides_path.is_file() else None
            edl = compile_edl.compile_edl(
                phrases,
                words_by_clip,
                take,
                selection,
                overrides=overrides,
                transcript_meta=transcript_meta,
                overlays_doc=ovl_doc,
                script_text=ovl_script,
                assets=ovl_assets,
            )
            compile_outputs = [edl_path]
            if brief is not None:
                music_doc = music_mod.build_music(edl, brief, candidates, compile_edl.phrase_starts(edl))
                edl["music"] = music_mod.edl_cues(music_doc)
                write_json_atomic(music_doc_path, music_doc)
                compile_outputs.append(music_doc_path)
            compile_edl.write_edl(proj / "edit", edl)
            _record_stage(state_path, state, "compile", compile_hash, compile_outputs)
        else:
            edl = json.loads(edl_path.read_text(encoding="utf-8"))
        if stop_after == "compile":
            state["status"] = "compiled"
            write_json_atomic(state_path, state)
            return {"status": "compiled", "take": take.take_id, "edl": str(edl_path)}

        # 8. render
        cfg = dict(deps.cfg or {})
        cfg.setdefault("ffmpeg", deps.ffmpeg)
        lut_sha_cfg = cfg.get("lut_sha256")
        render_key = ["render", compile_hash, cfg.get("encoder", "h264_nvenc"), cfg.get("lut_path"), lut_sha_cfg]
        if edl.get("overlays"):
            render_key.append(["graphics", render_mod.graphics_fingerprint(cfg, run_fn, edl)])
        if edl.get("music"):
            render_key.append(
                ["music", _lock_sha(cfg.get("music_lock")), music_mod.UNDER_VOICE_DB, music_mod.ALONE_DB, music_mod.DUCK]
            )
        render_hash = sha256_json(render_key)
        final_path = proj / "render" / "final.mp4"
        srt_path = proj / "render" / "master.srt"
        if not _stage_fresh(state, "render", render_hash, invalidated):
            invalidated = True
            res = render_mod.render(proj, take, edl, run_fn, cfg, words_by_clip=words_by_clip)
            _record_stage(state_path, state, "render", render_hash, [res["final"], res["srt"]])

        # 9. gates
        if deps.retranscript is not None:
            retranscript_key = ["given", sha256_json(deps.retranscript)]
        elif deps.retranscribe:
            retranscript_key = ["retranscribe", t_name, deps.language or ""]
        else:
            retranscript_key = ["none"]
        gates_hash = sha256_json(["gates", render_hash, retranscript_key])
        gates_path = proj / "evidence" / "gates.json"
        if not _stage_fresh(state, "gates", gates_hash, invalidated):
            invalidated = True
            retranscript = deps.retranscript
            if retranscript is None and deps.retranscribe:
                retranscript = _retranscribe_final(proj, final_path, deps, run_fn)
            gate_report = gates.run_gates(
                final_path,
                edl_path,
                proj,
                run=run_fn,
                ffmpeg=deps.ffmpeg,
                ffprobe=deps.ffprobe,
                decoder=deps.decoder,
                retranscript_words=retranscript,
                words_by_clip=words_by_clip,
                srt_path=srt_path,
                music_lock=cfg.get("music_lock"),
            )
            _record_stage(state_path, state, "gates", gates_hash, [gates_path])
        else:
            gate_report = json.loads(gates_path.read_text(encoding="utf-8"))

        # 10. export
        export_hash = sha256_json(["export", compile_hash])
        otio_path = proj / "render" / f"{proj.name}.otio"
        if not _stage_fresh(state, "export", export_hash, invalidated):
            invalidated = True
            otio_path, xml_path = export_otio.export(edl, take, proj, log=deps.log)
            outs = [otio_path] + ([xml_path] if xml_path else [])
            _record_stage(state_path, state, "export", export_hash, outs)

        state["status"] = "done"
        write_json_atomic(state_path, state)
        return {
            "status": "done",
            "take": take.take_id,
            "project": str(proj),
            "edl": str(edl_path),
            "final": str(final_path),
            "srt": str(srt_path),
            "gates": str(gates_path),
            "gates_ok": bool(gate_report.get("ok")),
            "otio": str(otio_path),
        }
    except Exception:
        state["status"] = "failed"
        write_json_atomic(state_path, state)
        raise
    finally:
        _release_lock(lock_path)
