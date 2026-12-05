# #38 data-boundary report: sample runs, 2026-12-05

Tier reached: source and tests. Nothing was read from any OpenClaw profile.

- `repo-only.md`: `just boundaries`. Boundaries from `config/boundaries.json`, every status "not checked".
- `fixture-scratch.md`: `just boundaries --values tests/fixtures/boundaries/scratch.json`, a made-up
  scratch config (not the live one): Google on a load path but not allowed (installed-off), phone
  disabled, YouTube and sites source-only, so the M3 gate line reads "no private connector live".
- `fixture-unreadable.md`: every read fails; each row is unknown, none is local, gate line unknown.

Open: the run against `jorah-dev`, then against the live `jorah` profile (Adam's yes).
