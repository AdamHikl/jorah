"""The director flow in the worker (contract section 4, WP-B): the iron rule against a fixture
recorded at d7f5078, the request install, the thumbnail set, render.json chapters, plan-check.json
and the contact sheet. The shared fixtures in tests/fixtures/director/ are WP-A's and only read."""
import hashlib
import json
import os
import shutil
import unittest
from pathlib import Path

from test_worker import FakeTools, WorkerCase, sha  # noqa: E402  (test_worker sets sys.path)
from jorah_media_worker import music as mu  # noqa: E402
from jorah_media_worker import selection as sl  # noqa: E402
from jorah_media_worker import worker as wk  # noqa: E402
from jorah_leakgate import gate  # noqa: E402

HERE = Path(__file__).resolve()
IRON = HERE.parent / "fixtures" / "iron-rule-d7f5078.json"
BRIEF = {"schema": mu.BRIEF_SCHEMA, "mood": "calm", "energy": 2}
SPEC = {"schema": wk.THUMB_SCHEMA, "text": "My first video", "at": 3.5, "highlight": "first",
        "focus": [0.3, 0.5]}


def shared_fixtures():
    """tests/fixtures/director/ of the repo this file is in, found by walking up to the justfile."""
    for d in HERE.parents:
        if (d / "justfile").is_file():
            return d / "tests" / "fixtures" / "director"
    return None


class ChapterTools(FakeTools):
    """FakeTools whose EDL also carries the selection's chapters, as compile_edl puts them there."""

    def roughcut(self, argv):
        code, out, err = super().roughcut(argv)
        if argv[1] == "run" and code == 0:
            edit = self.proj(argv) / "edit"
            sel = json.loads((edit / "selection.json").read_text())
            edl = json.loads((edit / "edl.json").read_text())
            edl["chapters"] = [{"title": c["title"], "at": 1.5 * i}
                               for i, c in enumerate(sel.get("chapters") or [])]
            (edit / "edl.json").write_text(json.dumps(edl))
        return code, out, err


IRON_SCENARIOS = ("default", "edit-chapters", "music")


def iron_record(case, scenario):
    """What a take without director request files does: the inputs and state keys, every argv,
    the renders listing and render.json, and the argv of a second pass (none)."""
    case.tools = ChapterTools(case.root)
    case.take()
    edit = case.root / "projects" / "ep01" / "edit"
    if scenario == "edit-chapters":
        edit.mkdir(parents=True)
        (edit / "selection.json").write_text(json.dumps(
            {"schema": sl.SCHEMA, "author": "build",
             "segments": [{"phrase_ids": ["p0001", "p0002"]}, {"phrase_ids": ["p0005"]}],
             "chapters": [{"at_phrase": "p0001", "title": "Hello"}, {"at_phrase": "p0005", "title": "Plan"}]}))
        (edit / "overlays.json").write_text(json.dumps({"schema": "jorah-video/overlays@1", "overlays": []}))
        (edit / "thumbnail.json").write_text(json.dumps(SPEC))
        case.tools.thumbnails = True
        case.tools.overlays_applied = 2
    if scenario == "music":
        req = case.root / "requests" / "ep01"
        req.mkdir()
        (req / "music.json").write_text(json.dumps(BRIEF))
    w = case.worker()
    w.once()
    first = list(case.tools.calls)
    case.tools.calls.clear()
    case.now[0] += 60
    w.once()
    rec = w.state["takes"]["ep01"]
    renders = case.root / "renders"
    folder = renders / "ep01"
    out = {"inputs_keys": sorted(rec["inputs"]), "state_keys": sorted(rec), "state": rec["state"],
           "message": rec["message"],
           "argv": first, "second_pass_argv": list(case.tools.calls),
           "renders": sorted(str(p.relative_to(renders)) for p in renders.rglob("*")),
           "render_json": (folder / "render.json").read_text(),
           # every other published file's bytes, and what the worker left in edit/
           "render_files": {p.name: p.read_bytes().decode("utf-8", "replace") for p in sorted(folder.iterdir())
                            if p.is_file() and p.name not in ("master.mp4", "render.json")},
           "edit": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "dir"
                    for p in sorted(edit.iterdir())} if edit.is_dir() else None}
    return json.loads(json.dumps(out).replace(str(case.tmp), "<tmp>"))


class IronRule(WorkerCase):
    """D14: a take without director request files gives what d7f5078 gave, byte for byte.
    JORAH_RECORD_IRON_RULE=1 rewrites the fixture; that is only right on d7f5078's worker.py."""

    def test_a_take_without_requests_is_what_d7f5078_did(self):
        if os.environ.get("JORAH_RECORD_IRON_RULE") == "1":
            got = {}
            for s in IRON_SCENARIOS:
                self.setUp()
                got[s] = iron_record(self, s)
            IRON.parent.mkdir(exist_ok=True)
            IRON.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")
        want = json.loads(IRON.read_text())
        self.assertEqual(sorted(want), sorted(IRON_SCENARIOS))
        for s in IRON_SCENARIOS:
            with self.subTest(scenario=s):
                self.setUp()
                self.assertEqual(iron_record(self, s), want[s])



FIX = shared_fixtures()
T0 = 1796292000.0                       # 2026-12-03T10:00:00Z, the fixtures' created_at
CHAPTER_AT = (0.0, 12.48, 24.96)
EDL_OVERLAYS = [{"id": "idle-power", "start": 4.2, "end": 8.2},
                {"id": "rules", "start": 12.48, "end": 15.48},
                {"id": "check", "start": 19.0, "end": 23.0}]


class DirectorTools(FakeTools):
    """FakeTools for the fixtures' take t-demo: the master is b"demo master", run i's
    thumbnail-i.jpg is b"demo thumbnail-i.jpg", the EDL has the fixtures' chapter times and three
    overlays, and plan-lines and ffmpeg (the contact sheet) are answered too."""

    def __init__(self, root):
        super().__init__(root)
        self.thumbnails = True
        self.duration = 37.44
        self.edl_overlays = list(EDL_OVERLAYS)
        self.edl_chapters = True
        self.plan_lines = {"status": "ok", "total": 8, "kept": 6, "kept_lines": [1, 2, 3, 4, 5, 6]}
        self.plan_lines_code = 0
        self.tamper = False          # plan-lines changes the published master (a sha mismatch)
        self.ffmpeg_fail_at = set()  # "-ss" values whose still fails
        self.ffmpeg_big_at = set()   # "-ss" values whose still is over 200 KB

    def __call__(self, argv, timeout, cwd=None):
        if Path(argv[0]).name == "ffmpeg":
            self.calls.append(argv)
            at, out = argv[argv.index("-ss") + 1], Path(argv[-1])
            if at in self.ffmpeg_fail_at:
                return 1, "", "ffmpeg: error"
            out.write_bytes(b"\xff\xd8" + (b"x" * (wk.CONTACT_MAX_BYTES + 1) if at in self.ffmpeg_big_at else b"jpg"))
            return 0, "", ""
        return super().__call__(argv, timeout, cwd)

    def roughcut(self, argv):
        cmd, proj = argv[1], self.proj(argv)
        edit = proj / "edit"
        if cmd == "prepare":
            edit.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(FIX / "phrases.json", edit / "phrases.json")
            return 0, json.dumps({"status": "needs_selection", "project": str(proj)}), ""
        if cmd == "plan-lines":
            if self.tamper:
                with open(self.root / "renders" / argv[argv.index("--slug") + 1] / "master.mp4", "ab") as f:
                    f.write(b"!")
            if self.plan_lines_code:
                return self.plan_lines_code, "", "plan-lines: edit/edl.json is missing"
            res = self.plan_lines if (edit / "script.txt").is_file() else {"status": "no_script"}
            return 0, json.dumps(res), ""
        code, out, err = super().roughcut(argv)
        if cmd == "run" and code == 0:
            (proj / "render" / "final.mp4").write_bytes(b"demo master")
            edl = json.loads((edit / "edl.json").read_text())
            sel = json.loads((edit / "selection.json").read_text())
            edl["overlays"] = self.edl_overlays
            edl["chapters"] = ([{"title": c["title"], "at": at} for c, at in zip(sel.get("chapters") or [], CHAPTER_AT)]
                               if self.edl_chapters else [])
            (edit / "edl.json").write_text(json.dumps(edl))
        return code, out, err

    def music_rank(self, edit):
        code, out, err = super().music_rank(edit)
        res = json.loads(out[out.index("{"):])
        if res.get("status") == "ok":
            res["rejected"] = {"recent": 1, "too_short": 1}
        return code, json.dumps(res), err

    def leakgate(self, argv):
        code, out, err = super().leakgate(argv)
        if argv[1] == "render" and Path(argv[2]).name == "final.mp4":
            p = Path(argv[argv.index("--out") + 1])
            if p.is_file():
                rec = json.loads(p.read_text())
                rec["render"]["duration_s"] = self.duration
                gate.write(rec, p)
        return code, out, err

    def graphics(self, argv):
        code, out, err = super().graphics(argv)
        if code == 0:
            work = Path(argv[argv.index("-o") + 1])
            for i in (1, 2, 3):
                (work / f"thumbnail-{i}.jpg").write_bytes(f"demo thumbnail-{i}.jpg".encode())
        return code, out, err


@unittest.skipIf(FIX is None, "shared fixtures are not deployed")
class DirectorCase(WorkerCase):
    SLUG = "t-demo"

    def setUp(self):
        super().setUp()
        self.now = [T0]
        self.tools = DirectorTools(self.root)

    def take(self, slug="t-demo", status="ready"):
        return super().take(slug, status)

    def requests(self, *names, slug="t-demo"):
        """Copies the fixtures' request files, written a minute before the clock (settled)."""
        d = self.root / "requests" / slug
        d.mkdir(exist_ok=True)
        for n in names:
            shutil.copyfile(FIX / "requests" / n, d / n)
            os.utime(d / n, (self.now[0] - 60, self.now[0] - 60))
        return d

    def all_requests(self):
        return self.requests("selection.json", "overlays.json", "script.txt", "thumbnail.json",
                             "music.json", "music-pick.json", "plan.json")

    def run_take(self):
        w = self.worker()
        w.once()
        return w, w.state["takes"]["t-demo"]

    def proj(self):
        return self.root / "projects" / "t-demo"

    def render_json(self):
        return json.loads((self.root / "renders" / "t-demo" / "render.json").read_text())

    def evidence(self, name):
        return json.loads((self.proj() / "evidence" / name).read_text())

    def calls(self, name, sub=None):
        return [c for c in self.tools.calls if Path(c[0]).name == name and (sub is None or c[1] == sub)]


class FixturesB2A(DirectorCase):
    """The worker's real output equals WP-A's hand-written B→A fixtures (contract 8)."""

    def test_the_full_director_take_gives_the_fixtures(self):
        self.take()
        self.all_requests()
        _, rec = self.run_take()
        self.assertEqual((rec["state"], rec["review_ready"]), ("ready", True), rec["message"])
        sel_sha = wk.sha256_file(self.proj() / "edit" / "selection.json")
        rj, fix_rj = self.render_json(), json.loads((FIX / "render.json").read_text())
        self.assertEqual(rj["cut"]["sha256"], sel_sha)
        self.assertEqual(rj, fix_rj)
        self.assertEqual(self.evidence("plan-check.json"), json.loads((FIX / "evidence" / "plan-check.json").read_text()))
        want = json.loads((FIX / "state.json").read_text())["takes"]["t-demo"]
        self.assertEqual(rec["cut"]["sha256"], sel_sha)
        for k in ("cut", "music", "render", "leak_gate", "roughcut_gates", "stage", "state", "message",
                  "review_ready", "attempts", "retry_at", "take", "updated_at"):
            self.assertEqual(rec[k], want[k], k)
        self.assertEqual([h["message"] for h in rec["history"]], [h["message"] for h in want["history"]])
        self.assertEqual(sorted(rec["inputs"]), sorted(want["inputs"]))
        # take and gate_watch depend on the test's temp files; the rest are shas of the request fixtures
        for k in ("request", "overlays", "script", "thumbnail_set", "thumbnail", "music", "music_pick", "music_lock", "overrides"):
            self.assertEqual(rec["inputs"][k], want["inputs"][k], k)
        self.assertEqual(rec["plan_check"]["file"], "evidence/plan-check.json")
        self.assertEqual(rec["plan_check"]["status"], "ok")
        # contact.json: the fixture is trimmed to 3 of the real stills (seam request), so each of
        # its stills must be in the real sheet with the same kind, time and ref.
        contact, fix = self.evidence("contact.json"), json.loads((FIX / "evidence" / "contact.json").read_text())
        self.assertEqual((contact["schema"], contact["master_sha256"], contact["missing"]),
                         (fix["schema"], fix["master_sha256"], fix["missing"]))
        real = {(s["kind"], s["t"], s["ref"]): s["file"] for s in contact["stills"]}
        for s in fix["stills"]:
            self.assertIn((s["kind"], s["t"], s["ref"]), real)
            self.assertEqual(real[(s["kind"], s["t"], s["ref"])][2:], s["file"][2:])
        self.assertEqual(rec["plan_check"]["stills"], len(contact["stills"]))
        names = sorted(p.name for p in (self.proj() / "evidence" / "contact").iterdir())
        self.assertEqual(names, sorted(s["file"] for s in contact["stills"]))

    def test_without_script_and_overlay_requests_the_counts_are_unknown(self):
        self.take()
        self.requests("selection.json", "thumbnail.json", "music.json", "music-pick.json", "plan.json")
        _, rec = self.run_take()
        self.assertEqual(rec["state"], "ready", rec["message"])
        self.assertEqual(self.evidence("plan-check.json"),
                         json.loads((FIX / "evidence" / "plan-check-unknown.json").read_text()))

    def test_the_selection_rules_fixture(self):
        phrases = sl.load_phrases(FIX / "phrases.json")
        cases = json.loads((FIX / "selection-rules.json").read_text())["cases"]
        for c in cases:
            with self.subTest(case=c["name"]):
                if c["worker"] == "ok":
                    sl.normalise(c["selection"], phrases, "jorah")
                else:
                    with self.assertRaises(sl.SelectionError) as cm:
                        sl.normalise(c["selection"], phrases, "jorah")
                    self.assertIn(c["worker"], str(cm.exception))


class Install(DirectorCase):
    def test_the_request_wins_over_edit_and_the_bytes_are_the_same(self):
        self.take()
        edit = self.proj() / "edit"
        edit.mkdir(parents=True)
        (edit / "overlays.json").write_text('{"schema": "jorah-video/overlays@1", "overlays": []}')
        req = self.requests("selection.json", "overlays.json", "script.txt")
        _, rec = self.run_take()
        self.assertEqual(rec["state"], "ready", rec["message"])
        for n in ("overlays.json", "script.txt"):
            self.assertEqual((edit / n).read_bytes(), (req / n).read_bytes())
        self.assertEqual(rec["inputs"]["overlays"], wk.sha256_file(req / "overlays.json"))
        self.assertEqual(rec["inputs"]["script"], wk.sha256_file(req / "script.txt"))
        self.assertNotIn("plan_check", rec)                       # no marker
        self.assertNotIn("chapters", self.render_json())

    def test_one_install_does_not_cause_a_second_run(self):
        self.take()
        self.all_requests()
        w, _ = self.run_take()
        self.tools.calls.clear()
        self.now[0] += 600
        w.once()
        self.worker().once()
        self.assertEqual(self.tools.calls, [])

    def test_a_fresh_pair_is_skipped_without_a_state_change(self):
        self.take()
        req = self.requests("selection.json", "script.txt", "overlays.json")
        os.utime(req / "overlays.json", (self.now[0] - 5, self.now[0] - 5))
        w = self.worker()
        w.once()
        self.assertEqual(self.tools.calls, [])
        self.assertNotIn("t-demo", w.state["takes"])
        self.now[0] += 30
        w.once()
        self.assertEqual(w.state["takes"]["t-demo"]["state"], "ready")

    def test_other_request_files_are_not_delayed(self):
        self.take()
        req = self.requests("selection.json", "plan.json")
        os.utime(req / "selection.json", (self.now[0], self.now[0]))
        _, rec = self.run_take()
        self.assertEqual(rec["state"], "ready")

    def stopped(self, words):
        _, rec = self.run_take()
        self.assertEqual((rec["stage"], rec["state"], rec["review_ready"]), ("cut", "stopped", False))
        self.assertIn(words, rec["message"])
        self.assertFalse((self.root / "renders" / "t-demo").exists())
        return rec

    def overlay_request(self, overlays, **extra):
        req = self.requests("selection.json", "script.txt")
        (req / "overlays.json").write_text(json.dumps({"schema": "jorah-video/overlays@1", "overlays": overlays,
                                                       **extra}))
        os.utime(req / "overlays.json", (self.now[0] - 60, self.now[0] - 60))

    def test_overlays_that_are_not_text_are_refused(self):
        base = json.loads((FIX / "requests" / "overlays.json").read_text())["overlays"][0]
        for bad in ({"type": "still", "src": "assets/a.png"}, {"type": "insert"},
                    {"params": {"rows": [{"src": "x"}]}}):
            with self.subTest(bad=bad):
                self.setUp()
                self.take()
                self.overlay_request([dict(base, **bad)])
                rec = self.stopped("overlay request is not text-only")
                self.assertEqual(rec["message"], "overlay request is not text-only")
                self.assertFalse((self.proj() / "edit" / "overlays.json").exists())

    def test_unusable_requests_stop_at_cut(self):
        self.take()
        req = self.requests("selection.json", "script.txt")
        (req / "overlays.json").symlink_to(FIX / "requests" / "overlays.json")
        self.stopped("the overlay request is a link")
        self.setUp()
        self.take()
        self.overlay_request([], script="other.txt")
        self.stopped("names a script other than script.txt")
        self.setUp()
        self.take()
        req = self.requests("selection.json")
        (req / "script.txt").write_bytes(b"\xff\xfe line")
        os.utime(req / "script.txt", (self.now[0] - 60, self.now[0] - 60))
        self.stopped("the script request is not UTF-8")
        self.setUp()
        self.take()
        req = self.requests("selection.json", "script.txt")
        (req / "overlays.json").write_text("{not json")
        os.utime(req / "overlays.json", (self.now[0] - 60, self.now[0] - 60))
        self.stopped("the overlay request is not JSON")

    def rewrite_during_prepare(self, name, data):
        """The request `name` gets new bytes while roughcut prepare runs, as a video_apply that
        lands while the worker is already on the take."""
        req, tools, real = self.root / "requests" / "t-demo", self.tools, self.tools.roughcut

        def roughcut(argv):
            if argv[1] == "prepare" and not tools.rewritten:
                tools.rewritten = True
                (req / name).write_bytes(data)
                os.utime(req / name, (self.now[0] - 60, self.now[0] - 60))
            return real(argv)
        tools.rewritten = False
        tools.roughcut = roughcut

    def test_a_request_changed_during_the_take_stops_it_and_it_runs_again(self):
        self.take()
        req = self.requests("selection.json", "overlays.json", "script.txt")
        new = (req / "script.txt").read_bytes() + b"one more line\n"
        self.rewrite_during_prepare("script.txt", new)
        w, rec = self.run_take()
        self.assertEqual((rec["stage"], rec["state"], rec["review_ready"]), ("cut", "stopped", False))
        self.assertEqual(rec["message"], "the request changed while the take ran; it runs again")
        self.assertFalse((self.root / "renders" / "t-demo").exists())
        self.now[0] += 60
        w.once()
        rec = w.state["takes"]["t-demo"]
        self.assertEqual(rec["state"], "ready", rec["message"])
        self.assertEqual((self.proj() / "edit" / "script.txt").read_bytes(), new)
        self.assertEqual(rec["inputs"]["script"], hashlib.sha256(new).hexdigest())
        self.tools.calls.clear()
        self.now[0] += 60
        w.once()
        self.assertEqual(self.tools.calls, [])

    def test_a_request_written_during_the_take_is_not_installed_with_older_inputs(self):
        self.take()
        self.requests("selection.json")
        self.rewrite_during_prepare("script.txt", (FIX / "requests" / "script.txt").read_bytes())
        w, rec = self.run_take()
        self.assertEqual((rec["state"], rec["message"]),
                         ("stopped", "the request changed while the take ran; it runs again"))
        self.assertFalse((self.proj() / "edit" / "script.txt").exists())
        self.now[0] += 60
        w.once()
        self.assertEqual(w.state["takes"]["t-demo"]["state"], "ready")

    def test_read_request_never_blocks_on_a_fifo_or_breaks_on_deep_json(self):
        fifo = self.tmp / "fifo"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(sl.SelectionError, "not a small regular file"):
            wk.read_request(fifo, "the plan marker")
        deep = self.tmp / "deep"
        deep.write_text("[" * 100000 + "]" * 100000)
        with self.assertRaisesRegex(sl.SelectionError, "not JSON"):
            wk.read_request(deep, "the plan marker")

    def test_a_deep_plan_marker_is_no_marker_and_never_escapes_the_worker(self):
        self.take()
        req = self.requests("selection.json")
        (req / "plan.json").write_text("[" * 100000 + "]" * 100000)
        _, rec = self.run_take()
        self.assertEqual(rec["state"], "ready", rec["message"])
        self.assertNotIn("plan_check", rec)

    def test_read_request_bytes_never_blocks_on_a_fifo(self):
        fifo = self.tmp / "fifo"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(sl.SelectionError, "not a small regular file"):
            wk.read_request_bytes(fifo, "the script request")
        self.assertIsNone(wk.read_request_bytes(self.tmp / "absent", "x"))
        big = self.tmp / "big"
        big.write_bytes(b"x" * (sl.MAX_REQUEST_BYTES + 1))
        with self.assertRaisesRegex(sl.SelectionError, "not a small regular file"):
            wk.read_request_bytes(big, "the script request")


class ThumbnailSet(DirectorCase):
    def test_three_specs_make_three_runs_and_one_set(self):
        self.take()
        req = self.requests("selection.json", "thumbnail.json")
        _, rec = self.run_take()
        runs = self.calls("graphics")
        self.assertEqual(len(runs), 3)
        specs = json.loads((req / "thumbnail.json").read_text())["specs"]
        master = str(self.root / "renders" / ".t-demo.partial" / "master.mp4")
        for i, (argv, spec) in enumerate(zip(runs, specs), 1):
            want = ["graphics", "thumbnails", "--frame", master, "--at", repr(float(spec["at"])), "--text", spec["text"]]
            for k in ("highlight", "kicker"):
                if spec.get(k):
                    want += [f"--{k}", spec[k]]
            if spec.get("focus") is not None:
                want += ["--focus", ",".join(repr(float(v)) for v in spec["focus"])]
            want += ["--ffmpeg", self.cfg["ffmpeg"], "--check-video", "-o",
                     str(self.proj() / "render" / f"thumbnails-{i}")]
            self.assertEqual(argv, want)
        folder = self.root / "renders" / "t-demo"
        th = rec["render"]["thumbnails"]
        self.assertEqual(th["status"], "present")
        for i in (1, 2, 3):
            self.assertEqual((folder / f"thumbnail-{i}.jpg").read_bytes(), f"demo thumbnail-{i}.jpg".encode())
            self.assertTrue((self.proj() / "evidence" / f"thumbnails-leak-gate-{i}.json").is_file())
        gates = json.loads((folder / "thumbnails-gates.json").read_text())
        self.assertEqual(list(gates), ["set"])
        self.assertEqual([g["status"] for g in gates["set"]], ["pass"] * 3)
        self.assertEqual(th, json.loads((FIX / "render-thumbnail-set.json").read_text())["thumbnails"])

    def test_a_check_clip_the_gate_stops_blocks_the_set(self):
        self.take()
        self.requests("selection.json", "thumbnail.json")
        self.tools.thumb_leak = "fail"
        _, rec = self.run_take()
        self.assertEqual(rec["state"], "ready")
        th = rec["render"]["thumbnails"]
        self.assertEqual((th["status"], th["leak_gate"]), ("blocked", "fail"))
        self.assertEqual(len(self.calls("graphics")), 1)
        self.assertFalse(any((self.root / "renders" / "t-demo").glob("thumbnail*")))

    def test_a_set_changed_during_the_take_is_not_published_with_older_inputs(self):
        self.take()
        req = self.requests("selection.json", "thumbnail.json")
        doc = json.loads((req / "thumbnail.json").read_text())
        doc["specs"][0]["text"] = "A new title"
        new = json.dumps(doc).encode()
        Install.rewrite_during_prepare(self, "thumbnail.json", new)
        w, rec = self.run_take()
        self.assertEqual((rec["stage"], rec["state"], rec["message"]),
                         ("publish", "stopped", "the request changed while the take ran; it runs again"))
        self.assertFalse((self.root / "renders" / "t-demo").exists())
        self.now[0] += 60
        w.once()
        rec = w.state["takes"]["t-demo"]
        self.assertEqual(rec["state"], "ready", rec["message"])
        self.assertEqual(rec["render"]["thumbnails"]["status"], "present")
        self.assertEqual(rec["inputs"]["thumbnail_set"], hashlib.sha256(new).hexdigest())

    def test_a_bad_set_is_missing_and_never_falls_back_to_edit(self):
        good = json.loads((FIX / "requests" / "thumbnail.json").read_text())
        bad_sets = [(dict(good, specs=good["specs"][:2]), "specs must be exactly 3"),
                    (dict(good, schema="jorah-video/thumbnail@1"), "not jorah-video/thumbnail-set@1"),
                    (dict(good, specs=[dict(good["specs"][0], text="one two three four five")] + good["specs"][1:]),
                     "at most 4 words"),
                    (dict(good, specs=[dict(good["specs"][0], kicker="-x")] + good["specs"][1:]), "can't start with -")]
        for doc, words in bad_sets:
            with self.subTest(words=words):
                self.setUp()
                self.take()
                req = self.requests("selection.json")
                (req / "thumbnail.json").write_text(json.dumps(doc))
                edit = self.proj() / "edit"
                edit.mkdir(parents=True)
                (edit / "thumbnail.json").write_text(json.dumps(SPEC))
                _, rec = self.run_take()
                th = rec["render"]["thumbnails"]
                self.assertEqual(th["status"], "missing")
                self.assertIn(words, th["reason"])
                self.assertEqual(self.calls("graphics"), [])


class Chapters(DirectorCase):
    def test_chapters_only_with_a_valid_marker(self):
        for marker, present in ((None, False), ({"schema": "jorah-video/plan@1", "slug": "demo-video"}, True),
                                ({"schema": "jorah-video/plan@0", "slug": "demo-video"}, False),
                                ({"schema": "jorah-video/plan@1", "slug": "Demo Video"}, False),
                                ({"schema": "jorah-video/plan@1", "slug": "demo-video", "extra": 1}, False)):
            with self.subTest(marker=marker):
                self.setUp()
                self.take()
                req = self.requests("selection.json")
                if marker is not None:
                    (req / "plan.json").write_text(json.dumps(marker))
                _, rec = self.run_take()
                self.assertEqual(rec["state"], "ready")
                rj = self.render_json()
                self.assertEqual("chapters" in rj, present)
                self.assertEqual("plan_check" in rec, present)
                if present:
                    self.assertEqual([c["t"] for c in rj["chapters"]], list(CHAPTER_AT))

    def test_no_chapters_in_the_edl_means_no_key(self):
        self.take()
        self.requests("selection.json", "plan.json")
        self.tools.edl_chapters = False
        _, rec = self.run_take()
        self.assertNotIn("chapters", self.render_json())
        pc = self.evidence("plan-check.json")
        self.assertEqual(pc["chapters"], {"asked": 3, "published": 0})
        self.assertIn("fewer chapters were published than asked", pc["problems"])
        self.assertEqual(pc["music"], {"cues": 0})


class PlanCheck(DirectorCase):
    def test_a_failed_plan_lines_is_unknown_and_a_problem_never_a_stop(self):
        self.take()
        self.all_requests()
        self.tools.plan_lines_code = 1
        _, rec = self.run_take()
        self.assertEqual((rec["state"], rec["review_ready"]), ("ready", True))
        pc = self.evidence("plan-check.json")
        self.assertEqual(pc["script"], {"total": "unknown", "kept": "unknown", "listed_cut": 1, "neither": "unknown"})
        self.assertEqual(pc["problems"], ["roughcut plan-lines failed"])
        self.assertEqual(rec["plan_check"]["status"], "ok")
        argv = self.calls("roughcut", "plan-lines")[0]
        self.assertEqual(argv[:6], ["roughcut", "plan-lines", "--root", str(self.root), "--slug", "t-demo"])
        self.assertEqual(argv[-1], str(self.root / "spool" / "t-demo"))

    def test_a_script_other_than_the_one_cut_lines_were_checked_against_is_unknown(self):
        self.take()
        req = self.all_requests()
        plan = json.loads((req / "plan.json").read_text())
        (req / "plan.json").write_text(json.dumps(dict(plan, script_sha256="0" * 64)))
        self.run_take()
        pc = self.evidence("plan-check.json")
        self.assertEqual(pc["script"], {"total": 8, "kept": 6, "listed_cut": "unknown", "neither": "unknown"})

    def test_listed_cut_counts_each_line_once(self):
        self.take()
        req = self.all_requests()
        plan = json.loads((req / "plan.json").read_text())
        (req / "plan.json").write_text(json.dumps(dict(plan, cut_lines=[7, 7, 7])))
        self.run_take()
        pc = self.evidence("plan-check.json")
        self.assertEqual(pc["script"], {"total": 8, "kept": 6, "listed_cut": 1, "neither": 1})

    def test_a_dropped_overlay_and_a_missing_thumbnail_are_problems(self):
        self.take()
        self.all_requests()
        self.tools.edl_overlays = EDL_OVERLAYS[:2]
        self.tools.thumbnails = False
        self.run_take()
        pc = self.evidence("plan-check.json")
        self.assertEqual(pc["overlays"], {"asked": 3, "placed": 2, "dropped": 1})
        self.assertEqual(pc["thumbnails"], {"asked": 3, "made": 0})
        self.assertEqual(pc["problems"], ["an overlay asked for was not placed", "fewer thumbnails were made than asked"])
        self.assertTrue(set(pc["problems"]) <= set(wk.PLAN_PROBLEMS))

    def test_a_rerun_without_the_marker_drops_the_key(self):
        self.take()
        req = self.all_requests()
        w, rec = self.run_take()
        self.assertIn("plan_check", rec)
        (req / "plan.json").unlink()
        (self.root / "spool" / "t-demo" / "take.json").write_text(json.dumps(
            {"schema": "jorah-media/take@1", "status": "ready", "note": 1}))
        w.once()
        self.assertNotIn("plan_check", w.state["takes"]["t-demo"])


class ContactSheet(DirectorCase):
    def test_names_and_times(self):
        self.take()
        self.all_requests()
        self.run_take()
        contact = self.evidence("contact.json")
        got = [(s["file"], s["kind"], s["t"], s["ref"]) for s in contact["stills"]]
        hooks = [(float(t), "hook", i + 1) for i, t in enumerate(range(0, 30, 3))]
        want = sorted(hooks + [(13.98, "overlay", 1), (24.96, "chapter", 3)])
        self.assertEqual([g[1:] for g in got], [(k, t, r) for t, k, r in want])
        for n, (name, kind, t, _) in enumerate(got, 1):
            self.assertEqual(name, f"{n:02d}-{kind}-{round(t * 1000):07d}.jpg")
        argv = self.calls("ffmpeg")[0]
        self.assertEqual(argv[:9], [self.cfg["ffmpeg"], "-nostdin", "-hide_banner", "-v", "error", "-y", "-ss", "0.000",
                                    "-i"])
        self.assertEqual(argv[argv.index("-vf") + 1], "scale=640:-2:in_color_matrix=bt709:in_range=tv:out_range=pc")
        self.assertEqual(argv[argv.index("-q:v") + 1], "5")
        self.assertEqual(argv[argv.index("-i") + 1], str(self.root / "renders" / "t-demo" / "master.mp4"))

    def test_the_cap_is_40(self):
        self.take()
        self.all_requests()
        self.tools.duration = 120.0
        self.tools.edl_overlays = [{"id": f"o{i}", "start": 30.0 + i, "end": 31.0 + i} for i in range(60)]
        self.run_take()
        stills = self.evidence("contact.json")["stills"]
        self.assertEqual(len(stills), wk.CONTACT_MAX)
        self.assertEqual(stills[-1]["file"][:3], "40-")

    def test_a_failed_or_big_still_is_deleted_and_listed_missing(self):
        self.take()
        self.all_requests()
        self.tools.ffmpeg_fail_at = {"3.000"}
        self.tools.ffmpeg_big_at = {"6.000"}
        _, rec = self.run_take()
        contact = self.evidence("contact.json")
        self.assertEqual(contact["missing"], ["02-hook-0003000.jpg", "03-hook-0006000.jpg"])
        files = sorted(p.name for p in (self.proj() / "evidence" / "contact").iterdir())
        self.assertNotIn("03-hook-0006000.jpg", files)
        self.assertEqual(len(contact["stills"]), len(files))
        self.assertEqual(rec["plan_check"]["stills"], len(files))

    def test_a_master_that_is_not_the_leak_gated_one_gives_no_stills(self):
        self.take()
        self.all_requests()
        cdir = self.proj() / "evidence" / "contact"
        cdir.mkdir(parents=True)
        (cdir / "01-hook-0000000.jpg").write_bytes(b"old")
        (self.proj() / "evidence" / "contact.json").write_text("{}")
        self.tools.tamper = True
        _, rec = self.run_take()
        self.assertEqual((rec["state"], rec["review_ready"]), ("ready", True))
        self.assertEqual(rec["plan_check"], {"status": "failed", "file": "evidence/plan-check.json", "stills": 0})
        self.assertFalse(cdir.exists())
        self.assertFalse((self.proj() / "evidence" / "contact.json").exists())
        self.assertEqual(self.calls("ffmpeg"), [])


if __name__ == "__main__":
    unittest.main()
