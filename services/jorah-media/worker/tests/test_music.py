"""Music on the worker's side (ADR 0016): the request check, the avoid list, the music step
(reported under the cut stage) and the render folder's music.json. The fake roughcut in test_worker answers `music-rank`."""
import json
import os
import unittest
from pathlib import Path

from test_worker import MUSIC_SHELF, WorkerCase, sha  # noqa: E402  (test_worker sets sys.path)
from jorah_media_worker import music as mu  # noqa: E402
from jorah_media_worker import worker as wk  # noqa: E402
from jorah_leakgate import gate  # noqa: E402

BRIEF = {"schema": mu.BRIEF_SCHEMA, "mood": "calm", "energy": 2}
OLD_INPUT_KEYS = {"take", "request", "overrides", "overlays", "thumbnail", "gate_watch"}


class CheckRequest(unittest.TestCase):
    def test_defaults_are_filled_and_pick_is_1(self):
        out = mu.check_request(dict(BRIEF, mood="Calm Evening", author="build"), None)
        self.assertEqual(out, {"schema": mu.BRIEF_SCHEMA, "mood": "calm-evening", "energy": 2,
                               "intro_max_s": 20, "outro": {"last_s": 15}, "author": "build",
                               "pick": 1})

    def test_each_outro_kind_and_pick(self):
        for outro in ({"chapter": 4}, {"phrase": "p0123"}, {"last_s": 3}, "none"):
            with self.subTest(outro=outro):
                self.assertEqual(mu.check_request(dict(BRIEF, outro=outro), None)["outro"], outro)
        for pick in (1, 5, "none"):
            self.assertEqual(mu.check_request(BRIEF, {"schema": mu.PICK_SCHEMA, "pick": pick})["pick"], pick)

    def test_each_refusal_names_a_fixed_reason(self):
        secret = "SECRET-VALUE"
        bad = [
            (None, None, "not jorah-video/music-brief@1"),
            (dict(BRIEF, schema="x"), None, "not jorah-video/music-brief@1"),
            (dict(BRIEF, extra=secret), None, "unknown keys"),
            (dict(BRIEF, mood=secret + "/.."), None, "mood must be"),
            (dict(BRIEF, mood="x" * 40), None, "mood must be"),
            (dict(BRIEF, energy=0), None, "energy must be"),
            (dict(BRIEF, energy=True), None, "energy must be"),
            (dict(BRIEF, energy=2.5), None, "energy must be"),
            (dict(BRIEF, intro_max_s=61), None, "intro_max_s"),
            (dict(BRIEF, intro_max_s="20"), None, "intro_max_s"),
            (dict(BRIEF, outro={"chapter": 1}), None, "outro must be"),
            (dict(BRIEF, outro={"phrase": secret}), None, "outro must be"),
            (dict(BRIEF, outro={"phrase": "p0001\n"}), None, "outro must be"),
            (dict(BRIEF, outro={"phrase": "p١٢٣٤"}), None, "outro must be"),
            (dict(BRIEF, outro={"last_s": 2}), None, "outro must be"),
            (dict(BRIEF, outro={"last_s": 15, "chapter": 2}), None, "outro must be"),
            (dict(BRIEF, outro="all"), None, "outro must be"),
            (dict(BRIEF, author="a" * 41), None, "author must be"),
            (BRIEF, {"schema": "x", "pick": 1}, "the pick is not"),
            (BRIEF, {"schema": mu.PICK_SCHEMA, "pick": 1, "why": secret}, "the pick has unknown keys"),
            (BRIEF, {"schema": mu.PICK_SCHEMA, "pick": 6}, "pick must be"),
            (BRIEF, {"schema": mu.PICK_SCHEMA, "pick": 0}, "pick must be"),
            (BRIEF, {"schema": mu.PICK_SCHEMA}, "pick must be"),
        ]
        for brief, pick, words in bad:
            with self.subTest(words=words, brief=brief, pick=pick):
                with self.assertRaises(mu.MusicError) as cm:
                    mu.check_request(brief, pick)
                self.assertIn(words, str(cm.exception))
                self.assertNotIn(secret, str(cm.exception))


class RecentHashes(WorkerCase):
    def published(self, slug, created_at, hashes, music=True):
        d = self.root / "renders" / slug
        d.mkdir()
        (d / "render.json").write_text(json.dumps({"created_at": created_at}))
        if music:
            (d / "music.json").write_text(json.dumps(
                {"schema": mu.RENDER_MUSIC_SCHEMA, "take": slug, "edited": True,
                 "tracks": [{"sha256": h} for h in hashes], "cues": []}))
        return d

    def test_the_two_newest_with_music_other_than_this_take(self):
        a, b, c, d = (sha(x) for x in (b"a", b"b", b"c", b"d"))
        self.published("old", "2026-11-01T00:00:00Z", [a])
        self.published("mid", "2026-11-10T00:00:00Z", [c, b])
        self.published("nomusic", "2026-11-30T00:00:00Z", [], music=False)
        self.published("new", "2026-11-20T00:00:00Z", [d])
        self.published("ep01", "2026-12-01T00:00:00Z", [a])          # this take: not counted
        self.assertEqual(mu.recent_hashes(self.root / "renders", "ep01"), sorted([b, c, d]))
        self.assertEqual(mu.recent_hashes(self.root / "renders", "ep01", n=1), [d])

    def test_links_malformed_files_and_hidden_folders_are_skipped(self):
        a, b = sha(b"a"), sha(b"b")
        real = self.published("real", "2026-11-01T00:00:00Z", [a])
        (self.root / "renders" / "link").symlink_to(real)
        bad = self.published("bad", "2026-11-25T00:00:00Z", ["not a hash"])
        (bad / "x").write_text("")
        broken = self.published("broken", "2026-11-26T00:00:00Z", [b])
        (broken / "music.json").write_text("{not json")
        hidden = self.published(".fresh.partial", "2026-11-27T00:00:00Z", [b])
        self.assertTrue(hidden.is_dir())
        lnk = self.published("linkedfile", "2026-11-28T00:00:00Z", [], music=False)
        (lnk / "music.json").symlink_to(real / "music.json")
        self.assertEqual(mu.recent_hashes(self.root / "renders", "ep01"), [a])
        self.assertEqual(mu.recent_hashes(self.root / "nowhere", "ep01"), [])


class MusicStage(WorkerCase):
    def brief(self, body=None, pick=None, slug="ep01"):
        d = self.root / "requests" / slug
        d.mkdir(exist_ok=True)
        (d / "music.json").write_text(json.dumps(BRIEF if body is None else body))
        if pick is not None:
            (d / "music-pick.json").write_text(json.dumps({"schema": mu.PICK_SCHEMA, "pick": pick}))

    def edit(self, name, slug="ep01"):
        return self.root / "projects" / slug / "edit" / name

    def test_without_a_brief_inputs_argv_and_files_are_as_before(self):
        self.take()
        w = self.worker()
        w.once()
        rec = self.on_disk()
        self.assertEqual(set(rec["inputs"]), OLD_INPUT_KEYS)
        self.assertNotIn("music", rec)
        self.assertEqual([h["stage"] for h in rec["history"]],
                         ["transcribe", "cut", "render", "leak_gate", "publish", "review"])
        rc = [c for c in self.tools.calls if c[0] == "roughcut"]
        self.assertEqual([c[1] for c in rc], ["prepare", "run"])
        for c in rc:      # the argv before music: no --music-lock without a brief
            self.assertNotIn("--music-lock", c)
            self.assertEqual(c[-1], str(self.root / "spool" / "ep01"))
        self.assertFalse((self.root / "renders" / "ep01" / "music.json").exists())
        self.assertNotIn("music", json.loads((self.root / "renders" / "ep01" / "render.json").read_text()))

    def test_removing_the_brief_removes_the_brief_and_candidates_files(self):
        self.take()
        self.brief()
        self.worker().once()
        self.assertTrue(self.edit("music-brief.json").is_file())
        self.assertTrue(self.edit("music-candidates.json").is_file())
        (self.root / "requests" / "ep01" / "music.json").unlink()
        w = self.worker()
        w.once()
        self.assertFalse(self.edit("music-brief.json").exists())
        self.assertFalse(self.edit("music-candidates.json").exists())
        self.assertNotIn("music", self.rec(w))
        self.assertFalse((self.root / "renders" / "ep01" / "music.json").exists())

    def test_with_a_brief_the_stage_runs_between_cut_and_render_and_music_is_published(self):
        self.take()
        self.brief()
        w = self.worker()
        w.once()
        rec = self.on_disk()
        self.assertEqual((rec["stage"], rec["state"]), ("review", "ready"), rec["message"])
        self.assertEqual([h["stage"] for h in rec["history"]],
                         ["transcribe", "cut", "cut", "cut", "render", "leak_gate", "publish", "review"])
        self.assertEqual([h["message"] for h in rec["history"][2:4]],
                         ["music: ranking the shelf for a calm track", "music: 2 candidates, pick 1"])
        # every stage is one the installed readers know (studiod WORKER_STAGES, the plugin's
        # STAGES, the HUD's list), and messages stay printable and within their 300 characters
        known = ("intake", "transcribe", "cut", "render", "leak_gate", "publish", "review")
        for h in rec["history"]:
            self.assertIn(h["stage"], known)
            self.assertTrue(h["message"].isprintable() and len(h["message"]) <= 300, h["message"])
        self.assertEqual(rec["music"], {"candidates": 2, "pick": 1, "rejected": {"recent": 0, "vocals": 1}})
        self.assertEqual([c[1] for c in self.tools.calls if c[0] == "roughcut"],
                         ["prepare", "music-rank", "run"])
        for c in (c for c in self.tools.calls if c[0] == "roughcut"):
            self.assertEqual(c[c.index("--music-lock") + 1], wk.DEFAULTS["music_lock"])
        self.assertEqual(set(rec["inputs"]), OLD_INPUT_KEYS | {"music", "music_pick", "music_lock"})
        req = self.root / "requests" / "ep01"
        self.assertEqual(rec["inputs"]["music"], wk.sha256_file(req / "music.json"))
        self.assertIsNone(rec["inputs"]["music_pick"])
        self.assertIsNone(rec["inputs"]["music_lock"])                    # no lock on this Mac
        self.assertEqual(self.tools.seen_brief, dict(mu.check_request(BRIEF, None), avoid=[]))
        folder = self.root / "renders" / "ep01"
        music = json.loads((folder / "music.json").read_text())
        t = MUSIC_SHELF[0]
        self.assertEqual(music, {"schema": mu.RENDER_MUSIC_SCHEMA, "take": "ep01", "edited": True,
                                 "tracks": [{k: t[k] for k in ("sha256", "title", "artist", "licence",
                                                               "source", "credit", "file")}],
                                 "cues": [{"id": "intro", "track": t["sha256"], "start_s": 0.0, "end_s": 8.0},
                                          {"id": "outro", "track": t["sha256"], "start_s": 20.0, "end_s": 30.0}]})
        self.assertEqual(gate.cleared(folder / "gates.json", folder / "master.mp4"), (True, ""))
        # render.json says the video has music, so the pack can tell a missing or changed record
        self.assertEqual(json.loads((folder / "render.json").read_text())["music"],
                         {"cues": 2, "record": "music.json", "sha256": wk.sha256_file(folder / "music.json")})

    def test_a_new_pick_runs_the_take_again_and_publishes_that_track(self):
        self.take()
        self.brief()
        self.worker().once()
        self.brief(pick=2)
        w = self.worker()
        w.once()
        self.assertEqual(self.rec(w)["state"], "ready")
        self.assertEqual(self.rec(w)["music"]["pick"], 2)
        music = json.loads((self.root / "renders" / "ep01" / "music.json").read_text())
        self.assertEqual(music["tracks"][0]["credit"], MUSIC_SHELF[1]["credit"])
        n = len(self.tools.calls)
        self.worker().once()
        self.assertEqual(len(self.tools.calls), n)                       # same inputs: not again

    def test_no_candidates_is_not_a_stop_and_publishes_no_music(self):
        self.take()
        self.brief()
        self.tools.music_candidates = 0
        w = self.worker()
        w.once()
        rec = self.rec(w)
        self.assertEqual(rec["state"], "ready")
        self.assertIn("music: no track passed the checks; the render goes on without music",
                      [h["message"] for h in rec["history"]])
        self.assertEqual(rec["music"]["candidates"], 0)
        self.assertFalse((self.root / "renders" / "ep01" / "music.json").exists())
        self.assertNotIn("music", json.loads((self.root / "renders" / "ep01" / "render.json").read_text()))

    def test_pick_none_and_a_pick_past_the_candidates_publish_no_music(self):
        for pick, words in (("none", "music: none, as asked"),
                            (3, "music: pick 3 of 2 candidates; the render goes on without music")):
            with self.subTest(pick=pick):
                self.take()
                self.brief(pick=pick)
                w = self.worker()
                w.once()
                self.assertEqual(self.rec(w)["state"], "ready")
                self.assertIn(words, [h["message"] for h in self.rec(w)["history"]])
                self.assertFalse((self.root / "renders" / "ep01" / "music.json").exists())

    def test_the_last_two_videos_tracks_are_avoided(self):
        for i, (slug, h) in enumerate((("v1", MUSIC_SHELF[2]), ("v2", MUSIC_SHELF[0]))):
            d = self.root / "renders" / slug
            d.mkdir()
            (d / "render.json").write_text(json.dumps({"created_at": f"2026-11-0{i + 1}T00:00:00Z"}))
            (d / "music.json").write_text(json.dumps({"schema": mu.RENDER_MUSIC_SCHEMA,
                                                      "tracks": [{"sha256": h["sha256"]}]}))
        self.take()
        self.brief()
        self.worker().once()
        self.assertEqual(self.tools.seen_brief["avoid"],
                         sorted([MUSIC_SHELF[0]["sha256"], MUSIC_SHELF[2]["sha256"]]))
        self.assertEqual(json.loads(self.edit("music-brief.json").read_text())["avoid"],
                         self.tools.seen_brief["avoid"])
        music = json.loads((self.root / "renders" / "ep01" / "music.json").read_text())
        self.assertEqual(music["tracks"][0]["sha256"], MUSIC_SHELF[1]["sha256"])

    def newer_videos_using(self, track):
        for i, slug in enumerate(("v1", "v2")):
            d = self.root / "renders" / slug
            d.mkdir()
            (d / "render.json").write_text(json.dumps({"created_at": f"2026-12-2{i}T00:00:00Z"}))
            (d / "music.json").write_text(json.dumps({"schema": mu.RENDER_MUSIC_SCHEMA,
                                                      "tracks": [{"sha256": track["sha256"]}]}))

    def rerun(self):
        """An unrelated change (an overrides file) runs the take again."""
        (self.root / "projects" / "ep01" / "edit" / "overrides.json").write_text("{}")
        w = self.worker()
        w.once()
        self.assertEqual(self.rec(w)["state"], "ready", self.rec(w)["message"])
        return w

    def published_track(self):
        return json.loads((self.root / "renders" / "ep01" / "music.json").read_text())["tracks"][0]["sha256"]

    def test_a_rerun_after_newer_videos_keeps_the_track(self):
        self.take()
        self.brief()
        self.worker().once()
        self.assertEqual(self.published_track(), MUSIC_SHELF[0]["sha256"])
        self.newer_videos_using(MUSIC_SHELF[0])
        n = len(self.tools.calls)
        self.rerun()
        self.assertGreater(len(self.tools.calls), n)                     # it did run again
        self.assertEqual(json.loads(self.edit("music-brief.json").read_text())["avoid"], [])
        self.assertEqual(self.published_track(), MUSIC_SHELF[0]["sha256"])

    def test_a_pick_change_keeps_the_avoid_list(self):
        self.take()
        self.brief()
        self.worker().once()
        self.newer_videos_using(MUSIC_SHELF[0])
        self.brief(pick=2)
        w = self.worker()
        w.once()
        self.assertEqual(self.rec(w)["state"], "ready")
        brief = json.loads(self.edit("music-brief.json").read_text())
        self.assertEqual((brief["pick"], brief["avoid"]), (2, []))
        self.assertEqual(self.published_track(), MUSIC_SHELF[1]["sha256"])

    def test_a_brief_change_refreshes_the_avoid_list(self):
        self.take()
        self.brief()
        self.worker().once()
        self.newer_videos_using(MUSIC_SHELF[0])
        self.brief(dict(BRIEF, energy=3))
        w = self.worker()
        w.once()
        self.assertEqual(self.rec(w)["state"], "ready")
        self.assertEqual(json.loads(self.edit("music-brief.json").read_text())["avoid"],
                         [MUSIC_SHELF[0]["sha256"]])
        self.assertEqual(self.published_track(), MUSIC_SHELF[1]["sha256"])

    def test_a_kept_list_needs_a_well_formed_regular_file(self):
        brief = dict(mu.check_request(BRIEF, None), avoid=[MUSIC_SHELF[2]["sha256"]])
        p = self.tmp / "music-brief.json"
        p.write_text(json.dumps(brief))
        checked = mu.check_request(BRIEF, {"schema": mu.PICK_SCHEMA, "pick": 2})
        self.assertEqual(mu.frozen_avoid(p, checked), [MUSIC_SHELF[2]["sha256"]])
        for bad in (dict(brief, schema="x"), dict(brief, avoid=["nope"]), dict(brief, avoid="x"),
                    dict(brief, author="someone else")):
            with self.subTest(bad=bad):
                p.write_text(json.dumps(bad))
                self.assertIsNone(mu.frozen_avoid(p, checked))
        p.write_text("{nope")
        self.assertIsNone(mu.frozen_avoid(p, checked))
        real = self.tmp / "real.json"
        real.write_text(json.dumps(brief))
        p.unlink()
        p.symlink_to(real)
        self.assertIsNone(mu.frozen_avoid(p, checked))
        self.assertIsNone(mu.frozen_avoid(self.tmp / "absent.json", checked))

    def test_each_bad_request_stops_the_take_and_never_falls_back(self):
        cases = [
            ({"schema": "x"}, None, "not jorah-video/music-brief@1"),
            (dict(BRIEF, energy=9), None, "energy must be"),
            (dict(BRIEF, outro={"chapter": 1}), None, "outro must be"),
            (BRIEF, 7, "pick must be"),
        ]
        for i, (body, pick, words) in enumerate(cases):
            slug = f"t{i}"
            with self.subTest(words=words):
                self.take(slug)
                self.brief(body, pick, slug=slug)
                w = self.worker()
                w.step(slug)
                rec = self.rec(w, slug)
                self.assertEqual((rec["stage"], rec["state"]), ("cut", "stopped"))
                self.assertTrue(rec["message"].startswith("the music brief can't be used: "), rec["message"])
                self.assertIn(words, rec["message"])
                self.assertFalse(self.edit("music-brief.json", slug).exists())
                self.assertFalse((self.root / "renders" / slug).exists())
        self.assertNotIn("music-rank", [c[1] for c in self.tools.calls if c[0] == "roughcut"])

    def test_files_that_are_not_small_regular_json_stop(self):
        self.take()
        req = self.root / "requests" / "ep01"
        req.mkdir()
        cases = [("link", "the music brief request is a link; it is ignored"),
                 ("big", "the music brief request is not a small regular file"),
                 ("notjson", "the music brief request is not JSON"),
                 ("picklink", "the music pick request is a link; it is ignored")]
        for kind, words in cases:
            with self.subTest(kind=kind):
                for p in req.iterdir():
                    p.unlink()
                if kind == "link":
                    (self.tmp / "elsewhere.json").write_text(json.dumps(BRIEF))
                    (req / "music.json").symlink_to(self.tmp / "elsewhere.json")
                elif kind == "big":
                    (req / "music.json").write_text(" " * (300 * 1024) + json.dumps(BRIEF))
                elif kind == "notjson":
                    (req / "music.json").write_text("{nope")
                else:
                    (req / "music.json").write_text(json.dumps(BRIEF))
                    (self.tmp / "pick.json").write_text(json.dumps({"schema": mu.PICK_SCHEMA, "pick": 1}))
                    (req / "music-pick.json").symlink_to(self.tmp / "pick.json")
                w = self.worker()
                w.step("ep01")
                self.assertEqual(self.rec(w)["state"], "stopped")
                self.assertEqual(self.rec(w)["message"], f"the music brief can't be used: {words}")

    def test_a_broken_rank_result_is_a_failure(self):
        self.take()
        self.brief()
        self.tools.music_rank = lambda edit: (0, json.dumps({"status": "no_brief"}), "")
        w = self.worker()
        w.once()
        self.assertEqual((self.rec(w)["stage"], self.rec(w)["state"]), ("cut", "failed"))
        self.assertEqual(self.rec(w)["message"], "music: roughcut music-rank ended as no_brief")

    def test_a_failing_rank_command_fails_under_cut_with_a_music_message(self):
        self.take()
        self.brief()
        self.tools.music_rank = lambda edit: (2, "", "the shelf is missing\n")
        w = self.worker()
        w.once()
        rec = self.rec(w)
        self.assertEqual((rec["stage"], rec["state"]), ("cut", "failed"))
        self.assertEqual(rec["message"], "music: roughcut music-rank: the shelf is missing")

    def test_music_in_the_edl_without_a_usable_record_stops_publish(self):
        self.take()
        self.brief()
        real = self.tools.compile_music

        def broken(edit):
            cues = real(edit)
            doc = json.loads((edit / "music.json").read_text())
            doc["track"]["licence"] = "unknown"
            (edit / "music.json").write_text(json.dumps(doc))
            return cues
        self.tools.compile_music = broken
        w = self.worker()
        w.once()
        rec = self.rec(w)
        self.assertEqual((rec["stage"], rec["state"]), ("publish", "stopped"))
        self.assertIn("the music can't be recorded", rec["message"])
        self.assertFalse((self.root / "renders" / "ep01").exists())

    def test_an_unreadable_edl_with_a_brief_stops_publish(self):
        self.take()
        self.brief()
        w = self.worker()
        gate_check = w.leak_gate

        def then_break_the_edl(proj, *a, **kw):
            res = gate_check(proj, *a, **kw)
            (proj / "edit" / "edl.json").write_text("{half")
            return res
        w.leak_gate = then_break_the_edl
        w.once()
        rec = self.rec(w)
        self.assertEqual((rec["stage"], rec["state"]), ("publish", "stopped"))
        self.assertIn("edit/edl.json can't be read", rec["message"])
        self.assertFalse((self.root / "renders" / "ep01").exists())

    def test_a_stale_music_doc_with_an_edl_without_music_writes_nothing(self):
        self.take()
        self.worker().once()
        edit = self.edit("music.json")
        edit.write_text(json.dumps({"schema": mu.MUSIC_SCHEMA, "cues": [{"id": "intro"}]}))
        n = wk.Worker(self.cfg, run=self.tools, log=self.logs.append, clock=lambda: self.now[0])
        self.assertEqual(n.music_record("ep01", self.root / "projects" / "ep01", {"music": []},
                                        self.tmp), 0)
        self.assertFalse((self.tmp / "music.json").exists())


class RenderRecord(unittest.TestCase):
    def test_no_cue_is_no_record(self):
        self.assertIsNone(mu.render_record("ep01", None))
        self.assertIsNone(mu.render_record("ep01", {"schema": mu.MUSIC_SCHEMA, "pick": "none",
                                                    "track": None, "cues": []}))


class Config(unittest.TestCase):
    def test_music_lock_must_be_a_path(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [os.unlink(tmp / "w.json"), os.rmdir(tmp)])
        (tmp / "w.json").write_text(json.dumps({"music_lock": 3}))
        with self.assertRaises(ValueError):
            wk.load_config(tmp / "w.json")
        (tmp / "w.json").write_text(json.dumps({"music_lock": "/etc/jorah/music.lock"}))
        self.assertEqual(wk.load_config(tmp / "w.json")["music_lock"], "/etc/jorah/music.lock")


if __name__ == "__main__":
    unittest.main()
