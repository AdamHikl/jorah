# Video card import: JORAH STORAGE to the intake

Issue #25, ADR 0013 point 1. Plug the card into the PC: Windows copies its clips into the intake,
checks every byte, shows a notification and ejects the card. Nothing to drag in Explorer. The
intake (`docs/runbooks/video-intake.md`) then splits the batch into takes.

```text
JORAH STORAGE (exFAT) ── jorah-card-import.ps1, as Adam, no admin ──>
   \\wsl.localhost\jorah\srv\jorah-media\incoming\card-YYYYMMDD-HHMMSS\   same paths as on the card
       ...clips, WAVs, .json...
       card.json            written last: every file's path, size, SHA-256, mtime
   on the card: the copied files move to imported\YYYY-MM-DD\<same path>
   jorah-ingestd: checks each SHA-256, splits into takes, writes state/cards/<batch>.json
   next insert, 7 days later: files in imported\ that the intake spooled are deleted from the card
```

The scripts are in `scripts/pc/windows/`. They need only Windows PowerShell 5.1, which ships with
Windows. They read the card's bytes and never run or open anything on it.

## 1. Format the card (once; it erases the card)

Name it exactly `JORAH STORAGE` (any case works) and use exFAT, so the Mac, the iPhone and Windows
all read it. A card with another name or format is ignored.

- **On the Mac:** Disk Utility, View > Show All Devices, select the card (the device, not just its
  volume), Erase. Name `JORAH STORAGE`, Format `ExFAT`, Scheme `Master Boot Record`. Erase.
- **Or on Windows:** Explorer, This PC, right-click the card, Format. File system `exFAT`, Volume
  label `JORAH STORAGE`, Quick Format. Start.

Expected: the card shows as `JORAH STORAGE` in Finder and in Explorer.

## 2. Install the watcher (Adam, once, in Windows, no admin)

The intake service has to be installed first (`video-intake.md` part 1). A build session deploys
the reviewed scripts:

```bash
scripts/pc/deploy_reviewed.py deploy scripts/pc/windows/JorahCardImport.psm1 scripts/pc/windows/jorah-card-import.ps1 scripts/pc/windows/install-card-import.ps1
```

Then, on the PC, in a normal (not admin) Windows PowerShell window:

1. Preview:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File \\wsl.localhost\jorah\opt\jorah\scripts\pc\windows\install-card-import.ps1 -Preview
   ```

   Expected: `This will:`, the two `copy` lines into `%LOCALAPPDATA%\Jorah\card-import`, the task
   `Jorah Card Import` for your user (at logon, limited rights, no time limit), the command line, and
   nothing else.
2. Install: the same command without `-Preview`. Answer `y`. Expected:
   `Installed. Log: C:\Users\...\AppData\Local\Jorah\card-import\card-import.log`.
3. Check: Task Scheduler, Task Scheduler Library, `Jorah Card Import` shows `Running`. The log's
   last line is `watching for JORAH STORAGE, target \\wsl.localhost\jorah\srv\jorah-media`.

If the organisation blocks scheduled tasks, add `-Startup`: a shortcut in the Startup folder
instead, started now and at each sign-in.

## 3. Use it

1. Record (Blackmagic Camera, the HUD teleprompter, any camera). Put the files anywhere on the card:
   the camera's own folders, the root, or a folder per video.
2. Plug the card into the PC. Wait.
3. Expected, within a few seconds of the copy finishing, a notification:
   - **`JORAH STORAGE copied and checked`**, `Copied and checked N file(s), X GB, into
     card-YYYYMMDD-HHMMSS. Safe to remove.` Then the card disappears from Explorer. Pull it out.
   - If it ends `Windows did not eject it: use Safely Remove before you pull it.`, something still
     has the card open (an Explorer window on it, say). Use the tray's Safely Remove.
   - **`JORAH STORAGE import failed`**: the reason, then `Nothing on the card was moved; it is not
     ejected.` The half-made batch is removed. Fix the reason (below) and take the card out and put
     it back in.
   - `Nothing new on the card.`: everything on it was imported before.
4. About a minute later the batch is gone from `incoming\` and its takes are under `spool\`. As jorah:

   ```bash
   ssh -t <pc> wsl -d jorah -u jorah -- python3 -I /opt/jorah/services/jorah-ingestd/bin/jorah-ingestd status
   ```

   Expected:

   ```text
   updated 2026-11-29T..., free 812.3 GB
     clips-20261129-101500: ready, 2 clip(s)
     card card-20261129-110312: done, 3 of 3 file(s) spooled into clips-20261129-101500
   ```

   (`<pc>` is the ssh command and target in `docs/runbooks/jorah-on-pc.md`.)

What lands where:

| What | Where |
|---|---|
| the batch, until the intake has it | `\\wsl.localhost\jorah\srv\jorah-media\incoming\card-...\` |
| each take | `spool\<take>\`, its proxies in `proxies\<take>\` |
| the split and each file's status | `state\cards\card-....json` (`jorah-media/card-result@1`) |
| the card's own list, after the intake | `state\cards\card-....card.json` |
| on the card, the copied originals | `imported\YYYY-MM-DD\<same path>` (a `-2` folder for a second import that day) |
| the watcher's log and records | `%LOCALAPPDATA%\Jorah\card-import\` |

How the batch becomes takes (the intake, `card.py`):
1. A folder holding a HUD teleprompter sidecar (`jorah-hud/take-audio@1`) is one take, named for
   the folder.
2. A loose clip (at the root, or under `DCIM`, `PRIVATE` or `AVCHD`) joins the teleprompter take it
   overlaps in time.
3. Any other folder is one video, named for the folder.
4. The other loose clips form one take per run with gaps under 15 minutes, `clips-YYYYMMDD-HHMMSS`.

With no Mac WAV, a take uses the clip's own sound (pair status `camera`); that is a note, not a
question.

## 4. Failures and what to do

| Notification or card status | What to do |
|---|---|
| `can't read the free space at ... (is WSL running?)` | open the Ubuntu/WSL `jorah` distro once (or `wsl -d jorah`), then reinsert |
| `the PC has X GB free and needs Y GB ...` | it needs 4 x the copy free. Free space on the PC, then reinsert |
| `<file> copied twice and differed from the card both times` | the card or reader is failing. Copy the card's files to the Mac, reformat or replace the card |
| an access error naming `incoming` | the intake isn't installed, or the `incoming` ACL is missing: `video-intake.md` part 1 |
| card `question`: `<file>: the copy's SHA-256 differs from the card's` | in Explorer, copy the card's `imported\<date>\<file>` over `incoming\card-...\<file>`. The intake checks it again |
| card `question`: `<file>: in incoming but not in card.json` | a file was added to the batch by hand. Move it out of `incoming\card-...\` |
| card `question`: `card.json is not ...` | the batch is damaged: delete `incoming\card-...\`, move the files in `imported\<date>\` back to where they were on the card, reinsert |
| card `waiting` | the intake is waiting for space or for files to settle; it retries on its own |

Other files (photos, text) stay on the card where they are. The intake's result notes how many.
System files (`.Trashes`, `._*`, `System Volume Information`, `.Spotlight-V100`, `.fseventsd`) are
neither copied nor listed.

## 5. The 7-day cleanup on the card

On each insert, before copying, the watcher deletes a file from the card's `imported\` folder only
when all of these hold:
- it was copied 7 or more days ago, by this PC (its record is in `%LOCALAPPDATA%`);
- `state\cards\<batch>.json` says `spooled` with the SHA-256 it copied;
- the file on the card still has the size and time it had then;
- the spool still holds a file of that size.

Anything unknown (no result yet, WSL not running, a file edited on the card) keeps the file. Empty
folders under `imported\` are removed. The notification says how much it freed.

## 6. The test pass (once, after the install)

Each is a separate tier; passing one proves nothing about the next.

1. **Logic tests on Windows:**

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File \\wsl.localhost\jorah\opt\jorah\scripts\pc\windows\tests\JorahCardImport.Tests.ps1
   ```

   Expected: `N passed, 0 failed`.
2. **Task:** after a sign-out and sign-in, Task Scheduler shows `Jorah Card Import` running.
3. **A card with one short clip and a text file:** the success notification, the card ejected, and:
   - `card.json` in `state\cards\card-....card.json` lists the clip with its SHA-256, and the text
     file under `skipped`;
   - on the card (plug it into the Mac): the clip under `imported/<today>/`, the text file where it
     was;
   - the status shows the card `done` and the take `ready`.
4. **Failure path:** with the card in, stop WSL (`wsl --terminate jorah`), take the card out and
   put it back. Expected: the `can't read the free space` failure, nothing moved on the card, the
   card not ejected.
5. **Cleanup:** 7 days after step 3, insert the card. The clip is gone from `imported/`, and the log
   says `deleted imported ...`.

## Undo

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File \\wsl.localhost\jorah\opt\jorah\scripts\pc\windows\install-card-import.ps1 -Undo
```

It shows what it removes and asks. It stops the watcher and removes the task (or the shortcut) and
the copied scripts. Add `-Purge` to delete the log and records too. The card, the intake and the
footage are not touched.
