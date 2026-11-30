# HUD CPU use: orb removed, timers only when needed (2026-11-30)

Adam's power manager agent reported that the Mac HUD "redraws its SwiftUI view nonstop
and uses 34–57% CPU, which also keeps WindowServer busy".

## Cause

- The orb (`OrbView`) redrew 60 times a second in every state, whether the window was
  visible or not, with a `Canvas` of about 600 path points plus a blurred glow
  (`.shadow` filter) that `Canvas` draws on the CPU.
- Two timers redrew the window for changes that happen at a known moment: the state label
  every 0.5 s (only to notice "REPLYING" ending 1.5 s after the last reply text) and the PC
  panel every 1 s (only to hide a reading once it is 10 s old). Each redraw lays out the
  whole HUD window again.

## Change

- The orb is removed (Adam, 2026-11-30: "you can remove the orb if it helps even more").
  The state label and subtitle stay where it was. Click-to-interrupt is not lost: the voice
  bar already has a "Cut off" button while Jorah speaks. The voice level that only fed the
  orb is no longer copied into the model on every audio buffer; the session mic-level log is
  unchanged.
- The state label and the PC panel use `TimelineView(.explicit(...))`. They redraw when the
  model changes and once more at the moment the time-based change happens, instead of on a
  fixed timer.

## Measurements

Release builds (`just mac-hud`), demo mode (`JORAH_HUD_DEMO=1`: made-up data, no Gateway
link), window open and on screen (1440×891), 10 s settle, on Adam's Mac.

Exact average CPU, from the process's CPU time (`ps -o time`) over 60 s:

| Build | JorahHUD CPU |
| --- | --- |
| Before (main at 9f7669e, orb at 60 fps) | 42.5% |
| After (this change) | 5.4% |
| After, rebased onto bfc6ce8 (#37 rooms) | 5.9% |

What still runs in the demo: the top-bar clock (every 1 s), the Health panel's "Last tick"
(every 5 s) and the demo's approval-card countdowns (every 0.5 s each, only while a card is
shown). Real use with no card showing was not measured: it needs a Gateway link.

`top` (5 s samples over 60 s) gave 40.8% and 39.2% for the old build, in line with the
above. For the new build it gave 0.0% in every sample, which the CPU-time method shows is
wrong, so those `top` numbers are not used.

WindowServer, per `top`: with no HUD open it ranged from 22.9% to 34.3% between runs, so
the HUD's share cannot be stated exactly. With the old HUD open it was 9.5 and 3.5 points
above the no-HUD runs measured shortly before it.

## Open

- Install: `just mac-hud-install`, then quit and reopen the HUD (Adam's yes).
- Signed-in use with a live Gateway link: not measured.
