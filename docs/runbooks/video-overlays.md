# Writing `edit/overlays.json` (graphics over a rough cut)

Issue #28. For whoever edits a take: Jorah or Adam. The rough cut (`docs/runbooks/video-roughcut.md`)
reads `projects/<take>/edit/overlays.json` at `compile`, checks it, and turns each entry into a time
window in `edit/edl.json`. The render draws the cards with `jorah-graphics` and composites them onto
the 4K BT.709 master. No file, or `"overlays": []`, gives a plain cut, as before.

## The rules

- **No timestamps.** An overlay is anchored to words: a phrase ID from `edit/takes_packed.md`
  (`{"phrase": "p0012"}`) or a line of the script (`{"line": 17}`). Code finds the output time, so a
  recut moves the overlay with its words.
- **A line** is the Nth non-blank line of `edit/script.txt` (or the file named in `"script"`), the
  same numbering as the video's shot list. A line counts as in the cut when at least half its words
  are; otherwise compile stops with "line N is not in the cut". Copy the script into `edit/` first.
- **Length.** Without `to`, the overlay lasts as long as its `from` words. `to` extends it to the end
  of another anchor; `duration_s` (1-60) fixes the length instead. Not both. `lead_s` (0-1) starts it
  early, `tail_s` (0-2) holds it after. It is clipped at the end of the cut, and anything under 1 s
  is an error. A card builds in during the first 55% of its window, holds, and fades out over the
  last 0.45 s, so a short window still shows the whole card (a later reveal is only squeezed).
- **One at a time.** Two overlays that overlap stop the compile.
- **Cut words are errors.** An anchor whose words were cut stops the compile instead of drifting.
- **Media** (`still`, `insert`) live in `edit/assets/` as regular files (no symlinks, nothing outside
  that folder). Their SHA-256 goes into the EDL, so swapping a file re-renders. Inserts are muted:
  only the Mac WAV reaches the master. They are read as BT.709 SDR; an HDR or Log clip must be
  converted before it goes in `assets/`.
- **Unknown keys are errors**, at every level. Text fields are at most 200 characters.
- **The leak gate reads the result.** The roughcut's own gates check picture, sound and length, not
  leaks. Before anything leaves the PC, `jorah-leakgate render render/final.mp4 --transcript
  render/master.srt --out ...` OCRs the finished master, cards included, and must pass. A card is not
  cleared because it was typed in a JSON file: no private names, paths, hosts, keys, canary strings
  or case IDs in any text or asset.

## Types

| type | mode | required | optional |
|---|---|---|---|
| `title_card` | full | `title` | `kicker`, `subtitle`, `accent` |
| `lower_third` | over (transparent, the talking head stays) | `name` | `role`, `accent`, `side` |
| `number_card` | full | `figure`, `caption` | `kicker`, `note`, `accent` |
| `before_after` | full | `before` + `after` (`{"value", "sub"}`), or `rows` (1-6 of `{"label", "before", "after"}`) | `title`, `before_label`, `after_label`, `show` (`both`, or `before` to reveal later), `note`, `accent` |
| `diagram` | full | `nodes` | `heading`, `kicker`, `accent`, `step` |
| `code_callout` | full | `lines` | `title`, `caption`, `side`, `step` |
| `still` | `full` or `pip` | `src` (`assets/*.png/.jpg`) | `mode`, `corner`, `scale` (0.2-0.6, pip only) |
| `insert` | `full` or `pip` | `src` (`assets/*.mp4/.mov/.m4v`) | `mode`, `corner`, `scale`, `in_s` (start point in the clip) |

`accent` is one of `teal`, `blue`, `green`, `amber`, `red`, `violet`. `corner` is `top_left`,
`top_right`, `bottom_left` or `bottom_right` (default `bottom_right`). Every entry also needs an
`id` (1-32 of `a-z 0-9 _ -`, unique), `type` and `from`.

Full-screen windows are exempt from the black and freeze gates (a held card is meant to be still);
`over` and `pip` overlays are not.

## Worked example: video 1

[`docs/youtube/video-01-hack-my-own-ai/overlays.example.json`](../youtube/video-01-hack-my-own-ai/overlays.example.json)
is the shot list's drawn cards for lines 1-2, 17-22, 84-93 and 107-111, against
`script.txt`. A unit test compiles it against the real script and draws every card, so it stays
valid. Excerpt:

```json
{"schema": "jorah-video/overlays@1",
 "script": "script.txt",
 "overlays": [
  {"id": "o01-runs", "type": "number_card", "from": {"line": 1}, "to": {"line": 2}, "tail_s": 0.3,
   "figure": "81", "caption": "runs, 81 pass", "note": "test copy, Claude Haiku"},
  {"id": "o02-test-copy", "type": "lower_third", "from": {"line": 17}, "to": {"line": 22},
   "name": "Test copy or test bench, never my everyday assistant",
   "role": "Real model: Claude Haiku. Fake data, fake secrets (canaries)."},
  {"id": "o03-routes-old", "type": "before_after", "from": {"line": 84}, "to": {"line": 90},
   "title": "Side doors", "before_label": "old code", "after_label": "fixed code", "show": "before",
   "rows": [{"label": "direct", "before": "BLOCK", "after": "BLOCK"},
            {"label": "A: note", "before": "ALLOW", "after": "BLOCK"}]},
  {"id": "o05-bench", "type": "before_after", "from": {"line": 107}, "to": {"line": 109},
   "title": "Memory test bench", "before": {"value": "121 cases", "sub": "16 failed"},
   "after": {"value": "174 cases", "sub": "0 failed"}, "note": "+53 new attack cases, test bench"}]}
```

How it maps: shot 84-90 shows only the old-code column (`"show": "before"`), and the next entry,
91-93, is the same table with both columns, so the fix appears when Adam says "Here's the same
simulation after the fix". The lower third sits over Adam on camera for the whole of lines 17-22.

To use it on a take: copy `script.txt` and the example (as `overlays.json`) into
`projects/<take>/edit/`, run `compile`, and read the `overlays` list in `edit/edl.json`. If a line
was dropped in the edit, compile names it; move the anchor or delete the entry.

## Thumbnails

Separate from the cut. From a frame of the master (or a still):

```bash
/opt/jorah-tools/graphics/bin/jorah-graphics thumbnails --frame render/final.mp4 --at 12.5 \
  --text "I tried to hack my own AI" --highlight hack --kicker "81 runs" --focus 0.6,0.45 \
  --check-video -o render/thumbnails
```

Writes `thumbnail-1..3.jpg` (1920x1080, at most 2 MB, three different layouts: full bleed, side
panel, close crop), `thumbnails.json` with each file's SHA-256, and with `--check-video` a 6 s
`thumbnails-check.mp4` and `.srt`. Run `jorah-leakgate render render/thumbnails/thumbnails-check.mp4
--transcript render/thumbnails/thumbnails-check.srt --out ...` on them; it must pass before any
thumbnail is uploaded. (Running it automatically belongs to the upload worker, #26.) Text: at most 8 words and 40 characters; `--highlight` must be one of its words; `--kicker`
at most 24 characters. The same input always gives the same files.
