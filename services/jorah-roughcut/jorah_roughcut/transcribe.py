"""Local word-level transcription with SHA-256 caching and filler detection."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Protocol

from . import decode_output, default_run, write_json_atomic
from .take import Clip

FILLERS = frozenset({"uh", "um", "umm", "uhm", "er", "erm", "ah", "eh", "ehm", "hmm", "mm"})
DEFAULT_INITIAL_PROMPT = "Umm, uh, so, ehm, I mean..."


class TranscribeError(RuntimeError):
    """Raised when transcription cannot run (e.g. missing faster-whisper or ffmpeg error)."""


class Transcriber(Protocol):
    name: str

    def transcribe(self, audio_path: Path, language: str | None = None) -> dict:
        """Return {"language": str, "words": [{"text", "start", "end", "prob"}]} in audio time."""


# The PC's pinned, root-owned model directory (large-v3 at revision edaa852e, hashes in
# config/video/tools.lock). The PC wheels are CPU-only, so CPU int8 is the default.
DEFAULT_MODEL = "/opt/jorah-tools/models/faster-whisper-large-v3"
DEFAULT_DEVICE = "cpu"
DEFAULT_COMPUTE = "int8"


class FasterWhisperTranscriber:
    """Lazy faster-whisper wrapper; module imports without faster_whisper installed.

    The model is a local directory and is never downloaded (local_files_only, and the PC wrapper
    sets HF_HUB_OFFLINE=1).
    """

    def __init__(
        self,
        model: str | None = None,
        device: str = DEFAULT_DEVICE,
        compute_type: str = DEFAULT_COMPUTE,
        beam_size: int = 5,
        initial_prompt: str = DEFAULT_INITIAL_PROMPT,
    ) -> None:
        try:
            from faster_whisper import WhisperModel  # type: ignore
        except ImportError as e:
            raise TranscribeError("faster-whisper is not installed; see the install preview in README") from e
        model = model or DEFAULT_MODEL
        if not Path(model).is_dir():
            raise TranscribeError(f"model directory {model} is missing; install it (docs/runbooks/video-roughcut.md) or pass --model DIR")
        self._whisper_cls = WhisperModel
        self._model_instance = None
        self.model = model
        self.device = device
        self.compute_type = compute_type
        self.beam_size = beam_size
        self.initial_prompt = initial_prompt
        prompt_h = hashlib.sha256(initial_prompt.encode("utf-8")).hexdigest()[:8]
        self.name = (
            f"faster-whisper:{model}:device={device}:compute={compute_type}"
            f":beam={beam_size}:prompt={prompt_h}"
        )

    def _get_model(self):
        if self._model_instance is None:
            self._model_instance = self._whisper_cls(
                self.model,
                device=self.device,
                compute_type=self.compute_type,
                local_files_only=True,
            )
        return self._model_instance

    def transcribe(self, audio_path: Path, language: str | None = None) -> dict:
        model = self._get_model()
        segments, info = model.transcribe(
            str(audio_path),
            language=language,
            beam_size=self.beam_size,
            word_timestamps=True,
            vad_filter=False,
            condition_on_previous_text=False,
            initial_prompt=self.initial_prompt,
        )
        words: list[dict] = []
        for seg in segments:
            for w in getattr(seg, "words", None) or []:
                text = (getattr(w, "word", "") or "").strip()
                if not text:
                    continue
                words.append(
                    {
                        "text": text,
                        "start": float(w.start),
                        "end": float(w.end),
                        "prob": float(getattr(w, "probability", 1.0)),
                    }
                )
        lang = getattr(info, "language", None) or language or "unknown"
        return {"language": str(lang), "words": words}


def extract_audio(run, ffmpeg: str | Path, wav_path: str | Path, out_path: str | Path) -> Path:
    """Extract 16 kHz mono PCM WAV atomically for transcription."""
    runner = run or default_run
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.stem}.part.{os.getpid()}.wav")
    cmd = [
        str(ffmpeg),
        "-nostdin",
        "-y",
        "-i",
        str(wav_path),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        str(tmp),
    ]
    try:
        proc = runner(cmd)
        if proc.returncode != 0:
            err = decode_output(proc.stderr).strip()[-300:]
            raise TranscribeError(f"audio extract failed (exit {proc.returncode}): {err}")
        if not tmp.exists():
            raise TranscribeError(f"audio extract produced no output at {tmp}")
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return out


def transcript_cache_key(wav_sha256: str, transcriber_name: str, language: str | None) -> str:
    """Compute SHA-256 cache key from (wav_sha256, transcriber.name, language)."""
    payload = json.dumps([wav_sha256, transcriber_name, language or ""], separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _shift_words_to_clip(words: list[dict], offset_s: float, duration_s: float) -> list[dict]:
    shifted: list[dict] = []
    for w in words:
        s = float(w["start"]) - offset_s
        e = float(w["end"]) - offset_s
        if e <= 0.0 or s >= duration_s:
            continue
        s_clamped = max(0.0, s)
        e_clamped = min(duration_s, e)
        if e_clamped <= s_clamped:
            continue
        shifted.append(
            {
                "text": str(w["text"]),
                "start": round(s_clamped, 6),
                "end": round(e_clamped, 6),
                "prob": float(w.get("prob", 1.0)),
            }
        )
    return shifted


def transcribe_clip(
    clip: Clip,
    transcriber: Transcriber,
    cache_dir: str | Path,
    run,
    ffmpeg: str | Path,
    language: str | None = None,
    audio_path: Path | None = None,
) -> dict:
    """Transcribe a clip's Mac WAV (cached by wav sha256 + transcriber + language) in clip time."""
    cache_root = Path(cache_dir)
    key = transcript_cache_key(clip.wav_sha256, transcriber.name, language)
    cache_file = cache_root / "transcripts" / f"{key}.json"

    if cache_file.is_file():
        raw = json.loads(cache_file.read_text(encoding="utf-8"))
    else:
        wav_16k = audio_path or (cache_root / "audio" / f"{clip.wav_sha256[:16]}.16k.wav")
        if not wav_16k.is_file():
            extract_audio(run, ffmpeg, clip.wav_path, wav_16k)
        result = transcriber.transcribe(wav_16k, language=language)
        raw = {
            "wav_sha256": clip.wav_sha256,
            "transcriber": transcriber.name,
            "language": result.get("language") or language or "unknown",
            "words": list(result.get("words") or []),
        }
        write_json_atomic(cache_file, raw)

    clip_words = _shift_words_to_clip(raw.get("words") or [], clip.offset_s, clip.duration_s)
    return {
        "clip": clip.id,
        "clip_sha256": clip.sha256,
        "wav_sha256": clip.wav_sha256,
        "transcriber": raw.get("transcriber", transcriber.name),
        "language": raw.get("language", language or "unknown"),
        "words": clip_words,
    }


def _norm_word(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _gap_suspect(start: float, end: float) -> dict:
    return {
        "start": round(start, 6),
        "end": round(end, 6),
        "reason": "speech with no words (possible filler Whisper dropped)",
    }


def filler_suspects(
    words: list[dict],
    speech_regions: list[dict],
    min_gap: float = 0.3,
) -> list[dict]:
    """Identify possible fillers from both explicit filler words and un-transcribed speech regions."""
    suspects: list[dict] = []

    for w in words:
        if _norm_word(str(w.get("text", ""))) in FILLERS:
            suspects.append(
                {
                    "start": float(w["start"]),
                    "end": float(w["end"]),
                    "text": str(w["text"]),
                    "reason": "filler word",
                }
            )

    # Speech the silence detector heard but no word covers: the part of each speech region left
    # after removing every word interval. Whisper often drops fillers, so a long enough gap is
    # flagged for review.
    spans = sorted((float(w["start"]), float(w["end"])) for w in words)
    for reg in speech_regions:
        rs, re_ = float(reg["start"]), float(reg["end"])
        cursor = rs
        for ws, we in spans:
            if we <= cursor:
                continue
            if ws >= re_:
                break
            if ws - cursor >= min_gap:
                suspects.append(_gap_suspect(cursor, ws))
            cursor = max(cursor, we)
            if cursor >= re_:
                break
        if re_ - cursor >= min_gap:
            suspects.append(_gap_suspect(cursor, re_))

    suspects.sort(key=lambda x: (x["start"], x["end"]))
    return suspects
