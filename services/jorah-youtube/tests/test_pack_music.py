"""Music in the upload pack (ADR 0016): the render folder's music.json adds music.txt, the Creative
Commons credit and checklist lines; with no music.json the pack is byte for byte what it was."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from jorah_youtube import pack  # noqa: E402
from test_cli import JPEG, NOW, PNG, SRT  # noqa: E402

CC_SHA, AL_SHA = "c" * 64, "a" * 64
CREDIT = ("\"Easy Lemon\" Kevin MacLeod (incompetech.com)\n"
          "Licensed under Creative Commons: By Attribution 4.0 License\n"
          "http://creativecommons.org/licenses/by/4.0/")
CC_TRACK = {"sha256": CC_SHA, "title": "Easy Lemon", "artist": "Kevin MacLeod", "licence": "incompetech-cc-by-4",
            "source": "incompetech.com", "credit": CREDIT, "file": "incompetech-cc-by-4/calm/Easy Lemon - Kevin MacLeod.mp3"}
AL_TRACK = {"sha256": AL_SHA, "title": "Quiet Hours", "artist": "Some Band", "licence": "audio-library-no-attribution",
            "source": "YouTube Audio Library", "credit": None, "file": "audio-library-no-attribution/calm/Quiet Hours - Some Band.mp3"}

# Today's pack, recorded from the code before music existed (2026-12-03). pack.json lists the size and
# sha256 of every other file, so its hash pins all of them.
TODAY_DESC = ("How Jorah reads my calendar without seeing the text.\nCode: https://github.com/AdamHikl/jorah\n\n"
              "Chapters\n0:00 Intro\n0:45 The plugin\n5:10 Demo\n")
TODAY_PACK_JSON = "7d4defdc06a93b7e865ea515f90ab638474ad5a72af427d2421b3d9163eee438"
TODAY_CHECKLIST = "25bebad565cc2c3c89fbc53db919a4c1eab74459658544a5ad17ac1987b29544"
TODAY_MANIFEST_KEYS = ["v", "pack", "built", "render", "leak_gate", "caption_cues", "chapters", "files"]
TODAY_RESULT = {"status": "ok", "pack": "2026-11-28-jorah-reads-calendar",
                "files": ["captions.srt", "description.txt", "disclosure-checklist.md", "jorah-reads-calendar.mp4", "tags.txt",
                          "thumbnail-1.jpg", "thumbnail-2.png", "thumbnail-3.jpg", "titles.txt", "pack.json"],
                "caption_cues": 2, "chapters": 3,
                "video_sha256": "54b59b6f19dda653cbd8373e9f1cfe0e2f525c806f3ba6f25f8f79438d34beb3"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PackMusic(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.renders, self.outbox = root / "renders", root / "outbox"
        self.render = self.renders / "ep01-r3"
        self.render.mkdir(parents=True)
        self.outbox.mkdir()
        (self.render / "final.mp4").write_bytes(b"video bytes" * 1000)
        video_sha = sha(self.render / "final.mp4")
        (self.render / "captions.srt").write_text(SRT)
        for i, b in enumerate((JPEG, PNG, JPEG), 1):
            (self.render / f"thumb{i}.{'png' if b is PNG else 'jpg'}").write_bytes(b)
        (self.render / "gates.json").write_text(json.dumps(
            {"schema": "jorah-media/leak-gate@1", "status": "pass", "hits": [], "problems": [],
             "render": {"path": "/x/final.mp4", "sha256": video_sha, "duration_s": 1.0}}))

    def spec(self, **over):
        return {"v": 1, "render": "ep01-r3", "slug": "jorah-reads-calendar", "video": "final.mp4",
                "titles": ["I built an AI that reads my calendar", "Jorah: my own assistant", "What my AI knows about my day"],
                "description": "How Jorah reads my calendar without seeing the text.\nCode: https://github.com/AdamHikl/jorah",
                "chapters": [{"at": "0:00", "title": "Intro"}, {"at": "0:45", "title": "The plugin"}, {"at": "5:10", "title": "Demo"}],
                "tags": ["ai", "assistant", "openclaw"], "captions": "captions.srt",
                "thumbnails": ["thumb1.jpg", "thumb2.png", "thumb3.jpg"], **over}

    def music(self, tracks, **over):
        body = {"schema": "jorah-media/render-music@1", "take": "ep01", "edited": True, "tracks": tracks,
                "cues": [{"id": "intro", "track": t["sha256"], "start_s": 0.0, "end_s": 18.4} for t in tracks if isinstance(t, dict) and "sha256" in t],
                **over}
        (self.render / "music.json").write_text(json.dumps(body))

    def build(self, **over):
        return pack.build(self.spec(**over), self.renders, self.outbox, now=NOW)

    def refused(self, contains, **over):
        with self.assertRaises(pack.PackRefused) as e:
            self.build(**over)
        self.assertIn(contains, e.exception.reason)
        self.assertEqual([p.name for p in self.outbox.iterdir()], [])

    def assert_today(self, r):
        folder = self.outbox / r["pack"]
        self.assertEqual(r, TODAY_RESULT)
        self.assertEqual((folder / "description.txt").read_text(), TODAY_DESC)
        self.assertEqual(sha(folder / "disclosure-checklist.md"), TODAY_CHECKLIST)
        self.assertEqual(list(json.loads((folder / "pack.json").read_text())), TODAY_MANIFEST_KEYS)
        self.assertEqual(sha(folder / "pack.json"), TODAY_PACK_JSON)
        self.assertFalse((folder / "music.txt").exists())

    def test_no_music_file_gives_todays_pack(self):
        self.assert_today(self.build())

    def test_empty_tracks_list_adds_nothing(self):
        self.music([])
        self.assert_today(self.build())

    def test_no_attribution_track(self):
        self.music([AL_TRACK])
        r = self.build()
        folder = self.outbox / r["pack"]
        self.assertEqual(r["music"], 1)
        self.assertIn("music.txt", r["files"])
        self.assertEqual((folder / "description.txt").read_text(), TODAY_DESC)     # no credit needed
        text = (folder / "music.txt").read_text()
        for part in ("Title: Quiet Hours", "Artist: Some Band", "Licence: audio-library-no-attribution",
                     "Source: YouTube Audio Library", f"sha256: {AL_SHA}"):
            self.assertIn(part, text)
        check = (folder / "disclosure-checklist.md").read_text()
        self.assertTrue(check.endswith("- [ ] Music: 1 track(s), listed in music.txt. I listened to the start and the end.\n"))
        self.assertNotIn("Creative Commons", check)
        manifest = json.loads((folder / "pack.json").read_text())
        self.assertEqual(manifest["music"], [{"title": "Quiet Hours", "artist": "Some Band",
                                              "licence": "audio-library-no-attribution", "sha256": AL_SHA}])
        self.assertIn("music.txt", [f["name"] for f in manifest["files"]])

    def test_cc_by_track_adds_the_credit(self):
        self.music([CC_TRACK, AL_TRACK])
        r = self.build()
        folder = self.outbox / r["pack"]
        self.assertEqual(r["music"], 2)
        self.assertEqual((folder / "description.txt").read_text(),
                         TODAY_DESC + "\nMusic\n" + CREDIT + "\nEdited: trimmed, faded and mixed under narration.\n")
        check = (folder / "disclosure-checklist.md").read_text()
        self.assertIn("- [ ] Music: 2 track(s), listed in music.txt.", check)
        self.assertTrue(check.endswith("check Studio for a copyright claim within 5 days of uploading"
                                       " (a dispute filed in that time keeps the revenue held).\n"))
        text = (folder / "music.txt").read_text()
        self.assertEqual(text.count("sha256: "), 2)
        self.assertIn("Licence: incompetech-cc-by-4", text)
        manifest = json.loads((folder / "pack.json").read_text())
        self.assertEqual([m["sha256"] for m in manifest["music"]], [CC_SHA, AL_SHA])

    def test_refusals(self):
        (self.render / "music.json").write_text("not json")
        self.refused("can't be read")
        (self.render / "music.json").write_bytes(b"\xff\xfe")
        self.refused("can't be read")
        self.music([AL_TRACK], schema="jorah-media/render-music@2")
        self.refused("isn't a render music record")
        self.music("nope")
        self.refused("isn't a render music record")
        self.music([dict(AL_TRACK, licence="free-music-archive")])
        self.refused("unknown licence")
        self.music([{k: v for k, v in AL_TRACK.items() if k != "title"}])
        self.refused("malformed")
        self.music([dict(AL_TRACK, sha256="xyz")])
        self.refused("malformed")
        self.music([dict(AL_TRACK, title="Quiet\nHours")])
        self.refused("malformed")
        self.music([dict(AL_TRACK, source="somewhere")])
        self.refused("malformed")
        self.music([dict(AL_TRACK, credit="thanks")])
        self.refused("no-attribution track has a credit")
        self.music([AL_TRACK, AL_TRACK])
        self.refused("twice")
        bad_credits = (None, "", CREDIT.replace("\n", " "), CREDIT + "\nmore", CREDIT.replace("Easy Lemon", "Other"),
                       CREDIT.replace("creativecommons.org/licenses/by/4.0", "example.org"), CREDIT.replace("(", "<"),
                       "\"Easy Lemon\" Kevin MacLeod\n\nhttp://creativecommons.org/licenses/by/4.0/",
                       # the reviewer's case: wrong artist and no licence line, title and URL present
                       "\"Easy Lemon\" Someone Else (example.com)\nnothing\nhttps://creativecommons.org/licenses/by/4.0/",
                       CREDIT.replace("Kevin MacLeod", "Someone Else"),
                       CREDIT.replace("Licensed under Creative Commons: By Attribution 4.0 License", "Licensed"))
        for credit in bad_credits:
            self.music([dict(CC_TRACK, credit=credit)])
            self.refused("no valid credit")
        # Reasons are fixed: nothing from the file comes back.
        self.music([dict(CC_TRACK, credit="secret-token-123")])
        with self.assertRaises(pack.PackRefused) as e:
            self.build()
        self.assertNotIn("secret-token-123", e.exception.reason)

    def test_link_dir_and_size(self):
        other = self.renders / "elsewhere.json"
        self.music([AL_TRACK])
        os.rename(self.render / "music.json", other)
        (self.render / "music.json").symlink_to(other)
        self.refused("isn't a regular file")
        (self.render / "music.json").unlink()
        (self.render / "music.json").mkdir()
        self.refused("isn't a regular file")
        (self.render / "music.json").rmdir()
        (self.render / "music.json").write_text(json.dumps({"schema": "jorah-media/render-music@1", "pad": "x" * (256 * 1024)}))
        self.refused("256 KB")

    def test_byte_limit_includes_the_credit(self):
        credit_block = len(("\nMusic\n" + CREDIT + "\nEdited: trimmed, faded and mixed under narration.\n").encode())
        # A description that fits by itself but not with the credit.
        fill = 5000 - len(TODAY_DESC.encode()) + len(self.spec()["description"].encode()) - credit_block + 1
        desc = "y" * fill
        r = self.build(description=desc)                       # no music: fits
        self.assertNotIn("music", r)
        (self.outbox / r["pack"]).rename(self.outbox.parent / "moved")
        self.music([CC_TRACK])
        self.refused("5000 bytes", description=desc)
        self.music([AL_TRACK])                                 # no credit: fits again
        self.assertEqual(self.build(description=desc)["music"], 1)

    def render_json(self, music):
        body = {"schema": "jorah-media/render@1", "take": "ep01", "created_at": "2026-12-01T00:00:00Z"}
        if music is not None:
            body["music"] = music
        (self.render / "render.json").write_text(json.dumps(body))

    def test_render_json_music_claim(self):
        # render.json without a music key (every render without music): the pack is as today
        self.render_json(None)
        self.assert_today(self.build())
        for p in self.outbox.iterdir():
            p.rename(self.outbox.parent / ("moved-" + p.name))
        # render.json says music, music.json is gone: refused, not packed without the credit
        self.render_json({"cues": 2, "record": "music.json", "sha256": "d" * 64})
        self.refused("music.json is missing")
        # music.json changed after the render
        self.music([CC_TRACK])
        self.refused("changed after the render")
        self.render_json({"cues": 2})
        self.refused("record is malformed")
        # the record the worker wrote: packed
        self.render_json({"cues": 1, "record": "music.json", "sha256": sha(self.render / "music.json")})
        self.assertEqual(self.build()["music"], 1)

    def test_an_unreadable_render_json_is_refused_not_taken_as_no_music(self):
        # Even with music.json gone too: unknown is never "no music" (the CC credit would be lost).
        rj = self.render / "render.json"
        rj.write_text("{half")
        self.refused("render.json can't be read")
        rj.write_bytes(b"\xff\xfe")
        self.refused("render.json can't be read")
        rj.write_text(json.dumps({"schema": "jorah-media/render@1", "pad": "x" * (256 * 1024)}))
        self.refused("render.json is over 256 KB")
        rj.unlink()
        rj.mkdir()
        self.refused("render.json isn't a regular file")
        rj.rmdir()
        other = self.renders / "elsewhere-render.json"
        other.write_text(json.dumps({"schema": "jorah-media/render@1"}))
        rj.symlink_to(other)
        self.refused("render.json isn't a regular file")
        rj.unlink()
        self.assert_today(self.build())                        # missing: says nothing, as before music

    def test_credit_text_is_leak_checked(self):
        track = dict(CC_TRACK, title="Ping 10.0.0.1",
                     credit=CREDIT.replace("Easy Lemon", "Ping 10.0.0.1"))
        self.music([track])
        self.refused("an IP address")


if __name__ == "__main__":
    unittest.main()
