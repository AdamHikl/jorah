"""jorah-graphics: validate and render overlay specs, the approved mock, and the #28 comparison."""
import argparse
import json
import sys

from . import spec as specmod


def _src(args):
    return ("mock", args.seconds) if args.cmd == "mock" else ("spec", specmod.load(args.spec))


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
    a = ap.parse_args(argv)

    try:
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
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 2
