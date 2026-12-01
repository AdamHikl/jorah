"""Command-line interface for jorah-roughcut."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import compile_edl, drive as drive_mod, overlays as overlays_mod, export_otio, gates, render as render_mod, take as take_mod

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
            for key in ("root", "lut_path", "lut_sha256", "ffmpeg", "ffprobe", "graphics"):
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

    stp = sub.add_parser("status")
    _add_common(stp, suppress=True)
    stp.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    cfg = _load_config(args.config)
    for k, attr in (("ffmpeg", "ffmpeg"), ("ffprobe", "ffprobe"), ("encoder", "encoder"), ("lut_path", "lut_path"), ("lut_sha256", "lut_sha256")):
        val = getattr(args, attr, None)
        if val is not None:
            cfg[k] = val

    handlers = {
        "prepare": _cmd_prepare,
        "run": _cmd_run,
        "compile": _cmd_compile,
        "render": _cmd_render,
        "gates": _cmd_gates,
        "export": _cmd_export,
        "status": _cmd_status,
    }
    return handlers[args.cmd](args, cfg)


if __name__ == "__main__":
    sys.exit(main())
