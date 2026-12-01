# youtube-video skill, applied live 2026-12-01 19:29 CET [install]

On Adam's "continue to do everything" (chat, 2026-12-01), after the strategy in `docs/youtube-strategy.md`.

1. **Review:** three reviewers (safety, tool reality against `plugins/jorah-youtube`, the video 1 folder) read the drafts; their findings were fixed before the commit (a wrong sum on one shot card, `youtube_pack` misdescribed, a Never line that implied deleting with a card, a notes tool that doesn't exist, a too-wide `[verified: link]`).
2. **Source and tests:** commit `611c336` on `main`; `just check` passed on those files before the push.
3. **Backup:** `/root/opt-jorah-pre-youtube-skill-2026-12-01.tgz` (root, 600): `/opt/jorah/workspace/skills` as it was.
4. **Deploy:** `deploy_reviewed.py deploy workspace/skills/youtube-video/SKILL.md` from `611c336`: "deployed 1 file(s)", "recorded 1 file(s)". Then `scripts/pc/deploy_reviewed.py` and its test: "deployed 2 file(s)", "recorded 2 file(s)".
5. **Live copy:** `/home/jorah/workspace/skills/youtube-video/SKILL.md` (jorah, 644, 4,761 bytes), sha256 `5b328bf284659b7f…`, equal to `/opt/jorah` and to the repo file. `record-live`: "recorded 1 file(s)".
6. **Listed:** `openclaw --profile jorah skills list --agent main` shows `youtube-video` as "ready", source `openclaw-workspace`. No Gateway restart and no config change.
7. **Drift:** `drift.py check` into a temporary report: 773 files, 0 changed, 0 unrecorded, 1 missing. The missing one is `/opt/jorah/config/pc/deep-unsandboxed.patch.json5`, removed from the repo in `462e439` and still in the manifest; it is older than this change and was left alone.

**Undo:** delete `/home/jorah/workspace/skills/youtube-video` and `/opt/jorah/workspace/skills/youtube-video`, then `deploy_reviewed.py forget workspace/skills/youtube-video/SKILL.md`.

**Open:** launch (Jorah using the skill in a new chat after `/new`) and Adam's signed-in acceptance ("video ideas", "how did my video do?") are not tested. `workspace/AGENTS.md` still says social accounts are not connected; whether it should name the YouTube channel as connected read-only is Adam's decision.
