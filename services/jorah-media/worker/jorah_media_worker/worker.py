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

The director's requests (ADR 0016 step 6, contract section 4): requests/<take>/overlays.json and
script.txt are installed byte for byte into edit/ after the cut (text overlays only; the take
waits 30 s after either was written), requests/<take>/thumbnail.json (three specs) makes one
thumbnail per spec, and with a requests/<take>/plan.json marker render.json gets the EDL's
chapters and, after publish, evidence/plan-check.json and a contact sheet of the master are
written (the state's `plan_check`). A take without these files does exactly what it did before.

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
THUMB_SET_SCHEMA = "jorah-video/thumbnail-set@1"
PLAN_SCHEMA = "jorah-video/plan@1"
PLAN_KEYS = {"schema", "slug", "cut_lines", "script_sha256"}
PLAN_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
PLAN_CHECK_SCHEMA = "jorah-video/plan-check@1"
CONTACT_SCHEMA = "jorah-video/contact-sheet@1"
# The only strings plan-check.json's `problems` holds (contract 2.8); the plugin copies this list.
# An "unknown" count is not a problem by itself: it says a source was missing.
PLAN_PROBLEMS = (
    "roughcut plan-lines failed",
    "an overlay asked for was not placed",
    "fewer thumbnails were made than asked",
    "fewer chapters were published than asked",
    "render.json can't be read",
)
CONTACT_MAX = 40
CONTACT_MAX_BYTES = 200 * 1024
CONTACT_FILTER = "scale=640:-2:in_color_matrix=bt709:in_range=tv:out_range=pc"
# requests/<take>/overlays.json and script.txt are written as a pair (script first); a take waits
# this long after the last write so it never reads half of one.
SETTLE_S = 30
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
    """Jorah's request file: a regular file, not a link, at most 256 KB of JSON; never blocks on
    a FIFO."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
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
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise sl.SelectionError(f"{what} is not JSON") from None


def read_request_bytes(path, what):
    """A request file's exact bytes, with read_request's rules; never blocks on a FIFO."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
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
        data = f.read(sl.MAX_REQUEST_BYTES + 1)
        if len(data) > sl.MAX_REQUEST_BYTES:
            raise sl.SelectionError(f"{what} is not a small regular file")
        return data


def write_bytes(path, data, mode=0o644):
    path = Path(path)
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def plan_marker_ok(doc):
    """requests/<take>/plan.json as plan@1 (contract 2.6)."""
    if not isinstance(doc, dict) or doc.get("schema") != PLAN_SCHEMA or set(doc) - PLAN_KEYS:
        return False
    if not isinstance(doc.get("slug"), str) or not PLAN_SLUG.match(doc["slug"]):
        return False
    cl = doc.get("cut_lines", [])
    if not isinstance(cl, list) or not all(type(n) is int and n >= 1 for n in cl):
        return False
    h = doc.get("script_sha256")
    return h is None or (isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h) is not None)


def text_only(overlays):
    """No still, no insert and no src at any depth: the director's overlays are text only."""
    def has_src(v):
        if isinstance(v, dict):
            return "src" in v or any(has_src(x) for x in v.values())
        if isinstance(v, list):
            return any(has_src(x) for x in v)
        return False
    return all(isinstance(o, dict) and o.get("type") not in ("still", "insert") and not has_src(o)
               for o in overlays)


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


def thumb_set_problem(doc):
    """None if requests/<take>/thumbnail.json (thumbnail-set@1, three specs) is usable."""
    if not isinstance(doc, dict) or doc.get("schema") != THUMB_SET_SCHEMA or set(doc) != {"schema", "specs"}:
        return f"not {THUMB_SET_SCHEMA}"
    specs = doc["specs"]
    if not isinstance(specs, list) or len(specs) != 3:
        return "specs must be exactly 3"
    for i, spec in enumerate(specs):
        bad = thumb_spec_problem(spec)
        if bad:
            return f"specs[{i}]: {bad}"
        if len(spec["text"].split()) > 4:
            return f"specs[{i}]: text must be at most 4 words"
        for k in ("text", "highlight", "kicker"):
            if isinstance(spec.get(k), str) and spec[k].startswith("-"):
                return f"specs[{i}].{k} can't start with -"
    return None


def contact_times(duration, overlays, chapters):
    """The contact sheet's stills (contract 2.9) as (t, kind, ref), in time order: a hook every
    3 s over the first 30 s, each overlay's midpoint and each chapter start; a time within 0.5 s
    of an earlier still is dropped, at most CONTACT_MAX."""
    def inside(t):
        return t >= 0 and (not _num(duration) or t < duration)
    want = [(float(t), "hook", i + 1) for i, t in enumerate(range(0, 30, 3))]
    for i, ov in enumerate(overlays):
        if isinstance(ov, dict) and _num(ov.get("start")) and _num(ov.get("end")):
            want.append((round((ov["start"] + ov["end"]) / 2, 3), "overlay", i))
    for i, ch in enumerate(chapters):
        if isinstance(ch, dict) and _num(ch.get("at")):
            want.append((round(float(ch["at"]), 3), "chapter", i + 1))
    out = []
    for t, kind, ref in want:
        if inside(t) and len(out) < CONTACT_MAX and all(abs(t - u) >= 0.5 for u, _, _ in out):
            out.append((t, kind, ref))
    return sorted(out, key=lambda s: s[0])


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


CHANGED = "the request changed while the take ran; it runs again"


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
        # The director's requests, each key only while its file is there. `overlays` then holds
        # the request's sha, the bytes install_requests puts in edit/, so the install alone never
        # makes a second run.
        for key, name in (("overlays", "overlays.json"), ("script", "script.txt"),
                          ("thumbnail_set", "thumbnail.json")):
            if os.path.lexists(req / name):
                out[key] = sha_or_none(req / name)
        if self.has_music_brief(slug):          # absent keys: a take without a brief is as before
            out.update(music=sha_or_none(req / "music.json"),
                       music_pick=sha_or_none(req / "music-pick.json"),
                       music_lock=sha_or_none(self.cfg.get("music_lock") or DEFAULTS["music_lock"]))
        return out

    def has_music_brief(self, slug):
        """requests/<take>/music.json is there (a link counts, so the music step refuses it)."""
        return os.path.lexists(self.requests / slug / "music.json")

    def settling(self, slug):
        """requests/<take>/overlays.json or script.txt was written under SETTLE_S ago."""
        for name in ("overlays.json", "script.txt"):
            try:
                st = os.lstat(self.requests / slug / name)
            except OSError:
                continue
            if abs(self.clock() - st.st_mtime) < SETTLE_S:
                return True
        return False

    def plan_marker(self, slug):
        """requests/<take>/plan.json when it is a valid plan@1 marker, else None."""
        try:
            doc = read_request(self.requests / slug / "plan.json", "the plan marker")
        except sl.SelectionError:
            return None
        return doc if plan_marker_ok(doc) else None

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
        if self.settling(slug):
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
        self.state["takes"][slug].pop("plan_check", None)     # only a finished render has one
        res = self.roughcut("prepare", slug, "transcribe")
        if res.get("status") != "needs_selection":
            raise Fail("transcribe", f"roughcut prepare ended as {str(res.get('status'))[:30]}")

        # 2. cut
        cut = self.choose_cut(slug, proj)
        self.mark(slug, "cut", "working", f"{cut['source']} cut, about {cut['seconds']:.0f} s", cut=cut)
        self.install_requests(slug, proj, inputs)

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
        # 6. the plan check and contact sheet, marker takes only; never a stop or a failure
        pc = self.plan_check(slug, proj)
        self.mark(slug, "review", "ready", "ready for Adam's review in Studio", render=render,
                  **({"plan_check": pc} if pc is not None else {}))

    def install_requests(self, slug, proj, inputs):
        """requests/<take>/overlays.json and script.txt into edit/, byte for byte: the request
        wins over a hand-made edit/ file. One that can't be used stops the take at `cut`, and so
        does one that changed since `inputs` was taken (the take then runs again once settled)."""
        edit, req_dir = proj / "edit", self.requests / slug
        if (not any(os.path.lexists(req_dir / n) for n in ("overlays.json", "script.txt"))
                and "script" not in inputs):
            return
        try:
            if req_dir.is_symlink():
                raise sl.SelectionError("the request folder is a link; it is ignored")
            ov = read_request_bytes(req_dir / "overlays.json", "the overlay request")
            script = read_request_bytes(req_dir / "script.txt", "the script request")
            doc = None
            if ov is not None:
                try:
                    doc = json.loads(ov.decode("utf-8"))
                except (ValueError, UnicodeDecodeError, RecursionError):
                    raise sl.SelectionError("the overlay request is not JSON") from None
                if not isinstance(doc, dict) or not isinstance(doc.get("overlays"), list):
                    raise sl.SelectionError("the overlay request has no overlays list")
                if doc.get("script", "script.txt") != "script.txt":
                    raise sl.SelectionError("the overlay request names a script other than script.txt")
            if script is not None:
                try:
                    script.decode("utf-8")
                except UnicodeDecodeError:
                    raise sl.SelectionError("the script request is not UTF-8") from None
        except sl.SelectionError as e:
            raise Stop("cut", f"the overlay request can't be used: {e}") from None
        # The bytes installed must be the ones `inputs` hashed (contract 4.1): a video_apply that
        # lands while the take runs would otherwise give a ready render its inputs don't describe.
        got_ov = (hashlib.sha256(ov).hexdigest() if ov is not None
                  else sha_or_none(edit / "overlays.json"))
        got_script = hashlib.sha256(script).hexdigest() if script is not None else None
        if self.settling(slug) or got_ov != inputs.get("overlays") or got_script != inputs.get("script"):
            raise Stop("cut", CHANGED)
        if doc is not None and not text_only(doc["overlays"]):
            raise Stop("cut", "overlay request is not text-only")
        edit.mkdir(parents=True, exist_ok=True)
        for name, data in (("script.txt", script), ("overlays.json", ov)):
            if data is None:
                continue
            p = edit / name
            if p.is_symlink() or not p.is_file() or p.read_bytes() != data:
                if p.is_symlink():
                    p.unlink()
                write_bytes(p, data)

    def plan_check(self, slug, proj):
        """plan-check.json and the contact sheet for a take with a plan.json marker; the state's
        `plan_check` value, or None without a marker. Nothing here stops or fails the take."""
        try:
            marker = self.plan_marker(slug)
            if marker is None:
                return None
            return self._plan_check(slug, proj, marker)
        except Exception as e:   # noqa: BLE001  (a broken check must never touch the review state)
            self.log(f"{slug}: plan check failed: {clean_line(str(e), 160)}")
            return {"status": "failed", "file": None, "stills": 0}

    def _plan_check(self, slug, proj, marker):
        ev, folder, req = proj / "evidence", self.renders / slug, self.requests / slug
        ev.mkdir(parents=True, exist_ok=True)
        out = ev / "plan-check.json"
        out.unlink(missing_ok=True)
        rj = read_json(folder / "render.json")
        rj = rj if isinstance(rj, dict) else None
        edl = read_json(proj / "edit" / "edl.json")
        edl = edl if isinstance(edl, dict) else None
        problems = []

        try:
            pl = self.roughcut("plan-lines", slug, "review")
        except Fail:
            pl = None
        lines_ok = (isinstance(pl, dict) and pl.get("status") == "ok"
                    and all(type(pl.get(k)) is int for k in ("total", "kept"))
                    and isinstance(pl.get("kept_lines"), list)
                    and all(type(n) is int for n in pl["kept_lines"]))
        if not lines_ok and not (isinstance(pl, dict) and pl.get("status") == "no_script"):
            problems.append(PLAN_PROBLEMS[0])
        script = {"total": pl["total"] if lines_ok else "unknown", "kept": pl["kept"] if lines_ok else "unknown",
                  "listed_cut": "unknown", "neither": "unknown"}
        want_sha = marker.get("script_sha256")
        if want_sha and want_sha == sha_or_none(proj / "edit" / "script.txt"):
            cut_lines = set(marker.get("cut_lines") or [])
            script["listed_cut"] = len(cut_lines)
            if lines_ok:
                kept = set(pl["kept_lines"])
                script["neither"] = sum(1 for n in range(1, pl["total"] + 1) if n not in kept and n not in cut_lines)

        def asked_count(name, key):
            """The count in a request: 0 without the file (nothing was asked), "unknown" if unreadable."""
            try:
                doc = read_request(req / name, "the request")
            except sl.SelectionError:
                return "unknown"
            if doc is None:
                return None
            return len(doc[key]) if isinstance(doc, dict) and isinstance(doc.get(key), list) else "unknown"

        ov_asked = asked_count("overlays.json", "overlays")
        ov_asked = "unknown" if ov_asked is None else ov_asked      # a hand-made edit/overlays.json
        placed = len(edl.get("overlays") or []) if edl is not None else "unknown"
        dropped = ov_asked - placed if type(ov_asked) is int and type(placed) is int else "unknown"
        if type(dropped) is int and dropped > 0:
            problems.append(PLAN_PROBLEMS[1])

        th_asked = (3 if os.path.lexists(req / "thumbnail.json")
                    else 1 if os.path.lexists(proj / "edit" / "thumbnail.json") else 0)
        th = (rj or {}).get("thumbnails")
        made = ("unknown" if rj is None else
                len(th.get("files") or []) if isinstance(th, dict) and th.get("status") == "present" else 0)
        if type(made) is int and made < th_asked:
            problems.append(PLAN_PROBLEMS[2])

        ch_asked = asked_count("selection.json", "chapters")
        ch_asked = 0 if ch_asked is None else ch_asked
        published = "unknown" if rj is None else len(rj.get("chapters") or [])
        if type(ch_asked) is int and type(published) is int and published < ch_asked:
            problems.append(PLAN_PROBLEMS[3])
        cues = "unknown" if rj is None else ((rj.get("music") or {}).get("cues") or 0)
        if rj is None:
            problems.append(PLAN_PROBLEMS[4])

        write_json(out, {"schema": PLAN_CHECK_SCHEMA, "take": slug, "slug": marker["slug"],
                         "master_sha256": sha_or_none(folder / "master.mp4"),
                         "created_at": now_iso(self.clock()), "script": script,
                         "overlays": {"asked": ov_asked, "placed": placed, "dropped": dropped},
                         "thumbnails": {"asked": th_asked, "made": made}, "music": {"cues": cues},
                         "chapters": {"asked": ch_asked, "published": published}, "problems": problems})
        stills = self.contact_sheet(proj, folder, rj, edl)
        return {"status": "ok" if stills is not None else "failed", "file": "evidence/plan-check.json",
                "stills": stills or 0}

    def contact_sheet(self, proj, folder, rj, edl):
        """evidence/contact/NN-<kind>-<ms7>.jpg and evidence/contact.json from the published
        master, only while its sha is render.json's (the leak-gated file). The number of stills,
        or None when there is no such master."""
        ev = proj / "evidence"
        cdir = ev / "contact"
        if cdir.is_symlink() or (cdir.exists() and not cdir.is_dir()):
            cdir.unlink()
        shutil.rmtree(cdir, ignore_errors=True)
        (ev / "contact.json").unlink(missing_ok=True)
        master = folder / "master.mp4"
        master_sha = sha_or_none(master)
        if rj is None or master_sha is None or master_sha != rj.get("sha256"):
            return None
        cdir.mkdir()
        edl = edl or {}
        stills, missing = [], []
        times = contact_times(rj.get("duration_s"), edl.get("overlays") or [], edl.get("chapters") or [])
        for n, (t, kind, ref) in enumerate(times, 1):
            name = f"{n:02d}-{kind}-{round(t * 1000):07d}.jpg"
            dest = cdir / name
            argv = [self.cfg["ffmpeg"], "-nostdin", "-hide_banner", "-v", "error", "-y", "-ss", f"{t:.3f}",
                    "-i", str(master), "-frames:v", "1", "-vf", CONTACT_FILTER, "-q:v", "5",
                    "-f", "image2", "-c:v", "mjpeg", str(dest)]
            code, _, _ = self.run_cmd(argv, 300, cwd=str(self.root / "state"))
            try:
                st = os.lstat(dest)
                good = code == 0 and st.st_mode & 0o170000 == 0o100000 and 0 < st.st_size <= CONTACT_MAX_BYTES
            except OSError:
                good = False
            if good:
                os.chmod(dest, 0o644)
                stills.append({"file": name, "kind": kind, "t": t, "ref": ref})
            else:
                if os.path.lexists(dest):
                    os.unlink(dest)
                missing.append(name)
        write_json(ev / "contact.json", {"schema": CONTACT_SCHEMA, "master_sha256": master_sha,
                                         "stills": stills, "missing": missing})
        return len(stills)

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

    def thumbnails(self, slug, proj, folder, master):
        """#28's `jorah-graphics thumbnails` from edit/thumbnail.json (the text and the frame), its
        6 s check clip through the leak gate, and only on pass thumbnail-1..3 into the render
        folder. Anything else is recorded as missing or blocked; the cut is published either way.
        With the director's requests/<take>/thumbnail.json (three specs) see thumbnail_set."""
        g = self.cfg["graphics"]
        if not g:
            return {"status": "missing", "reason": "no graphics command configured"}
        if os.path.lexists(self.requests / slug / "thumbnail.json"):
            return self.thumbnail_set(slug, proj, folder, master)
        spec = read_json(proj / "edit" / "thumbnail.json")
        if spec is None:
            return {"status": "missing", "reason": "no edit/thumbnail.json (the text and the frame) yet"}
        bad = thumb_spec_problem(spec)
        if bad:
            return {"status": "missing", "reason": f"edit/thumbnail.json: {bad}"}
        work = proj / "render" / "thumbnails"
        bad, rec = self.thumb_run(proj, spec, master, work, "thumbnails-leak-gate.json")
        if bad:
            return bad
        names = [f"thumbnail-{i}.jpg" for i in (1, 2, 3)]
        files = {}
        for n in names:
            shutil.copyfile(work / n, folder / n)
            os.chmod(folder / n, 0o644)
            files[n] = sha256_file(folder / n)
        write_json(folder / "thumbnails-gates.json", rec)
        return {"status": "present", "files": names, "sha256": files, "leak_gate": "pass"}

    def thumbnail_set(self, slug, proj, folder, master):
        """Three graphics runs, one per spec, into render/thumbnails-<i>/, each check clip through
        the leak gate; thumbnail-<i>.jpg comes from run i (the bleed, panel and zoom layouts).
        All three must pass, or the set is blocked."""
        try:
            data = read_request_bytes(self.requests / slug / "thumbnail.json", "the thumbnail request")
            try:
                doc = None if data is None else json.loads(data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError, RecursionError):
                raise sl.SelectionError("the thumbnail request is not JSON") from None
        except sl.SelectionError as e:
            return {"status": "missing", "reason": f"requests thumbnail.json: {e}"}
        want = self.state["takes"].get(slug, {}).get("inputs", {}).get("thumbnail_set")
        if (hashlib.sha256(data).hexdigest() if data is not None else None) != want:
            raise Stop("publish", CHANGED)
        bad = thumb_set_problem(doc)
        if bad:
            return {"status": "missing", "reason": f"requests thumbnail.json: {bad}"}
        recs = []
        for i, spec in enumerate(doc["specs"], 1):
            bad, rec = self.thumb_run(proj, spec, master, proj / "render" / f"thumbnails-{i}",
                                      f"thumbnails-leak-gate-{i}.json")
            if bad:
                return bad
            recs.append(rec)
        names = [f"thumbnail-{i}.jpg" for i in (1, 2, 3)]
        files = {}
        for i, n in enumerate(names, 1):
            shutil.copyfile(proj / "render" / f"thumbnails-{i}" / n, folder / n)
            os.chmod(folder / n, 0o644)
            files[n] = sha256_file(folder / n)
        write_json(folder / "thumbnails-gates.json", {"set": recs})
        return {"status": "present", "files": names, "sha256": files, "leak_gate": "pass"}

    def thumb_run(self, proj, spec, master, work, gate_name):
        """One `jorah-graphics thumbnails` run for one spec and its check clip's leak gate:
        (None, the gate's record) on pass, else (the missing or blocked result, None)."""
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        argv = list(self.cfg["graphics"]) + ["thumbnails", "--frame", str(master), "--at", repr(float(spec["at"])),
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
            return {"status": "missing", "reason": f"the thumbnail command failed: {clean_line(err, 160)}"}, None
        rec = self.leak_gate(proj, check, check_srt, gate_name)
        if rec.get("status") != "pass" or rec.get("hits"):
            return {"status": "blocked", "leak_gate": rec.get("status") if rec.get("status") in
                    ("fail", "unknown") else "unknown",
                    "reason": "the leak gate did not pass the thumbnails' check clip"}, None
        return None, rec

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
            thumbs = self.thumbnails(slug, proj, partial, master)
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
            chapters = edl.get("chapters") or []
            if chapters and self.plan_marker(slug) is not None:
                # Marker takes only (contract 2.7): an old edit/selection.json with chapters keeps
                # today's render.json.
                try:
                    render["chapters"] = [{"t": round(float(c["at"]), 3), "title": str(c["title"])}
                                          for c in chapters]
                except (KeyError, TypeError, ValueError):
                    raise Stop("publish", "the EDL's chapters can't be read") from None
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
