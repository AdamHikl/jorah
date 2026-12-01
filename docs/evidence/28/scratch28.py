"""#28 scratch test on the PC: synthetic 4K clip, every overlay type, real ffmpeg, thumbnails.

Runs as jorah-media in a temporary folder under /tmp, never /srv/jorah-media. Prints JSON results.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path[:0] = ["/opt/jorah/services/jorah-roughcut", "/opt/jorah/services/jorah-roughcut/tests"]
from PIL import Image, ImageDraw  # noqa: E402

from jorah_roughcut import cli, drive  # noqa: E402
from world import FakeTranscriber, SpoolWorld, make_word  # noqa: E402

FF = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y"]
T0 = time.time()
log = []


def step(msg):
    log.append(f"{time.time() - T0:6.1f}s {msg}")
    print(log[-1], file=sys.stderr, flush=True)


w = SpoolWorld()
root = w.root
out = root / "out"
out.mkdir()
step(f"scratch {root}")

# 1. a 20 s 4K BT.709 camera clip with its own sound (a tone with steps, so loudness has something to measure)
src = root / "src.mp4"
subprocess.run(FF + [
    "-f", "lavfi", "-i", "gradients=size=3840x2160:rate=30:duration=20:speed=0.03:n=3:seed=28",
    "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=20",
    "-filter_complex", "[1:a]volume='0.3+0.2*sin(2*PI*t/3)':eval=frame,aformat=channel_layouts=stereo[a]",
    "-map", "0:v", "-map", "[a]", "-vf", "format=yuv420p",
    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
    "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
    "-c:a", "aac", "-b:a", "192k", str(src)], check=True)
step("source clip made")

tdir = w.write_take(take_id="scratch-28", clips=[{
    "rel": "C001.mp4", "sound": "camera", "video_bytes": src.read_bytes(), "duration_s": 20.0,
    "codec": "h264", "width": 3840, "height": 2160, "fps": 30, "color": "rec709", "proxy_done": False}])
proj = w.projects / "scratch-28"

LINES = ["Welcome to the overlay test.", "Eighty one runs passed today.", "My name is Test Person here.",
         "Before and after the fix.", "Here is a still picture.", "And a small picture too.",
         "Now a video insert plays.", "And a small insert ends."]
words = []
for i, line in enumerate(LINES):
    ws = line.split()
    t, span = 0.5 + i * 2.4, 1.8
    for j, tok in enumerate(ws):
        a = t + span * j / len(ws)
        words.append(make_word(tok, round(a, 3), round(a + span / len(ws) * 0.85, 3)))
tr = FakeTranscriber(words, name="fake:scratch-28")

cfg = cli._load_config(None)
step(f"cfg encoder {cfg['encoder']}, graphics {cfg['graphics']}")
deps = drive.Deps(transcriber=tr, ffmpeg=cfg["ffmpeg"], ffprobe=cfg["ffprobe"], cfg=cfg, retranscribe=False,
                  log=lambda m: print("  drive:", m, file=sys.stderr, flush=True))
first = drive.drive(proj, tdir, deps)
step(f"first pass: {first['status']}")

packed = json.loads((proj / "edit" / "takes_packed.json").read_text()) if (proj / "edit" / "takes_packed.json").exists() else None
ids = [f"p{n:04d}" for n in range(1, len(LINES) + 1)]
edit = proj / "edit"
(edit / "selection.json").write_text(json.dumps({
    "schema": "jorah-video/selection@1", "target_seconds": 16.0,
    "segments": [{"phrase_ids": [p]} for p in ids]}))
(edit / "script.txt").write_text("\n".join(LINES) + "\n")
assets = edit / "assets"
assets.mkdir()
im = Image.new("RGB", (1920, 1080), (24, 60, 96))
d = ImageDraw.Draw(im)
for x in range(0, 1920, 160):
    d.rectangle((x, 0, x + 80, 1080), fill=(40, 110, 150))
d.ellipse((660, 240, 1260, 840), fill=(235, 190, 90))
im.save(assets / "still.png")
subprocess.run(FF + [
    "-f", "lavfi", "-i", "smptehdbars=size=1920x1080:rate=30:duration=6",
    "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000:duration=6",
    "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-colorspace", "bt709",
    "-color_primaries", "bt709", "-color_trc", "bt709", "-c:a", "aac", "-shortest", str(assets / "insert.mp4")],
    check=True)
rows = [{"label": "direct", "before": "BLOCK", "after": "BLOCK"},
        {"label": "A: note", "before": "ALLOW", "after": "BLOCK"},
        {"label": "B: search", "before": "ALLOW", "after": "BLOCK"}]
overlays = [
    {"id": "t1-title", "type": "title_card", "from": {"line": 1}, "kicker": "scratch", "title": "Overlay test"},
    {"id": "t2-number", "type": "number_card", "from": {"phrase": "p0002"}, "figure": "81", "caption": "runs, 81 pass",
     "note": "synthetic"},
    {"id": "t3-lower", "type": "lower_third", "from": {"line": 3}, "name": "Test Person", "role": "Synthetic clip"},
    {"id": "t4-before-after", "type": "before_after", "from": {"line": 4}, "title": "Side doors",
     "before_label": "old code", "after_label": "fixed code", "rows": rows},
    {"id": "t5-still-full", "type": "still", "from": {"line": 5}, "src": "assets/still.png", "mode": "full"},
    {"id": "t6-still-pip", "type": "still", "from": {"line": 6}, "src": "assets/still.png", "mode": "pip",
     "corner": "top_right", "scale": 0.35},
    {"id": "t7-insert-full", "type": "insert", "from": {"line": 7}, "src": "assets/insert.mp4", "mode": "full"},
    {"id": "t8-insert-pip", "type": "insert", "from": {"phrase": "p0008"}, "src": "assets/insert.mp4", "mode": "pip",
     "corner": "bottom_left", "scale": 0.3, "in_s": 1.0},
]
(edit / "overlays.json").write_text(json.dumps({"schema": "jorah-video/overlays@1", "script": "script.txt",
                                                "overlays": overlays}, indent=1))
step("selection, script, assets and overlays written")

t1 = time.time()
second = drive.drive(proj, tdir, deps)
step(f"second pass: {second['status']} in {time.time() - t1:.1f}s")
edl = json.loads((edit / "edl.json").read_text())
gates = json.loads((proj / "evidence" / "gates.json").read_text()) if (proj / "evidence" / "gates.json").exists() else {}
renders = sorted(p.name for p in (proj / "render").iterdir())
master = proj / "render" / "final.mp4"
step(f"renders {renders}; master {master}")

probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(master)],
                                  capture_output=True, text=True, check=True).stdout)

# 2. one still per overlay window (70% in) and one of the plain cut, scaled to 960x540
stills = []
for o in edl.get("overlays", []):
    a, b = float(o["start"]), float(o["end"])
    mid = a + 0.7 * (b - a)  # after the build-in (55%), before the fade-out (last 0.45 s)
    name = f"{o['id']}.png"
    subprocess.run(FF + ["-ss", f"{mid:.3f}", "-i", str(master), "-frames:v", "1", "-vf",
                         "scale=960:540:in_color_matrix=bt709:in_range=tv:out_range=pc,format=rgb24",
                         str(out / name)], check=True)
    stills.append({"id": o["id"], "type": o.get("type"), "mode": o.get("mode"), "at_s": round(mid, 3), "file": name})

# 3. thumbnails from a frame of the master, with the check clip for the leak gate
gfx = cfg["graphics"]
tres = subprocess.run([gfx, "thumbnails", "--frame", str(master), "--at", "1.95", "--text", "I tried to hack my own AI",
                       "--highlight", "hack", "--kicker", "81 runs", "--focus", "0.5,0.5", "--check-video",
                       "-o", str(out / "thumbnails")], capture_output=True, text=True)
step(f"thumbnails rc {tres.returncode} {tres.stderr.strip()[-300:]}")
tman = json.loads(tres.stdout) if tres.returncode == 0 else None
tsizes = {}
for p in sorted((out / "thumbnails").glob("thumbnail-*.jpg")):
    with Image.open(p) as t:
        tsizes[p.name] = {"w": t.width, "h": t.height, "bytes": p.stat().st_size, "format": t.format}

# 4. the leak gate on the master and on the thumbnails' check clip
LG = ["/usr/bin/python3", "-I", "/opt/jorah/services/jorah-leakgate/bin/jorah-leakgate", "render"]
srt = master.with_name("master.srt")
leak = {}
for key, vid, tr_srt in (("master", master, srt),
                         ("thumbnails", out / "thumbnails" / "thumbnails-check.mp4",
                          out / "thumbnails" / "thumbnails-check.srt")):
    r = subprocess.run(LG + [str(vid), "--transcript", str(tr_srt), "--out", str(out / f"leakgate-{key}.json")],
                       capture_output=True, text=True)
    leak[key] = {"rc": r.returncode, "tail": (r.stdout + r.stderr).strip()[-400:]}
    step(f"leakgate {key} rc {r.returncode}")

vs = [s for s in probe["streams"] if s["codec_type"] == "video"]
as_ = [s for s in probe["streams"] if s["codec_type"] == "audio"]
res = {
    "scratch": str(root), "first": first.get("status"), "second": second.get("status"),
    "second_detail": {k: v for k, v in second.items() if k != "status"},
    "edl_overlays": edl.get("overlays"), "full_windows": edl.get("full_windows"),
    "edl_duration": {k: edl.get(k) for k in ("total_frames", "fps", "width", "height", "master")},
    "gates": [{k: g.get(k) for k in ("name", "status", "detail")} for g in gates.get("gates", [])],
    "renders": renders, "master": master.name,
    "probe": {"duration": probe["format"].get("duration"), "size": probe["format"].get("size"),
              "video": [{k: s.get(k) for k in ("codec_name", "profile", "width", "height", "pix_fmt", "r_frame_rate",
                                                "color_space", "color_primaries", "color_transfer", "color_range")}
                        for s in vs],
              "audio_streams": len(as_), "audio": [{k: s.get(k) for k in ("codec_name", "sample_rate", "channels")}
                                                   for s in as_]},
    "stills": stills, "thumb_manifest": tman, "thumb_files": tsizes, "leakgate": leak, "log": log,
}
(out / "result.json").write_text(json.dumps(res, indent=1, default=str))
print(json.dumps(res, indent=1, default=str))
