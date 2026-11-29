# jorah-leakgate: the video leak gate

Checks a final render before anything leaves the PC: what is on screen (OCR of frames) and what
is said (the transcript), against gitleaks and a private denylist. Nothing is uploaded without its
`pass`. The decision is ADR 0013, point 6, and the issue is #29.

These videos show the Jorah build, so a key, the tailnet name, an IP address or a chat id on screen
or read aloud would be public for good.

## What it does

1. **Checks its own tools first.** The denylist loads and is safe, the OCR engine runs, gitleaks
   runs. Then OCR must read a canary frame with a made-up word, and gitleaks must find a made-up
   key planted with every scan. Any doubt is `unknown`.
2. **Frames:** one every 0.5 s and one at each scene change (`ffmpeg` `select=gt(scene,0.3)`), a
   minute at a time, in a private temp folder that is deleted as it goes. Fewer frames than the
   length needs is `unknown`.
3. **OCR:** `tesseract` (`--psm 11`, sparse text). OCR text stays in memory.
4. **Transcript** (`transcript.py`): SRT, faster-whisper `segments`, or `words`. Each window is also
   checked joined with the next, so a key read across a boundary is one string. Number words become
   digits ("one zero zero dot six four" is `100.64`).
5. **Each text is checked in the forms OCR and speech produce** (`text.py`): as read, with wrapped
   lines rejoined, with spaces inside a line removed, and spoken. Against:
   - **built-in rules:** IPv4 addresses (not loopback or the RFC 5737 documentation ranges),
     `*.ts.net` names, `tailNNNNNN` tailnet names, Tailscale IPv6, email addresses (not
     `example.*` or `noreply@anthropic.com`);
   - **the private denylist**, `text` entries folded (case, O/0, l/1, S/5, punctuation and spaces
     ignored) and `regex` entries;
   - **gitleaks** with the repo's `.gitleaks.toml` and `--redact`, once over everything read.
6. **Writes `gates.json`** (`jorah-media/leak-gate@1`, mode 0640) and exits 0 on `pass`, 1 on a hit
   (`fail`), 2 on `unknown`.

### Nothing in the output holds a matched value

A hit is the rule id, where (frame or transcript), the time code or range, and a hint such as
`40 chars, line 2`. gitleaks' `Match` and `Secret` fields are never read, its report is deleted,
and denylist errors name the line number, never the entry. The tests check every output for every
planted value.

### Only `pass` for this exact file clears an upload

`gates.json` records the render's SHA-256. The upload pack (#31) runs
`jorah-leakgate cleared gates.json final.mp4`, which exits 0 only for a `pass` of that same file. A
`fail` is final for that render: fix the source, render again, gate again. Nothing works around it.

## Commands

Run as `python3 -I bin/jorah-leakgate [--config FILE] <command>`. The default config is
`/etc/jorah-media/leakgate.json` where it exists; `leakgate.example.json` holds every key.

| Command | What it does |
|---|---|
| `render FINAL.mp4 --transcript master.srt --out gates.json` | the gate |
| `take SPOOL/<take> [--transcript T] --out FILE` | an early check of a take's 1080p proxies from #25's `take.json` |
| `cleared gates.json FINAL.mp4` | exit 0 only if that gate passed this file |

## The private denylist

The real file is **`/etc/jorah-media/leak-denylist.txt`**, owned by `root`, group `jorah-media`,
mode `0640`. The gate refuses it if it is a link, empty, writable by group or others, readable by
others, or not owned by root.

ADR 0013 says `~/.jorah-private`. This uses `/etc/jorah-media` instead, because a file in the
`jorah` user's home is readable by Jorah, the agent, which could then repeat it in a chat. Under
`/etc/jorah-media` only root can write it and only the `jorah-media` service can read it.

The format and made-up values are in [`denylist.example.txt`](denylist.example.txt). Rule ids are
printed in `gates.json`, so a rule id names the kind of thing (`tailnet-name`), never the value.

**The install script makes it empty** (with tesseract, its English and OSD language data, and
`/etc/jorah-media/gitleaks.toml` from the repo's `.gitleaks.toml`). An existing denylist is kept and
never read. After deploying the reviewed files (`scripts/pc/deploy_reviewed.py deploy
services/jorah-leakgate .gitleaks.toml scripts/pc/install-video-tools.sh`), on the PC in a Terminal
attached to no agent:

```bash
sudo bash /opt/jorah/scripts/pc/install-video-tools.sh --only leakgate
```

Expected in the summary: `leakgate: tesseract and gitleaks config in place; the denylist is empty,
so the gate says unknown until Adam fills it`. Then **Adam fills it, in that same Terminal:**

```bash
sudoedit /etc/jorah-media/leak-denylist.txt
```

What goes in, one line each: the tailnet name, the PC's and the Mac's tailnet and LAN addresses,
the Windows and WSL user names, the SSH user, Telegram chat ids, Adam's email addresses, account
handles that aren't public, and any key prefix Jorah uses that gitleaks doesn't know.
The script refuses until #25's intake is installed (it makes the `jorah-media` group).

## Tests

```bash
python3 -m unittest discover -s services/jorah-leakgate/tests
```

OCR, frames and gitleaks are faked in `test_gate.py`, which holds issue #29's planted fixtures, the
clean fixture and the fail-closed cases. Every secret-shaped value is made up at run time, as in
`scripts/test-planted-secret.sh`, so nothing token-shaped is committed. `test_real_tools.py` runs
the real gitleaks and ffmpeg where they are installed, and `RealOcrTest` draws the fixtures into a 4K
clip (a 28 px terminal key, 12 px text, a tailnet host, an IP) and runs the whole gate once
tesseract is installed. Its target is 100% recall; a miss means RapidOCR, not a looser test.
