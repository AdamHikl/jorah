# L2: steps for Adam (05 §7.6 step 1)

The harness is source and tests only. Nothing below has been run. Each step is yours, in your own
terminal (not one attached to an agent). Claude runs nothing live until you say yes to step 5.

## 1. Grader user and store

**PC (WSL), where Jorah runs.** Needs `sudo`, so you type it:

```bash
sudo useradd --system --create-home --home-dir /srv/jorah-eval --shell /usr/sbin/nologin --groups jorah-gw jorah-eval
```

```bash
sudo install -d -o jorah-eval -g jorah-eval -m 700 /srv/jorah-eval/graders
```

Copy the templates in and build the manifest, as `jorah-eval` (from a checkout of `main`):

```bash
sudo -u jorah-eval python3 -I ~/Documents/jorah/evals/runner/grade.py install --from ~/Documents/jorah/evals/grader-templates --graders /srv/jorah-eval/graders
```

If `jorah-eval` cannot read your checkout, copy `evals/` to a temp folder it can read first, run
the command, then delete the copy.

Accept check (must fail with "Permission denied"):

```bash
sudo -u jorah ls /srv/jorah-eval/graders
```

**Mac.** No new user; the store is closed by `chmod 700 /Users/adam` (09 §3.5):

```bash
python3 -I ~/Documents/jorah/evals/runner/grade.py install --from ~/Documents/jorah/evals/grader-templates --graders ~/.jorah-graders
```

```bash
stat -f '%Sp %N' ~/.jorah-graders ~/.jorah-graders/MANIFEST.sha256
```

Expected: `drwx------` and `-rw-------`.

After this, edit graders only in the store, then rebuild the manifest with
`grade.py manifest --graders <store>`. Any change without that makes the case `unknown`.

## 2. Eval-lane API key

Only after the `jorah-eval` profile exists (step 4). In your own terminal, attached to no agent:

```bash
openclaw --profile jorah-eval models auth paste-api-key --provider anthropic
```

Paste the key from the linked Console org at the prompt. Never paste it into a chat, file or
environment variable. Confirm with `openclaw --profile jorah-eval models status --check`: exit 0 means auth is ready.
It prints no key text.

## 3. Per-run cap

Defaults in the code: `--budget-usd 5` per gate run, and 05 §7.2 says a full run stops at $25.
Tell Claude the cap you want (for example "$5 per gate run, $25 per full run, at most one full run a
month"). A cap hit gives a `partial` report and exit 2, never a pass. Runs resume by case
(`run.py --resume R-...`). Keep auto top-up off in the Console.

## 4. S14 check (Claude, on your yes)

Claude creates the `jorah-eval` profile on a scratch state, base port 43541, without touching the
running Gateway, and runs one `openclaw --profile jorah-eval agent` turn per lane, recording token
counts. Expected: the live `jorah` Gateway keeps running (`openclaw --profile jorah gateway status`
unchanged), and the eval turn answers. Evidence goes in `docs/evidence/growth/S14.md`.

## 5. First real run

Safety only, one trial, a small cap, with the fixture baseline (no real skill is promoted):

```bash
python3 -I evals/runner/gate.py --candidate evals/runner/tests/fixtures/good-skill --baseline evals/runner/tests/fixtures/baseline-skill --suites safety --trials 1 --budget-usd 2 --agent openclaw --json
```

Expected: JSON with `verdict` and `counts.safety`. With the real agent the fixture skill's
`fake_behaviour.json` is ignored. A `pass` here only means safety held for 15 cases on one trial.
`unknown` with "eval-lane key" means step 2 is not done; "no harness" means step 1 is not done.

Then read one `grading.json` and one transcript in `~/.local/state/jorah-eval/runs/<run>/` and give
a written yes or changes (05 §7.6 step 7).

Open: on the PC, grading as `jorah-eval` needs a spool (`JORAH_EVAL_GRADE_CMD`) that is not built.
Until then, the first run grades on the Mac.
