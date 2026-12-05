# Jorah

A personal "Jarvis": one central agent you talk to, which sees, listens, speaks and acts through a fleet of devices.

Last checked: 2026-12-05.

**Who it's for:** one person, its owner. Jorah runs on the owner's own PC for the owner alone; it is not a hosted service.

**Live status:** [`docs/runbooks/jorah-on-pc.md`](docs/runbooks/jorah-on-pc.md) is the source of truth for what is installed, tested and still open. This README gives the shape only.

## Where it runs

- **Gateway:** [OpenClaw](https://docs.openclaw.ai), version pinned in [`config/versions.env`](config/versions.env), profile `jorah`.
- **Host:** the `jorah` WSL distro on the PC. It starts at boot and keeps working with the Mac closed.
- **Network:** the Gateway listens on loopback only. Clients reach it over the tailnet through Tailscale Serve, never the public internet.
- **Agents:** one-agent design. `main` answers on Haiku 5.5 and consults `deep` (Opus 5.5) without an approval card. `background` runs shell work. Project rooms are separate agents; `arm` is the first (stage 1).
- **Billing:** the Max plan or Jorah's own API key, switched from the Mac HUD ([ADR 0009](docs/adr/0009-hud-brain-switch.md)).
- **Voice:** local on the PC (`services/jorah-voice`): Parakeet v3 for speech recognition, Qwen3-TTS for Jorah's voice. No audio leaves the PC.

## How it is reached

Live:

- Telegram.
- The Mac HUD (`clients/mac-hud`): chat, approval cards, kill switch, PC stats, brain switch and drive mode. Voice runs through it too.
- `clients/mac-ear`, the Mac's microphone.
- Talk on the iPhone.

Source only, not live yet: the HUD's Studio mode, the phone layer, and voice-confirmed cards.

## Plugins

| State | Plugins |
|---|---|
| Live | `jorah-guard`, `jorah-github`, `jorah-errands`, `jorah-projects`, `jorah-youtube`, `jorah-voice-provider` |
| Source only | `jorah-video`, `jorah-proactive`, `jorah-google`, `jorah-phone`, `jorah-ios`, `jorah-sites` |
| Test only | `jorah-github-standin`, `jorah-guard-spike`, `jorah-hook-probe` |

Each plugin's `openclaw.plugin.json` says what it does. Check the runbook before trusting this table.

## Safety

- **Guard:** `jorah-guard` fails closed. A chat that has read outside text (web, mail, files) gets an approval card before it changes memory, rules, skills, schedules or coding jobs.
- **Sandbox:** sessions and delegated Claude Code run sandboxed and fail closed if the sandbox can't start.
- **Permissions:** [`config/permission-matrix.json`](config/permission-matrix.json) lists what each tool may do and when it needs a card.
- **Drift check:** a nightly check compares the files on the PC with what was deployed from this repo (`scripts/pc/deploy_reviewed.py`).
- **Evidence:** every live change is recorded in `docs/evidence/<issue>/`, with private content removed.
- **Autonomy:** the direction is "free inside, gates at the edge": Jorah acts freely inside its boundary, and cards stay only for irreversible, destructive or outward steps. Its rules (R1 to R8) go live one by one; the runbook says which are on ([`docs/plan/13-autonomy.md`](docs/plan/13-autonomy.md) §10).
- **Brain:** never moves to the API on its own. Only the owner switches it.
- **Skills:** no community (ClawHub) skills unless read first.

**Data:** the repository holds code, config and plans only. Jorah's memory, the owner's personal details and anything read from mail, messages or contacts stay on the owner's machines and are git-ignored.

## Layout

| Path | What |
|---|---|
| `workspace/` | Jorah's own workspace: `AGENTS.md` (Jorah's runtime rules), `SOUL.md`, `IDENTITY.md`, `skills/` |
| `workspace-deep/`, `workspace-background/`, `workspace-site-reader/` | Rules for the other agents |
| `rooms/` | Project room workspaces |
| `workspace/memory/`, `MEMORY.md`, `USER.md`, `DREAMS.md` | Jorah's private memory (git-ignored) |
| `plugins/` | Jorah's OpenClaw plugins (table above) |
| `services/` | Services on the PC: voice, watchdog, projects, phone, media and YouTube tools |
| `clients/` | Mac clients: `mac-hud`, `mac-ear` |
| `config/` | Versions, permission matrix, lanes, rooms; `config/pc/` holds the config patches applied to the PC |
| `deploy/` | systemd units for the PC |
| `scripts/pc/` | Install, deploy and maintenance scripts for the PC |
| `scripts/` | Repo checks and the original Mac setup scripts |
| `packages/contracts/` | Shared result schemas |
| `docs/plan/` | The full plan; [`10-roadmap.md`](docs/plan/10-roadmap.md) §2a is the build order |
| `docs/adr/` | Decision records |
| `docs/runbooks/` | How each part is installed, tested and undone |
| `docs/evidence/` | Records of live changes and tests |

## Commands

The `justfile` holds the commands.

| Command | What |
|---|---|
| `just check` | Runs the next four rows plus the planted-secret test; must pass before a push |
| `just secrets` | Secret scan (redacted) |
| `just guards` | Tests for the git guards |
| `just unit` | Unit tests for services and plugins |
| `just shellcheck`, `just licenses`, `just supply-chain` | Script lint, licence check, dependency checks |
| `just mac-hud`, `just mac-hud-test`, `just mac-hud-install` | Build, test and install the Mac HUD |
| `just mac-ear` | Build and self-test the Mac ear |

## Building Jorah

Build sessions (Claude Code and other agents) follow [`CLAUDE.md`](CLAUDE.md): one issue per worktree, `just check` before a push, Adam's yes before any install, config change or service. Deploy to the PC with `scripts/pc/deploy_reviewed.py`.

## License

Copyright (c) 2026 Adam Hikl. Licensed under the GNU Affero General Public License v3.0; see [`LICENSE`](LICENSE). Third-party components keep their own licences; see [`docs/adr/0001-voice-licences.md`](docs/adr/0001-voice-licences.md).
