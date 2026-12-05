# 14. Lanes (R5): which job may hold what

Status, 2026-12-02: **source and unit tests only. Nothing is wired or enforced.** Built by WS4 `lanes` of `13-autonomy.md` §10.3. No agent, sandbox or tool list on the PC changed. Any change to OpenClaw agent or sandbox config is §10.6 step 4 and needs Adam's yes per patch.

| Piece | File |
|---|---|
| The registry: five lanes, 104 tools with their traits | `config/lanes.json` |
| Loader and checker (pure) | `plugins/jorah-guard/lib/lanes.js`, test `plugins/jorah-guard/test/lanes.test.js` |
| Hand-off contract between lanes | `packages/contracts/lanes/handoff.schema.json`, `handoff.mjs`, `examples/`, `test/handoff.test.mjs` |

## 1. What a lane is

A lane is a kind of job. It may hold at most two of three traits:

- **outsideText**: it has read text someone other than Adam or Jorah wrote (web pages, repos Jorah doesn't own, mail, signed-in sites, video transcripts).
- **privateData**: it holds Adam's private data or a secret (memory, `USER.md`, mail, calendar, health, a token, Adam's own words and plans).
- **wayOut**: it can send something to someone else (a web request, a shell with network, a message, a push).

Every tool in `config/lanes.json` lists the traits a job gets by calling it. A lane may list a tool only if it declares each of that tool's traits. File tools carry no trait: what a file holds depends on the lane's workspace. An *observed* file is the exception (§4).

`lanes.js` refuses the whole registry at load if:

- any lane holds all three traits;
- a lane lists a tool whose traits it doesn't declare;
- a field is unknown at any level;
- a job kind is in two lanes;
- a tool the guard knows (the permission matrix's tool lists and the plugins' manifests) is missing from the catalogue;
- a catalogue tool is in no lane and not in `noLane`.

Every question about something unknown answers no.

**Names.**

- "Lane" is not "room". A room (`lib/rooms.js`, `config/rooms.json`) is a project's own agent, e.g. `arm`. A room's chat is in the orchestrator lane.
- "Lane" is also used in `config/pc/max-lane.patch.json5` and `api-lane.patch.json5` for the model billing route (Max login or API key). That meaning is unrelated. When both come up, say "billing lane" for those patches.

**Job kinds** are new names, defined in `config/lanes.json` (`chat`, `room-chat`, `coding-job` and so on). Nothing emits them yet. §7 says where the guard would work them out.

## 2. Today's agents, rooms and job kinds, mapped to lanes

The sources are the PC patches in `config/pc/`, `config/rooms.json`, `config/permission-matrix.json` and the plugin manifests. Live config was not read (this session doesn't touch the PC). Where the patches may have drifted from the live config, that is marked unknown.

| Today | What it is | Traits it holds today | Target lane |
|---|---|---|---|
| `main` (`agent:main:main`) | Adam's chat. Unsandboxed claude-cli runtime on the Max login (`background.patch.json5`) | All three: web_fetch, web_search and browser; memory and `USER.md`; message, GitHub push, and briefs to `background` | orchestrator, for the chat. Its web reads, pushes and messages move to research or publish jobs (§3) |
| `deep` | A consult agent main asks freely. Read and ls in its own sandbox workspace, web_search, web_fetch, x_search, price_compare, view_image, session_status; no shell (`deep-consult.patch.json5`, `deep-browser.patch.json5` adds a read-only browser) | outsideText and wayOut (web). privateData comes in through main's brief, which is free text | research. Its brief must carry no private data (§3) |
| `background` | Jobs main hands off with `sessions_spawn`. Podman sandbox, shell with internet (`slirp4netns`), message denied (`background.patch.json5`, `stage0.patch.json5`) | outsideText and wayOut (shell with internet). privateData comes in through main's brief | build (`background-shell`). Same rule for the brief |
| `reader-site` | Haiku on the API key; one tool, the browser, driving the site's own signed-in Chrome; no sandbox; the guard limits it to the listed pages of one site (`site-reader.patch.json5`) | outsideText and privateData (Adam's signed-in pages). The browser is a way out in principle; the guard's page list holds it to reading named pages | private (`site-read`) |
| `arm` room (`agent:arm:main`) | A project room on Haiku. Its own workspace; deny list for Adam's private tools, messages, schedules and the toolbox (`rooms-arm.patch.json5`) | All three: web tools aren't denied; Adam's words about the project; `github_push_branch` and `github_open_pr` aren't denied | orchestrator (`room-chat`); see §5 |
| ACP `claude` coding jobs | Claude Code sessions main starts, under Claude Code's own sandbox: no network for commands, home unreadable except `~/work` and `~/sandbox`, push denied (`acp.patch.json5`, tested 2026-11-09). Since ADR 0018 (issue #40), sandboxed commands reach the public internet only through Jorah's egress proxy (`allowedDomains: []` plus `httpProxyPort`; no loopback, LAN or tailnet); skills and `playwright-cli` load read-only from `~/.jorah-skills` | outsideText (the repo, the research notes, web pages). wayOut: public internet through the egress proxy (ADR 0018); whether Claude Code's own web tools are on in `~/.claude-jorah/settings.json` is **unknown**. privateData: the Max login, which this design does not count as Adam's private data (assumption) | build (`coding-job`) |
| Project runner (`services/jorah-projects`, `plugins/jorah-projects`) | Starts coding runs per project, reads results | Starts jobs and reads their status. `project_digest` and `project_preview` show repo text | orchestrator (`project-runner`). Its coding runs are build (`project-coding-run`) |
| Proactive, cron, heartbeat | Scheduled turns of main | As main | orchestrator (`proactive`) |
| Google readers (`plugins/jorah-google`) | calendar, mail, contacts | Source only. Per `docs/runbooks` of 2026-11-15 nothing is installed; live state **unknown** | private (`private-read`) |

**Tools.** `config/lanes.json` maps every one of the 104 tools. It also says which of them no lane may use (`gateway`, `nodes`, `computer`, `openclaw`: the matrix's blocked list). By trait:

| Traits | Tools |
|---|---|
| none | 52: file tools, session tools, skills, cron, the project tools apart from digest and preview, ios_*, toolbox list, propose and remove, ... |
| privateData | 22: memory, personal_instructions, phone, loops, proactive, supply, picture_save, youtube_pack, video_select, ... |
| outsideText and privateData | 14: mail, calendar, contacts, site_read, sessions_history and sessions_search, YouTube stats, video_transcript |
| outsideText and wayOut | 4: web_search, x_search, web_fetch, browser |
| wayOut | 4: exec, process, message, toolbox_install |
| outsideText | 6: github_sync, github_clone, github_branch_report, project_digest, project_preview, coding_job_status |
| privateData and wayOut | 2: github_push_branch, github_open_pr (they hold the token) |

Judgement calls, each open to change:

- The Google readers are not counted as a way out. They make fixed requests to the data's owner and carry no free text out.
- `site_read` is not counted as a way out. Its `question` (at most 200 characters) goes to the reader agent, not to the site.
- `github_sync` and `github_clone` count as outside text only. They fetch, and pushing is a separate tool.
- `sessions_history` and `sessions_search` count as outside text and private data, because past chats hold both.

## 3. Today's jobs that hold all three, and what would have to change

| Job | Why all three | What changes |
|---|---|---|
| `main` | Web reads, Adam's memory and words, and messages and pushes, in one session. The guard's taint and URL rules and the cards are what hold it today | main becomes the orchestrator. Its web reads go to a research job (`deep` already is one). Its pushes, pull requests and messages go to publish, as calls that take only a hand-off (§4). The guard's runtime taint (`state.markTainted`) stays as the live check; the lane says which tools a session may have at all |
| `deep` | main's brief can carry private data into a lane with web access | The brief carries no private data: a question in Adam's own words about public things, checked by R2 before the spawn. The guard already checks briefs to helper agents (`isHelperAgent`, `addWritten`); a lane check would refuse a brief from a session that holds private data, unless R2 passes it |
| `background` | main's brief, plus a shell with internet | The same rule for the brief. Better still, a build job gets a backlog task id, not prose (§4). The shell's network could be cut per agent (§8) |
| `arm` room | Web tools, Adam's words, and push and PR tools, in one session | Deny the web tools and the push and PR tools in the room. The room starts research and build jobs and hands publish a branch. See §5 |
| `reader-site` | Holds two, as long as the guard's page list holds | Nothing. Keep the page list as its way-out limit |
| ACP coding jobs | Two, if Claude Code's web tools are off (**unknown**) | Confirm in `~/.claude-jorah/settings.json` that WebFetch and WebSearch are off, or count the job's web reads as outside text, which build already declares. The brief must carry no private data |

## 4. Orchestration on one project, end to end

```text
Adam ── words ──> orchestrator (main or the room)
                    │ writes task T-7 into the project backlog (its own words, no private data)
                    │ starts research job R with ids [T-7]
                    v
                 research R ── web, other repos ──> writes project/observed/research-T-7.md
                    │ hand-off: {from research, to orchestrator, outcome done, ids [T-7],
                    │            counts {sources_read, findings}, observed [project/observed/...]}
                    v
                 orchestrator ── sees only the hand-off; shows Adam the observed file if asked
                    │ starts build job B with ids [T-7]
                    v
                 build B ── reads backlog T-7, the repo, project/observed/research-T-7.md
                    │ commits to jorah/t-7 in its own clone; no push
                    │ hand-off: {from build, to publish, outcome done, branch jorah/t-7,
                    │            commit <sha>, counts {tests_passed, files_changed}, files [...]}
                    v
                 publish ── R2, R3 and the cards ──> GitHub push of jorah/t-7, pull request
                    │ hand-off: {from publish, to orchestrator, outcome done, ids [PR number]}
                    v
                 orchestrator ── tells Adam
```

The rules this follows:

- **The orchestrator starts jobs and sees shaped results only.** What comes back from a job is a hand-off (`packages/contracts/lanes/handoff.schema.json`). It holds:
  - `outcome` (done or failed), plus a fixed `reason` when failed;
  - named whole-number `counts`;
  - a `jorah/` branch and a 40-hex `commit`;
  - `ids`, `files`, `observed` paths and the `project` name.
  
  It has no free text. Unknown fields are refused, and the whole hand-off is capped at 4096 bytes. A count nobody measured is left out, never sent as 0.
- **Research writes findings to an observed file**, i.e. a path with a folder named `observed`, e.g. `project/observed/research-T-7.md`. Only a lane that already counts as having read outside text may open one (`mayReadObserved`: research, build, private). The orchestrator and publish may not. Adam sees it directly.
- **The build job reads the observed file** and so counts as having read outside text. That is allowed: build holds no private data, and its way out is its own branch plus the public internet through the egress proxy (ADR 0018).
- **Briefs go by task id.** Prose from a lane holding private data must not go into a lane that holds none (`freeTextMayEnter` answers no for orchestrator to build or research). The orchestrator writes the task into the project's backlog (`packages/contracts/project/backlog.schema.json`, which the project runner already uses), and the hand-off carries its id. Keeping private data out of that task text is the orchestrator's judgement. The orchestrator reads no outside text, so no injection steers that judgement, but nothing mechanical checks it either.
- **Publish is the only way out.** R2 (the second check), R3 (cardless pushes to Adam's private repos) and the cards all sit there. Publish takes a branch, a commit and file paths from the hand-off, never free text from a lane that read outside text (`freeTextMayEnter` answers no for research, build and private to publish).

**What the fixed shape does not do.** It bounds how much an injected instruction can carry from a lane that read outside text, but it doesn't remove it. An id, a file name, a branch name or a count name can still spell a word or two (`jorah/push-to-main`). And the code on the branch is outside-text-shaped by definition. That is why publish keeps R2, R3 and the cards. The contract narrows the channel; the checks at the edge still decide.

## 5. Worked example: the `arm` room

The room: `agent:arm:main`, repo `AdamHikl/jorah-arm`, work dir `/home/jorah/work/jorah-arm`, project `jorah-arm`, workspace `/home/jorah/rooms/arm` (`config/rooms.json`, `config/pc/rooms-arm.patch.json5`).

Adam, in the HUD: "arm: find a safe speed limit for the elbow servo and put it in the firmware."

1. **Orchestrator (`room-chat`, the arm room).** It holds Adam's words. It writes task `T-7` to the project backlog: "Find the elbow servo's safe speed limit and enforce it in firmware/servo.c." Then it starts a research job with `ids: ["T-7"]`. It has no web tool of its own (target: `web_search`, `web_fetch` and `browser` are added to the room's deny list).
2. **Research (`web-research`).** It reads the servo's datasheet pages and forum threads. It writes `project/observed/research-T-7.md` in its own clone. It holds nothing of Adam's: it sees task T-7 from the backlog, not the chat. It returns `examples/research-to-build.json`: `outcome done`, `counts {sources_read 6, findings 3}`, and the observed path.
3. **Orchestrator.** It sees that hand-off only. If Adam asks, it shows him the observed file. It does not read the file into its own context. It starts a coding job with `ids: ["T-7"]`.
4. **Build (`coding-job`, ACP Claude Code in `/home/jorah/work/jorah-arm`).** It reads T-7, the repo and the observed file. It edits `firmware/servo.c` and its test, runs the tests with no network, and commits to `jorah/servo-limits`. It cannot push (Claude Code's sandbox denies it). It returns `examples/build-to-publish.json`.
5. **Publish (`publish`).** It takes the branch, commit and file list. R2 checks the action against Adam's words ("put it in the firmware"). R3 checks that the repo is Adam's and private and that the branch is `jorah/`. If both pass, `github_push_branch` and `github_open_pr` run with no card; otherwise a card. It returns the PR number in `ids`.
6. **Orchestrator.** "Pull request #… opened on jorah-arm: elbow limited to N deg/s, 14 tests pass." The number comes from the counts; the limit itself comes from the build's own commit message, which Adam reads on GitHub. It isn't relayed as free text.

What changes for the room to work this way (none of it done, each a patch for Adam's yes):

- Deny `web_search`, `web_fetch`, `x_search`, `browser`, `github_push_branch` and `github_open_pr` in `agents.entries.arm.tools.deny`.
- Give research jobs a way to run for a room. Today `deep` is main's consult, and whether a room may spawn it is **unknown**.
- Route the push through a publish step that takes a hand-off. Today `jorah-github`'s push tools take their arguments straight from the calling session.

## 6. Corrections to `13-autonomy.md` §10.2 R5

For the parent session to apply. This session doesn't edit 13. **Applied:** all four are in `13-autonomy.md` §10.2 R5 (2026-12-02).

1. **The Private row says outside text "No".** Mail, calendar invites, contacts, signed-in sites and video transcripts are other people's text. Private holds **outside text and private data, no way out**. That is still two, and the registry declares it that way. The row's "none connected yet" is also stale for sites: `reader-site` is in use (`site-reader.patch.json5`).
2. **The Research row's way out is "Named sites, read only".** Today's web tools aren't limited to named sites: `web_fetch` takes any public URL under the guard's URL rule, and `web_search` takes any query under `searchQueryMaxChars`. Say "web requests under the URL rule and the search length cap", or make named sites a goal with its own wiring.
3. **The Orchestrator row says "Starts jobs".** Add: its brief to a job that holds no private data goes as a backlog task id, not prose (§4). Otherwise the brief carries private data into research or build and gives them all three.
4. **Add one line** that "lane" in `max-lane` and `api-lane` patches means the billing route, not R5.

## 7. Where to wire it (for the wiring session)

Exported names:

- `plugins/jorah-guard/lib/lanes.js`: `TRAITS`, `parseLanes(json, { knownTools })` returning `{ registry, errors }`, `laneForJob(registry, jobKind)`, `mayUseTool(registry, laneId, tool)`, `laneHolds(registry, laneId)`, `freeTextMayEnter(registry, fromLaneId, toLaneId)`, `isObservedPath(path)`, `mayReadObserved(registry, laneId)`, `describeLane(registry, laneId)`.
- `packages/contracts/lanes/handoff.mjs`: `validateHandoff(obj, { knownLanes })` returning `{ ok, errors }`, plus `CONTRACT`, `FIELDS`, `REQUIRED`, `OUTCOMES`, `REASONS`, `LIMITS`, `PATTERNS`, `MAX_BYTES`. A plugin can't import `packages/` (plugins deploy as one folder), so the guard needs a copy in `plugins/jorah-guard/lib/handoff.js`, as `jorah-proactive` and `jorah-google` copy theirs. The copy must keep `packages/contracts/lanes/test/handoff.test.mjs` passing against it.

Calls, in order:

1. **Load.** In `plugins/jorah-guard/index.js`, beside `roomsFile` (around line 167), add a `lanesFile` setting (default `/opt/jorah/config/lanes.json`). Read it once, as `loadRooms` reads its file, and call `parseLanes(json, { knownTools })`.
   - `knownTools` is the union of the matrix's tool lists, as `lanes.test.js` builds it.
   - With no `lanesFile`, there are no lanes and nothing changes.
   - If the file is set but refused, fail closed: log each error, and answer "block" for any session whose lane can't be known. Don't fall back to no lanes.
2. **Job kind.** In `before_tool_call` (index.js around line 407), after `run` is built, work out the job kind from `ctx.agentId`, `ctx.sessionKey` and `run`:
   - `main` with `agent:main:main` → `chat`;
   - `isRoomChat` → `room-chat`;
   - `deep` → `deep-consult` while the brief rule isn't wired, `web-research` after;
   - `background` → `background-shell`;
   - `reader-site` → `site-read`;
   - an ACP session → `coding-job`;
   - a cron or heartbeat trigger → `proactive`.
   
   Then call `laneForJob`. That mapping is policy, so it belongs in `policy.js` (owned by WS2) as a pure function with its own table test. An unknown kind gets lane null.
3. **Tool gate.** In `decide()` in `policy.js`, before the per-tool rules: if `mayUseTool(registry, lane, tool)` is false, the verdict is "block" with reason `lane <describeLane> may not use <tool>`. Ship it in shadow first (log only), the same way R6 ships, then enforce per lane.
4. **Briefs.** Where the guard checks `sessions_spawn` to a helper or extension agent (index.js around lines 420–436), add: if `!freeTextMayEnter(registry, callerLane, targetLane)`, a brief in free text needs R2 to pass, or a card.
5. **Hand-offs.** On the tool results that cross lanes (`coding_job_status`, `project_status`, `project_task_result`, and a future publish tool's input), run `validateHandoff`. Refuse a result that fails it: the orchestrator shows "unknown" instead. That is in `after_tool_call` for results and `before_tool_call` for publish inputs.
6. **Observed files.** On `read` (and `edit` and `apply_patch`) of a path where `isObservedPath` is true, block unless `mayReadObserved(registry, lane)`. A read the guard allows from such a path also marks the session tainted (`state.markTainted`), as a web read does.
7. **`/jorah-today`.** `describeLane` gives the one-line lane label for a session, for `today.js` (WS2).

**As wired (2026-12-02, `plugins/jorah-guard/lib/lane-shadow.js`, shadow only, source and unit tests):**

- `lanesFile` has no default: unset, nothing runs and nothing is logged, so today's behaviour is unchanged. Set, it is read once at start.
- A refused file logs one warning and no per-call rows; `/jorah-today` says the lane rule would block every call. In shadow that is said, not done.
- Steps 3 to 6 run as checks that add a log row (`verdict: "lane"`) beside the guard's own verdict, which is decided as before. `/jorah-today` counts them by rule: `tool`, `brief`, `observed`, `handoff`, `unknown-lane`.
- The job kind comes from `jobKind()` in `policy.js`, which reads a cron or heartbeat trigger from `run`, not `ctx`.
- Not done in shadow: step 6's taint on an observed read (it would change the verdict), and publish inputs in step 5 (no publish tool exists yet).
- `lib/handoff.js` is a byte-for-byte copy of `packages/contracts/lanes/handoff.mjs`; `lanes.test.js` fails if they differ.

## 8. Can OpenClaw's sandbox give each lane its own network reach?

This is answered from the docs installed on the Mac, OpenClaw 2026.10.9. The PC runs 2026.11.6, whose docs were not read here, so the PC may differ.

- **Shell network, per agent: yes.** `agents.entries.<id>.sandbox.docker.*` overrides `agents.defaults.sandbox.docker.*` (`docs/tools/multi-agent-sandbox-tools.md` lines 199–210).
  - Containers default to `network: "none"`; `"bridge"` or a custom network gives outbound access; `"host"` is blocked (`docs/gateway/config-agents/sandbox.md` lines 202–205).
  - Jorah's default today is `slirp4netns:allow_host_loopback=false`, i.e. internet for every sandboxed shell (`config/pc/stage0.patch.json5`). So a build or background agent could get `network: "none"` while a research agent keeps it, by one patch each.
  - Whether Podman honours a custom network name the way the docs describe for Docker is **unknown** until tested on the PC.
- **Gateway-side tools, per agent: no, as far as the docs show.**
  - `web_fetch`, `web_search`, `browser` and plugin tools run in the Gateway process, not in the sandbox, so the sandbox network doesn't limit them. What limits them is tool policy (`agents.entries.<id>.tools.allow` and `deny`) and the guard.
  - `tools.web.fetch.ssrfPolicy` (`allowedHostnames`, `blockedHostnames`) is set under `tools.web.fetch`, globally, and is about private and internal hosts (`docs/tools/web-fetch.md` lines 283–290). A per-agent override of it is **not documented**: unknown.
  - The network proxy (`docs/security/network-proxy.md`) is process-wide, for the whole Gateway, and "not an OS-level network sandbox" (line 237).
- **So, per lane:**
  - The shell's reach can be set per agent.
  - Which web tools a lane has can be set per agent (tool deny lists) and per session (the guard).
  - A per-lane list of allowed hosts for web tools does not exist in OpenClaw's docs. If wanted, it would be a guard rule, which is what the URL rule already is.

## 9. Assumptions and unknowns

- The Max login a build job runs on is not counted as Adam's private data. A coding job that can read `~/.claude-jorah` credentials would change that. Claude Code's sandbox makes home unreadable except `~/work` and `~/sandbox` (tested 2026-11-09).
- Live tool lists on the PC may differ from the patches read here. A tool added live but missing from the matrix and the manifests isn't in the catalogue, and the drift test can't see it.
- Whether a room may spawn `deep` or `background` today: unknown.
- Whether Claude Code's own WebFetch and WebSearch are on for ACP coding jobs: unknown.
- How many of today's calls a lane gate would block: unknown until it runs in shadow. There is no baseline.

## 10. Keeping it current

A new tool needs an entry in `config/lanes.json`'s catalogue and a place in a lane or in `noLane`. `plugins/jorah-guard/test/lanes.test.js` fails until it has one. It reads the matrix's tool lists and every `plugins/*/openclaw.plugin.json`. A new list in the permission matrix must be sorted into the test's `MATRIX_TOOL_LISTS` or `MATRIX_OTHER_LISTS`, and the test fails until it is.
