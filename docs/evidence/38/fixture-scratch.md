# Data-boundary report

Basis: values file scratch.json. Overall: **unknown**. M3 gate (nothing private connects): **no private connector live**.
Leaves the PC and live: model-main, model-deep, model-default, telegram, tailscale-serve, web-search, browser, jorah-github, jorah-projects, jorah-ios.
Unknown: model-background, jorah-voice, watchdog.

| Kind | Name | Leaves PC | Destination | Data | Status | Why |
|---|---|---|---|---|---|---|
| model | main agent model | leaves | Anthropic API (api.anthropic.com), or Claude via Jorah's own login on the Max lane | chat text, tool results, files read into context, memory snippets | live | anthropic/claude-haiku-5-5 |
| model | deep agent model | leaves | Anthropic API (api.anthropic.com), or Claude via Jorah's own login on the Max lane | chat text, tool results, files read into context | live | anthropic/claude-opus-5-5 |
| model | background agent model (heartbeat, jobs) | unknown | Anthropic API | heartbeat prompts, job text | unknown | agents.entries.background.model.primary unset or unreadable |
| model | default model (Dreaming and agents without their own) | leaves | Anthropic API (api.anthropic.com), or Claude via Jorah's own login on the Max lane | memory text (Dreaming), chat text | live | anthropic/claude-opus-5-5 |
| channel | Telegram bot | leaves | Telegram (api.telegram.org) | chat text, files and photos sent, voice notes | live | channels.telegram configured |
| channel | Tailscale Serve (Mac HUD, iPhone) | leaves | Adam's tailnet devices via Tailscale (tailnet only, never Funnel) | chat text, voice audio, files from Jorah, metadata | live | gateway.publicOrigin set; Serve itself runs on Windows; the Gateway's publicOrigin shows it is wired |
| plugin | web search (DuckDuckGo) | leaves | DuckDuckGo | search queries | live | in plugins.allow |
| service | headless browser and web_fetch | leaves | any public website | URLs, page requests | live | browser.enabled = true |
| plugin | jorah-github | leaves | GitHub (api.github.com, github.com) as the jorah-bot App | repo content, branch names, draft pull request text | live | in plugins.allow |
| plugin | jorah-projects | leaves | GitHub, Launchpad and Ubuntu changelogs | repo content, package names, metadata | live | in plugins.allow |
| plugin | jorah-google (Calendar, Gmail, Contacts read-only) (private) | leaves | Google APIs through gog | API queries, OAuth grant use, mail, calendar and contacts read back in | installed-off | on a load path, not in plugins.allow |
| plugin | jorah-youtube (channel read-only) (private) | leaves | YouTube Data and Analytics APIs | API queries, channel and video metadata read back in | source-only | not in plugins.allow or plugins.load.paths |
| plugin | jorah-sites (signed-in sites, EduPage first) (private) | leaves | Adam's signed-in sites (config/sites) | page requests with Adam's session, page text read back in | source-only | not in plugins.allow or plugins.load.paths |
| plugin | jorah-ios (builds on the Mac) | leaves | Adam's Mac over the tailnet | repo content, build logs | live | in plugins.allow |
| plugin | jorah-phone (private) | local | jorah-phone on 127.0.0.1:43212 | phone events (place name, wake time, Focus) | installed-off | plugins.entries.jorah-phone.enabled = false; the iPhone sends events in over the tailnet; the plugin itself stays on loopback |
| plugin | jorah-proactive | local | 127.0.0.1:43212 | today's picture, open loops | live | in plugins.allow |
| plugin | jorah-voice-provider (Talk) | local | jorah-voice on 127.0.0.1 | voice audio | live | in plugins.allow |
| plugin | jorah-guard | local | none | tool names and taint marks | live | in plugins.allow |
| plugin | jorah-errands | local | none | reminders, shopping lists | live | in plugins.allow |
| plugin | jorah-video | local | media worker on the PC | video state, transcripts | live | in plugins.allow |
| service | text to speech | local | local TTS command (tts-local-cli) | reply text | live | messages.tts.provider = tts-local-cli |
| service | jorah-voice (speech in and out) | unknown | 127.0.0.1:43210, reached through Tailscale Serve | voice audio | unknown | not in OpenClaw config; a systemd service, not in OpenClaw config: check with systemctl |
| service | jorah-watchdog alerts | leaves | Telegram | down/up alerts (metadata) | unknown | not in OpenClaw config; a systemd timer, not in OpenClaw config |
