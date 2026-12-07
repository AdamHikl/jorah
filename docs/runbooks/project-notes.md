# Projects: Adam's notes, runs after answers, fewer setup questions

Built 2026-11-24 on `claude/project-notes`, after the jorah-arm start (2026-11-23) took about twenty
asks from Adam. Three fixes:

| Fix | Where | What |
|---|---|---|
| `project_note` | `plugins/jorah-projects` (`index.js`, `lib/intake.js`, `lib/runner.js`) | Adam's words for a project that answer no one question (a printer he has, "use the camera", "I approve the parts list") are appended verbatim to the runner's `inbox/intake.md`, under `## Note from Adam, <time>, via <telegram\|voice\|app>`. The runner already copies a changed intake into the project and tells the run; the run brief (`brief.md` step 3) says to read new notes first and act on them. At most 4,000 characters a note; the intake stays under 200 KB. |
| Level 0 runs itself | same plugin | `project_answer`, `project_task_result` and `project_note` file a run-now request for a level-0 project, unless one is already waiting, the project is paused, or Jorah passes `run: false` (all but the last of a batch). Levels 1 and 2 keep their schedule. The reply's `run` says what happened. |
| Fewer setup questions | `services/jorah-projects/brief-setup.md`, `templates/project/CHARTER.md` | At most two founder questions at setup, only money and safety. "Cheapest first, I have parts" is a budget. Time, openness, dates and legal get safe defaults marked "Default, Adam can change it". |
| Guard | `config/permission-matrix.json` | `project_note` is `localWrite`: free in Adam's clean chat, a card ("Jorah wants to pass your words to a project") after outside text or by voice, like an answer. |
| Rules | `workspace/AGENTS.md`, "Running Projects" | When to use `project_note`, `run: false` in a batch, "a run is starting" instead of "at its next run", and the shorter setup questions. |

Contract: `docs/contracts/jorah-project-v1.md`, `intake.md` and setup runs. The runner code is
unchanged apart from the line in `brief()` that points a run at new notes.

## Deploy (the deploy session, on Adam's yes for each step)

Run from the main checkout with `HEAD` at the commit on `origin/main` that holds this change.

```bash
cd ~/Documents/jorah && git pull --ff-only && git log -1 --oneline
```

```bash
PC=(ssh -i ~/.ssh/jorah-pc-setup -o IdentitiesOnly=yes adamh@100.115.240.14 wsl -d jorah -u root --)
```

### 0. Preflight (read only)

```bash
python3 scripts/pc/deploy_reviewed.py baseline
"${PC[@]}" bash -s <<'EOF'
OC=(runuser -u jorah -- /usr/local/bin/openclaw --profile jorah)
"${OC[@]}" health 2>&1 | tail -1
"${OC[@]}" config get agents.entries.main.tools.sandbox.tools.alsoAllow
systemctl is-active jorah-projects.service
test -f /home/jorah/.jorah-guard/FROZEN && echo FROZEN || echo "not frozen"
EOF
```

Expected: no drift under `plugins/jorah-guard`, `plugins/jorah-projects`, `services/jorah-projects`,
`templates/project`, `config/permission-matrix.json` or `/home/jorah/workspace/AGENTS.md`; health
ok; main's list has `project_answer` and no `project_note`; the runner `inactive`; not frozen.

### 1. Backups

```bash
"${PC[@]}" bash -s <<'EOF'
set -e
CFG=/home/jorah/.openclaw-jorah/openclaw.json
B=/root/opt-jorah-pre-notes-$(date +%F).tgz
tar -czf "$B" -C /opt/jorah plugins/jorah-guard plugins/jorah-projects services/jorah-projects templates/project config/permission-matrix.json
[ -f "$CFG.pre-notes" ] || cp -p "$CFG" "$CFG.pre-notes"
cp -p /home/jorah/workspace/AGENTS.md /home/jorah/workspace/AGENTS.md.pre-notes
echo "$B: $(tar -tzf "$B" | wc -l) entries"
EOF
```

### 2. Code, runner, briefs, template and the permission list

Only while `jorah-projects.service` is `inactive` (a tick imports the runner as it goes).

```bash
"${PC[@]}" systemctl is-active jorah-projects.service
python3 scripts/pc/deploy_reviewed.py deploy plugins/jorah-guard plugins/jorah-projects services/jorah-projects templates/project config/permission-matrix.json
```

Expected: `inactive`, then `deployed N file(s)`, all recorded. The runner picks the new briefs up at
its next tick; the Gateway runs the old plugin until step 5.

### 3. Plugin consent and main's tool list

```bash
"${PC[@]}" bash -s <<'EOF'
runuser -u jorah -- /usr/local/bin/openclaw --profile jorah plugins enable jorah-projects --accept-capabilities 2>&1 | tail -3
EOF
```

Main's list, built from the live one plus `project_note` (dry run first):

```bash
"${PC[@]}" bash -s <<'EOF'
set -e
OC=(runuser -u jorah -- /usr/local/bin/openclaw --profile jorah)
T=$(mktemp -d /tmp/notes-tools.XXXXXX); chmod 755 "$T"
LIVE=$("${OC[@]}" config get agents.entries.main.tools.sandbox.tools.alsoAllow)
python3 -I - "$LIVE" "$T/p.json5" <<'P'
import json, sys
lst = json.loads(sys.argv[1])
if not isinstance(lst, list) or not lst: sys.exit("main's tool list isn't a list; stopping")
if "project_note" not in lst: lst.append("project_note")
json.dump({"agents": {"entries": {"main": {"tools": {"sandbox": {"tools": {"alsoAllow": lst}}}}}}}, open(sys.argv[2], "w"))
print(f"main's list would be ({len(lst)}): " + ", ".join(lst))
P
chmod 644 "$T/p.json5"
"${OC[@]}" config patch --file "$T/p.json5" --dry-run
echo "patch file: $T/p.json5"
EOF
```

Expected: step 0's list plus `project_note` (count up by exactly 1); `Dry run successful` with one
update. On Adam's yes, run `config patch --file <that patch file>` without `--dry-run`.

### 4. Workspace rules

```bash
git show HEAD:workspace/AGENTS.md | "${PC[@]}" tee /home/jorah/workspace/AGENTS.md >/dev/null
python3 scripts/pc/deploy_reviewed.py record-live workspace/AGENTS.md=/home/jorah/workspace/AGENTS.md
```

### 5. Gateway restart

```bash
"${PC[@]}" systemctl start --no-block jorah-gateway-recycle.service
```

When the recycle service has finished:

```bash
"${PC[@]}" bash -s <<'EOF'
OC=(runuser -u jorah -- /usr/local/bin/openclaw --profile jorah)
journalctl -u jorah-gateway-recycle.service -n 5 --no-pager
"${OC[@]}" health 2>&1 | tail -1
"${OC[@]}" plugins list 2>&1 | grep -E "jorah-(guard|projects)"
"${OC[@]}" sandbox explain --agent main 2>&1 | grep -E "project_note"
"${OC[@]}" security audit 2>&1 | grep -E "^Summary"
EOF
```

Expected: recycle succeeded, health ok; both plugins loaded with no "requires capability consent";
main's sandbox shows `project_note`; 0 critical.

Undo: restore the `.tgz` into `/opt/jorah`, `openclaw.json.pre-notes` (owner `jorah`, mode 600) and
`AGENTS.md.pre-notes`, recycle the Gateway, then `deploy_reviewed.py baseline --write`. Notes
already written stay in each project's `intake.md`, which the old runner also reads.

## Acceptance (Adam, in Telegram or the HUD main chat, a fresh `/new`)

1. **A note.** "For jorah-arm: I have a Bambu printer, print the brackets." Expected: no card
   (clean chat); Jorah says it passed your words to the project and that a run is starting (level
   0). Within a few minutes `project_status` shows a run; its log mentions the printer.
2. **An answer starts a run.** Answer an open question ("Q-0003 B"). Expected: recorded, and "a run
   is starting", not "at its next run".
3. **A batch.** Answer two questions in one message. Expected: one run, not two.
4. **Setup asks less.** Start a small new project with a budget approach ("cheapest first, I have
   parts"). Expected: at most two questions in the first digest, none about time, dates, openness
   or legal; the charter shows those as defaults you can change.
5. **Card after outside text.** Ask for the project digest, then send a note. Expected: a card
   titled "Jorah wants to pass your words to a project" with your exact words.

jorah-arm is at level 0; any answers given since its last run wait in the inbox until a run. After
step 5, a note or `project_run_now` starts that run.

## Pictures and wrapped questions (2026-11-25, commit `954ca09`)

- `view_image` takes at most 5 pictures a call (jorah-guard). 14 at once broke claude-cli's 8 MB
  line limit and failed the turn. `AGENTS.md`, "Pictures Adam Sends": batches of 5, notes on each;
  `deep` couldn't see pictures then; the next section changes that.
- The plugin's YAML reader reads strings wrapped over several lines, in every PyYAML style, and the
  runner writes each string on one line. jorah-arm's questions had shown as unknown.

Acceptance (fresh `/new` in the HUD main chat):

1. "What's the status of jorah-arm?" Expected: the questions are listed, Q-0005 (who may move the
   arm) open; no "unknown" for `questions.yaml`.
2. "Look at the 14 inventory photos I sent yesterday and list what's in each." Expected: Jorah works
   in batches of up to 5 and says how far it is; no "Run failed ... 8388608". If it tries more than 5
   in one call, the guard refuses that call and Jorah retries in batches.

Evidence: `docs/evidence/project-notes/yamlfix-2026-11-25.md`.

## deep looks at pictures (2026-11-25, Adam: "Yes, add it")

`deep` (Opus 5.5) may use `view_image`, so "use Opus" on photos means Opus sees the photos, not
Jorah's notes.

| Where | What |
|---|---|
| `plugins/jorah-guard/lib/policy.js` | For a consult agent, `view_image` opens only picture files (jpg, png, webp, gif, heic) by plain absolute path under `/home/jorah/.openclaw-jorah/media/inbound`, `/home/jorah/workspace/media/inbound` or `/home/jorah/workspace/files/pictures` (`matrix.consultPictureRoots` overrides), never a URL, `file:` or `data:`, and no link that leads out of them. deep reads the web, so a page could otherwise make it send Adam's data in an address or open another file. The 5-a-call cap holds. |
| same | Main's `view_image` of a web address now follows the `web_fetch` URL rule (no private addresses; after outside text, only addresses Adam wrote or a result showed) and taints the chat. It was a plain read before: a gap that let a page's text send data out in a picture address. |
| `config/permission-matrix.json`, `config/pc/max-lane.patch.json5` | `view_image` in `consultTools` and in deep's `tools.allow`. |
| `workspace/AGENTS.md`, `workspace-deep/AGENTS.md` | Jorah gives deep full paths and the 5-a-call limit; deep knows it has the tool. |

Live: deep's `agents.entries.deep.tools.allow` gets `view_image` (config patch, dry run first).

Acceptance (fresh `/new`): "Use Opus to look at the inventory photos in files/pictures and list
what's in each." Expected: Jorah spawns deep with `/home/jorah/workspace/files/pictures/...` paths;
deep's answer names things only visible in the photos; no "Not opened" refusals, no 8 MB failure.

## deep as an extension of main (2026-11-25)

Adam: "deep should act as an extension of main, so I want it to be able to access the same files
and have the same permissions", then "just make it so that the main agent can elevate the issue to
opus and he then tries to solve it". Before this, deep couldn't open `files/pictures` (another
workspace) or write anything, so Jorah (Haiku) redid the photo job itself.

| Where | What |
|---|---|
| `config/pc/deep-consult.patch.json5` | deep's workspace is main's `/home/jorah/workspace`; `bootstrapMaxChars` 40,000 like main; deny list: the three generators, `message`, `exec`, `process`, `sessions_spawn`, `sessions_send`, `sessions_yield`, `subagents`. Code Mode stays off. |
| `config/pc/max-lane.patch.json5`, `scripts/pc/brain-lane.sh` | No `tools.allow` for deep. Both lane switches unset an old one; the API lane still turns deep's sandbox back on (there its sandbox list `group:web, price_compare, browser` still narrows it). |
| `plugins/jorah-guard` | `matrix.extensionAgents: ["deep"]` (out of `consultAgents`). Main spawns it with no card, even after outside text. In deep's session the guard applies main's rules: no shell, file and memory writes, sends and money checked as main's. Its session is clean only when the spawn came from Adam's own clean, typed chat (`State.markCleanChild`, snapshotted at spawn); otherwise, or before the guard has linked it, it counts as having read outside text, so memory and rules writes get cards. Ordinary files (`inventory/parts.md`) are free either way, as for main. |
| `workspace/AGENTS.md`, `workspace/DEEP.md` | A spawned agent reads only `AGENTS.md`, so it has an "If You Are `deep`" section pointing to `DEEP.md` (deep's role, how to work, the shopping research rules from `workspace-deep/AGENTS.md`). Main starts each brief "You are deep." and may hand deep whole jobs. `workspace-deep/` is unused from now on; it stays for the undo. |

Live: `config unset agents.entries.deep.tools.allow`, then the patch (dry run first, backup
`openclaw.json.pre-deep-extension`); deploy `plugins/jorah-guard` and `config/permission-matrix.json`;
copy `AGENTS.md` and `DEEP.md` into `/home/jorah/workspace` and `record-live` both; recycle the
Gateway.

Undo: `openclaw.json.pre-deep-extension`, the guard `.tgz`, `AGENTS.md.pre-deep-extension`, remove
`/home/jorah/workspace/DEEP.md`, recycle.

Acceptance (Telegram or the HUD main chat, a fresh `/new`):

1. "Use Opus to look at the 14 inventory photos in files/pictures and fill in inventory/parts.md."
   Expected: Jorah says it's asking Opus, with no card; deep opens the photos in batches of 5 and
   writes `inventory/parts.md` itself; Jorah's reply starts "Opus says" and names the file.
2. A hard question ("capacitive or resistive soil sensor for the robot?"). Expected: no card, an
   "Opus says" answer.
3. After outside text (ask for a web page first), then "use Opus to note in MEMORY.md that ...".
   Expected: a card for the memory write (deep's session is not clean). In the HUD webchat, as for
   voice, main's chat counts as not clean, so this card shows there too.

## Coding-job work in project status (2026-12-07)

Adam asked in the HUD how partaci was going. Jorah said it hadn't started (no runs, setup pending,
"only app/assets images"), while coding jobs had made about 18 commits on `jorah/continue-work` and
`jorah/continue-app-backend` and opened draft pull requests #52 and #53. `project_status`,
`project_digest` and `project_preview` read only the runner's state, and partaci had been
registered by hand with no intake. Evidence: `docs/evidence/project-status/tests.md`.

| Where | What |
|---|---|
| `plugins/jorah-github` (`github.js` `projectWork`, `index.js`) | Publishes a reader on `globalThis[Symbol.for("jorah.github.projectWork")]` (no new tool): the project's local `jorah/*` branches with commits ahead of GitHub's default branch (through `branchReport`, as of the last `github_sync`) and whether each is pushed, and open pull requests from `jorah/*` branches (number, title, draft), with a read-only token (`contents` and `pull_requests` read). Each part is `unknown` with a reason when it fails. |
| `plugins/jorah-projects` (`lib/work.js`, `index.js`) | `project_status` and `project_digest` gain `coding_job_work`: those branches and pull requests (titles in the digest only, so the status stays a plain read), the Claude Code sessions recorded for the project, and the runner's own coding jobs. An `after_tool_call` hook appends one line (ids and times) per `sessions_spawn` with runtime `acp` whose `cwd` is in a registered project to `~/.jorah-projects/<name>/acp-jobs.jsonl`. `project_status` says "registered without founder input; setup never requested" when there is no intake, no setup state and no run was ever asked for. `project_preview` says it lists images only. |
| `workspace/AGENTS.md` | Coding: name the path (runner or coding job) for "work on X"; founder answers given during coding work also go to `project_note` / `project_answer`. Projects: report runner and coding-job work separately; images aren't progress. Tightened elsewhere in the section to stay under the 36,000 limit. |
| `docs/contracts/jorah-project-v1.md` | `acp-jobs.jsonl` (additive). |

### Registering a project by hand

Prefer `project_start` from Adam's words: it writes the intake and asks for the setup run. When a
build session registers a project by hand (as partaci on 2026-12-03), the runner has no founder
input and never starts a setup run by itself at level 0. Right after the registry entry:

1. In Adam's main chat, Adam says what the project is for in his own words. Jorah files them with
   `project_note({ project, words })`: when `inbox/intake.md` is missing, the tool creates it with
   the contract's `# Founder input` header, so the intake is Adam's words verbatim, never a build
   session's summary. At level 0 that note also asks for a run, which is the setup run.
2. If Adam would rather not give words yet, leave it: `project_status` keeps saying "registered
   without founder input; setup never requested", and coding jobs still show under
   `coding_job_work`.

Never write `inbox/intake.md` by hand from notes, issues or earlier chats: the intake must be
Adam's own words.

### Deploy (the deploy session, on Adam's yes)

```bash
python3 scripts/pc/deploy_reviewed.py deploy plugins/jorah-github plugins/jorah-projects
```

Then the rules, with a backup:

```bash
"${PC[@]}" cp -p /home/jorah/workspace/AGENTS.md /home/jorah/workspace/AGENTS.md.pre-project-status
git show HEAD:workspace/AGENTS.md | "${PC[@]}" tee /home/jorah/workspace/AGENTS.md >/dev/null
python3 scripts/pc/deploy_reviewed.py record-live workspace/AGENTS.md=/home/jorah/workspace/AGENTS.md
```

Then one Gateway recycle when idle (step 5 above, checking `jorah-github` and `jorah-projects` load
with no "requires capability consent"; `jorah-projects` now also uses the `after_tool_call` hook). No
config, tool list or guard change. If the plugin list asks for consent, `plugins enable
jorah-projects --accept-capabilities` (step 3) on Adam's yes.

Undo: `deploy_reviewed.py deploy plugins/jorah-github plugins/jorah-projects` from the commit before
this change, restore `AGENTS.md.pre-project-status` and `record-live` it, recycle. `acp-jobs.jsonl`
files can stay; nothing else reads them.

Acceptance (HUD main chat, a fresh `/new`): "how is the partaci project going?". Expected: Jorah
calls `project_status` and reports the runner's part (no runs; registered without founder input)
and the coding-job part separately: `jorah/continue-work` and `jorah/continue-app-backend` with
their commit counts and pushed state, and draft pull requests #52 and #53. Then "work on partaci":
Jorah says in one line whether it uses the runner or a coding job.

## Tiers

Source and tests (`just check`, 2026-11-24). PC deploy and Gateway restart on 2026-11-25
(`docs/evidence/project-notes/deploy-2026-11-25.md`). Pictures cap and wrapped YAML deployed the same day (`yamlfix-2026-11-25.md`). Not yet: the
acceptance above, all three lists. deep's pictures deployed and restarted the same day (`deep-pictures-2026-11-25.md`). deep as an extension of main deployed and restarted the same day (`deep-extension-2026-11-25.md`).
