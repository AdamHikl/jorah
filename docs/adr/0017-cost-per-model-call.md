# ADR 0017: cost per model call in the HUD BILLS sheet

**Decision:** Jorah records tokens for every model call and the HUD's `BILLS` sheet shows them per agent, today and over the last 7 days, with the last turn's cost. Dollars come only from a dated price table in the repo, only for calls on the API key. Issue AdamHikl/jorah#39, from the 2026-12-04 OpenJarvis comparison.

## Pieces

| Piece | What |
|---|---|
| `config/prices/anthropic.json` | List prices per million tokens, with `asOf` (2026-11-03) and `source` (Anthropic's pricing page as cached in Claude Code's claude-api skill). Fable 5.2, Opus 5.5, Sonnet 5.5, Haiku 5.5 (with its long-prompt tier) and Haiku 4.5. Cache writes are priced at the 5-minute rate (1.25 times input), because the one-hour cache is only proposed (`docs/evidence/voice-latency`) |
| `scripts/pc/usage-ledger.py` (PC, `/opt/jorah`, run as `jorah`) | `summary` reads the Gateway's `sessions.usage` for today and for the last 7 days (Europe/Prague), sums tokens per agent and lane, prices API sessions, records new calls, and prints one `USAGE: {json}` line. `record` only records |
| Ledger `~/.local/state/jorah-usage/calls.jsonl` (PC, mode 600) | One line per model call from `sessions.usage.timeseries`: time, agent, session key, provider, model, lane and the four token counts. A per-session watermark stops duplicates. No timer: each HUD read records what is new |
| `scripts/pc/jorah-brain.sh usage` (Mac) | The fixed word `usage` runs the ledger's `summary` over the setup SSH key, after the same "distro is running" check as the lane switch |
| HUD | `HUDCore/Usage.swift` parses and formats; `UsageSection` sits in the BILLS sheet under the lane cards and reads when the sheet opens or on Refresh |

## Rules

- **Counts and ids only.** The ledger never calls `sessions.usage.logs` (it holds message text) and never stores a session's label. A test checks both.
- **Max plan is "on plan".** Sessions whose provider is `claude-cli` show their tokens and "on plan", never a dollar figure made from API prices.
- **Unknown is never $0.** A Gateway that does not answer, a session still computing, an unknown provider, an API model missing from the price table or an unreadable price table each show as unknown (or count as "+N?" sessions next to the figure), not as a smaller or zero sum. A row with no API calls shows "—".
- **Stale is shown.** The Gateway's usage cache in state `stale`, `refreshing` or `partial`, a session list cut at 1000, or a read older than 15 minutes shows `STALE` with the reason.
- **Estimates are labelled.** The sheet says the dollars are estimates from list prices as of the table's date. A Haiku 5.5 session whose summed prompt passes 100K tokens shows a low–high range, because a session sum cannot say which call crossed the tier.
- **Grouped calls stay grouped.** For a session with 200 or more calls the Gateway returns grouped points. They are written with `"grouped": true`, and the last turn's cost is unknown, rather than split into made-up calls. When a session has more than 200 calls and keeps growing, regrouping can make a later grouped line include calls already counted; summaries use `sessions.usage`, not the ledger, so the HUD figures are not affected.

## Not done here

- Shapes come from the Mac's OpenClaw 2026.10.9 source; the PC runs 2026.11.6. Check the field names on the PC before the deploy (step 1 in `docs/evidence/39/README.md`).
- No dollar figure for the Max plan, by design. Its limits are read in claude.ai, not here.
- Room agents are recognised by the room ids in `config/rooms.json` or a `room-` prefix; others show as their own agent id.
