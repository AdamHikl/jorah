# Gateway stability, 2026-11-30: why it started 44 times in 7 days

Autonomy item 4. Read-only on the PC: every command ran as `jorah` over the usual SSH pattern
(`ssh ... "wsl -d jorah -u jorah -- bash -ls"`, commands on stdin). Nothing was written, restarted or
changed on the PC. No log text from chats is quoted here; only timestamps, process ids, OpenClaw's own
startup and shutdown lines, and non-secret config.

Tier reached: **source and unit tests** for the watchdog change (branch
`claude/watchdog-restart-cause`, not deployed). The attribution below is **read-only live evidence**.

## Result

The earlier count of 43 starts was taken at a different moment; the same query at 22:17 CET on
2026-11-30 (window 2026-11-23 22:17 to 2026-11-30 22:17) finds **44**. None was a crash.

| Cause | Starts | How it was told |
|---|---|---|
| Recycle timer, first try (`jorah-gateway-recycle`, 02/08/14/20:20) | 25 | started 15-60 s after HH:20:00, the time the recycle stops the Gateway and it comes back |
| Recycle timer, a later try (busy at HH:20, idle 10 min later) | 3 (inferred) | 2026-11-24 20:30:53, 2026-11-25 08:31:09, 2026-11-27 20:30:51: each window had no HH:20 start, and the recycle waits 600 s between tries. Two of them (24th and 27th, 20:30) also sit within 35 min of a commit on `main`, so a deploy can't be ruled out without the root journal |
| Manual: a build session's deploy or install | 16 | started off the recycle schedule, each within 35 min of a commit on `main` (deploy evidence commits such as "PC deploy evidence", "live deploy of the guard ..."). 2026-11-30 21:53:30 is confirmed from systemd: `jorah-gateway-recycle.service` was started by hand at 21:53:15 (its timer last fired at 20:20:12) |
| Crash / systemd auto-restart | **0** | every one of the 44 starts follows `[gateway] received SIGTERM; shutting down` and `[shutdown] completed cleanly`; `NRestarts=0`; every start has a new process id (no in-process restarts) |
| Boot | 0 | systemd up since 2026-11-21 08:41 (`uptime -s`), before the window |
| Watchdog health failure | 0, and impossible | the watchdog only alerts; it never restarts the Gateway (`services/jorah-watchdog/watchdog.py`) |
| Unknown | 0 | |

All 28 recycle windows in the 7 days (4 a day) restarted the Gateway exactly once. So the expected
count was 28, not 7: the recycle runs every 6 hours since it was set up (`deploy/jorah-gateway-recycle.timer`,
`OnCalendar=*-*-* 02,08,14,20:20:00`). The rest, 16, are deploys during build days: 0 on 28-29 Nov,
1 on 30 Nov, 15 on 24-27 Nov.

**Reading:** the Gateway did not fall over. Restarts are planned (recycle) or deliberate (deploys).
The stability items that remain are the ones the journal shows inside runs (EventEmitter
MaxListenersExceeded once per start, claude-cli lane failures), not restarts.

### Exact commands (as `jorah`)

```sh
# 7 days of the Gateway's own log (jorah can read its own unit's lines; not systemd's)
journalctl -q --no-pager -o short-iso --since -7days -u openclaw-gateway.service > /tmp/gw7
grep -c 'http server listening' /tmp/gw7                      # 44 starts
grep -c '\[shutdown\] completed cleanly' /tmp/gw7             # 44 clean shutdowns
grep -c 'received SIGTERM; shutting down' /tmp/gw7            # 44
# per start: its time and whether a SIGTERM + clean shutdown came before it
python3 -I - /tmp/gw7 <<'PY'
import re, sys
stop = None
for l in open(sys.argv[1], errors="replace"):
    m = re.match(r"(\S+) \S+ \S+?\[(\d+)\]: (.*)", l)
    if not m: continue
    ts, pid, msg = m.groups()
    if "received SIGTERM" in msg: stop = "SIGTERM"
    if "[shutdown] completed cleanly" in msg: stop = (stop or "?") + "+clean"
    if "http server listening" in msg: print(ts[:19], pid, stop or "none"); stop = None
PY
systemctl show openclaw-gateway.service -p NRestarts,ExecMainStartTimestampMonotonic,InvocationID
systemctl show jorah-gateway-recycle.service -p ExecMainStartTimestampMonotonic,ExecMainExitTimestampMonotonic
systemctl show jorah-gateway-recycle.timer -p LastTriggerUSec,LastTriggerUSecMonotonic
```

The deploy match used the commit times on `main` (`git log main --since=2026-11-23T20:00
--format=%cd`), a start counting as a deploy when a commit landed between 10 min before and 35 min
after it. That is a correlation, not proof.

### Open: needs root (Adam)

`jorah` can't read systemd's own lines or the recycle service's log, so "who sent SIGTERM" is
inferred, not read. To confirm the three later-try recycles and the deploys, in a terminal on the PC:

```sh
sudo journalctl -u jorah-gateway-recycle --since -7days --no-pager | grep -E 'try [0-9]+: idle|busy|skipped'
sudo journalctl _SYSTEMD_UNIT=init.scope --since -7days --no-pager | grep -E 'Stopping|Started' | grep openclaw-gateway
```

Expected: 28 "idle, restarting" lines from the recycle (3 of them "try 2"), and 44 "Started" lines.

## From now on: the watchdog records the cause

`services/jorah-watchdog/watchdog.py` (this branch) notes every new Gateway run at its 5-minute check,
from systemd only (it may not read the journal): `recycle-timer`, `recycle-manual`, `crash` (with the
exit status when a check saw it down, otherwise "exit code unknown"), `boot`, `manual` or `unknown`.
`watchdog.py starts` counts the last 7 days by cause. Limits: two starts between checks show as the
newest; a deploy that restarts through the recycle service shows as `recycle-manual`, one that runs
`systemctl restart` shows as `manual`. Not deployed: it needs a `deploy_reviewed.py deploy` of
`services/jorah-watchdog/watchdog.py` after merge, then the first check sets a baseline and records
nothing; causes appear from the next start on.

## Startup warning 1: `browser.ssrfPolicy.dangerouslyAllowPrivateNetwork=true`

Logged once per start (44 times): "security warning: dangerous config flags enabled:
browser.ssrfPolicy.dangerouslyAllowPrivateNetwork=true".

- **Live value:** `openclaw --profile jorah config get browser.ssrfPolicy` gives
  `{"dangerouslyAllowPrivateNetwork": true}` (`browser.ssrf` is not a config path). Set by
  `config/pc/stage0.patch.json5`.
- **What it allows** (OpenClaw docs `gateway/security/browser-control.md`, `gateway/config-browser-ui-desktop.md`):
  unset, the managed browser refuses private, internal and special-use destinations. `true` lets the
  browser navigate to them. `blockedHostnames` still applies first.
- **Why it is on:** Adam chose it on 2026-11-06 (`docs/evidence/p5/2026-11-11-g-s0.md`; runbook
  `docs/runbooks/jorah-on-pc.md` "Browser"). In strict mode OpenClaw refuses every hostname on this PC
  (it can't guard DNS rebinding here), so only bare IP addresses open: the browser is close to useless.
  With it on, the nftables firewall still refuses the LAN and the tailnet, but a page can reach Jorah's
  own loopback ports 43181-43199 and 43210, which need a token, except the Gateway's `/health`.
- **Plan conflict:** `docs/plan/03-security-and-privacy.md` (Browser row) wants it off; this is a
  recorded deviation, not drift.

**Recommendation: keep it on** (turning it off breaks hostname browsing for `reader-web`, and the real
controls are the firewall and the loopback tokens). Two cheap hardening steps, each a config change
that needs Adam's yes: add `browser.ssrfPolicy.blockedHostnames: ["localhost", "*.localhost"]` (names
only; IP literals and names that resolve to 127.0.0.1 still pass, so the token stays the control), and
set `browser.evaluateEnabled: false` if it is still unset (finding F2 in the same evidence file; not
re-checked here). The warning
will keep printing while the flag is on; it is expected noise, not a fault.

## Startup warning 2: jorah-github "requires capability consent"

From `openclaw --profile jorah plugins list --json`, `diagnostics`: Plugin "jorah-github" requires
capability consent; disable and re-enable it or run `openclaw plugins enable jorah-github
--accept-capabilities`.

- **What it is** (docs `plugins/manage-plugins.md`, "Capability consent"): OpenClaw wants an operator
  to review a third-party plugin's declared capabilities once. `jorah-github` loads from a path
  (`/opt/jorah/plugins/jorah-github`, origin `config`), so it is third-party to OpenClaw. An
  already-enabled legacy install **keeps working** without the review; status is `loaded`. Disabling
  and re-enabling it, or an update that declares more, will need consent before it activates.
- **Declared surface** (same listing): 6 tools (`github_push_branch`, `github_open_pr`, `github_sync`,
  `github_clone`, `github_list_repos`, `github_branch_report`), no hooks, services, HTTP routes,
  providers or CLI commands. The review token hashes this surface, not the code.

**Recommendation: accept it**, as Adam, after reading that surface:
`openclaw --profile jorah plugins enable jorah-github --accept-capabilities`. It changes nothing the
plugin can do (the jorah-guard gates and the chat approval per push stay), records an acceptance, and
stops a later re-enable or update from silently leaving GitHub off. It is a config change on the live
Gateway (it may reload or restart it), so it needs Adam's yes and should run when nothing is busy.
Turning the plugin off instead would remove the approved GitHub branch and draft-PR flow.

## Unknowns

- Who sent each SIGTERM: inferred from the schedule and commit times; the root journal would settle it
  (commands above).
- Whether the three later-try recycles were busy windows or deploys (two of the three are ambiguous).
- The warning counts in the earlier survey (MaxListenersExceeded 43, claude-cli lane errors) were not
  re-measured here.
