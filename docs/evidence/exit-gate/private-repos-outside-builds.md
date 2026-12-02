# Private repos with a build outside their files (§10.4, 2026-12-02)

Scope: `docs/plan/13-autonomy.md` §10.4 ("CI wired up outside the repo's files") and §10.6 step 1.
Before `privatePush` may go on, Adam says which private repos have a build that Jorah's app can't
see: another GitHub App (Vercel, Netlify and the like), a webhook or a deploy key.

Tier: read-only survey with `gh`, signed in as AdamHikl. **Nothing was changed on GitHub, the PC or
the live Gateway.** `privatePush` is still `false`.

## What was run

Survey, 2026-12-02 about 22:36 CET, once per private repo:

- `gh repo list AdamHikl` (private, not archived) and the same for the org `hikl-gustafik`
- `gh api repos/AdamHikl/<repo>/hooks` (hosts only were kept)
- `gh api repos/AdamHikl/<repo>/keys`
- `gh api repos/AdamHikl/<repo>/deployments?per_page=5`
- `gh api repos/AdamHikl/<repo>/environments`
- `gh api repos/AdamHikl/<repo>/contents/.github/workflows` and the root file names (looking for
  `vercel.json`, `netlify.toml`, `render.yaml`, `fly.toml`, `firebase.json`, `.firebaserc` and
  similar)
- `gh api repos/AdamHikl/<repo>/commits/<default branch>/statuses` and `.../check-runs` (app slugs)
- `gh api user/installations`

Follow-up on `cognio`, 22:40 to 22:47 CET:

- `gh api repos/AdamHikl/cognio/commits/main/statuses`
- `gh api "repos/AdamHikl/cognio/commits?sha=main&per_page=20"`, then `statuses` and `check-runs`
  for each of the 20 commits
- `gh api repos/AdamHikl/cognio/branches/main/protection` and `gh api repos/AdamHikl/cognio/rulesets`
- In Adam's local `cognio` checkout, read only: `grep -rIl "Foundation checks"`, `git log`, and
  `git grep` / `git show` on the already-fetched `origin/main` (no fetch)
- `git grep "Foundation checks"` in this repo

## Findings

- 38 private repos under AdamHikl, none archived. The org `hikl-gustafik` has 0 private repos.
- All 38: 0 webhooks, 0 deploy keys, 0 deployments, 0 environments. No per-repo call failed.
- `cognio`: no workflow files on `main` (`.github` holds only `pull_request_template.md`). The head
  of `main` carries a commit status "Foundation checks", success, 2026-11-25. Its source is below.
- `merlin-test-project`: 13 workflow files, and check runs from `github-actions`. The root has
  `fly.toml`, `fly.private.toml` and `render.yaml`. Whether a Fly or Render app is connected:
  unknown (the app's side isn't visible from GitHub).
- `lego_game_be`: `firebase.json` and `.firebaserc`. Nothing else seen.
- `iot-comm-example`: 1 workflow file, check runs from `github-actions`. Nothing outside.
- The other 34: nothing found.
- `gh api user/installations` answered **403** ("You must authenticate with an access token
  authorized to a GitHub App"). So the GitHub Apps installed on the account, and which repos each
  reaches, are **unknown** from this survey. That includes Jorah's own app `jorah-bot` (App ID
  5686503), which `docs/runbooks/jorah-on-pc.md` says is on all repos as of 2026-11-10.

## What posts "Foundation checks" on `cognio`

**Posted by `scripts/foundation-checks.sh` in the `cognio` repo, run by hand under Adam's own `gh`
sign-in. It is not a GitHub App, a webhook or a hosted build.** Evidence:

- The status on the head of `main` (`0ab2804b`): context "Foundation checks", state `success`,
  description "Passed on 81d114ffb31a, which has the same tree", created 2026-11-25 19:02:50 UTC,
  creator `AdamHikl`, type `User`, no target URL. A GitHub App would show as a `Bot` creator.
- Of the last 20 commits on `main`, 6 carry the status, all created by `AdamHikl` (`User`), from
  2026-11-25 17:47 to 19:02 UTC, with pending, error and success states. The 12 older commits
  (10:46 to 16:44 UTC that day) have no status but check runs from `github-actions`. 2 commits have
  neither. No other check-run app appears.
- `origin/main:scripts/foundation-checks.sh` posts it:
  `gh api -X POST "repos/$repository/statuses/$sha" -f state="$1" -f context="$context" ...`,
  and line 71 writes the description seen above. Its header says it runs `scripts/validate.sh` "on
  this machine", needs Docker and "gh signed in with write access", and "No runner runs them".
- `cognio`'s history: "COG-374: Run Foundation checks locally and post them as a commit status"
  (`b7bfa7e`, 18:43 CET), then "Remove the deploy workflows; dev and production deploy by hand
  only" (`518cc5c`, 19:49 CET), both 2026-11-25. Before that, "Foundation checks" was the name of
  `.github/workflows/ci.yml`, which explains the earlier `github-actions` check runs.
- This repo has no "Foundation checks" anywhere, so Jorah's tooling doesn't post it.

Not shown by the evidence: which machine ran the script. The token was Adam's user sign-in.

Other `cognio` facts from the same calls:

- `branches/main/protection`: **404** "Branch not protected". `rulesets`: **200**, 0 rulesets.
  So `cognio` has no `jorah/**` ruleset. `docs/evidence/github-rulesets/2026-11-10.md` doesn't name
  `cognio`. The local checkout's remote is `robo-sk/cognio`, which GitHub answers as
  `AdamHikl/cognio`. Reading, not checked: the repo moved to AdamHikl after the 2026-11-10 ruleset
  run, so `scripts/github/protect-repo.sh` never ran on it.

## Adam's answer

On 2026-12-02, quoting the `cognio` row of the survey, verbatim:

> this is the only relevant repo as of now, the others you listed are not

Reading (Claude's, not Adam's words): of the private repos, only `cognio` is one Jorah would push to
now. `merlin-test-project` and `lego_game_be` are not in use for that.

Adam has **not** yet listed his installed GitHub Apps, and has **not** given the `privatePush` yes.

## Unknowns

- The GitHub Apps installed on the account and their reach (403 above). An app installed on all
  repos shows only in that list, not in any per-repo call.
- Whether a Fly or Render app is connected to `merlin-test-project`, or Firebase to
  `lego_game_be`. Adam says neither repo is relevant now.
- "Nothing found" is not proof. The status and check-run calls see only the current head of each
  default branch, and only for the repos that answered.

## Still open before `privatePush`

1. Adam reads his installed GitHub Apps (github.com → Settings → Applications → Installed GitHub
   Apps) and says whether any besides `jorah-bot` reaches `cognio`.
2. `cognio` has no `jorah/**` ruleset (above). Whether to add it is a separate yes.
3. Adam's `privatePush` yes, in writing, after the test push in §10.6 step 1.
