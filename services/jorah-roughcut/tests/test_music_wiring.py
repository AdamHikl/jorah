"""Music wired into roughcut: compile cues, mix in the loudness passes, the music gate, OTIO, CLI."""
import contextlib
import io
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from world import FakeRunner, FakeTranscriber, SpoolWorld, make_word, sha256_bytes

from jorah_roughcut import cli, compile_edl, drive, export_otio, gates, music, render, take
from jorah_roughcut import sha256_file, sha256_json

LIC = "audio-library-no-attribution"


def make_shelf(root: Path, tracks: list[tuple[str, str, bytes]], mood: str = "calm"):
    """Write tracks under <root>/music/<licence>/<mood>/ and a lock for them. Returns (dir, lock, recs)."""
    music_dir = root / "music"
    recs = []
    for title, artist, data in tracks:
        rel = f"{LIC}/{mood}/{title} - {artist}.mp3"
        p = music_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        recs.append({
            "sha256": sha256_bytes(data), "file": rel, "licence": LIC, "mood": mood,
            "title": title, "artist": artist, "source": music.SOURCES[LIC], "added": "2026-11-01",
            "credit": music.credit_for(LIC, title, artist),
        })
    lock = root / "music-lock.json"
    lock.write_text(json.dumps({"schema": music.SCHEMA_LOCK, "tracks": recs}), encoding="utf-8")
    return music_dir, lock, recs


def candidates_doc(recs: list[dict], duration_s: float = 120.0) -> dict:
    cands = []
    for i, r in enumerate(recs):
        cands.append({
            "rank": i + 1, "sha256": r["sha256"], "file": r["file"], "title": r["title"],
            "artist": r["artist"], "licence": r["licence"], "mood": r["mood"], "energy": 2,
            "duration_s": duration_s, "loudness_i": -20.0 - i, "lra": 5.0, "true_peak": -2.0,
            "reason": "mood calm matches; energy 2, asked 2",
        })
    return {
        "schema": music.SCHEMA_CANDIDATES, "brief": {"mood": "calm", "energy": 2},
        "shelf": {"tracks": len(recs), "moods": {"calm": len(recs)}},
        "rejected": {k: 0 for k in music.REJECT_KEYS}, "candidates": cands,
    }


class WiringBase(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        self.tdir = self.w.write_take(
            take_id="tk",
            clips=[{"rel": "C001.mov", "wav": "mic.wav", "duration_s": 30.0, "wav_duration_s": 30.0,
                    "fps": 30.0, "color": "rec709", "offset_s": 0.0}],
        )
        self.proj = self.w.projects / "tk"
        self.words = []
        for base in (0.5, 8.0, 16.0):
            for i in range(12):
                s = base + i * 0.5
                self.words.append(make_word("word" if i < 11 else "end.", s, s + 0.4))
        self.cfg = {"lut_path": None, "lut_sha256": None, "encoder": "h264_nvenc"}
        self.music_dir, self.lock, self.recs = make_shelf(
            self.w.root, [("Calm Tune", "Artist A", b"track-one" * 50), ("Slow Tune", "Artist B", b"track-two" * 50)]
        )

    def runner(self, **kw):
        return FakeRunner(duration_s=12.2667, fps="30/1", **kw)

    def deps(self, runner, cfg=None):
        return drive.Deps(run=runner, transcriber=FakeTranscriber(self.words), cfg=cfg if cfg is not None else self.cfg)

    def music_cfg(self):
        return dict(self.cfg, music_dir=str(self.music_dir), music_lock=str(self.lock))

    def select(self):
        drive.drive(self.proj, self.tdir, self.deps(self.runner()))
        sel = {
            "schema": "jorah-video/selection@1", "target_seconds": 12.0,
            "segments": [{"phrase_ids": ["p0001"]}, {"phrase_ids": ["p0002"]}],
            "chapters": [{"title": "A", "at_phrase": "p0001"}, {"title": "B", "at_phrase": "p0002"}],
        }
        (self.proj / "edit" / "selection.json").write_text(json.dumps(sel), encoding="utf-8")

    def write_brief(self, pick=1, **extra):
        brief = {"schema": music.SCHEMA_BRIEF, "mood": "calm", "energy": 2, "outro": {"last_s": 4}, "pick": pick}
        brief.update(extra)
        (self.proj / "edit" / "music-brief.json").write_text(json.dumps(brief), encoding="utf-8")
        (self.proj / "edit" / "music-candidates.json").write_text(
            json.dumps(candidates_doc(self.recs)), encoding="utf-8"
        )

    def state(self):
        return json.loads((self.proj / "state.json").read_text(encoding="utf-8"))

    def edl(self):
        return json.loads((self.proj / "edit" / "edl.json").read_text(encoding="utf-8"))

    @staticmethod
    def loudnorm_cmds(runner):
        return [c for c in runner.cmds if any("loudnorm=" in a for a in c)]


class NoBriefTests(WiringBase):
    def test_no_brief_keeps_hashes_and_argv(self):
        self.select()
        runner = self.runner()
        res = drive.drive(self.proj, self.tdir, self.deps(runner))
        self.assertEqual(res["status"], "done")
        st = self.state()["stages"]
        # the compile and render hashes follow the formulas from before music existed
        self.assertEqual(st["compile"]["input_hash"], sha256_json(["compile", st["select"]["input_hash"], "none"]))
        self.assertEqual(
            st["render"]["input_hash"],
            sha256_json(["render", st["compile"]["input_hash"], "h264_nvenc", None, None]),
        )
        self.assertEqual(self.edl()["music"], [])  # the field compile_edl already had
        self.assertFalse((self.proj / "edit" / "music.json").exists())
        self.assertFalse((self.proj / "evidence" / "music-mix.json").exists())
        report = json.loads((self.proj / "evidence" / "gates.json").read_text(encoding="utf-8"))
        self.assertNotIn("music", [g["name"] for g in report["gates"]])

        ln = self.loudnorm_cmds(runner)
        self.assertEqual(len(ln), 2)
        base = str(self.proj / "render" / "base.mp4")
        self.assertEqual(ln[0], [
            "ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-y", "-i", base,
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-vn", "-f", "null", "-",
        ])
        self.assertEqual(ln[1][:7], ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-y", "-i", base])
        self.assertEqual(ln[1][7:11], [
            "-c:v", "copy", "-af",
            "loudnorm=I=-14:TP=-1.5:LRA=11:measured_I=-18.20:measured_TP=-3.10:measured_LRA=6.40"
            ":measured_thresh=-28.50:offset=0.35:linear=true",
        ])
        self.assertEqual(ln[1][11:-1], [
            "-c:a", "aac", "-b:a", "320k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-f", "mp4",
        ])
        self.assertNotIn("-filter_complex", sum(ln, []))

    def test_music_lock_alone_changes_nothing(self):
        self.select()
        drive.drive(self.proj, self.tdir, self.deps(self.runner()))
        before = self.state()["stages"]
        res = drive.drive(self.proj, self.tdir, self.deps(self.runner(), self.music_cfg()))
        self.assertEqual(res["status"], "done")
        after = self.state()["stages"]
        for name in ("compile", "render", "gates", "export"):
            self.assertEqual(before[name]["input_hash"], after[name]["input_hash"], name)

    def test_cmd_builders_unchanged_without_music(self):
        m = {"input_i": "-20", "input_tp": "-2", "input_lra": "5", "input_thresh": "-30", "target_offset": "0.1"}
        self.assertNotIn("-filter_complex", render.loudnorm_pass1_cmd("ff", "in.mp4"))
        self.assertEqual(render.loudnorm_pass1_cmd("ff", "in.mp4"), render.loudnorm_pass1_cmd("ff", "in.mp4", music=None))
        self.assertEqual(
            render.loudnorm_pass2_cmd("ff", "in.mp4", "out.mp4", m),
            render.loudnorm_pass2_cmd("ff", "in.mp4", "out.mp4", m, music=None),
        )


class WithMusicTests(WiringBase):
    def test_brief_puts_cues_in_edl_and_mixes(self):
        self.select()
        self.write_brief()
        runner = self.runner()
        res = drive.drive(self.proj, self.tdir, self.deps(runner, self.music_cfg()))
        self.assertEqual(res["status"], "done")
        edl = self.edl()
        self.assertEqual([c["id"] for c in edl["music"]], ["intro", "outro"])
        self.assertTrue(all(c["track"] == self.recs[0]["sha256"] for c in edl["music"]))
        self.assertAlmostEqual(edl["music"][0]["end_s"], edl["chapters"][1]["at"], places=3)
        doc = json.loads((self.proj / "edit" / "music.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], music.SCHEMA_MUSIC)
        self.assertEqual(doc["track"]["sha256"], self.recs[0]["sha256"])

        ln = self.loudnorm_cmds(runner)
        self.assertEqual(len(ln), 3)  # voice pass 1, mix pass 1, mix pass 2
        self.assertIn("-af", ln[0])  # the voice is measured as before
        track = str(self.music_dir / self.recs[0]["file"])
        for cmd in ln[1:]:
            self.assertEqual(cmd.count("-i"), 3)
            self.assertEqual(cmd.count(track), 2)
            graph = cmd[cmd.index("-filter_complex") + 1]
            self.assertIn("sidechaincompress=", graph)
            self.assertIn("[mix]loudnorm=I=-14", graph)
            self.assertTrue(graph.endswith(":print_format=json[out]"))
        self.assertEqual(ln[1][-3:], ["-f", "null", "-"])
        self.assertIn("linear=true", ln[2][ln[2].index("-filter_complex") + 1])
        self.assertIn("measured_I=-18.20", ln[2][ln[2].index("-filter_complex") + 1])
        self.assertEqual(ln[2][ln[2].index("-map") : ln[2].index("-map") + 4], ["-map", "0:v:0", "-map", "[out]"])

        mix = json.loads((self.proj / "evidence" / "music-mix.json").read_text(encoding="utf-8"))
        self.assertEqual(mix["schema"], music.SCHEMA_MIX)
        self.assertEqual(mix["voice_i"], -18.2)
        self.assertEqual(len(mix["cues"]), 2)
        self.assertEqual(mix["cues"][0]["gain_db"], round(-18.2 - music.ALONE_DB - (-20.0), 2))
        self.assertEqual(mix["normalization_type"], "linear")
        self.assertEqual(mix["mixed"]["input_lra"], 6.4)

        report = json.loads((self.proj / "evidence" / "gates.json").read_text(encoding="utf-8"))
        g = {x["name"]: x for x in report["gates"]}
        self.assertEqual(g["music"]["status"], "pass", g["music"]["detail"])
        self.assertIn("2 cues; mixed loudness range 6.4 LU", g["music"]["detail"])

        otio = json.loads((self.proj / "render" / "tk.otio").read_text(encoding="utf-8"))
        names = [t["name"] for t in otio["tracks"]["children"]]
        self.assertEqual(names, ["Video", "Audio", "Music"])

    def test_changing_pick_recompiles_and_rerenders(self):
        self.select()
        self.write_brief(pick=1)
        drive.drive(self.proj, self.tdir, self.deps(self.runner(), self.music_cfg()))
        before = self.state()["stages"]
        self.write_brief(pick=2)
        runner = self.runner()
        res = drive.drive(self.proj, self.tdir, self.deps(runner, self.music_cfg()))
        self.assertEqual(res["status"], "done")
        after = self.state()["stages"]
        self.assertNotEqual(before["compile"]["input_hash"], after["compile"]["input_hash"])
        self.assertNotEqual(before["render"]["input_hash"], after["render"]["input_hash"])
        self.assertTrue(all(c["track"] == self.recs[1]["sha256"] for c in self.edl()["music"]))
        self.assertEqual(len(self.loudnorm_cmds(runner)), 3)
        self.assertIn(str(self.music_dir / self.recs[1]["file"]), sum(self.loudnorm_cmds(runner), []))

    def test_pick_none_leaves_no_cues_and_old_render(self):
        self.select()
        self.write_brief(pick="none")
        runner = self.runner()
        res = drive.drive(self.proj, self.tdir, self.deps(runner, self.music_cfg()))
        self.assertEqual(res["status"], "done")
        self.assertEqual(self.edl()["music"], [])
        self.assertEqual(len(self.loudnorm_cmds(runner)), 2)
        self.assertFalse((self.proj / "evidence" / "music-mix.json").exists())

    def test_lock_change_rerenders_only(self):
        self.select()
        self.write_brief()
        drive.drive(self.proj, self.tdir, self.deps(self.runner(), self.music_cfg()))
        before = self.state()["stages"]
        doc = json.loads(self.lock.read_text(encoding="utf-8"))
        doc["tracks"][0]["approver"] = "Adam"
        self.lock.write_text(json.dumps(doc), encoding="utf-8")
        drive.drive(self.proj, self.tdir, self.deps(self.runner(), self.music_cfg()))
        after = self.state()["stages"]
        self.assertEqual(before["compile"]["input_hash"], after["compile"]["input_hash"])
        self.assertNotEqual(before["render"]["input_hash"], after["render"]["input_hash"])

    def test_track_without_record_refuses_render(self):
        self.select()
        self.write_brief()
        self.lock.write_text(json.dumps({"schema": music.SCHEMA_LOCK, "tracks": []}), encoding="utf-8")
        with self.assertRaises(render.RenderError):
            drive.drive(self.proj, self.tdir, self.deps(self.runner(), self.music_cfg()))
        self.assertFalse((self.proj / "render" / "final.mp4").exists())

    def test_changed_track_file_refuses_render(self):
        self.select()
        self.write_brief()
        (self.music_dir / self.recs[0]["file"]).write_bytes(b"swapped")
        with self.assertRaises(render.RenderError):
            drive.drive(self.proj, self.tdir, self.deps(self.runner(), self.music_cfg()))

    def test_bad_brief_stops_compile(self):
        self.select()
        (self.proj / "edit" / "music-brief.json").write_text(
            json.dumps({"schema": music.SCHEMA_BRIEF, "mood": "Calm!", "energy": 2}), encoding="utf-8"
        )
        with self.assertRaises(music.MusicError):
            drive.drive(self.proj, self.tdir, self.deps(self.runner(), self.music_cfg()))

    def test_dynamic_normalise_fails_gate(self):
        self.select()
        self.write_brief()
        drive.drive(self.proj, self.tdir, self.deps(self.runner(normalization_type="Dynamic"), self.music_cfg()))
        report = json.loads((self.proj / "evidence" / "gates.json").read_text(encoding="utf-8"))
        g = {x["name"]: x for x in report["gates"]}
        self.assertEqual(g["music"]["status"], "fail")
        self.assertFalse(report["ok"])

    def test_removing_brief_returns_to_no_music(self):
        self.select()
        self.write_brief()
        drive.drive(self.proj, self.tdir, self.deps(self.runner(), self.music_cfg()))
        (self.proj / "edit" / "music-brief.json").unlink()
        runner = self.runner()
        drive.drive(self.proj, self.tdir, self.deps(runner, self.music_cfg()))
        st = self.state()["stages"]
        self.assertEqual(st["compile"]["input_hash"], sha256_json(["compile", st["select"]["input_hash"], "none"]))
        self.assertEqual(self.edl()["music"], [])  # the field compile_edl already had
        self.assertFalse((self.proj / "edit" / "music.json").exists())
        self.assertFalse((self.proj / "evidence" / "music-mix.json").exists())
        self.assertEqual(len(self.loudnorm_cmds(runner)), 2)


class PhraseStartTests(unittest.TestCase):
    def test_phrase_starts_follow_segments(self):
        edl = {"fps": "30/1", "segments": [
            {"phrase_ids": ["p0001", "p0002"], "in_frame": 0, "out_frame": 60},
            {"phrase_ids": ["p0005"], "in_frame": 300, "out_frame": 330},
        ]}
        self.assertEqual(compile_edl.phrase_starts(edl), {"p0001": 0.0, "p0002": 0.0, "p0005": 2.0})
        self.assertEqual(compile_edl.phrase_starts({"fps": "30/1", "segments": []}), {})


class MusicGateTests(unittest.TestCase):
    SHA = "a" * 64

    def edl(self, n=2):
        return {"music": [{"id": f"c{i}", "track": self.SHA} for i in range(n)]}

    def mix(self, n=2, norm="linear"):
        return {"schema": gates.MUSIC_MIX_SCHEMA, "cues": [{}] * n, "mixed": {"input_lra": 7.25},
                "normalization_type": norm}

    REC = {"sha256": SHA, "file": "incompetech-cc-by-4/calm/Song - Kevin MacLeod.mp3",
           "licence": "incompetech-cc-by-4", "mood": "calm", "title": "Song", "artist": "Kevin MacLeod",
           "source": "incompetech.com", "added": "2026-12-05",
           "credit": music.credit_for("incompetech-cc-by-4", "Song", "Kevin MacLeod")}

    def doc(self, **track):
        t = {k: self.REC[k] for k in ("sha256", "file", "licence", "title", "artist", "source", "credit")}
        t.update(track)
        return {"schema": "jorah-video/music@1", "pick": 1, "track": t, "cues": [], "reason": "r"}

    def test_pass(self):
        g = gates.gate_music(self.edl(), {self.SHA: self.REC}, self.mix(), doc=self.doc())
        self.assertEqual(g["status"], "pass")
        self.assertEqual(g["detail"], "2 cues; mixed loudness range 7.2 LU")

    def test_music_doc_must_match_the_lock(self):
        lock = {self.SHA: self.REC}
        # no edit/music.json: unknown, never a pass
        self.assertEqual(gates.gate_music(self.edl(), lock, self.mix())["status"], gates.UNKNOWN)
        # a stale candidates file said the CC BY track was a no-attribution one
        stale = self.doc(licence="audio-library-no-attribution", source="YouTube Audio Library", credit=None)
        g = gates.gate_music(self.edl(), lock, self.mix(), doc=stale)
        self.assertEqual(g["status"], "fail")
        self.assertIn("lock record", g["detail"])
        for bad in (self.doc(artist="Someone Else"), self.doc(credit=None), self.doc(file="x.mp3")):
            self.assertEqual(gates.gate_music(self.edl(), lock, self.mix(), doc=bad)["status"], "fail")
        # the doc names another track than the cues
        g = gates.gate_music(self.edl(), lock, self.mix(), doc=self.doc(sha256="b" * 64))
        self.assertEqual(g["status"], "fail")
        self.assertIn("disagree", g["detail"])
        self.assertEqual(gates.gate_music(self.edl(), lock, self.mix(), doc={"schema": "x"})["status"], "fail")

    def test_unknown(self):
        self.assertEqual(gates.gate_music(self.edl(), None, self.mix())["status"], gates.UNKNOWN)
        self.assertEqual(gates.gate_music(self.edl(), {self.SHA: {}}, None)["status"], gates.UNKNOWN)
        self.assertEqual(gates.gate_music(self.edl(), {self.SHA: {}}, self.mix(norm=None))["status"], gates.UNKNOWN)
        self.assertEqual(gates.gate_music(self.edl(), {self.SHA: {}}, {"schema": "x"})["status"], gates.UNKNOWN)

    def test_fail(self):
        self.assertEqual(gates.gate_music(self.edl(), {}, self.mix())["status"], "fail")
        self.assertEqual(gates.gate_music(self.edl(), {self.SHA: {}}, self.mix(norm="dynamic"))["status"], "fail")
        self.assertEqual(gates.gate_music(self.edl(), {self.SHA: {}}, self.mix(n=1))["status"], "fail")
        self.assertEqual(gates.gate_music(self.edl(), None, self.mix(), lock_error="bad")["status"], "fail")
        # a fail wins over an unknown
        self.assertEqual(gates.gate_music(self.edl(), {}, None)["status"], "fail")

    def test_parse_normalization_type(self):
        self.assertEqual(render.parse_normalization_type('{\n "normalization_type" : "Linear"\n}'), "linear")
        self.assertEqual(render.parse_normalization_type('{"normalization_type": "dynamic"}'), "dynamic")
        self.assertIsNone(render.parse_normalization_type("no json here"))


class OtioTests(WiringBase):
    def test_otio_unchanged_without_music(self):
        self.select()
        drive.drive(self.proj, self.tdir, self.deps(self.runner()))
        edl = self.edl()
        t = take.load_take(self.tdir)
        plain = export_otio.timeline(edl, t, self.proj)
        self.assertEqual(plain, export_otio.timeline(dict(edl, music=[]), t, self.proj))
        self.assertEqual([x["name"] for x in plain["tracks"]["children"]], ["Video", "Audio"])

    def test_music_track_has_gaps_and_clips(self):
        self.select()
        drive.drive(self.proj, self.tdir, self.deps(self.runner()))
        edl = self.edl()
        t = take.load_take(self.tdir)
        cues = [
            {"id": "intro", "track": "a" * 64, "file": "x/calm/A - B.mp3", "start_s": 0.0, "end_s": 6.0,
             "track_in_s": 0.0, "fade_in_s": 1.0, "fade_out_s": 2.0, "loudness_i": -20.0},
            {"id": "outro", "track": "a" * 64, "file": "x/calm/A - B.mp3", "start_s": 9.0, "end_s": 12.0,
             "track_in_s": 0.0, "fade_in_s": 1.0, "fade_out_s": 1.0, "loudness_i": -20.0},
        ]
        tl = export_otio.timeline(dict(edl, music=cues), t, self.proj)
        plain = export_otio.timeline(edl, t, self.proj)
        self.assertEqual(tl["tracks"]["children"][:2], plain["tracks"]["children"])
        mt = tl["tracks"]["children"][2]
        self.assertEqual((mt["name"], mt["kind"]), ("Music", "Audio"))
        kinds = [c["OTIO_SCHEMA"] for c in mt["children"]]
        self.assertEqual(kinds, ["Clip.2", "Gap.1", "Clip.2"])
        self.assertEqual(mt["children"][1]["source_range"]["duration"]["value"], 90.0)
        self.assertEqual(mt["children"][2]["source_range"]["duration"]["value"], 90.0)


class CliMusicTests(WiringBase):
    def test_music_scan_writes_proposals(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["--root", str(self.w.root), "music-scan"])
        self.assertEqual(rc, 0)
        res = json.loads(out.getvalue().strip().splitlines()[-1])
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["tracks"], 2)
        doc = json.loads((self.w.root / "state" / "music-scan.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], music.SCHEMA_SCAN)

    def test_music_rank_without_brief(self):
        self.select()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["--root", str(self.w.root), "music-rank", str(self.tdir)])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.getvalue().strip().splitlines()[-1]), {"status": "no_brief"})
        self.assertFalse((self.proj / "edit" / "music-candidates.json").exists())

    def test_music_rank_writes_candidates(self):
        self.select()
        self.write_brief()
        (self.proj / "edit" / "music-candidates.json").unlink()
        tr_json = self.w.root / "fake_tr.json"
        tr_json.write_text(json.dumps({"language": "en", "words": []}), encoding="utf-8")
        out = io.StringIO()
        with mock.patch("jorah_roughcut.music.default_run", FakeRunner()), contextlib.redirect_stdout(out):
            rc = cli.main([
                "--root", str(self.w.root), "--music-lock", str(self.lock), "music-rank", str(self.tdir),
                "--transcriber", f"fake:{tr_json}",
            ])
        self.assertEqual(rc, 0)
        res = json.loads(out.getvalue().strip().splitlines()[-1])
        self.assertEqual(res["status"], "ok")
        doc = json.loads((self.proj / "edit" / "music-candidates.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], music.SCHEMA_CANDIDATES)
        self.assertEqual(doc["shelf"]["tracks"], 2)

    def test_music_rank_bad_lock(self):
        self.select()
        self.write_brief()
        self.lock.write_text("{not json", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["--root", str(self.w.root), "--music-lock", str(self.lock), "music-rank", str(self.tdir)])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out.getvalue().strip().splitlines()[-1])["status"], "error")
        # The worker only reads stderr on a nonzero exit, so the reason goes there too.
        self.assertIn("music lock is not valid JSON", err.getvalue())

    def test_music_rank_accepts_the_workers_shared_language_arg(self):
        self.select()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["--root", str(self.w.root), "music-rank", "--language", "cs", str(self.tdir)])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.getvalue().strip().splitlines()[-1]), {"status": "no_brief"})

    def test_fake_transcriber_never_writes_the_shared_cache(self):
        self.select()
        self.write_brief()
        tr_json = self.w.root / "fake_tr.json"
        tr_json.write_text(json.dumps({"language": "en", "words": [
            {"text": "hello", "start": i, "end": i + 0.5, "prob": 0.9} for i in range(20)]}), encoding="utf-8")
        with mock.patch("jorah_roughcut.music.default_run", FakeRunner()), contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["--root", str(self.w.root), "--music-lock", str(self.lock), "music-rank", str(self.tdir),
                           "--transcriber", f"fake:{tr_json}"])
        self.assertEqual(rc, 0)
        cache = self.w.root / "state" / "music-tracks"
        self.assertEqual(sorted(cache.iterdir()) if cache.exists() else [], [])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg is not installed")
class RealFfmpegMusicTest(unittest.TestCase):
    def setUp(self):
        self.w = SpoolWorld()
        self.addCleanup(self.w.cleanup)
        self.ffmpeg = shutil.which("ffmpeg")
        self.ffprobe = shutil.which("ffprobe")

    def ff(self, *args):
        subprocess.run([self.ffmpeg, "-nostdin", "-v", "error", "-y", *args], check=True)

    def probe(self, path) -> list[dict]:
        out = subprocess.run([self.ffprobe, "-v", "error", "-show_streams", "-of", "json", str(path)],
                             capture_output=True, check=True).stdout
        return json.loads(out)["streams"]

    def render_with_music(self, overlays=None):
        w = self.w
        tdir = w.write_take(
            clips=[{"rel": "C001.mov", "wav": "mic.wav", "duration_s": 9.0, "fps": 30.0, "color": "rec709", "offset_s": 0.0}]
        )
        t = take.load_take(tdir)
        self.ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=9", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                str(t.clips[0].media_path))
        # Two levels, not a steady sine: loudnorm only runs linear when the measured LRA is not 0.
        self.ff("-f", "lavfi", "-i", "sine=f=440:r=48000:d=9", "-af", "volume='if(lt(mod(t,2),1),1,0.4)':eval=frame",
                "-c:a", "pcm_s16le", str(t.clips[0].wav_path))
        music_dir = w.root / "music"
        rel = f"{LIC}/calm/Tone - Lavfi.wav"
        track = music_dir / rel
        track.parent.mkdir(parents=True)
        self.ff("-f", "lavfi", "-i", "sine=f=220:r=48000:d=12", "-c:a", "pcm_s16le", str(track))
        sha = sha256_file(track)
        rec = {"sha256": sha, "file": rel, "licence": LIC, "mood": "calm", "title": "Tone", "artist": "Lavfi",
               "source": music.SOURCES[LIC], "added": "2026-11-01", "credit": None}
        lock = w.root / "music-lock.json"
        lock.write_text(json.dumps({"schema": music.SCHEMA_LOCK, "tracks": [rec]}), encoding="utf-8")
        edl = {
            "schema": 1, "fps": "30/1", "target_seconds": 8.0, "computed_seconds": 8.0,
            "segments": [{"id": "s001", "source": "c01", "in_frame": 0, "out_frame": 240}],
            "music": [{"id": "intro", "track": sha, "file": rel, "start_s": 0.5, "end_s": 7.5, "track_in_s": 2.0,
                       "fade_in_s": 1.0, "fade_out_s": 1.0, "loudness_i": -20.0}],
        }
        proj = w.projects / "real"
        if overlays:
            edl["overlays"] = overlays
            (proj / "edit" / "assets").mkdir(parents=True)
            self.ff("-f", "lavfi", "-i", "color=c=red:s=320x180:d=1", "-frames:v", "1",
                    str(proj / "edit" / "assets" / "a.png"))
        cfg = {"ffmpeg": self.ffmpeg, "encoder": "libx264", "lut_path": None, "lut_sha256": None,
               "music_dir": str(music_dir), "music_lock": str(lock)}
        res = render.render(proj, t, edl, None, cfg, words_by_clip={"c01": [make_word("Tone", 0.1, 0.5)]})
        self.assertEqual(res.get("music"), 1)
        streams = self.probe(res["final"])
        self.assertEqual(sum(1 for s in streams if s["codec_type"] == "audio"), 1)
        mixed_video = [s for s in streams if s["codec_type"] == "video"]
        self.assertEqual(len(mixed_video), 1)
        source = proj / "render" / ("comp.mp4" if overlays else "base.mp4")
        before = [s for s in self.probe(source) if s["codec_type"] == "video"]
        self.assertEqual(mixed_video[0]["duration"], before[0]["duration"])
        self.assertEqual(mixed_video[0]["nb_frames"], before[0]["nb_frames"])
        mix = json.loads((proj / "evidence" / "music-mix.json").read_text(encoding="utf-8"))
        self.assertEqual(mix["schema"], music.SCHEMA_MIX)
        self.assertEqual(mix["normalization_type"], "linear")
        self.assertIsInstance(mix["mixed"]["input_i"], float)
        return res

    def test_renders_with_one_music_cue(self):
        res = self.render_with_music()
        self.assertEqual(res["overlays"], 0)

    def test_renders_overlays_and_music_together(self):
        still = {"id": "s", "type": "still", "mode": "pip", "start_frame": 30, "end_frame": 60, "start": 1.0,
                 "end": 2.0, "params": {"src": "assets/a.png", "corner": "top_left"}}
        res = self.render_with_music(overlays=[still])
        self.assertEqual(res["overlays"], 1)
        self.assertEqual(res["encoders"].get("overlays"), "libx264")


if __name__ == "__main__":
    unittest.main()
