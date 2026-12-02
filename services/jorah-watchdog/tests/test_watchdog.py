import io
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cronwatch  # noqa: E402
import watchdog  # noqa: E402

TOKEN = "123456:TEST-token-not-real-ABCDEFGHIJKLMNOPQRSTUV"


class Systemd:
    """Stand-in for `systemctl show`: everything up unless a test changes it."""

    def __init__(self):
        self.units = {
            "openclaw-gateway.service": {"ActiveState": "active", "SubState": "running"},
            "jorah-projects.timer": {"LoadState": "loaded", "ActiveState": "active"},
            "jorah-projects.service": {"Result": "success"},
            "jorah-cron-watch.service": {"LoadState": "loaded"},
        }

    def __call__(self, unit, props):
        found = self.units.get(unit)
        return None if found is None else {p: found.get(p, "") for p in props}


class Telegram:
    def __init__(self):
        self.sent = []
        self.fail = False

    def __call__(self, request, timeout):
        if self.fail:
            raise urllib.error.URLError("network down")
        self.sent.append({k: v[0] for k, v in urllib.parse.parse_qs(request.data.decode()).items()})
        self.urls = getattr(self, "urls", []) + [request.full_url]
        return io.BytesIO(json.dumps({"ok": True}).encode())


class Watchdog(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "conf").write_text(json.dumps({"chat_id": "42", "gateway_port": 43181}))
        (self.dir / "token").write_text(TOKEN + "\n")
        self.systemd = Systemd()
        self.telegram = Telegram()
        self.ready = True
        self.now = 1_800_000_000.0
        self.lines = []
        watchdog.log = self.lines.append
        watchdog.readyz = lambda port, timeout=5: self.ready
        # The cron watch runs just before each check (Wants=/After=) and writes a fresh report.
        self.cron = {"status": "ok", "summary": "newest heartbeat: heartbeat-main at 07:46"}
        self.cron_path = self.dir / "cron.json"
        self.cron_given = True
        self.default_report = cronwatch.REPORT
        cronwatch.REPORT = str(self.dir / "default-cron.json")
        self.addCleanup(setattr, cronwatch, "REPORT", self.default_report)

    def run_check(self, minutes_later=5, command="check", token=True, extra=()):
        self.now += minutes_later * 60
        if self.cron is not None:
            self.cron_path.write_text(json.dumps({"checked_at": self.now, **self.cron}))
        args = [command, "--conf", str(self.dir / "conf"), "--state", str(self.dir / "state.json"),
                "--token-file", str(self.dir / ("token" if token else "missing")), *extra]
        if self.cron_given:
            args += ["--cron-report", str(self.cron_path)]
        return watchdog.main(args, now=self.now, show=self.systemd, opener=self.telegram)

    def texts(self):
        return [m["text"] for m in self.telegram.sent]

    def test_all_fine_sends_nothing(self):
        for _ in range(12):
            self.run_check()
        self.assertEqual(self.telegram.sent, [])

    def test_gateway_down_alerts_once_after_ten_minutes_then_says_back(self):
        self.run_check()
        self.systemd.units["openclaw-gateway.service"] = {"ActiveState": "failed", "SubState": "failed"}
        self.run_check()  # 0 min down
        self.run_check()  # 5 min
        self.assertEqual(self.telegram.sent, [])
        self.run_check()  # 10 min
        self.run_check()  # 15 min
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertIn("Jorah (the Gateway) has been down", self.texts()[0])
        self.assertIn("failed (failed)", self.texts()[0])
        self.assertEqual(self.telegram.sent[0]["chat_id"], "42")
        self.systemd.units["openclaw-gateway.service"] = {"ActiveState": "active", "SubState": "running"}
        self.run_check()
        self.assertEqual(len(self.telegram.sent), 2)
        self.assertIn("Back: Jorah (the Gateway) is up again, after 20 min down", self.texts()[1])
        self.run_check()
        self.assertEqual(len(self.telegram.sent), 2)

    def test_a_restart_shorter_than_the_threshold_is_quiet(self):
        self.run_check()
        self.ready = False  # the 6-hourly restart: up again within a minute
        self.run_check(minutes_later=1)
        self.ready = True
        self.run_check(minutes_later=4)
        self.ready = False
        self.run_check(minutes_later=5)
        self.ready = True
        self.run_check(minutes_later=5)
        self.assertEqual(self.telegram.sent, [])

    def test_not_ready_counts_as_down(self):
        self.ready = False
        for _ in range(4):
            self.run_check()
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertIn("doesn't say ready", self.texts()[0])

    def test_reminds_every_six_hours_while_down(self):
        self.systemd.units["jorah-projects.service"] = {"Result": "exit-code"}
        for _ in range(int(13 * 60 / 5)):
            self.run_check()
        alerts = [t for t in self.texts() if "project runner" in t]
        self.assertEqual(len(alerts), 3)  # at 20 min, then 6 h and 12 h later
        self.assertIn("ended with exit-code", alerts[0])
        self.assertIn("still", alerts[1])

    def test_unreadable_systemd_counts_as_down(self):
        del self.systemd.units["openclaw-gateway.service"]
        for _ in range(4):
            self.run_check()
        self.assertIn("systemd didn't answer", self.texts()[0])

    def test_no_runner_installed_is_not_watched(self):
        self.systemd.units["jorah-projects.timer"] = {"LoadState": "not-found", "ActiveState": "inactive"}
        for _ in range(8):
            self.run_check()
        self.assertEqual(self.telegram.sent, [])

    def test_a_long_gap_is_reported_afterwards(self):
        self.run_check()
        self.run_check(minutes_later=8 * 60)
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertIn("no check ran from", self.texts()[0])
        self.assertIn("(8 h 00 min)", self.texts()[0])

    def test_a_failed_send_is_retried_at_the_next_check(self):
        self.systemd.units["openclaw-gateway.service"] = {"ActiveState": "inactive", "SubState": "dead"}
        self.telegram.fail = True
        for _ in range(4):
            self.run_check()
        self.assertEqual(self.telegram.sent, [])
        self.assertIn("Telegram unreachable: URLError", self.lines)
        self.telegram.fail = False
        self.run_check()
        self.assertEqual(len(self.telegram.sent), 1)

    def test_without_a_token_it_watches_but_sends_nothing(self):
        self.systemd.units["openclaw-gateway.service"] = {"ActiveState": "failed", "SubState": "failed"}
        for _ in range(4):
            self.assertEqual(self.run_check(token=False), 0)
        self.assertEqual(self.telegram.sent, [])
        self.assertTrue(any("no bot token yet" in line for line in self.lines))
        self.assertEqual(self.run_check(command="test", token=False), 3)

    def test_the_token_never_reaches_the_log_or_the_state(self):
        self.systemd.units["openclaw-gateway.service"] = {"ActiveState": "failed", "SubState": "failed"}
        self.telegram.fail = True
        for _ in range(4):
            self.run_check()
        self.telegram.fail = False
        self.run_check()
        self.run_check(command="test")
        everything = "\n".join(self.lines) + (self.dir / "state.json").read_text()
        self.assertNotIn(TOKEN, everything)
        self.assertNotIn(TOKEN.split(":")[1], everything)

    def cron_failing(self):
        self.cron = {"status": "failing", "summary": 'the Gateway logged "[cron] failed to start: Error: '
                                                     'Cron receipt authority is unavailable" at 02:13'}

    def test_cron_failing_alerts_after_ten_minutes_with_the_reason_then_says_back(self):
        self.run_check()
        self.cron_failing()
        self.run_check()
        self.run_check()
        self.assertEqual(self.telegram.sent, [])
        self.run_check()
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertIn("the Gateway's scheduler (hourly heartbeats, Dreaming) has been down", self.texts()[0])
        self.assertIn("[cron] failed to start", self.texts()[0])
        self.cron = {"status": "ok", "summary": "fine"}
        self.run_check()
        self.assertEqual(len(self.telegram.sent), 2)
        self.assertIn("Back: the Gateway's scheduler", self.texts()[1])

    def test_cron_pending_keeps_an_alert_and_never_says_back(self):
        # The 6-hourly restart, or a stopped Gateway, while cron is broken: no false "Back".
        self.cron_failing()
        for _ in range(4):
            self.run_check()
        self.assertEqual(len(self.telegram.sent), 1)
        self.cron = {"status": "pending", "summary": "the Gateway started 40 s ago"}
        for _ in range(6):
            self.run_check()
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertTrue(any(line.startswith("cron: pending, state kept") for line in self.lines))
        self.cron_failing()
        self.run_check()
        self.assertEqual(len(self.telegram.sent), 1)  # the same outage, not a new alert
        self.cron = {"status": "ok", "summary": "fine"}
        self.run_check()
        self.assertIn("Back: the Gateway's scheduler", self.texts()[-1])

    def test_cron_pending_from_the_start_is_quiet(self):
        self.cron = {"status": "pending", "summary": "the Gateway has been up only since 07:43"}
        for _ in range(12):
            self.run_check()
        self.assertEqual(self.telegram.sent, [])

    def test_cron_unknown_counts_as_down(self):
        self.cron = {"status": "unknown", "summary": "couldn't read the cron receipts (OperationalError: x)"}
        for _ in range(3):
            self.run_check()
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertIn("unknown: couldn't read the cron receipts", self.texts()[0])

    def test_a_stale_or_missing_cron_report_counts_as_unknown(self):
        self.run_check()
        self.cron = None  # the cron watch stopped writing
        for _ in range(6):
            self.run_check()
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertIn("unknown: the cron watch's newest report is from", self.texts()[0])
        self.cron_path.unlink()
        self.run_check()
        self.assertIn("unknown: no report from the cron watch", "\n".join(self.lines))

    def test_cron_is_watched_only_while_its_unit_is_installed(self):
        self.cron_given = False  # the real default path, here an empty temp file name
        self.systemd.units["jorah-cron-watch.service"] = {"LoadState": "not-found"}
        for _ in range(4):
            self.run_check()
        self.assertEqual(self.telegram.sent, [])
        self.assertNotIn("cron", json.loads((self.dir / "state.json").read_text())["checks"])
        self.systemd.units["jorah-cron-watch.service"] = {"LoadState": "loaded"}
        for _ in range(3):
            self.run_check()
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertIn("no report from the cron watch", self.texts()[0])

    def test_check_dry_run_sends_and_saves_nothing(self):
        self.cron_failing()
        for _ in range(3):
            self.assertEqual(self.run_check(extra=["--dry-run"]), 0)
        self.assertEqual(self.telegram.sent, [])
        self.assertFalse((self.dir / "state.json").exists())
        self.assertIn("0 message(s) due; dry run, nothing sent or saved", self.lines)

    def test_test_command_sends_one_message(self):
        self.assertEqual(self.run_check(command="test"), 0)
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertIn("Test from Jorah's watchdog", self.texts()[0])


SEC = 1_000_000  # systemd's monotonic timestamps are in microseconds


class RestartCause(unittest.TestCase):
    """Each check records a new Gateway run with its cause, read from systemd only."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "conf").write_text(json.dumps({"chat_id": "42", "gateway_port": 43181}))
        self.systemd = Systemd()
        self.now = 1_800_000_000.0
        self.mono = 3 * 86400 * SEC  # systemd has been up for 3 days
        self.lines = []
        watchdog.log = self.lines.append
        watchdog.readyz = lambda port, timeout=5: True
        self.cron_path = self.dir / "cron.json"
        self.gateway_run("inv-0", started=self.mono - 3600 * SEC)
        self.systemd.units[watchdog.RECYCLE_UNIT] = {"LoadState": "loaded",
                                                     "ExecMainStartTimestampMonotonic": "0",
                                                     "ExecMainExitTimestampMonotonic": "0"}
        self.systemd.units[watchdog.RECYCLE_TIMER] = {"LastTriggerUSecMonotonic": "0"}

    def gateway_run(self, invocation, started, restarts=0, active="active", status="0"):
        self.systemd.units[watchdog.GATEWAY_UNIT] = {
            "ActiveState": active, "SubState": "running" if active == "active" else "auto-restart",
            "InvocationID": invocation, "ExecMainStartTimestampMonotonic": str(started),
            "NRestarts": str(restarts), "ExecMainCode": "exited", "ExecMainStatus": status}

    def check(self, minutes_later=5):
        self.now += minutes_later * 60
        self.mono += minutes_later * 60 * SEC
        self.cron_path.write_text(json.dumps({"checked_at": self.now, "status": "ok", "summary": "ok"}))
        return watchdog.main(["check", "--conf", str(self.dir / "conf"), "--state", str(self.dir / "state.json"),
                              "--token-file", str(self.dir / "missing"), "--cron-report", str(self.cron_path)],
                             now=self.now, show=self.systemd, opener=None, mono=self.mono)

    def starts(self):
        return json.loads((self.dir / "state.json").read_text())["gateway"]["starts"]

    def test_the_first_check_sets_a_baseline_and_records_nothing(self):
        self.check()
        self.check()
        self.assertEqual(self.starts(), [])
        self.assertFalse(any(line.startswith("gateway start:") for line in self.lines))

    def test_a_restart_inside_a_timer_started_recycle_is_the_recycle(self):
        self.check()
        trigger = self.mono + 60 * SEC
        self.systemd.units[watchdog.RECYCLE_TIMER]["LastTriggerUSecMonotonic"] = str(trigger)
        self.systemd.units[watchdog.RECYCLE_UNIT].update(
            ExecMainStartTimestampMonotonic=str(trigger + 50_000),
            ExecMainExitTimestampMonotonic=str(trigger + 70 * SEC))
        self.gateway_run("inv-1", started=trigger + 5 * SEC)
        self.check()
        [entry] = self.starts()
        self.assertEqual(entry["cause"], "recycle-timer")
        # The wall time is the start's, not the check's: 4 min 55 s before this check.
        self.assertEqual(entry["at"], round(self.now - 235))
        self.assertIn("cause=recycle-timer", "\n".join(self.lines))

    def test_a_still_running_recycle_counts_up_to_now(self):
        self.check()
        trigger = self.mono + 60 * SEC
        self.systemd.units[watchdog.RECYCLE_TIMER]["LastTriggerUSecMonotonic"] = str(trigger)
        # Still running: the exit time is from an earlier run, before its start.
        self.systemd.units[watchdog.RECYCLE_UNIT].update(
            ExecMainStartTimestampMonotonic=str(trigger), ExecMainExitTimestampMonotonic=str(SEC))
        self.gateway_run("inv-1", started=trigger + 200 * SEC)
        self.check()
        self.assertEqual(self.starts()[0]["cause"], "recycle-timer")

    def test_the_recycle_service_started_by_hand_is_recycle_manual(self):
        self.check()
        self.systemd.units[watchdog.RECYCLE_TIMER]["LastTriggerUSecMonotonic"] = str(self.mono - 2 * 3600 * SEC)
        self.systemd.units[watchdog.RECYCLE_UNIT].update(
            ExecMainStartTimestampMonotonic=str(self.mono + 10 * SEC),
            ExecMainExitTimestampMonotonic=str(self.mono + 60 * SEC))
        self.gateway_run("inv-1", started=self.mono + 15 * SEC)
        self.check()
        self.assertEqual(self.starts()[0]["cause"], "recycle-manual")

    def test_a_restart_outside_the_recycle_is_manual(self):
        self.check()
        self.gateway_run("inv-1", started=self.mono + 30 * SEC)
        self.check()
        [entry] = self.starts()
        self.assertEqual(entry["cause"], "manual")

    def test_systemds_restart_after_a_failure_is_a_crash_with_the_exit_seen(self):
        self.check()
        self.gateway_run("inv-0", started=self.mono - 3600 * SEC, active="activating", status="1")
        self.check()
        self.gateway_run("inv-1", started=self.mono + 10 * SEC, restarts=1)
        self.check()
        [entry] = self.starts()
        self.assertEqual(entry["cause"], "crash")
        self.assertIn("exited status 1", entry["detail"])

    def test_a_crash_between_checks_says_the_exit_is_unknown(self):
        self.check()
        self.gateway_run("inv-1", started=self.mono + 10 * SEC, restarts=2)
        self.check()
        [entry] = self.starts()
        self.assertEqual(entry["cause"], "crash")
        self.assertIn("exit code unknown", entry["detail"])

    def test_a_start_just_after_systemd_came_up_is_the_boot(self):
        self.check()
        self.mono = 60 * SEC  # the WSL2 VM restarted: the kernel's clock starts again
        self.systemd.units[watchdog.MANAGER] = {"UserspaceTimestampMonotonic": str(6 * SEC)}
        self.gateway_run("inv-1", started=20 * SEC)
        self.check()
        self.assertEqual(self.starts()[0]["cause"], "boot")

    def test_a_restarted_distro_on_a_running_wsl_kernel_is_the_boot(self):
        # `wsl --terminate jorah` while the VM stays up: systemd starts late on the shared kernel clock.
        self.check()
        self.systemd.units[watchdog.MANAGER] = {"UserspaceTimestampMonotonic": str(self.mono)}
        self.gateway_run("inv-1", started=self.mono + 40 * SEC)
        self.check()
        self.assertEqual(self.starts()[0]["cause"], "boot")

    def test_a_start_long_after_systemd_came_up_is_not_the_boot(self):
        self.check()
        self.systemd.units[watchdog.MANAGER] = {"UserspaceTimestampMonotonic": str(6 * SEC)}
        self.gateway_run("inv-1", started=self.mono + 40 * SEC)
        self.check()
        self.assertEqual(self.starts()[0]["cause"], "manual")

    def test_a_start_late_in_a_recycle_window_says_it_may_be_a_deploy(self):
        self.check()
        trigger = self.mono + 10 * SEC
        self.systemd.units[watchdog.RECYCLE_TIMER]["LastTriggerUSecMonotonic"] = str(trigger)
        self.systemd.units[watchdog.RECYCLE_UNIT].update(
            ExecMainStartTimestampMonotonic=str(trigger), ExecMainExitTimestampMonotonic=str(SEC))
        self.gateway_run("inv-1", started=trigger + 600 * SEC)
        self.check(minutes_later=15)
        [entry] = self.starts()
        self.assertEqual(entry["cause"], "recycle-timer")
        self.assertIn("10 min into the recycle window", entry["detail"])
        self.assertIn("deploy", entry["detail"])

    def test_a_first_try_recycle_has_no_hedge(self):
        self.check()
        trigger = self.mono + 10 * SEC
        self.systemd.units[watchdog.RECYCLE_TIMER]["LastTriggerUSecMonotonic"] = str(trigger)
        self.systemd.units[watchdog.RECYCLE_UNIT].update(
            ExecMainStartTimestampMonotonic=str(trigger), ExecMainExitTimestampMonotonic=str(trigger + 90 * SEC))
        self.gateway_run("inv-1", started=trigger + 30 * SEC)
        self.check()
        self.assertEqual(self.starts()[0]["detail"], "the 6-hourly recycle")

    def test_no_start_time_is_unknown_never_a_guess(self):
        self.check()
        self.gateway_run("inv-1", started=0)
        self.check()
        self.assertEqual(self.starts()[0]["cause"], "unknown")

    def test_the_timer_only_recycle_unit(self):
        # Since December 2026 the timer starts jorah-gateway-recycle-auto.service, which restarts only
        # when needed; jorah-gateway-recycle.service is the by-hand restart.
        self.check()
        trigger = self.mono + 60 * SEC
        self.systemd.units[watchdog.RECYCLE_TIMER]["LastTriggerUSecMonotonic"] = str(trigger)
        self.systemd.units[watchdog.RECYCLE_AUTO_UNIT] = {
            "LoadState": "loaded", "ExecMainStartTimestampMonotonic": str(trigger + SEC),
            "ExecMainExitTimestampMonotonic": str(trigger + 90 * SEC)}
        self.gateway_run("inv-1", started=trigger + 20 * SEC)
        self.check()
        self.assertEqual(self.starts()[-1]["cause"], "recycle-timer")
        # The same unit started by hand, far from the timer's trigger.
        start = self.mono + 60 * SEC
        self.systemd.units[watchdog.RECYCLE_AUTO_UNIT].update(
            ExecMainStartTimestampMonotonic=str(start), ExecMainExitTimestampMonotonic=str(start + 90 * SEC))
        self.gateway_run("inv-2", started=start + 20 * SEC)
        self.check()
        self.assertEqual(self.starts()[-1]["cause"], "recycle-manual")
        # A skipped auto run (nothing needed) and a deploy after it: manual.
        self.gateway_run("inv-3", started=self.mono + 60 * SEC)
        self.check()
        self.assertEqual(self.starts()[-1]["cause"], "manual")

    def test_no_recycle_installed_still_tells_manual_from_crash(self):
        del self.systemd.units[watchdog.RECYCLE_UNIT]
        self.systemd.units[watchdog.RECYCLE_UNIT] = {"LoadState": "not-found"}
        self.check()
        self.gateway_run("inv-1", started=self.mono + 30 * SEC)
        self.check()
        self.assertEqual(self.starts()[0]["cause"], "manual")

    def test_systemd_not_answering_records_nothing_and_keeps_the_baseline(self):
        self.check()
        del self.systemd.units[watchdog.GATEWAY_UNIT]
        self.check()
        self.gateway_run("inv-0", started=self.mono - 3600 * SEC)
        self.check()
        self.assertEqual(self.starts(), [])

    def test_systemd_255_values_from_the_pc(self):
        # As `systemctl show` printed them on the PC on 2026-11-30: the timer's last trigger as a span,
        # the recycle started by hand at 21:53:15 and the Gateway inside it.
        self.assertEqual(watchdog._usec({"x": "1w 2d 11h 43min 26.385059s"}, "x"), 819_806_385_059)
        self.assertEqual(watchdog._usec({"x": "825176756079"}, "x"), 825_176_756_079)
        self.assertIsNone(watchdog._usec({"x": "0"}, "x"))
        self.assertIsNone(watchdog._usec({"x": "n/a"}, "x"))
        cause = watchdog.start_cause(
            {"ExecMainStartTimestampMonotonic": "825176756079", "NRestarts": "0"},
            {"ExecMainStartTimestampMonotonic": "825172579347", "ExecMainExitTimestampMonotonic": "825223031714"},
            {"LastTriggerUSecMonotonic": "1w 2d 11h 43min 26.385059s"}, 826_757_510_000)
        self.assertEqual(cause[0], "recycle-manual")
        cause = watchdog.start_cause(
            {"ExecMainStartTimestampMonotonic": "819820000000", "NRestarts": "0"},
            {"ExecMainStartTimestampMonotonic": "819806390000", "ExecMainExitTimestampMonotonic": "819870000000"},
            {"LastTriggerUSecMonotonic": "1w 2d 11h 43min 26.385059s"}, 826_757_510_000)
        self.assertEqual(cause[0], "recycle-timer")

    def test_a_numeric_exit_code_reads_as_words(self):
        self.check()
        self.gateway_run("inv-0", started=self.mono - 3600 * SEC, active="failed", status="9")
        self.systemd.units[watchdog.GATEWAY_UNIT]["ExecMainCode"] = "2"
        self.check()
        self.gateway_run("inv-1", started=self.mono + 10 * SEC, restarts=1)
        self.check()
        self.assertIn("killed status 9", self.starts()[0]["detail"])

    def test_starts_command_counts_the_last_days_by_cause(self):
        self.check()
        for n, cause_started in enumerate([30, 40]):
            self.gateway_run(f"inv-{n + 1}", started=self.mono + cause_started * SEC)
            self.check()
        out = io.StringIO()
        sys.stdout, saved = out, sys.stdout
        try:
            watchdog.main(["starts", "--state", str(self.dir / "state.json")], now=self.now)
        finally:
            sys.stdout = saved
        self.assertIn("by cause: manual 2", out.getvalue())
        self.assertEqual(watchdog.starts_summary({"gateway": {"starts": self.starts()}}, self.now + 8 * 86400), {})


if __name__ == "__main__":
    unittest.main()
