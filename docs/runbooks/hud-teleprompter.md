# HUD teleprompter (issue #35, ADR 0013 point 2a)

The HUD has a teleprompter window that scrolls the video's script and records the Mac's external
mic for each take. The sound and its sidecar stay on this Mac, and go onto the JORAH STORAGE card
when it is in (below), until they reach the PC,
where the intake (#25, `video-intake.md`) pairs them with the iPhone clips. Studio mode (#30) is a mode
of the main HUD window (◧ STUDIO in the top bar); the teleprompter stays its own window, so it can
sit next to the lens and be mirrored. Later, Studio will send takes over the tailnet; that endpoint is a config change and is
previewed for Adam's yes first.

## What it writes

One folder per take, in `~/Movies/Jorah Takes/`:

```text
~/Movies/Jorah Takes/openclaw-security-1/
  openclaw-security-1.wav    48 kHz, 24-bit PCM, mono
  openclaw-security-1.json   the sidecar, jorah-hud/take-audio@1
```

- The project name comes from the script's file name (`OpenClaw Security.md` gives
  `openclaw-security`). Take numbers count up from the folders already there.
- The sidecar has exactly the keys the intake reads: `schema`, `audio_file`, `start_time` (the
  first sample, Mac clock, with the time zone), `device`, `sample_rate`, `take`, and
  `lines[{line, t}]`, where `t` is seconds from the WAV's start when that line reached the reading
  marker. A line counts again when Adam steps back to it. It never holds the script's words.
- The WAV header is rewritten every second, so a take cut short, or a HUD that quits, still leaves
  a playable file. Quitting the HUD stops the take and writes the sidecar.

## Copying takes to the JORAH STORAGE card

Adam's answer 5a of 2026-11-29: takes also go onto the SD card named JORAH STORAGE, so the PC imports
them with the iPhone clips.

- Recording always goes to `~/Movies/Jorah Takes/` first. After Stop take writes the sidecar, if a
  volume named JORAH STORAGE (any case) is mounted, the take folder is copied to
  `/Volumes/JORAH STORAGE/Jorah Takes/<take>/`. Each file is written under a hidden `.partial` name,
  its size and SHA-256 are checked against the Mac's, and only then is it renamed. The message line
  says "<take> copied to the card." or why not.
- The folder is copied as it is; the sidecar schema does not change. The PC intake finds the take
  by its sidecar anywhere on the card.
- A file already on the card with the same content is kept. One with different content stops that
  take's copy, and nothing on the card is overwritten.
- Without the card, nothing is said. When the card is in and some takes are not on it,
  **Copy takes to card (N)** appears in the control bar and copies them.
- What was copied is remembered in `~/Movies/Jorah Takes/.copied-to-card.json` (names, sizes and
  SHA-256 per take, not on the card, because the PC intake moves what it imports). A take whose
  files change afterwards counts as not copied. The Mac copy is never deleted.
- **Permission:** the HUD is not sandboxed (it has no entitlements), but macOS still guards
  removable volumes. The first copy asks whether Jorah HUD may access files on a removable volume;
  the text says the teleprompter copies each finished take to the JORAH STORAGE card. Allow. If it
  was refused, the copy fails with a permission error: System Settings > Privacy & Security > Files
  and Folders > Jorah HUD > turn on Removable Volumes, then Copy takes to card.

## How it behaves

- **Script:** Choose script… takes a text or Markdown file. Each non-blank line is one line. The
  file stays where it is; the HUD remembers its path.
- **Per project** (remembered): the mic, the speed, the type size, mirroring and the screen.
- **Mic:** picked by its device ID. If that mic is not connected, Record take stops with its name.
  It never falls back to the built-in mic.
- **Keys:** space plays and pauses, ↑ back a line, ↓ on a line, R restart, + and − speed.
- **Mirror** flips only the script, for a beam-splitter glass. **Screen** fills the display you pick
  (the one nearest the iPhone's lens).
- **Meter:** green, amber above −6 dBFS. CLIPPING shows once a sample reaches −0.1 dBFS, and stays
  until clicked.
- **Wake word:** turned off while a take records and back on afterwards if it was on. Talk and the
  wake switch are refused during a take. A take does not start while a voice session is open.
- **Permission:** the HUD's existing Microphone permission. Its text now also says the teleprompter
  records the picked mic to a file on this Mac.

## Test steps for Adam, at the Mac

Each step is its own tier; one passing proves nothing about the next.

1. **Install** (replaces the installed HUD): `just mac-hud-install`, then quit the running HUD
   (menu bar hexagon > Quit Jorah HUD) and open Jorah HUD from Spotlight.
   Expected: the HUD opens linked as before.
2. **Open the teleprompter:** menu bar hexagon > Teleprompter… (or Window > Teleprompter…).
   Expected: a black window with a control bar, and "Choose a script" in the middle.
   Choose script… > a script file. Expected: its lines in large type, the first one white, under
   a thin cyan marker a third of the way down; the button shows the project name.
3. **Pick the mic:** connect the external mic, then Pick mic… > its name. Screen > the display
   nearest the lens, Mirror if you use the glass.
4. **Permission prompt:** Record take. If macOS asks for the microphone, the text ends "The
   teleprompter records the mic you pick to a file on this Mac for each video take." Allow.
   (If the HUD already had the permission, no prompt appears.) Expected: the button turns to Stop
   take, a level meter and a timer appear, and the menu bar menu shows "Recording a take". The wake
   switch in the HUD shows off.
5. **A 30 s take with the iPhone:** with the take recording, start Blackmagic Camera, clap once,
   press space and read for about 30 s, using ↑ once to step back. Stop the iPhone first, then
   Stop take. Expected: "openclaw-security-1 saved, 3x s." (your project's name); the wake switch
   is back on if it was on before.
6. **Where it landed:** Show take. Expected: Finder at `~/Movies/Jorah Takes/<project>-1/` with
   the `.wav` and the `.json`. The WAV plays in QuickTime with your voice. The JSON has your mic's
   name, `"sample_rate" : 48000`, a `start_time` ending `+01:00`, and one `{line, t}` per line you
   read, with the stepped-back line twice.
7. **To the PC:** copy the take folder onto the SD card next to the clip (or straight into the
   PC's `\\wsl.localhost\jorah\srv\jorah-media\incoming\`), and put the iPhone clip in the same
   folder, so one folder is one take. Then follow `video-intake.md` part 3. Expected: the take ends
   `ready`, with the pair `ok` and the sidecar as the WAV's start.
8. **Missing mic check:** unplug the mic, Record take. Expected: "<mic name> is not connected…
   The take did not start." and no new folder.
9. **Card copy:** put the SD card named JORAH STORAGE in the Mac, record a short take and Stop
   take. Expected, the first time: macOS asks about files on a removable volume, with the
   JORAH STORAGE text; Allow. Then the message reads "<take> saved, x s. <take> copied to the card."
   In Finder, `JORAH STORAGE/Jorah Takes/<take>/` holds the same `.wav` and `.json` as
   `~/Movies/Jorah Takes/<take>/`, with no `.partial` files, and the Mac copy is still there.
10. **Takes made without the card:** eject the card, record a take. Expected: only "<take> saved,
    x s.", no warning. Put the card back. Expected: "Copy takes to card (1)" appears; click it.
    Expected: "<take> copied to the card." and the button goes away.
11. Tell Jorah whether the speed and type size work from where you stand.
