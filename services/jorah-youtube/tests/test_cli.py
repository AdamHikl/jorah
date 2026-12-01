"""jorah-youtube phase A on recorded-shape fixtures: no network, no Google libraries, no credentials.
Missing values are unknown (None), never 0; scopes stay read-only; failures are classified and
never echo Google's error text; the upload pack stops on any leak-gate doubt."""
import datetime as dt
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jorah_youtube import auth, cli, pack, reads  # noqa: E402

VID = "dQw4w9WgXcQ"
OLD = "aaaaaaaaaaa"
DRAFT = "bbbbbbbbbbb"
CHANNEL = {"items": [{"id": "UC0123456789abcdefghijkl", "snippet": {"title": "Adam builds Jorah", "customUrl": "@adambuilds", "publishedAt": "2026-10-01T10:00:00Z"},
                      "statistics": {"viewCount": "1234", "subscriberCount": "56", "hiddenSubscriberCount": False, "videoCount": "3"},
                      "contentDetails": {"relatedPlaylists": {"uploads": "UU0123456789abcdefghijkl"}}}]}
PLAYLIST = {"items": [{"contentDetails": {"videoId": DRAFT}}, {"contentDetails": {"videoId": VID}}, {"contentDetails": {"videoId": OLD}},
                      {"contentDetails": {"videoId": "bad id"}}]}
VIDEOS = {
    VID: {"id": VID, "snippet": {"title": "Jorah​ reads my calendar", "publishedAt": "2026-11-20T16:00:00Z"},
          "statistics": {"viewCount": "800", "commentCount": "12"}, "contentDetails": {"duration": "PT8M12S"}, "status": {"privacyStatus": "public"}},
    OLD: {"id": OLD, "snippet": {"title": "First video", "publishedAt": "2026-11-01T16:00:00Z"},
          "statistics": {"viewCount": "434", "likeCount": "30", "commentCount": "4"}, "contentDetails": {"duration": "PT7M"}, "status": {"privacyStatus": "public"}},
    DRAFT: {"id": DRAFT, "snippet": {"title": "Draft", "publishedAt": "2026-11-27T16:00:00Z"},
            "statistics": {}, "contentDetails": {"duration": "PT1H2M3S"}, "status": {"privacyStatus": "private", "publishAt": "2026-12-01T16:00:00Z"}},
}
METRICS = {"columnHeaders": [{"name": n} for n in ("subscribersGained", "views", "averageViewDuration", "estimatedMinutesWatched", "averageViewPercentage")],
           "rows": [[4, 800, 231, 3080.5, 46.9]]}
SOURCES = {"columnHeaders": [{"name": "insightTrafficSourceType"}, {"name": "views"}, {"name": "estimatedMinutesWatched"}],
           "rows": [["YT_SEARCH", 300, 1200], ["SUGGESTED_NEW_THING", 5, 9], ["SUBSCRIBER", 200, 900]]}
RETENTION = {"columnHeaders": [{"name": "elapsedVideoTimeRatio"}, {"name": "audienceWatchRatio"}, {"name": "relativeRetentionPerformance"}],
             "rows": [[0.01, 1.0, 0.55], [0.5, 0.41, 0.6], [1.0, 0.12, 0.5], [7, 1, 1]]}


class Call:
    def __init__(self, answer):
        self.answer = answer

    def execute(self):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class Resource:
    def __init__(self, svc, name):
        self.svc, self.name = svc, name

    def __getattr__(self, method):
        def call(**kw):
            self.svc.calls.append((self.name, method, kw))
            return Call(self.svc.answer(self.name, method, kw))
        return call


class FakeService:
    """Mimics googleapiclient's service.resource().method(**kw).execute(), answering from fixtures."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def answer(self, name, method, kw):
        a = self.answers[name]
        return a(kw) if callable(a) else a

    def __getattr__(self, name):
        if name in ("answers", "calls"):
            raise AttributeError(name)
        return lambda: Resource(self, name)


def youtube(**over):
    def videos(kw):
        return {"items": [VIDEOS[i] for i in kw["id"].split(",") if i in VIDEOS]}
    return FakeService({"channels": CHANNEL, "playlistItems": PLAYLIST, "videos": videos, **over})


def analytics(metrics=METRICS, sources=SOURCES, retention=RETENTION):
    def reports(kw):
        dims = kw.get("dimensions")
        return sources if dims == "insightTrafficSourceType" else retention if dims == "elapsedVideoTimeRatio" else metrics
    return FakeService({"reports": reports})


class HttpError(Exception):
    """Same class name as googleapiclient.errors.HttpError; carries text that must never be shown."""

    def __init__(self, status, reasons=()):
        super().__init__("token ya29.SECRET-ACCESS-TOKEN adam@example.com")
        self.resp = type("R", (), {"status": status})()
        self.error_details = [{"reason": r} for r in reasons]


class RefreshError(Exception):
    pass


def run_cli(argv, services=None, stdin=None):
    out = io.StringIO()
    code = cli.run(argv, services=services, stdin=stdin, out=out)
    return code, json.loads(out.getvalue())


def services(yt=None, an=None, rep=None):
    return {"youtube": lambda: yt or youtube(), "analytics": lambda: an or analytics(), "reporting": lambda: rep}


class Reads(unittest.TestCase):
    def test_channel_summary_hides_the_uploads_id(self):
        code, r = run_cli(["channel"], services())
        self.assertEqual((code, r["v"], r["status"]), (0, 1, "ok"))
        self.assertEqual(r["channel"]["subscribers"], 56)
        self.assertEqual(r["channel"]["views"], 1234)
        self.assertNotIn("_uploads", r)

    def test_hidden_subscribers_are_unknown_not_zero(self):
        ch = json.loads(json.dumps(CHANNEL))
        ch["items"][0]["statistics"].update(hiddenSubscriberCount=True, subscriberCount="0")
        r = reads.channel(youtube(channels=ch))
        self.assertIsNone(r["channel"]["subscribers"])
        self.assertTrue(r["channel"]["subscribers_hidden"])

    def test_no_channel(self):
        _, r = run_cli(["channel"], services(yt=youtube(channels={"items": []})))
        self.assertEqual(r["status"], "not_set_up")

    def test_videos_newest_first_missing_counts_unknown(self):
        code, r = run_cli(["videos", "--max", "99"], services())
        self.assertEqual(code, 0)
        self.assertEqual([v["id"] for v in r["videos"]], [DRAFT, VID, OLD])
        latest = r["videos"][1]
        self.assertEqual(latest["title"], "Jorah reads my calendar")  # zero-width space dropped
        self.assertIsNone(latest["likes"])                            # hidden likes: unknown, not 0
        self.assertEqual(latest["duration_s"], 492)
        self.assertEqual(r["videos"][0]["duration_s"], 3723)
        self.assertEqual(r["videos"][0]["scheduled"], "2026-12-01T16:00:00Z")
        self.assertIsNone(r["videos"][0]["views"])

    def test_videos_max_is_capped(self):
        yt = youtube()
        reads.videos(yt, 500)
        self.assertEqual([kw["maxResults"] for n, _, kw in yt.calls if n == "playlistItems"], [25])

    def test_latest_skips_private_drafts(self):
        r = reads.video_analytics(youtube(), analytics(), "latest", today=dt.date(2026, 11, 28))
        self.assertEqual(r["video"]["id"], VID)
        self.assertEqual(r["range"], {"start": "2026-11-20", "end": "2026-11-28"})

    def test_analytics_by_column_name(self):
        an = analytics()
        r = reads.video_analytics(youtube(), an, VID, today=dt.date(2026, 11, 28))
        m = r["metrics"]
        self.assertEqual(m["views"], 800)
        self.assertEqual(m["watch_minutes"], 3080.5)
        self.assertEqual(m["avg_view_duration_s"], 231)
        self.assertEqual(m["avg_percentage_viewed"], 46.9)
        self.assertEqual(m["subscribers_gained"], 4)
        self.assertIsNone(m["impressions"])
        self.assertIsNone(m["impressions_ctr"])
        self.assertEqual(r["unknown"], ["impressions", "impressions_ctr"])
        self.assertEqual([s["source"] for s in r["traffic_sources"]], ["YT_SEARCH", "OTHER_UNLISTED", "SUBSCRIBER"])
        q = [kw for _, _, kw in an.calls][0]
        self.assertEqual(q["ids"], "channel==MINE")
        self.assertEqual(q["filters"], f"video=={VID}")

    def test_no_analytics_rows_are_unknown_not_zero(self):
        empty = {"columnHeaders": METRICS["columnHeaders"], "rows": []}
        r = reads.video_analytics(youtube(), analytics(metrics=empty, sources={"columnHeaders": []}), VID, today=dt.date(2026, 11, 28))
        self.assertTrue(all(v is None for v in r["metrics"].values()))
        self.assertIn("views", r["unknown"])
        self.assertEqual(r["traffic_sources"], [])

    def test_bad_shapes_are_unknown(self):
        r = reads.video_analytics(youtube(), analytics(metrics={"rows": [[1]]}, sources="nonsense"), VID, today=dt.date(2026, 11, 28))
        self.assertIsNone(r["metrics"]["views"])
        self.assertIsNone(r["traffic_sources"])
        self.assertEqual(r["traffic_sources_status"], "unknown")
        self.assertIn("traffic_sources", r["unknown"])

    def test_retention_curve(self):
        code, r = run_cli(["retention", "--video", VID], services())
        self.assertEqual(code, 0)
        self.assertEqual(r["count"], 3)                         # the out-of-range point is dropped
        self.assertEqual(r["points"][1], {"at": 0.5, "watch_ratio": 0.41, "relative": 0.6, "at_s": 246})

    def test_refusals(self):
        _, r = run_cli(["analytics", "--video", "../../etc"], services())
        self.assertEqual(r["status"], "refused")
        _, r = run_cli(["analytics", "--video", VID, "--start", "28.11.2026"], services())
        self.assertEqual(r["status"], "refused")
        _, r = run_cli(["analytics", "--video", "zzzzzzzzzzz"], services())
        self.assertEqual(r["status"], "not_found")

    def test_reporting_check_is_not_proof(self):
        rep = FakeService({"reportTypes": {"reportTypes": [{"id": "channel_basic_a2"}, {"id": "channel_reach_basic_a1"}, {"id": "Bad Id!"}]}})
        _, r = run_cli(["reporting-check"], services(rep=rep))
        self.assertTrue(r["reach_offered"])
        self.assertEqual(r["report_types"], ["channel_basic_a2", "channel_reach_basic_a1"])
        self.assertEqual(r["impressions"], "unknown")
        self.assertEqual([m for _, m, _ in rep.calls], ["list"])   # nothing created

    def test_failures_are_classified_and_never_echo_google(self):
        cases = [(HttpError(401), "signed_out"), (RefreshError("invalid_grant ya29.SECRET"), "signed_out"),
                 (HttpError(403, ["quotaExceeded"]), "quota"), (HttpError(403, ["accessNotConfigured"]), "not_set_up"),
                 (HttpError(500), "unavailable"), (TimeoutError("x"), "unavailable"), (ImportError("x"), "not_set_up")]
        for error, status in cases:
            code, r = run_cli(["channel"], services(yt=youtube(channels=error)))
            self.assertEqual((code, r["status"]), (1, status), error)
            self.assertNotIn("SECRET", json.dumps(r))
            self.assertNotIn("example.com", json.dumps(r))


class Token(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "token.json"

    def write(self, info, mode=0o600):
        self.path.write_text(json.dumps(info))
        os.chmod(self.path, mode)

    def good(self, **over):
        return {"client_id": "id", "client_secret": "s", "refresh_token": "r", "scopes": list(auth.READ_SCOPES), **over}

    def test_only_the_two_read_scopes(self):
        self.assertEqual(set(auth.READ_SCOPES), {"https://www.googleapis.com/auth/youtube.readonly",
                                                 "https://www.googleapis.com/auth/yt-analytics.readonly"})
        for s in auth.READ_SCOPES:
            self.assertTrue(s.endswith(".readonly"))

    def test_good_token(self):
        self.write(self.good())
        self.assertEqual(auth.read_token(self.path)["refresh_token"], "r")

    def test_missing_token_is_not_set_up(self):
        with self.assertRaises(auth.TokenProblem) as e:
            auth.read_token(self.path)
        self.assertEqual(e.exception.status, "not_set_up")

    def test_readable_by_others_is_refused(self):
        self.write(self.good(), 0o644)
        with self.assertRaises(auth.TokenProblem) as e:
            auth.read_token(self.path)
        self.assertIn("600", e.exception.reason)

    def test_symlink_is_refused(self):
        real = self.dir / "real.json"
        real.write_text(json.dumps(self.good()))
        os.chmod(real, 0o600)
        self.path.symlink_to(real)
        with self.assertRaises(auth.TokenProblem):
            auth.read_token(self.path)

    def test_wider_scopes_are_refused(self):
        for extra in ("https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl",
                      "https://www.googleapis.com/auth/youtube"):
            self.write(self.good(scopes=[*auth.READ_SCOPES, extra]))
            with self.assertRaises(auth.TokenProblem) as e:
                auth.read_token(self.path)
            self.assertEqual(e.exception.status, "not_set_up")

    def test_incomplete_token_is_signed_out(self):
        for info in (self.good(refresh_token=""), self.good(scopes=[auth.READ_SCOPES[0]]), self.good(scopes=None)):
            self.write(info)
            with self.assertRaises(auth.TokenProblem) as e:
                auth.read_token(self.path)
            self.assertEqual(e.exception.status, "signed_out")

    def test_token_problem_reason_holds_no_contents(self):
        self.write(self.good(refresh_token="1//SECRET-REFRESH", scopes=["https://www.googleapis.com/auth/youtube.upload"]))
        code, r = run_cli(["--token", str(self.path), "channel"])
        self.assertEqual(code, 1)
        self.assertNotIn("SECRET", json.dumps(r))

    def test_write_private_is_600_in_700(self):
        p = self.dir / "sub" / "token.json"
        auth.write_private(p, "{}")
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(p.parent).st_mode & 0o777, 0o700)


class SignIn(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.secrets = self.dir / "client.json"
        self.secrets.write_text("{}")
        self.token = self.dir / "t" / "token.json"
        self.lines = []

    def flow(self, scopes=auth.READ_SCOPES, refresh="1//r"):
        class Creds:
            granted_scopes = list(scopes)
            refresh_token = refresh

            def to_json(self):
                return json.dumps({"client_id": "id", "client_secret": "s", "refresh_token": refresh, "scopes": list(scopes)})

        class Flow:
            def run_local_server(self, **kw):
                assert kw["open_browser"] is False and kw["host"] == "localhost"
                return Creds()

        asked = []

        def factory(path, scopes):
            asked.append(scopes)
            return Flow()
        factory.asked = asked
        return factory

    def test_saves_read_only_token(self):
        f = self.flow()
        self.assertEqual(auth.sign_in(self.secrets, self.token, flow_factory=f, out=self.lines.append), 0)
        self.assertEqual(f.asked, [list(auth.READ_SCOPES)])
        self.assertEqual(os.stat(self.token).st_mode & 0o777, 0o600)
        self.assertEqual(auth.read_token(self.token)["refresh_token"], "1//r")
        self.assertTrue(any("delete" in line for line in self.lines))
        self.assertFalse(any("1//r" in line for line in self.lines))
        self.assertTrue(self.secrets.exists())  # Adam deletes it himself

    def test_refuses_other_scopes_or_no_refresh(self):
        for f in (self.flow(scopes=[*auth.READ_SCOPES, "https://www.googleapis.com/auth/youtube.upload"]), self.flow(refresh=None)):
            self.assertEqual(auth.sign_in(self.secrets, self.token, flow_factory=f, out=self.lines.append), 1)
            self.assertFalse(self.token.exists())

    def test_refuses_client_json_in_a_repo(self):
        (self.dir / ".git").mkdir()
        self.assertEqual(auth.sign_in(self.secrets, self.token, flow_factory=self.flow(), out=self.lines.append), 2)
        self.assertFalse(self.token.exists())

    def test_flow_error_shows_only_its_kind(self):
        def factory(path, scopes):
            raise ValueError("client_secret=GOCSPX-SECRET")
        self.assertEqual(auth.sign_in(self.secrets, self.token, flow_factory=factory, out=self.lines.append), 1)
        self.assertNotIn("SECRET", " ".join(self.lines))


JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100
SRT = "1\n00:00:00,000 --> 00:00:02,500\nHi, I'm Adam.\n\n2\n00:00:02,500 --> 00:00:05,000\nThis is Jorah.\n"
NOW = dt.datetime(2026, 11, 28, 12, 0, tzinfo=dt.timezone.utc)


class Pack(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.renders, self.outbox = root / "renders", root / "outbox"
        self.render = self.renders / "ep01-r3"
        self.render.mkdir(parents=True)
        self.outbox.mkdir()
        (self.render / "final.mp4").write_bytes(b"video bytes" * 1000)
        self.sha = hashlib.sha256((self.render / "final.mp4").read_bytes()).hexdigest()
        (self.render / "captions.srt").write_text(SRT)
        for i, b in enumerate((JPEG, PNG, JPEG), 1):
            (self.render / f"thumb{i}.{'png' if b is PNG else 'jpg'}").write_bytes(b)
        self.gate()

    def gate(self, sha256=None, **leak):
        # The leak gate's own record (jorah-leakgate render --out), unwrapped.
        body = {"schema": "jorah-media/leak-gate@1", "status": "pass", "hits": [], "problems": [],
                "render": {"path": "/x/final.mp4", "sha256": sha256 or self.sha, "duration_s": 1.0}, **leak}
        (self.render / "gates.json").write_text(json.dumps(body))

    def spec(self, **over):
        return {"v": 1, "render": "ep01-r3", "slug": "jorah-reads-calendar", "video": "final.mp4",
                "titles": ["I built an AI that reads my calendar", "Jorah: my own assistant", "What my AI knows about my day"],
                "description": "How Jorah reads my calendar without seeing the text.\nCode: https://github.com/AdamHikl/jorah",
                "chapters": [{"at": "0:00", "title": "Intro"}, {"at": "0:45", "title": "The plugin"}, {"at": "5:10", "title": "Demo"}],
                "tags": ["ai", "assistant", "openclaw"], "captions": "captions.srt",
                "thumbnails": ["thumb1.jpg", "thumb2.png", "thumb3.jpg"], **over}

    def build(self, **over):
        return pack.build(self.spec(**over), self.renders, self.outbox, now=NOW)

    def refused(self, contains, **over):
        with self.assertRaises(pack.PackRefused) as e:
            self.build(**over)
        self.assertIn(contains, e.exception.reason)
        self.assertEqual([p.name for p in self.outbox.iterdir()], [])  # nothing half-built is left

    def test_full_pack(self):
        r = self.build()
        self.assertEqual(r["pack"], "2026-11-28-jorah-reads-calendar")
        folder = self.outbox / r["pack"]
        names = sorted(p.name for p in folder.iterdir())
        self.assertEqual(names, ["captions.srt", "description.txt", "disclosure-checklist.md", "jorah-reads-calendar.mp4", "pack.json",
                                 "tags.txt", "thumbnail-1.jpg", "thumbnail-2.png", "thumbnail-3.jpg", "titles.txt"])
        desc = (folder / "description.txt").read_text()
        self.assertIn("Chapters\n0:00 Intro\n0:45 The plugin\n5:10 Demo\n", desc)
        self.assertEqual(len((folder / "titles.txt").read_text().splitlines()), 3)
        self.assertEqual((folder / "tags.txt").read_text(), "ai, assistant, openclaw\n")
        manifest = json.loads((folder / "pack.json").read_text())
        self.assertEqual(manifest["leak_gate"]["sha256"], self.sha)
        self.assertEqual(manifest["caption_cues"], 2)
        self.assertIn("Altered or synthetic content", (folder / "disclosure-checklist.md").read_text())

    def test_through_the_cli_on_stdin(self):
        code, r = run_cli(["pack", "--renders", str(self.renders), "--outbox", str(self.outbox)], stdin=io.StringIO(json.dumps(self.spec())))
        self.assertEqual((code, r["status"]), (0, "ok"))
        code, r = run_cli(["pack", "--renders", str(self.renders), "--outbox", str(self.outbox)], stdin=io.StringIO(json.dumps(self.spec())))
        self.assertEqual((code, r["status"]), (3, "refused"))           # the same pack twice
        code, r = run_cli(["pack", "--renders", str(self.renders), "--outbox", str(self.outbox)], stdin=io.StringIO("not json"))
        self.assertEqual(r["status"], "refused")

    def test_leak_gate_stops_the_pack(self):
        (self.render / "gates.json").unlink()
        self.refused("hasn't run")
        self.gate(status="fail")
        self.refused("didn't pass")
        self.gate(hits=[{"at": "00:01:02.5", "match": "[REDACTED]"}])
        self.refused("hits")
        self.gate(status="unknown", problems=["denylist: the file is empty"])
        self.refused("didn't pass")
        self.gate(sha256="0" * 64)
        self.refused("different file")
        self.gate(hits=None)
        self.refused("hits")
        (self.render / "gates.json").write_text(json.dumps({"length": {"status": "pass"}}))
        self.refused("no leak gate")
        # The old wrapped shape that nothing writes is refused, not read.
        (self.render / "gates.json").write_text(json.dumps({"leak": {"status": "pass", "hits": [], "sha256": self.sha}}))
        self.refused("no leak gate")

    def test_names_stay_inside_the_render_folder(self):
        self.refused("plain file name", video="../ep01-r3/final.mp4")
        self.refused("plain file name", captions="/etc/passwd")
        self.refused("renders folder", render="..")
        (self.render / "link.mp4").symlink_to(self.render / "final.mp4")
        self.refused("regular file", video="link.mp4")

    def test_youtube_rules(self):
        self.refused("exactly 3", titles=["one", "two"])
        self.refused("1-100", titles=["x" * 101, "b", "c"])
        self.refused("0:00", chapters=[{"at": "0:05", "title": "a"}, {"at": "0:45", "title": "b"}, {"at": "1:45", "title": "c"}])
        self.refused("10 seconds", chapters=[{"at": "0:00", "title": "a"}, {"at": "0:05", "title": "b"}, {"at": "1:45", "title": "c"}])
        self.refused("3 to 50", chapters=[{"at": "0:00", "title": "a"}])
        self.refused("500", tags=["t" * 90] * 6)
        self.refused("5000", description="x" * 5000)
        self.refused("< or >", description="<script>")
        (self.render / "big.jpg").write_bytes(JPEG + b"0" * pack.MAX_THUMB)
        self.refused("2 MB", thumbnails=["big.jpg", "thumb2.png", "thumb3.jpg"])
        (self.render / "fake.jpg").write_bytes(b"GIF89a")
        self.refused("JPEG or PNG", thumbnails=["fake.jpg", "thumb2.png", "thumb3.jpg"])
        (self.render / "bad.srt").write_text("hello\nworld\n")
        self.refused("valid SRT", captions="bad.srt")

    def test_text_leaks_stop_the_pack(self):
        self.refused("an IP address", description="Gateway at 100.101.102.103")
        self.refused("a tailnet name", tags=["jorah-pc.tail1234.ts.net"])
        self.refused("an email address", titles=["Mail me adam@example.com", "b", "c"])


if __name__ == "__main__":
    unittest.main()
