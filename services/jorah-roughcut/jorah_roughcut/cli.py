"""Command-line interface for jorah-roughcut."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import compile_edl, drive as drive_mod, overlays as overlays_mod, export_otio, gates, render as render_mod, take as take_mod
from . import music as music_mod, plan_lines as plan_lines_mod, transcribe, write_json_atomic

SYSTEM_CONFIG = Path("/etc/jorah-media/ingest.json")
DEFAULT_ROOT = Path("/srv/jorah-media")


class _FixedTranscriber:
    """Fixed-transcript loader for --transcriber fake:<path.json> dry runs."""

    def __init__(self, json_path: Path) -> None:
        self.path = json_path
        self.data = json.loads(json_path.read_text(encoding="utf-8"))
        self.name = f"fake:{json_path.name}"

    def transcribe(self, audio_path: Path, language: str | None = None) -> dict:
        if isinstance(self.data, dict) and "words" in self.data:
            return {
                "language": str(self.data.get("language") or language or "en"),
                "words": list(self.data.get("words") or []),
            }
        raise ValueError(f"{self.path}: expected JSON object with 'words' list")


def _load_config(config_path: Path | None) -> dict:
    cfg = {
        "root": str(DEFAULT_ROOT),
        "lut_path": "/srv/jorah-media/luts/apple-log-to-rec709.cube",
        "lut_sha256": None,
        "encoder": "h264_nvenc",
        "ffmpeg": "ffmpeg",
        "ffprobe": "ffprobe",
        # the wrapper scripts/pc/install-video-tools.sh --only graphics writes; used only with overlays
        "graphics": "/opt/jorah-tools/graphics/bin/jorah-graphics",
    }
    path = config_path if config_path else (SYSTEM_CONFIG if SYSTEM_CONFIG.is_file() else None)
    if path and path.is_file():
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for key in ("root", "lut_path", "lut_sha256", "ffmpeg", "ffprobe", "graphics", "music_lock", "music_dir"):
                if key in raw:
                    cfg[key] = raw[key]
            if "proxy_encoder" in raw and "encoder" not in raw:
                cfg["encoder"] = raw["proxy_encoder"]
            if "encoder" in raw:
                cfg["encoder"] = raw["encoder"]
    return cfg


def _resolve_project(args, cfg: dict, take_dir: Path | None = None) -> Path:
    if args.project:
        return Path(args.project)
    root = Path(args.root or cfg["root"])
    slug = args.slug or (take_dir.name if take_dir else None)
    if not slug:
        raise SystemExit("provide --project DIR or --slug / TAKE_DIR")
    return root / "projects" / slug


def _build_deps(args, cfg: dict) -> drive_mod.Deps:
    transcriber = None
    spec = getattr(args, "transcriber", None)
    if spec and spec.startswith("fake:"):
        transcriber = _FixedTranscriber(Path(spec[5:]))
    return drive_mod.Deps(
        transcriber=transcriber,
        ffmpeg=cfg.get("ffmpeg", "ffmpeg"),
        ffprobe=cfg.get("ffprobe", "ffprobe"),
        cfg=cfg,
        language=getattr(args, "language", None),
        retranscribe=True,
        model=getattr(args, "model", None),
        log=lambda m: print(m, file=sys.stderr),
    )


def _cmd_prepare(args, cfg: dict) -> int:
    proj = _resolve_project(args, cfg, args.take_dir)
    res = drive_mod.drive(proj, args.take_dir, _build_deps(args, cfg), stop_after="pack")
    print(json.dumps(res, indent=1))
    return 0


def _cmd_run(args, cfg: dict) -> int:
    proj = _resolve_project(args, cfg, args.take_dir)
    res = drive_mod.drive(proj, args.take_dir, _build_deps(args, cfg))
    print(json.dumps(res, indent=1))
    return 0


def _cmd_compile(args, cfg: dict) -> int:
    proj = _resolve_project(args, cfg, args.take_dir)
    take = take_mod.load_take(args.take_dir)
    phrases = json.loads((proj / "edit" / "phrases.json").read_text(encoding="utf-8")).get("phrases") or []
    selection = json.loads((proj / "edit" / "selection.json").read_text(encoding="utf-8"))
    ov_path = proj / "edit" / "overrides.json"
    overrides = json.loads(ov_path.read_text(encoding="utf-8")) if ov_path.is_file() else None
    words_by_clip: dict[str, list[dict]] = {}
    meta: dict[str, dict] = {}
    for clip in take.clips:
        rec = json.loads((proj / "edit" / "transcripts" / f"{clip.id}.json").read_text(encoding="utf-8"))
        words_by_clip[clip.id] = rec.get("words") or []
        meta[clip.id] = rec
    ov_doc, script_text, assets, _ = overlays_mod.load(proj / "edit")
    edl = compile_edl.compile_edl(
        phrases,
        words_by_clip,
        take,
        selection,
        overrides=overrides,
        transcript_meta=meta,
        overlays_doc=ov_doc,
        script_text=script_text,
        assets=assets,
    )
    out = compile_edl.write_edl(proj / "edit", edl)
    print(json.dumps({"edl": str(out), "computed_seconds": edl["computed_seconds"]}, indent=1))
    return 0


def _cmd_render(args, cfg: dict) -> int:
    proj = _resolve_project(args, cfg, args.take_dir)
    take = take_mod.load_take(args.take_dir)
    edl = json.loads((proj / "edit" / "edl.json").read_text(encoding="utf-8"))
    words_by_clip = {
        c.id: json.loads((proj / "edit" / "transcripts" / f"{c.id}.json").read_text(encoding="utf-8")).get("words") or []
        for c in take.clips
    }
    res = render_mod.render(proj, take, edl, None, cfg, words_by_clip=words_by_clip)
    print(json.dumps({"final": str(res["final"]), "srt": str(res["srt"])}, indent=1))
    return 0


def _cmd_gates(args, cfg: dict) -> int:
    proj = _resolve_project(args, cfg)
    final = args.final or (proj / "render" / "final.mp4")
    edl_path = args.edl or (proj / "edit" / "edl.json")
    retranscript = None
    if args.retranscript:
        data = json.loads(args.retranscript.read_text(encoding="utf-8"))
        retranscript = data.get("words") if isinstance(data, dict) else data
    report = gates.run_gates(
        final,
        edl_path,
        proj,
        ffmpeg=cfg.get("ffmpeg", "ffmpeg"),
        ffprobe=cfg.get("ffprobe", "ffprobe"),
        retranscript_words=retranscript,
        music_lock=cfg.get("music_lock"),
    )
    print(json.dumps(report, indent=1))
    return 0 if report["ok"] else 1


def _cmd_export(args, cfg: dict) -> int:
    proj = _resolve_project(args, cfg, args.take_dir)
    take = take_mod.load_take(args.take_dir)
    edl = json.loads((proj / "edit" / "edl.json").read_text(encoding="utf-8"))
    otio_path, xml_path = export_otio.export(edl, take, proj)
    print(json.dumps({"otio": str(otio_path), "fcp7_xml": str(xml_path) if xml_path else None}, indent=1))
    return 0


def _cmd_music_scan(args, cfg: dict) -> int:
    root = Path(args.root or cfg["root"])
    out = Path(args.out) if args.out else root / "state" / "music-scan.json"
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    doc = music_mod.scan(cfg["music_dir"], today)
    write_json_atomic(out, doc)
    print(json.dumps({"status": "ok", "tracks": len(doc["tracks"]), "refused": len(doc["refused"]), "out": str(out)}))
    return 0


def _cmd_music_rank(args, cfg: dict) -> int:
    proj = _resolve_project(args, cfg, args.take_dir)
    brief_path = proj / "edit" / "music-brief.json"
    if brief_path.is_symlink() or not brief_path.is_file():
        if brief_path.is_symlink():
            raise SystemExit("edit/music-brief.json is a link")
        print(json.dumps({"status": "no_brief"}))
        return 0
    try:
        raw = json.loads(brief_path.read_text(encoding="utf-8"))
    except ValueError:
        raise SystemExit("edit/music-brief.json is not valid JSON") from None
    try:
        brief = music_mod.check_brief(raw)
        lock = music_mod.load_lock(cfg.get("music_lock"))
    except music_mod.MusicError as e:
        print(json.dumps({"status": "error", "reason": str(e)}))
        print(f"music-rank: {e}", file=sys.stderr)  # the worker reads stderr on a nonzero exit
        return 1
    cache_dir = Path(args.root or cfg["root"]) / "state" / "music-tracks"
    dry_run = None
    if str(getattr(args, "transcriber", "") or "").startswith("fake:"):
        # A fixed transcript says nothing about a track's vocals: a dry run measures into a
        # throwaway folder and never writes the shared cache that real runs trust.
        dry_run = tempfile.TemporaryDirectory(prefix="music-rank-dry-")
        cache_dir = Path(dry_run.name)
    try:
        return _rank_into(args, cfg, proj, brief, lock, cache_dir)
    finally:
        if dry_run is not None:
            dry_run.cleanup()


def _rank_into(args, cfg: dict, proj: Path, brief: dict, lock: dict, cache_dir: Path) -> int:
    ffmpeg = cfg.get("ffmpeg", "ffmpeg")
    deps = _build_deps(args, cfg)
    built: list = []  # the transcriber, built once and only when a track still needs vocals measured

    def transcriber():
        if not built:
            t = deps.transcriber
            if t is None:
                try:
                    t = transcribe.FasterWhisperTranscriber(model=getattr(args, "model", None))
                except transcribe.TranscribeError as e:
                    print(f"vocals left unknown: {e}", file=sys.stderr)
                    t = None
            built.append(t)
        return built[0]

    def measure(path, sha256):
        cached = music_mod._cached(cache_dir / f"{sha256}.json", sha256)
        needs_vocals = cached is None or cached.get("vocals") is None
        return music_mod.measure_track(
            path, sha256, run=None, ffmpeg=ffmpeg,
            transcriber=transcriber() if needs_vocals else None, cache_dir=cache_dir,
        )

    doc = music_mod.rank(brief, lock, cfg["music_dir"], measure)
    write_json_atomic(proj / "edit" / "music-candidates.json", doc)
    print(json.dumps({"status": "ok", "candidates": len(doc["candidates"]), "rejected": doc["rejected"]}))
    return 0


def _cmd_plan_lines(args, cfg: dict) -> int:
    proj = _resolve_project(args, cfg, args.take_dir)
    try:
        res = plan_lines_mod.plan_lines(proj)
    except plan_lines_mod.PlanLinesError as e:
        raise SystemExit(f"plan-lines: {e}") from None
    print(json.dumps(res))
    return 0


def _cmd_status(args, cfg: dict) -> int:
    proj = _resolve_project(args, cfg)
    state_path = proj / "state.json"
    gates_path = proj / "evidence" / "gates.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {"status": "missing"}
    if gates_path.is_file():
        state["gates"] = json.loads(gates_path.read_text(encoding="utf-8"))
    if args.json:
        print(json.dumps(state, indent=1))
    else:
        print(f"project {proj}: status={state.get('status')}, stages={len(state.get('stages') or {})}")
        if "gates" in state:
            print(f"  gates ok={state['gates'].get('ok')}")
    return 0


def _add_common(p: argparse.ArgumentParser, suppress: bool = False) -> None:
    d = argparse.SUPPRESS if suppress else None
    p.add_argument("--root", type=Path, default=d, help=f"Media root (default {DEFAULT_ROOT})")
    p.add_argument("--config", type=Path, default=d, help=f"JSON config (default {SYSTEM_CONFIG})")
    p.add_argument("--project", type=Path, default=d, help="Project directory (<root>/projects/<slug>)")
    p.add_argument("--slug", default=d, help="Project slug (default take directory name)")
    p.add_argument("--ffmpeg", default=d)
    p.add_argument("--ffprobe", default=d)
    p.add_argument("--encoder", default=d)
    p.add_argument("--lut-path", default=d)
    p.add_argument("--lut-sha256", default=d)
    p.add_argument("--music-lock", default=d, help="Music licence lock (default none: no records)")
    p.add_argument("--music-dir", default=d, help="Music shelf (default <root>/music)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="jorah-roughcut", description="Jorah transcript rough-cut pipeline")
    _add_common(ap, suppress=False)
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("prepare", "run"):
        sp = sub.add_parser(name)
        _add_common(sp, suppress=True)
        sp.add_argument("take_dir", type=Path, help="Spooled take directory")
        sp.add_argument("--transcriber", default="faster-whisper", help="'faster-whisper' or 'fake:<path.json>'")
        sp.add_argument("--language", default=None)
        sp.add_argument("--model", default=None, help="faster-whisper model directory (default /opt/jorah-tools/models/faster-whisper-large-v3)")

    for name in ("compile", "render", "export"):
        sp = sub.add_parser(name)
        _add_common(sp, suppress=True)
        sp.add_argument("take_dir", type=Path, help="Spooled take directory")

    gp = sub.add_parser("gates")
    _add_common(gp, suppress=True)
    gp.add_argument("final", type=Path, nargs="?", default=None)
    gp.add_argument("edl", type=Path, nargs="?", default=None)
    gp.add_argument("--retranscript", type=Path, default=None)

    msp = sub.add_parser("music-scan", help="Propose licence records for the music shelf")
    _add_common(msp, suppress=True)
    msp.add_argument("--out", type=Path, default=None, help="Output (default <root>/state/music-scan.json)")

    mrp = sub.add_parser("music-rank", help="Measure and rank the shelf for edit/music-brief.json")
    _add_common(mrp, suppress=True)
    mrp.add_argument("take_dir", type=Path, help="Spooled take directory")
    mrp.add_argument("--transcriber", default="faster-whisper", help="'faster-whisper' or 'fake:<path.json>'")
    mrp.add_argument("--model", default=None, help="faster-whisper model directory")
    mrp.add_argument("--language", default=None, help="Accepted for the worker's shared roughcut_args; unused")

    plp = sub.add_parser("plan-lines", help="Which script lines the cut in edit/edl.json keeps (read-only)")
    _add_common(plp, suppress=True)
    plp.add_argument("take_dir", type=Path, help="Spooled take directory")
    for flag in ("--transcriber", "--model", "--language"):
        plp.add_argument(flag, default=None, help="Accepted for the worker's shared roughcut_args; unused")

    stp = sub.add_parser("status")
    _add_common(stp, suppress=True)
    stp.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    cfg = _load_config(args.config)
    for k, attr in (
        ("ffmpeg", "ffmpeg"), ("ffprobe", "ffprobe"), ("encoder", "encoder"), ("lut_path", "lut_path"),
        ("lut_sha256", "lut_sha256"), ("music_lock", "music_lock"), ("music_dir", "music_dir"),
    ):
        val = getattr(args, attr, None)
        if val is not None:
            cfg[k] = val
    cfg.setdefault("music_lock", None)
    if not cfg.get("music_dir"):
        cfg["music_dir"] = str(Path(getattr(args, "root", None) or cfg["root"]) / "music")

    handlers = {
        "prepare": _cmd_prepare,
        "run": _cmd_run,
        "compile": _cmd_compile,
        "render": _cmd_render,
        "gates": _cmd_gates,
        "export": _cmd_export,
        "status": _cmd_status,
        "music-scan": _cmd_music_scan,
        "music-rank": _cmd_music_rank,
        "plan-lines": _cmd_plan_lines,
    }
    return handlers[args.cmd](args, cfg)


if __name__ == "__main__":
    sys.exit(main())
