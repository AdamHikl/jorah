# ADR 0018: coding jobs reach the public internet through an egress proxy

**Status:** accepted by Adam in chat on 2026-12-05 (the coordinator relayed his approval of the issue #40
spike plan). Built in source and tested on the PC in scratch (`docs/evidence/40/tests.md`). Nothing
live is installed or applied: the root step and the apply step are Adam's (`docs/runbooks/jorah-on-pc.md`,
"Egress box for coding jobs").

## Context

ACP coding jobs and project runs ran under Claude Code's sandbox with `allowedDomains` set to npm and
PyPI. Jobs could not install a tool, read docs or check a page in a browser, and UI work had no way to
look at itself. The spike (`docs/evidence/40/spike.md`) found that Claude Code 2.1.300's sandbox can't
express "all public hosts but no private ones" with domain lists, but it can hand all traffic to an
external HTTP proxy (`sandbox.network.httpProxyPort`), honoured from user settings, which ACP uses.

## Decision

1. **A public-only egress proxy**, `services/jorah-egress-proxy/proxy.mjs`: Node stdlib, HTTP and
   CONNECT only, ports 80 and 443 only. It resolves every name itself and refuses any address that is
   loopback, private, link-local, CGNAT/tailnet, multicast, reserved or IPv4-mapped/NAT64 to one of
   those; it connects to the address it checked, so DNS rebinding can't swap it. It logs host and
   verdict only, never paths or queries. SOCKS is dropped (it timed out in the spike, and HTTP covers
   npm, pip, git over https and curl).
2. **Its own uid with an nft backstop.** It runs as `jorah-egress` (uid 1105) under
   `deploy/jorah-egress-proxy.service` (hardened unit, `127.0.0.1:43232`). `deploy/jorah-firewall.nft`
   lets uid 1105 reach only public addresses on 80/443 plus DNS, and adds 43232 to the loopback ports
   uid 1000 (jorah) may use. If the proxy had a bug, the kernel still refuses loopback, LAN and tailnet.
   The root part is one script for Adam, `scripts/pc/install-egress-box.sh` (`--dry-run`, `--undo`).
3. **Job settings.** `setup-permissions.sh` and `setup-project-permissions.sh` write
   `"network": {"allowedDomains": [], "strictAllowlist": true, "httpProxyPort": 43232}`. With no
   allowed domains, nothing leaves the box except through the proxy. Everything else is kept: sandbox on
   and failing closed, home unreadable except `~/sandbox`, `~/work` and the skills, the env denies, the
   7-day npm rule. The Gateway config does not change: ACP and the project runner already read these
   files. `JORAH_EGRESS=0` writes the old npm/PyPI block (the undo).
4. **Pinned tools.** `config/agent-skills.lock` pins Taste Skill v2.5.1 (`design-taste-frontend`),
   emilkowalski/skills at `64eb3de` (2026-11-15, all 20 skills), `@playwright/cli` 0.1.25 and the
   Chromium headless shell it pins (revision 1255), by commit plus tree hash or by sha256.
   `scripts/pc/install-agent-skills.sh` (no sudo) installs them read-only into `~/.jorah-skills` and
   links each skill into the config dir; `--verify` re-hashes everything. Every script was read first
   (`docs/evidence/40/tools-review.md`). Nothing phones home; `allowAllUnixSockets` stays off: the
   playwright-cli daemon's unix socket is mapped to loopback TCP inside the box by a preload shim.
5. **The brief.** `workspace/skills/coding-brief` lets jobs install and fetch inside the box, lists new
   lockfile dependencies in the report, keeps pushes, secrets, `.env`, web-page instructions and Jorah's
   own repo out, and names the UI skills and `playwright-cli` checks against the job's own localhost.

## Consequences

- The build lane's way out widens from package registries to the public internet (`config/lanes.json`).
  Build holds no private data (`docs/plan/14-lanes.md`), so R5 still holds: outside text plus a way
  out, nothing private. The Max login stays outside the box (`~/.claude-jorah` unreadable inside).
- A job can now send repo content to any public host. That was already true through npm publish-like
  paths in principle; it is accepted because the repo is Adam's code, not his private data.
- Proxy down means jobs have no network at all (fail closed), not open network.
- Still open after this ADR: the nft backstop tests (need the root step), a real Claude Code job
  through the proxy (the Max login had expired on 2026-12-05), and wiring `install-agent-skills.sh
  --verify` into the nightly drift check.
