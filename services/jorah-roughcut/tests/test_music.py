"""Tests for jorah_roughcut.music (ADR 0016 sections 5 to 7)."""
import builtins
import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import world  # noqa: F401  (puts the service on sys.path)

from jorah_roughcut import music

TODAY = "2026-12-05"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def record(rel: str, data: bytes, **over) -> dict:
    lic, mood_dir, name = rel.split("/")
    title, artist = os.path.splitext(name)[0].rsplit(" - ", 1)
    rec = {
        "sha256": sha(data), "file": rel, "licence": lic, "mood": music.mood_slug(mood_dir),
        "title": title, "artist": artist, "source": music.SOURCES[lic], "added": TODAY,
        "credit": music.credit_for(lic, title, artist),
    }
    rec.update(over)
    return rec


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="music-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.shelf = self.tmp / "music"
        self.shelf.mkdir()

    def put(self, rel: str, data: bytes = b"audio") -> Path:
        p = self.shelf / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p


class ScanTests(Tmp):
    def test_good_tracks_become_records(self):
        self.put("incompetech-cc-by-4/Calm/Title - Kevin MacLeod.mp3", b"one")
        self.put("audio-library-no-attribution/bright/Song - Band - Name.WAV", b"two")
        doc = music.scan(self.shelf, TODAY)
        self.assertEqual(doc["schema"], music.SCHEMA_SCAN)
        self.assertEqual(doc["scanned_at"], TODAY)
        self.assertEqual(doc["refused"], [])
        self.assertEqual([t["file"] for t in doc["tracks"]], sorted(t["file"] for t in doc["tracks"]))
        al, inc = doc["tracks"]
        self.assertEqual(al["title"], "Song - Band")
        self.assertEqual(al["artist"], "Name")
        self.assertIsNone(al["credit"])
        self.assertEqual(al["source"], "YouTube Audio Library")
        self.assertEqual(inc["mood"], "calm")
        self.assertEqual(inc["sha256"], sha(b"one"))
        self.assertEqual(inc["added"], TODAY)
        self.assertEqual(inc["source"], "incompetech.com")
        self.assertEqual(
            inc["credit"],
            "\"Title\" Kevin MacLeod (incompetech.com)\nLicensed under Creative Commons: "
            "By Attribution 4.0 License\nhttp://creativecommons.org/licenses/by/4.0/",
        )

    def test_every_refusal_reason(self):
        self.put("other-licence/calm/A - B.mp3")
        self.put("incompetech-cc-by-4/Bad_Mood!/A - B.mp3")
        os.mkfifo(self._fifo())
        target = self.put("audio-library-no-attribution/calm/Real - One.mp3", b"real")
        os.symlink(target, self.shelf / "audio-library-no-attribution" / "calm" / "Link - One.mp3")
        self.put("audio-library-no-attribution/calm/Notes - X.txt")
        self.put("audio-library-no-attribution/calm/NoDash.mp3", b"nd")
        self.put("audio-library-no-attribution/calm/ - Artist.mp3", b"empty title")
        self.put("audio-library-no-attribution/calm/Same - Copy.mp3", b"real")
        self.put("audio-library-no-attribution/calm/deeper/A - B.mp3")
        self.put("audio-library-no-attribution/loose.mp3")
        doc = music.scan(self.shelf, TODAY)
        reasons = {r["file"]: r["reason"] for r in doc["refused"]}
        self.assertEqual(reasons["other-licence"], "unknown licence folder")
        self.assertEqual(reasons["incompetech-cc-by-4/Bad_Mood!"], "bad mood folder")
        self.assertEqual(reasons["audio-library-no-attribution/calm/Pipe - X.mp3"], "not a regular file")
        self.assertEqual(reasons["audio-library-no-attribution/calm/Link - One.mp3"], "a link")
        self.assertEqual(reasons["audio-library-no-attribution/calm/Notes - X.txt"], "unsupported file type")
        self.assertEqual(reasons["audio-library-no-attribution/calm/NoDash.mp3"], 'name is not "Title - Artist"')
        self.assertEqual(reasons["audio-library-no-attribution/calm/ - Artist.mp3"], 'name is not "Title - Artist"')
        # "Real - One" sorts before "Same - Copy", so the copy is the duplicate.
        self.assertEqual(reasons["audio-library-no-attribution/calm/Same - Copy.mp3"], "duplicate of another track")
        self.assertEqual(reasons["audio-library-no-attribution/calm/deeper"], "too deep or too shallow")
        self.assertEqual(reasons["audio-library-no-attribution/loose.mp3"], "too deep or too shallow")
        self.assertEqual([t["file"] for t in doc["tracks"]], ["audio-library-no-attribution/calm/Real - One.mp3"])
        self.assertEqual(set(reasons.values()), {
            "unknown licence folder", "bad mood folder", "not a regular file", "a link",
            "unsupported file type", 'name is not "Title - Artist"', "duplicate of another track",
            "too deep or too shallow",
        })

    def _fifo(self):
        d = self.shelf / "audio-library-no-attribution" / "calm"
        d.mkdir(parents=True, exist_ok=True)
        return d / "Pipe - X.mp3"

    def test_linked_folders_are_refused_not_followed(self):
        real = self.tmp / "elsewhere" / "calm"
        real.mkdir(parents=True)
        (real / "A - B.mp3").write_bytes(b"x")
        os.symlink(self.tmp / "elsewhere", self.shelf / "incompetech-cc-by-4")
        (self.shelf / "audio-library-no-attribution").mkdir()
        os.symlink(real, self.shelf / "audio-library-no-attribution" / "calm")
        doc = music.scan(self.shelf, TODAY)
        self.assertEqual(doc["tracks"], [])
        self.assertEqual({r["reason"] for r in doc["refused"]}, {"a link"})

    def test_long_paths_are_cut_and_scan_is_pure(self):
        name = "T" * 150 + " - " + "A" * 50 + ".mp3"
        self.put(f"audio-library-no-attribution/calm/{name}")
        a = music.scan(self.shelf, TODAY)
        self.assertEqual(len(a["refused"][0]["file"]), 200)
        self.assertEqual(a, music.scan(self.shelf, TODAY))

    def test_missing_folder_is_empty(self):
        doc = music.scan(self.tmp / "nope", TODAY)
        self.assertEqual((doc["tracks"], doc["refused"]), ([], []))

    def test_linked_root_is_refused_like_track_path(self):
        self.put("incompetech-cc-by-4/calm/Title - Kevin MacLeod.mp3", b"one")
        link = self.tmp / "linked-music"
        os.symlink(self.shelf, link)
        doc = music.scan(link, TODAY)
        self.assertEqual(doc["tracks"], [])
        self.assertEqual(doc["refused"], [{"file": ".", "reason": "a link"}])

    def test_dot_files_are_skipped(self):
        self.put("incompetech-cc-by-4/calm/Title - Kevin MacLeod.mp3", b"one")
        self.put("incompetech-cc-by-4/calm/._Title - Kevin MacLeod.mp3", b"appledouble")
        self.put("incompetech-cc-by-4/calm/.DS_Store", b"ds")
        self.put("incompetech-cc-by-4/.DS_Store", b"ds")
        (self.shelf / ".hidden").mkdir()
        doc = music.scan(self.shelf, TODAY)
        self.assertEqual([t["title"] for t in doc["tracks"]], ["Title"])
        self.assertEqual(doc["refused"], [])
        self.assertEqual(music._shelf_files(self.shelf), ["incompetech-cc-by-4/calm/Title - Kevin MacLeod.mp3"])

    def test_angle_brackets_are_refused_as_the_pack_does(self):
        self.put("audio-library-no-attribution/calm/Love <3 - Kevin MacLeod.mp3", b"one")
        self.put("incompetech-cc-by-4/calm/A>B - Kevin MacLeod.mp3", b"two")
        doc = music.scan(self.shelf, TODAY)
        self.assertEqual(doc["tracks"], [])
        self.assertEqual({r["reason"] for r in doc["refused"]}, {'name is not "Title - Artist"'})


class LockTests(Tmp):
    def write_lock(self, tracks, schema=music.SCHEMA_LOCK) -> Path:
        p = self.tmp / "music.lock"
        p.write_text(json.dumps({"schema": schema, "tracks": tracks}), encoding="utf-8")
        return p

    def good(self, **over):
        return record("incompetech-cc-by-4/calm/Title - Kevin MacLeod.mp3", b"one", **over)

    def test_none_and_missing_are_empty(self):
        self.assertEqual(music.load_lock(None), {})
        self.assertEqual(music.load_lock(self.tmp / "missing.lock"), {})

    def test_valid_lock_and_scan_output_load(self):
        self.put("incompetech-cc-by-4/calm/Title - Kevin MacLeod.mp3", b"one")
        self.put("audio-library-no-attribution/Deep Focus/Song - Band.mp3", b"two")
        scanned = music.scan(self.shelf, TODAY)
        lock = music.load_lock(self.write_lock(scanned["tracks"]))
        self.assertEqual(set(lock), {sha(b"one"), sha(b"two")})
        self.assertEqual(lock[sha(b"two")]["mood"], "deep-focus")

    def test_optional_approver_is_allowed(self):
        lock = music.load_lock(self.write_lock([self.good(approver="Adam")]))
        self.assertEqual(lock[sha(b"one")]["approver"], "Adam")

    def test_malformed_locks_refuse(self):
        cases = {
            "wrong schema": (self.write_lock([], schema="x"), None),
            "bad licence": ([self.good(licence="cc-by-nc")], None),
            "credit missing": ([self.good(credit=None)], None),
            "credit edited": ([self.good(credit="Kevin")], None),
            "audio library with a credit": (
                [record("audio-library-no-attribution/calm/A - B.mp3", b"x", credit="A by B")], None),
            "bad source": ([self.good(source="somewhere")], None),
            "bad sha": ([self.good(sha256="ABC")], None),
            "dotdot": ([self.good(file="incompetech-cc-by-4/../calm/T - K.mp3")], None),
            "absolute": ([self.good(file="/incompetech-cc-by-4/calm/T - K.mp3")], None),
            "folder not licence": ([self.good(file="audio-library-no-attribution/calm/T - K.mp3")], None),
            "unknown key": ([self.good(extra=1)], None),
            "missing key": ([{k: v for k, v in self.good().items() if k != "added"}], None),
            "title type": ([self.good(title=5)], None),
            "angle bracket in title": ([record("audio-library-no-attribution/calm/Love <3 - B.mp3", b"x")], None),
            "angle bracket in artist": ([record("audio-library-no-attribution/calm/A - B>C.mp3", b"x")], None),
            "duplicate": ([self.good(), self.good()], None),
            "not a dict": (["x"], None),
        }
        for name, (tracks, _) in cases.items():
            with self.subTest(name):
                path = tracks if isinstance(tracks, Path) else self.write_lock(tracks)
                with self.assertRaises(music.MusicError):
                    music.load_lock(path)

    def test_bad_json_and_link_refuse_without_echo(self):
        p = self.tmp / "music.lock"
        p.write_text("{secret contents", encoding="utf-8")
        with self.assertRaises(music.MusicError) as cm:
            music.load_lock(p)
        self.assertNotIn("secret", str(cm.exception))
        real = self.write_lock([self.good()])
        link = self.tmp / "link.lock"
        os.symlink(real, link)
        with self.assertRaises(music.MusicError):
            music.load_lock(link)


class BriefTests(unittest.TestCase):
    BASE = {"schema": music.SCHEMA_BRIEF, "mood": "calm", "energy": 2}

    def test_defaults_filled(self):
        b = music.check_brief(dict(self.BASE))
        self.assertEqual(b["intro_max_s"], 20)
        self.assertEqual(b["outro"], {"last_s": 15})
        self.assertEqual(b["pick"], 1)
        self.assertEqual(b["avoid"], [])
        self.assertNotIn("author", b)

    def test_full_checked_brief_kept(self):
        obj = dict(self.BASE, intro_max_s=0, outro={"chapter": 4}, author="build", pick="none",
                   avoid=["a" * 64])
        b = music.check_brief(obj)
        self.assertEqual(b, dict(obj))
        for outro in ("none", {"phrase": "p0123"}, {"last_s": 3}, {"last_s": 60.0}, {"chapter": 2}):
            self.assertEqual(music.check_brief(dict(self.BASE, outro=outro))["outro"], outro)

    def test_trailing_newline_and_other_digits_refused(self):
        for bad in (dict(self.BASE, mood="calm\n"), dict(self.BASE, outro={"phrase": "p0001\n"}),
                    dict(self.BASE, outro={"phrase": "p\u0661\u0662\u0663\u0664"})):
            with self.subTest(bad=bad), self.assertRaises(music.MusicError):
                music.check_brief(bad)
        self.assertIsNone(music.SHA_RE.match("a" * 64 + "\n"))
        self.assertIsNone(music.DATE_RE.match("2026-12-05\n"))

    def test_bad_briefs(self):
        bad = [
            "not a dict",
            {"mood": "calm", "energy": 2},
            dict(BriefTests.BASE, schema="jorah-video/music-brief@2"),
            dict(BriefTests.BASE, other=1),
            dict(BriefTests.BASE, mood="Calm Mood"),
            dict(BriefTests.BASE, mood=""),
            dict(BriefTests.BASE, energy=0),
            dict(BriefTests.BASE, energy=6),
            dict(BriefTests.BASE, energy=2.0),
            dict(BriefTests.BASE, energy=True),
            dict(BriefTests.BASE, intro_max_s=61),
            dict(BriefTests.BASE, intro_max_s=-1),
            dict(BriefTests.BASE, intro_max_s=float("nan")),
            dict(BriefTests.BASE, intro_max_s="20"),
            dict(BriefTests.BASE, outro={"chapter": 1}),
            dict(BriefTests.BASE, outro={"chapter": 2.0}),
            dict(BriefTests.BASE, outro={"phrase": "x1"}),
            dict(BriefTests.BASE, outro={"last_s": 2}),
            dict(BriefTests.BASE, outro={"last_s": 61}),
            dict(BriefTests.BASE, outro={"last_s": 5, "chapter": 2}),
            dict(BriefTests.BASE, outro="end"),
            dict(BriefTests.BASE, author="x" * 41),
            dict(BriefTests.BASE, author=3),
            dict(BriefTests.BASE, pick=0),
            dict(BriefTests.BASE, pick=6),
            dict(BriefTests.BASE, pick="2"),
            dict(BriefTests.BASE, avoid="abc"),
            dict(BriefTests.BASE, avoid=["abc"]),
        ]
        for obj in bad:
            with self.subTest(obj=obj):
                with self.assertRaises(music.MusicError):
                    music.check_brief(obj)


class TrackPathTests(Tmp):
    def test_resolves_a_regular_file(self):
        p = self.put("audio-library-no-attribution/calm/A - B.mp3")
        self.assertEqual(music.track_path(self.shelf, {"file": "audio-library-no-attribution/calm/A - B.mp3"}), p)

    def test_escapes_refused(self):
        outside = self.tmp / "outside.mp3"
        outside.write_bytes(b"x")
        self.put("audio-library-no-attribution/calm/Real - One.mp3")
        os.symlink(outside, self.shelf / "audio-library-no-attribution" / "calm" / "Link - One.mp3")
        real_mood = self.tmp / "realmood"
        real_mood.mkdir()
        (real_mood / "A - B.mp3").write_bytes(b"x")
        os.symlink(real_mood, self.shelf / "audio-library-no-attribution" / "linked")
        (self.shelf / "audio-library-no-attribution" / "calm" / "Dir - X.mp3").mkdir()
        for rel in (
            "audio-library-no-attribution/../../outside.mp3",
            "/etc/passwd",
            "audio-library-no-attribution/calm/Link - One.mp3",
            "audio-library-no-attribution/linked/A - B.mp3",
            "audio-library-no-attribution/calm/Missing - X.mp3",
            "audio-library-no-attribution/calm/Dir - X.mp3",
            "audio-library-no-attribution//calm/Real - One.mp3",
            "audio-library-no-attribution\\calm\\Real - One.mp3",
            "",
            None,
        ):
            with self.subTest(rel=rel):
                with self.assertRaises(music.MusicError):
                    music.track_path(self.shelf, {"file": rel})

    def test_linked_music_root_refused(self):
        self.put("audio-library-no-attribution/calm/A - B.mp3")
        link = self.tmp / "shelf-link"
        os.symlink(self.shelf, link)
        with self.assertRaises(music.MusicError):
            music.track_path(link, {"file": "audio-library-no-attribution/calm/A - B.mp3"})


LOUDNORM_STDERR = (
    "Input #0, mp3\n  Duration: 00:03:01.30, start: 0.0\n[Parsed_loudnorm_0 @ 0x1]\n"
    '{\n "input_i" : "-15.20",\n "input_tp" : "-1.00",\n "input_lra" : "6.10",\n'
    ' "input_thresh" : "-25.4",\n "output_i" : "-14.0",\n "target_offset" : "0.1"\n}\n'
)


class FakeRun:
    """Answers the loudnorm run and writes the 16 kHz WAV the transcriber reads."""

    def __init__(self, stderr=LOUDNORM_STDERR, code=0):
        self.cmds = []
        self.stderr = stderr
        self.code = code

    def __call__(self, cmd, **kw):
        self.cmds.append(list(cmd))
        if any("loudnorm" in c for c in cmd):
            return subprocess.CompletedProcess(cmd, self.code, b"", self.stderr.encode("utf-8"))
        if cmd[-1].endswith(".wav"):
            Path(cmd[-1]).write_bytes(b"RIFF")
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        return subprocess.CompletedProcess(cmd, 1, b"", b"unexpected")


class FakeWhisper:
    name = "fake"

    def __init__(self, words=None, fail=False):
        self.words = words or []
        self.fail = fail
        self.calls = []

    def transcribe(self, audio_path, language=None):
        self.calls.append((Path(audio_path), language))
        if self.fail:
            raise RuntimeError("model broke")
        return {"language": "en", "words": self.words}


def words(n, prob=0.9, text="hello"):
    return [{"text": text, "start": i, "end": i + 0.5, "prob": prob} for i in range(n)]


def clicks(seconds=4.0, rate=11025, per_s=2):
    """Quiet noise with sharp clicks: a known onset rate."""
    import random

    rnd = random.Random(7)
    n = int(seconds * rate)
    s = [int(rnd.uniform(-30, 30)) for _ in range(n)]
    step = rate // per_s
    for start in range(step // 2, n, step):
        for j in range(200):
            if start + j < n:
                s[start + j] = int(20000 * math.sin(j * 2.1) * (1 - j / 200))
    return s


class MeasureTests(Tmp):
    SHA = "b" * 64

    def setUp(self):
        super().setUp()
        self.track = self.put("audio-library-no-attribution/calm/A - B.mp3")
        self.cache = self.tmp / "state" / "music-tracks"
        self.decoded = (clicks(), 11025)

    def decoder(self, path):
        return self.decoded

    def measure(self, run=None, transcriber=None, decoder="default"):
        return music.measure_track(
            self.track, self.SHA, run=run or FakeRun(), ffmpeg="ffmpeg", transcriber=transcriber,
            cache_dir=self.cache, decoder=self.decoder if decoder == "default" else decoder,
        )

    def test_full_measure_and_cache(self):
        run = FakeRun()
        t = FakeWhisper(words=words(3))
        doc = self.measure(run, t)
        self.assertEqual(doc["schema"], music.SCHEMA_TRACK)
        self.assertEqual(doc["sha256"], self.SHA)
        self.assertEqual(doc["loudness_i"], -15.2)
        self.assertEqual(doc["lra"], 6.1)
        self.assertEqual(doc["true_peak"], -1.0)
        self.assertAlmostEqual(doc["duration_s"], 4.0, places=2)
        self.assertEqual(doc["vocal_words"], 3)
        self.assertIs(doc["vocals"], False)
        self.assertIsNotNone(doc["onsets_per_s"])
        self.assertTrue(1.0 <= doc["onsets_per_s"] <= 3.0, doc["onsets_per_s"])
        self.assertTrue(0.0 < doc["treble_share"] < 1.0)
        self.assertEqual(t.calls[0][1], None)
        loud = run.cmds[0]
        self.assertIn("loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", loud)
        self.assertEqual(loud[-4:], ["-vn", "-f", "null", "-"])
        self.assertEqual(json.loads((self.cache / f"{self.SHA}.json").read_text()), doc)
        self.assertEqual([p.name for p in self.cache.iterdir()], [f"{self.SHA}.json"])
        run2 = FakeRun()
        self.assertEqual(self.measure(run2, FakeWhisper(words=words(50))), doc)
        self.assertEqual(run2.cmds, [])

    def test_vocal_word_rules(self):
        ws = words(10) + words(5, prob=0.5) + words(5, text="a") + words(5, text="?!")
        doc = self.measure(transcriber=FakeWhisper(words=ws))
        self.assertEqual(doc["vocal_words"], 10)
        self.assertIs(doc["vocals"], True)

    def test_exactly_the_limit_is_not_vocals(self):
        doc = self.measure(transcriber=FakeWhisper(words=words(music.VOCAL_WORDS_MAX)))
        self.assertIs(doc["vocals"], False)

    def test_no_or_failing_transcriber_is_unknown_and_remeasured_later(self):
        doc = self.measure(transcriber=FakeWhisper(fail=True))
        self.assertIsNone(doc["vocals"])
        self.assertIsNone(doc["vocal_words"])
        self.assertEqual(self.measure(transcriber=None)["vocals"], None)
        run = FakeRun()
        again = self.measure(run, FakeWhisper(words=words(1)))
        self.assertIs(again["vocals"], False)
        self.assertFalse(any("loudnorm" in c for cmd in run.cmds for c in cmd))
        self.assertIs(json.loads((self.cache / f"{self.SHA}.json").read_text())["vocals"], False)

    def test_failed_measurement_is_measured_again(self):
        first = self.measure(FakeRun(stderr="", code=1), FakeWhisper(), decoder=lambda p: None)
        self.assertIsNone(first["loudness_i"])
        self.assertIsNone(first["duration_s"])
        run = FakeRun()
        again = self.measure(run, FakeWhisper())
        self.assertEqual(again["loudness_i"], -15.2)
        self.assertAlmostEqual(again["duration_s"], 4.0, places=2)
        self.assertTrue(any("loudnorm" in c for cmd in run.cmds for c in cmd))

    def test_bad_cache_is_rebuilt(self):
        self.cache.mkdir(parents=True)
        for bad in ({"schema": "x"}, {"schema": music.SCHEMA_TRACK, "sha256": "c" * 64}, "not json"):
            with self.subTest(bad=bad):
                (self.cache / f"{self.SHA}.json").write_text(
                    bad if isinstance(bad, str) else json.dumps(bad), encoding="utf-8")
                run = FakeRun()
                doc = self.measure(run, FakeWhisper())
                self.assertEqual(doc["loudness_i"], -15.2)
                self.assertTrue(run.cmds)
                (self.cache / f"{self.SHA}.json").unlink()

    def test_cache_with_wrong_types_is_rebuilt(self):
        self.measure(FakeRun(), FakeWhisper())
        good = json.loads((self.cache / f"{self.SHA}.json").read_text(encoding="utf-8"))
        bads = (dict(good, duration_s="100"), dict(good, loudness_i="-15"), dict(good, lra=True),
                dict(good, vocal_words=1.5e400), dict(good, vocals=False, vocal_words=10),
                dict(good, vocals=True, vocal_words=0))
        for bad in bads:
            with self.subTest(bad=bad):
                (self.cache / f"{self.SHA}.json").write_text(json.dumps(bad), encoding="utf-8")
                run = FakeRun()
                doc = self.measure(run, FakeWhisper())
                self.assertTrue(run.cmds)                       # measured again, not trusted
                self.assertEqual(doc["loudness_i"], -15.2)
        run = FakeRun()
        self.measure(run, FakeWhisper())                        # the rebuilt cache is used
        self.assertFalse(run.cmds)

    def test_failures_are_null(self):
        doc = self.measure(FakeRun(stderr="no json here", code=1), FakeWhisper(), decoder=lambda p: None)
        for k in ("loudness_i", "lra", "true_peak", "duration_s", "onsets_per_s", "treble_share"):
            self.assertIsNone(doc[k], k)

    def test_duration_from_ffmpeg_when_decode_fails(self):
        doc = self.measure(decoder=lambda p: None)
        self.assertEqual(doc["duration_s"], 181.3)
        self.assertIsNone(doc["onsets_per_s"])

    def test_inf_loudness_is_null(self):
        stderr = LOUDNORM_STDERR.replace('"-15.20"', '"-inf"')
        self.assertIsNone(self.measure(FakeRun(stderr=stderr))["loudness_i"])

    def test_numpy_missing_gives_null_busyness(self):
        real_import = builtins.__import__

        def no_numpy(name, *a, **kw):
            if name == "numpy" or name.startswith("numpy."):
                raise ImportError("no numpy")
            return real_import(name, *a, **kw)

        with mock.patch.object(builtins, "__import__", side_effect=no_numpy):
            doc = self.measure()
        self.assertIsNone(doc["onsets_per_s"])
        self.assertIsNone(doc["treble_share"])
        self.assertAlmostEqual(doc["duration_s"], 4.0, places=2)

    def test_default_decoder_uses_ffmpeg_at_11025(self):
        run = FakeRun()
        self.measure(run, decoder=None)
        dec = [c for c in run.cmds if "s16le" in c]
        self.assertEqual(len(dec), 1)
        self.assertIn("11025", dec[0])

    def test_bad_sha_refused(self):
        with self.assertRaises(music.MusicError):
            music.measure_track(self.track, "../x", run=FakeRun(), ffmpeg="ffmpeg", transcriber=None,
                                cache_dir=self.cache, decoder=self.decoder)


def tdoc(duration=120.0, loud=-15.0, vocals=False, onsets=1.0, treble=0.2):
    return {"schema": music.SCHEMA_TRACK, "duration_s": duration, "loudness_i": loud, "lra": 5.0,
            "true_peak": -1.0, "vocal_words": 0, "vocals": vocals, "onsets_per_s": onsets,
            "treble_share": treble}


class RankTests(Tmp):
    def shelf_track(self, rel, data, doc):
        self.put(rel, data)
        rec = record(rel, data)
        self.docs[rec["sha256"]] = doc
        return rec

    def setUp(self):
        super().setUp()
        self.docs = {}

    def measure(self, path, sha256):
        doc = self.docs[sha256]
        if isinstance(doc, Exception):
            raise doc
        return dict(doc, sha256=sha256)

    def brief(self, **over):
        return music.check_brief(dict({"schema": music.SCHEMA_BRIEF, "mood": "calm", "energy": 2}, **over))

    def test_each_rejection_counted(self):
        good = self.shelf_track("audio-library-no-attribution/calm/Good - A.mp3", b"good", tdoc())
        recs = [good]
        recs.append(self.shelf_track("audio-library-no-attribution/calm/Voc - A.mp3", b"voc", tdoc(vocals=True)))
        recs.append(self.shelf_track("audio-library-no-attribution/calm/Unk - A.mp3", b"unk", tdoc(vocals=None)))
        recs.append(self.shelf_track("audio-library-no-attribution/calm/Loud - A.mp3", b"loud", tdoc(loud=None)))
        recs.append(self.shelf_track("audio-library-no-attribution/calm/Dur - A.mp3", b"dur", tdoc(duration=None)))
        recs.append(self.shelf_track("audio-library-no-attribution/calm/Err - A.mp3", b"err", RuntimeError("x")))
        recs.append(self.shelf_track("audio-library-no-attribution/calm/Short - A.mp3", b"short", tdoc(duration=29.9)))
        recent = self.shelf_track("audio-library-no-attribution/calm/Recent - A.mp3", b"recent", tdoc())
        recs.append(recent)
        gone = record("audio-library-no-attribution/calm/Gone - A.mp3", b"gone")
        recs.append(gone)
        changed = self.shelf_track("audio-library-no-attribution/calm/Changed - A.mp3", b"before", tdoc())
        (self.shelf / changed["file"]).write_bytes(b"after")
        recs.append(changed)
        self.put("audio-library-no-attribution/calm/Stray - A.mp3", b"stray")
        self.put("audio-library-no-attribution/calm/notes.txt", b"not audio")
        lock = {r["sha256"]: r for r in recs}
        out = music.rank(self.brief(avoid=[recent["sha256"]]), lock, self.shelf, self.measure)
        self.assertEqual(out["schema"], music.SCHEMA_CANDIDATES)
        self.assertEqual(out["rejected"], {
            "no_record": 1, "missing_file": 1, "hash_mismatch": 1, "vocals": 1, "vocals_unknown": 1,
            "unmeasured": 3, "too_short": 1, "recent": 1,
        })
        self.assertEqual([c["sha256"] for c in out["candidates"]], [good["sha256"]])
        c = out["candidates"][0]
        self.assertEqual(c["rank"], 1)
        self.assertEqual(c["energy"], 3)
        self.assertEqual(c["reason"], "mood calm matches; energy 3, asked 2")
        self.assertEqual(out["shelf"], {"tracks": 10, "moods": {"calm": 10}})
        self.assertEqual(out["brief"], {"mood": "calm", "energy": 2})
        self.assertEqual(set(c), {"rank", "sha256", "file", "title", "artist", "licence", "mood", "energy",
                                  "duration_s", "loudness_i", "lra", "true_peak", "reason"})

    def test_energy_spread_and_order(self):
        for i in range(6):
            self.shelf_track(f"audio-library-no-attribution/calm/T{i} - A.mp3", f"t{i}".encode(),
                             tdoc(onsets=float(i), treble=0.1 * i))
        lock = {}
        for p in sorted((self.shelf / "audio-library-no-attribution" / "calm").iterdir()):
            rec = record(f"audio-library-no-attribution/calm/{p.name}", p.read_bytes())
            lock[rec["sha256"]] = rec
        out = music.rank(self.brief(energy=1), lock, self.shelf, self.measure)
        got = [(c["title"], c["energy"]) for c in out["candidates"]]
        self.assertEqual(len(got), 5)
        # energies 1 + round(4 * pos / 5): 1, 2, 3, 3, 4, 5
        self.assertEqual(got, [("T0", 1), ("T1", 2), ("T2", 3), ("T3", 3), ("T4", 4)])
        self.assertEqual([c["rank"] for c in out["candidates"]], [1, 2, 3, 4, 5])

    def test_mood_first_then_energy_then_title(self):
        a = self.shelf_track("incompetech-cc-by-4/bright/Zed - Kevin MacLeod.mp3", b"a", tdoc(onsets=0.0, treble=0.0))
        b = self.shelf_track("audio-library-no-attribution/calm/Beta - X.mp3", b"b", tdoc(onsets=9.0, treble=0.9))
        c = self.shelf_track("audio-library-no-attribution/calm/Alpha - X.mp3", b"c", tdoc(onsets=9.0, treble=0.9))
        lock = {r["sha256"]: r for r in (a, b, c)}
        out = music.rank(self.brief(energy=1), lock, self.shelf, self.measure)
        self.assertEqual([x["title"] for x in out["candidates"]], ["Alpha", "Beta", "Zed"])
        self.assertEqual(out["candidates"][2]["reason"], "mood bright, asked calm; energy 1, asked 1")
        self.assertEqual(out["shelf"]["moods"], {"bright": 1, "calm": 2})

    def test_null_busyness_sits_in_the_middle(self):
        recs = [
            self.shelf_track("audio-library-no-attribution/calm/Low - X.mp3", b"l", tdoc(onsets=0.0, treble=0.0)),
            self.shelf_track("audio-library-no-attribution/calm/Mid - X.mp3", b"m", tdoc(onsets=None, treble=None)),
            self.shelf_track("audio-library-no-attribution/calm/High - X.mp3", b"h", tdoc(onsets=5.0, treble=0.9)),
        ]
        out = music.rank(self.brief(), {r["sha256"]: r for r in recs}, self.shelf, self.measure)
        energy = {c["title"]: c["energy"] for c in out["candidates"]}
        self.assertEqual(energy, {"Low": 1, "Mid": 3, "High": 5})

    def test_empty_shelf(self):
        out = music.rank(self.brief(), {}, self.shelf, self.measure)
        self.assertEqual(out["candidates"], [])
        self.assertEqual(out["shelf"], {"tracks": 0, "moods": {}})


def cands(n=2, duration=181.3, licence="audio-library-no-attribution"):
    out = []
    for i in range(n):
        artist = "Kevin MacLeod" if licence == "incompetech-cc-by-4" else "Band"
        out.append({"rank": i + 1, "sha256": f"{i:x}" * 64, "file": f"{licence}/calm/T{i} - {artist}.mp3",
                    "title": f"T{i}", "artist": artist, "licence": licence, "mood": "calm",
                    "energy": 2, "duration_s": duration, "loudness_i": -15.2, "lra": 6.1,
                    "true_peak": -1.0, "reason": "mood calm matches; energy 2, asked 2"})
    return {"schema": music.SCHEMA_CANDIDATES, "candidates": out}


def edl(total=492.0, chapters=(0.0, 18.4, 200.0, 462.0)):
    return {"computed_seconds": total, "chapters": [{"title": f"c{i}", "at": a} for i, a in enumerate(chapters)],
            "music": []}


class BuildMusicTests(unittest.TestCase):
    def brief(self, **over):
        return music.check_brief(dict({"schema": music.SCHEMA_BRIEF, "mood": "calm", "energy": 2}, **over))

    def test_contract_example(self):
        doc = music.build_music(edl(), self.brief(outro={"chapter": 4}), cands(4))
        self.assertEqual(doc["schema"], music.SCHEMA_MUSIC)
        self.assertEqual(doc["pick"], 1)
        self.assertEqual(doc["cues"], [
            {"id": "intro", "start_s": 0.0, "end_s": 18.4, "track_in_s": 0.0, "fade_in_s": 1.0,
             "fade_out_s": 3.0, "anchor": {"chapter": 2}},
            {"id": "outro", "start_s": 462.0, "end_s": 492.0, "track_in_s": 0.0, "fade_in_s": 2.0,
             "fade_out_s": 3.0, "anchor": {"chapter": 4}},
        ])
        self.assertEqual(doc["reason"], "rank 1 of 4: mood calm matches; energy 2, asked 2")
        self.assertEqual(doc["track"]["source"], "YouTube Audio Library")
        self.assertIsNone(doc["track"]["credit"])
        self.assertEqual(set(doc["track"]), {"sha256", "file", "title", "artist", "licence", "source", "credit",
                                             "duration_s", "loudness_i"})

    def test_incompetech_credit_and_pick_two(self):
        doc = music.build_music(edl(), self.brief(pick=2), cands(3, licence="incompetech-cc-by-4"))
        self.assertEqual(doc["pick"], 2)
        self.assertEqual(doc["track"]["title"], "T1")
        self.assertEqual(doc["track"]["credit"], music.credit_for("incompetech-cc-by-4", "T1", "Kevin MacLeod"))
        self.assertTrue(doc["reason"].startswith("rank 2 of 3:"))

    def test_no_chapters_uses_intro_max_and_default_outro(self):
        doc = music.build_music(edl(total=300.0, chapters=()), self.brief(), cands())
        intro, outro = doc["cues"]
        self.assertEqual((intro["end_s"], intro["anchor"]), (20.0, {"intro_max_s": 20}))
        self.assertEqual((outro["start_s"], outro["end_s"], outro["anchor"]), (285.0, 300.0, {"last_s": 15}))

    def test_intro_max_shorter_than_chapter_two(self):
        doc = music.build_music(edl(), self.brief(intro_max_s=10), cands())
        self.assertEqual(doc["cues"][0]["end_s"], 10.0)

    def test_intro_zero_and_short_intro_skipped(self):
        doc = music.build_music(edl(), self.brief(intro_max_s=0), cands())
        self.assertEqual([c["id"] for c in doc["cues"]], ["outro"])
        doc = music.build_music(edl(chapters=(0.0, 2.5)), self.brief(), cands())
        self.assertEqual([c["id"] for c in doc["cues"]], ["outro"])
        self.assertIn("intro under 3 s, skipped", doc["reason"])

    def test_outro_kinds(self):
        doc = music.build_music(edl(), self.brief(outro={"phrase": "p0042"}), cands(), {"p0042": 470.5})
        self.assertEqual((doc["cues"][1]["start_s"], doc["cues"][1]["anchor"]), (470.5, {"phrase": "p0042"}))
        doc = music.build_music(edl(), self.brief(outro={"last_s": 30}), cands())
        self.assertEqual((doc["cues"][1]["start_s"], doc["cues"][1]["anchor"]), (462.0, {"last_s": 30}))
        doc = music.build_music(edl(), self.brief(outro="none"), cands())
        self.assertEqual([c["id"] for c in doc["cues"]], ["intro"])

    def test_missing_chapter_or_phrase_falls_back(self):
        doc = music.build_music(edl(), self.brief(outro={"chapter": 9}), cands())
        self.assertEqual((doc["cues"][1]["start_s"], doc["cues"][1]["anchor"]), (477.0, {"last_s": 15}))
        self.assertIn("chapter 9 missing", doc["reason"])
        doc = music.build_music(edl(), self.brief(outro={"phrase": "p0001"}), cands(), {"p0002": 1.0})
        self.assertEqual(doc["cues"][1]["start_s"], 477.0)
        self.assertIn("phrase p0001 missing", doc["reason"])
        doc = music.build_music(edl(), self.brief(outro={"phrase": "p0001"}), cands(), None)
        self.assertEqual(doc["cues"][1]["start_s"], 477.0)

    def test_clamped_to_track_length(self):
        doc = music.build_music(edl(), self.brief(intro_max_s=60, outro={"last_s": 60}),
                                cands(duration=12.0))
        intro, outro = doc["cues"]
        self.assertEqual((intro["start_s"], intro["end_s"]), (0.0, 12.0))
        self.assertEqual((outro["start_s"], outro["end_s"]), (480.0, 492.0))
        self.assertEqual((intro["fade_in_s"], intro["fade_out_s"]), (1.0, 3.0))
        self.assertEqual((outro["fade_in_s"], outro["fade_out_s"]), (2.0, 3.0))

    def test_clamp_is_said_in_the_reason(self):
        doc = music.build_music(edl(chapters=(0.0, 50.0)), self.brief(intro_max_s=60, outro={"last_s": 60}),
                                cands(duration=40.0))
        self.assertEqual(doc["cues"][0]["end_s"], 40.0)
        self.assertIn("intro cut at the track's end", doc["reason"])
        self.assertIn("outro starts later, the track is shorter", doc["reason"])
        doc = music.build_music(edl(), self.brief(), cands())
        self.assertNotIn("track's end", doc["reason"])           # no clamp, no note
        self.assertNotIn("shorter", doc["reason"])

    def test_fades_at_most_a_third(self):
        doc = music.build_music(edl(chapters=(0.0, 4.5)), self.brief(outro={"last_s": 3}), cands())
        intro, outro = doc["cues"]
        self.assertEqual((intro["fade_in_s"], intro["fade_out_s"]), (1.0, 1.5))
        self.assertEqual((outro["fade_in_s"], outro["fade_out_s"]), (1.0, 1.0))

    def test_overlap_drops_the_outro(self):
        doc = music.build_music(edl(total=25.0, chapters=()), self.brief(), cands())
        self.assertEqual([c["id"] for c in doc["cues"]], ["intro"])
        self.assertIn("outro overlaps the intro, dropped", doc["reason"])

    def test_short_video_outro_skipped(self):
        doc = music.build_music(edl(total=2.0, chapters=()), self.brief(), cands())
        self.assertEqual(doc["pick"], "none")
        self.assertIsNone(doc["track"])
        self.assertEqual(doc["cues"], [])

    def test_pick_none_and_no_tracks_and_out_of_range(self):
        doc = music.build_music(edl(), self.brief(pick="none"), cands())
        self.assertEqual(doc, {"schema": music.SCHEMA_MUSIC, "pick": "none", "track": None, "cues": [],
                               "reason": "asked for no music"})
        self.assertEqual(music.build_music(edl(), self.brief(), cands(0))["reason"], "no track passed")
        doc = music.build_music(edl(), self.brief(pick=3), cands(2))
        self.assertEqual((doc["pick"], doc["track"], doc["reason"]), ("none", None, "pick 3 of 2 candidates"))

    def test_edl_cues_and_fingerprint(self):
        doc = music.build_music(edl(), self.brief(), cands())
        cues = music.edl_cues(doc)
        self.assertEqual(cues[0], {"id": "intro", "track": "0" * 64, "file": doc["track"]["file"],
                                   "start_s": 0.0, "end_s": 18.4, "track_in_s": 0.0, "fade_in_s": 1.0,
                                   "fade_out_s": 3.0, "loudness_i": -15.2})
        self.assertEqual(music.edl_cues(music.build_music(edl(), self.brief(pick="none"), cands())), [])
        self.assertEqual(music.fingerprint(None, cands()), "none")
        fp = music.fingerprint(self.brief(), cands())
        self.assertRegex(fp, r"^[0-9a-f]{64}$")
        self.assertEqual(fp, music.fingerprint(self.brief(), cands()))
        self.assertNotEqual(fp, music.fingerprint(self.brief(pick=2), cands()))


def cue(cid, start, end, track="a" * 64, fi=1.0, fo=3.0, loud=-15.2, file="f.mp3"):
    return {"id": cid, "track": track, "file": file, "start_s": start, "end_s": end, "track_in_s": 0.0,
            "fade_in_s": fi, "fade_out_s": fo, "loudness_i": loud}


class MixTests(Tmp):
    def test_plan(self):
        plan = music.mix_plan([cue("intro", 0.0, 18.4)], -16.0)
        self.assertEqual(plan, {
            "cues": [{"id": "intro", "track": "a" * 64, "gain_db": -10.8, "start_s": 0.0, "end_s": 18.4}],
            "duck": {"threshold_db": -28.5, "ratio": 2.67, "attack_ms": 15, "release_ms": 600},
        })
        with self.assertRaises(music.MusicError):
            music.mix_plan([cue("intro", 0.0, 18.4)], float("nan"))
        with self.assertRaises(music.MusicError):
            music.mix_plan([cue("intro", 0.0, 18.4, loud=None)], -16.0)

    def test_filter_one_cue(self):
        cues = [cue("intro", 0.0, 18.4)]
        text, label = music.mix_filter(cues, music.mix_plan(cues, -16.0))
        self.assertEqual(label, "[mix]")
        self.assertEqual(text, (
            "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit=2[voice][key];"
            "[1:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=-10.80dB,"
            "afade=t=in:st=0:d=1.000,afade=t=out:st=15.400:d=3.000,adelay=0:all=1[m0];"
            "[m0][key]sidechaincompress=threshold=0.037584:ratio=2.67:attack=15:release=600[duck];"
            "[voice][duck]amix=inputs=2:normalize=0:duration=first[mix]"
        ))

    def test_filter_two_cues(self):
        cues = [cue("intro", 0.0, 18.4), cue("outro", 462.0, 492.0, fi=2.0, loud=-12.0)]
        text, label = music.mix_filter(cues, music.mix_plan(cues, -14.0), first_input=2)
        self.assertEqual(label, "[mix]")
        self.assertEqual(text, (
            "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit=2[voice][key];"
            "[2:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=-8.80dB,"
            "afade=t=in:st=0:d=1.000,afade=t=out:st=15.400:d=3.000,adelay=0:all=1[m0];"
            "[3:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=-12.00dB,"
            "afade=t=in:st=0:d=2.000,afade=t=out:st=27.000:d=3.000,adelay=462000:all=1[m1];"
            "[m0][m1]amix=inputs=2:normalize=0:duration=longest[bed];"
            "[bed][key]sidechaincompress=threshold=0.047315:ratio=2.67:attack=15:release=600[duck];"
            "[voice][duck]amix=inputs=2:normalize=0:duration=first[mix]"
        ))

    def test_threshold_clamped_and_empty_refused(self):
        cues = [cue("intro", 0.0, 10.0)]
        text, _ = music.mix_filter(cues, music.mix_plan(cues, -80.0))
        self.assertIn("threshold=0.000976:", text)
        text, _ = music.mix_filter(cues, music.mix_plan(cues, 30.0))
        self.assertIn("threshold=1.000000:", text)
        with self.assertRaises(music.MusicError):
            music.mix_filter([], {"cues": [], "duck": {}})

    def test_inputs_check_lock_and_hash(self):
        rel = "audio-library-no-attribution/calm/A - B.mp3"
        path = self.put(rel, b"track")
        rec = record(rel, b"track")
        lock = {rec["sha256"]: rec}
        cues = [cue("intro", 0.0, 18.4, track=rec["sha256"], file=rel),
                cue("outro", 462.0, 492.0, track=rec["sha256"], file=rel)]
        self.assertEqual(music.mix_inputs(cues, self.shelf, lock), [
            "-ss", "0.000", "-t", "18.400", "-i", str(path),
            "-ss", "0.000", "-t", "30.000", "-i", str(path),
        ])
        with self.assertRaises(music.MusicError) as cm:
            music.mix_inputs(cues, self.shelf, {})
        self.assertIn("no licence record", str(cm.exception))
        path.write_bytes(b"swapped")
        with self.assertRaises(music.MusicError) as cm:
            music.mix_inputs(cues, self.shelf, lock)
        self.assertIn("does not match its hash", str(cm.exception))
        path.unlink()
        with self.assertRaises(music.MusicError):
            music.mix_inputs(cues, self.shelf, lock)


if __name__ == "__main__":
    unittest.main()
