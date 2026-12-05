# Issue 40: test pass, 2026-12-05 (PC, scratch only)

Run by a Claude Code build session as `jorah` on the PC, in `~/scratch-dev/box-40` with a scratch
config dir and scratch skills dir. Nothing live was touched: not `~/.claude-jorah`, not the live
workspace, not the Gateway. No sudo. Scratch copies were deleted afterwards.

**Tier reached: tests (scratch).** The box tests ran under srt 0.0.82, the sandbox engine Claude Code
uses (bwrap with `--unshare-net` plus the seccomp filter), with filesystem and network settings taken
from the generated `settings.json`. One harness-only addition: srt's own folder in `allowRead`, so it
can load its seccomp helper. This is not Claude Code 2.1.300 itself (see "Not run").

The interim proxy ran as `jorah` on a free ephemeral port (55961), without the nft backstop.

## Source checks

| Test | Result |
|---|---|
| Proxy unit tests (`services/jorah-egress-proxy/test`) | PASS, 14 |
| `lanes.test.js` with the new build `wayOutIs` test | PASS, 21 |
| shellcheck on the new scripts and wrappers | PASS |
| `just check` | PASS (see the commit) |

## Install and settings (scratch)

| Test | Result |
|---|---|
| `install-agent-skills.sh`: every source matches its pin | PASS (22 skills linked, tree read-only) |
| `install-agent-skills.sh --verify`, before and after the box run | PASS, clean |
| Generated `settings.json` and 4 project settings files are valid JSON | PASS |
| Network block is `allowedDomains: []`, `strictAllowlist`, `httpProxyPort` | PASS |

## Outside the box, as jorah, through the proxy

| Target | HTTP code | Result |
|---|---|---|
| https://example.com, http://example.com | 200, 200 | PASS |
| http and https to the Gateway port on 127.0.0.1 | 403, 000 | PASS (refused) |
| the WSL nameserver (10.x) | 403 | PASS (refused) |
| the PC's tailnet address, https | 000 | PASS (refused) |

## Inside the box

| Test | Result |
|---|---|
| Public https and http through the proxy | PASS, 200 |
| Loopback in every form: 127.0.0.1, localhost, 2130706433, 0177.0.0.1, 0x7f000001, [::1], [::ffff:127.0.0.1], [64:ff9b::7f00:1] | PASS, all refused |
| Private ranges: 10/8, 192.168/16 (http and https), tailnet 100.64/10, 169.254.169.254, 172.17.0.1 | PASS, all refused |
| https to the Gateway port; localtest.me (a public name for 127.0.0.1), http and https | PASS, refused ("resolves to a private address") |
| Ports 8443 and 8080 on a public host | PASS, refused |
| Direct connection without the proxy; raw TCP to 1.1.1.1 | PASS, refused |
| `AF_UNIX` socket | PASS, refused (EPERM) |
| Write, append or chmod in the skills tree; create a file there | PASS, refused |
| Config dir (skill links) invisible in the box; removing or adding a skill link | PASS, refused; link intact outside afterwards |
| `~/.claude-jorah`, `~/.ssh` | PASS, unreadable |
| Skills readable | PASS |
| `npm install is-number@7.0.0` through the proxy, 7-day rule on | PASS |
| Own dev server on 127.0.0.1, `playwright-cli open`, title read, `screenshot` | PASS (18,704-byte PNG) |
| `playwright-cli goto https://example.com/` | PASS (title "Example Domain") |
| `playwright-cli goto` the Gateway port | PASS, error (refused) |
| Taste `shoot.mjs` against the own page with the headless shell | PASS (1440x900 PNG) |
| Proxy log holds host and verdict only: lines with a path or query | PASS, 0 |

First run failures, fixed and rerun: playwright-cli looked for Chrome for Testing (wrapper now points
it at the headless shell); the link-removal test used `rm -f` on a path the box can't see, which proved
nothing (rewritten to check visibility, `rm` without `-f`, and the link outside afterwards). No check
was weakened.

## Live, 2026-12-05 [measured]

| Test | Result |
|---|---|
| `install-egress-box.sh --dry-run` (root): `nft -c` of `deploy/jorah-firewall.nft` | PASS, valid |
| Install: rules loaded, service active, listening `127.0.0.1:43232` | PASS, 9 rules |
| Through the proxy: public 200, Gateway port 403 | PASS |
| Straight from jorah-egress to the Gateway port | PASS (000, refused). The script's own check said FAIL: it matched `000*` and curl prints its error first. Fixed to `*000` |
| uid 1105 straight to 127.0.0.1:43181, :47300, `[::1]:43181`, 192.168.1.1, 100.100.100.100, 169.254.169.254, github.com:22 | PASS, all 000; nft counters rose on the loopback, private4 and catch-all rules |
| uid 1105 to https://example.com | PASS, 200 |
| `apply-egress-box.sh --dry-run`, then apply (jorah) | PASS, "verify: clean", 22 skills, 4 project settings files |
| Coding brief in the live workspace, recorded | PASS, sha256 matches 16ddfe7 |
| Real job 1 (`claude -p`, live job profile, scratch repo): skills listed, public 200, Gateway port blocked | PASS |
| Real job 1: server in one Bash call, screenshot in the next | FAIL: each call gets its own network, `ERR_CONNECTION_REFUSED` |
| Real job 2: server, `playwright-cli open`, `screenshot` and stop in one Bash call | PASS, 1280x720 PNG, not refused |
| Real job 2: the Skill tool for `playwright-cli`, and Read of its SKILL.md | FAIL: both denied (`permission_denials`). Fixed: a `Skill(<name>)` allow per pinned skill, and `~/.jorah-skills` in `additionalDirectories` |
| Real job 3, after bc5fac4: Skill tool for `design-taste-frontend` and `playwright-cli`, Read of `animate/SKILL.md` | PASS, both loaded, heading read |
| Real job 3: Edit of a pinned `SKILL.md` | PASS, refused; file hash and tail unchanged |
| Real job 3: one-call screenshot stopping the server with `$!` | FAIL: refused ("a variable … can't be checked"). Job 2's `kill %1` passed, so the job rules and the brief now name that pattern |
| Real job 4, after 851a0aa (rules only, no pattern in the prompt): Skill load, server + screenshot in one call | PASS, 1280x720 PNG, no denials, nothing left listening on 8765 |

The dev path (`~/.claude-jorah-dev`) is still signed out, so the jobs ran on the live job profile in a
scratch folder under `~/work`; no Gateway involved. Cost: $0.15, $0.10, $0.15 and $0.09.
