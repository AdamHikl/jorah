# Data-boundary report

Basis: values file unreadable.json. Overall: **unknown**. M3 gate (nothing private connects): **unknown: jorah-google, jorah-youtube, jorah-sites, jorah-phone not read**.
Leaves the PC and live: none.
Unknown: model-main, model-deep, model-background, model-default, telegram, web-search, browser, jorah-github, jorah-projects, jorah-google, jorah-youtube, jorah-sites, jorah-ios, jorah-phone, jorah-proactive, jorah-voice-provider, jorah-guard, jorah-errands, jorah-video, tts, jorah-voice, watchdog.

| Kind | Name | Leaves PC | Destination | Data | Status | Why |
|---|---|---|---|---|---|---|
| model | main agent model | leaves | Anthropic API | chat text, tool results, files read into context, memory snippets | unknown | read failed: agents.entries.main.model.primary |
| model | deep agent model | unknown | provider 'someproxy' not in registry | chat text, tool results, files read into context | live | someproxy/opus |
| model | background agent model (heartbeat, jobs) | unknown | Anthropic API | heartbeat prompts, job text | unknown | agents.entries.background.model.primary unset or unreadable |
| model | default model (Dreaming and agents without their own) | unknown | Anthropic API | memory text (Dreaming), chat text | unknown | agents.defaults.model.primary unset or unreadable |
| channel | Telegram bot | leaves | Telegram (api.telegram.org) | chat text, files and photos sent, voice notes | unknown | read failed: channels.telegram.dmPolicy |
| channel | Tailscale Serve (Mac HUD, iPhone) | leaves | Adam's tailnet devices via Tailscale (tailnet only, never Funnel) | chat text, voice audio, files from Jorah, metadata | source-only | gateway.publicOrigin unset; Serve itself runs on Windows; the Gateway's publicOrigin shows it is wired |
| plugin | web search (DuckDuckGo) | leaves | DuckDuckGo | search queries | unknown | read failed: plugins.allow |
| service | headless browser and web_fetch | leaves | any public website | URLs, page requests | unknown | read failed: browser.enabled |
| plugin | jorah-github | leaves | GitHub (api.github.com, github.com) as the jorah-bot App | repo content, branch names, draft pull request text | unknown | read failed: plugins.allow |
| plugin | jorah-projects | leaves | GitHub, Launchpad and Ubuntu changelogs | repo content, package names, metadata | unknown | read failed: plugins.allow |
| plugin | jorah-google (Calendar, Gmail, Contacts read-only) (private) | leaves | Google APIs through gog | API queries, OAuth grant use, mail, calendar and contacts read back in | unknown | read failed: plugins.allow |
| plugin | jorah-youtube (channel read-only) (private) | leaves | YouTube Data and Analytics APIs | API queries, channel and video metadata read back in | unknown | read failed: plugins.allow |
| plugin | jorah-sites (signed-in sites, EduPage first) (private) | leaves | Adam's signed-in sites (config/sites) | page requests with Adam's session, page text read back in | unknown | read failed: plugins.allow |
| plugin | jorah-ios (builds on the Mac) | leaves | Adam's Mac over the tailnet | repo content, build logs | unknown | read failed: plugins.allow |
| plugin | jorah-phone (private) | unknown | jorah-phone on 127.0.0.1:43212 | phone events (place name, wake time, Focus) | unknown | read failed: plugins.allow; the iPhone sends events in over the tailnet; the plugin itself stays on loopback |
| plugin | jorah-proactive | unknown | 127.0.0.1:43212 | today's picture, open loops | unknown | read failed: plugins.allow |
| plugin | jorah-voice-provider (Talk) | unknown | jorah-voice on 127.0.0.1 | voice audio | unknown | read failed: plugins.allow |
| plugin | jorah-guard | unknown | none | tool names and taint marks | unknown | read failed: plugins.allow |
| plugin | jorah-errands | unknown | none | reminders, shopping lists | unknown | read failed: plugins.allow |
| plugin | jorah-video | unknown | media worker on the PC | video state, transcripts | unknown | read failed: plugins.allow |
| service | text to speech | unknown | local TTS command (tts-local-cli) | reply text | unknown | read failed: messages.tts.provider |
| service | jorah-voice (speech in and out) | unknown | 127.0.0.1:43210, reached through Tailscale Serve | voice audio | unknown | not in OpenClaw config; a systemd service, not in OpenClaw config: check with systemctl |
| service | jorah-watchdog alerts | leaves | Telegram | down/up alerts (metadata) | unknown | not in OpenClaw config; a systemd timer, not in OpenClaw config |
