"""Pack word-level transcripts into phrases, tag retake clusters and script lines."""
from __future__ import annotations

import bisect
import difflib
import re
from pathlib import Path

from . import write_json_atomic, write_text_atomic
from .take import Clip

_PUNCT_CLOSE = re.compile(r"\s+([,.?!;:])")


def _clean_text(words: list[dict]) -> str:
    joined = " ".join((w.get("text") or "").strip() for w in words if (w.get("text") or "").strip())
    return _PUNCT_CLOSE.sub(r"\1", joined)


def pack(clips_words: dict[str, list[dict]], silence: float = 0.5) -> list[dict]:
    """Group clip word lists into phrases breaking on gaps >= `silence` seconds."""
    phrases: list[dict] = []
    pid_counter = 1

    for clip_id in sorted(clips_words):
        words = clips_words[clip_id]
        if not words:
            continue
        start_idx: int | None = None
        prev_end: float | None = None

        def flush(end_idx: int) -> None:
            nonlocal pid_counter, start_idx
            if start_idx is None:
                return
            chunk = words[start_idx : end_idx + 1]
            text = _clean_text(chunk)
            if text:
                phrases.append(
                    {
                        "id": f"p{pid_counter:04d}",
                        "clip": clip_id,
                        "start": float(chunk[0]["start"]),
                        "end": float(chunk[-1]["end"]),
                        "text": text,
                        "word_range": [start_idx, end_idx],
                    }
                )
                pid_counter += 1
            start_idx = None

        for idx, w in enumerate(words):
            if not (w.get("text") or "").strip():
                continue
            w_start = float(w["start"])
            w_end = float(w["end"])
            if start_idx is not None and prev_end is not None and (w_start - prev_end) >= silence - 1e-6:
                flush(idx - 1)
            if start_idx is None:
                start_idx = idx
            prev_end = w_end

        if start_idx is not None:
            flush(len(words) - 1)

    return phrases


def _normalize_phrase(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _word_count(text: str) -> int:
    return len(re.findall(r"[a-z0-9]+", text.lower()))


def retake_clusters(
    phrases: list[dict],
    window_s: float = 120.0,
    threshold: float = 0.8,
) -> list[dict]:
    """Tag near-duplicate phrases within `window_s` with `cluster: 'rNN'` and `last_in_cluster`."""
    # Estimate cumulative timeline offset per clip so cross-clip comparisons respect sequence time.
    clip_max_end: dict[str, float] = {}
    clip_order: list[str] = []
    for p in phrases:
        cid = p["clip"]
        if cid not in clip_max_end:
            clip_order.append(cid)
            clip_max_end[cid] = float(p["end"])
        else:
            clip_max_end[cid] = max(clip_max_end[cid], float(p["end"]))

    clip_offset: dict[str, float] = {}
    acc = 0.0
    for cid in clip_order:
        clip_offset[cid] = acc
        acc += clip_max_end[cid]

    candidates = [
        (i, p, _normalize_phrase(p["text"]), clip_offset[p["clip"]] + float(p["start"]))
        for i, p in enumerate(phrases)
        if _word_count(p["text"]) >= 3
    ]

    # Clear prior tags if called repeatedly on the same list.
    for p in phrases:
        p.pop("cluster", None)
        p.pop("last_in_cluster", None)

    clusters: list[list[int]] = []
    assigned: dict[int, int] = {}

    for pos_a, (idx_a, _pa, norm_a, t_a) in enumerate(candidates):
        if not norm_a:
            continue
        for idx_b, _pb, norm_b, t_b in candidates[pos_a + 1 :]:
            if (t_b - t_a) > window_s:
                break
            if not norm_b:
                continue
            ratio = difflib.SequenceMatcher(None, norm_a, norm_b).ratio()
            if ratio >= threshold:
                cid_a = assigned.get(idx_a)
                cid_b = assigned.get(idx_b)
                if cid_a is None and cid_b is None:
                    cid = len(clusters)
                    clusters.append([idx_a, idx_b])
                    assigned[idx_a] = cid
                    assigned[idx_b] = cid
                elif cid_a is not None and cid_b is None:
                    clusters[cid_a].append(idx_b)
                    assigned[idx_b] = cid_a
                elif cid_b is not None and cid_a is None:
                    clusters[cid_b].append(idx_a)
                    assigned[idx_a] = cid_b

    r_num = 1
    for members in clusters:
        uniq = sorted(set(members))
        if len(uniq) < 2:
            continue
        label = f"r{r_num:02d}"
        r_num += 1
        for idx in uniq:
            phrases[idx]["cluster"] = label
        phrases[uniq[-1]]["last_in_cluster"] = True

    return phrases


def script_lines(phrases: list[dict], clip: Clip) -> list[dict]:
    """Tag phrases belonging to `clip` with the teleprompter script line active at phrase start."""
    lines = clip.sidecar_lines
    if not lines:
        return phrases
    times = [float(entry["t"]) for entry in lines]
    line_nums = [int(entry["line"]) for entry in lines]

    for p in phrases:
        if p["clip"] != clip.id:
            continue
        wav_t = float(p["start"]) + clip.offset_s
        pos = bisect.bisect_right(times, wav_t) - 1
        if pos >= 0:
            p["script_line"] = line_nums[pos]
    return phrases


def render_markdown(phrases: list[dict]) -> str:
    """Format packed phrases as compact markdown lines for model selection."""
    out = ["# Packed transcripts", ""]
    for p in phrases:
        parts = [
            p["id"],
            p["clip"],
            f"[{float(p['start']):06.2f}-{float(p['end']):06.2f}]",
        ]
        if p.get("cluster"):
            parts.append(str(p["cluster"]))
        if p.get("script_line") is not None:
            parts.append(f"L{p['script_line']}")
        parts.append(p["text"])
        out.append(" ".join(parts))
    out.append("")
    return "\n".join(out)


def write_packed(edit_dir: str | Path, phrases: list[dict]) -> tuple[Path, Path]:
    """Atomically write edit/phrases.json and edit/takes_packed.md."""
    edit = Path(edit_dir)
    phrases_path = edit / "phrases.json"
    md_path = edit / "takes_packed.md"
    write_json_atomic(phrases_path, {"schema": "jorah-video/phrases@1", "phrases": phrases})
    write_text_atomic(md_path, render_markdown(phrases))
    return phrases_path, md_path
