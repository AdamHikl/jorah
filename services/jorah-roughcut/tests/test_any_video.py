"""Any video (ADR 0013, 2026-11-29): camera sound, VFR and mixed rates, portrait clips and Shorts."""
import json
import unittest

from world import FakeRunner, FakeTranscriber, SpoolWorld, make_word

from jorah_roughcut import compile_edl, drive, export_otio, gates, render, take


def camera_clip(rel="IMG_0001.mov", **kw):
    c = {"rel": rel, "sound": "camera", "duration_s": 20.0, "fps": 30.0, "color": "rec709",
         "width": 1920, "height": 1080}
    c.update(kw)
    return c


class TakeContractTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)

    def test_camera_sound_uses_the_clip_itself(self):
        t = take.load_take(self.w.write_take(clips=[camera_clip()]))
        c = t.clips[0]
        self.assertEqual(c.sound, "camera")
        self.assertEqual(c.wav_path, c.media_path)
        self.assertEqual(c.wav_sha256, c.sha256)
        self.assertEqual(c.offset_s, 0.0)
        self.assertEqual(c.wav_duration_s, 20.0)
        self.assertEqual(c.sidecar_lines, [])

    def test_mac_pair_gains_sound_mac_and_old_pairs_still_load(self):
        t = take.load_take(self.w.write_take(clips=[{"rel": "A.mov", "wav": "m.wav", "offset_s": 1.0}]))
        self.assertEqual(t.clips[0].sound, "mac")
        self.assertEqual(t.clips[0].wav_rel, "m.wav")

    def test_camera_clip_without_audio_track_is_refused(self):
        tdir = self.w.write_take(clips=[camera_clip(no_audio=True)])
        with self.assertRaises(take.TakeError) as ctx:
            take.load_take(tdir)
        self.assertIn("no audio track", str(ctx.exception))

    def test_mismatched_sound_key_is_refused(self):
        tdir = self.w.write_take(clips=[camera_clip()])
        man = json.loads((tdir / "take.json").read_text())
        man["pairs"][0]["sound"] = "mac"
        (tdir / "take.json").write_text(json.dumps(man))
        with self.assertRaises(take.TakeError):
            take.load_take(tdir)

    def test_timeline_rate_agrees_or_falls_back_to_30(self):
        same = take.load_take(self.w.write_take("t1", clips=[camera_clip("a.mov", fps=25.0), camera_clip("b.mov", fps=25.0)]))
        self.assertEqual(same.timeline_fps, "25/1")
        mixed = take.load_take(self.w.write_take("t2", clips=[camera_clip("a.mov", fps=25.0), camera_clip("b.mov", fps=59.94)]))
        self.assertEqual(mixed.timeline_fps, "30/1")

    def test_orientation_and_layout(self):
        # Probe sizes unrotated (1920x1080) but marked portrait: upright size is 1080x1920.
        t = take.load_take(self.w.write_take("s", clips=[camera_clip(orientation="portrait")]))
        self.assertEqual((t.clips[0].width, t.clips[0].height), (1080, 1920))
        self.assertEqual(t.layout, "short")
        self.assertEqual(t.size, (2160, 3840))
        mixed = take.load_take(self.w.write_take("m", clips=[camera_clip("a.mov", orientation="portrait"), camera_clip("b.mov")]))
        self.assertEqual(mixed.layout, "wide")
        given = take.load_take(self.w.write_take("g", clips=[camera_clip(orientation="portrait")], layout="wide"))
        self.assertEqual(given.layout, "wide")
        with self.assertRaises(take.TakeError):
            take.load_take(self.w.write_take("b", clips=[camera_clip()], layout="square"))
        with self.assertRaises(take.TakeError):
            take.load_take(self.w.write_take("v", clips=[camera_clip(vfr="yes")]))


class RenderAnyVideoTests(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        self.seg = {"id": "s001", "source": "c01", "in_frame": 30, "out_frame": 120}

    def _cmd(self, clip, size=(3840, 2160), fps="30/1"):
        return render.segment_cmd("ffmpeg", clip, self.seg, fps, None, "/tmp/o.mp4", size=size)

    def test_camera_sound_reads_the_clip_audio_in_sync(self):
        c = take.load_take(self.w.write_take(clips=[camera_clip()])).clips[0]
        cmd = self._cmd(c)
        inputs = [cmd[i + 1] for i, tok in enumerate(cmd) if tok == "-i"]
        self.assertEqual(inputs, [str(c.media_path), str(c.media_path)])
        ss = [cmd[i + 1] for i, tok in enumerate(cmd) if tok == "-ss"]
        self.assertEqual(ss, ["1.000000", "1.000000"])
        self.assertNotIn("adelay", cmd[cmd.index("-af") + 1])

    def test_vfr_and_other_rate_are_conformed(self):
        t = take.load_take(self.w.write_take(clips=[camera_clip("a.mov", vfr=True), camera_clip("b.mov", fps=25.0)]))
        vf_a = self._cmd(t.clips[0])[self._cmd(t.clips[0]).index("-vf") + 1]
        self.assertTrue(vf_a.startswith("fps=fps=30/1,"), vf_a)
        vf_b = self._cmd(t.clips[1])[self._cmd(t.clips[1]).index("-vf") + 1]
        self.assertTrue(vf_b.startswith("fps=fps=30/1,"), vf_b)
        same = take.load_take(self.w.write_take("t2", clips=[camera_clip("c.mov")])).clips[0]
        self.assertNotIn("fps=fps", self._cmd(same)[self._cmd(same).index("-vf") + 1])

    def test_portrait_in_wide_is_pillarboxed_and_short_is_vertical(self):
        p = take.load_take(self.w.write_take(clips=[camera_clip(orientation="portrait")])).clips[0]
        vf = self._cmd(p)[self._cmd(p).index("-vf") + 1]
        self.assertIn("scale=3840:2160:force_original_aspect_ratio=decrease", vf)
        self.assertIn("pad=3840:2160:(ow-iw)/2:(oh-ih)/2:color=black", vf)
        vf_short = self._cmd(p, size=(2160, 3840))[self._cmd(p, size=(2160, 3840)).index("-vf") + 1]
        self.assertIn("scale=2160:3840:flags=lanczos", vf_short)
        self.assertNotIn("pad=", vf_short)
        self.assertTrue(vf_short.endswith("range=tv"))

    def test_any_aspect_is_fitted_not_refused(self):
        import dataclasses
        c = take.load_take(self.w.write_take(clips=[camera_clip()])).clips[0]
        odd = dataclasses.replace(c, width=1440, height=1080)
        vf = self._cmd(odd)[self._cmd(odd).index("-vf") + 1]
        self.assertIn("pad=3840:2160", vf)

    def test_hdr_master_is_not_built_yet(self):
        t = take.load_take(self.w.write_take(clips=[camera_clip()]))
        edl = {"schema": 1, "fps": "30/1", "master": "hdr_hlg", "segments": [self.seg]}
        with self.assertRaises(render.RenderError) as ctx:
            render.render(self.w.projects / "p", t, edl, FakeRunner(), {})
        self.assertIn("not built yet", str(ctx.exception))


class ShortEndToEndTests(unittest.TestCase):
    """A vertical, camera-sound, VFR video: compile on the 30 fps timeline, render a Short, gate, export."""

    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        self.tdir = self.w.write_take(
            take_id="short-1",
            clips=[camera_clip(orientation="portrait", vfr=True, fps=29.87, duration_s=20.0)],
        )
        self.proj = self.w.projects / "short-1"
        self.words = [make_word("Hook", 1.0, 1.5), make_word("line.", 1.6, 2.2),
                      make_word("Body", 4.0, 4.5), make_word("line.", 4.6, 5.2)]

    def test_short_runs_through_every_stage(self):
        tr = FakeTranscriber(self.words)
        first = drive.drive(self.proj, self.tdir, drive.Deps(run=FakeRunner(duration_s=3.0, fps="30/1"), transcriber=tr))
        self.assertEqual(first["status"], "needs_selection")
        # Audio was extracted from the clip itself.
        clip = take.load_take(self.tdir).clips[0]
        self.assertEqual(tr.calls[0][0].name, f"{clip.sha256[:16]}.16k.wav")
        sel = {"schema": "jorah-video/selection@1", "target_seconds": 3.0,
               "segments": [{"phrase_ids": ["p0001"]}, {"phrase_ids": ["p0002"]}]}
        (self.proj / "edit" / "selection.json").write_text(json.dumps(sel), encoding="utf-8")
        runner = FakeRunner(duration_s=3.0, fps="30/1", width=2160, height=3840)
        drive.drive(self.proj, self.tdir, drive.Deps(run=runner, transcriber=tr))
        edl = json.loads((self.proj / "edit" / "edl.json").read_text(encoding="utf-8"))
        self.assertEqual((edl["fps"], edl["layout"], edl["width"], edl["height"], edl["master"]),
                         ("30/1", "short", 2160, 3840, "sdr709"))
        seg_cmds = [c for c in runner.cmds if "-vf" in c and "-af" in c and "afade=" in c[c.index("-af") + 1]]
        self.assertTrue(seg_cmds)
        for c in seg_cmds:
            vf = c[c.index("-vf") + 1]
            self.assertTrue(vf.startswith("fps=fps=30/1,"), vf)
            self.assertIn("2160:3840", vf)
        report = json.loads((self.proj / "evidence" / "gates.json").read_text(encoding="utf-8"))
        fmt = next(g for g in report["gates"] if g["name"] == "format")
        self.assertEqual(fmt["status"], "pass", fmt)
        self.assertIn("2160x3840", fmt["detail"])
        otio = json.loads((self.proj / "render" / "short-1.otio").read_text(encoding="utf-8"))
        self.assertIn(clip.media_path.resolve().as_uri(), json.dumps(otio))

    def test_wide_resolution_gate_fails_on_wrong_size(self):
        edl = {"fps": "30/1", "width": 2160, "height": 3840}
        probe = {"streams": [
            {"codec_type": "video", "codec_name": "h264", "profile": "High", "pix_fmt": "yuv420p",
             "width": 3840, "height": 2160, "avg_frame_rate": "30/1", "color_primaries": "bt709",
             "color_transfer": "bt709", "color_space": "bt709"},
            {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000"}]}
        g = gates.gate_format(edl, probe, True)
        self.assertEqual(g["status"], "fail")
        self.assertIn("resolution=3840x2160", g["detail"])


if __name__ == "__main__":
    unittest.main()
