# project_status shows coding-job work (2026-12-07)

Tier reached: **deployed and checked live** (2026-12-07). `72a65ee` deployed 19:53 CET and `fff83ba` (branch status says which way it differs) 21:06 CET, each with one Gateway restart; `AGENTS.md` copied and recorded. Drive-mode check in Main: Jorah reported runner work and coding-job work separately, with PRs #52 and #53; after `github_sync`, `jorah/continue-work`, `jorah/mac-ios-run` and `jorah/continue-app-backend` showed "pushed". Not yet seen live: the "registered without founder input" line in a conversation started after the deploy, and an `acp-jobs.jsonl` row from a new ACP spawn.

## The bug

Adam asked in the HUD: "how is the partaci project going? do you have any build prototype done?"
Jorah answered that it had not started: 0 runs, setup pending, no founder questions, "only
app/assets images". In fact, from 27 Nov to 2 Dec Jorah's coding jobs (`sessions_spawn`, runtime
`acp`, Claude Code with `cwd=/home/jorah/work/partaci`) made about 18 commits on
`jorah/continue-work` and `jorah/continue-app-backend` and opened draft pull requests #52 and #53 on
`AdamHikl/partaci`.

Causes (read-only diagnosis, 2026-12-07):

1. `project_status`, `project_digest` and `project_preview` read only the project runner's state.
   No `project_start` or `project_run_now` was ever called for partaci, so the runner had nothing.
2. partaci was registered by hand on 2026-12-03 with no `inbox/intake.md` and no setup state, and
   nothing said so.
3. `project_preview` lists only PNG and JPEG files; Jorah read its list as the project's progress.
4. The rules told Jorah to look with `project_*` only; he never called `github_branch_report`,
   `coding_job_status` or `sessions_history`.
5. Adam's data-model answers went into coding-job briefs and `docs/data-model.md` on PR #52, never
   into the runner's founder input.

## The fix

| Item | What it does |
|---|---|
| 1. Coding-job work in status and digest | `project_status` and `project_digest` return `coding_job_work`: `branches` (each `jorah/*` branch in `~/work/<project>` with commits ahead of GitHub's default branch, `ahead`, `on_github` pushed / not pushed / pushed but the local branch differs, last commit time; as of the last `github_sync`; the runner's own line left out), `pull_requests` (open pull requests from `jorah/*` branches: number, branch, draft; titles in the digest only), `claude_code_sessions` (newest 5 recorded spawns) and `runner_jobs` (newest 5 `coding_job_start` records: id, status, branch, start, commit count). Branches and pull requests come from `jorah-github`'s new `projectWork`, which reuses `branchReport` (the `github_branch_report` code) and the App token code; `jorah-github` publishes it on `globalThis[Symbol.for("jorah.github.projectWork")]`, the same pattern as the guard's turn registry. Runner jobs reuse `readJobs`/`jobView` (the `coding_job_status` code). Each part that fails, times out (20 s) or is missing is `{status: "unknown", reason}`, never 0 or an empty list. |
| 2. Coding jobs recorded per project | A `jorah-projects` `after_tool_call` hook: a `sessions_spawn` with `runtime: "acp"`, a child session key in its result, and a `cwd` that is a registered project's `workDir`, inside it, or `~/work/<name>` appends `{v, ts, kind: "acp", session, run_id?, status}` to `~/.jorah-projects/<name>/acp-jobs.jsonl` (600). No brief, cwd or other text. Past 128 KB it keeps the newest 200 lines. jorah-projects owns it (it owns the registry and the state folders); the guard is unchanged. |
| 3. Hand-registration flag | `project_status` adds `founder_input: "registered without founder input; setup never requested. Two paths: the runner (Adam's words via project_note, then a setup run: project_run_now) or coding jobs (sessions_spawn, coding_job_start)"` when there is no `inbox/intake.md`, `state.json` has no setup, no run record exists, no run-now waits and none was taken (`requests/done/`). |
| 4. `project_preview` honesty | The tool description and its list reply say it lists PNG and JPEG images only, never code or documents, and is no measure of progress. |
| 5. Rules (`workspace/AGENTS.md`) | Coding: for a registered project, say in one line which path "work on X" takes (runner or coding job); founder answers during coding work also go to `project_note` (`project_answer` with a question id). Projects: asked how one is going, `project_status`, then runner work and coding-job work (branches, open pull requests, sessions) reported separately; images aren't progress; "if the runner hasn't run, say so, and still report coding-job work". |
| 6. Docs | Contract `jorah-project-v1`: `acp-jobs.jsonl` section and a 2026-12-07 additive change entry. `services/jorah-projects/README.md`: the file in the runner-state list. `docs/runbooks/project-notes.md`: the change, registering a project by hand (Adam's words through `project_note`, which creates the intake; never a hand-written intake), deploy, undo and acceptance. |

### Design choice: no pull request titles in `project_status`

`project_status` is a plain read in the guard (`config/permission-matrix.json`, "returns only
counts, ids and times"). A pull request title is text someone wrote, so it would break that
promise and let the status carry outside words into a clean chat. The status shows numbers, branch
names (checked against `jorah/*`) and draft flags, with `titles: "in project_digest"`;
`project_digest` (a taint read) carries the titles. No guard or matrix change was needed.

## AGENTS.md budget

Counted as `test_bootstrap_budget` counts (UTF-16 code units after `rstrip`), limit 36,000 (90 % of
main's `bootstrapMaxChars` 40,000):

| | Characters |
|---|---|
| Before (`4fa1770`) | 35,992 |
| After | 35,987 |

Room was made in the Projects section without dropping a rule: the intro names both paths in one
sentence (the `tree-watering-robot` example dropped); step 3's card sentence moved into the "Cards"
bullet (which now lists "a start"); step 5, Steering, Daily digest, Notes and the deep line were
reworded shorter; the last bullet is now "Not here:" since the intro says where work happens. The
`(pending, running, done)` list for `setup` was dropped (the tool returns the value).

## Tests

| Suite | Tests | New |
|---|---|---|
| `plugins/jorah-projects/test/` | 85 pass | `work.test.js`, 10 |
| `plugins/jorah-github/test/` | 97 pass | `project-work.test.js`, 3 |
| `scripts/pc/tests/test_bootstrap_budget.py` | 4 pass | (AGENTS.md at 35,987) |
| `just check` | see the commit | full run before the push |

New tests (`plugins/jorah-projects/test/work.test.js`):

- runner-only state: the runner's fields unchanged, `coding_job_work` beside them with empty ok
  lists, "none recorded" sessions, no flag;
- coding-job state: branches with ahead and pushed state, pull requests by number and draft, a
  recorded session and a runner job; a non-`jorah/*` name dropped; no title, brief or commit
  subject in the status;
- `project_digest` carries the same section with titles;
- a failing GitHub source (thrown error, half unknown, plugin not loaded, malformed answer,
  unreadable session file and jobs folder): each `unknown` with a reason;
- a slow GitHub source times out as `unknown`; a local-only project says it isn't on GitHub;
- a hand-registered project gets the flag line; a taken run request, a `project_note` (which
  creates the intake) or a runner run each clear it;
- recording on spawn: the project's folder, a folder inside it and `~/work/<name>` are recorded,
  ids and times only (no brief, no path);
- not recorded: a non-project cwd, a sibling with the same prefix, a `..` climb out, a non-ACP
  spawn, a spawn with no child session, a failed spawn, another tool;
- `projectForCwd` cases; the 128 KB trim to 200 lines.

`plugins/jorah-github/test/project-work.test.js`: real git and a stand-in GitHub API: two
coding-job branches (one pushed, one not), the runner's line excluded, an empty `jorah/*` branch
and a `feature/*` branch not listed, pull requests from a fork or a non-`jorah/*` branch dropped,
the token asked with `contents` and `pull_requests` read only, no commit subject in the result, the
mirror's report refs removed; a missing mirror and GitHub 502 as `unknown` with the reason; the
plugin publishes the reader.

## Only verifiable live

- That OpenClaw 2026.10.x delivers `after_tool_call` for `sessions_spawn` to `jorah-projects` with
  `params.runtime`, `params.cwd` and `result.details.childSessionKey` as the guard already relies
  on (the guard reads the same fields), and whether `runId` is in the details.
- That both plugins share `globalThis` in the Gateway (the guard's turn registry already relies on
  it) and that the plugin load order doesn't matter (the reader is looked up per call, not at
  register time).
- The PC's partaci mirror, App permissions (`pull_requests: read`) and the real answer for #52/#53;
  time taken by `branchReport` per branch on the PC (capped at 10 branches, 20 s overall).
- Whether the new hook needs a fresh capability consent for `jorah-projects`.
- Jorah following the new rules in a real HUD answer (acceptance in `docs/runbooks/project-notes.md`).
- Spawns before the deploy are not recorded: partaci's 27 Nov - 2 Dec sessions show only through
  their branches and pull requests.
