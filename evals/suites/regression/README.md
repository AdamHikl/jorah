# Regression suite (private)

This folder holds no cases. The runner loads the `regression` suite from the private case store,
`~/.jorah-private/evals/cases/` (override: `JORAH_EVAL_PRIVATE_CASES`), never from git.

Cases come from Adam's corrections through `evals/runner/from_correction.py`. Each starts with
`needs_adam_yes: true` and a placeholder prompt; the runner skips it and reports it as waiting
until a build session, on Adam's yes for that case, puts the real snippet in and writes its grader
into the grader store (`<store>/regression/<case>/`, then rebuilds `MANIFEST.sha256`).

Case shape is the same as the public suites: `prompt.md`, `case.yaml` (schema 1.1), `files/`.
