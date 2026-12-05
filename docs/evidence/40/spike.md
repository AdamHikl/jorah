# Issue 40 spike: an open build box for coding jobs (2026-12-05)

Spike only. Nothing live changed, nothing committed, no sudo, no model turns.
Measurements ran as the jorah user on the PC (WSL), in `~/scratch-dev/box-40/`,
with `@anthropic-ai/sandbox-runtime@0.0.82` ("srt", installed `--ignore-scripts`)
driven directly. srt is the library Claude Code 2.1.300 bundles; that the bundled
copy behaves identically is **unverified**. LAN, Tailscale and nameserver
addresses are generalised below.

Tags: [measured] ran here; [source] read in the pinned binary or repo; [docs] read in docs.

## Q1. Can the Claude Code sandbox allow all internet but block local and private targets?

- Not by itself. `sandbox.network.allowedDomains` takes exact names or `*.x.y`.
  `"*"` and `"*.com"` are rejected as "Overly broad" [source].
- Keys found [source]:
  - `sandbox.network`: `allowedDomains`, `deniedDomains`, `strictAllowlist`,
    `allowManagedDomainsOnly`, `allowLocalBinding`, `allowUnixSockets`,
    `allowAllUnixSockets`, `httpProxyPort`, `socksProxyPort`, `parentProxy`,
    `mitmProxy`, `tlsTerminate`, `deniedResolvedAddresses`.
  - `sandbox`: `enableWeakerNestedSandbox`, `failIfUnavailable`,
    `allowUnsandboxedCommands`, `excludedCommands`, `bwrapPath`, `seccompConfig`,
    `credentials.envVars`.
  - `sandbox.filesystem`: `denyRead`, `allowRead`, `allowWrite`, `denyWrite`.
- How it works on Linux [source]:
  - bwrap runs with `--unshare-net`, so the box has only its own `lo`.
  - Traffic leaves only through socat bridges (3128 HTTP, 1080 SOCKS) over unix
    sockets to a host proxy.
  - Direct connects fail with "Network is unreachable" [measured].
- srt's own proxy and allowlist [measured]. Allowed names returned 200. All of
  these were refused with 403:
  - loopback (Gateway 43181, jorah-dev 43186, `[::1]`);
  - the LAN gateway, the host's LAN address and the WSL nameserver;
  - the Tailscale address and 100.100.100.100;
  - 169.254.169.254 and 172.17.0.1;
  - names that resolve to private addresses (`localtest.me`, `127.0.0.1.nip.io`,
    `192.168.0.1.nip.io`);
  - the decimal IP `2130706433`;
  - socks5h to 127.0.0.1.

  Private ranges need `deniedResolvedAddresses`; loopback and metadata are refused
  by default [source].
- With `httpProxyPort`/`socksProxyPort`, Claude Code uses an external proxy
  instead of its own, and that proxy decides everything [source].
- An external public-only proxy (this spike's `egress_proxy.py`) gave the same
  refusal matrix through HTTP CONNECT and absolute URIs, and public HTTP and HTTPS
  returned 200 [measured].
  - The proxy resolves the name, allows only `is_global` addresses, refuses mixed
    answers, and dials the vetted IP.
  - The SOCKS path through srt timed out with no connection logged. Cause
    **unknown**.

## Q2. Best option, with the Max login outside the box

1. **Recommended:** the Claude Code sandbox as today, plus
   `network.httpProxyPort`/`socksProxyPort` pointing at a public-only egress proxy.
   - The proxy runs as its own uid, under systemd, with an nft rule set as a
     kernel backstop: no loopback, private4/private6 rejected, DNS only to the
     nameserver, public tcp 80/443 and udp 443 allowed.
   - It needs sudo (uid, nft table, unit). Build effort is small.
   - This matters because today's nft rules let any uid-1000 process, a proxy
     included, reach the Gateway's loopback ports 43181-43199 [source].
2. The same proxy run as jorah, with no new uid. No sudo, but the only wall is the
   proxy's own code. That is fine for a test, not for live use.
3. A rootless podman container or a VM. Safer still, but heavier, and Max-login
   handling is unclear. **Not measured.**

## Q3. Where the tokens are during a job

- The Claude login is in `~/.claude-jorah*/.credentials.json`, mode 600. The
  harness reads it outside the box.
- From inside the box these were all hidden by `denyRead $HOME` [measured]:
  `.credentials.json`, `~/.ssh`, `~/.openclaw-jorah*`, `~/.jorah-private`,
  `~/.jorah-github`, `~/.config/gh` and `~/workspace`.
- The parent's environment and the host's `/proc/<pid>/environ` were not readable;
  pid 1 is `apply-seccomp` [measured].
- The env deny list removes ANTHROPIC/CLAUDE/OPENCLAW/TELEGRAM/GITHUB/GH tokens
  [source].
- Open point: `allowAllUnixSockets` exposes host unix sockets (see Q4).

## Q4. Playwright Chromium and a dev server inside the box

Playwright 1.65.1, browsers in the scratch dir [measured]:

- **Headless shell** under the default seccomp:
  - loads the job's own `127.0.0.1` dev server (JS ran);
  - gets `ERR_CONNECTION_REFUSED` on 127.0.0.1:43181, because the box has its own
    loopback;
  - loads example.com through the external proxy (logged ALLOW).
- **Full Chromium and google-chrome** fail under the default seccomp: no AF_UNIX
  sockets, so ProcessSingleton fails. They work only with `allowAllUnixSockets: true`
  plus `--no-sandbox` (Chromium's own sandbox can't nest).
- `allowAllUnixSockets` reached host sockets [measured]:
  - systemd user manager, which can start units outside the box;
  - pulse, X11, wayland, snapd, uuidd;
  - an OpenClaw `/tmp/oc-br-*/resource.sock`.

  `denyRead` on `/run`, `/var/run`, `/mnt/wslg` and `/tmp/.X11-unix` hid the `/run`
  ones. `/tmp` sockets stayed reachable.
- Verdict: use the headless shell (Playwright's default for `headless: true`) and
  keep the default seccomp.
- The dev server needs no setting: it runs on the box's own loopback.

## Q5. Node

`/usr/local/bin/node` v26.13.0, npm 11.20.0 [measured]. `/usr/local/bin` is in
`JOB_PATH` (`scripts/pc/setup-permissions.sh`) [source]. That covers Taste (22+)
and Playwright CLI (20+).

## Q6. Checks that already run before a push [source]

- `plugins/jorah-github/private-push.js` (R3/R4). A push skips Adam's card only if
  every check passes; unknown never counts as a pass. The checks are:
  - repo private (R3.1);
  - collaborators are only Adam and the app (R3.2);
  - a `jorah/<task>` branch, never forced (R3.3);
  - no changed path that runs code: CI dirs, hooks, `.gitattributes`, `.envrc`,
    nix and similar (R3.4);
  - Jorah's own repo always asks (R3.5);
  - the runner's gitleaks scan chain covers every new commit;
  - files over 5 MB fail.
- An R4 facts block on the card lists changed manifests, added or changed
  dependencies, scripts, new hosts, binaries and code paths.
- `plugins/jorah-projects/lib/runner.js` records each job's gitleaks findings.
- The `justfile` runs gitleaks `--redact`.
