"""What this PC can actually do for the worker, measured, not assumed (issue #26).

- nvenc: ffmpeg encodes one second of a 3840x2160 test pattern with h264_nvenc and hevc_nvenc.
- cuda: the roughcut venv's ctranslate2 counts CUDA devices (faster-whisper runs on CPU when 0).

Each check records ok / failed / unknown with the reason; a check that could not run is unknown,
never ok. Written to state/worker-probe.json."""
from .worker import clean_line, now_iso, write_json

SCHEMA = "jorah-media/worker-probe@1"


def nvenc(run, ffmpeg, codec):
    argv = [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
            "testsrc2=size=3840x2160:rate=30:duration=1", "-c:v", codec, "-f", "null", "-"]
    code, _, err = run(argv, 120)
    if code == 127:
        return {"status": "unknown", "detail": clean_line(err, 160)}
    return {"status": "ok" if code == 0 else "failed",
            "detail": "encoded 1 s of 4K" if code == 0 else clean_line(err, 160)}


def cuda(run, python):
    code, out, err = run([python, "-I", "-c",
                          "import ctranslate2; print(ctranslate2.get_cuda_device_count())"], 120)
    if code != 0:
        return {"status": "unknown", "detail": clean_line(err, 160)}
    try:
        n = int(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"status": "unknown", "detail": "no device count printed"}
    return {"status": "ok" if n > 0 else "failed", "devices": n,
            "detail": f"{n} CUDA device(s) for faster-whisper" if n else
            "no CUDA device: faster-whisper runs on the CPU (slower, same result)"}


def probe(cfg, run, clock, root):
    res = {"schema": SCHEMA, "checked_at": now_iso(clock()),
           "h264_nvenc": nvenc(run, cfg["ffmpeg"], "h264_nvenc"),
           "hevc_nvenc": nvenc(run, cfg["ffmpeg"], "hevc_nvenc"),
           "cuda": cuda(run, cfg["roughcut_python"])}
    write_json(root / "state" / "worker-probe.json", res)
    return res
