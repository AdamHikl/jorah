#!/usr/bin/env python3
"""Tells Adam on Telegram when Jorah's Gateway or the project runner is down, without the Gateway.

Jorah's own messages go through the Gateway, so when it is down he can't say so. This runs every five
minutes from jorah-watchdog.timer as the system user jorah-watchdog and talks to Telegram's Bot API
directly, with its own bot (the plan's "rescue bot", docs/plan/02-architecture.md). Adam asked for it
on 2026-11-18.

  check   Look at the Gateway, the runner and the cron watch's report (cronwatch.py, run just
          before by jorah-cron-watch.service), keep track in the state file, send what is due.
          --dry-run prints what it would send and saves nothing.
  daily   Once a day (jorah-daily-watch.timer): OpenClaw's security advisories against what runs
          (advisories.py), and the night's drift report from jorah-drift.service (drift.py).
          --dry-run prints what it would send and saves nothing.
  test    Send one test message, to show the bot and the chat work.
  status  Print the state file. Sends nothing.
  starts  Count the Gateway's starts of the last --days days (default 7) by cause, then list them.
          Each check records a new Gateway run with its cause, read from systemd (start_cause).

Rules: one alert per outage after it has lasted long enough, a reminder every 6 hours while it lasts,
one message when it's over. A check that can't be read counts as down, never as fine. When no check
ran for 30 minutes (the PC or WSL was off or asleep) it says so afterwards; while the PC is off
nothing can be sent at all. The bot token is never printed or logged.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import advisories  # noqa: E402
import cronwatch  # noqa: E402
import drift  # noqa: E402

DOWN_AFTER = {"gateway": 10 * 60, "runner": 20 * 60, "cron": 10 * 60}
NAMES = {"gateway": "Jorah (the Gateway)", "runner": "the project runner",
         "cron": "the Gateway's scheduler (hourly heartbeats, Dreaming)"}
CRON_UNIT = "jorah-cron-watch.service"
CRON_STALE_AFTER = 15 * 60
SKIP = object()  # not watched, or too early to tell: the state keeps what it had
REMIND_EVERY = 6 * 3600
GAP_AFTER = 30 * 60


def log(line):
    print(line, flush=True)


def systemd_show(unit, props):
    """A unit's properties from systemd, or None if systemd didn't answer. An empty unit (MANAGER)
    asks about systemd itself."""
    try:
        out = subprocess.run(["systemctl", "show"] + ([unit] if unit else []) + ["-p", ",".join(props)],
                             capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return dict(line.split("=", 1) for line in out.stdout.splitlines() if "=" in line)


def readyz(port, timeout=5):
    """True when the Gateway's /readyz on loopback says ready."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/readyz", timeout=timeout) as response:
            return json.loads(response.read(65536)).get("ready") is True
    except (OSError, ValueError, urllib.error.URLError):
        return False


def observe(show, ready, cron=None, now=None):
    """{check: what is wrong, or None when fine}. Unreadable counts as wrong. cron is
    (the cron watch's report, whether to watch it only while its unit is installed), or None."""
    found = {}
    gateway = show("openclaw-gateway.service", ["ActiveState", "SubState"])
    if gateway is None:
        found["gateway"] = "systemd didn't answer"
    elif gateway.get("ActiveState") != "active":
        found["gateway"] = f"the service is {gateway.get('ActiveState')} ({gateway.get('SubState')})"
    elif not ready():
        found["gateway"] = "it runs but doesn't say ready"
    else:
        found["gateway"] = None
    for name, problem in (("runner", runner_problem(show)),
                          ("cron", SKIP if cron is None else cron_problem(show, *cron, now))):
        if problem is not SKIP:
            found[name] = problem
    return found


def runner_problem(show):
    timer = show("jorah-projects.timer", ["LoadState", "ActiveState"])
    service = show("jorah-projects.service", ["Result"])
    if timer is not None and timer.get("LoadState") == "not-found":
        return SKIP  # no runner installed, nothing to watch
    if timer is None or service is None:
        return "systemd didn't answer"
    if timer.get("ActiveState") != "active":
        return f"its timer is {timer.get('ActiveState')}"
    if service.get("Result") not in ("success", ""):
        return f"its last tick ended with {service.get('Result')}"
    return None


def cron_problem(show, report, only_if_installed, now):
    """From the cron watch's report: None when fine, SKIP while it says "pending" (or isn't
    installed), otherwise what is wrong. A missing, stale or "unknown" report counts as wrong."""
    if only_if_installed:
        unit = show(CRON_UNIT, ["LoadState"])
        if unit is None:
            return "systemd didn't answer"
        if unit.get("LoadState") == "not-found":
            return SKIP
    if not report:
        return f"unknown: no report from the cron watch ({CRON_UNIT})"
    try:
        checked = float(report.get("checked_at") or 0)
    except (TypeError, ValueError):
        checked = 0
    if not checked or now - checked > CRON_STALE_AFTER:
        return ("unknown: the cron watch's newest report is from "
                f"{clock_text(checked)}" if checked else "unknown: the cron watch's report has no time")
    status, summary = report.get("status"), report.get("summary") or "no details"
    if status == "ok":
        return None
    if status == "pending":
        return SKIP
    if status == "failing":
        return summary
    return f"unknown: {summary}"


GATEWAY_UNIT = "openclaw-gateway.service"
RECYCLE_UNIT = "jorah-gateway-recycle.service"  # by hand: always restarts
RECYCLE_AUTO_UNIT = "jorah-gateway-recycle-auto.service"  # the timer's, since 2026-12: restarts only when needed
RECYCLE_TIMER = "jorah-gateway-recycle.timer"
MANAGER = ""  # `systemctl show` with no unit: systemd itself
GATEWAY_PROPS = ["InvocationID", "ExecMainStartTimestampMonotonic", "NRestarts", "ActiveState", "SubState",
                 "ExecMainCode", "ExecMainStatus"]
BOOT_WINDOW = 5 * 60  # a start this soon after systemd itself started is the boot
FIRST_TRY = 120  # a recycle restarts within this of its own start when its first try finds Jorah idle
TIMER_SLACK = 60  # the recycle service starting this close to its timer's trigger was started by the timer
STARTS_KEPT = 400  # about 4 weeks at today's rate; older starts drop off the state
EXIT_CODES = {"1": "exited", "2": "killed", "3": "dumped core", "exited": "exited", "killed": "killed",
              "dumped": "dumped core"}  # systemd's ExecMainCode, a number (CLD_*) or a name
CAUSES = ("recycle-timer", "recycle-manual", "crash", "boot", "manual", "unknown")


TIMESPAN_UNITS = {"y": 31_557_600, "month": 2_629_800, "w": 604_800, "d": 86_400, "h": 3600,
                  "min": 60, "s": 1, "ms": 0.001, "us": 0.000_001}


def _usec(props, key):
    """A systemd monotonic timestamp in microseconds, or None when absent, unset (0) or unreadable.
    Services give a plain number; a timer's LastTriggerUSecMonotonic comes as a span such as
    "1w 2d 11h 43min 26.385059s" (systemd 255)."""
    raw = str((props or {}).get(key) or "").strip()
    if raw.isdigit():
        return int(raw) or None
    total = 0.0
    for part in raw.split():
        number = part.rstrip("abcdefghijklmnopqrstuvwxyz")
        unit = part[len(number):]
        if unit not in TIMESPAN_UNITS:
            return None
        try:
            total += float(number) * TIMESPAN_UNITS[unit]
        except ValueError:
            return None
    return round(total * 1_000_000) or None


def start_cause(gateway, recycle, timer, mono_now, last_exit=None, manager=None, auto=None):
    """Why the Gateway's current run started: (cause, detail). It reads only systemd, as the watchdog
    may not read the journal. The watchdog itself never restarts the Gateway, so a failed health check
    is never a cause.

    recycle-timer   inside a run of jorah-gateway-recycle-auto.service (the timer's unit since December
                    2026, `auto`) or of jorah-gateway-recycle.service (the timer's unit before) that
                    the timer started
    recycle-manual  inside a run of either started by hand (systemctl start), not by the timer
                    A recycle run stays active through all its tries (up to about an hour while Jorah
                    is busy), so a start more than FIRST_TRY after the run began may be a later try or
                    a deploy that happened during the window; its detail says so.
    crash           systemd restarted it after it failed (Restart=on-failure, NRestarts > 0)
    boot            within 5 minutes of systemd starting (the PC or WSL came up). Measured from
                    systemd's own start (UserspaceTimestampMonotonic), not the kernel's: under WSL2
                    the distros share one kernel, so a restarted distro's systemd starts late on
                    that clock. Without the manager's answer it falls back to the kernel's start.
    manual          none of those: systemctl start/restart by hand, an installer or a deploy
    unknown         systemd didn't answer, or the start time is missing"""
    started = _usec(gateway, "ExecMainStartTimestampMonotonic")
    if started is None:
        return "unknown", "no start time from systemd"
    try:
        restarts = int(gateway.get("NRestarts") or 0)
    except (TypeError, ValueError):
        restarts = 0
    if restarts > 0:
        exit_text = (f"the run before ended with {last_exit}" if last_exit
                     else "exit code unknown: not seen by a check; see the Gateway's journal")
        return "crash", f"systemd restart {restarts} after a failure; {exit_text}"
    for run in (auto, recycle):
        if run is None:
            continue
        r_start, r_exit = _usec(run, "ExecMainStartTimestampMonotonic"), _usec(run, "ExecMainExitTimestampMonotonic")
        r_end = r_exit if r_exit is not None and r_start is not None and r_exit >= r_start else mono_now
        if r_start is not None and r_start <= started <= r_end:
            trigger = _usec(timer, "LastTriggerUSecMonotonic")
            late = started - r_start > FIRST_TRY * 1_000_000
            hedge = (f"; {round((started - r_start) / 60_000_000)} min into the recycle window,"
                     " so a later try or a deploy during it") if late else ""
            if trigger is not None and abs(r_start - trigger) <= TIMER_SLACK * 1_000_000:
                return "recycle-timer", "the 6-hourly recycle" + hedge
            return "recycle-manual", "the recycle service, started by hand" + hedge
    userspace = _usec(manager, "UserspaceTimestampMonotonic") or 0
    if 0 <= started - userspace <= BOOT_WINDOW * 1_000_000:
        return "boot", "the PC or WSL started"
    return "manual", "systemctl start/restart by hand, an installer or a deploy"


def track_start(state, show, now, mono_now):
    """Record a new Gateway run in state["gateway"]["starts"] with its cause. Returns the new entry, or
    None when nothing started since the last check (or systemd didn't say). Starts between two checks
    are seen only as the newest one; "crash" counts systemd's restarts in its detail."""
    gateway = show(GATEWAY_UNIT, GATEWAY_PROPS)
    if gateway is None:
        return None
    track = state.setdefault("gateway", {"invocation": None, "starts": [], "last_exit": None})
    if gateway.get("ActiveState") != "active" and gateway.get("ExecMainStatus") not in (None, "", "0"):
        # Seen down after a failure: keep the exit for the crash that systemd's restart will be.
        how = EXIT_CODES.get(str(gateway.get("ExecMainCode")), "exit")
        track["last_exit"] = f"{how} status {gateway.get('ExecMainStatus')}"
    invocation = gateway.get("InvocationID") or None
    if invocation is None or gateway.get("ActiveState") != "active" or invocation == track.get("invocation"):
        return None
    first = track.get("invocation") is None
    track["invocation"] = invocation
    started = _usec(gateway, "ExecMainStartTimestampMonotonic")
    if first:
        return None  # a baseline, not a start this watchdog saw happen
    runs = []
    for unit in (RECYCLE_UNIT, RECYCLE_AUTO_UNIT):
        run = show(unit, ["LoadState", "ExecMainStartTimestampMonotonic", "ExecMainExitTimestampMonotonic"])
        runs.append(None if run is not None and run.get("LoadState") == "not-found" else run)
    recycle, auto = runs
    timer = show(RECYCLE_TIMER, ["LastTriggerUSecMonotonic"]) if recycle is not None or auto is not None else None
    manager = show(MANAGER, ["UserspaceTimestampMonotonic"])
    cause, detail = start_cause(gateway, recycle, timer, mono_now, track.get("last_exit"), manager, auto)
    at = now - (mono_now - started) / 1_000_000 if started is not None and started <= mono_now else now
    entry = {"at": round(at), "cause": cause, "detail": detail}
    track["starts"] = (track.get("starts") or [])[-(STARTS_KEPT - 1):] + [entry]
    track["last_exit"] = None
    return entry


def starts_summary(state, now, days=7):
    """{cause: count} for the Gateway starts recorded in the last `days` days."""
    since = now - days * 86400
    counts = {}
    for entry in (state.get("gateway") or {}).get("starts") or []:
        if entry.get("at", 0) >= since:
            counts[entry.get("cause", "unknown")] = counts.get(entry.get("cause", "unknown"), 0) + 1
    return counts


def clock_text(ts):
    return time.strftime("%H:%M", time.localtime(ts))


def span_text(seconds):
    minutes = int(seconds // 60)
    if minutes < 90:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def step(state, found, now):
    """Advance the state for one check. Returns the messages that are due, each with what to mark."""
    due = []
    last = state.get("last_check")
    if last is not None and now - last > GAP_AFTER:
        due.append(("gap", None, f"Jorah's watchdog: no check ran from {clock_text(last)} to {clock_text(now)} "
                                  f"({span_text(now - last)}). The PC or its Linux side was probably off or "
                                  f"asleep, so Jorah couldn't be reached then."))
    state["last_check"] = now
    checks = state.setdefault("checks", {})
    for name, problem in found.items():
        entry = checks.setdefault(name, {"since": None, "problem": None, "alerted_at": None})
        if problem:
            if entry["since"] is None:
                entry["since"] = now
            entry["problem"] = problem
            down_for = now - entry["since"]
            if entry["alerted_at"] is None and down_for >= DOWN_AFTER[name]:
                due.append(("alert", name, f"Jorah alert: {NAMES[name]} has been down since "
                                           f"{clock_text(entry['since'])} ({span_text(down_for)}): {problem}."))
            elif entry["alerted_at"] is not None and now - entry["alerted_at"] >= REMIND_EVERY:
                due.append(("alert", name, f"Jorah alert, still: {NAMES[name]} has been down since "
                                           f"{clock_text(entry['since'])} ({span_text(down_for)}): {problem}."))
        else:
            if entry["alerted_at"] is not None:
                due.append(("back", name, f"Back: {NAMES[name]} is up again, after "
                                          f"{span_text(now - entry['since'])} down."))
            else:
                checks[name] = {"since": None, "problem": None, "alerted_at": None}
    return due


def mark_sent(state, kind, name, now):
    if kind == "alert":
        state["checks"][name]["alerted_at"] = now
    elif kind == "back":
        state["checks"][name] = {"since": None, "problem": None, "alerted_at": None}


def send(token, chat_id, text, opener=urllib.request.urlopen):
    """Sends one message. True on success. Never puts the token in a log line."""
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text,
                                   "disable_web_page_preview": "true"}).encode()
    request = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        with opener(request, timeout=20) as response:
            return json.loads(response.read(65536)).get("ok") is True
    except urllib.error.HTTPError as error:
        log(f"Telegram answered {error.code}")
    except (OSError, ValueError, urllib.error.URLError) as error:
        log(f"Telegram unreachable: {type(error).__name__}")
    return False


def read_token(path):
    try:
        token = Path(path).read_text().strip()
    except OSError:
        return None
    return token or None


def load_state(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def save_state(path, state):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    with open(tmp, "rb") as handle:
        os.fsync(handle.fileno())
    tmp.replace(path)


DRIFT_STALE_AFTER = 36 * 3600
DRILL_REPORT = "/var/lib/jorah-toolbox-drill/last.json"
DRILL_STALE_AFTER = 8 * 24 * 3600


def _drill_checked_at(report):
    checked = report.get("checked_at")
    if isinstance(checked, (int, float)) and not isinstance(checked, bool):
        return float(checked)
    at = report.get("at")
    if isinstance(at, str):
        try:
            return datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def drill_step(state, report_path, now):
    """One-line daily message when the toolbox drill failed or is older than 8 days.

    A missing report says nothing. Never includes file paths.
    """
    path = Path(report_path)
    if not path.exists():
        state.pop("toolbox_drill", None)
        return []
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = None
    if not isinstance(report, dict):
        line = "Jorah's toolbox drill report couldn't be read."
        key = "unreadable"
    else:
        checked_at = _drill_checked_at(report)
        stale = checked_at is None or (now - checked_at > DRILL_STALE_AFTER)
        failed = not report.get("ok")
        if not failed and not stale:
            state.pop("toolbox_drill", None)
            return []
        names = []
        if failed:
            names = [str(n) for n in (report.get("failed") or []) if isinstance(n, str) and n]
            if not names and isinstance(report.get("cases"), list):
                names = [str(c.get("name")) for c in report["cases"]
                         if isinstance(c, dict) and not c.get("ok") and c.get("name")]
            names = [os.path.basename(n) for n in names]
        since = (time.strftime("%Y-%m-%d", time.gmtime(checked_at))
                 if checked_at is not None else "unknown") if stale else None
        if failed:
            line = f"Jorah's toolbox drill failed ({', '.join(names) if names else 'unknown cases'})" + (
                f"; toolbox drill hasn't run since {since}." if stale else ".")
        else:
            line = f"Jorah's toolbox drill hasn't run since {since}."
        key = json.dumps([checked_at, failed, names, stale], sort_keys=True)
    if state.get("toolbox_drill", {}).get("sent") == key:
        return []
    return [("toolbox-drill", key, line)]


def drift_step(state, report, now):
    """Messages due from the drift report. Unknown after a day without a good report, never 'fine'."""
    due = []
    entry = state.setdefault("drift", {"last_ok": None, "since": None, "alerted_unknown": False,
                                       "sent": None})
    fresh = report.get("ok") and now - float(report.get("checked_at") or 0) <= DRIFT_STALE_AFTER
    if not fresh:
        if entry["since"] is None:
            entry["since"] = now
        why = report.get("error") or ("no report" if not report else "the report is older than 36 hours")
        if not entry["alerted_unknown"] and now - (entry["last_ok"] or entry["since"]) >= 24 * 3600:
            due.append(("drift-unknown", None, f"Jorah's drift check: unknown ({why}). It can't say whether "
                                               f"reviewed files on the PC changed."))
        return due
    if entry["alerted_unknown"]:
        due.append(("drift-readable", None, "Jorah's drift check is reporting again."))
    entry.update({"last_ok": now, "since": None})
    text = drift.report_text(report)
    fingerprint = None if text is None else json.dumps(
        [report["changed"], report["missing"], report["unrecorded"]], sort_keys=True)
    if fingerprint != entry["sent"]:
        if text is not None:
            due.append(("drift", fingerprint, text))
        elif entry["sent"] is not None:
            due.append(("drift", None, "Jorah's drift check: every reviewed file matches its deploy again."))
    return due


def daily_mark(state, kind, key, now):
    if kind == "drift":
        state["drift"]["sent"] = key
    elif kind == "drift-unknown":
        state["drift"]["alerted_unknown"] = True
    elif kind == "drift-readable":
        state["drift"]["alerted_unknown"] = False
    elif kind == "toolbox-drill":
        state["toolbox_drill"] = {"sent": key}
    else:
        advisories.mark_sent(state, kind, key, now)


def merged_installed(read_installed, report, now):
    """openclaw and its bundled plugins, plus the npm-installed plugins from the drift report.
    Raises OSError when that list is missing or stale: those plugins are then unknown."""
    found = {name: [version] for name, version in read_installed().items()}
    fresh = now - float(report.get("checked_at") or 0) <= DRIFT_STALE_AFTER
    if not fresh or not isinstance(report.get("packages"), dict):
        raise OSError("no fresh list of the plugins in Jorah's state folder (jorah-drift's report)")
    for name, versions in report["packages"].items():
        found[name] = sorted(set(found.get(name, [])) | set(versions))
    return found


def daily(args, now, opener, read_installed):
    state = load_state(args.daily_state)
    report = load_state(args.drift_report)
    due = advisories.step(state, now, lambda known: advisories.fetch(known, opener),
                          lambda: merged_installed(read_installed, report, now))
    if state.get("source", {}).get("problem"):
        log(f"advisories: unknown, {state['source']['problem']}")
    else:
        installed = ", ".join(f"{k} {'/'.join(v)}" for k, v in sorted(state.get("installed", {}).items())
                              if k == "openclaw" or k in report.get("packages", {}))
        log(f"advisories: {len(state.get('advisories', {}))} known; checked against {installed}; "
            f"{len(state.get('notified', {}))} told so far")
    due += drift_step(state, report, now)
    due += drill_step(state, args.drill_report, now)
    if args.dry_run:
        for kind, _, text in due:
            log(f"would send ({kind}):\n{text}")
        log(f"{len(due)} message(s) due; dry run, nothing sent or saved")
        return 0
    token = read_token(args.token_file)
    for kind, key, text in due:
        if not token:
            log(f"due but no bot token, not sent: {kind}")
            continue
        if send(token, args.chat_id, text, opener):
            daily_mark(state, kind, key, now)
            log(f"sent: {kind} {key if isinstance(key, str) and kind != 'drift' else ''}".rstrip())
        else:
            log(f"not sent, will try tomorrow: {kind}")
    save_state(args.daily_state, state)
    return 0


def main(argv=None, now=None, show=systemd_show, opener=urllib.request.urlopen,
         read_installed=advisories.installed_packages, mono=None):
    parser = argparse.ArgumentParser(prog="jorah-watchdog")
    parser.add_argument("command", choices=["check", "daily", "test", "status", "starts"], nargs="?", default="check")
    parser.add_argument("--days", type=int, default=7, help="starts: how many days back to count")
    parser.add_argument("--conf", default="/etc/jorah-watchdog/watchdog.conf")
    parser.add_argument("--token-file", default="/etc/jorah-watchdog/telegram.token")
    parser.add_argument("--state", default="/var/lib/jorah-watchdog/state.json")
    parser.add_argument("--daily-state", default="/var/lib/jorah-watchdog/daily.json")
    parser.add_argument("--drift-report", default=drift.REPORT)
    parser.add_argument("--drill-report", default=DRILL_REPORT)
    parser.add_argument("--cron-report", default=None,
                        help=f"default {cronwatch.REPORT}, watched while {CRON_UNIT} is installed; "
                             "a path given here is always watched")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    now = time.time() if now is None else now
    mono = time.monotonic() * 1_000_000 if mono is None else mono  # microseconds, as systemd's *Monotonic

    if args.command == "starts":
        state = load_state(args.state)
        counts = starts_summary(state, now, args.days)
        print(f"Gateway starts in the last {args.days} days seen by the watchdog, by cause: "
              + (", ".join(f"{cause} {counts[cause]}" for cause in sorted(counts)) or "none recorded"))
        for entry in (state.get("gateway") or {}).get("starts") or []:
            if entry.get("at", 0) >= now - args.days * 86400:
                print(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(entry['at']))}  "
                      f"{entry.get('cause')}: {entry.get('detail')}")
        return 0
    if args.command == "status":
        print(json.dumps(load_state(args.state), indent=2))
        daily_state = load_state(args.daily_state)
        if daily_state:
            print(json.dumps({k: v for k, v in daily_state.items() if k != "advisories"}, indent=2))
        return 0
    try:
        conf = json.loads(Path(args.conf).read_text())
        chat_id, port = str(conf["chat_id"]), int(conf.get("gateway_port", 43181))
    except (OSError, ValueError, KeyError) as error:
        log(f"no usable {args.conf}: {type(error).__name__}")
        return 2
    args.chat_id = chat_id
    if args.command == "daily":
        return daily(args, now, opener, read_installed)
    token = read_token(args.token_file)

    if args.command == "test":
        if not token:
            log(f"no bot token in {args.token_file}: store it with scripts/pc/store-watchdog-token.sh")
            return 3
        ok = send(token, chat_id, "Test from Jorah's watchdog. Alerts about Jorah being down come from this "
                                  "bot, not from Jorah.", opener)
        log("test message sent" if ok else "test message not sent")
        return 0 if ok else 1

    state = load_state(args.state)
    cron_report = load_state(args.cron_report or cronwatch.REPORT)
    cron_report = cron_report if isinstance(cron_report, dict) else {}
    found = observe(show, lambda: readyz(port), (cron_report, args.cron_report is None), now)
    due = step(state, found, now)
    started = track_start(state, show, now, mono)
    if started:
        log(f"gateway start: {clock_text(started['at'])} cause={started['cause']} ({started['detail']})")
    log("checks: " + ", ".join(f"{k} {'ok' if v is None else 'DOWN (' + v + ')'}" for k, v in found.items()))
    if "cron" not in found and cron_report.get("status") == "pending":
        log(f"cron: pending, state kept ({cron_report.get('summary')})")
    if args.dry_run:
        for kind, _, text in due:
            log(f"would send ({kind}):\n{text}")
        log(f"{len(due)} message(s) due; dry run, nothing sent or saved")
        return 0
    for kind, name, text in due:
        if not token:
            log(f"due but no bot token yet, not sent: {kind} {name or ''}".rstrip())
            continue
        if send(token, chat_id, text, opener):
            mark_sent(state, kind, name, now)
            log(f"sent: {kind} {name or ''}".rstrip())
        elif kind == "gap":
            log("not sent: gap")
        else:
            log(f"not sent, will try at the next check: {kind} {name}")
    save_state(args.state, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
