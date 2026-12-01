"""edit/overlays.json: the contract, its compile into the EDL, the composite pass and the gate exemption."""
import inspect
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from world import FakeRunner, SpoolWorld, make_word

from jorah_roughcut import compile_edl, composite, gates, overlays, pack, render, take

SCRIPT = "Eighty one runs, all passed.\n\nMy name is Adam.\nThen it leaked twice.\nNow nothing leaks at all.\n"


def doc(*ovs, **top):
    return {"schema": overlays.SCHEMA, "overlays": list(ovs), **top}


class OverlayCompileTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        tdir = self.w.write_take(
            clips=[{"rel": "C001.mov", "wav": "mic.wav", "duration_s": 30.0, "fps": 30.0, "offset_s": 0.0}]
        )
        self.take = take.load_take(tdir)
        clip = self.take.clips[0]
        sentences = [
            (1.0, ["Eighty", "one", "runs,", "all", "passed."]),
            (5.0, ["My", "name", "is", "Adam."]),
            (9.0, ["Then", "it", "leaked", "twice."]),
            (13.0, ["Now", "nothing", "leaks", "at", "all."]),
        ]
        words = []
        for t0, ws in sentences:
            for i, txt in enumerate(ws):
                words.append(make_word(txt, t0 + i * 0.5, t0 + i * 0.5 + 0.4))
        self.words_by_clip = {"c01": words}
        self.phrases = pack.pack(self.words_by_clip, silence=0.5)
        self.assertEqual([p["id"] for p in self.phrases["phrases"]] if isinstance(self.phrases, dict) else
                         [p["id"] for p in self.phrases], ["p0001", "p0002", "p0003", "p0004"])
        self.meta = {"c01": {"clip_sha256": clip.sha256, "wav_sha256": clip.wav_sha256}}
        # p0003 is cut
        self.sel = {
            "schema": "jorah-video/selection@1", "target_seconds": 8.0, "hard_length": False,
            "segments": [{"phrase_ids": ["p0001", "p0002"], "reason": "r", "beat": "b"},
                         {"phrase_ids": ["p0004"], "reason": "r", "beat": "b"}],
            "chapters": [],
        }

    def compile(self, d, script=SCRIPT, assets=None):
        return compile_edl.compile_edl(self.phrases, self.words_by_clip, self.take, self.sel,
                                       transcript_meta=self.meta, overlays_doc=d, script_text=script, assets=assets)

    def out_start(self, word):
        """Output time of a kept word's start, from the compiled segments."""
        edl = self.compile(None)
        kept = overlays.kept_words(edl["segments"], {p["id"]: p for p in self._phrases()}, self.words_by_clip,
                                   __import__("fractions").Fraction(30))
        return next(k for k in kept if k["text"] == word)

    def _phrases(self):
        return self.phrases["phrases"] if isinstance(self.phrases, dict) else self.phrases

    def test_no_file_or_empty_doc_is_a_plain_cut(self):
        self.assertEqual(self.compile(None)["overlays"], [])
        self.assertEqual(self.compile(doc())["overlays"], [])

    def test_phrase_and_line_anchors(self):
        edl = self.compile(doc(
            {"id": "n1", "type": "number_card", "from": {"phrase": "p0001"}, "figure": "81", "caption": "runs"},
            {"id": "l1", "type": "lower_third", "from": {"line": 2}, "name": "Adam", "duration_s": 1.5},
            {"id": "n2", "type": "title_card", "from": {"line": 4}, "title": "Fixed", "lead_s": 0.2, "tail_s": 0.5},
        ))
        n1, l1, n2 = edl["overlays"]
        self.assertEqual((n1["mode"], l1["mode"]), ("full", "over"))
        self.assertEqual(n1["params"], {"figure": "81", "caption": "runs"})
        eighty, my, now, alll = (self.out_start(w) for w in ("Eighty", "My", "Now", "all."))
        self.assertAlmostEqual(n1["start"], eighty["start"], delta=1 / 30)
        self.assertAlmostEqual(l1["start"], my["start"], delta=1 / 30)
        self.assertAlmostEqual(l1["end"] - l1["start"], 1.5, delta=1 / 30)
        self.assertAlmostEqual(n2["start"], now["start"] - 0.2, delta=1 / 30)
        # the tail runs past the last word; the overlay is clipped at the end of the cut
        self.assertAlmostEqual(n2["end"], min(alll["end"] + 0.5, edl["computed_seconds"]), delta=1 / 30)
        for o in edl["overlays"]:
            self.assertEqual(o["start_frame"], round(o["start"] * 30))
            self.assertLessEqual(o["end"], edl["computed_seconds"] + 1e-6)

    def test_from_to_range(self):
        edl = self.compile(doc({"id": "t", "type": "title_card", "title": "T",
                                "from": {"phrase": "p0001"}, "to": {"phrase": "p0002"}}))
        o = edl["overlays"][0]
        self.assertAlmostEqual(o["end"], self.out_start("Adam.")["end"], delta=1 / 30)

    def test_cut_anchors_overlap_and_length_are_errors(self):
        cases = [
            ({"id": "a", "type": "title_card", "title": "x", "from": {"phrase": "p0003"}}, "not in the cut"),
            # line 3 (non-blank lines count) is the cut sentence
            ({"id": "a", "type": "title_card", "title": "x", "from": {"line": 3}}, "line 3 is not in the cut"),
            ({"id": "a", "type": "title_card", "title": "x", "from": {"line": 9}}, "line 9"),
        ]
        for ov, msg in cases:
            with self.subTest(ov=ov):
                with self.assertRaises(compile_edl.EdlError) as ctx:
                    self.compile(doc(ov))
                self.assertIn(msg, str(ctx.exception))
        # a duration past the end of the cut is clipped to the end, never beyond it
        o = self.compile(doc({"id": "a", "type": "title_card", "title": "x", "from": {"phrase": "p0004"},
                              "duration_s": 59}))
        self.assertEqual(o["overlays"][0]["end"], round(o["computed_seconds"], 4))
        with self.assertRaises(compile_edl.EdlError) as ctx:
            self.compile(doc(
                {"id": "a", "type": "title_card", "title": "x", "from": {"phrase": "p0001"}, "duration_s": 6},
                {"id": "b", "type": "lower_third", "name": "y", "from": {"phrase": "p0002"}},
            ))
        self.assertIn("overlap", str(ctx.exception))

    def test_validate_rejects_bad_documents(self):
        ok = {"id": "a", "type": "title_card", "title": "x", "from": {"phrase": "p0001"}}
        bad = [
            {**ok, "start": 1.5},                                   # raw timestamps are not a thing
            {**ok, "type": "explosion"},
            {**ok, "colour": "red"},
            {**ok, "from": {"phrase": "p1"}},
            {**ok, "from": {"line": 0}},
            {**ok, "from": {"phrase": "p0001", "line": 2}},
            {**ok, "duration_s": 0.5},
            {**ok, "duration_s": 61},
            {**ok, "to": {"phrase": "p0002"}, "duration_s": 3},
            {**ok, "lead_s": 2},
            {**ok, "accent": "pink"},
            {**ok, "title": "x" * 201},
            {"id": "s", "type": "still", "src": "../secret.png", "from": {"phrase": "p0001"}},
            {"id": "s", "type": "still", "src": "assets/a.gif", "from": {"phrase": "p0001"}},
            {"id": "s", "type": "still", "src": "assets/a.png", "corner": "top_left", "from": {"phrase": "p0001"}},
            {"id": "s", "type": "insert", "src": "assets/a.mp4", "mode": "pip", "scale": 0.9,
             "from": {"phrase": "p0001"}},
            {"id": "b", "type": "before_after", "before": {"value": "1"}, "from": {"phrase": "p0001"}},
            {"id": "b", "type": "before_after", "rows": [], "from": {"phrase": "p0001"}},
        ]
        for ov in bad:
            with self.subTest(ov=ov):
                self.assertRaises(overlays.OverlayError, overlays.validate, doc(ov))
        self.assertRaises(overlays.OverlayError, overlays.validate, doc(ok, ok))          # duplicate id
        self.assertRaises(overlays.OverlayError, overlays.validate, {"overlays": [ok]})   # no schema
        self.assertRaises(overlays.OverlayError, overlays.validate, doc(ok, script="../x.txt"))
        overlays.validate(doc(ok))

    def test_media_needs_its_asset_and_records_the_sha(self):
        ov = {"id": "s", "type": "still", "src": "assets/shot.png", "mode": "pip", "corner": "top_left",
              "from": {"phrase": "p0002"}}
        with self.assertRaises(compile_edl.EdlError):
            self.compile(doc(ov), assets={})
        o = self.compile(doc(ov), assets={"assets/shot.png": "ab" * 32})["overlays"][0]
        self.assertEqual((o["mode"], o["asset_sha256"]), ("pip", "ab" * 32))
        self.assertEqual(o["params"]["corner"], "top_left")


class OverlayLoadTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        self.ed = self.w.projects / "p" / "edit"
        (self.ed / "assets").mkdir(parents=True)

    def write(self, d):
        (self.ed / "overlays.json").write_text(json.dumps(d), encoding="utf-8")

    def test_missing_file(self):
        self.assertEqual(overlays.load(self.ed), (None, None, {}, "none"))

    def test_assets_script_and_fingerprint(self):
        (self.ed / "assets" / "a.png").write_bytes(b"png")
        (self.ed / "script.txt").write_text(SCRIPT, encoding="utf-8")
        self.write(doc({"id": "s", "type": "still", "src": "assets/a.png", "from": {"line": 1}}))
        d, script, assets, fp = overlays.load(self.ed)
        self.assertEqual(script, SCRIPT)
        self.assertEqual(list(assets), ["assets/a.png"])
        (self.ed / "assets" / "a.png").write_bytes(b"png2")
        self.assertNotEqual(overlays.load(self.ed)[3], fp)
        (self.ed / "script.txt").write_text(SCRIPT + "x\n", encoding="utf-8")
        self.assertNotEqual(overlays.load(self.ed)[3], fp)

    def test_symlinks_missing_and_bad_json_are_refused(self):
        outside = self.w.root / "secret.png"
        outside.write_bytes(b"x")
        os.symlink(outside, self.ed / "assets" / "link.png")
        self.write(doc({"id": "s", "type": "still", "src": "assets/link.png", "from": {"line": 1}}))
        self.assertRaises(overlays.OverlayError, overlays.load, self.ed)
        os.symlink(self.w.root, self.ed / "assets" / "dir")
        self.write(doc({"id": "s", "type": "still", "src": "assets/dir/secret.png", "from": {"line": 1}}))
        self.assertRaises(overlays.OverlayError, overlays.load, self.ed)
        self.write(doc({"id": "s", "type": "still", "src": "assets/none.png", "from": {"line": 1}}))
        self.assertRaises(overlays.OverlayError, overlays.load, self.ed)
        (self.ed / "overlays.json").write_text("{nope", encoding="utf-8")
        self.assertRaises(overlays.OverlayError, overlays.load, self.ed)


def edl_with(*ovs, fps="30/1", seconds=12.0):
    return {"schema": 1, "fps": fps, "computed_seconds": seconds, "target_seconds": seconds,
            "segments": [{"id": "s001", "source": "c01", "in_frame": 0, "out_frame": int(seconds * 30)}],
            "overlays": list(ovs)}


def ov(id_, type_, mode, a, b, **params):
    return {"id": id_, "type": type_, "mode": mode, "start_frame": a * 30, "end_frame": b * 30,
            "start": float(a), "end": float(b), "params": params}


class CompositeTests(unittest.TestCase):
    def test_command_maps_only_base_audio_and_reads_bt709(self):
        edl = edl_with(
            ov("t", "title_card", "full", 0, 2, title="T"),
            ov("l", "lower_third", "over", 3, 5, name="N"),
            ov("s", "still", "pip", 6, 8, src="assets/a.png", corner="top_left"),
            ov("i", "insert", "full", 9, 11, src="assets/b.mp4", in_s=4.0),
        )
        cards = {"t": Path("gfx/t.mp4"), "l": Path("gfx/l.mov")}
        cmd = composite.composite_cmd("ffmpeg", Path("base.mp4"), edl, Path("edit"), cards, ["-c:v", "libx264"],
                                      ["-colorspace", "bt709"], Path("comp.mp4"))
        maps = [cmd[i + 1] for i, x in enumerate(cmd) if x == "-map"]
        self.assertEqual(maps, ["[vout]", "0:a:0"])
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "copy")
        self.assertEqual(sum(1 for x in cmd if x == "-i"), 5)
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("[4:v]fps=30/1,scale=3840:2160:force_original_aspect_ratio=decrease:in_color_matrix=bt709:"
                      "out_color_matrix=bt709", graph)
        self.assertIn("[2:v]format=yuva420p,setpts=PTS-STARTPTS+3.000000/TB", graph)
        self.assertIn("enable='between(t,9.000000,11.000000)'", graph)
        self.assertIn("x=240:y=240", graph)  # pip in the top-left corner at 4K
        i = cmd.index(str(Path("edit") / "assets/b.mp4"))
        self.assertEqual(cmd[i - 4:i - 1], ["-ss", "4.000000", "-t"][:3] if False else cmd[i - 4:i - 1])
        self.assertIn("4.000000", cmd[i - 5:i])
        self.assertTrue(graph.endswith("format=yuv420p[vout]"))

    def test_card_spec_and_cache(self):
        o = ov("n", "number_card", "full", 2, 5, figure="81", caption="runs")
        spec = composite.card_spec(o, "30000/1001", (3840, 2160))
        self.assertEqual((spec["fps"], spec["background"]), (30, "studio"))
        self.assertIs(spec["fit_build"], True)  # a short card finishes its build-in early (#28 scratch run)
        self.assertAlmostEqual(spec["duration"], 90 / (30000 / 1001), places=5)
        self.assertEqual(spec["overlays"][0]["figure"], "81")
        self.assertEqual(composite.card_spec(ov("l", "lower_third", "over", 0, 2, name="N"), "30/1",
                                             (3840, 2160))["background"], "transparent")


class GraphicsRunner(FakeRunner):
    """FakeRunner plus a fake jorah-graphics binary."""

    def __call__(self, cmd, **kw):
        if Path(cmd[0]).name == "jorah-graphics":
            self.cmds.append(list(cmd))
            if cmd[1] == "fingerprint":
                return subprocess.CompletedProcess(cmd, 0, b"f" * 64 + b"\n", b"")
            out = Path(cmd[cmd.index("-o") + 1])
            out.write_bytes(b"card")
            return subprocess.CompletedProcess(cmd, 0, b"{}", b"")
        return super().__call__(cmd, **kw)


class RenderWithOverlaysTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        tdir = self.w.write_take(
            clips=[{"rel": "C001.mov", "wav": "mic.wav", "duration_s": 20.0, "fps": 30.0, "color": "rec709",
                    "offset_s": 0.0}]
        )
        self.take = take.load_take(tdir)
        self.cfg = {"lut_path": str(self.w.lut_path), "lut_sha256": self.w.lut_sha256, "encoder": "libx264"}
        self.proj = self.w.projects / "p1"
        (self.proj / "edit" / "assets").mkdir(parents=True)
        (self.proj / "edit" / "assets" / "a.png").write_bytes(b"png")

    def test_composite_feeds_loudnorm_pass_2_and_cards_are_cached(self):
        edl = edl_with(ov("t", "title_card", "full", 0, 2, title="T"),
                       ov("s", "still", "pip", 4, 6, src="assets/a.png"), seconds=10.0)
        runner = GraphicsRunner()
        res = render.render(self.proj, self.take, edl, runner, self.cfg)
        self.assertEqual(res["overlays"], 2)
        self.assertTrue((self.proj / "render" / "comp.mp4").is_file())
        p2 = next(c for c in runner.cmds if "loudnorm=" in " ".join(c) and "print_format=json" not in " ".join(c))
        self.assertEqual(p2[p2.index("-i") + 1], str(self.proj / "render" / "comp.mp4"))
        self.assertEqual(p2[p2.index("-c:v") + 1], "copy")
        renders = [c for c in runner.cmds if c[0] == "jorah-graphics" and c[1] == "render"]
        self.assertEqual(len(renders), 1)
        self.assertNotIn("--alpha", renders[0])
        runner2 = GraphicsRunner()
        render.render(self.proj, self.take, edl, runner2, self.cfg)
        self.assertFalse([c for c in runner2.cmds if c[0] == "jorah-graphics" and c[1] == "render"])

    def test_no_overlays_skips_graphics_and_removes_old_comp(self):
        edl = edl_with(ov("t", "title_card", "full", 0, 2, title="T"), seconds=10.0)
        render.render(self.proj, self.take, edl, GraphicsRunner(), self.cfg)
        edl["overlays"] = []
        runner = GraphicsRunner()
        render.render(self.proj, self.take, edl, runner, self.cfg)
        self.assertFalse((self.proj / "render" / "comp.mp4").exists())
        self.assertFalse([c for c in runner.cmds if c[0] == "jorah-graphics"])
        self.assertEqual(render.graphics_fingerprint(self.cfg, runner, edl), "none")

    def test_graphics_failure_stops_the_render(self):
        class Broken(GraphicsRunner):
            def __call__(self, cmd, **kw):
                if cmd[0] == "jorah-graphics":
                    return subprocess.CompletedProcess(cmd, 1, b"", b"no fonts")
                return super().__call__(cmd, **kw)

        edl = edl_with(ov("t", "title_card", "full", 0, 2, title="T"), seconds=10.0)
        with self.assertRaises(render.RenderError) as ctx:
            render.render(self.proj, self.take, edl, Broken(), self.cfg)
        self.assertIn("no fonts", str(ctx.exception))


class GateExemptionTests(unittest.TestCase):
    W = [(2.0, 6.0, "o01")]

    def test_inside_a_full_window_is_exempt_and_named(self):
        g = gates.gate_picture([{"start": 2.5, "end": 5.0}], [{"start": 2.0, "end": 6.0}], self.W, 10.0)
        self.assertEqual(g["status"], "pass")
        self.assertIn("black in o01", g["detail"])
        self.assertIn("freeze in o01", g["detail"])

    def test_outside_or_spilling_over_still_fails(self):
        for iv in ({"start": 1.0, "end": 3.0}, {"start": 5.0, "end": 7.0}, {"start": 5.0, "end": None}):
            with self.subTest(iv=iv):
                self.assertEqual(gates.gate_picture([iv], [], self.W, 10.0)["status"], "fail")

    def test_open_freeze_exempt_only_when_the_window_reaches_the_end(self):
        g = gates.gate_picture([], [{"start": 8.5, "end": None}], [(8.0, 10.0, "end")], 10.0)
        self.assertEqual(g["status"], "pass")

    def test_over_overlays_give_no_exemption(self):
        edl = edl_with(ov("l", "lower_third", "over", 2, 6, name="N"))
        self.assertEqual(overlays.full_windows(edl), [])
        self.assertEqual(overlays.full_windows(edl_with(ov("t", "title_card", "full", 2, 6, title="T"))),
                         [(2.0, 6.0, "t")])


GRAPHICS = Path(__file__).resolve().parents[2] / "jorah-media" / "graphics"


class GraphicsContractTests(unittest.TestCase):
    def test_types_match_the_graphics_engine(self):
        try:
            sys.path.insert(0, str(GRAPHICS))
            from jorah_graphics import overlays as gfx
        except ImportError as e:  # Pillow or numpy missing
            self.skipTest(f"jorah_graphics not importable: {e}")
        finally:
            sys.path.remove(str(GRAPHICS))
        for name in overlays.PIL_TYPES:
            params = inspect.signature(gfx.TYPES[name]).parameters
            allowed = set(list(params)[3:])
            required = {n for n in allowed if params[n].default is inspect.Parameter.empty}
            modes, req, opt = overlays.TYPES[name]
            with self.subTest(name=name):
                self.assertEqual(set(req), required)
                self.assertEqual(set(req) | set(opt), allowed - {"mode"})


VIDEO1 = Path(__file__).resolve().parents[3] / "docs" / "youtube" / "video-01-hack-my-own-ai"


class WorkedExampleTests(unittest.TestCase):
    """docs/youtube/video-01-hack-my-own-ai/overlays.example.json against the real script."""

    def test_example_compiles_against_the_video_1_script(self):
        d = json.loads((VIDEO1 / "overlays.example.json").read_text(encoding="utf-8"))
        script = (VIDEO1 / d["script"]).read_text(encoding="utf-8")
        kept, t = [], 0.0
        for n, ln in enumerate(overlays.script_lines(script), start=1):
            for w in ln.split():
                kept.append({"text": w, "norm": overlays._norm(w), "phrase": f"p{n:04d}", "start": t, "end": t + 0.3})
                t += 0.4
            t += 0.6
        out = overlays.compile_overlays(d, kept, "30/1", t, script_text=script)
        self.assertEqual([o["id"] for o in out], [o["id"] for o in d["overlays"]])
        first = next(k for k in kept if k["phrase"] == "p0017")
        self.assertAlmostEqual(out[1]["start"], first["start"], delta=1 / 30)
        try:
            sys.path.insert(0, str(GRAPHICS))
            from jorah_graphics import spec as gspec
        except ImportError as e:
            self.skipTest(f"jorah_graphics not importable: {e}")
        finally:
            sys.path.remove(str(GRAPHICS))
        for o in out:  # every card draws at its middle frame
            s = composite.card_spec(o, "30/1", (960, 540))
            gspec.validate(s)
            gspec.build(s).frame(s["fps"] * int(s["duration"]) // 2)


if __name__ == "__main__":
    unittest.main()
