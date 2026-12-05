# #39 cost per model call: evidence, 2026-12-05

Design and rules: `docs/adr/0017-cost-per-model-call.md`.

## Tier reached: source and tests

| Check | Result |
|---|---|
| `python3 -m unittest scripts/pc/tests/test_usage_ledger.py` | 21 tests, OK |
| `just mac-hud-test` | 112 tests, 0 failures (9 new in `UsageTests`) |
| `swift build --product JorahHUD` (debug, worktree scratch path) | builds, `UsageSection` compiled |
| `just check` (secrets with `--redact`, guards, shellcheck, licences, supply chain, unit) | exit 0 |

What the tests cover:

- **Unknown:** Gateway down, no sessions list, a session still computing, an unknown provider, an API model with no price, an unreadable price table, no `USAGE:` line or broken JSON in the HUD, no last turn. None of these shows `$0`.
- **Stale:** Gateway usage cache `stale`, `refreshing` or `partial`; a session list cut at 1000; a HUD read older than 15 minutes.
- **Max lane:** `claude-cli` sessions show "on plan" with tokens, no dollars, in the rows and the last turn.
- **Pricing:** per agent (main, background, a room from `config/rooms.json`), dated model ids, the Haiku 5.5 long-prompt range, totals that go unknown when one row is unknown.
- **Ledger:** counts and ids only (the session label never reaches the file), file mode 600, watermark dedupe, grouped points flagged, only the two usage RPCs called (never `sessions.usage.logs`).
- **Price table:** dated, sourced, every rate above zero, cache write 1.25 times input; no model ids in the HUD sources.

## Not reached

| Tier | Waits for |
|---|---|
| PC deploy of `scripts/pc/usage-ledger.py` and `config/prices/anthropic.json` | Adam's yes |
| Field names checked against the PC's OpenClaw 2026.11.6 (written against 2026.10.9) | the deploy |
| HUD rebuilt and installed with the new sheet | Adam's yes |
| Adam sees real figures in the BILLS sheet | the two above |

No Gateway config changes, no timer, no new service.

## Steps for Adam

1. **Deploy (Mac, in `~/Documents/jorah` on `main`):**
   `scripts/pc/deploy_reviewed.py deploy scripts/pc/usage-ledger.py config/prices/anthropic.json`
   Expected: both files listed as deployed and recorded.
2. **Check on the PC, as jorah:** `python3 -I /opt/jorah/scripts/pc/usage-ledger.py summary`
   Expected: one line starting `USAGE: {"readAt":...,"status":"ok"` with `today` and `week` holding rows for `main` (and `deep`/`background` if they ran). If it says `"status":"unknown"`, the reason is in `reasons`; send it to a build session, since the 2026.11.6 field names may differ.
3. **HUD:** rebuild and install it as usual (`just mac-hud`, then your normal install). Open the HUD, click **BILLS** in the top bar.
   Expected: under the two lane cards, a **COST PER AGENT** box with columns TODAY · API, TODAY · MAX, 7 DAYS · API, 7 DAYS · MAX, a row per agent and an **all** row, then **LAST TURN**. On the Max plan, main shows `on plan · N tok` and `—` under API. On the API key, dollar figures show as `≈ $x.xx`. Anything the PC can't read shows `unknown` in amber, never `$0`.
