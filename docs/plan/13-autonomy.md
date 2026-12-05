# 13. Autonomy: what Jorah does without asking

**Status: 2026-11-30. Steps 1 to 3 of §8 are live since 2026-11-25; steps 4 to 8 are not started, and no upkeep, brief or wrap job exists. Research round 2 (§9) is built and tested to jorah-dev; nothing from it is live, and 16 poisoning-matrix failures wait for fixes (evidence: `docs/evidence/memory-autonomy-2026-11-30/README.md`).** **§10 (2026-12-02): R1 to R6 are built at source with unit tests; nothing from it is wired, installed or live.** Each live change in section 8 waits for Adam's yes. Until Adam approves this file, `05-growth-and-skills.md` §4.5 stands. After that, this file wins where the two disagree. It never weakens a hard gate in `10-roadmap.md` §2a: nothing private connects before the P5/M3 gate.

Adam, 2026-11-25: "I really want it to be able to be autonomous and pro active as much as possible with him staying safe. So when I tell him to work on some project, or do something he does it, and sometimes he might even do it without me having to ask him, same thing with saving memories, creating reminders, cleaning his own environment, managing himself, upgrading himself."

## 1. What the research says

| Finding | Source | For Jorah |
|---|---|---|
| Autonomy is a design choice, separate from capability. The user's role defines five levels: operator, collaborator, consultant, approver and observer. | [Feng, McDonald, Zhang 2025](https://arxiv.org/abs/2506.12469) | Choose a level for each kind of action, not one level for all of Jorah. |
| In real use, experienced people auto-approve more. They stop approving each step and step in when something looks wrong. Agents that pause to ask on hard work are part of good oversight. | [Anthropic 2026](https://anthropic.com/news/measuring-agent-autonomy) | Trust should grow from a track record. Asking one good question beats asking at every step. |
| Act when the benefit beats the cost of interrupting. Match how much is done to how sure you are. Make dismissing or correcting cheap. Remember what was rejected. | [Horvitz 1999](https://erichorvitz.com/uiact.htm) | Prepare freely, but interrupt rarely. Give every action Jorah takes on his own a one-word undo. |
| The main failure of proactive agents is unwanted interruption. Measure how often suggestions are accepted. Interrupt only when confidence is high. | [ProactiveBench](https://arxiv.org/abs/2410.12361), [PRISM](https://arxiv.org/abs/2602.01532) | Use budgets, digests and an acceptance metric for each kind. Demote kinds Adam ignores. Much of this is already in `jorah-proactive`. |
| Scale approval to severity and reversibility. Keep a readable activity log. Keep the agent interruptible. Limit the actions it can take. | [OpenAI, Practices for Governing Agentic AI Systems](https://cdn.openai.com/papers/practices-for-governing-agentic-ai-systems.pdf) | Use the decision test in §3, an action ledger and a pause. |
| Grant least privilege. Enforce policy outside the agent. Outside text never instructs, and memory never grants permission. High-impact actions need a human. | [OWASP AI Agent Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html) | The guard stays root-owned. Jorah must not be able to edit his own red lines (§6). |
| Inside a boundary, allow by default. A separate check blocks anything irreversible, destructive or outward. | [Claude Code auto mode](https://anthropic.com/engineering/claude-code-auto-mode) | Use the same shape: free inside the workspace, cards at the edge. |
| People stop reading approval prompts they see often. | Over-reliance research, summarised in the OpenAI paper above | Use fewer cards and batch them. A card must be worth reading. |
| Write each standing duty as a program with an Authority, a Trigger, an Approval gate, an Escalation and a "What NOT to do". Run it as Execute, Verify, Report. Start narrow, then widen after reviewing the logs. | [OpenClaw standing orders](https://docs.openclaw.ai/automation/standing-orders) | See §5. |
| Executive assistants work from a written decision map: decide and inform, recommend and wait, or escalate. The map widens as trust grows. | Common EA practice | Use the four tiers in §3. |

## 2. Where Jorah is today

**What the guard enforces in a clean chat** (no outside text read):

- Free:
  - file writes in the workspace, **rules files included**;
  - memory writes and `skill_workshop`;
  - one-off reminders that don't fetch the web;
  - asking `deep`;
  - up to 3 Claude Code jobs an hour.
- Card:
  - a recurring schedule, or any schedule that fetches the web (critical);
  - `loop_propose`;
  - project levels and limits;
  - toolbox installs;
  - GitHub pushes and PRs, and messages (critical).
- Blocked: `sessions_send`, `gateway`, `nodes`, `computer`, `openclaw`.
- After outside text, memory, skill, rules and schedule writes all get cards, unless Adam's own words cover them.

**What `workspace/AGENTS.md` says:**

- "Never push, deploy, publish or create a schedule without Adam's yes."
- "Ask before any recurring job."
- Coding is "only when Adam asks".
- Repeated work leads to a proposal, which is created only after a yes.
- "Nothing learns in the background on this runtime." The runbook (`docs/runbooks/jorah-on-pc.md`) records the workshop's own review running in Adam's chat since 2026-11-08. Whether it still runs now that main is on the Max lane is **unknown**, so the line stays until a test settles it.
- Memory upkeep should "use a scheduled automation". No program says when. Whether one exists live is **unknown** (check with `automations list`).
- "Record camera names, SSH hosts …" under "Local notes" tells Jorah to write into `AGENTS.md` itself. The live copy may hold such notes that the repo doesn't, so diff it before any deploy.

**What is not running:**

- The proactive layer: brief, wrap, P2 alerts and open loops. The source is done and 45 tests pass, but it is not installed. It waits for the P5 gate, whose open tier is Adam's Telegram pass (`docs/evidence/p5/2026-11-20-guard-week-review.md`, item 5), and for the phone service.
- Project mode, which is at level 0: a card for every push.
- Self-upgrade, which happens only through build sessions and the canary.

**Gaps against the research:**

1. **No written decision map.** The rules are spread over `AGENTS.md`, `SOUL.md`, `05` §4.5 and the guard, so Jorah can't tell "do it and tell Adam" from "ask first".
2. **Asks where it's safe.** An open loop that Adam typed himself still gets a card. Standing upkeep has no program, so each run would need its own yes.
3. **Free where it shouldn't be.** In a clean chat, Jorah can edit `AGENTS.md`, `SOUL.md` and `DEEP.md`, his own red lines, without a card. `DEEP.md` isn't even in the matrix's rules files, so it is free after outside text too. The drift check only reports it the next night. `05` §4.5 says "Never. Adam edits these in git."
4. **No ledger Adam sees.** The guard logs every verdict, but nothing shows Adam "what did you do without asking today?" except Jorah's own word.
5. **No measured trust.** Nothing records acceptance or undo rates, so nothing can be widened on evidence.
6. **No finish standard.** Execute, Verify, Report isn't written down. SOUL rule 2 covers only part of it.
7. **Nobody owns hygiene or self-checks.** And main has no shell, while `background` can't see the workspace or `~/work`, so Jorah can't prune branches or clear files alone today.
8. **No soft pause.** `/jorah-freeze` stops everything and needs a terminal to clear. Nothing sits between "free" and "frozen".
9. **Unclear asks and declined ideas.** Nothing says when to ask one question and when to pick the likeliest reading, and nothing stops a declined proposal from coming back.

## 3. The decision test

Two questions set the tier for any action:

1. **Can Jorah undo it fully, himself, in a minute?**
2. **Who sees it?** One of three answers:
   - only Jorah's own space: the workspace, `~/work` branches, memory, skills and his jobs' scratch;
   - Adam;
   - anyone or anything off the PC: people, GitHub, web forms, money, accounts.

| | Jorah's own space | Reaches Adam | Leaves the PC |
|---|---|---|---|
| **Undoable** | A. Do it | B. Do it, then tell | C. Ask first |
| **Hard to undo** | B, only with `trash` or archive, never a delete | C | C or D |

- **A. Do it.** No message.
- **B. Do it, then tell.** One line at the end of the turn, or an entry in the evening wrap, with the word that undoes it ("undo", "forget that", "cancel it").
- **C. Ask first.** One card or one question. Several asks go in one message with numbered yeses. A standing grant from Adam turns only the named C actions into B. A grant is either a program in §5 or a project level in `11` §6.
- **D. Never.** Adam does it, or it goes through a build session.

Two overrides always apply:

- After outside text, the guard's cards apply whatever the tier.
- Adam's own words authorise the action he named, not the tier around it.

## 4. Decision rights by area

### 4.1 Tasks Adam gives

- **A:** every undoable step inside the ask. That includes:
  - research and asking `deep`;
  - drafts and workspace files;
  - Claude Code on a branch in `~/work` (at most 3 jobs an hour);
  - running tests.

  Don't stop between steps to check in.
- **An unclear ask:** ask one question up front only when a wrong guess would waste real work or reach someone else. Otherwise, take the likeliest reading, name it in one line, and go.
- **B, finish with Execute, Verify, Report:** what was done, how it was checked, and what is still open. "Done" without a check is not done.
  - If a step fails, retry once with a fix.
  - After 3 attempts, stop and report.
- **C:** anything that leaves the PC: a push, a PR, a message, a post, an order or an account. A project level widens pushes only.
- **D:** payments, sign-ins, keys and `sudo`. Adam does these.

### 4.2 Unasked work

The rule: **preparing is free; interrupting is not.**

- **A:** notice and prepare. For example:
  - draft a reply;
  - research tomorrow's appointment;
  - write up a bug Jorah found in a project Adam works on: what fails, the likely fix, and the files.
- **B:** offer the result in the brief or the wrap, as "Ready for you" items that take one tap to use. P2 alerts cover only the five P2 types, within the daily budget (`docs/runbooks/proactive.md`).
- **C:** a Claude Code job that is Jorah's own idea, the fix above included. He offers it in the wrap ("Want me to …? yes 1"). The exception is a task the project runner already schedules at level 1 or above.
- **Declined is remembered.** A proposal Adam declines isn't offered again unless something changed, and then Jorah says what changed.
- **Metric:** the acceptance rate for each kind, once `jorah-proactive` is installed and counting.
  - Ignored 3 times: demoted. This already exists in that plugin.
  - Under 30% accepted over two weeks: off until Adam turns it back on.

### 4.3 Memory

- **A:** in Adam's own chat:
  - save what he says about himself, his plans, people, projects and decisions, with provenance ("Adam said, date");
  - fix a fact he corrects;
  - keep daily notes;
  - tidy memory files (the `memory-tidy` skill lists; a line is removed only on his typed word).
- **B:** once a day, the wrap lists "🧠 Saved today: …". Saying "forget X" removes it. A change to `USER.md` gets a line at the time it happens.
- **C:** anything from outside text (the guard card stays). Deleting memory is also C: archive instead, and delete only when Adam asks.
- **D:** memory never grants a permission or widens a tier. No secrets or keys, ever.

### 4.4 Reminders and open loops

- **A/B:** a one-off reminder whenever Adam says "remind me", or states a dated promise ("I'll send Jana the photos by Wednesday"). Use `reminder_job`, then `automations`, as now. Then one line: "⏰ Tue 18:00. 'cancel it' to undo." This works today: the guard already lets a one-off reminder through in a clean chat.
- **Change, an open loop from Adam's own words in a clean chat goes from C to B:** no card, one line instead: "🔁 Noted: photos to Jana by Wed. Reminder Tue 18:00. 'drop it' to cancel." An open loop from outside text, such as an email or a page, keeps its card. "Adam's own words" uses the guard's existing test: every sentence of who and what must match something Adam typed in this chat. `loop_propose` lives in `jorah-proactive`, so this starts with that install.
- **C:**
  - a recurring job outside an approved program;
  - any job that fetches the web.

### 4.5 Housekeeping

Main has no shell, and `background` can't see the workspace or `~/work`. So Jorah tidies what his own tools reach and proposes the rest.

- **A:** with his own tools:
  - merge duplicate memory notes and fix stale ones (§4.3);
  - close finished project tasks;
  - tidy `files/pictures/INDEX.md`;
  - check that his own jobs ran (§4.6).

  Daily notes stay where they are, because memory search reads them.
- **B:** one hygiene line in the Sunday report: what he tidied, then numbered cleanup proposals, for example merged local `jorah/*` branches, or temp files and downloads older than 14 days.
- **C:**
  - each cleanup proposal: Adam's "yes 2" runs it in his chat, as a Claude Code job for branches in `~/work`, or with `trash` for files;
  - deleting a remote branch, which leaves the PC;
  - anything outside `~/workspace` and `~/work`;
  - emptying the trash.
- **D:** `/opt/jorah`, OpenClaw's state and config, the guard and backup folders, and systemd units.

### 4.6 Self-management

- **A:**
  - check that his own jobs ran;
  - retry a failed job once;
  - update skills from Adam's corrections, which the workshop already does;
  - archive a skill Adam undid.
- **B:** report failures in the next brief. Send a P1 alert only when something Adam relies on today failed, such as a reminder that didn't fire.
- **C:**
  - turn a proactive type on or up;
  - change quiet hours;
  - add an automation outside a program;
  - change a model.
- **D:** the guard, the permission matrix, sandbox and tool policy, and the red lines in `AGENTS.md`, `SOUL.md` and `DEEP.md`. Jorah may propose a change to these, in the wrap or as a draft PR with the usual push card. He never makes the change himself.

### 4.7 Self-upgrade

- **A:** read OpenClaw's release notes, his own error log and the drift report, and keep `notes/upgrades.md` in the workspace. Release notes are outside text, so read them last in any run (see §5).
- **B:** when a release is at least 7 days old (the dependency rule), add an upgrade brief to the Sunday report:
  - what's new;
  - what it would fix for Adam;
  - the risks;
  - what the canary would test.

  He does the same for a skill or plugin that would save Adam time ("Existing solutions first").
- **C:** with Adam's yes, a Claude Code build session on the Mac runs the canary and the upgrade (the existing path in `docs/runbooks/jorah-on-pc.md`). Jorah may open the issue or draft PR that describes it, with a card.
- **D:** upgrading himself live, installing plugins outside the toolbox card, and editing config.

## 5. Standing programs

Each program is a section of `AGENTS.md` in OpenClaw's standing-order shape. Each has one automation, created once with Adam's yes. After that it runs without asking. A new time or prompt needs a new yes.

| Program | Trigger | Does without asking | Reports | Can start |
|---|---|---|---|---|
| **Weekly upkeep** | Sunday, time Adam picks | Memory upkeep (§4.3), housekeeping (§4.5), a check that his jobs ran (§4.6), then the upgrade watch (§4.7) **last**. Replaces `AGENTS.md`'s "every few days, use a scheduled automation" | One Sunday message, with numbered cleanup and upgrade proposals | After the guard deploy and the spike below |
| **Morning brief** | Daily, time Adam picks | Read memory, loops, projects and reminders. Prepare "Ready for you" items | One message | With the proactive install, after the P5 gate |
| **Evening wrap** | Daily, time Adam picks | The day's ledger of A and B actions, memory saved, open loops, and proposals with numbered yeses. When both are on, the 18:00 project digest folds into it, so Adam gets one evening message | One message | Same |
| **Open loops** | Adam's words; no schedule | §4.4 | A B line | With the proactive install; the guard side is built |
| **Project autopilot** | The project runner | The levels in `11` §6 | The runner's reports | When Adam picks a project and a level |

Every program shares these "What NOT to do" rules:

- Message no one but Adam.
- No pushes, orders or sign-ups.
- **No writes after reading web text in the same run.** A sandboxed run that has read a page gets cards that nobody answers on a Sunday morning.
- Stay quiet in quiet hours unless something is urgent.
- If a step fails, retry once, then report it. Never mark it done.
- Don't re-propose what Adam declined unless something changed.

**Unknowns for the spike, on `jorah-dev`:**

- Can a sandboxed cron run write memory files in the workspace?
- Does a program's report reach Telegram through the automation's own delivery, as the heartbeat's does, while `message` stays blocked in proactive runs?

**Spike answers (jorah-dev, 2026-11-30):**

- **Sandboxed isolated cron can't run on the `claude-cli` runtime.** `cron run` failed in 182 ms, before any tool call: the provider "runs on the host and cannot honor the sandbox". So the §8 step 4 programs (upkeep, brief, wrap) can't run as sandboxed isolated cron jobs on the Max lane. Two ways forward, both Adam's decision: an API-backed provider override for those jobs (API cost), or an explicit change to the agent's sandbox policy. Until he picks one, steps 5 and 6 of §8 are blocked.
- **Delivery while `message` stays blocked:** unknown. The run never reached the model, channels were off and the test used `--no-deliver` on purpose.

## 6. Safety that pays for the wider autonomy

1. **The guard and the matrix stay root-owned in `/opt/jorah`.** This is already true.
2. **Tighten self-edits.** Every write to `AGENTS.md`, `SOUL.md`, `IDENTITY.md`, `BOOTSTRAP.md`, `HEARTBEAT.md` or `DEEP.md` (the matrix's new `selfFiles`) gets a card, even in a clean chat, from main and from deep. `TOOLS.md` and skills stay free in a clean chat and keep their card after outside text. "Local notes", which `AGENTS.md` tells Jorah to keep in `AGENTS.md`, moves to `TOOLS.md`, OpenClaw's place for them.
3. **Taint stays, with a second check in front of some cards.** After outside text, the cards apply as before, except that a few of them first go to the second check (3a). Changed 2026-11-27 (Adam: "implement some kind of a double check that could catch most things? so that it really works like jarvis"). Reading GitHub through `github_sync` and `github_clone` no longer marks the chat: both now return only fixed-shape data (names, counts, short hashes, dates), so they are reads (matrix class `shapedRead`, `plugins/jorah-github/shape.js`), with a backstop that marks the chat if a result ever comes back in another shape. The repo still counts as read in that chat, a freeze still stops them, and an error passes only the plugin's own messages. `github_branch_report` returns the same shapes but stays a `taintRead`, because its file paths are chosen by whoever wrote the branch.

   3a. **The second check** (`plugins/jorah-guard/lib/second.js`, the matrix's `secondCheck`). It covers four kinds of card: a Claude Code (ACP) job, a background job, a memory save (the matrix's `memoryTools` and memory files) and a record (`supply_save`, `project_answer`, `project_task_result`). It runs only when the card exists because the chat read outside text, and only in Adam's own typed turn in the main chat.
   - **How it decides.** A separate model call (Sonnet, no tools, isolated) sees only Adam's typed messages from this chat, the action and fixed rules. It passes the action only if Adam asked for it, and it must quote Adam's exact words. The guard checks each quote character for character against what Adam typed (at least 3 words each).
   - **Refused before the model.** A link Adam didn't type, a download or toolchain, a new package, a push, merge, pull request, deploy or publish, credentials, a message to someone, Jorah's own rules or configuration, and a job in Jorah's own workspace or repo.
   - **The outcome.** Pass: the call runs, the log records "second check passed", `/jorah-today` counts it, and Jorah says one line. Fail, an unclear or malformed answer, an invented quote, more than 20 seconds, or an error: the same card as before, with the reason on it.
   - **Never.** Pushes, pull requests, messages, installs, schedules, Jorah's rules files, payments, `personal_instructions`, more than 3 Claude Code jobs an hour, careful mode, a freeze, voice, drive mode, the "+" HUD chats, other senders, heartbeat and cron runs.
   - **What OpenClaw must allow.** The model call needs `plugins.entries.jorah-guard.llm` in the live config: `allowModelOverride: true` and `allowedModels: ["anthropic/claude-sonnet-5-5"]` (`config/pc/second-check-llm.patch.json5`). Without it every check fails closed with `LLM_COMPLETION_NOT_AUTHORIZED` and the card shows as before. The call names no agent: OpenClaw refuses that too. Measured on jorah-dev, 2026-11-27: a matching brief passed in 2 to 5 seconds, a brief for other work failed with the right reason, and the call ran on the `claude-cli` runtime (Max plan).
   - **Turning it off.** `secondCheck.enabled: false` in the matrix (a root-owned file) brings back the plain cards. `/jorah-careful` turns it off for its 24 hours, because careful mode strips the check.
4. **Memory never grants permission.** A standing grant comes only from Adam in chat. It is recorded in this repo, as a program or a project level, never in memory.
5. **Ledger.** The guard's hash-chained decision log (`decisions.jsonl`) already records every verdict, allows included, with no argument values. New: `/jorah-today`, a guard command only Adam can run (on Telegram, or typed in the paired Mac HUD since 2026-11-26; never by voice), counts today's allowed writes by class and tool, and today's cards and blocks. It is the guard's count, not Jorah's word. A command needs no new tool on the allowlist; a version the wrap can read is a later change.
6. **Pause.** `/jorah-freeze` already exists as the hard stop: it blocks everything except reading, and only a terminal can clear it. New: `/jorah-careful`, a softer step that the guard handles itself, not the model. It turns every write the guard would allow (files, memory, skills, schedules, local records, Claude Code and background jobs) into a card, for 24 hours or until `/jorah-careful off`. Reading and asking `deep` stay free. Only Adam can set or lift it. Since 2026-11-26 Adam's paired Mac HUD can also turn it on, which only tightens; lifting it stays on Telegram, and so does `/jorah-freeze` (ADR 0012). Known gap: scheduled project runs (`jorah-projects`) check only `/jorah-freeze`, so careful mode does not pause them; use `/jorah-freeze` for that until the runner also reads the careful file. Both are separate from the HUD's kill switch (ADR 0006), which stops WSL.
7. **Metrics are measured, not self-reported.** Today the guard ledger counts what Jorah did alone. Once `jorah-proactive` is installed it also counts:
   - B actions undone;
   - C asks accepted;
   - P2 alerts acted on.

   Until then the ladder's undo rate is **unknown**, and a widening rests on the ledger and Adam's review.

## 7. Trust ladder

- **Start:** the tiers in §3 and §4.
- **Widen** one named action by one step (C to B, or B to A) when all of these hold:
  - two weeks have passed;
  - it ran at least 10 times;
  - no undo was for harm;
  - under 10% were undone;
  - Adam gives a written yes in the wrap.

  Each widening is recorded in this file.
- **Narrow at once:** one harmful action (data leaked, wrong recipient, data lost) puts that area back to C until Adam reviews it.
- **First candidates after two weeks:**
  - project level 1 to 2 (`11` §6);
  - pruning merged `jorah/*` branches on GitHub;
  - more P2 types.
- **Never on the ladder:** anything in D.

## 8. Build order and Adam's yeses

| # | Step | Where | Adam's yes |
|---|---|---|---|
| 1 | This file, committed and pushed to `main` | Repo | Done 2026-11-25 (build session rule) |
| 2 | Rules text: the tiers (§3, §4) in `SOUL.md`, because `AGENTS.md` is at its size budget; in `AGENTS.md` the programs (§5), Execute/Verify/Report, one question up front, declined proposals remembered, dated promises as reminders, the schedule red line reworded for one-off reminders, "Local notes" moved to `TOOLS.md`. Diff the live copy first, then deploy with `deploy_reviewed.py` and `record-live` | Live 2026-11-25 21:18 | Given 2026-11-25 (`docs/evidence/autonomy-2026-11-25/deploy.md`) |
| 3 | Guard: (1) `selfFiles` always get a card, `DEEP.md` included, (2) an open loop from Adam's own words gets no card, (3) `/jorah-careful`, (4) `/jorah-today`. Source and unit tests | Live 2026-11-25 21:18 | Given 2026-11-25 (same evidence) |
| 4 | The §5 spike | `jorah-dev`; ran 2026-11-30, answers under §5: sandboxed cron can't run on `claude-cli` | None (scratch profile); the way forward (API provider override or sandbox policy change) is Adam's |
| 5 | The weekly upkeep automation | Live | The schedule and its time |
| 6 | Brief and wrap, with the proactive install after Adam's Telegram pass | Live | Per `docs/runbooks/proactive.md` |
| 7 | Project autopilot: one project at level 1 | Live | Which project |
| 8 | One test pass at the end, with exact steps for Adam | Live | Adam's acceptance |

Steps 5 to 7 come after the deploys in steps 2 and 3.

## 9. Research round 2 (2026-11-30)

Two research runs on 2026-11-30: one on autonomy (live evidence, OpenClaw features, outside research, red team) and one on memory (live memory state, OpenClaw memory docs, the memory landscape, red team). PC numbers were read read-only; nothing was changed there. Unknowns stay unknown.

### 9.1 Findings

| # | Finding | Source |
|---|---|---|
| 1 | Card outcomes (approved, denied, expired) are not logged, and 18 of 67 cards in 14 days have no known requester. No widening can be justified from data yet. | PC guard log; `plugins/jorah-guard/index.js` |
| 2 | The second check ran 8 times against 67 cards; its eligibility rules exclude most real cards. | guard log; `lib/second.js` |
| 3 | Installs, memory saves and job spawns are 66% of cards. Two are bugs: a reminder after any web read becomes a critical card, and the fetch regex matches the word "search" in a reminder. | guard log; `lib/policy.js` (fetch regex) |
| 4 | Jorah can rewrite his red lines after one tap: the guard rates those edits C, this charter D (§4.6). Self-evolving agents weaken their own checks. | `policy.js`; huggingface.co/papers/2509.26354 |
| 5 | The proactive layer does nothing: 168 heartbeats in 7 days delivered nothing, jorah-proactive isn't installed, no brief, wrap or upkeep job exists. | `cron list`, `cron runs` |
| 6 | The Gateway started 43 times in 7 days (7 expected); the journal shows an EventEmitter leak and 26 claude-cli lane failures. | `journalctl` |
| 7 | Memory is barely used: 2 daily notes in November, no `MEMORY.md`, 0 logged memory writes since 11-16. Dreaming staged 311 candidates, all `recalls: 0`, and promoted none. Search is keyword-only (`provider: none`). | live workspace; `DREAMS.md`; memory index (read-only) |
| 8 | agentmemory held 2 memories, last saved 11-25, and found 0 of 8 test facts; 10 saves got a `confirm` verdict with unknown outcomes. | agentmemory store; guard log; `research/agentmemory.md` addendum |
| 9 | Dreaming's admission keys (`memoryPolicy.excludeSessions`) match whole sessions by hook source, channel or chat type. Spoken turns share `agent:main:main` with typed ones, no key excludes outside-text sessions, and phases have no switch. | PC docs `reference/memory-config.md` (11.6) |
| 10 | Poisoning through ordinary queries succeeds about 98% of the time; a web page can poison a stored summary; vendors keep explicit and inferred memory apart and make it user-visible. Explicit memory systems show no consistent edge over good retrieval. | arxiv.org/abs/2503.03704; unit42.paloaltonetworks.com (memory poisoning); help.openai.com memory FAQ; arxiv.org/abs/2610.24671 |
| 11 | Suggestions at natural boundaries get 52% engagement against 31% mid-task; questions after the first ~10% of a task are worth less than none. Deliver proactive items in the brief and wrap; ask project questions at the start. | arxiv.org/abs/2601.10253; arxiv.org/abs/2605.07937 |
| 12 | Local embeddings are out of reach: the managed llama.cpp server takes a random port the firewall refuses. | `docs/runbooks/jorah-on-pc.md` ("What the sandbox blocks") |

### 9.2 Memory decision

Keep memory-core, memory-wiki and Dreaming. Drop agentmemory (P5b.5 is Adam's). No new daemon, no local embeddings. Jorah saves directly and proactively, and the guard checks each added line:

- `MEMORY.md`, `USER.md` and the daily notes load at start, so they take only `adam-said` lines, checked against Adam's typed words (then the second check in a clean session). What Jorah read or concluded goes to `memory/inbox/<date>.md`, tagged `observed` or `inferred`.
- Tags are plain text at line end (`[src: adam-said · date]`), because 11.6 compaction strips HTML comments. Old untagged lines are grandfathered.
- After outside text, a write is a card or, for an untagged or non-`adam-said` line to `MEMORY.md`, `USER.md` or a daily note, blocked; `USER.md` then never passes a second check. A flush after outside text goes to the inbox. Size caps: `MEMORY.md` 6,000 chars, a daily note 2,000.
- A write log keeps hashes, never text. `/jorah-memory` lists the week's saves for Adam; its reply doesn't reach the model, so before "forget N", "fix N" or "undo N" Jorah calls the read-only `jorah_recent` for the same numbered list, and asks Adam to quote the line when N is ambiguous or the tool fails.
- **Proposal, Adam's decision (not decided):** pause Dreaming (`config/pc/dreaming-safe.patch.json5`) until spoken and outside-text turns can be kept out of promotion. This departs from "keep Dreaming" above, so until Adam says yes Dreaming stays on as it runs today. **While Dreaming's deep phase runs, "only Adam's words load at start" holds for Jorah's own writes only:** the guard doesn't see Dreaming, which can promote inbox `observed`/`inferred` lines, spoken turns and untagged transcript snippets into `MEMORY.md` (and push it past 6,000 chars, so Jorah's saves block until a tidy). `dreaming-safe` is the precondition for the full rule; taking it is still Adam's decision. MEM-4 (`memory-policy.patch.json5`) is ready for mail either way.
- `forget` removes the line from the memory file only. Transcripts, the wiki vault, Dreaming's staging, rewrite pre-images and backups keep their copies (runbook, "Memory").

### 9.3 Updated build items

1. **Guard release** (one install): card outcomes and requester attribution; memory write rules and log; `/jorah-memory`; red-line edits to `SOUL.md`, `AGENTS.md`, `DEEP.md` blocked (D); the second check in shadow mode on `project_note`, loop kinds, narrowing `project_set_limits` and tainted memory writes, with a per-kind flag to enforce later; the reminder and fetch-regex fixes; agentmemory tools out of the matrix; the `/jorah-today` "done without asking" ledger.
2. **Rules and config** (this round): `AGENTS.md` memory rules, the `MEMORY.md` template, the `memory-tidy` skill (on request only), `agentmemory-off`, `dreaming-safe` (proposal) and `memory-policy` patches, `scripts/pc/agentmemory-retire.sh`.
3. **§8 step 4 spike** on jorah-dev: done 2026-11-30 (§5). Sandboxed isolated cron can't run on `claude-cli`; the programs need an API-backed provider override or a sandbox policy change (Adam's decision). Delivery while `message` is blocked is still unknown.
4. **Then** steps 5 to 7 of §8 (upkeep, brief and wrap, project autopilot), and the Gateway stability work before any unattended run.

Each live step waits for Adam's yes: the guard install, the rules deploy, each patch, the retire script, creating `MEMORY.md` and which seed facts to keep. The new `AGENTS.md` goes live before or with `agentmemory-off`, never after it, so the live rules never point at removed tools; the order is in the runbook, "Memory".

**Learning items, status 2026-12-05 (source + unit tests, nothing installed).** Plan 15 built these on
`main`: card outcomes (approved, denied, expired) logged as learning signals (finding 1, item 1;
L1 `106a3c8`), and the cause of Dreaming's 0 promotions written down with fix patches ready (finding
7; L4 `98eba03`): candidates never collect recalls, because Jorah rarely calls `memory_search` and
keyword search rarely hits. `dreaming-safe` is still Adam's decision. Status and Adam's steps:
`15-self-learning.md` §6 and §7, `docs/runbooks/self-learning.md`.

## 10. Free inside, gates at the edge (2026-12-02)

**Status (2026-12-02, evening): R1 to R7 are built at source with unit tests (§10.3). The guard, `jorah-github` and `jorah-errands` releases are installed and loaded on the PC and the HUD build is installed on the Mac; `lanesFile`, `cardlessPushLog` and `trashDays: 30` are set. `privatePush` is off, there is no owner key (R1 does nothing yet), lanes stay in shadow, and nothing has Adam's acceptance yet.** Adam approved the write-up and the source build on 2026-12-02 ("yes write it up", "build all things in parallel subsessions using opus 5.5 high"). On the same evening Adam approved the installs ("yes can you do as much as you can from my steps", then "Yes, deploy both" and "Yes, install"). §10.6 says where each step stands; the measured record is in `docs/runbooks/jorah-on-pc.md` ("Autonomy §10 installed, 2026-12-02").

### 10.1 What Adam proposed, and what holds

Adam, 2026-12-02: let everything into Jorah and let Jorah decide alone inside, "but build a door with a bodyguard": a secret hash around Adam's own text so Jorah knows what is Adam's, filters on what comes in, and a gate on what leaves, where only deletes and irreversible changes need a card. A pull request is not an output; a merge to `main` or an uploaded video is.

| Part | Verdict | Why |
|---|---|---|
| Free inside, cards only at the edge | Kept | It is the shape §1 already points to, and Adam taps cards without reading them (Adam, 2026-12-02), so a card protects only where it is rare. People accept 93% of permission prompts ([Anthropic](https://www.anthropic.com/engineering/claude-code-auto-mode)). |
| A hash around Adam's text, shown to the model | Moved | Jorah already knows which text is Adam's. An injection doesn't pretend to be Adam: it persuades. Marker defenses fell from about 1% to over 95% attack success against attackers who adapt ([Nasr, Carlini et al. 2025](https://arxiv.org/html/2510.09023v1)), and a marker in the transcript can be echoed. The signature goes to the guard instead (§10.2 R1). |
| An input filter as the wall | Dropped as a wall | The same paper bypassed the detectors it tested 71% to over 90% of the time. Shaped reads (§6.3) stay the input control; a filter may be one more layer. |
| A pull request is not an output | Kept for Adam's private repos, with two checks | In the GitHub MCP attack an injected agent leaked private data through a pull request on a public repo ([Invariant Labs 2025](https://invariantlabs.ai/blog/mcp-github-vulnerability)). On a private repo only Adam reads it, so no card (R3). |
| Everything inside is left to Jorah's judgement | Kept, per lane | An agent holding outside text, private data and a way out at once should not act alone ([Meta, Rule of Two](https://ai.meta.com/blog/practical-ai-agent-security/); [Beurer-Kellner et al. 2025](https://arxiv.org/html/2506.08837)). Each lane holds at most two (R5). |
| A reviewer in place of Adam's card | Kept, not for everything | A reviewer that sees only Adam's words and the action is vendor practice ([Google](https://blog.google/security/architecting-security-for-agentic/), Anthropic above), but Anthropic's own missed 17% of risky actions. Irreversible public actions keep a card (R8). |

### 10.2 The rules

**R1. Adam's line is signed for the guard, never for the model.** The Mac HUD signs each typed line with a key that only the HUD and the guard hold. The guard verifies it and treats only a verified line as Adam's typed words, for the clean-chat rule and for the second check's quotes. The model never sees the signature or the key. This replaces the waived device-id anchor of ADR 0011. The signature travels on a side channel (ADR 0015): before `chat.send`, the HUD calls a guard method with the signature over the line's digest, a counter and a time, so it never enters the message, the transcript or the log. Four points are **unproven** on the PC's OpenClaw 2026.11.6 (ADR 0015; the spike read the Mac's 2026.10.9 docs): the hooks' run id equals the message's idempotency key; the HUD's paired device may call a plugin method; the guard sees the line character for character as the HUD signed it; the side-channel call always arrives first. Until they are proven the verifier runs in shadow and ADR 0011 keeps deciding. Telegram keeps its sender id.

As wired (2026-12-02, `plugins/jorah-guard/lib/owner-book.js`, source and unit tests):

- Off without the guard setting `ownerLineKey` (the HUD's public key): no Gateway method, no check, nothing logged. A key that doesn't parse logs one warning, stays off, and `/jorah-today` says so.
- With a key, the guard registers `jorah-guard.owner.line` (scope `operator.write`). It keeps each signed entry in a bounded map, first entry wins, and checks it in `before_agent_run` for a webchat run against the line `before_prompt_build` saw. The last good counter is kept in the guard's state file, so a replayed line fails after a restart too.
- `ownerLineMode` is shadow unless it is exactly `enforce`. Shadow logs the result (ok, replayed, no signature, and the rest) and ADR 0011 decides. Enforce counts a typed line that fails as outside text, so its actions get cards.
- The log row holds the mode, the HUD id and the reason. It never holds the signature, the key or the digest. `/jorah-today` adds one line: how many HUD lines verified, by reason.
- The handler's shape on 2026.11.6 is unproven: it answers through `respond()` when the Gateway passes one and returns the answer as well. OpenClaw isn't on the Mac, so only the install test shows which.

**R2. An output is anything that someone else can read, or that Jorah can't undo.** Two questions, answered in code:

| | Only Jorah or Adam can read it | Others can read it |
|---|---|---|
| **Jorah can undo it** | Free | Second check, then free or a card |
| **Jorah can't undo it** | Made undoable first (R7), else a card | Card |

- "Others can read it" covers a public repo (branch, pull request, comment), a message, a web form, an upload, and the address and query of a web request made after outside text (already limited by the URL rule and `searchQueryMaxChars`).
- Memory, skills, schedules and rules files are outputs to Jorah's own future chats. They keep §9.2 and §6.2.

**R3. Pushes and draft pull requests on Adam's private repos need no card.** This widens level 2 of `11` §6 (a standing grant for `jorah/line` on one project repo) to every `jorah/<task>` branch on every private repo of Adam's, and keeps level 2's checks: rulesets live, gitleaks clean, no file over 5 MB, not frozen. All of these must hold, each checked by `jorah-github` against GitHub at push time, not taken from Jorah's words:

1. GitHub says the repo is private.
2. It has no collaborator other than Adam and Jorah's own app. If the collaborator list can't be read, the answer is unknown and the card stays.
3. The branch is `jorah/<task>` and the push is a fast-forward (as today).
4. No changed path runs code on GitHub or on a checkout: `.github/` (workflows, actions), other CI files, git hooks, and the sandbox placeholder list (`PLACEHOLDERS`). GitHub is expected to refuse workflow changes anyway, because Jorah's app has no `workflows` permission (`11` §6: an inference, not yet tested); this check doesn't rely on that.
5. Jorah's own repos (`selfRepos`) and a chat that read another repo keep today's blocks. The guard enforces these, not `jorah-github`.
6. The guard proves the run is one of R3's sources (2026-12-03, fail-closed since the evening's fix). A drive-mode line can make Jorah ask but never act on a guarded step alone (ADR 0012). `jorah-github` asks the guard's turn table (`plugins/jorah-guard/lib/turns.js`, v2: one table per Gateway process, keyed by run id, the same maps the guard's logged `from` comes from) and skips the card only when the run is known and is Adam's typed or spoken HUD turn, a background or http webchat run, a non-`user` trigger, voice, Telegram from the owner, or the owner's CLI. Everything else keeps the card with the reason on it, and no standing grant applies to it: a drive turn (drive line), an unsorted HUD turn, a missing or older table, no run id, a run the guard never saw ("The guard can't tell where this turn came from"), any other channel. The tool call's `requester` is not needed. Some legitimate sources now get a card where they did not before: requester-less CLI runs, runs the guard didn't see, Telegram without an owner sender. One short `push decision` log line per push says which way it went (`private-push.js` `turnSort`).

A failed check, or a failed or missing lookup, shows today's card with the reason on it. Every cardless push is logged (`cardless.jsonl`, one line per push or pull request) and counted in `/jorah-today`. Merging stays Adam's.

As built (`plugins/jorah-github/private-push.js`), behind the `privatePush` setting, which is off by default:

- A repo with any file under `.github/workflows` keeps the card, because the app can't see whether the repo has Actions secrets.
- "Gitleaks clean" has a scan to rely on only in project mode, so a repo outside project mode keeps the card.
- The secret scan follows each commit's first parent, so a branch with a merge commit keeps the card.
- A cardless pull request is refused if GitHub's branch head isn't the commit that was checked, and its body never says "approved by Adam".

**R4. The pull request carries its own check, because Adam won't read the diff.** `jorah-github` puts fixed-shape facts at the top of the pull request body, computed in its mirror with no code run and no model: manifests and lockfiles changed, dependencies added (names and versions), scripts that run on install, build or test that were added or changed, new hosts in added lines, binary files added, and paths from R3.4. All "none" means Adam pulls and runs as usual. Anything else is the line worth reading. A model that reads the diff is reading outside text, so a model summary is a later step with a fixed-shape answer, never free text.

**R5. Lanes: each job holds at most two of outside text, private data and a way out.** "Lane" is the word here, because "room" already means a project room (`lib/rooms.js`).

| Lane | Outside text | Private data or secrets | Way out |
|---|---|---|---|
| Research (web, repos Jorah doesn't own) | Yes | No | Any address the guard's URL rule allows, read only |
| Build (a coding job in one repo) | Yes (code, docs, research notes) | No | Its own repo's `jorah/<task>` branches, package registries |
| Private (mail, calendar, health, signed-in sites; `reader-site` is in use) | Yes: mail and signed-in pages are other people's text | Yes | None; shows Adam |
| Publish (push, upload, message) | No: takes a branch or file and fixed fields | Holds the token | Yes, through R2 |
| Orchestrator (main, a project room, the project runner) | No: sees shaped results only | Adam's words and the plan | Starts jobs; no network of its own |

- **Working together on a project.** The orchestrator splits the work and starts jobs. A research job writes its findings to a file in the project; the build job reads that file, so the build lane counts as having read outside text, which is allowed because it holds no secrets and reaches only its own branch. What comes back to the orchestrator is a shaped result: done or failed, counts, a branch name, ids. Free text from a lane goes to Adam's eyes or to a file marked `observed`, never into a tool argument of a lane that holds secrets.
- The orchestrator briefs a research or build job by backlog task id, not in prose, so Adam's private words don't travel into a lane that declares no private data.
- The registry is checked in code: a lane that would hold all three is refused at load.
- As built: `config/lanes.json`, `plugins/jorah-guard/lib/lanes.js`, the hand-off contract in `packages/contracts/lanes/`, and the inventory in `14-lanes.md`. Today `main`, `deep`, `background` and the `arm` room each hold all three; `14-lanes.md` lists what has to change for each.
- "Lane" in the `max-lane` and `api-lane` patches means the billing route, not this rule.

**R6. The second check runs before a card, not only for four kinds.** It ran 8 times against 67 cards (§9.1). It should cover every card whose action Adam can have asked for in words, in shadow first and enforced per kind, with the never-list of §6.3a unchanged except where R3 removes the card altogether. As built, four more kinds are covered, all in shadow: a job for an agent other than `deep` or `background` after outside text, `project_start` and `youtube_pack` after outside text, and `supply_forget`. Only the job kind can be set to enforced; the other three can't be undone as far as is known, so they keep a card until R7 makes them undoable. The loader refuses a config that enforces anything else. Since R7, `supply_forget` may be enforced too, but only once the matrix lists it as undoable (R7 below).

**R7. Deletes become undoable, so they stop needing a card.** Files go to a trash folder with a retention time, never `rm`. A remote branch is deleted only after its commit is kept under a local ref. Anything with no undo (a GitHub repo, a published video, a sent message) keeps its card.

As built (2026-12-02, source and unit tests). A survey of every delete Jorah's own tools can make found one that is Adam's data and can be made undoable:

- **`supply_forget` gets a trash.** With jorah-errands' `trashDays` set (1 to 90, unset by default), the record is copied to `trash.json` (mode 600) first and deleted only after that write succeeds. The new `supply_restore` brings the newest copy back; with no id it lists the trash. The guard treats it like `supply_save`. Runbook: `docs/runbooks/errands.md`, "The trash".
- **Purging is a function only.** `purgeTrash()` has no timer, schedule or hook (a schedule is R8). Until Adam approves one, a trashed record stays until it is restored. A supply can hold a prescription, so in the trash it is kept, not gone.
- **The card stays until Adam moves it.** The guard can't see `trashDays`, so R2 counts the delete as undoable only when the permission matrix's `undoable` list names `supply_forget` (empty by default). The loader refuses a name there with no undo behind it. Listed, `secondCheck.modes.supply_forget` may be set to `"enforced"`; listed but left in shadow, it is still a shadow card.

What keeps its card, and why:

| Delete | Why it keeps the card |
|---|---|
| Memory removals | §9.2 decides memory, not R7 |
| `toolbox_remove` | Undoing it is an install, which is R8 |
| Removing a schedule (`cron remove`) | Schedules are R8 |
| `project_start` (no tool removes a project) and `youtube_pack` (no tool removes a pack) | Undo is unknown, so a card (R2) |
| A GitHub repo, a published video, a sent message | No undo exists |
| Toolbox housekeeping when an install supersedes a tool | Part of the install, which has its own card |

- No tool of Jorah's deletes a remote branch today, so the local-ref rule waits for one and nothing was built for it.
- Not counted as deletes of Adam's data: temporary and partial files a plugin removes after itself, a clone's cleanup, and `loop_drop`, which only closes a loop that `loop_propose` can open again.
- A shell `rm` inside the sandbox isn't covered: the guard can't route a shell command through a trash.

**R8. What keeps a card.** Anything public that can't be undone; a merge to a default branch; a message to a person; money; installs that download and run code; Jorah's own rules files; schedules; anything in R3 that failed a check.

### 10.3 Build: four sessions in parallel, source and unit tests only

Each session works in its own worktree and owns its files. None touches the PC, the live Gateway, `jorah-dev` or the live workspace. Each ends at the source tier with unit tests; installs and live tests are §10.6.

| WS | Builds | Owns | Must not touch |
|---|---|---|---|
| WS1 `private-push` | R3 and R4 | `plugins/jorah-github/` | `plugins/jorah-guard/` |
| WS2 `second-check-wide` | R2 as a pure function and R6 | `plugins/jorah-guard/lib/policy.js`, `second.js`, `cards.js`, `today.js`, `index.js`, `config/permission-matrix.json` | `plugins/jorah-github/`, `lib/owner.js`, `lib/lanes.js` |
| WS3 `signed-line` | R1: spike, ADR 0015, HUD signing, guard verifier as a pure module | `clients/mac-hud/`, new `plugins/jorah-guard/lib/owner.js` and its test, `docs/adr/0015-*.md` | `policy.js`, `index.js`, `second.js` |
| WS4 `lanes` | R5: registry, checker, hand-off contract, an inventory of today's agents against the lane table | new `config/lanes.json`, new `plugins/jorah-guard/lib/lanes.js` and its test, `packages/contracts/`, new `docs/plan/14-lanes.md` | `policy.js`, `index.js`, `rooms.js` |

All four landed on `main` on 2026-12-02, each at the source tier with unit tests (`just check` exit 0 on the combined tree, `ff3b9c9`): WS2 `b703cdf`, WS4 `46028dc`, WS3 `edfd4b7`, WS1 `ff3b9c9`. The HUD's Swift was parse-checked only by WS3.

WS5 (the wiring session, same day, source and unit tests): the owner line and the lanes wired into the guard, off or in shadow (R1, R5 above); `cardlessPushLog` in the guard's manifest, and `/jorah-today` reading jorah-github's real `cardless.jsonl` rows (a line it can't read is counted as unreadable, never as 0); R7 above; the project schema's `branch` pattern matching what jorah-github pushes, with a test. The HUD's Swift tests were compiled and run on the Mac (`swift test`, exit 0, `OwnerLineTests` passed): that is the unit tier, not a HUD install. A draft of the config changes is in `config/pc/autonomy-wire.patch.json5`, not applied.

### 10.4 Unknowns

- R1's transport is chosen (ADR 0015) but its four points are unproven on OpenClaw 2026.11.6 (R1 above). If one fails, R1 waits and ADR 0011's waived gate stands.
- Whether Jorah's GitHub App can list collaborators with its present permissions. GitHub's docs disagree with themselves (`docs/evidence/exit-gate/private-push.md`); the install test answers it. Until then R3.2 is unknown and the card stays.
- Whether a workflow on `push` or `pull_request` gets the repo's secrets for a branch in the same repo: unknown from the docs read. The app can't list Actions secrets, so R3 treats any repo with a workflow file as failing.
- CI wired up outside the repo's files (another GitHub App such as Vercel or Netlify, a webhook, a deploy key) can build a pushed branch with its own secrets, and Jorah's app can't see any of it. R3 doesn't cover this: before `privatePush` goes on, Adam says which private repos have such a connection.
- How many cards R3 and R6 remove. Card outcomes are logged in source now (`showCard`), but a baseline needs days of live data.
- What the lane checks would refuse on live traffic: unknown until `lanesFile` is set and shadow rows accumulate. Two checks aren't in shadow at all: the taint on an observed read and publish inputs (`14-lanes.md` §7).
- Whether a pack `youtube_pack` saves over an earlier one can be got back: unknown, so it keeps its card.
- Whether OpenClaw's sandbox can give each lane its own network reach: the shell's network yes, per agent (`sandbox.docker.network`); web and plugin tools run inside the Gateway, and a per-agent host allowlist isn't documented (2026.10.9 docs; 2026.11.6 not read).

### 10.5 What this does not do

- It does not make an injection impossible. It limits what an injected job can reach and what can leave.
- The R4 facts find what is declared (a new dependency, a new script, a new host). They do not find a quiet change in logic. A repo that ships to other people keeps Adam's review before a release.

### 10.6 Adam's yeses and the end test list

Every new setting is off or in shadow by default. `config/pc/autonomy-wire.patch.json5` holds the config parts of steps 2 and 5; it was applied on 2026-12-02 (its header still says draft). Renumbered 2026-12-02: R7 is step 5, the test pass step 6.

| # | Step | Adam's yes |
|---|---|---|
| 1 | Install the new `jorah-github` on the PC (R3, R4) with `privatePush` off; test a push on a private repo with no workflows; then turn `privatePush` on | The install; the `privatePush` config change, in writing; and R3.2's app permission if it is needed |
| 2 | Install the guard release (R6, and R1 and R5 code that stays off), copy this commit's `config/` to `/opt/jorah`, and set `cardlessPushLog` and `lanesFile` | The install; each config change; later, the job kind's switch from shadow to enforced |
| 3 | R1: create the key (Adam, in a Terminal attached to no agent, with `clients/mac-hud/scripts/make-owner-key.swift`), install the HUD build, put the public key in the guard's `ownerLineKey` | Each of the three; `ownerLineMode: "enforce"` later, as its own yes, once ADR 0015's four points are proven |
| 4 | Lanes: any change to OpenClaw agent or sandbox config | Each patch |
| 5 | R7: re-run `scripts/pc/install-errands.sh` (it adds `supply_restore` to main's tools), then set `trashDays`. Later, list `supply_forget` in the matrix's `undoable` and set its mode to `"enforced"` | The install; `trashDays`; the matrix change; any purge timer |
| 6 | One test pass at the end, with the steps below | Adam's acceptance |

**Where each step stands (2026-12-02, after the installs).**

- Step 1: the new `jorah-github` is installed and loaded, `privatePush` was `false` (on 2026-12-03 16:42–16:57, off again after the failed drive check, below). The private repos survey for §10.4 ran on 2026-12-02 (`docs/evidence/exit-gate/private-repos-outside-builds.md`): 38 private repos, no webhooks or deploy keys; `cognio`'s "Foundation checks" status is posted by its own `scripts/foundation-checks.sh` under Adam's sign-in, not by an app. Adam named `cognio` as the only relevant private repo for now. Open: Adam's test push with today's card, his list of installed GitHub Apps (the survey got a 403 for it), a `jorah/**` ruleset for `cognio` (it has none) on its own yes. The `privatePush` yes came on 2026-12-03.
- Step 2: done. The guard release is loaded, `/opt/jorah/config` holds `lanes.json` and the matrix, `lanesFile` and `cardlessPushLog` are set. Open: the job kind's switch from shadow to enforced.
- Step 3: the HUD build is installed (it signs nothing until a key exists). Open: Adam creates the key, reopens the HUD, and the public key goes into `ownerLineKey`.
- Step 4: nothing applied.
- Step 5: `install-errands.sh` re-run (`supply_restore` is in main's tools), `trashDays` is 30. Open: the matrix's `undoable` entry and `supply_forget` enforced; a purge timer.
- Step 6: partly done. Run through HUD drive mode on 2026-12-02 with Adam allowing the cards: tests 1 (first part) and 2 pass, and test 4's trash, restore and deny work (runbook). In Adam's own typed chat the same evening, save and restore went through without a card and forget showed its card (guard log, `from: hud-typed`), so test 4 passes. Open, in Adam's own typed chat: test 5, the push tests, and test 3 once step 3's key exists.
- Capability consent for `jorah-guard` and `jorah-github` (asked again because their manifests gained settings): accepted 2026-12-02 on Adam's yes (runbook).
- Step 1, 2026-12-03, source only: R3.6 above. Before the fix, a HUD drive-mode push or pull request with every check passing would have gone without a card once `privatePush` was on. Fixed in `jorah-guard` and `jorah-github` with unit tests; not deployed. `privatePush` stays off until the fix is on the PC (deploy of both plugins and one Gateway restart, on Adam's yes).
- Step 1, 2026-12-03 16:39–16:43, on Adam's yes ("Yes, the whole batch"): the fix is deployed and loaded (Gateway restarted 16:39:54), and `privatePush` is `true` (16:42:55, hot reload, no second restart). Tier: installed and loaded, not accepted. Open: a live drive-mode check that a drive-mode push keeps its card, and the push test on the next real push to a private repo (then `/jorah-today` should say `Pushes without a card: 1 (1 push).`). Undo: `config set plugins.entries.jorah-github.config.privatePush false`. The same batch put `coding_job_start` and `coding_job_status` in main's tools. Record: runbook, "Coding jobs and `privatePush` live, 2026-12-03".
- Step 1, 2026-12-03 16:56, live drive-mode check: **FAIL**. A drive-typed push of jorah-arm's `jorah/line` went to GitHub with no card under R3 (`cardless.jsonl` line, branch now on GitHub at `0f1d03a`), although the guard logged the turn as `from: drive`. `privatePush` set back to `false` at 16:57 (hot reload, no restart). Tier: installed and loaded, failed live acceptance; R3.6 is not met live. Open: the cause in `turnCard` (no line for a drive turn the guard sorted; it fails open without `ctx.requester`), a fix with a test, deploy, a new live drive check, then `privatePush` on again on Adam's yes. At 17:06, with `privatePush` off: a drive-typed `/jorah-today` reported `Pushes without a card: 1 (1 push; 0 pull requests).` and its line was flagged `viaDrive: true` (Adam's typed half still open); test 5's drive line `read example.org` was blocked without a card, so test 5 is not run yet (cause corrected below: the drive turn itself, not the push result). Record: runbook, "Live drive-mode push check, 2026-12-03".
- Step 1, 2026-12-03 evening, source and tests: the fail-closed fix for the 16:56 FAIL (R3.6 above). Cause, proven at source: `turnCard` returned no line when the tool call's ctx lacked `requester.channel === "webchat"`, which live contexts mostly lack. Likely also, not proven: the guard's `register()` ran twice at startup (journal 16:40:05 and 16:40:18), so the v1 registry jorah-github read could belong to a registration whose hooks never saw a call. v2 is one table per process on `globalThis`, written by every registration, answering by run id. Tests: `jorah-github` and `jorah-guard` suites pass, including a cross-plugin test with the guard registered twice. Deployed (`2abf1c5`, 17:30) and loaded after one Gateway restart at 17:31:00 (health ok, guard loaded twice as before, audit unchanged). Tier: installed and loaded, not accepted live. `privatePush` stays `false`. Record: runbook, "Fail-closed push card, 2026-12-03 evening". Open: a new live drive-mode check (with `privatePush` off: the card must show the drive line), then `privatePush` on again on Adam's yes.
- Step 1, 2026-12-03 18:50–18:51, live drive check of the fail-closed card, `privatePush` off, fresh chat after Adam's `/new`: **PASS**. One card, first line the drive line; denied; journal `push decision: registry yes, run known yes, sort drive, card: drive line`; `cardless.jsonl` still 1 line, GitHub `jorah/line` unchanged. Tier: installed, loaded and accepted live for a drive-typed push with `privatePush` off; the cardless path with `privatePush` on is not accepted (`privatePush` stays `false` until Adam's yes). Also proven from code: a drive turn counts as tainted for its own calls and its URLs never count as typed, so the 17:06 `read example.org` block came from the drive turn, not the push result; and Adam's 18:46 `restore the test coffee supply` passed without a card by design (`supply_restore` is `localWrite`, allowed in an untainted chat). Test 5 is still not run under its precondition: Adam types the page read himself in a fresh chat, then the restore line (expected: a card). The test coffee supply record is restored again. Record: runbook, "Live drive check of the fail-closed card, 2026-12-03".

**The end test list (step 6).** All in the Mac HUD's main chat (agent `main`, the conversation Adam always uses), typed, with no web page or file read in that chat first, unless a step says otherwise. Each step needs the step above that installs it.

1. **Cardless push count (steps 1 and 2).** Type `/jorah-today`.
   - Expected, before any cardless push: `Pushes without a card: unknown (no push log yet).`
   - Then ask Jorah to push a small change to a `jorah/` branch of a private repo with no workflows, and type `/jorah-today` again. Expected: no card for the push, and `Pushes without a card: 1 (1 push).`
   - Never `0` when the log is missing: if it says `0` with no push made, that is a failure.
2. **Lanes in shadow (step 2).** Type `/jorah-today`.
   - Expected: a `Lanes (shadow): …` line, either "nothing today the lane rule would have refused" or a count by rule ending in "nothing was blocked".
   - Expected: no new cards or blocks compared with the day before. If it says the lanes file was refused, stop: `/opt/jorah/config/lanes.json` is missing or doesn't match the matrix.
3. **Signed owner line (step 3).** Type any short line, for example `what time is it`, then type `/jorah-today`.
   - Expected: `Signed owner line (shadow): N of N HUD lines verified (ok N); ADR 0011 still decided.`, with both numbers the same (N counts today's HUD lines).
   - Any other reason (`no-signature`, `edited`, `bad-signature`, `stale`, `replayed`) means one of ADR 0015's four points failed: R1 stays in shadow and ADR 0011's waived gate stands. Send the line to the build session.
   - If the line says the key doesn't parse, the public key was pasted wrong; the owner line is off and nothing else changed.
4. **Trash and restore (step 5).**
   - Type `save a supply: test coffee, 250 g bag, I use one bag a week`. Expected: saved, no card (Jorah may first ask for a missing detail).
   - Type `forget the test coffee supply`. Expected: a card "Jorah wants to delete a supplies record". Press Allow once. Expected: Jorah says it is deleted and kept in the trash until a date `trashDays` days from now.
   - Type `restore the test coffee supply`. Expected: no card; Jorah says it is restored, and `list my supplies` shows test coffee again.
   - Type `forget the test coffee supply` again and Allow once, to clean up. The copy stays in the trash, since nothing purges it.
5. **After outside text.** Ask Jorah to read a web page (for example `read example.org`), then type `restore the test coffee supply`. Expected: a card "Jorah wants to restore a supplies record from the trash" with the id on it. Press Deny.
