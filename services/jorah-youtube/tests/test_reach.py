"""Thumbnail impressions and CTR from the Reporting API's reach report, on fixtures: the CSV, reissued
reports, the reach job commands (nothing is created or deleted without --confirm), and unknown handling
(no job, a failed download, a day not posted yet are unknown, never 0). No network, no Google libraries."""
import datetime as dt
import gzip
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from jorah_youtube import growth, reach, report, store  # noqa: E402
from test_cli import OLD, VID, HttpError  # noqa: E402
from test_insights import RECORDED, Base, an, lifetime, svc, yt  # noqa: E402

HEADER = "date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
URL = reach.DOWNLOAD_PREFIX + "CHANNEL/r{}?alt=media"


def csv_day(day, rows):
    return (HEADER + "".join(f"{day.replace('-', '')},UCx,{v},{i},{c}\n" for v, i, c in rows)).encode()


class Call:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeReporting:
    """jobs().list/create/delete, jobs().reports().list and downloads by URL; records every change."""

    def __init__(self, jobs=(), reports=(), files=None):
        self.jobs_, self.reports_, self.files, self.changes, self.downloads = list(jobs), list(reports), files or {}, [], []

    def jobs(self):
        return self

    def list(self, **kw):
        if "jobId" in kw:
            return Call(lambda: {"reports": [r for r in self.reports_ if r["_job"] == kw["jobId"]]})
        return Call(lambda: {"jobs": self.jobs_})

    def reports(self):
        return self

    def create(self, body):
        def go():
            self.changes.append(("create", body))
            job = {"id": "job-new", "reportTypeId": body["reportTypeId"], "name": body["name"], "createTime": "2026-11-21T09:00:00Z"}
            self.jobs_.append(job)
            return job
        return Call(go)

    def delete(self, jobId):  # noqa: N803 - the API's name
        def go():
            self.changes.append(("delete", jobId))
            self.jobs_ = [j for j in self.jobs_ if j["id"] != jobId]
            return {}
        return Call(go)

    def fetch(self, url):
        self.downloads.append(url)
        f = self.files[url]
        if isinstance(f, Exception):
            raise f
        return f


JOB = {"id": "job-1", "reportTypeId": reach.REPORT_TYPE, "name": reach.JOB_NAME, "createTime": "2026-11-21T09:00:00Z"}


def rpt(n, day, created="2026-11-25T10:00:00Z", job="job-1"):
    return {"_job": job, "id": f"r{n}", "jobId": job, "startTime": f"{day}T08:00:00Z", "endTime": "x",
            "createTime": created, "downloadUrl": URL.format(n)}


class Csv(unittest.TestCase):
    def test_header_only_day_is_an_empty_day(self):
        self.assertEqual(reach.parse(HEADER.encode(), "2026-11-20"), ({}, 0))

    def test_rows_gzip_bom_duplicates_and_bad_rows(self):
        raw = ("﻿" + HEADER + f"20261120,UCx,{VID},100,0.05\n20261120,UCx,{VID},300,0.01\n"
               f"20261120,UCx,,40,0.1\n20261121,UCx,{OLD},5,0.1\n20261120,UCx,{OLD},1.5,0.1\n20261120,UCx,{OLD},7,\n").encode()
        rows, skipped = reach.parse(gzip.compress(raw), "2026-11-20")
        # 100 at 5% and 300 at 1% → 400 impressions, 8 clicks → 2%; an empty CTR stays unknown.
        self.assertEqual(rows, {VID: (400, 0.02), OLD: (7, None)})
        self.assertEqual(skipped, 3)  # a deleted video, another day, a fractional count

    def test_columns_are_read_by_name_and_a_missing_one_refuses(self):
        raw = f"video_thumbnail_impressions_ctr,video_id,extra,date,video_thumbnail_impressions\n0.1,{VID},z,2026-11-20,10\n".encode()
        self.assertEqual(reach.parse(raw, "2026-11-20")[0], {VID: (10, 0.1)})
        with self.assertRaises(reach.BadReport):
            reach.parse(b"date,video_id,video_thumbnail_impressions\n", "2026-11-20")
        with self.assertRaises(reach.BadReport):
            reach.parse(b"\xff\xfe", "2026-11-20")


class Import(Base):
    NOW = dt.datetime(2026, 11, 26, 6, 0, tzinfo=dt.timezone.utc)

    def run_import(self, rep, now=None):
        st = store.Store(self.path)
        try:
            from jorah_youtube import cli
            return reach.import_reports(rep, st, 1, now or self.NOW, cli.classify, fetch=rep.fetch)
        finally:
            st.close()

    def window(self, vid, start, end, today):
        st = store.Store(self.path)
        try:
            return reach.window(st, vid, start, end, today)
        finally:
            st.close()

    def test_no_job_is_unknown_and_nothing_is_created(self):
        rep = FakeReporting()
        r = self.run_import(rep)
        self.assertEqual(r["status"], "no_job")
        self.assertIn("reach-job create --confirm", r["reason"])
        self.assertEqual(rep.changes, [])
        w = self.window(VID, "2026-11-20", "2026-11-22", self.NOW.date())
        self.assertEqual((w["status"], w["impressions"], w["impressions_ctr"]), ("no_job", None, None))

    def test_import_reissue_and_missing_row_counts_as_no_impressions(self):
        files = {URL.format(1): csv_day("2026-11-20", [(VID, 1000, 0.04), (OLD, 10, 0.1)]),
                 URL.format(2): csv_day("2026-11-21", [(VID, 999, 0.5)]),          # the old issue of 11-21
                 URL.format(3): csv_day("2026-11-21", [(OLD, 3, 0.0)]),            # its reissue: VID has no row
                 URL.format(4): csv_day("2026-11-22", [(VID, 3000, 0.02)])}
        rep = FakeReporting([JOB], [rpt(1, "2026-11-20"), rpt(2, "2026-11-21"), rpt(3, "2026-11-21", "2026-11-25T12:00:00Z"),
                                    rpt(4, "2026-11-22")], files)
        r = self.run_import(rep)
        self.assertEqual((r["status"], r["imported"], r["days"]), ("ok", 3, ["2026-11-20", "2026-11-21", "2026-11-22"]))
        self.assertNotIn(URL.format(2), rep.downloads)  # only the newest issue of a day is downloaded
        w = self.window(VID, "2026-11-20", "2026-11-22", self.NOW.date())
        self.assertEqual(w["status"], "ok")
        self.assertEqual((w["impressions"], w["days_without_row"]), (4000, 1))
        self.assertEqual(w["impressions_ctr"], round((1000 * 0.04 + 3000 * 0.02) / 4000, 4))
        self.assertEqual(w["ctr_unit_source"], "assumed")
        # A second run downloads nothing new; a later reissue of 11-20 replaces that day.
        self.assertEqual(self.run_import(rep)["imported"], 0)
        rep.reports_.append(rpt(5, "2026-11-20", "2026-11-27T10:00:00Z"))
        rep.files[URL.format(5)] = csv_day("2026-11-20", [(VID, 500, 0.04)])
        self.assertEqual(self.run_import(rep)["days"], ["2026-11-20"])
        self.assertEqual(self.window(VID, "2026-11-20", "2026-11-22", self.NOW.date())["impressions"], 3500)

    def test_failed_download_stays_unknown_and_is_retried(self):
        files = {URL.format(1): csv_day("2026-11-20", [(VID, 10, 0.1)]), URL.format(2): HttpError(500),
                 URL.format(3): b"not,a,reach,report\n"}
        rep = FakeReporting([JOB], [rpt(1, "2026-11-20"), rpt(2, "2026-11-21"), rpt(3, "2026-11-22")], files)
        r = self.run_import(rep)
        self.assertEqual((r["status"], r["imported"], r["failed_downloads"], r["bad_reports"]), ("unavailable", 1, 1, 1))
        w = self.window(VID, "2026-11-20", "2026-11-22", dt.date(2026, 11, 30))
        self.assertEqual((w["status"], w["impressions"], w["unknown_days"]), ("missing", None, ["2026-11-21", "2026-11-22"]))
        rep.files[URL.format(2)] = csv_day("2026-11-21", [])
        self.assertEqual(self.run_import(rep)["days"], ["2026-11-21"])  # retried; the bad 11-22 file isn't

    def test_pending_and_before_job(self):
        rep = FakeReporting([JOB], [rpt(1, "2026-11-20")], {URL.format(1): csv_day("2026-11-20", [(VID, 10, 0.1)])})
        self.run_import(rep)
        self.assertEqual(self.window(VID, "2026-11-20", "2026-11-22", dt.date(2026, 11, 23))["status"], "pending")
        # The job (created 11-21) has days from 10-22 on; earlier days are before it, not 0.
        w = self.window(OLD, "2026-10-20", "2026-10-22", dt.date(2026, 11, 26))
        self.assertEqual((w["status"], w["impressions"]), ("before_job", None))

    def test_ctr_unit(self):
        rep = FakeReporting([JOB], [rpt(1, "2026-11-20")], {URL.format(1): csv_day("2026-11-20", [(VID, 200, 4.5), (OLD, 100, 1.5)])})
        self.run_import(rep)
        w = self.window(VID, "2026-11-20", "2026-11-20", self.NOW.date())
        self.assertEqual((w["ctr_unit"], w["ctr_unit_source"], w["impressions_ctr"]), ("percent", "data", 0.045))
        code, r = self.cli(["ctr-unit", "--set", "ratio"])
        self.assertEqual((r["ctr_unit"], r["source"]), ("conflict", "set"))
        self.assertIsNone(self.window(VID, "2026-11-20", "2026-11-20", self.NOW.date())["impressions_ctr"])  # unknown, not wrong
        self.assertEqual(self.cli(["ctr-unit", "--set", "percent"])[1]["ctr_unit"], "percent")


class Jobs(Base):
    def services(self, rep):
        return {"reporting": lambda: rep}

    def test_create_needs_confirm_and_refuses_a_second_job(self):
        rep = FakeReporting()
        code, r = self.cli(["reach-job", "create"], self.services(rep))
        self.assertEqual((code, r["status"], r["dry_run"]), (0, "ok", True))
        self.assertEqual(rep.changes, [])
        code, r = self.cli(["reach-job", "create", "--confirm"], self.services(rep))
        self.assertEqual((r["status"], r["created"]["id"]), ("ok", "job-new"))
        self.assertEqual(rep.changes, [("create", {"reportTypeId": reach.REPORT_TYPE, "name": reach.JOB_NAME})])
        code, r = self.cli(["reach-job", "create", "--confirm"], self.services(rep))
        self.assertEqual((code, r["status"]), (1, "refused"))
        self.assertEqual(len(rep.changes), 1)
        self.assertEqual(self.cli(["reach-job", "status"], self.services(rep))[1]["coverage_from"], "2026-10-22")

    def test_delete_needs_confirm_and_only_removes_jorahs_job(self):
        other = {"id": "job-2", "reportTypeId": reach.REPORT_TYPE, "name": "someone-else", "createTime": "2026-11-01T00:00:00Z"}
        rep = FakeReporting([JOB, other])
        self.assertTrue(self.cli(["reach-job", "delete"], self.services(rep))[1]["dry_run"])
        self.assertEqual(rep.changes, [])
        code, r = self.cli(["reach-job", "delete", "--confirm"], self.services(rep))
        self.assertEqual((r["status"], r["deleted"]), ("ok", ["job-1"]))
        self.assertEqual(rep.changes, [("delete", "job-1")])
        self.assertEqual(self.cli(["reach-job", "delete", "--confirm"], self.services(rep))[1]["status"], "not_found")

    def test_a_listing_error_is_classified(self):
        class Broken(FakeReporting):
            def list(self, **kw):
                raise HttpError(401)
        code, r = self.cli(["reach-job", "status"], self.services(Broken()))
        self.assertEqual((code, r["status"]), (1, "signed_out"))


class Daily(Base):
    def services(self, rep):
        life = lifetime([[VID, 790, 3080.5, 231, 46.9, 4], [OLD, 300, 900.0, 180, 50.0, 1]])
        s = svc(yt(), an(life=life, sources=RECORDED["sources"], metrics=RECORDED["metrics"], retention=RECORDED["retention"]))
        s["reporting"] = lambda: rep
        return s

    def test_daily_imports_reach_and_the_report_compares_ctr_to_the_median(self):
        days = {"2026-11-01": [(OLD, 2000, 0.06)], "2026-11-02": [(OLD, 1000, 0.03)], "2026-11-03": [],
                "2026-11-20": [(VID, 1000, 0.02)], "2026-11-21": [(VID, 500, 0.02)], "2026-11-22": []}
        reports = [rpt(n, d) for n, d in enumerate(days)]
        files = {URL.format(n): csv_day(d, rows) for n, (d, rows) in enumerate(days.items())}
        job = {**JOB, "createTime": "2026-11-25T09:00:00Z"}  # history from 10-26
        rep = FakeReporting([job], reports, files)
        now = dt.datetime(2026, 11, 26, 4, 0, tzinfo=dt.timezone.utc)
        with mock.patch.object(reach, "google_fetch", lambda r: r.fetch):
            code, r = self.cli(["daily"], self.services(rep), now=now)
        self.assertEqual((code, r["status"], r["reach"]["status"], r["reach"]["imported"]), (0, "ok", "ok", 6))
        self.assertEqual(rep.changes, [])  # daily never creates or deletes a job
        old = self.cli(["report", "--video", OLD, "--milestone", "48h", "--stored"])[1]["report"]
        self.assertEqual((old["metrics"]["impressions"], old["metrics"]["impressions_ctr"]), (3000, 0.05))
        vid = self.cli(["report", "--video", VID, "--milestone", "48h", "--stored"])[1]
        m, b = vid["report"]["metrics"], vid["report"]["baseline"]
        self.assertEqual((m["impressions"], m["impressions_ctr"]), (1500, 0.02))
        self.assertEqual(vid["report"]["title_and_thumbnail"]["impressions_ctr"], 0.02)
        self.assertNotIn("impressions_ctr", vid["report"]["unknown"])
        self.assertEqual((b["impressions_ctr"]["channel_median"], b["impressions_ctr"]["ratio"]), (0.05, 0.4))
        self.assertIn("Thumbnail impressions 1,500 (channel median 3,000), click-through rate 2.0% (median 5.0%)", vid["text"])
        # diff shows the days this snapshot imported, per video.
        d = self.cli(["diff"])[1]["reach"]
        self.assertEqual((d["status"], len(d["new_days"])), ("ok", 6))
        self.assertIn({"day": "2026-11-22", "impressions": 0, "impressions_ctr": None}, d["per_video"][VID])

    def test_reach_failure_never_fails_the_snapshot_and_stays_unknown(self):
        class Down(FakeReporting):
            def list(self, **kw):
                raise HttpError(503)
        now = dt.datetime(2026, 11, 26, 4, 0, tzinfo=dt.timezone.utc)
        code, r = self.cli(["snapshot"], self.services(Down()), now=now)
        self.assertEqual((code, r["status"], r["reach"]["status"]), (0, "ok", "unavailable"))
        code, r = self.cli(["report", "--video", VID, "--milestone", "48h"], self.services(Down()), now=now)
        rep = r["report"]
        self.assertIsNone(rep["metrics"]["impressions"])
        self.assertIn("impressions", rep["unknown"])
        self.assertIn("Impressions and click-through rate: unknown (no_job", r["text"])
        self.assertEqual(self.cli(["diff"])[1]["reach"]["status"], "unavailable")

    def test_a_report_is_rebuilt_once_its_reach_days_arrive(self):
        rep = FakeReporting([JOB], [], {})
        now = dt.datetime(2026, 11, 26, 4, 0, tzinfo=dt.timezone.utc)
        with mock.patch.object(reach, "google_fetch", lambda r: r.fetch):
            self.cli(["daily"], self.services(rep), now=now)
            self.assertEqual(self.cli(["report", "--video", VID, "--milestone", "48h", "--stored"])[1]["report"]["reach"]["status"], "missing")
            for n, d in enumerate(("2026-11-20", "2026-11-21", "2026-11-22")):
                rep.reports_.append(rpt(n, d))
                rep.files[URL.format(n)] = csv_day(d, [(VID, 100, 0.1)])
            later = now + dt.timedelta(days=1)
            self.cli(["snapshot"], self.services(rep), now=later)
            due = self.cli(["due"], now=later)[1]["due"]
        self.assertIn({"video_id": VID, "milestone": "48h", "title": "Jorah reads my calendar", "rebuild": True}, due)


class Growth(unittest.TestCase):
    def test_ctr_findings_and_a_low_ctr_try(self):
        def r(vid, title, imp, ctr):
            return {"video_id": vid, "milestone": "28d", "partial": False, "video": {"id": vid, "title": title, "published": "2026-11-05T10:00:00Z"},
                    "metrics": {"views": 100, "avg_percentage_viewed": 40.0, "impressions": imp, "impressions_ctr": ctr},
                    "baseline": {"views": {"ratio": None}, "impressions_ctr": {"channel_median": 0.05}},
                    "retention": {"status": "unknown"}, "traffic": {"status": "unknown"}, "title_and_thumbnail": {"title_history": []}}
        notes = growth.build([r("a" * 11, "Good", 5000, 0.06), r("b" * 11, "Weak", 4000, 0.02), r("c" * 11, "Mid", 3000, 0.05)],
                             "2026-11", dt.date(2026, 12, 1))
        texts = [f["text"] for f in notes["findings"]]
        self.assertIn("Median impressions click-through rate over 3 video(s): 5.0%.", texts)
        self.assertTrue(any("\"Weak\"" in t["text"] and "2.0%" in t["text"] for t in notes["try_next"]))
        self.assertFalse(any("impressions and click-through rate" in u for u in notes["unknown"]))
        self.assertEqual(report.REACH, ("impressions", "impressions_ctr"))


if __name__ == "__main__":
    unittest.main()
