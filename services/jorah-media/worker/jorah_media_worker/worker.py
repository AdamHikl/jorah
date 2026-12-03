"""The media worker (issue #26, ADR 0013): a spooled take becomes a render ready for Adam's review.

For each take in /srv/jorah-media/spool whose take.json says `ready`, oldest first, one at a time:

1. transcribe: `jorah-roughcut prepare` (audio, silences, transcript, phrases, takes_packed.md)
2. cut: Jorah's selection from requests/<take>/selection.json if there is one, checked and
   normalised; else the default cut (selection.py). Written to projects/<take>/edit/selection.json.
2a. music, only when requests/<take>/music.json exists (ADR 0016), reported under the stage `cut`
   with messages that start with "music: " (the installed readers know no other stage names): the
   brief and the optional music-pick.json checked (music.py; a bad one stops the take at `cut`,
   never a fallback), written with the avoid list (tracks of the last 2 published videos) to
   edit/music-brief.json, then `jorah-roughcut music-rank` writes edit/music-candidates.json. The
   avoid list is frozen per take while the brief is unchanged (a new pick alone keeps it), so a
   re-run after newer videos were published never swaps the track of a watched video. No candidate
   is not a stop: the render goes on without music. Without a brief, both files are removed.
3. render: `jorah-roughcut run` (compile, 4K render, roughcut's own gates, OTIO). Any roughcut gate
   that is not `pass` stops the take here.
4. leak gate: `jorah-leakgate render` on the final file and its transcript. Anything but `pass`
   (a hit, or `unknown`, e.g. while the denylist is empty) stops the take here. Nothing works
   around it.
5. publish: renders/<take>/ with master.mp4, master.srt, gates.json (the leak gate's record),
   roughcut-gates.json, render.json, music.json when edit/music.json has a cue (the records of
   the tracks used, for the pack's credits), and thumbnail-1..3.jpg when edit/thumbnail.json exists, #28's
   `jorah-graphics thumbnails` made them and the leak gate passed their check clip (otherwise the
   render records them as missing or blocked); built in a hidden folder, checked with
   `jorah-leakgate cleared`, then renamed into place.

Every stage and every stop goes into state/worker.json (`jorah-media/worker@1`), which studiod
serves to the HUD and Jorah's video_status tool reads. A stop shows as `stopped` with its reason,
a failure as `failed`: never as ready.

It resumes after a kill: roughcut caches each stage by input hash, half-built render folders are
removed at start, and a take whose inputs (take, cut request, overrides, overlays, thumbnail
spec, leak gate config; and with a music brief, the brief, the pick and the music lock) are
unchanged since it finished is not run again."""
import errno
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import music as mu
from . import selection as sl

SCHEMA = "jorah-media/worker@1"
RENDER_SCHEMA = "jorah-media/render@1"
LEAK_SCHEMA = "jorah-media/leak-gate@1"
THUMB_SCHEMA = "jorah-video/thumbnail@1"
THUMB_KEYS = {"schema", "text", "at", "highlight", "kicker", "focus"}
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
HISTORY = 20

DEFAULTS = {
    "root": "/srv/jorah-media",
    "roughcut": ["/opt/jorah-tools/roughcut/bin/jorah-roughcut"],
    "roughcut_args": [],
    "roughcut_python": "/opt/jorah-tools/roughcut/bin/python",
    "leakgate": ["/usr/bin/python3", "-I", "/opt/jorah/services/jorah-leakgate/bin/jorah-leakgate"],
    "graphics": ["/opt/jorah-tools/graphics/bin/jorah-graphics"],   # #28's wrapper
    "ffmpeg": "/usr/bin/ffmpeg",
    # The reviewed music licence records, passed to every roughcut call. A missing file means none.
    "music_lock": "/opt/jorah/config/video/music.lock",
    "poll_s": 15,
    "auto_cut": True,
    # Only the modification times of these feed a take's inputs, so filling the denylist re-runs
    # a take the gate stopped as unknown. The worker never reads their content.
    "gate_watch": ["/etc/jorah-media/leak-denylist.txt", "/etc/jorah-media/leakgate.json"],
    "run_timeout_s": 6 * 3600,
    "max_attempts": 3,
    "retry_after_s": 600,
}


def load_config(path=None):
    cfg = dict(DEFAULTS)
    if path:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("the worker config must be a JSON object")
        unknown = set(data) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"unknown worker config keys: {', '.join(sorted(unknown))}")
        cfg.update(data)
    for k in ("roughcut", "roughcut_args", "leakgate", "graphics", "gate_watch"):
        if not isinstance(cfg[k], list) or not all(isinstance(x, str) for x in cfg[k]):
            raise ValueError(f"{k} must be a list of strings")
    if not isinstance(cfg["music_lock"], str) or not cfg["music_lock"]:
        raise ValueError("music_lock must be a path")
    return cfg


def now_iso(t=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha_or_none(path):
    try:
        return sha256_file(path) if Path(path).is_file() and not Path(path).is_symlink() else None
    except OSError:
        return None


def write_json(path, data, mode=0o644):
    path = Path(path)
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def read_request(path, what="the cut request"):
    """Jorah's request file: a regular file, not a link, at most 256 KB of JSON."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise sl.SelectionError(f"{what} is a link; it is ignored") from None
        raise sl.SelectionError(f"{what} can't be read") from None
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not (st.st_mode & 0o170000 == 0o100000) or st.st_size > sl.MAX_REQUEST_BYTES:
            raise sl.SelectionError(f"{what} is not a small regular file")
        try:
            return json.loads(f.read().decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise sl.SelectionError(f"{what} is not JSON") from None


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def thumb_spec_problem(spec):
    """None if edit/thumbnail.json is usable; jorah-graphics checks the words itself."""
    if not isinstance(spec, dict) or spec.get("schema") != THUMB_SCHEMA:
        return f"not {THUMB_SCHEMA}"
    if set(spec) - THUMB_KEYS:
        return "unknown keys"
    if not isinstance(spec.get("text"), str) or not 0 < len(spec["text"]) <= 40:
        return "text must be 1-40 characters"
    if not _num(spec.get("at")) or spec["at"] < 0:
        return "at must be seconds into the master"
    for k in ("highlight", "kicker"):
        if spec.get(k) is not None and (not isinstance(spec[k], str) or len(spec[k]) > 40):
            return f"{k} must be a short string"
    f = spec.get("focus")
    if f is not None and not (isinstance(f, list) and len(f) == 2 and all(_num(v) and 0 <= v <= 1 for v in f)):
        return "focus must be [x, y], each 0-1"
    return None


def clean_line(text, cap=300):
    """The last meaningful line of a tool's error output, printable and short."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    line = lines[-1] if lines else "no error output"
    return "".join(c for c in line if c.isprintable())[:cap]


def default_run(argv, timeout, cwd=None):
    env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C.UTF-8",
           "PYTHONUNBUFFERED": "1"}
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout} s"
    except OSError as e:
        return 127, "", f"can't start {Path(argv[0]).name}: {e.strerror}"


class Stop(Exception):
    """A gate said no, or couldn't say yes. Final for these inputs."""
    def __init__(self, stage, message):
        super().__init__(message)
        self.stage, self.message = stage, message


class Fail(Exception):
    """Something broke. Tried again later, up to max_attempts."""
    def __init__(self, stage, message):
        super().__init__(message)
        self.stage, self.message = stage, message


class Worker:
    def __init__(self, cfg, run=default_run, log=None, clock=time.time):
        self.cfg, self.run_cmd, self.clock = cfg, run, clock
        self.log = log or (lambda m: print(m, flush=True))
        self.root = Path(cfg["root"])
        self.spool, self.projects = self.root / "spool", self.root / "projects"
        self.renders, self.requests = self.root / "renders", self.root / "requests"
        self.state_path = self.root / "state" / "worker.json"
        self.state = self._load_state()

    # --- state -----------------------------------------------------------------------------------
    def _load_state(self):
        st = read_json(self.state_path)
        if not isinstance(st, dict) or st.get("schema") != SCHEMA or not isinstance(st.get("takes"), dict):
            st = {"schema": SCHEMA, "takes": {}}
        st["worker"] = {"pid": os.getpid(), "started_at": now_iso(self.clock()), "heartbeat_at": None}
        return st

    def save(self):
        self.state["updated_at"] = now_iso(self.clock())
        write_json(self.state_path, self.state)

    def heartbeat(self):
        self.state["worker"]["heartbeat_at"] = now_iso(self.clock())
        self.save()

    def mark(self, slug, stage, state, message, **fields):
        rec = self.state["takes"].setdefault(slug, {"take": slug})
        changed = (rec.get("stage"), rec.get("state"), rec.get("message")) != (stage, state, message)
        rec.update(stage=stage, state=state, message=message, updated_at=now_iso(self.clock()), **fields)
        rec["review_ready"] = state == "ready"
        if changed:
            hist = rec.setdefault("history", [])
            hist.append({"at": rec["updated_at"], "stage": stage, "state": state, "message": message})
            del hist[:-HISTORY]
            self.log(f"{slug}: {stage} {state}: {message}")
        self.save()
        return rec

    # --- the queue -------------------------------------------------------------------------------
    def cleanup(self):
        """Half-built render folders from a killed run."""
        if not self.renders.is_dir():
            return
        for p in self.renders.iterdir():
            if p.name.startswith(".") and (p.name.endswith(".partial") or p.name.endswith(".old")):
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() and not p.is_symlink() else p.unlink()

    def takes(self):
        """Spooled takes, oldest first."""
        if not self.spool.is_dir():
            return []
        out = []
        for p in self.spool.iterdir():
            if not NAME.match(p.name) or p.is_symlink() or not p.is_dir():
                continue
            try:
                out.append((p.stat().st_mtime, p.name))
            except OSError:
                continue
        return [name for _, name in sorted(out)]

    def once(self):
        """One pass. The heartbeat is written before each take too, so a long render doesn't leave
        the last one hours old."""
        self.cleanup()
        self.heartbeat()
        for slug in self.takes():
            self.step(slug)
            self.heartbeat()

    def run_forever(self, stopping):
        self.cleanup()
        while not stopping():
            self.once()
            for _ in range(int(self.cfg["poll_s"])):
                if stopping():
                    break
                time.sleep(1)

    # --- one take --------------------------------------------------------------------------------
    def inputs(self, slug):
        proj, req = self.projects / slug, self.requests / slug
        watch = {}
        for p in self.cfg["gate_watch"]:
            try:
                watch[p] = os.stat(p).st_mtime_ns
            except OSError:
                watch[p] = None
        out = {"take": sha_or_none(self.spool / slug / "take.json"),
               "request": sha_or_none(req / "selection.json"),
               "overrides": sha_or_none(proj / "edit" / "overrides.json"),
               "overlays": sha_or_none(proj / "edit" / "overlays.json"),
               "thumbnail": sha_or_none(proj / "edit" / "thumbnail.json"),
               "gate_watch": watch}
        if self.has_music_brief(slug):          # absent keys: a take without a brief is as before
            out.update(music=sha_or_none(req / "music.json"),
                       music_pick=sha_or_none(req / "music-pick.json"),
                       music_lock=sha_or_none(self.cfg.get("music_lock") or DEFAULTS["music_lock"]))
        return out

    def has_music_brief(self, slug):
        """requests/<take>/music.json is there (a link counts, so the music step refuses it)."""
        return os.path.lexists(self.requests / slug / "music.json")

    def step(self, slug):
        rec = self.state["takes"].get(slug, {})
        man = read_json(self.spool / slug / "take.json")
        if not isinstance(man, dict):
            self.mark(slug, "intake", "waiting", "no readable take.json yet")
            return
        intake = man.get("status")
        if intake != "ready":
            if intake == "failed":
                self.mark(slug, "intake", "failed", "the intake failed for this take (see Studio)")
            elif intake == "ask":
                self.mark(slug, "intake", "waiting", "the intake has a question for Adam about this take")
            else:
                self.mark(slug, "intake", "waiting", f"the intake is still working ({str(intake)[:20]})")
            return
        inputs = self.inputs(slug)
        same = rec.get("inputs") == inputs
        if same and rec.get("state") in ("ready", "stopped"):
            return
        attempts = rec.get("attempts", 0) if same else 0
        if same and rec.get("state") == "failed":
            if attempts >= self.cfg["max_attempts"] or self.clock() < rec.get("retry_at", 0):
                return
        try:
            self.process(slug, inputs, attempts)
        except Stop as e:
            self.mark(slug, e.stage, "stopped", e.message, inputs=inputs, attempts=attempts)
        except Fail as e:
            n = attempts + 1
            left = n < self.cfg["max_attempts"]
            msg = e.message + ("" if left else f" (gave up after {n} tries)")
            self.mark(slug, e.stage, "failed", msg, inputs=inputs, attempts=n,
                      retry_at=self.clock() + self.cfg["retry_after_s"] if left else None)

    def roughcut(self, cmd, slug, stage):
        # --music-lock only with a brief: a take without one gets the argv it had before music,
        # so a worker installed ahead of a roughcut without music options still runs it
        lock = (["--music-lock", self.cfg.get("music_lock") or DEFAULTS["music_lock"]]
                if self.has_music_brief(slug) else [])
        argv = list(self.cfg["roughcut"]) + [cmd, "--root", str(self.root), "--slug", slug,
                                             *self.cfg["roughcut_args"], *lock,
                                             str(self.spool / slug)]
        code, out, err = self.run_cmd(argv, self.cfg["run_timeout_s"], cwd=str(self.root / "state"))
        if code != 0:
            raise Fail(stage, f"roughcut {cmd}: {clean_line(err)}")
        try:
            res = json.loads(out[out.index("{"):])
        except ValueError:
            raise Fail(stage, f"roughcut {cmd} printed no result") from None
        return res

    def process(self, slug, inputs, attempts):
        proj = self.projects / slug
        common = {"inputs": inputs, "attempts": attempts, "retry_at": None}

        # 1. transcribe
        self.mark(slug, "transcribe", "working", "audio, silences and transcript", render=None,
                  leak_gate=None, roughcut_gates=None, **common)
        res = self.roughcut("prepare", slug, "transcribe")
        if res.get("status") != "needs_selection":
            raise Fail("transcribe", f"roughcut prepare ended as {str(res.get('status'))[:30]}")

        # 2. cut
        cut = self.choose_cut(slug, proj)
        self.mark(slug, "cut", "working", f"{cut['source']} cut, about {cut['seconds']:.0f} s", cut=cut)

        # 2a. music, only with a brief
        self.choose_music(slug, proj)

        # 3. render (roughcut's own gates included)
        self.mark(slug, "render", "working", "4K render and roughcut's checks")
        res = self.roughcut("run", slug, "render")
        if res.get("status") != "done":
            raise Fail("render", f"roughcut run ended as {str(res.get('status'))[:30]}")
        rg = read_json(proj / "evidence" / "gates.json")
        failed = [f"{g.get('name')} {g.get('status')}" for g in (rg or {}).get("gates", [])
                  if isinstance(g, dict) and g.get("status") != "pass"]
        ok = bool(res.get("gates_ok")) and isinstance(rg, dict) and rg.get("ok") is True
        self.state["takes"][slug]["roughcut_gates"] = {"ok": ok, "not_pass": failed[:10]}
        if not ok:
            raise Stop("render", "roughcut's checks did not pass: " + (", ".join(failed[:5]) or "no report"))
        final, srt = Path(res.get("final", "")), Path(res.get("srt", ""))
        if not final.is_file() or not srt.is_file():
            raise Fail("render", "roughcut reported done but the final file or captions are missing")

        # 4. leak gate
        self.mark(slug, "leak_gate", "working", "reading every frame and the transcript")
        leak = self.leak_gate(proj, final, srt)
        self.state["takes"][slug]["leak_gate"] = {
            "status": leak.get("status"), "hits": len(leak.get("hits") or []),
            "rules": sorted({h.get("rule") for h in leak.get("hits") or [] if isinstance(h, dict)})[:10],
            "problems": [str(p)[:200] for p in (leak.get("problems") or [])][:5]}
        if leak.get("status") != "pass":
            why = (f"{len(leak.get('hits') or [])} hit(s)" if leak.get("status") == "fail"
                   else "; ".join(str(p)[:120] for p in (leak.get("problems") or [])[:2]) or "no reason given")
            raise Stop("leak_gate", f"leak gate {leak.get('status', 'unknown')}: {why}")

        # 5. publish
        self.mark(slug, "publish", "working", "building the render folder")
        render = self.publish(slug, proj, final, srt, leak, cut)
        self.mark(slug, "review", "ready", "ready for Adam's review in Studio", render=render)

    def choose_cut(self, slug, proj):
        """Jorah's request if there is one; else the cut already in edit/; else the default cut.
        A request that can't be used stops the take: it never falls back to another cut."""
        edit, req_dir = proj / "edit", self.requests / slug
        try:
            phrases = sl.load_phrases(edit / "phrases.json")
            if req_dir.is_symlink():
                raise sl.SelectionError("the request folder is a link; it is ignored")
            request = read_request(req_dir / "selection.json")
            current = read_json(edit / "selection.json")
            if request is not None:
                sel, source = sl.normalise(request, phrases, "jorah"), "jorah"
            elif current is not None:
                source = (self.state["takes"].get(slug, {}).get("cut") or {}).get("source") or "existing"
                sel = sl.normalise(current, phrases, current.get("author") if isinstance(current, dict) else source)
            elif self.cfg["auto_cut"]:
                sel, source = sl.default_cut(phrases), "auto"
            else:
                raise Stop("cut", "waiting for Jorah's cut (the default cut is off)")
        except sl.SelectionError as e:
            raise Stop("cut", f"the cut can't be used: {e}") from None
        if read_json(edit / "selection.json") != sel:
            write_json(edit / "selection.json", sel)
        return {"source": source, "sha256": sha256_file(edit / "selection.json"),
                "segments": len(sel["segments"]),
                "phrases": sum(len(s["phrase_ids"]) for s in sel["segments"]),
                "of_phrases": len(phrases), "seconds": sel["target_seconds"]}

    def choose_music(self, slug, proj):
        """With requests/<take>/music.json: check it and the pick, write edit/music-brief.json with
        the avoid list, and let roughcut rank the shelf. A request that can't be used stops the
        take. Without one: no brief and no candidates are left in edit/, so the render has no music."""
        edit, req_dir = proj / "edit", self.requests / slug
        rec = self.state["takes"][slug]
        if not self.has_music_brief(slug):
            for name in ("music-brief.json", "music-candidates.json"):
                (edit / name).unlink(missing_ok=True)
            rec.pop("music", None)
            return None
        try:
            if req_dir.is_symlink():
                raise mu.MusicError("the request folder is a link; it is ignored")
            brief = read_request(req_dir / "music.json", "the music brief request")
            pick = read_request(req_dir / "music-pick.json", "the music pick request")
            checked = mu.check_request(brief, pick)
        except (sl.SelectionError, mu.MusicError) as e:
            raise Stop("cut", f"the music brief can't be used: {e}") from None
        # The avoid list is frozen per take while the brief is unchanged: it feeds the compile key,
        # so a re-run after newer videos were published must not swap a watched video's track.
        frozen = mu.frozen_avoid(edit / "music-brief.json", checked)
        checked["avoid"] = frozen if frozen is not None else mu.recent_hashes(self.renders, slug)
        if read_json(edit / "music-brief.json") != checked:
            write_json(edit / "music-brief.json", checked)
        self.mark(slug, "cut", "working", f"music: ranking the shelf for a {checked['mood']} track")
        try:
            res = self.roughcut("music-rank", slug, "cut")
        except Fail as e:
            raise Fail("cut", f"music: {e.message}"[:300]) from None
        n, rejected = res.get("candidates"), res.get("rejected")
        if res.get("status") != "ok" or not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 5:
            raise Fail("cut", f"music: roughcut music-rank ended as {str(res.get('status'))[:30]}")
        rejected = {str(k)[:30]: v for k, v in (rejected or {}).items()
                    if isinstance(v, int) and not isinstance(v, bool)} if isinstance(rejected, dict) else {}
        p = checked["pick"]
        rec["music"] = {"candidates": n, "pick": p, "rejected": dict(list(sorted(rejected.items()))[:12])}
        if p == "none":
            msg = "music: none, as asked"
        elif n == 0:
            msg = "music: no track passed the checks; the render goes on without music"
        elif p > n:
            msg = f"music: pick {p} of {n} candidates; the render goes on without music"
        else:
            msg = f"music: {n} candidates, pick {p}"
        self.mark(slug, "cut", "working", msg)
        return rec["music"]

    def leak_gate(self, proj, final, srt, name="leak-gate.json"):
        out = proj / "evidence" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.unlink(missing_ok=True)
        argv = list(self.cfg["leakgate"]) + ["render", str(final), "--transcript", str(srt),
                                             "--out", str(out)]
        code, _, err = self.run_cmd(argv, self.cfg["run_timeout_s"], cwd=str(self.root / "state"))
        rec = read_json(out)
        if not isinstance(rec, dict) or rec.get("schema") != LEAK_SCHEMA:
            return {"status": "unknown",
                    "problems": [f"the leak gate wrote no record (exit {code}: {clean_line(err, 160)})"]}
        if rec.get("status") == "pass" and rec.get("render", {}).get("sha256") != sha256_file(final):
            return {"status": "unknown", "problems": ["the leak gate checked a different file"]}
        return rec

    def thumbnails(self, proj, folder, master):
        """#28's `jorah-graphics thumbnails` from edit/thumbnail.json (the text and the frame), its
        6 s check clip through the leak gate, and only on pass thumbnail-1..3 into the render
        folder. Anything else is recorded as missing or blocked; the cut is published either way."""
        g = self.cfg["graphics"]
        if not g:
            return {"status": "missing", "reason": "no graphics command configured"}
        spec = read_json(proj / "edit" / "thumbnail.json")
        if spec is None:
            return {"status": "missing", "reason": "no edit/thumbnail.json (the text and the frame) yet"}
        bad = thumb_spec_problem(spec)
        if bad:
            return {"status": "missing", "reason": f"edit/thumbnail.json: {bad}"}
        work = proj / "render" / "thumbnails"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        argv = list(g) + ["thumbnails", "--frame", str(master), "--at", repr(float(spec["at"])),
                          "--text", spec["text"]]
        for k in ("highlight", "kicker"):
            if spec.get(k):
                argv += [f"--{k}", spec[k]]
        if spec.get("focus") is not None:
            argv += ["--focus", ",".join(repr(float(v)) for v in spec["focus"])]
        argv += ["--ffmpeg", self.cfg["ffmpeg"], "--check-video", "-o", str(work)]
        code, _, err = self.run_cmd(argv, 1800, cwd=str(self.root / "state"))
        names = [f"thumbnail-{i}.jpg" for i in (1, 2, 3)]
        check, check_srt = work / "thumbnails-check.mp4", work / "thumbnails-check.srt"
        made = all((work / n).is_file() and not (work / n).is_symlink() for n in names)
        if code != 0 or not made or not check.is_file() or not check_srt.is_file():
            return {"status": "missing", "reason": f"the thumbnail command failed: {clean_line(err, 160)}"}
        rec = self.leak_gate(proj, check, check_srt, "thumbnails-leak-gate.json")
        if rec.get("status") != "pass" or rec.get("hits"):
            return {"status": "blocked", "leak_gate": rec.get("status") if rec.get("status") in
                    ("fail", "unknown") else "unknown",
                    "reason": "the leak gate did not pass the thumbnails' check clip"}
        files = {}
        for n in names:
            shutil.copyfile(work / n, folder / n)
            os.chmod(folder / n, 0o644)
            files[n] = sha256_file(folder / n)
        write_json(folder / "thumbnails-gates.json", rec)
        return {"status": "present", "files": names, "sha256": files, "leak_gate": "pass"}

    def music_record(self, slug, proj, edl, folder):
        """renders/<take>/music.json when edit/music.json has a cue; nothing otherwise. The EDL's
        music slot must agree with it: a video with music never goes out without its records. An
        EDL with no music (what was rendered) writes nothing, whatever a stale edit/music.json says."""
        edl_music = (edl.get("music") if isinstance(edl, dict) else None) or []
        if not edl_music:
            return 0
        try:
            rec = mu.render_record(slug, read_json(proj / "edit" / "music.json"))
        except mu.MusicError as e:
            raise Stop("publish", f"the music can't be recorded: {e}") from None
        n = len(rec["cues"]) if rec else 0
        if not isinstance(edl_music, list) or len(edl_music) != n or any(
                not isinstance(c, dict) or c.get("track") != rec["tracks"][0]["sha256"] for c in edl_music):
            raise Stop("publish", "the music can't be recorded: edit/music.json and the EDL disagree")
        if rec:
            write_json(folder / "music.json", rec)
        return n

    def publish(self, slug, proj, final, srt, leak, cut):
        if not self.renders.is_dir():
            raise Fail("publish", "the renders folder is missing (run the install's worker part)")
        partial = self.renders / f".{slug}.partial"
        if partial.exists():
            shutil.rmtree(partial)
        partial.mkdir(mode=0o755)
        try:
            master = partial / "master.mp4"
            shutil.copyfile(final, master)
            os.chmod(master, 0o644)
            master_sha = sha256_file(master)
            if master_sha != leak.get("render", {}).get("sha256"):
                raise Stop("publish", "the final file changed after the leak gate; it runs again next time")
            shutil.copyfile(srt, partial / "master.srt")
            os.chmod(partial / "master.srt", 0o644)
            # The gate's own record, readable by Jorah's pack (user jorah): rule ids, times and
            # redacted hints only, never a matched value.
            write_json(partial / "gates.json", leak)
            rg = read_json(proj / "evidence" / "gates.json")
            if rg is not None:
                write_json(partial / "roughcut-gates.json", rg)
            thumbs = self.thumbnails(proj, partial, master)
            edl = read_json(proj / "edit" / "edl.json")
            if not isinstance(edl, dict) and self.has_music_brief(slug):
                # With a brief the render may have music: an unreadable EDL is unknown, never "no music".
                raise Stop("publish", "the music can't be recorded: edit/edl.json can't be read")
            edl = edl or {}
            music_cues = self.music_record(slug, proj, edl, partial)
            overlays ={"file": "present" if (proj / "edit" / "overlays.json").is_file() else "absent",
                        "applied": len(edl.get("overlays") or [])}
            render = {"schema": RENDER_SCHEMA, "take": slug, "folder": f"renders/{slug}",
                      "video": "master.mp4", "captions": "master.srt", "sha256": master_sha,
                      "duration_s": leak.get("render", {}).get("duration_s"), "cut": cut,
                      "leak_gate": "pass", "thumbnails": thumbs, "overlays": overlays,
                      "created_at": now_iso(self.clock())}
            if music_cues:
                # Only with music, so a render without it keeps today's render.json. The pack
                # refuses when this says music but music.json is gone or changed.
                render["music"] = {"cues": music_cues, "record": "music.json",
                                   "sha256": sha256_file(partial / "music.json")}
            write_json(partial / "render.json", render)
            argv = list(self.cfg["leakgate"]) + ["cleared", str(partial / "gates.json"), str(master)]
            code, out, err = self.run_cmd(argv, 3600, cwd=str(self.root / "state"))
            if code != 0:
                raise Stop("publish", f"jorah-leakgate cleared said no: {clean_line(out or err, 160)}")
            dest = self.renders / slug
            old = self.renders / f".{slug}.old"
            if dest.exists():
                os.rename(dest, old)
            os.rename(partial, dest)
            shutil.rmtree(old, ignore_errors=True)
        except BaseException:
            shutil.rmtree(partial, ignore_errors=True)
            raise
        return {k: render[k] for k in ("folder", "video", "captions", "sha256", "duration_s",
                                       "thumbnails", "overlays")}
