"""jorah-graphics: validate and render overlay specs, thumbnails, the approved mock, and the #28 comparison."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile

from . import spec as specmod


def _src(args):
    return ("mock", args.seconds) if args.cmd == "mock" else ("spec", specmod.load(args.spec))


def fingerprint():
    """SHA-256 over this package's source, the font files it resolves and the Pillow/numpy versions."""
    import numpy
    import PIL

    from .prims import FONT_FILES, font_path

    h = hashlib.sha256()
    pkg = os.path.dirname(os.path.abspath(__file__))
    for name in sorted(os.listdir(pkg)):
        if name.endswith(".py"):
            with open(os.path.join(pkg, name), "rb") as fh:
                h.update(f"src {name}\n".encode() + hashlib.sha256(fh.read()).digest())
    for kind in sorted(FONT_FILES):
        fp = font_path(kind)
        digest = b"pillow-default"
        if fp:
            with open(fp, "rb") as fh:
                digest = hashlib.sha256(fh.read()).digest()
        h.update(f"font {kind} {os.path.basename(fp or '')}\n".encode() + digest)
    h.update(f"pillow {PIL.__version__} numpy {numpy.__version__}\n".encode())
    return h.hexdigest()


def _focus(s):
    try:
        x, y = (float(v) for v in s.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("focus is x,y with each from 0 to 1")
    return (x, y)


def _thumbnails(a):
    from PIL import Image

    from . import thumbs
    if a.frame:
        if a.at is None:
            raise thumbs.ThumbError("--frame needs --at SECONDS")
        with tempfile.TemporaryDirectory(prefix="jorah-thumb-") as td:
            png = os.path.join(td, "frame.png")
            proc = subprocess.run(thumbs.frame_cmd(a.ffmpeg, a.frame, a.at, png), capture_output=True, text=True)
            if proc.returncode != 0 or not os.path.isfile(png):
                raise thumbs.ThumbError(f"ffmpeg could not read a frame at {a.at}s: {proc.stderr.strip()[-300:]}")
            with Image.open(png) as im:
                frame = im.convert("RGB")
    else:
        with Image.open(a.still) as im:
            frame = im.convert("RGB")
    man = thumbs.make(frame, a.text, a.out, highlight=a.highlight, kicker=a.kicker or "", focus=a.focus)
    man["source"] = {"frame": os.path.basename(a.frame), "at": a.at} if a.frame else {"still": os.path.basename(a.still)}
    if a.check_video:
        mp4 = os.path.join(a.out, "thumbnails-check.mp4")
        proc = subprocess.run(thumbs.check_video_cmd(a.ffmpeg, a.out, mp4), capture_output=True, text=True)
        if proc.returncode != 0:
            raise thumbs.ThumbError(f"ffmpeg could not build the check clip: {proc.stderr.strip()[-300:]}")
        with open(os.path.join(a.out, "thumbnails-check.srt"), "w", encoding="utf-8") as fh:
            fh.write(thumbs.check_srt(man["text"], 6))
        man["check"] = {"video": "thumbnails-check.mp4", "transcript": "thumbnails-check.srt"}
    with open(os.path.join(a.out, "thumbnails.json"), "w", encoding="utf-8") as fh:
        json.dump(man, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print(json.dumps(man, ensure_ascii=False))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jorah-graphics")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="check a spec; exit 1 when it is invalid")
    v.add_argument("spec")
    for name in ("render", "mock"):
        p = sub.add_parser(name, help="render a spec" if name == "render" else "render the approved silent mock")
        if name == "render":
            p.add_argument("spec")
        else:
            p.add_argument("--seconds", type=float, default=120.0)
        p.add_argument("-o", "--out", required=True)
        p.add_argument("--encoder", default="h264_nvenc", choices=["h264_nvenc", "hevc_nvenc", "libx264"])
        p.add_argument("--cq", type=int, default=18)
        p.add_argument("--workers", type=int, default=6)
        p.add_argument("--alpha", action="store_true", help="ProRes 4444 .mov with alpha (transparent specs)")
    s = sub.add_parser("stills", help="PNG stills at given times")
    s.add_argument("spec")
    s.add_argument("-o", "--out", required=True)
    s.add_argument("--at", type=float, nargs="+", required=True)
    s.add_argument("--scale", type=float, default=1.0)
    h = sub.add_parser("hashes", help="SHA-256 of every frame's pixels, one per line")
    h.add_argument("spec")
    c = sub.add_parser("compare", help="#28 spike: PIL vs HyperFrames on the same scene")
    c.add_argument("spec")
    c.add_argument("-o", "--out", required=True)
    c.add_argument("--workers", type=int, default=6)
    c.add_argument("--encoder", default="h264_nvenc", choices=["h264_nvenc", "hevc_nvenc", "libx264"])
    c.add_argument("--runs", type=int, default=2)
    c.add_argument("--hf-bin", help="path to node_modules/.bin/hyperframes")
    c.add_argument("--hf-project", help="folder with the HyperFrames twin (index.html)")
    c.add_argument("--gsap", help="local gsap.min.js to copy into the project")
    c.add_argument("--online", action="store_true", help="do not cut the network for HyperFrames")
    sub.add_parser("fingerprint", help="one hash of the engine: source, fonts, Pillow and numpy versions")
    t = sub.add_parser("thumbnails", help="thumbnail-1..3.jpg (1920x1080, <= 2 MB) from a frame or a still")
    src = t.add_mutually_exclusive_group(required=True)
    src.add_argument("--frame", help="the master video; pick the frame with --at")
    src.add_argument("--still", help="a PNG or JPEG instead of a frame")
    t.add_argument("--at", type=float, help="seconds into the master")
    t.add_argument("--text", required=True, help="at most 8 words and 40 characters")
    t.add_argument("--highlight", help="one word of the text to set in the accent colour")
    t.add_argument("--kicker", help="a small label, at most 24 characters")
    t.add_argument("--focus", type=_focus, default=(0.5, 0.5), help="x,y of the subject, 0-1 each (default 0.5,0.5)")
    t.add_argument("--ffmpeg", default="ffmpeg")
    t.add_argument("--check-video", action="store_true",
                   help="also write thumbnails-check.mp4 and .srt for jorah-leakgate render")
    t.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "fingerprint":
        print(fingerprint())
        return 0
    try:
        if a.cmd == "thumbnails":
            return _thumbnails(a)
        if a.cmd == "validate":
            specmod.validate(specmod.load(a.spec))
            print("ok")
            return 0
        if a.cmd in ("render", "mock"):
            from .render import render_video
            res = render_video(_src(a), a.out, a.encoder, a.cq, a.workers, a.alpha)
            print(json.dumps(res))
            return 0 if res["exit"] == 0 else 1
        if a.cmd == "stills":
            from .render import stills
            for p in stills(specmod.build(specmod.load(a.spec)), a.at, a.out, a.scale):
                print(p)
            return 0
        if a.cmd == "hashes":
            from .render import frame_hashes
            print("\n".join(frame_hashes(specmod.build(specmod.load(a.spec)))))
            return 0
        if a.cmd == "compare":
            from . import compare
            res = compare.run(a.spec, a.out, a.workers, a.encoder, a.runs, a.hf_bin, a.hf_project, a.gsap,
                              offline=not a.online)
            print(json.dumps({k: res[k] for k in ("pil", "hyperframes")}, default=str)[:4000])
            return 0
    except specmod.SpecError as e:
        print(f"invalid spec: {e}", file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 2
