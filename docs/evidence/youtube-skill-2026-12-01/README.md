# youtube-video skill, applied live 2026-12-01 19:29 CET [install]

On Adam's "continue to do everything" (chat, 2026-12-01), after the strategy in `docs/youtube-strategy.md`.

1. **Review:** three reviewers (safety, tool reality against `plugins/jorah-youtube`, the video 1 folder) read the drafts; their findings were fixed before the commit (a wrong sum on one shot card, `youtube_pack` misdescribed, a Never line that implied deleting with a card, a notes tool that doesn't exist, a too-wide `[verified: link]`).
2. **Source and tests:** commit `611c336` on `main`; `just check` passed on those files before the push.
3. **Backup:** `/root/opt-jorah-pre-youtube-skill-2026-12-01.tgz` (root, 600): `/opt/jorah/workspace/skills` as it was.
4. **Deploy:** `deploy_reviewed.py deploy workspace/skills/youtube-video/SKILL.md` from `611c336`: "deployed 1 file(s)", "recorded 1 file(s)". Then `scripts/pc/deploy_reviewed.py` and its test: "deployed 2 file(s)", "recorded 2 file(s)".
5. **Live copy:** `/home/jorah/workspace/skills/youtube-video/SKILL.md` (jorah, 644, 4,761 bytes), sha256 `5b328bf284659b7f…`, equal to `/opt/jorah` and to the repo file. `record-live`: "recorded 1 file(s)".
6. **Listed:** `openclaw --profile jorah skills list --agent main` shows `youtube-video` as "ready", source `openclaw-workspace`. No Gateway restart and no config change.
7. **Drift:** `drift.py check` into a temporary report: 773 files, 0 changed, 0 unrecorded, 1 missing. The missing one is `/opt/jorah/config/pc/deep-unsandboxed.patch.json5`, removed from the repo in `462e439` and still in the manifest; it is older than this change and was left alone.

8. **Second pass, same evening:** two more reviewers checked the deployed skill (19 statements) and the recording steps (16) against the source. Two skill lines were corrected (impressions and click-through rate also appear in the growth notes; the description limit is 5,000 bytes with the chapter list, without `<` or `>`) and the file was deployed again the same way from the commit that holds this line. The sizes and hash in step 5 are of the first deploy; the terminal showed the new ones equal on the PC, in `/opt/jorah` and in the repo.
9. **Card watcher, read only:** the Windows task `Jorah Card Import` is registered and `Ready`, has never run, and has no log yet; no desktop session was open on the PC, so it starts at Adam's next Windows sign-in. `jorah-ingestd` and `jorah-studiod` are active.
10. **Rules line, 2026-12-02 [install]:** on Adam's "Yes, change it" (chat), the "Connected today" line of `workspace/AGENTS.md` names YouTube as connected, read-only (`youtube_*`), and says "other social accounts" are not connected (commit `639de3c`; two reviewers, no blocker; `just check` passed). To stay under the size test the same line drops "for shell work" and "for coding in `~/work`", which the tools section still says. The live file was equal to the previous reviewed version before the change. Backup: `/home/jorah/workspace/AGENTS.md.pre-youtube-20261202`. `deploy`: "deployed 1 file(s)"; live copy (jorah, 644), sha256 `f9246e3e34114ba5…`, equal in `/opt/jorah`, live and the repo; `record-live`: "recorded 1 file(s)". Drift: 796 files, 0 changed, 0 unrecorded, the same 1 missing. No Gateway restart. Undo: copy the backup over the live file, revert the commit and deploy again.

**Undo:** delete `/home/jorah/workspace/skills/youtube-video` and `/opt/jorah/workspace/skills/youtube-video`, then `deploy_reviewed.py forget workspace/skills/youtube-video/SKILL.md`.

**Open:** launch (Jorah using the skill in a new chat after `/new`) and Adam's signed-in acceptance ("video ideas", "how did my video do?") are not tested. Whether a chat that was already open reads the new rules line without `/new` is not tested either.
