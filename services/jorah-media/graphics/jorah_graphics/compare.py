"""#28 spike harness: render the same 10 s overlay scene with PIL and with HyperFrames.

PIL side: render the spec to mp4 `runs` times (wall time, peak RAM of the
process tree), then hash every frame of two separate builds for determinism.
HyperFrames side (only with --hf-bin): copy the hand-written twin composition
into the output folder with a local GSAP, render png-sequence twice (pixel
hashes, so PNG metadata can't hide a difference) and mp4 once for timing.
`--offline` runs HyperFrames inside `unshare -rn` (no network, no root), with
telemetry, the update check and skills sync turned off.

A step that fails or is skipped is recorded as null with a reason, never as 0.
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time

from . import spec as specmod
from .prims import fonts_used
from .render import PeakRSS, frame_hashes, render_video, stills

TIMES = (1.8, 5.5, 8.8)  # title card, code callout, lower third
HF_ENV = {"HYPERFRAMES_NO_TELEMETRY": "1", "HYPERFRAMES_NO_UPDATE_CHECK": "1", "HYPERFRAMES_SKIP_SKILLS": "1"}


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _seq_hashes(folder):
    """Pixel SHA-256 of each PNG in a folder, in name order."""
    from PIL import Image
    out = []
    for n in sorted(x for x in os.listdir(folder) if x.lower().endswith(".png")):
        with Image.open(os.path.join(folder, n)) as im:
            out.append(hashlib.sha256(im.convert("RGBA").tobytes()).hexdigest())
    return out


def pil_side(spec, out_dir, workers=6, encoder="h264_nvenc", runs=2, log=print):
    res = {"engine": "pil", "encoder": encoder, "workers": workers, "fonts": fonts_used(), "runs": []}
    for r in range(runs):
        out = os.path.join(out_dir, f"pil_run{r + 1}.mp4")
        with PeakRSS() as pk:
            info = render_video(("spec", spec), out, encoder=encoder, workers=workers, log=log)
        info["peak_rss_mb"] = round(pk.peak / 2 ** 20) if pk.peak else None
        info["sha256"] = _sha(out) if info["exit"] == 0 and os.path.exists(out) else None
        res["runs"].append(info)
    t0 = time.time()
    a, b = frame_hashes(specmod.build(spec)), frame_hashes(specmod.build(spec))
    res["hash_seconds"] = round(time.time() - t0, 2)
    res["frames"] = len(a)
    res["deterministic"] = a == b
    res["unique_frames"] = len(set(a))
    res["stills"] = stills(specmod.build(spec), TIMES, os.path.join(out_dir, "stills"))
    return res


def _hf_cmd(hf_bin, offline):
    pre = ["unshare", "-rn"] if offline and sys.platform.startswith("linux") else []
    return pre + [hf_bin]


def _run_hf(cmd, env, log):
    log(" ".join(cmd))
    t0 = time.time()
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    with PeakRSS(p.pid) as pk:
        tail = p.communicate()[0].splitlines()[-15:]
    return {"exit": p.returncode, "seconds": round(time.time() - t0, 2),
            "peak_rss_mb": round(pk.peak / 2 ** 20) if pk.peak else None, "log_tail": tail}


def hf_side(hf_bin, project, gsap_js, out_dir, workers=6, fps=30, offline=True, log=print):
    res = {"engine": "hyperframes", "offline": offline, "workers": workers, "runs": []}
    if offline and not sys.platform.startswith("linux"):
        res["offline_note"] = "unshare is Linux only; network was NOT cut"
    proj = os.path.join(out_dir, "hf-project")
    shutil.rmtree(proj, ignore_errors=True)
    shutil.copytree(project, proj)
    os.makedirs(os.path.join(proj, "assets"), exist_ok=True)
    shutil.copy(gsap_js, os.path.join(proj, "assets", "gsap.min.js"))
    env = dict(os.environ, **HF_ENV)
    base = _hf_cmd(hf_bin, offline) + ["render", proj, "--fps", str(fps), "--workers", str(workers)]
    seqs = []
    for r in range(2):
        d = os.path.join(out_dir, f"hf_seq{r + 1}")
        shutil.rmtree(d, ignore_errors=True)
        info = _run_hf(base + ["-o", d, "--format", "png-sequence"], env, log)
        info["kind"] = "png-sequence"
        seqs.append(_seq_hashes(d) if info["exit"] == 0 and os.path.isdir(d) else None)
        res["runs"].append(info)
    mp4 = os.path.join(out_dir, "hf.mp4")
    info = _run_hf(base + ["-o", mp4, "--format", "mp4", "--quality", "delivery"], env, log)
    info["kind"] = "mp4"
    info["sha256"] = _sha(mp4) if info["exit"] == 0 and os.path.exists(mp4) else None
    res["runs"].append(info)
    if all(s is not None for s in seqs):
        res["frames"] = len(seqs[0])
        res["deterministic"] = seqs[0] == seqs[1]
        res["unique_frames"] = len(set(seqs[0]))
        res["seq_dir"] = os.path.join(out_dir, "hf_seq1")
    else:
        res["frames"] = res["deterministic"] = res["unique_frames"] = None
        res["seq_dir"] = None
    return res


def side_by_side(pil_stills, seq_dir, fps, out_dir):
    """PIL | HyperFrames at half size each, plus the mean absolute pixel difference."""
    import numpy as np
    from PIL import Image
    names = sorted(x for x in os.listdir(seq_dir) if x.lower().endswith(".png"))
    out = []
    for t, p in zip(TIMES, pil_stills):
        i = min(int(round(t * fps)), len(names) - 1)
        with Image.open(p) as a, Image.open(os.path.join(seq_dir, names[i])) as b:
            a, b = a.convert("RGB"), b.convert("RGB").resize(a.size)
            diff = float(np.abs(np.asarray(a, np.int16) - np.asarray(b, np.int16)).mean())
            w, h = a.width // 2, a.height // 2
            sbs = Image.new("RGB", (2 * w, h))
            sbs.paste(a.resize((w, h), Image.LANCZOS), (0, 0))
            sbs.paste(b.resize((w, h), Image.LANCZOS), (w, 0))
            path = os.path.join(out_dir, f"sbs_{t:05.2f}.png")
            sbs.save(path)
        out.append({"t": t, "path": path, "mean_abs_diff": round(diff, 2)})
    return out


def run(spec_path, out_dir, workers=6, encoder="h264_nvenc", runs=2, hf_bin=None, hf_project=None,
        gsap_js=None, offline=True, log=print):
    os.makedirs(out_dir, exist_ok=True)
    spec = specmod.load(spec_path)
    specmod.validate(spec)
    res = {"spec": os.path.basename(spec_path), "spec_sha256": _sha(spec_path),
           "host": {"system": platform.system(), "machine": platform.machine(), "cpus": os.cpu_count(),
                    "python": platform.python_version()},
           "scene": {k: spec.get(k) for k in ("width", "height", "fps", "duration")},
           "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    res["pil"] = pil_side(spec, out_dir, workers, encoder, runs, log)
    if hf_bin:
        if not (hf_project and gsap_js):
            raise SystemExit("--hf-bin needs --hf-project and --gsap")
        res["hyperframes"] = hf_side(hf_bin, hf_project, gsap_js, out_dir, workers, spec.get("fps", 30), offline, log)
        if res["hyperframes"]["seq_dir"]:
            res["side_by_side"] = side_by_side(res["pil"]["stills"], res["hyperframes"]["seq_dir"],
                                               spec.get("fps", 30), out_dir)
    else:
        res["hyperframes"] = {"skipped": "no --hf-bin (install waits for Adam's yes)"}
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=2)
    return res
