# Web search: DuckDuckGo to Parallel Search (Free), 2026-12-07

Asked by the coordinating session after a research request in HUD Main failed: every `web_search`
returned `provider_error`. The research subject is private and isn't recorded here.

## Cause [measured]
- Live `tools.web.search.provider` was `duckduckgo` (@openclaw/duckduckgo-plugin 2026.11.6).
- From the PC as `jorah`, `curl https://html.duckduckgo.com/html/?q=test` returned HTTP 202,
  DuckDuckGo's bot-challenge page. On `jorah-dev`, `openclaw infer web search --provider duckduckgo`
  failed with "DuckDuckGo returned a bot-detection challenge."
- OpenClaw's own docs (`docs/tools/duckduckgo-search.md`) call that provider experimental, an HTML
  scraper with bot-challenge risk.

## Options compared
| | parallel-free (chosen) | Brave | SearXNG self-hosted |
|---|---|---|---|
| Install | @openclaw/parallel-plugin@2026.11.6 | @openclaw/brave-plugin@2026.11.6 plus a key Adam enters | @openclaw/searxng-plugin@2026.11.6 plus a podman container and a user service |
| 7-day rule | released 2026-11-19, no runtime dependencies | same | same; the image needs its own pinned digest |
| Where queries go | Parallel, `search.parallel.ai/mcp`, anonymous | Brave Search API, `api.search.brave.com` | the PC, then Google, Bing, DuckDuckGo and others from Adam's home IP |
| Limits | "lower rate limits" for anonymous use, no numbers; Parallel calls the endpoint "legacy" | not in OpenClaw's docs | upstream engines block scrapers, like DuckDuckGo did |
| Cost | 0 | $5 a month of free credit, about 1,000 queries; $5 per 1,000 after | 0, plus upkeep |

Recommended: Brave (an official API). Adam chose parallel-free instead ("Use parallel-free"), after
asking why a browser or Google couldn't do it. Brave was installed on `jorah-dev`, never got a key,
and was uninstalled there.

Parallel's free Search MCP page (read 2026-12-07): no key or account needed; anonymous traffic runs
in fast mode with "lower rate limits"; `session_id` is used for rate limiting and "log
correlation"; zero data retention is offered only on the authenticated endpoint. So queries are
logged by Parallel.

## Guard gap found and fixed (source, tests)
`jorah-guard` caps a search at `searchQueryMaxChars` (200) once a chat has read outside text,
which limits how much data a search can carry out. It measured only `query` or `q`. Parallel's
tool sends `objective` (up to 5000 characters), `search_queries[]`, `session_id` and
`client_model`, so the cap would never have fired. `lib/policy.js` now counts every string in the
call's arguments (`searchText`). New test in `test/guard.test.js`; the guard suite passes 651 of
651. The fix must be deployed to the live guard before or with the provider switch.

## Install check [measured on jorah-dev]
`jorah-dev` has no install policy, so a capture-only policy was set there for one install and
removed right after. OpenClaw sent: targetType `plugin`, targetName `parallel`, source kind `npm`,
request mode `install`, requestedSpecifier `@openclaw/parallel-plugin@2026.11.6`. The entry for
`/etc/jorah/install-allowlist.json` (text in the header of `config/pc/web-search.patch.json5`; the
repo copy stays the empty template) allows exactly that. Tested with `scripts/pc/install-policy.py`
against a copy holding the live entries plus this one: the captured request is allowed, version
2026.12.4 and the Brave plugin are blocked.

## jorah-dev [measured]
- `plugins install npm:@openclaw/parallel-plugin@2026.11.6 --pin`: installed; the install added
  `parallel` to `plugins.allow` by itself.
- `config patch --file config/pc/web-search.patch.json5`: 6 updates, hot-reloaded. Result:
  `{"enabled":true,"provider":"parallel-free","maxResults":5,"timeoutSeconds":30}`.
- `infer web providers`: parallel-free configured and selected; duckduckgo still configured.
- `infer web search --query "Bratislava weather forecast" --limit 3`: provider parallel-free,
  3 results in 1534 ms (weather.com, windbornesystems.com, temperatures.com). A query about
  OpenClaw's web search docs returned docs.openclaw.ai pages.

## Tiers
- Source and tests: done.
- jorah-dev: done (CLI search, no Gateway, no agent turn).
- Live profile `jorah`: open, waits for Adam's second yes.
- HUD Main, signed in: open.
