"""The studio endpoint against a made-up media root, over real HTTP on loopback."""
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jorah_studiod import server, store  # noqa: E402

TOKEN = "t" * 43
PHRASES = {"schema": "jorah-video/phrases@1", "phrases": [
    {"id": "p0001", "clip": "c01", "start": 0.5, "end": 2.0, "text": "Hi."},
    {"id": "p0002", "clip": "c01", "start": 2.5, "end": 4.0, "text": "um"},
    {"id": "p0003", "clip": "c02", "start": 0.2, "end": 3.0, "text": "This is Jorah."}]}


def put(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj) if not isinstance(obj, str) else obj, encoding="utf-8")


class World:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.root = Path(self.tmp.name)
        proxy = r / "proxies" / "intro-1" / "a.proxy.mp4"
        proxy.parent.mkdir(parents=True)
        proxy.write_bytes(bytes(range(256)) * 40)  # 10240 bytes
        put(r / "state" / "status.json", {"schema": "jorah-media/status@1", "free_bytes": 5e11, "takes": [
            {"take": "intro-1", "status": "ready", "questions": [], "notes": ["ok"]},
            {"take": "intro-2", "status": "ask", "questions": ["c01: which WAV?"]}]})
        put(r / "spool" / "intro-1" / "take.json", {"schema": "jorah-media/take@1", "files": {
            "b.mov": {"kind": "video"}, "a.mov": {"kind": "video", "color": {"value": "hlg", "basis": "metadata"}}, "a.wav": {"kind": "audio"}},
            "proxies": {"a.mov": {"status": "done", "path": str(proxy)}, "b.mov": {"status": "waiting"}}})
        p = r / "projects" / "intro-1"
        put(p / "state.json", {"schema": "jorah-roughcut/state@1", "status": "needs_selection", "take": "intro-1"})
        put(p / "edit" / "phrases.json", PHRASES)
        put(p / "evidence" / "gates.json", {"schema": "jorah-video/gates@1", "ok": True, "gates": []})
        o = r / "outbox" / "2026-11-30-intro"
        put(o / "titles.txt", "1. One\n2. Two\n3. Three\n")
        put(o / "description.txt", "Desc")
        put(o / "tags.txt", "ai, jorah\n")
        (o / "thumbnail-1.jpg").write_bytes(b"\xff\xd8jpg")
        (o / "captions.srt").write_text("x")
        put(o / "pack.json", {"v": 1, "leak_gate": {"status": "pass", "sha256": "ab" * 32}})
        self.store = store.Store(r)


class StoreReads(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.s = self.w.store

    def tearDown(self):
        self.w.tmp.cleanup()

    def test_projects_merge_intake_and_cut(self):
        p = self.s.projects()
        self.assertEqual(p["schema"], "jorah-studio/projects@1")
        by = {x["slug"]: x for x in p["projects"]}
        self.assertEqual(by["intro-1"]["cut"], "needs_selection")
        self.assertEqual(by["intro-2"]["intake"], "ask")
        self.assertEqual(by["intro-2"]["cut_unknown"], "no rough cut yet")
        self.assertNotIn("intake_unknown", p)

    def test_missing_status_is_unknown_not_empty(self):
        (self.w.root / "state" / "status.json").unlink()
        p = self.s.projects()
        self.assertEqual(p["free_bytes"], "unknown")
        self.assertIn("hasn't written", p["intake_unknown"])
        self.assertEqual(p["projects"][0]["intake"], "unknown")
        put(self.w.root / "state" / "status.json", "{nope")
        self.assertIn("valid JSON", self.s.projects()["intake_unknown"])

    def test_bundle_clips_in_sorted_order_and_unknowns(self):
        b = self.s.bundle("intro-1")
        self.assertEqual(b["clips"], {"c01": "done", "c02": "waiting"})
        self.assertEqual(b["colors"], {"c01": "hlg", "c02": "unknown"})  # read from take.json, never assumed
        self.assertEqual(b["phrases"], PHRASES)
        self.assertIsNone(b["selection"])
        self.assertEqual(b["unknown"], {"selection": "Jorah hasn't picked the cut yet",
                                        "worker": "the media worker hasn't written worker.json "
                                                  "(not installed or not started)"})
        self.assertEqual(b["pack"]["titles"], ["1. One", "2. Two", "3. Three"])
        self.assertEqual(b["pack"]["thumbnails"], ["thumbnail-1.jpg"])
        self.assertEqual(b["pack"]["video_sha256"], "ab" * 32)
        self.assertIsNone(self.s.bundle("nope-1"))
        self.assertIsNone(self.s.bundle("../x"))

    def worker_state(self, pid=None, **take):
        rec = {"stage": "review", "state": "ready", "message": "ready for Adam's review in Studio",
               "review_ready": True, "cut": {"source": "auto", "segments": 3, "seconds": 41.2},
               "leak_gate": {"status": "pass", "hits": 0, "problems": []},
               "render": {"folder": "renders/intro-1", "duration_s": 41.0,
                          "thumbnails": {"status": "missing", "reason": "no thumbnail command yet (#28)"}}}
        rec.update(take)
        put(self.w.root / "state" / "worker.json", {"schema": "jorah-media/worker@1",
            "worker": {"pid": os.getpid() if pid is None else pid, "heartbeat_at": "2026-12-01T10:00:00Z"},
            "takes": {"intro-1": rec, "../x": rec}})

    def test_worker_state_shows_per_take(self):
        self.worker_state()
        p = self.s.projects()
        by = {x["slug"]: x for x in p["projects"]}
        self.assertNotIn("../x", by)
        w = by["intro-1"]["worker"]
        self.assertEqual((w["stage"], w["state"], w["review_ready"]), ("review", "ready", True))
        self.assertEqual(w["render"]["thumbnails"], "missing")
        self.assertEqual(p["worker"]["running"], True)
        self.assertNotIn("worker_unknown", p)
        b = self.s.bundle("intro-1")
        self.assertEqual(b["worker"]["leak_gate"]["status"], "pass")
        self.assertNotIn("worker", b.get("unknown", {}))

    def test_a_stop_is_never_shown_as_ready(self):
        self.worker_state(stage="leak_gate", state="stopped", review_ready=True,
                          message="leak gate unknown: the denylist is empty",
                          leak_gate={"status": "maybe", "hits": "x", "problems": ["the denylist is empty"]})
        w = self.s.bundle("intro-1")["worker"]
        self.assertEqual((w["state"], w["review_ready"]), ("stopped", False))
        self.assertEqual(w["leak_gate"]["status"], "unknown")
        self.assertIsNone(w["leak_gate"]["hits"])
        self.assertNotIn("render", w)
        self.worker_state(state="done?")
        self.assertEqual(self.s.bundle("intro-1")["worker"]["state"], "unknown")

    def test_a_dead_worker_is_said_so(self):
        self.worker_state(pid=2 ** 22 + 12345, stage="render", state="working", review_ready=False)
        p = self.s.projects()
        self.assertEqual(p["worker"]["running"], False)
        self.assertIn("isn't running", p["worker_unknown"])
        self.assertIn("isn't running", self.s.bundle("intro-1")["unknown"]["worker"])
        put(self.w.root / "state" / "worker.json", "{")
        self.assertIn("valid JSON", self.s.projects()["worker_unknown"])

    def test_unreadable_parts_are_not_null(self):
        put(self.w.root / "projects" / "intro-1" / "evidence" / "gates.json", "{")
        put(self.w.root / "projects" / "intro-1" / "edit" / "phrases.json", "{")
        b = self.s.bundle("intro-1")
        self.assertIn("unreadable", b["gates"])
        self.assertIsNone(b["phrases"])
        self.assertIn("valid JSON", b["unknown"]["phrases"])

    def test_proxy_must_stay_inside_proxies(self):
        self.assertEqual(self.s.proxy_path("intro-1", "c01").name, "a.proxy.mp4")
        self.assertIsNone(self.s.proxy_path("intro-1", "c02"))
        outside = self.w.root / "secret.mp4"
        outside.write_bytes(b"x")
        t = self.w.root / "spool" / "intro-1" / "take.json"
        rec = json.loads(t.read_text())
        rec["proxies"]["a.mov"]["path"] = str(outside)
        put(t, rec)
        self.assertIsNone(self.s.proxy_path("intro-1", "c01"))


class StoreWrites(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.s = self.w.store
        self.ov = self.w.root / "projects" / "intro-1" / "edit" / "overrides.json"

    def tearDown(self):
        self.w.tmp.cleanup()

    def test_overrides_written_in_phrase_order(self):
        out = self.s.put_overrides("intro-1", {"schema": "jorah-video/overrides@1", "cut_phrases": ["p0003", "p0001"],
                                               "keep_phrases": ["p0002"], "pad_ms": {"p0001": [100, 50]}})
        self.assertEqual(out["cut_phrases"], ["p0001", "p0003"])
        self.assertEqual(json.loads(self.ov.read_text()), out)

    def test_overrides_refusals(self):
        bad = [
            {"schema": "jorah-video/overrides@2"},
            {"schema": "jorah-video/overrides@1", "cut_phrases": ["p0009"]},
            {"schema": "jorah-video/overrides@1", "cut_phrases": ["p0001"], "keep_phrases": ["p0001"]},
            {"schema": "jorah-video/overrides@1", "cut_phrases": ["p0001", "p0001"]},
            {"schema": "jorah-video/overrides@1", "pad_ms": {"p0001": [5000, 0]}},
            {"schema": "jorah-video/overrides@1", "extra": 1},
        ]
        for b in bad:
            with self.subTest(b=b), self.assertRaises(store.Refused):
                self.s.put_overrides("intro-1", b)
        self.assertFalse(self.ov.exists())
        with self.assertRaises(store.Refused):
            self.s.put_overrides("intro-2", {"schema": "jorah-video/overrides@1"})

    def test_notes(self):
        rec = self.s.put_notes("intro-1", {"schema": "jorah-video/notes@1", "notes": [
            {"id": "n2", "clip": "c01", "t": 9.87, "text": " later "}, {"id": "n1", "clip": "c01", "t": 1, "text": "first"}]})
        self.assertEqual([n["id"] for n in rec["notes"]], ["n1", "n2"])
        self.assertEqual(rec["notes"][1], {"id": "n2", "clip": "c01", "t": 9.9, "text": "later"})
        for n in ({"id": "N", "clip": "c01", "t": 1, "text": "x"}, {"id": "n", "clip": "c1", "t": 1, "text": "x"},
                  {"id": "n", "clip": "c01", "t": -1, "text": "x"}, {"id": "n", "clip": "c01", "t": 1, "text": "a\nb"},
                  {"id": "n", "clip": "c01", "t": True, "text": "x"}):
            with self.subTest(n=n), self.assertRaises(store.Refused):
                self.s.put_notes("intro-1", {"schema": "jorah-video/notes@1", "notes": [n]})


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = World()
        cls.httpd = server.serve(cls.w.root, TOKEN, port=0)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.w.tmp.cleanup()

    def req(self, method, path, body=None, auth=True, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = dict(headers or {})
        if auth:
            h["Authorization"] = f"Bearer {TOKEN}"
        if body is not None:
            body = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def test_binds_loopback_only(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")

    def test_token_required_everywhere(self):
        for path in ("/v1/projects", "/v1/projects/intro-1", "/v1/projects/intro-1/proxy/c01", "/nope"):
            with self.subTest(path=path):
                r, _ = self.req("GET", path, auth=False)
                self.assertEqual(r.status, 401)
        r, _ = self.req("GET", "/v1/projects", auth=False, headers={"Authorization": "Bearer " + "x" * 43})
        self.assertEqual(r.status, 401)

    def test_reads(self):
        r, d = self.req("GET", "/v1/projects")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        self.assertEqual(json.loads(d)["schema"], "jorah-studio/projects@1")
        r, d = self.req("GET", "/v1/projects/intro-1")
        self.assertEqual(json.loads(d)["slug"], "intro-1")
        r, _ = self.req("GET", "/v1/projects/..%2Fx")
        self.assertEqual(r.status, 400)
        r, d = self.req("GET", "/v1/projects/intro-1/pack/thumbnail-1.jpg")
        self.assertEqual((r.status, r.getheader("Content-Type"), d), (200, "image/jpeg", b"\xff\xd8jpg"))

    def test_proxy_ranges(self):
        r, d = self.req("GET", "/v1/projects/intro-1/proxy/c01")
        self.assertEqual((r.status, len(d), r.getheader("Accept-Ranges")), (200, 10240, "bytes"))
        r, d = self.req("GET", "/v1/projects/intro-1/proxy/c01", headers={"Range": "bytes=10-19"})
        self.assertEqual((r.status, d, r.getheader("Content-Range")), (206, bytes(range(10, 20)), "bytes 10-19/10240"))
        r, d = self.req("GET", "/v1/projects/intro-1/proxy/c01", headers={"Range": "bytes=-4"})
        self.assertEqual(d, bytes(range(252, 256)))
        r, _ = self.req("GET", "/v1/projects/intro-1/proxy/c01", headers={"Range": "bytes=99999-"})
        self.assertEqual(r.status, 416)
        r, _ = self.req("GET", "/v1/projects/intro-1/proxy/c02")
        self.assertEqual(r.status, 404)

    def test_puts(self):
        r, d = self.req("PUT", "/v1/projects/intro-1/overrides", {"schema": "jorah-video/overrides@1", "cut_phrases": ["p0002"]})
        self.assertEqual(r.status, 200, d)
        r, d = self.req("PUT", "/v1/projects/intro-1/overrides", {"schema": "jorah-video/overrides@1", "cut_phrases": ["p0404"]})
        self.assertEqual(r.status, 409)
        self.assertIn("isn't in phrases.json", json.loads(d)["error"])
        r, _ = self.req("PUT", "/v1/projects/intro-1/notes", {"schema": "jorah-video/notes@1", "notes": []})
        self.assertEqual(r.status, 200)
        r, _ = self.req("POST", "/v1/projects/intro-1/notes", {"schema": "jorah-video/notes@1", "notes": []})
        self.assertNotEqual(r.status, 200)


class TokenAndRange(unittest.TestCase):
    def test_token_file_must_be_private(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "token"
            p.write_text(TOKEN + "\n")
            os.chmod(p, 0o644)
            with self.assertRaises(SystemExit):
                server.load_token(p)
            os.chmod(p, 0o600)
            self.assertEqual(server.load_token(p), TOKEN)
            p.write_text("short")
            with self.assertRaises(SystemExit):
                server.load_token(p)

    def test_parse_range(self):
        self.assertIsNone(server.parse_range(None, 10))
        self.assertEqual(server.parse_range("bytes=0-", 10), (0, 9))
        self.assertEqual(server.parse_range("bytes=5-100", 10), (5, 9))
        for bad in ("bytes=-", "bytes=-0", "bytes=10-", "bytes=5-2", "items=0-1", "bytes=0-1,4-5"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                server.parse_range(bad, 10)


if __name__ == "__main__":
    unittest.main()
