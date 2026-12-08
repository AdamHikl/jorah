# L4: steps for Adam (preview, nothing done yet)

Each step needs its own yes. Order matters where marked. Commands run on the Mac in
`~/Documents/jorah` (after `git pull --ff-only`) unless the step says PC. "PC shell" means:

```bash
ssh -i ~/.ssh/jorah-pc-setup -o IdentitiesOnly=yes adamh@100.115.240.14
```

then `wsl -d jorah -u jorah` (as jorah) or `wsl -d jorah -u root` (as root).

## 1. Install the snapshot tool and the drift update (no config change)

1. Deploy both reviewed files to `/opt/jorah`:

   ```bash
   python3 scripts/pc/deploy_reviewed.py deploy scripts/pc/learning_snapshot.py services/jorah-watchdog/drift.py
   ```

   Expected: both files recorded; no "refused".
2. PC shell as jorah, a first snapshot (also proves the tool runs there):

   ```bash
   python3 -I /opt/jorah/scripts/pc/learning_snapshot.py take --reason "L4 install check" --json
   ```

   Expected: `{"v": 1, "id": "S-2026…Z", "files": N}` with N >= 2 (MEMORY.md plus the workshop
   skill files). `ls -ld ~/.jorah-brain ~/.jorah-brain/snapshots` shows `drwx------`.
3. Dry-run a restore of it (writes nothing):

   ```bash
   python3 -I /opt/jorah/scripts/pc/learning_snapshot.py restore S-… --dry-run --json
   ```

   Expected: `"dry_run": true`, `restored` and `removed` empty, `unchanged` = N.
4. PC shell as root, one drift run:

   ```bash
   systemctl start jorah-drift.service && python3 -c 'import json;r=json.load(open("/var/lib/jorah-drift/report.json"));print(r.get("applied"),len(r.get("learned",[])),len(r.get("learned_drift",[])))'
   ```

   Expected: `missing 0 N`, where N is the number of workshop skill folders (today 1,
   `claude-code-git-task`): with no `applied.jsonl` yet, every learned file that exists is
   "no applied row". That alarm is correct until L3's promoter writes rows; see tests.md, contract
   question 2. If you want it quiet sooner, that is a contract decision, not an L4 change.

Undo: `deploy_reviewed.py deploy` the previous commit's `drift.py`; delete
`/opt/jorah/scripts/pc/learning_snapshot.py` and `deploy_reviewed.py forget scripts/pc/learning_snapshot.py`.

## 2. Decide `dreaming-safe` (before step 4)

**Decided 2026-12-08:** Adam keeps Dreaming on ("turn it on and fix it for voice"). Skip this step
and follow `dreaming-voice-2026-12-08.md` (guard inbox rename, rules, `dreaming-voice-safe.patch.json5`).

Read `docs/evidence/learning/L4/dreaming.md`, section "dreaming-safe, made concrete". L4 recommends
**(a) Dreaming off** until voice has its own session key.

If yes to (a):

```bash
ssh -i ~/.ssh/jorah-pc-setup -o IdentitiesOnly=yes adamh@100.115.240.14 'wsl -d jorah -u jorah -- bash -lc "openclaw --profile jorah config patch --file /opt/jorah/config/pc/dreaming-safe.patch.json5 --dry-run"'
```

(after `deploy_reviewed.py deploy config/pc/dreaming-safe.patch.json5`). Expected: "Dry run
successful", one update. Then the same without `--dry-run`, then restart the Gateway as usual.
Check: `openclaw --profile jorah cron list --all` shows "Memory Dreaming Promotion" disabled or gone.
Undo: `config set plugins.entries.memory-core.config.dreaming.enabled true`, restart.

## 3. MEMORY.md

Already done: `/home/jorah/workspace/MEMORY.md` exists since 2026-12-01 (created from the template
with one seed line, runbook `jorah-on-pc.md`). Nothing to do. If it is ever lost: copy
`/opt/jorah/workspace/templates/MEMORY.md` to `/home/jorah/workspace/MEMORY.md` (owner jorah, mode
600), remove its comment block, add the seed facts you keep. It is never recorded in the drift
manifest.

## 4. Fix recall: local embeddings (option 1)

Needs: your yes for the plugin install, and **run C on real memory first**
(`docs/evidence/memory-embeddings-2026-12-01/README.md`). Order:

1. Run C on jorah-dev with a copy of the real memory (separate yes; the eval README has the steps).
2. PC shell as jorah, back up config:
   `cp -p ~/.openclaw-jorah/openclaw.json ~/.openclaw-jorah/openclaw.json.pre-embeddings && sha256sum ~/.openclaw-jorah/openclaw.json.pre-embeddings`
3. Install the plugin at the version already vetted (released 2026-11-19, over 7 days old):
   `openclaw --profile jorah plugins install @openclaw/llama-cpp-provider@2026.11.6`
4. Copy the llama.cpp server and preset from jorah-dev (no download; the GGUF is already in the
   live profile):

   ```bash
   mkdir -p ~/.openclaw-jorah/tools/llama.cpp && cp -a ~/.openclaw-jorah-dev/tools/llama.cpp/b10809 ~/.openclaw-jorah/tools/llama.cpp/ && sed 's#/\.openclaw-jorah-dev/#/.openclaw-jorah/#g' ~/.openclaw-jorah-dev/tools/llama.cpp/models-embed.ini > ~/.openclaw-jorah/tools/llama.cpp/models-embed.ini && grep -c jorah-dev ~/.openclaw-jorah/tools/llama.cpp/models-embed.ini
   ```

   Expected last output: `0`.
5. Re-read `openclaw --profile jorah config get plugins.allow`. If it is not the 18 entries in
   `config/pc/memory-embeddings-local.patch.json5`, stop and have a build session rebuild the array.
6. Deploy and dry-run the patch:
   `deploy_reviewed.py deploy config/pc/memory-embeddings-local.patch.json5`, then
   `openclaw --profile jorah config patch --file /opt/jorah/config/pc/memory-embeddings-local.patch.json5 --dry-run`.
   Expected: "Dry run successful", updates under `plugins.allow`, `plugins.entries.llama-cpp`,
   `models.providers.llama-cpp`, `memory.search`.
7. Apply (same command without `--dry-run`), restart the Gateway.
8. Check with the Gateway stopped (these commands need it stopped):
   `openclaw --profile jorah memory status --deep --agent main`. Expected: provider `local`, vector
   available, searchMode `hybrid`, index complete, no fts fallback. Start the Gateway again.
9. `ss -ltnp | grep 4319` shows only `127.0.0.1:43195` (and ephemeral model ports on 127.0.0.1).

Undo: stop the Gateway, `cp -p openclaw.json.pre-embeddings openclaw.json` (check the sha256),
start it. The plugin can stay installed and disabled.

## 5. Make Jorah search (option 4, not an L4 file)

For whoever owns `workspace/AGENTS.md`: one line telling Jorah to call `memory_search` with a short
phrase before answering about Adam's past, preferences or projects. Without searches there are no
recalls, whatever the index.

## 6. Two weeks later: check promotion (Gateway stopped)

```bash
openclaw --profile jorah memory promote-explain <selector> --json
```

on two or three candidates named in the newest `memory/dreaming/deep/` or `DREAMS.md` Deep Sleep
section. Expected: recall counts above 0 and rising. If candidates sit just under the gates, consider
`config/pc/dreaming-thresholds.patch.json5` (option 2; its header has dry run, expected result and
undo). Do not use `openclaw memory search` to test: it records recalls.
