# What Jorah's GitHub App can see for R3 (WS1 `private-push`, 2026-12-02)

Scope: `docs/plan/13-autonomy.md` §10.2 R3 and §10.4. Source: GitHub's public REST and Actions
docs, and this repo's docs. **No live API call and no token were used.** Each answer is
"yes", "no" or "unknown", and the code keeps Adam's card wherever it is not a clear yes.

Tier: documentation only. Nothing here has been tried against GitHub. The live test is in
"Steps for the install test" below.

## The app's permissions today

`docs/runbooks/jorah-on-pc.md:357`: the app `jorah-bot` (ID 5686503) has **Contents** and **Pull
requests**, read and write, no webhook. Every GitHub App also gets **Metadata: read**. The plugin
asks for `{contents: "write", pull_requests: "write"}` per token (`github.js` `WRITE`), and
`{contents: "read"}` for reads (`READ`). There is no `workflows`, `actions`, `secrets`,
`administration` or `members` permission. `11-project-mode.md` §6 already calls "GitHub refuses
workflow changes" an inference; it is still untested.

## Answers

| Question | Answer | What the code does |
|---|---|---|
| Is the repo private? (R3.1) | **Yes, readable.** "Get a repository" needs Metadata read and returns `private` and `visibility`. | Fresh `GET /repos/{repo}` at push time. Pass only if `private === true` and `visibility`, when present, is `"private"`. Any other answer or error: card. |
| Can the app list collaborators? (R3.2) | **Unknown.** The permissions page lists "List repository collaborators" under Metadata read and says it works with installation tokens. The endpoint's own text says the caller must have write, maintain or admin access to the repo; an App with Contents write is likely enough, but that is not stated for Apps. Whether the owner of a personal repo appears in the list is also not stated. | `GET /repos/{repo}/collaborators?per_page=100`. Pass only if the list is non-empty and every login is the owner or the app's bot login. A 403, any other error, an empty list, a full page of 100, or a missing login: card (unknown or fail, with the reason). |
| Can the app see Actions secrets? (§10.4) | **No.** "List repository secrets", "List repository variables" and the environment secrets endpoints need the Secrets, Variables or Environments permission, which the app doesn't have. | Not called. Whether a repo has secrets stays unknown. |
| Can the app list workflows or their triggers? | **Not through the Actions API**: "List repository workflows" needs Actions read. **Yes through the files**: "Get repository content" with Contents read returns the `.github/workflows` folder (404 when it doesn't exist). | Reads `.github/workflows` on the default branch with the read token, and checks the pushed head's tree in the mirror. A 404 there and nothing in the tree: no workflow files. Any workflow file, or any other answer: card, "has Actions workflows; whether they get secrets is unknown". |
| Does a workflow on `push` or `pull_request` get the repo's secrets for a same-repo branch? | **Unknown from the docs read.** The docs say secrets are not passed to runs triggered from forks (apart from `GITHUB_TOKEN`); for a branch in the same repo they are implied to be available but not stated in what was read. Which copy of the workflow file a `push` run uses (the pushed commit's) is also not stated there. | Treated as "yes, it could": a repo with any workflow file keeps the card. |
| Can the app see CI wired up outside repo files (another App such as Vercel or Netlify, a webhook, deploy keys, invitations)? | **No.** Webhooks need Webhooks read, deploy keys and invitations need Administration read; there is no documented way for an App to list other Apps installed on a repo. | **Unknown, and not checked.** See "Gaps" below. |

## Gaps the code can't close

1. **CI outside repo files.** A repo connected to Vercel, Netlify, Render or another CI App, or
   with a webhook to one, may build every pushed branch with its own secrets. None of that shows
   in the repo's files, and the app can't list it. R3's file checks (`vercel.json`,
   `netlify.toml`, `render.yaml` and the rest) catch only the file-configured part.
   Suggested correction for §10.4: name this case, and either (a) Adam lists the repos with such
   an App and they go in a "keeps the card" setting, or (b) the app gets Webhooks read so at least
   webhooks show. Not built here; noted for Adam.
2. **gitleaks for repos outside project mode.** R3 keeps level 2's "gitleaks clean". The only
   scan records are the project runner's (`state.json` `cleanHead`, or a job record whose
   `gitleaks.ran` is true with no findings for that branch and head). A plain `~/work/<repo>`
   folder with no project has no scan source, so its pushes keep the card. Suggested
   correction: say so in R3, or add a scan step to the push itself (a separate change).
3. **Collaborators.** Until the install test shows the list works with the app's token and
   includes Adam, every push keeps the card on R3.2. If GitHub answers 403, §10.4's fallback
   applies: Adam widens the app's permission (or decides otherwise), on a separate yes.

## Steps for the install test (Adam's, later)

Run on the PC after the plugin is installed, with `privatePush` still `false`:

1. Ask Jorah to push a `jorah/<task>` branch on a private repo with no workflows. Expected: the
   card shows, and its text lists the R3 reasons, for example "collaborators: unknown (GitHub
   said 403)" or "collaborators: pass".
2. If the collaborators line says unknown or fail, the live answer to R3.2 is known: write it
   here, replacing "Unknown" in the table.
3. Only when every line passes on a test repo, set `privatePush: true` (a config change, on
   Adam's yes) and repeat: no card, one new line in `cardless.jsonl`.

## Sources

GitHub docs, read 2026-12-02 (some permission rows came from a summary of a long page; marked
"confirm" until the install test):

- Permissions required for GitHub Apps (confirm):
  https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps
- List repository collaborators:
  https://docs.github.com/en/rest/collaborators/collaborators#list-repository-collaborators
- Get a repository: https://docs.github.com/en/rest/repos/repos#get-a-repository
- List repository secrets: https://docs.github.com/en/rest/actions/secrets#list-repository-secrets
- List repository variables:
  https://docs.github.com/en/rest/actions/variables#list-repository-variables
- List repository workflows:
  https://docs.github.com/en/rest/actions/workflows#list-repository-workflows
- Get repository content: https://docs.github.com/en/rest/repos/contents#get-repository-content
- List repository invitations (confirm):
  https://docs.github.com/en/rest/collaborators/invitations#list-repository-invitations
- List deploy keys (confirm): https://docs.github.com/en/rest/deploy-keys/deploy-keys#list-deploy-keys
- List repository webhooks (confirm):
  https://docs.github.com/en/rest/repos/webhooks#list-repository-webhooks
- Events that trigger workflows:
  https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
- Using secrets in GitHub Actions:
  https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets

This repo:

- `docs/runbooks/jorah-on-pc.md:357`: the app's permissions.
- `docs/plan/11-project-mode.md` §6: no `workflows` permission, GitHub refusal inferred.
- `plugins/jorah-github/github.js`: `WRITE`, `READ`, `checkRules`, `PLACEHOLDERS`.
