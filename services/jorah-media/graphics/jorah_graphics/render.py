"""Render a Timeline to video, stills or frame hashes, with the mock's pipeline.

Opaque scenes go to ffmpeg as BT.709 limited-range yuv420p (h264/hevc NVENC or
libx264). Transparent overlays go as RGBA into ProRes 4444 (.mov) so the EDL
can lay them over camera footage. Workers rebuild the timeline from its source
(spec or mock) because macOS starts them with spawn, not fork.
"""
import hashlib
import os
import resource
import subprocess
import sys
import threading
import time
from multiprocessing import get_context

from .timeline import to_yuv420

COLOR_TAGS = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]


def build_source(source):
    """source: ("spec", dict) or ("mock", seconds)."""
    kind, arg = source
    if kind == "spec":
        from . import spec
        return spec.build(arg)
    if kind == "mock":
        from . import mock_security
        return mock_security.build(arg)
    raise ValueError(f"unknown source {kind}")


_TL = None
_ALPHA = False


def _init(source, alpha):
    global _TL, _ALPHA
    _TL, _ALPHA = build_source(source), alpha


def _render(key):
    fr = _TL.compose(key)
    return fr.tobytes() if _ALPHA else to_yuv420(fr)


def encoder_args(enc, cq):
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-cq", str(cq),
                "-b:v", "40M", "-maxrate", "80M", "-bufsize", "80M", "-profile:v", "high",
                "-spatial-aq", "1", "-g", "15", "-bf", "2"]
    if enc == "hevc_nvenc":
        return ["-c:v", "hevc_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-cq", str(cq),
                "-b:v", "30M", "-maxrate", "60M", "-bufsize", "60M", "-profile:v", "main",
                "-spatial-aq", "1", "-g", "15", "-bf", "2", "-tag:v", "hvc1"]
    if enc == "libx264":
        return ["-c:v", "libx264", "-preset", "slow", "-crf", str(cq - 2), "-profile:v", "high",
                "-g", "15", "-bf", "2"]
    raise ValueError(f"unknown encoder {enc}")


def ffmpeg_cmd(tl, out, encoder="h264_nvenc", cq=18, alpha=False):
    size = f"{tl.w}x{tl.h}"
    if alpha:
        return ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-y", "-f", "rawvideo", "-pix_fmt", "rgba",
                "-s", size, "-framerate", str(tl.fps), "-i", "-",
                # explicit BT.709 limited range: without it swscale converts RGB with BT.601
                "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "prores_ks", "-profile:v", "4444",
                "-pix_fmt", "yuva444p10le", "-alpha_bits", "16", "-vendor", "apl0"] + COLOR_TAGS + ["-an", out]
    return (["ffmpeg", "-hide_banner", "-loglevel", "warning", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p",
             "-s", size, "-framerate", str(tl.fps)] + COLOR_TAGS + ["-i", "-"] + encoder_args(encoder, cq) +
            ["-pix_fmt", "yuv420p"] + COLOR_TAGS + ["-movflags", "+faststart", "-an", out])


def render_video(source, out, encoder="h264_nvenc", cq=18, workers=6, alpha=False, log=print):
    """Render to a file. Returns {"frames", "unique", "seconds", "exit"}."""
    tl = build_source(source)
    runs = tl.runs()
    cmd = ffmpeg_cmd(tl, out, encoder, cq, alpha)
    log(" ".join(cmd))
    sem = threading.Semaphore(12)

    def gen():
        for k, _ in runs:
            sem.acquire()
            yield k

    t0 = time.time()
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    done = 0
    ctx = get_context("fork" if sys.platform.startswith("linux") else "spawn")
    try:
        with ctx.Pool(workers, initializer=_init, initargs=(source, alpha)) as pool:
            for (k, cnt), buf in zip(runs, pool.imap(_render, gen(), chunksize=1)):
                for _ in range(cnt):
                    ff.stdin.write(buf)
                sem.release()
                prev, done = done, done + cnt
                if done // 300 != prev // 300:
                    el = time.time() - t0
                    log(f"{done}/{tl.frames} frames  {el:.0f}s  {done / el:.1f} fps")
    finally:
        ff.stdin.close()
        rc = ff.wait()
    return {"frames": tl.frames, "unique": len(runs), "seconds": round(time.time() - t0, 2), "exit": rc}


def frame_hashes(tl):
    """SHA-256 of each frame's RGBA pixels (computed once per run of equal frames)."""
    out = []
    for k, cnt in tl.runs():
        out += [hashlib.sha256(tl.compose(k).tobytes()).hexdigest()] * cnt
    return out


def stills(tl, times, out_dir, scale=1.0):
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for t in times:
        fr = tl.compose(tl.frame_key(t))
        if scale != 1.0:
            from PIL import Image
            fr = fr.resize((int(tl.w * scale), int(tl.h * scale)), Image.LANCZOS)
        p = os.path.join(out_dir, f"pil_{t:06.2f}.png")
        fr.save(p)
        paths.append(p)
    return paths


# ---------------------------------------------------------------- measuring
def _proc_tree_rss(root):
    """Sum of VmRSS (bytes) over root and all its descendants. Linux only."""
    kids = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/stat") as f:
                    ppid = int(f.read().rsplit(")", 1)[1].split()[1])
                kids.setdefault(ppid, []).append(int(d))
            except (OSError, ValueError, IndexError):
                pass
    total, todo = 0, [root]
    while todo:
        p = todo.pop()
        todo += kids.get(p, [])
        try:
            with open(f"/proc/{p}/status") as f:
                for ln in f:
                    if ln.startswith("VmRSS:"):
                        total += int(ln.split()[1]) * 1024
        except OSError:
            pass
    return total


class PeakRSS:
    """Samples a process tree's total RSS every `every` seconds (Linux); else maxrss of children."""

    def __init__(self, pid=None, every=0.2):
        self.pid, self.every, self.peak = pid or os.getpid(), every, 0
        self._stop = threading.Event()
        self.linux = os.path.isdir("/proc/self")

    def __enter__(self):
        if self.linux:
            self._t = threading.Thread(target=self._run, daemon=True)
            self._t.start()
        return self

    def _run(self):
        while not self._stop.is_set():
            self.peak = max(self.peak, _proc_tree_rss(self.pid))
            self._stop.wait(self.every)

    def __exit__(self, *exc):
        self._stop.set()
        if self.linux:
            self._t.join()
        else:
            ru = max(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                     resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
            self.peak = ru if sys.platform == "darwin" else ru * 1024
        return False
