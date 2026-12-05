# Data-boundary report

Basis: repo only, nothing read live. Overall: **mixed**. M3 gate (nothing private connects): **unknown: jorah-google, jorah-youtube, jorah-sites, jorah-phone not read**.
Leaves the PC and live: none.
Unknown: none.

| Kind | Name | Leaves PC | Destination | Data | Status | Why |
|---|---|---|---|---|---|---|
| model | main agent model | leaves | Anthropic API | chat text, tool results, files read into context, memory snippets | not checked | repo only |
| model | deep agent model | leaves | Anthropic API | chat text, tool results, files read into context | not checked | repo only |
| model | background agent model (heartbeat, jobs) | leaves | Anthropic API | heartbeat prompts, job text | not checked | repo only |
| model | default model (Dreaming and agents without their own) | leaves | Anthropic API | memory text (Dreaming), chat text | not checked | repo only |
| channel | Telegram bot | leaves | Telegram (api.telegram.org) | chat text, files and photos sent, voice notes | not checked | repo only |
| channel | Tailscale Serve (Mac HUD, iPhone) | leaves | Adam's tailnet devices via Tailscale (tailnet only, never Funnel) | chat text, voice audio, files from Jorah, metadata | not checked | repo only; Serve itself runs on Windows; the Gateway's publicOrigin shows it is wired |
| plugin | web search (DuckDuckGo) | leaves | DuckDuckGo | search queries | not checked | repo only |
| service | headless browser and web_fetch | leaves | any public website | URLs, page requests | not checked | repo only |
| plugin | jorah-github | leaves | GitHub (api.github.com, github.com) as the jorah-bot App | repo content, branch names, draft pull request text | not checked | repo only |
| plugin | jorah-projects | leaves | GitHub, Launchpad and Ubuntu changelogs | repo content, package names, metadata | not checked | repo only |
| plugin | jorah-google (Calendar, Gmail, Contacts read-only) (private) | leaves | Google APIs through gog | API queries, OAuth grant use, mail, calendar and contacts read back in | not checked | repo only |
| plugin | jorah-youtube (channel read-only) (private) | leaves | YouTube Data and Analytics APIs | API queries, channel and video metadata read back in | not checked | repo only |
| plugin | jorah-sites (signed-in sites, EduPage first) (private) | leaves | Adam's signed-in sites (config/sites) | page requests with Adam's session, page text read back in | not checked | repo only |
| plugin | jorah-ios (builds on the Mac) | leaves | Adam's Mac over the tailnet | repo content, build logs | not checked | repo only |
| plugin | jorah-phone (private) | local | jorah-phone on 127.0.0.1:43212 | phone events (place name, wake time, Focus) | not checked | repo only; the iPhone sends events in over the tailnet; the plugin itself stays on loopback |
| plugin | jorah-proactive | local | 127.0.0.1:43212 | today's picture, open loops | not checked | repo only |
| plugin | jorah-voice-provider (Talk) | local | jorah-voice on 127.0.0.1 | voice audio | not checked | repo only |
| plugin | jorah-guard | local | none | tool names and taint marks | not checked | repo only |
| plugin | jorah-errands | local | none | reminders, shopping lists | not checked | repo only |
| plugin | jorah-video | local | media worker on the PC | video state, transcripts | not checked | repo only |
| service | text to speech | local | local TTS command (tts-local-cli) | reply text | not checked | repo only |
| service | jorah-voice (speech in and out) | local | 127.0.0.1:43210, reached through Tailscale Serve | voice audio | not checked | repo only; a systemd service, not in OpenClaw config: check with systemctl |
| service | jorah-watchdog alerts | leaves | Telegram | down/up alerts (metadata) | not checked | repo only; a systemd timer, not in OpenClaw config |
