"""The media worker with fake tools: every stage, every stop, and the render folder the pack reads
(issue #26). The leak gate's `cleared` and the pack's check are the real code."""
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parents[3] / "jorah-leakgate"))
sys.path.insert(0, str(HERE.parents[3] / "jorah-youtube"))

from jorah_media_worker import selection as sl  # noqa: E402
from jorah_media_worker import worker as wk  # noqa: E402
from jorah_media_worker import probe as pr  # noqa: E402
from jorah_leakgate import gate  # noqa: E402
from jorah_youtube import pack  # noqa: E402

PHRASES = [
    {"id": "p0001", "clip": "c1", "start": 0.0, "end": 2.0, "text": "Hello and welcome."},
    {"id": "p0002", "clip": "c1", "start": 2.6, "end": 5.0, "text": "Today we build a thing.",
     "cluster": "r01"},
    {"id": "p0003", "clip": "c1", "start": 5.6, "end": 6.0, "text": "um"},
    {"id": "p0004", "clip": "c1", "start": 6.6, "end": 9.0, "text": "Today we build a thing!",
     "cluster": "r01", "last_in_cluster": True},
    {"id": "p0005", "clip": "c2", "start": 0.0, "end": 3.0, "text": "First, the plan."},
]


def sha(b):
    return hashlib.sha256(b).hexdigest()


CREDIT = ('"Calm Piece" Kevin MacLeod (incompetech.com)\nLicensed under Creative Commons: By '
          'Attribution 4.0 License\nhttp://creativecommons.org/licenses/by/4.0/')
MUSIC_SHELF = [
    {"sha256": sha(b"track a"), "file": "audio-library-no-attribution/calm/Quiet - Someone.mp3",
     "title": "Quiet", "artist": "Someone", "licence": "audio-library-no-attribution",
     "source": "YouTube Audio Library", "credit": None, "mood": "calm"},
    {"sha256": sha(b"track b"), "file": "incompetech-cc-by-4/calm/Calm Piece - Kevin MacLeod.mp3",
     "title": "Calm Piece", "artist": "Kevin MacLeod", "licence": "incompetech-cc-by-4",
     "source": "incompetech.com", "credit": CREDIT, "mood": "calm"},
    {"sha256": sha(b"track c"), "file": "audio-library-no-attribution/calm/Soft - Other.mp3",
     "title": "Soft", "artist": "Other", "licence": "audio-library-no-attribution",
     "source": "YouTube Audio Library", "credit": None, "mood": "calm"},
]


class FakeTools:
    """roughcut, the leak gate's `render` and jorah-graphics, as the worker calls them."""

    def __init__(self, root):
        self.root = root
        self.calls = []
        self.prepare_code = 0
        self.run_code = 0
        self.roughcut_ok = True
        self.leak = "pass"           # pass | fail | unknown | none (writes nothing) | other-file
        self.thumbnails = False      # graphics fails as if not installed
        self.thumb_leak = None       # the leak gate's verdict on the thumbnails' check clip
        self.overlays_applied = 0
        self.music_candidates = 2    # how many shelf tracks music-rank lets through
        self.seen_brief = None

    def __call__(self, argv, timeout, cwd=None):
        self.calls.append(argv)
        name = Path(argv[0]).name
        if name == "roughcut":
            return self.roughcut(argv)
        if name == "leakgate":
            return self.leakgate(argv)
        if name == "graphics":
            return self.graphics(argv)
        raise AssertionError(f"unexpected command {argv}")

    def proj(self, argv):
        return self.root / "projects" / argv[argv.index("--slug") + 1]

    def roughcut(self, argv):
        cmd, proj = argv[1], self.proj(argv)
        edit = proj / "edit"
        edit.mkdir(parents=True, exist_ok=True)
        if cmd == "prepare":
            if self.prepare_code:
                return self.prepare_code, "", "Traceback ...\nRuntimeError: whisper ran out of memory"
            (edit / "phrases.json").write_text(json.dumps({"schema": sl.PHRASES_SCHEMA, "phrases": PHRASES}))
            (edit / "takes_packed.md").write_text("# Packed transcripts\n")
            return 0, json.dumps({"status": "needs_selection", "project": str(proj)}), "log\n"
        if cmd == "music-rank":
            return self.music_rank(edit)
        if self.run_code:
            return self.run_code, "", "EdlError: computed 40 s vs target 20 s"
        sel = (edit / "selection.json").read_bytes()
        (proj / "render").mkdir(exist_ok=True)
        (proj / "evidence").mkdir(exist_ok=True)
        final, srt = proj / "render" / "final.mp4", proj / "render" / "master.srt"
        final.write_bytes(b"video for " + sel)
        srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n")
        edl = {"overlays": [{}] * self.overlays_applied}
        cues = self.compile_music(edit)
        if cues:
            edl["music"] = cues
        (edit / "edl.json").write_text(json.dumps(edl))
        gates =[{"name": "duration", "status": "pass", "detail": ""},
                 {"name": "loudness", "status": "pass" if self.roughcut_ok else "fail", "detail": ""}]
        (proj / "evidence" / "gates.json").write_text(json.dumps(
            {"schema": "jorah-video/gates@1", "ok": self.roughcut_ok, "gates": gates}))
        return 0, json.dumps({"status": "done", "final": str(final), "srt": str(srt),
                              "gates_ok": self.roughcut_ok}), ""

    def music_rank(self, edit):
        """`jorah-roughcut music-rank`: self.music_candidates tracks pass, none of brief["avoid"]."""
        brief = edit / "music-brief.json"
        if not brief.is_file():
            return 0, json.dumps({"status": "no_brief"}), ""
        self.seen_brief = json.loads(brief.read_text())
        shelf = [t for t in MUSIC_SHELF if t["sha256"] not in self.seen_brief["avoid"]]
        cands = [dict(t, rank=i + 1) for i, t in enumerate(shelf[:self.music_candidates])]
        rejected = {"vocals": 1, "recent": len(MUSIC_SHELF) - len(shelf)}
        (edit / "music-candidates.json").write_text(json.dumps(
            {"schema": "jorah-video/music-candidates@1", "rejected": rejected, "candidates": cands}))
        return 0, "measuring 3 tracks\n" + json.dumps(
            {"status": "ok", "candidates": len(cands), "rejected": rejected}), ""

    def compile_music(self, edit):
        """What roughcut's compile does with a brief: edit/music.json and the EDL's music slot."""
        doc_path = edit / "music.json"
        brief, cands = edit / "music-brief.json", edit / "music-candidates.json"
        if not brief.is_file() or not cands.is_file():
            doc_path.unlink(missing_ok=True)
            return []
        pick = json.loads(brief.read_text())["pick"]
        cands = json.loads(cands.read_text())["candidates"]
        if pick == "none" or pick > len(cands):
            doc_path.write_text(json.dumps({"schema": "jorah-video/music@1", "pick": "none",
                                            "track": None, "cues": [], "reason": "asked for no music"}))
            return []
        t = cands[pick - 1]
        cues = [{"id": "intro", "start_s": 0.0, "end_s": 8.0, "track_in_s": 0.0, "fade_in_s": 1.0,
                 "fade_out_s": 3.0, "anchor": {"chapter": 2}},
                {"id": "outro", "start_s": 20.0, "end_s": 30.0, "track_in_s": 0.0, "fade_in_s": 2.0,
                 "fade_out_s": 3.0, "anchor": {"last_s": 10}}]
        track = {k: t[k] for k in ("sha256", "file", "title", "artist", "licence", "source", "credit")}
        doc_path.write_text(json.dumps({"schema": "jorah-video/music@1", "pick": pick,
                                        "track": dict(track, duration_s=120.0, loudness_i=-15.0),
                                        "cues": cues, "reason": "rank 1"}))
        return [{"id": c["id"], "track": t["sha256"], "file": t["file"], "start_s": c["start_s"],
                 "end_s": c["end_s"], "track_in_s": 0.0, "fade_in_s": c["fade_in_s"],
                 "fade_out_s": 3.0, "loudness_i": -15.0} for c in cues]

    def leakgate(self, argv):
        if argv[1] == "cleared":
            ok, why = gate.cleared(argv[2], argv[3])
            return (0, "cleared", "") if ok else (1, f"not cleared: {why}", "")
        video, out = Path(argv[2]), Path(argv[argv.index("--out") + 1])
        if video.name == "thumbnails-check.mp4" and self.thumb_leak:
            saved = self.leak, self.thumb_leak
            self.leak, self.thumb_leak = self.thumb_leak, None
            try:
                return self.leakgate(argv)
            finally:
                self.leak, self.thumb_leak = saved
        if self.leak == "none":
            return 2, "", "Traceback ...\nOSError: tesseract not found"
        status = "pass" if self.leak == "other-file" else self.leak
        digest = sha(b"another file") if self.leak == "other-file" else sha(video.read_bytes())
        rec = {"schema": gate.SCHEMA, "status": status, "checked_at": "2026-12-01T10:00:00Z",
               "render": {"path": str(video), "sha256": digest, "duration_s": 12.0},
               "hits": [{"rule": "denylist", "source": "ocr", "at": 1.0, "until": 2.0, "frames": 3,
                         "hint": "a****z"}] if status == "fail" else [],
               "problems": ["the denylist is empty"] if status == "unknown" else []}
        gate.write(rec, out)
        return {"pass": 0, "fail": 1}.get(status, 2), "", ""

    def graphics(self, argv):
        if not self.thumbnails:
            return 127, "", "No such file or directory: jorah-graphics"
        assert argv[1] == "thumbnails" and "--check-video" in argv and "--frame" in argv
        self.thumb_argv = argv
        out = Path(argv[argv.index("-o") + 1])
        for i in (1, 2, 3):
            (out / f"thumbnail-{i}.jpg").write_bytes(b"\xff\xd8\xff fake jpeg")
        (out / "thumbnails-check.mp4").write_bytes(b"check clip")
        (out / "thumbnails-check.srt").write_text("1\n00:00:00,000 --> 00:00:06,000\nHello\n")
        return 0, "", ""


class WorkerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "srv"
        for d in ("spool", "projects", "renders", "requests", "state"):
            (self.root / d).mkdir(parents=True)
        self.now = [1_000_000.0]
        self.tools = FakeTools(self.root)
        self.cfg = dict(wk.DEFAULTS, root=str(self.root), roughcut=["roughcut"],
                        leakgate=["leakgate"], graphics=["graphics"],
                        gate_watch=[str(self.tmp / "deny.txt")])
        self.logs = []

    def worker(self):
        return wk.Worker(self.cfg, run=self.tools, log=self.logs.append, clock=lambda: self.now[0])

    def take(self, slug="ep01", status="ready"):
        d = self.root / "spool" / slug
        d.mkdir(exist_ok=True)
        (d / "take.json").write_text(json.dumps({"schema": "jorah-media/take@1", "status": status}))
        return d

    def rec(self, w, slug="ep01"):
        return w.state["takes"][slug]

    def on_disk(self, slug="ep01"):
        return json.loads((self.root / "state" / "worker.json").read_text())["takes"][slug]

    def request(self, body, slug="ep01"):
        d = self.root / "requests" / slug
        d.mkdir(exist_ok=True)
        (d / "selection.json").write_text(json.dumps(body))


class Intake(WorkerCase):
    def test_a_take_the_intake_has_not_finished_waits(self):
        for status, words in (("ingesting", "still working"), ("ask", "question for Adam"),
                              ("failed", "intake failed")):
            with self.subTest(status=status):
                self.take(status=status)
                w = self.worker()
                w.once()
                self.assertIn(words, self.rec(w)["message"])
                self.assertFalse(self.rec(w)["review_ready"])
                self.assertEqual(self.tools.calls, [])

    def test_links_and_odd_names_in_the_spool_are_ignored(self):
        self.take()
        (self.root / "spool" / "-bad").mkdir()
        (self.root / "spool" / "link").symlink_to(self.root / "spool" / "ep01")
        self.assertEqual(self.worker().takes(), ["ep01"])


class HappyPath(WorkerCase):
    def test_a_ready_take_becomes_a_render_the_pack_accepts(self):
        self.take()
        w = self.worker()
        w.once()
        rec = self.on_disk()
        self.assertEqual((rec["stage"], rec["state"]), ("review", "ready"), rec["message"])
        self.assertTrue(rec["review_ready"])
        self.assertEqual(rec["cut"]["source"], "auto")
        self.assertEqual(rec["leak_gate"]["status"], "pass")
        self.assertEqual([h["stage"] for h in rec["history"]],
                         ["transcribe", "cut", "render", "leak_gate", "publish", "review"])
        folder = self.root / "renders" / "ep01"
        names = sorted(p.name for p in folder.iterdir())
        self.assertEqual(names, ["gates.json", "master.mp4", "master.srt", "render.json",
                                 "roughcut-gates.json"])
        self.assertEqual(gate.cleared(folder / "gates.json", folder / "master.mp4"), (True, ""))
        pack.leak_gate(folder, pack.sha256_of(folder / "master.mp4"))       # no PackRefused
        for n in names:                                                     # Jorah's pack reads them
            self.assertEqual((folder / n).stat().st_mode & 0o777, 0o644, n)
        render = json.loads((folder / "render.json").read_text())
        self.assertEqual(render["thumbnails"]["status"], "missing")
        self.assertEqual(render["overlays"], {"file": "absent", "applied": 0})
        self.assertEqual(rec["render"]["sha256"], pack.sha256_of(folder / "master.mp4"))
        self.assertFalse([p for p in (self.root / "renders").iterdir() if p.name.startswith(".")])

    def test_the_default_cut_keeps_the_last_retake_and_drops_filler(self):
        self.take()
        self.worker().once()
        sel = json.loads((self.root / "projects" / "ep01" / "edit" / "selection.json").read_text())
        self.assertEqual([s["phrase_ids"] for s in sel["segments"]], [["p0001"], ["p0004"], ["p0005"]])
        self.assertEqual(sel["author"], "auto")

    def test_nothing_runs_again_while_the_inputs_are_the_same(self):
        self.take()
        self.worker().once()
        n = len(self.tools.calls)
        w = self.worker()
        w.once()
        self.assertEqual(len(self.tools.calls), n)
        self.assertEqual(self.rec(w)["state"], "ready")

    def thumb_spec(self, **kw):
        spec = {"schema": "jorah-video/thumbnail@1", "text": "My first video", "at": 3.5,
                "highlight": "first", "focus": [0.3, 0.5], **kw}
        edit = self.root / "projects" / "ep01" / "edit"
        edit.mkdir(parents=True, exist_ok=True)
        (edit / "thumbnail.json").write_text(json.dumps(spec))

    def test_thumbnails_are_published_after_their_check_clip_passes(self):
        self.tools.thumbnails = True
        self.take()
        self.thumb_spec()
        w = self.worker()
        w.once()
        folder = self.root / "renders" / "ep01"
        self.assertEqual(sorted(p.name for p in folder.glob("thumbnail-*")),
                         ["thumbnail-1.jpg", "thumbnail-2.jpg", "thumbnail-3.jpg"])
        th = self.rec(w)["render"]["thumbnails"]
        self.assertEqual((th["status"], th["leak_gate"]), ("present", "pass"))
        self.assertTrue((folder / "thumbnails-gates.json").is_file())
        a = self.tools.thumb_argv
        self.assertEqual(a[a.index("--frame") + 1], str(folder / "master.mp4").replace(
            "/ep01/", "/.ep01.partial/"))
        self.assertEqual((a[a.index("--at") + 1], a[a.index("--text") + 1], a[a.index("--focus") + 1]),
                         ("3.5", "My first video", "0.3,0.5"))

    def test_thumbnails_the_leak_gate_stops_are_not_published(self):
        for verdict in ("fail", "unknown"):
            with self.subTest(verdict=verdict):
                self.setUp()
                self.tools.thumbnails, self.tools.thumb_leak = True, verdict
                self.take()
                self.thumb_spec()
                w = self.worker()
                w.once()
                folder = self.root / "renders" / "ep01"
                self.assertEqual(list(folder.glob("thumbnail-*")), [])
                th = self.rec(w)["render"]["thumbnails"]
                self.assertEqual((th["status"], th["leak_gate"]), ("blocked", verdict))
                # The cut itself still reaches review: the thumbnails are a separate gate.
                self.assertEqual(self.rec(w)["state"], "ready")

    def test_thumbnails_are_missing_without_a_spec_or_with_a_bad_one(self):
        self.tools.thumbnails = True
        self.take()
        w = self.worker()
        w.once()
        self.assertIn("thumbnail.json", self.rec(w)["render"]["thumbnails"]["reason"])
        self.thumb_spec(at=-1)
        w = self.worker()
        w.once()   # a new spec is a changed input, so the take runs again
        th = self.rec(w)["render"]["thumbnails"]
        self.assertEqual(th["status"], "missing")
        self.assertIn("at must be", th["reason"])
        self.assertFalse(any(Path(c[0]).name == "graphics" for c in self.tools.calls))

    def test_overlays_are_reported_as_found_and_applied(self):
        self.take()
        (self.root / "projects" / "ep01" / "edit").mkdir(parents=True)
        (self.root / "projects" / "ep01" / "edit" / "overlays.json").write_text("{}")
        w = self.worker()
        w.once()
        self.assertEqual(self.rec(w)["render"]["overlays"], {"file": "present", "applied": 0})

    def test_a_half_built_folder_from_a_kill_is_removed(self):
        (self.root / "renders" / ".ep01.partial").mkdir()
        (self.root / "renders" / ".ep01.old").mkdir()
        self.worker().once()
        self.assertEqual(list((self.root / "renders").iterdir()), [])


class JorahsCut(WorkerCase):
    def test_a_request_from_jorah_is_checked_and_used(self):
        self.take()
        self.worker().once()
        self.request(sl.from_ids(["p0001", "p0002", "p0005"], PHRASES))
        w = self.worker()
        w.once()
        rec = self.rec(w)
        self.assertEqual((rec["state"], rec["cut"]["source"]), ("ready", "jorah"), rec["message"])
        sel = json.loads((self.root / "projects" / "ep01" / "edit" / "selection.json").read_text())
        self.assertEqual([s["phrase_ids"] for s in sel["segments"]], [["p0001", "p0002"], ["p0005"]])
        self.assertEqual(sel["author"], "jorah")
        self.assertTrue((self.root / "renders" / "ep01" / "master.mp4").read_bytes().endswith(
            (self.root / "projects" / "ep01" / "edit" / "selection.json").read_bytes()))

    def test_a_bad_request_stops_and_never_falls_back(self):
        self.take()
        self.request({"schema": sl.SCHEMA, "segments": [{"phrase_ids": ["p0001", "p0005"]}]})
        w = self.worker()
        w.once()
        rec = self.rec(w)
        self.assertEqual((rec["stage"], rec["state"]), ("cut", "stopped"))
        self.assertIn("not consecutive", rec["message"])
        self.assertFalse(rec["review_ready"])
        self.assertFalse((self.root / "renders" / "ep01").exists())
        self.assertFalse((self.root / "projects" / "ep01" / "edit" / "selection.json").exists())

    def test_a_linked_request_is_refused(self):
        self.take()
        (self.root / "requests" / "ep01").mkdir()
        (self.tmp / "elsewhere.json").write_text("{}")
        (self.root / "requests" / "ep01" / "selection.json").symlink_to(self.tmp / "elsewhere.json")
        w = self.worker()
        w.once()
        self.assertEqual(self.rec(w)["state"], "stopped")
        self.assertIn("link", self.rec(w)["message"])

    def test_with_the_default_cut_off_the_take_waits_for_jorah(self):
        self.cfg["auto_cut"] = False
        self.take()
        w = self.worker()
        w.once()
        self.assertEqual((self.rec(w)["stage"], self.rec(w)["state"]), ("cut", "stopped"))
        self.request(sl.from_ids(["p0001"], PHRASES))
        w = self.worker()
        w.once()
        self.assertEqual(self.rec(w)["state"], "ready")


class Stops(WorkerCase):
    def assert_stopped(self, w, stage, words):
        rec = self.rec(w)
        self.assertEqual((rec["stage"], rec["state"]), (stage, "stopped"), rec["message"])
        self.assertIn(words, rec["message"])
        self.assertFalse(rec["review_ready"])
        self.assertFalse((self.root / "renders" / "ep01").exists())
        self.assertFalse([p for p in (self.root / "renders").iterdir()])

    def test_roughcuts_own_checks_stop_the_take(self):
        self.tools.roughcut_ok = False
        self.take()
        w = self.worker()
        w.once()
        self.assert_stopped(w, "render", "loudness fail")
        self.assertFalse([c for c in self.tools.calls if c[0] == "leakgate"])

    def test_a_leak_gate_hit_stops_the_take(self):
        self.tools.leak = "fail"
        self.take()
        w = self.worker()
        w.once()
        self.assert_stopped(w, "leak_gate", "leak gate fail: 1 hit")
        self.assertEqual(self.rec(w)["leak_gate"]["rules"], ["denylist"])

    def test_unknown_is_a_stop_not_a_pass(self):
        self.tools.leak = "unknown"
        self.take()
        w = self.worker()
        w.once()
        self.assert_stopped(w, "leak_gate", "the denylist is empty")

    def test_a_gate_that_wrote_nothing_is_unknown(self):
        self.tools.leak = "none"
        self.take()
        w = self.worker()
        w.once()
        self.assert_stopped(w, "leak_gate", "tesseract not found")
        self.assertEqual(self.rec(w)["leak_gate"]["status"], "unknown")

    def test_a_pass_for_another_file_is_unknown(self):
        self.tools.leak = "other-file"
        self.take()
        w = self.worker()
        w.once()
        self.assert_stopped(w, "leak_gate", "different file")

    def test_a_stopped_take_runs_again_when_the_denylist_changes(self):
        self.tools.leak = "unknown"
        self.take()
        self.worker().once()
        n = len(self.tools.calls)
        self.worker().once()
        self.assertEqual(len(self.tools.calls), n)          # same inputs: not again
        (self.tmp / "deny.txt").write_text("filled\n")
        self.tools.leak = "pass"
        w = self.worker()
        w.once()
        self.assertEqual(self.rec(w)["state"], "ready")

    def test_a_published_render_is_replaced_only_by_a_cleared_one(self):
        self.take()
        self.worker().once()
        before = (self.root / "renders" / "ep01" / "master.mp4").read_bytes()
        self.tools.leak = "fail"
        self.request(sl.from_ids(["p0001"], PHRASES))
        w = self.worker()
        w.once()
        self.assertEqual(self.rec(w)["state"], "stopped")
        self.assertFalse(self.rec(w)["review_ready"])
        # The old render stays for reference, but the state no longer says ready.
        self.assertEqual((self.root / "renders" / "ep01" / "master.mp4").read_bytes(), before)


class Failures(WorkerCase):
    def test_a_crash_is_failed_with_its_reason_and_retried_later(self):
        self.tools.prepare_code = 1
        self.take()
        w = self.worker()
        w.once()
        rec = self.rec(w)
        self.assertEqual((rec["stage"], rec["state"], rec["attempts"]), ("transcribe", "failed", 1))
        self.assertIn("whisper ran out of memory", rec["message"])
        n = len(self.tools.calls)
        w.once()                                             # too soon
        self.assertEqual(len(self.tools.calls), n)
        self.now[0] += self.cfg["retry_after_s"] + 1
        self.tools.prepare_code = 0
        w.once()
        self.assertEqual(self.rec(w)["state"], "ready")

    def test_it_gives_up_after_max_attempts(self):
        self.tools.run_code = 1
        self.take()
        w = self.worker()
        for _ in range(5):
            w.once()
            self.now[0] += self.cfg["retry_after_s"] + 1
        rec = self.rec(w)
        self.assertEqual((rec["state"], rec["attempts"]), ("failed", 3))
        self.assertIn("gave up after 3 tries", rec["message"])
        self.assertIn("EdlError", rec["message"])

    def test_a_missing_renders_folder_is_a_failure_not_a_render(self):
        shutil.rmtree(self.root / "renders")
        self.take()
        w = self.worker()
        w.once()
        self.assertEqual((self.rec(w)["stage"], self.rec(w)["state"]), ("publish", "failed"))


class Selection(unittest.TestCase):
    def test_from_ids_groups_runs_and_recomputes_the_length(self):
        sel = sl.from_ids(["p0001", "p0002", "p0003", "p0005"], PHRASES)
        self.assertEqual([s["phrase_ids"] for s in sel["segments"]],
                         [["p0001", "p0002", "p0003"], ["p0005"]])
        self.assertAlmostEqual(sel["target_seconds"], 6.0 + 0.2 + 3.0 + 0.2, places=2)
        self.assertFalse(sel["hard_length"])

    def test_refusals_name_the_reason(self):
        for ids, words in ((["p0009"], "unknown phrase"), (["p0001", "p0001"], "twice"),
                           ([], "non-empty"), ("p0001", "non-empty")):
            with self.subTest(ids=ids):
                with self.assertRaisesRegex(sl.SelectionError, words):
                    sl.from_ids(ids, PHRASES)

    def test_normalise_drops_unknown_keys_and_checks_chapters(self):
        sel = sl.normalise({"schema": sl.SCHEMA, "target_seconds": 999, "evil": 1,
                            "segments": [{"phrase_ids": ["p0005"], "beat": "x\x00y", "extra": 2}],
                            "chapters": [{"at_phrase": "p0005", "title": "Plan"}]}, PHRASES, "jorah")
        self.assertNotIn("evil", sel)
        self.assertEqual(sel["segments"], [{"phrase_ids": ["p0005"], "beat": "xy", "reason": ""}])
        self.assertLess(sel["target_seconds"], 10)
        with self.assertRaisesRegex(sl.SelectionError, "chapter"):
            sl.normalise({"schema": sl.SCHEMA, "segments": [{"phrase_ids": ["p0005"]}],
                          "chapters": [{"at_phrase": "p0001"}]}, PHRASES, "jorah")

    def test_filler(self):
        self.assertTrue(sl.filler_only("Um, uh..."))
        self.assertFalse(sl.filler_only("um, so"))
        self.assertFalse(sl.filler_only(""))


class Probe(unittest.TestCase):
    def test_no_device_is_failed_and_a_missing_tool_is_unknown(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "state").mkdir()

        def run(argv, timeout):
            if argv[0] == "ffmpeg":
                return (0, "", "") if "h264_nvenc" in argv else (1, "", "No NVENC capable devices found")
            return 127, "", "can't start python: No such file or directory"
        cfg = dict(wk.DEFAULTS, ffmpeg="ffmpeg", roughcut_python="python")
        res = pr.probe(cfg, run, lambda: 0, tmp)
        self.assertEqual(res["h264_nvenc"]["status"], "ok")
        self.assertEqual(res["hevc_nvenc"]["status"], "failed")
        self.assertEqual(res["cuda"]["status"], "unknown")
        self.assertEqual(json.loads((tmp / "state" / "worker-probe.json").read_text())["schema"], pr.SCHEMA)

    def test_zero_cuda_devices_is_failed_not_ok(self):
        res = pr.cuda(lambda argv, t: (0, "0\n", ""), "python")
        self.assertEqual((res["status"], res["devices"]), ("failed", 0))


class Config(unittest.TestCase):
    def test_unknown_keys_are_refused(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "w.json").write_text(json.dumps({"roughcut_arg": ["x"]}))
        with self.assertRaisesRegex(ValueError, "unknown worker config"):
            wk.load_config(tmp / "w.json")
        (tmp / "w.json").write_text(json.dumps({"roughcut_args": ["--model", "/m"], "poll_s": 5}))
        self.assertEqual(wk.load_config(tmp / "w.json")["roughcut_args"], ["--model", "/m"])


if __name__ == "__main__":
    unittest.main()
