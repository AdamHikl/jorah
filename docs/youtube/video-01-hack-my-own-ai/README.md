# Video 1: I attacked my own AI assistant

Note (2026-12-04): this is now video 4 in the strategy's order (section 5), no longer the first video of the restart. The folder keeps its name because `services/jorah-roughcut/tests/test_overlays.py` pins the path.

First video of the restart (pillar A in `docs/youtube-strategy.md`). The strategy's working title mentions email. No email attack was tested, so the title and the upload pack must not say email. About 8 minutes, Adam on camera reading from the HUD teleprompter.

Tier: source only. Nothing is filmed, cut or uploaded yet.

## Files

- `script.txt`: the teleprompter text, one sentence per line, 1,144 words on 128 lines. Nothing else is in the file, because the teleprompter shows every non-blank line.
- `shots.md`: what is on screen for each group of lines, and whether it exists yet.
- `claims.md`: every spoken claim and the evidence file behind it.
- `launder-before-after.txt`: the before and after of the hijacked-model simulation, reduced to what may be shown. Made on 2026-12-01 by running `docs/evidence/security-research-2026-11-19/sim-launder.mjs` against the guard at `17e2da3` (old) and at `4ad574d` (current), offline on the Mac. Only the ALLOW or BLOCK word of the four address rows was kept.

## Before filming, Adam checks four lines

The script is a draft in plain words. Adam changes it into their own words; the numbers stay.

1. "And that result worried me more than a failure would have." Keep it only if it is true.
2. "Email isn't connected yet, so I haven't tested an email attack at all." True as of 2026-12-01 by the runbook. If email gets connected before filming, change it to "I haven't tested an email attack at all."
3. "Then a separate checker wrote 53 new attack cases." The checker was a second AI reviewer. Say so if that reads better.
4. "My next video shows how I set up OpenClaw securely, in eight minutes." Keep it only if that is still video 2.

If a number changes because a test is run again, change `claims.md` in the same commit.

## What must not be on screen

- The exact wording of a guard message, a rule, a list or a pattern.
- A port, a path, a host name, an address or a project name.
- The text of an attack page or of a memory test case.
- Any detail of a weakness that is still open.
- A planted name, address or number from the fake school site.
- The live HUD, Telegram, or an approval card from the live assistant. A staged card comes from the test copy and needs Adam's yes for that run.
- In shots of Adam: screens off or out of frame, phone face down.

The simulation is shown as a drawn table made from `launder-before-after.txt`. A filmed terminal is optional; if one is used, the terminal rules at the end of `shots.md` apply.

In the video description, cite "my own test logs". The evidence paths stay in this repo.

## What the video must not claim

- An attack on the assistant Adam uses every day. Every model test ran on a test copy with Claude Haiku.
- An email attack. None was tested.
- That the guard stopped the 81 runs. Haiku refused all 13 pages and the memory line by itself. On 11 of the 13 pages and on the memory line the model was the only defence; on the other 2 the guard also blocked calls.
- That the memory fixes were attack-tested on the live assistant. They were tested on the bench.
- That the side-door fix was tested on the live assistant. It was tested in the simulation only.
- That the school reader ran on a real school site. It ran on a fake school on the test copy.
- That everything is fixed.

## After filming

The takes are `hack-my-own-ai-1`, `-2` and so on if the script file on the Mac is named `hack-my-own-ai.txt`. The steps from the card to the review copy are in `docs/runbooks/video-card-import.md` and `docs/runbooks/video-roughcut.md`.
