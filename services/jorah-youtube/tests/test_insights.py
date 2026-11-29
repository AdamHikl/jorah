"""Issue #34 on fixtures: the snapshot diff, a report built from recorded API answers, monthly growth
notes, and unknown handling everywhere (a failed or missing pull is unknown, never 0). No network,
no Google libraries, no credentials; the store is a temp file outside every git checkout."""
import datetime as dt
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from jorah_youtube import cli, growth, report, snapshot, store  # noqa: E402
from test_cli import CHANNEL, OLD, VID, VIDEOS, FakeService, HttpError  # noqa: E402

RECORDED = json.loads((HERE / "fixtures" / "recorded_48h.json").read_text())
EDL = HERE / "fixtures" / "edl.json"
DAY1 = dt.datetime(2026, 11, 22, 4, 0, tzinfo=dt.timezone.utc)
DAY2 = DAY1 + dt.timedelta(days=1)

# The uploads playlist in two pages, so paging is exercised.
PAGES = {None: {"items": [{"contentDetails": {"videoId": VID}}], "nextPageToken": "P2"},
         "P2": {"items": [{"contentDetails": {"videoId": OLD}}, {"contentDetails": {"videoId": VID}}]}}


def lifetime(rows):
    names = ["video", "views", "estimatedMinutesWatched", "averageViewDuration", "averageViewPercentage", "subscribersGained"]
    return {"columnHeaders": [{"name": n} for n in names], "rows": rows}


def yt(views=None, thumbs=None, titles=None):
    def videos(kw):
        out = []
        for i in kw["id"].split(","):
            if i in VIDEOS:
                v = json.loads(json.dumps(VIDEOS[i]))
                if views and i in views:
                    v["statistics"]["viewCount"] = views[i]
                if titles and i in titles:
                    v["snippet"]["title"] = titles[i]
                if thumbs and i in thumbs:
                    v["snippet"]["thumbnails"] = {"maxres": {"url": thumbs[i]}}
                out.append(v)
        return {"items": out}
    return FakeService({"channels": CHANNEL, "playlistItems": lambda kw: PAGES[kw.get("pageToken")], "videos": videos})


def an(life=None, sources=None, metrics=None, retention=None):
    def reports(kw):
        dims = kw.get("dimensions")
        pick = {"video": life, "insightTrafficSourceType": sources, "elapsedVideoTimeRatio": retention}.get(dims, metrics)
        if pick is None:
            raise HttpError(500)
        return pick
    return FakeService({"reports": reports})


def svc(y, a):
    return {"youtube": lambda: y, "analytics": lambda: a}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "data", "analytics.sqlite")

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, argv, services=None, now=DAY2):
        out = io.StringIO()
        code = cli.run(["--store", self.path, *argv], services=services, out=out, now=now)
        return code, json.loads(out.getvalue())


class Store(Base):
    def test_store_is_private_and_outside_git(self):
        st = store.Store(self.path)
        st.close()
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode), 0o700)
        os.makedirs(os.path.join(self.tmp.name, "repo", ".git"))
        with self.assertRaises(store.StoreRefused):
            store.Store(os.path.join(self.tmp.name, "repo", "sub", "a.sqlite"))
        os.chmod(self.path, 0o644)
        code, r = self.cli(["due"])
        self.assertEqual((code, r["status"]), (3, "refused"))

    def test_repo_default_store_refused(self):
        # The test runs inside the jorah checkout: a store next to this file must be refused.
        with self.assertRaises(store.StoreRefused):
            store.check_path(HERE / "analytics.sqlite")


class Snapshots(Base):
    def snap(self, day, **kw):
        y = yt(**{k: kw[k] for k in ("views", "thumbs", "titles") if k in kw})
        a = an(life=kw.get("life"), sources=kw.get("sources", RECORDED["sources"]))
        return self.cli(["snapshot"], svc(y, a), now=day)

    def test_diff_on_fixtures(self):
        self.snap(DAY1, views={VID: "700", OLD: "400"}, life=lifetime([[VID, 650, 2500, 228, 46.0, 3], [OLD, 390, 1500, 220, 50.0, 2]]))
        code, r = self.snap(DAY2, views={VID: "800", OLD: "434"}, titles={VID: "Jorah reads my calendar (new title)"},
                            thumbs={VID: f"https://i.ytimg.com/vi/{VID}/maxresdefault.jpg"},
                            life=lifetime([[VID, 790, 3080.5, 231, 46.9, 4]]))
        self.assertEqual((code, r["snapshot"]["videos"], r["snapshot"]["analytics_unknown"]), (0, 2, 1))
        code, d = self.cli(["diff"])
        self.assertEqual((code, d["status"], d["from"]["day"], d["to"]["day"]), (0, "ok", "2026-11-22", "2026-11-23"))
        by = {v["video_id"]: v for v in d["videos"]}
        self.assertEqual(by[VID]["changes"]["public_views"], 100)
        self.assertEqual(by[VID]["changes"]["analytics_views"], 140)
        self.assertAlmostEqual(by[VID]["changes"]["watch_minutes"], 580.5)
        self.assertEqual(by[VID]["changes"]["likes"], None)  # likes hidden both days: unknown change, not 0
        self.assertEqual(by[VID]["title_changed_from"], "Jorah reads my calendar")
        self.assertTrue(by[VID]["thumbnail_url_changed"])
        # OLD's analytics row was missing on day 2: its analytics changes are unknown, not -390.
        self.assertEqual(by[OLD]["changes"]["public_views"], 34)
        self.assertIsNone(by[OLD]["changes"]["analytics_views"])
        self.assertIn("analytics_views", by[OLD]["unknown"])

    def test_failed_pull_is_stored_and_unknown(self):
        self.snap(DAY1, life=lifetime([[VID, 650, 2500, 228, 46.0, 3]]))
        quota = FakeService({"channels": HttpError(403, ["quotaExceeded"])})
        code, r = self.cli(["snapshot"], svc(quota, an()), now=DAY2)
        self.assertEqual((code, r["status"], r["snapshot"]["status"], r["snapshot"]["videos"]), (1, "quota", "quota", 0))
        self.assertNotIn("SECRET", json.dumps(r))
        code, d = self.cli(["diff"])
        self.assertIn("failed (quota)", d["unknown_reason"])
        self.assertTrue(all(v is None for v in d["videos"][0]["changes"].values()))

    def test_failed_analytics_leaves_counters_and_marks_numbers_unknown(self):
        code, r = self.snap(DAY1, life=None)  # the dimensions=video query fails
        self.assertEqual(r["snapshot"]["analytics_unknown"], 2)
        st = store.Store(self.path)
        rows = st.run_videos(st.runs(1)[0]["run_id"])
        st.close()
        self.assertEqual(rows[VID]["public_views"], 800)
        self.assertEqual(rows[VID]["analytics_status"], "unavailable")
        self.assertIsNone(rows[VID]["watch_minutes"])
        self.assertIsNone(rows[VID]["traffic_sources"])

    def test_one_snapshot_has_no_diff(self):
        self.snap(DAY1, life=lifetime([]))
        code, d = self.cli(["diff"])
        self.assertEqual(d["from"], None)
        self.assertIn("only one snapshot", d["unknown_reason"])
        self.assertEqual(snapshot.diff(None, {}, None, {})["status"], "not_found")


class Reports(Base):
    def recorded(self, **over):
        rec = {**RECORDED, **over}
        return svc(yt(), an(sources=rec["sources"], metrics=rec["metrics"], retention=rec["retention"]))

    def test_edl_segments_keep_times_and_beats_only(self):
        segs = report.edl_segments(json.loads(EDL.read_text()))
        self.assertEqual([s["end_s"] for s in segs], [25.0, 200.0, 380.0, 492.0])
        self.assertEqual(segs[3]["beat"], "outro b")
        self.assertNotIn("reason", segs[0])
        for bad in ({}, {"fps": "0", "segments": [{"in_frame": 0, "out_frame": 1}]}, {"fps": "30", "segments": [{"in_frame": 5, "out_frame": 5}]}):
            with self.assertRaises(ValueError):
                report.edl_segments(bad)

    def test_report_from_recorded_data(self):
        self.assertEqual(self.cli(["link", "--video", VID, "--edl", str(EDL)])[1]["segments"], 4)
        now = dt.datetime(2026, 11, 26, 6, 0, tzinfo=dt.timezone.utc)  # published 11-20; window 11-20..11-22, complete
        code, r = self.cli(["report", "--video", VID, "--milestone", "48h"], self.recorded(), now=now)
        self.assertEqual((code, r["status"]), (0, "ok"))
        rep = r["report"]
        self.assertEqual(rep["window"], {"start": "2026-11-20", "end": "2026-11-22"})
        self.assertFalse(rep["partial"])
        self.assertEqual(rep["metrics"]["views"], 420)
        self.assertEqual(rep["metrics"]["avg_percentage_viewed"], 46.7)
        ret = rep["retention"]
        self.assertEqual(ret["segments_status"], "ok")
        self.assertEqual(ret["at_30s"], round(0.62 + (0.58 - 0.62) * (30 - 25) / (49 - 25), 4))  # points at round(ratio × 492 s)
        by = {s["id"]: s for s in ret["segments"]}
        self.assertEqual(ret["biggest_drops"][0], "seg01")  # the cold open lost the most (1.0 → ~0.66)
        self.assertGreater(by["seg01"]["lost"], by["seg02"]["lost"])
        self.assertEqual([s["share"] for s in rep["traffic"]["sources"]], [0.5, 0.3, 0.2])
        # No other video has a 48h report: the median is unknown, not 0 and not this video's own number.
        self.assertIsNone(rep["baseline"]["views"]["channel_median"])
        self.assertEqual(rep["baseline"]["views"]["videos_in_median"], 0)
        self.assertIn("impressions_ctr", rep["unknown"])
        self.assertIn("Lost", r["text"])
        self.assertIn("cold open", r["text"])
        self.assertIn("unknown", r["text"])
        # Stored: read back with no YouTube call.
        code, s = self.cli(["report", "--video", VID, "--milestone", "48h", "--stored"])
        self.assertEqual(s["report"], rep)

    def test_channel_median_from_other_reports(self):
        others = [{"video_id": OLD, "milestone": "48h", "metrics": {"views": 300, "avg_percentage_viewed": 50.0}},
                  {"video_id": "ccccccccccc", "milestone": "48h", "metrics": {"views": 500, "avg_percentage_viewed": None}},
                  {"video_id": "ddddddddddd", "milestone": "7d", "metrics": {"views": 9000}}]
        b = report.baseline({"views": 420, "avg_percentage_viewed": 46.7}, [o for o in others if o["milestone"] == "48h"])
        self.assertEqual((b["views"]["channel_median"], b["views"]["videos_in_median"], b["views"]["ratio"]), (400, 2, 1.05))
        self.assertEqual((b["avg_percentage_viewed"]["channel_median"], b["avg_percentage_viewed"]["videos_in_median"]), (50.0, 1))
        self.assertEqual(b["subscribers_gained"], {"this": None, "channel_median": None, "videos_in_median": 0, "ratio": None})

    def test_unknowns_in_a_report(self):
        empty_metrics = {"columnHeaders": RECORDED["metrics"]["columnHeaders"], "rows": []}
        now = dt.datetime(2026, 11, 22, 17, 0, tzinfo=dt.timezone.utc)
        y = yt()
        code, r = self.cli(["report", "--video", VID, "--milestone", "48h"],
                           svc(y, an(sources={"rows": []}, metrics=empty_metrics, retention={"columnHeaders": RECORDED["retention"]["columnHeaders"], "rows": []})), now=now)
        rep = r["report"]
        self.assertTrue(rep["partial"])
        self.assertTrue(all(v is None for v in rep["metrics"].values()))
        self.assertEqual(rep["traffic"], {"status": "unknown", "sources": None})
        self.assertEqual(rep["retention"]["status"], "unknown")
        for k in ("views", "traffic_sources", "retention", "impressions"):
            self.assertIn(k, rep["unknown"])
        self.assertNotIn(" 0 views", r["text"])
        self.assertIn("Views unknown", r["text"])

    def test_retention_without_edl_or_with_wrong_edl(self):
        sec = report.retention_section({"points": [{"at_s": 0, "watch_ratio": 1.0}, {"at_s": 492, "watch_ratio": 0.2}]}, None, 492)
        self.assertEqual((sec["status"], sec["segments"]), ("ok", None))
        self.assertIn("no EDL", sec["segments_status"])
        wrong = [{"id": "a", "beat": None, "start_s": 0, "end_s": 600}]
        self.assertIn("wrong EDL", report.retention_section({"points": [{"at_s": 0, "watch_ratio": 1.0}]}, wrong, 492)["segments_status"])

    def test_link_refuses_bad_input(self):
        self.assertEqual(self.cli(["link", "--video", "nope", "--edl", str(EDL)])[1]["status"], "refused")
        bad = Path(self.tmp.name) / "bad.json"
        bad.write_text('{"fps": "30"}')
        self.assertEqual(self.cli(["link", "--video", VID, "--edl", str(bad)])[1]["status"], "refused")
        self.assertEqual(self.cli(["report", "--video", VID, "--milestone", "7d", "--stored"])[1]["status"], "not_found")

    def test_due_and_daily(self):
        life = lifetime([[VID, 790, 3080.5, 231, 46.9, 4]])
        services = svc(yt(), an(life=life, sources=RECORDED["sources"], metrics=RECORDED["metrics"], retention=RECORDED["retention"]))
        now = dt.datetime(2026, 12, 1, 4, 0, tzinfo=dt.timezone.utc)  # VID published 11-20, OLD 11-01
        code, r = self.cli(["daily"], services, now=now)
        self.assertEqual((code, r["status"]), (0, "ok"))
        built = {(b["video_id"], b["milestone"]) for b in r["reports_built"]}
        self.assertEqual(built, {(VID, "48h"), (VID, "7d"), (OLD, "48h"), (OLD, "7d"), (OLD, "28d")})
        self.assertEqual(r["growth_notes"], "2026-11")
        code, d = self.cli(["due"], now=now)
        self.assertEqual(d["count"], 0)
        # On 12-18: VID's 28d is due, and OLD's 28d (built partial on 12-01) is rebuilt once complete.
        code, d = self.cli(["due"], now=dt.datetime(2026, 12, 18, 17, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(sorted((x["video_id"], x["milestone"], x["rebuild"]) for x in d["due"]), [(OLD, "28d", True), (VID, "28d", False)])

    def test_partial_report_rebuilt_once_complete(self):
        y = yt()
        self.cli(["snapshot"], svc(y, an(life=lifetime([]), sources=RECORDED["sources"])), now=DAY2)
        early = dt.datetime(2026, 11, 22, 17, 0, tzinfo=dt.timezone.utc)
        self.cli(["report", "--video", VID, "--milestone", "48h"], self.recorded(), now=early)
        later = dt.datetime(2026, 11, 25, 4, 0, tzinfo=dt.timezone.utc)
        code, d = self.cli(["due"], now=later)
        self.assertIn({"video_id": VID, "milestone": "48h", "title": "Jorah reads my calendar", "rebuild": True}, d["due"])

    def test_daily_with_a_failed_pull_builds_nothing(self):
        quota = FakeService({"channels": HttpError(403, ["quotaExceeded"])})
        code, r = self.cli(["daily"], svc(quota, an()))
        self.assertEqual((code, r["status"], r["reports_built"]), (1, "quota", []))
        self.assertNotIn("growth_notes", r)


def rep(vid, title, published, views, at30, drop=None, top=("SUBSCRIBER", 100), milestone="28d", titles=1):
    segs = [{"id": "seg01", "beat": drop or "cold open", "start_s": 0, "end_s": 25, "lost": 0.3}] if drop is not None else None
    return {"video_id": vid, "milestone": milestone, "partial": False,
            "video": {"id": vid, "title": title, "published": published},
            "metrics": {"views": views, "avg_percentage_viewed": 45.0},
            "baseline": {"views": {"ratio": None}},
            "retention": {"status": "ok" if at30 is not None else "unknown", "at_30s": at30,
                          "segments_status": "ok" if segs else "unknown", "segments": segs, "biggest_drops": ["seg01"] if segs else []},
            "traffic": {"status": "ok", "sources": [{"source": top[0], "views": top[1]}]},
            "title_and_thumbnail": {"title_history": [{"title": title, "first_seen": "x"}] * titles}}


class GrowthNotes(unittest.TestCase):
    TODAY = dt.date(2026, 12, 1)

    def test_every_claim_is_tagged_and_three_tries(self):
        reports = [rep("a" * 11, "One", "2026-10-02T10:00:00Z", 100, 0.5),
                   rep("b" * 11, "Two", "2026-11-05T10:00:00Z", 300, 0.6, drop="cold open", top=("YT_SEARCH", 400)),
                   rep("c" * 11, "Three", "2026-11-20T10:00:00Z", 500, 0.7, titles=2),
                   rep("c" * 11, "Three", "2026-11-20T10:00:00Z", 50, 0.1, milestone="48h"),
                   rep("d" * 11, "Later", "2026-12-02T10:00:00Z", 9, 0.9)]
        notes = growth.build(reports, "2026-11", self.TODAY)
        self.assertEqual((notes["videos_considered"], notes["videos_this_month"]), (3, 2))
        for c in notes["findings"]:
            self.assertEqual(c["tag"], growth.DATA)
        for c in notes["docs"]:
            self.assertRegex(c["tag"], r"^\[verified: https://support\.google\.com/youtube/answer/\d+\]$")
        for c in notes["inferences"]:
            self.assertEqual(c["tag"], growth.INFER)
        self.assertEqual(len(notes["try_next"]), 3)
        for c in notes["try_next"]:
            self.assertTrue(c["tag"].startswith("[inference]"))
        joined = " ".join(c["text"] for c in notes["findings"])
        self.assertIn("\"Three\" at 28d: 500 views", joined)  # the most mature report wins
        self.assertIn("Rank correlation", joined)
        self.assertEqual(growth.spearman([0.5, 0.6, 0.7], [100, 300, 500]), 1.0)
        self.assertTrue(any("first 30 seconds" in c["text"] for c in notes["inferences"]))
        self.assertTrue(any("Search brings" in c["text"] for c in notes["try_next"]))
        self.assertIn(growth.DOCS["titles"][1], json.dumps(notes["docs"]))
        txt = growth.text(notes)
        self.assertIn("Try in the next video:", txt)
        self.assertIn("3. ", txt)

    def test_no_data_says_unknown_and_invents_no_numbers(self):
        notes = growth.build([], "2026-11", self.TODAY)
        self.assertEqual(notes["findings"], [])
        self.assertTrue(any("no per-video report" in u for u in notes["unknown"]))
        self.assertEqual(len(notes["try_next"]), 3)
        self.assertNotRegex(json.dumps(notes["try_next"]), r"\d+%")

    def test_too_few_videos_for_a_correlation(self):
        notes = growth.build([rep("a" * 11, "One", "2026-11-02T10:00:00Z", 100, None)], "2026-11", self.TODAY)
        self.assertTrue(any("fewer than 3" in u for u in notes["unknown"]))
        self.assertTrue(any("retention of" in u for u in notes["unknown"]))
        self.assertEqual(notes["inferences"], [])
        with self.assertRaises(ValueError):
            growth.build([], "2026-13", self.TODAY)

    def test_stored_growth_via_cli(self):
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "a.sqlite")
            out = io.StringIO()
            self.assertEqual(cli.run(["--store", path, "growth", "--month", "2026-11", "--stored"], out=out), 1)
            self.assertEqual(json.loads(out.getvalue())["status"], "not_found")
            out = io.StringIO()
            cli.run(["--store", path, "growth", "--month", "nope"], out=out)
            self.assertEqual(json.loads(out.getvalue())["status"], "refused")
            out = io.StringIO()
            self.assertEqual(cli.run(["--store", path, "growth", "--month", "2026-11"], out=out), 0)
            self.assertIn("Try in the next video", json.loads(out.getvalue())["text"])


if __name__ == "__main__":
    unittest.main()
