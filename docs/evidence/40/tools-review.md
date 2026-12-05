# Issue 40: review of the pinned tools (2026-12-05)

Every file that runs was read before the pin in `config/agent-skills.lock`. Sources were fetched with
git at the pinned commit (codeload tarball hashes are not stable) or as npm/CDN files checked by sha256.
Tree hashes: `find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum`.

| Tool | Pin | Released | Licence | What runs | Verdict |
|---|---|---|---|---|---|
| Taste Skill `design-taste-frontend` | v2.5.1, commit `f6b7657`, tree `49566732…` | 2026-11-07 | MIT | `scripts/*.mjs`: shoot, perf, effects, moments, gate start Chrome from `CHROME_PATH` and use CDP over loopback TCP; photos, icons and consistency fetch public URLs the job names (Wikimedia, Openverse, Unsplash, GitHub raw) | Kept. `install.sh` not used. No telemetry or update check. `CHROME_PATH` points at `bin/chrome-headless` (headless shell, `--no-sandbox` because the job's box is the sandbox) |
| emilkowalski/skills | commit `64eb3de` (2026-11-15), tree `e899da35…` | 2026-11-15 | MIT | nothing: 20 Markdown skills, no scripts | All 20 kept; none conflicts with the brief |
| `@playwright/cli` | 0.1.25 with `playwright` and `playwright-core` 1.66.0-alpha-2026-11-18, by sha256 | 2026-11-18 | Apache-2.0 | the CLI and its daemon | Kept, patched at run time (below). Unpacked from the tarballs: no npm, no install scripts |
| Chromium headless shell | CfT 159.0.8154.6, revision 1255 (the one `playwright-core` pins), zip by sha256 | 2026-11-12 | Chromium licences | the browser | Kept. Headless shell only: no full Chromium, Firefox, WebKit or ffmpeg |

## Findings and patches

1. **playwright-cli update check.** Once a day it runs `npm view @playwright/cli version`. The wrapper
   `bin/playwright-cli` sets `NO_UPDATE_NOTIFIER=1`, which skips it.
2. **playwright-cli daemon uses a unix socket.** Claude Code's seccomp filter refuses `AF_UNIX` inside
   the box, and turning on `allowAllUnixSockets` would also expose other sockets. Instead the wrapper
   preloads `lib/unix-to-tcp.cjs`, which maps each `*.sock` path to `127.0.0.1:(30000 + sha1 % 20000)` in
   the box's own network namespace, writes a mode-600 marker file in place of the socket, and makes
   `stat` report the marker as a socket. `allowAllUnixSockets` stays off.
3. **playwright-cli asks for Chrome for Testing.** `PLAYWRIGHT_MCP_BROWSER=chromium` maps to the full
   Chrome for Testing build, which is not installed. The wrapper sets `PLAYWRIGHT_MCP_EXECUTABLE_PATH`
   to the headless shell and `PLAYWRIGHT_MCP_HEADLESS=true`.
4. **Downloads at run time.** `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1` and a read-only
   `PLAYWRIGHT_BROWSERS_PATH`, so no browser is fetched by a job.

The installed tree is read-only (`chmod -R a-w`) and outside the job's writable paths; the job's
settings deny writes to it as well. `install-agent-skills.sh --verify` re-hashes the tree, the
wrappers and the packages.
