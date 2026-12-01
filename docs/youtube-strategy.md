# YouTube channel strategy (2026-12-01)

Status: **the working plan since 2026-12-01.** Adam read the summary and said to continue with everything up to the first recording. The strategy itself installs, schedules and changes nothing on YouTube; section 11 lists what is still Adam's.
It follows ADR 0013 point 8: the channel learns from its own data, and every claim carries a tag.

- `[verified: channel data]` read from the channel with `jorah-youtube` on 2026-12-01.
- `[verified: link]` a YouTube or Google page, read by a research agent on 2026-12-01.
- `[secondary: link]` a third party's report. All niche view counts below are secondary.
- `[inference]` a guess, to be tested.

## 1. Where the channel is today

- Channel "Rovi" (`@rovi-hrs`), created 2023-11-19: 282 subscribers, 108,816 lifetime views. [verified: channel data]
- 25 public videos, all from 2025, last upload 2025-06-24. English titles. [verified: channel data]
  - 14 videos of 3 minutes or less: 7,380 views, median 568.
  - 11 longer videos: 3,085 views, median 245.
- **Unknown:** the channel reports 146 videos and 108,816 views, but the list holds 25 videos with 10,465 views. Where the other views came from was not checked.
- Adam's decisions (2026-12-01): Rovi is not revived. AI and Jorah first; the Jorah robotic arm and other hardware later. Up to 10 videos a month is possible, because Adam only films and Jorah does the rest. The goals are reputation, users for a public Jorah, income and reach together; when two goals pull a topic apart, split it into two videos.

## 2. What YouTube itself says matters

- Recommendations use watch and search history, likes, dislikes, "Not interested" and satisfaction surveys, "not just watch time". [verified: https://support.google.com/youtube/answer/16089387]
- Tags "play a minimal role". [verified: https://support.google.com/youtube/answer/146402]
- There is no channel-wide score; a video on a new topic has to find its own audience. Subscribers click about 10% or less of the uploads they are shown. [secondary: ppc.land reports of Creator Insider, 2026-09-02 and 2026-11-25]
- For a channel with no viewer history, the system matches the video's topic to viewers who like that topic, and stops showing it if they don't respond. [secondary: same]
- Since April 2026 inactive subscribers get no push alerts. [secondary: air.io, citing TeamYouTube]
- No official statement was found on upload frequency, video length, upload time for evergreen videos, or a penalty for a dormant channel. **Unknown, so the strategy does not rely on them.**
- "Test & compare" tests up to 3 titles or thumbnails and picks the winner by **watch-time share, not clicks**. Long videos only, desktop Studio. [verified: https://support.google.com/youtube/answer/13861714]
- The "Intro" metric is the share still watching at 0:30, compared with the channel's last 10 videos. YouTube's advice: the opening must match the title and thumbnail. [verified: https://support.google.com/youtube/answer/9314415]
- Auto-dubbing is open to all creators and does not hurt the original's discovery. An English video dubs into 20 listed languages (Spanish, Hindi, Portuguese, German, French, Japanese, Polish and others). Czech is not a source or target language. [verified: https://blog.youtube/news-and-events/youtube-auto-dubbing-expressive-speech/, https://support.google.com/youtube/answer/15569972, the second re-read 2026-12-01]
- Templated or mass-produced AI content with no original insight can't be monetized; using AI to help with scripts is allowed and needs no disclosure. [verified: https://support.google.com/youtube/answer/1311392, https://support.google.com/youtube/answer/14328491]
- Partner Program, lower tier: 500 subscribers, 3 public uploads in 90 days, 3,000 watch hours in 12 months. Ad revenue: 1,000 subscribers and 4,000 hours. Czechia is eligible. New terms apply from 2027-02-01 (not read). [verified: https://support.google.com/youtube/answer/13429240, https://support.google.com/youtube/answer/72851]

What follows from this [inference]: reach comes from each video satisfying the people who click it. The levers are topic choice, an honest title and thumbnail, the first 30 seconds, and learning from each report. Volume, tags and posting time are not levers.

## 3. The niche

All numbers are [secondary: https://developereducators.com/best/openclaw/ and its channel pages, read 2026-12-01]; YouTube pages could not be read directly.

- The large channels (NetworkChuck, Alex Finn, Cole Medin) make 24 to 32 minute setup and hype videos. Almost everything is in English; no Czech OpenClaw video was found.
- **Security is where small channels beat their size.** Snapper AI (4.8K subscribers, about 3K views a video) reached 30.7K with a security guide. Another channel at about 250 views a video reached 57.9K and 63K with secure-setup videos. Low Level's "openclaw security situation is insane" has 405K.
- Gaps with real incidents behind them but no titled video among the top 195: malicious skills (Snyk's ToxicSkills, ClawHavoc) and prompt injection demos. [secondary: https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/]
- Steady search demand [verified: YouTube autocomplete, 2026-12-01]: "openclaw security", "openclaw secure setup", "openclaw docker sandbox", "claude code security best practices", "build your own jarvis with claude code", "open claw vs hermes".
- Risk [inference]: attention is moving from OpenClaw to Hermes Agent. The channel should be about a personal AI assistant, with the framework's name in a title only where people search for it.
- Looks worn out [inference]: "AI employee", "RIGHT NOW", "the only tutorial you'll ever need", "goodbye X".

## 4. Positioning

**One person building a real, always-on personal AI, and proving on camera what it can and can't be trusted with.** Later: the same assistant gets a robot arm.

Why this can win [inference]: the niche is full of setup tutorials and hype. Jorah has what they lack: a working system with gates, approval cards, a second check, a leak gate and evidence for each. Eight minutes with a real test is shorter and more credible than a 30-minute install guide.

**Channel:** keep this channel, rename it. Reasons: 282 subscribers count toward the 500 for the Partner Program, the old audience likes hardware (which returns with the arm), and nothing official says an old catalogue hurts. Costs: the name "Rovi" no longer fits. Old videos go in one playlist, "Rovi robot (2025)", and stay public. The new name is Adam's choice; a personal name fits AI plus hardware better than "Jorah" [inference].

**Language:** English, with auto-dubbing on, and Czech subtitles from the transcript.

## 5. Content plan

One video, one promise, one kind of viewer. If a topic serves both a searcher and a browser, it becomes two videos that link to each other (Adam's split rule).

| Pillar | Viewer | Found through | Serves |
|---|---|---|---|
| A. Attack and defend my own assistant | Wants to run an agent safely | Search and Suggested | Reputation, reach |
| B. Building the "Jarvis" | Curious about a personal AI | Home | Reach, income |
| C. Do it yourself | Wants to install it | Search | Users for a public Jorah |
| D. Hardware (the arm) | Makers, the old audience | Home | Reach; starts later |

First 8 videos, in order. Titles are working titles; the upload pack still makes 3 options each.

1. I tried to hack my own AI assistant (prompt injection by email and web page; what stopped it, what didn't). A
2. OpenClaw secure setup in 8 minutes: sandbox, secrets, approvals. A, search
3. Check an OpenClaw skill before you install it (malicious skills). A, gap
4. My AI assistant runs with my laptop closed: the whole system. B
5. Claude Code guardrails for an agent that is always on. A, search
6. The 7 things my AI may never do without my yes (approval cards). A/B
7. OpenClaw vs Hermes: which is safer to run 24/7? Only if both are really tested. A, timely
8. My AI edited this video (the studio pipeline). B

Pillar C waits for the public Jorah. Pillar D waits for the arm.

**Before filming security videos:** they show techniques and results, never Jorah's live config, addresses or the exact rules of its guard. The leak gate catches secrets, not a published map of the defences. Adam decides per video what is shown.

## 6. Quality rules

A script is filmed only if all hold:

1. It contains something that happened in Adam's own build: a test, a failure or a measured number, shown on screen. (This is also what keeps the channel clear of the mass-produced AI content rule.)
2. The first 30 seconds show the result or the stake, and deliver what the title promises. No logo intro.
3. Every claim on screen is proven on screen or tagged as a guess.
4. Adam has edited the script into words Adam would say.
5. Leak gate and the AI disclosure checklist pass.

Packaging: a concrete result or stake, in plain words; at most 4 words on the thumbnail with a face and one object [inference]. Every video runs Test & compare with the pack's 3 thumbnails; Adam starts it in Studio.

## 7. Cadence

Recommendation: **ramp to 10, don't start at 10.**

- Weeks 1 to 4: one video a week (videos 1 to 4), filmed in batches of two.
- From week 5: two a week, up to 10 a month, **only while** the median 0:30 retention and average % viewed of the last 4 videos are not below the 4 before, and every script passed section 6.

Why: the first 7-day report and a channel median need 3 or more published videos, so 10 videos in month one would be made blind. Nothing official says frequency raises reach, and the monetization rule punishes volume without insight.

## 8. Shorts

Not at the start. The Shorts feed now favours original clips, and whether Shorts viewers move to long videos is unknown. After video 6, test: one vertical clip per video for 4 videos (one proof moment, 30 to 45 s, with the "Related video" link). Keep them only if the long videos' traffic sources show viewers arriving from Shorts.

## 9. The learning loop

Per video, from the 48 h, 7 day and 28 day reports: 0:30 retention, average % viewed, the segment that lost most viewers, traffic sources, subscribers gained per 1,000 views, and the Test & compare result. Monthly growth notes end with 3 things to try.

Decisions use the channel's own median, not outside benchmarks. A topic or format is dropped after 3 videos below the median, and doubled after 2 above it [inference: thresholds to adjust].

Impressions and click-through rate come from the Reporting API's reach report (`video_thumbnail_impressions` and its CTR, added 2026-01-15) [verified: https://developers.google.com/youtube/analytics/revision_history]. The import is built (#34, commit a00b4e3). They stay unknown until Adam creates the reach job; the steps are in `docs/runbooks/youtube.md`, "Thumbnail impressions and click-through rate".

## 10. Milestones

- 500 subscribers and 3,000 watch hours: lower Partner Program tier, which also unlocks Hype. As an illustration only: at 8 minutes and 40% viewed, 3,000 hours is about 56,000 views. The 40% is an assumption, not a forecast.
- 1,000 subscribers and 4,000 hours: ad revenue.
- No date is promised for either. Unknown until the first reports exist.

## 11. What needs Adam

Done by Adam in Studio (Jorah never changes channel settings):

1. Choose the new channel name and handle, and rename.
2. Put the old videos in one playlist.
3. Turn on auto-dubbing and review the first dub.
4. Start Test & compare on each upload.

Done by Adam in a Terminal attached to no agent:

5. Create the reach job (`jorah-youtube reach-job create`, then `--confirm`), so reports get impressions and CTR.

Adam's yes of 2026-12-01 ("continue to do everything") covers committing this file and giving Jorah these rules for scripts and upload packs.

## 12. Not checked

- Thumbnails of competing videos, Reddit and Hacker News threads, Google Trends (blocked).
- Subscriber counts for several named channels.
- Any official view on reusing an old channel versus starting a new one.
- The 2027 Partner Program terms.
