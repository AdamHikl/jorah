"""What Studio mode reads and writes under the media root (docs/contracts/jorah-studio-v1.md).

Reads: the intake status (#25), the media worker's state (#26), each project's rough-cut files
(#27), the leak gate (#29) and the newest upload pack in the outbox (#31). Writes: only edit/overrides.json and edit/notes.json, after
checking them. A file that is missing or unreadable is reported as unknown, never as empty.
"""
import json
import os
import re
import tempfile
from pathlib import Path

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
CLIP = re.compile(r"^c[0-9]{2}$")
PHRASE = re.compile(r"^p[0-9]{4,6}$")
NOTE_ID = re.compile(r"^[a-z0-9]{1,24}$")
THUMB = re.compile(r"^thumbnail-[1-3]\.(jpg|jpeg|png)$")
PACK_DIR = re.compile(r"^(\d{4}-\d{2}-\d{2})-([a-z0-9-]+)$")
MAX_NOTES = 500
MAX_NOTE_TEXT = 500
MAX_PAD_MS = 2000


class Refused(ValueError):
    """A write that doesn't pass the checks. The message names the problem, never file contents."""


class Unreadable(Exception):
    pass


def read_json(path):
    """→ the parsed JSON, None if the file doesn't exist; raises Unreadable otherwise."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Unreadable(f"{Path(path).name} can't be read ({e.__class__.__name__})") from None
    try:
        return json.loads(text)
    except ValueError:
        raise Unreadable(f"{Path(path).name} isn't valid JSON") from None


def write_json_atomic(path, obj):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def video_of(slug):
    """`intro-video-3` → `intro-video`: the takes of one video share a name."""
    m = re.match(r"^(.+)-[0-9]+$", slug)
    return m.group(1) if m else slug


WORKER_STAGES = ("intake", "transcribe", "cut", "render", "leak_gate", "publish", "review")
WORKER_STATES = ("waiting", "working", "ready", "stopped", "failed")


def _s(v, cap=300):
    return "".join(c for c in v if c.isprintable())[:cap] if isinstance(v, str) else None


def _pid_alive(pid):
    """True / False, or None when it can't be told."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def worker_take(t):
    """One take of state/worker.json, shaped: the fields Studio shows, strings capped. A stage or
    state this reader doesn't know shows as unknown, never as ready."""
    stage = t.get("stage") if t.get("stage") in WORKER_STAGES else "unknown"
    state = t.get("state") if t.get("state") in WORKER_STATES else "unknown"
    out = {"stage": stage, "state": state, "message": _s(t.get("message")) or "",
           "updated_at": _s(t.get("updated_at"), 40),
           "review_ready": state == "ready" and t.get("review_ready") is True}
    cut = t.get("cut")
    if isinstance(cut, dict):
        out["cut"] = {"source": _s(cut.get("source"), 20),
                      "segments": cut.get("segments") if isinstance(cut.get("segments"), int) else None,
                      "seconds": cut.get("seconds") if isinstance(cut.get("seconds"), (int, float)) else None}
    lg = t.get("leak_gate")
    if isinstance(lg, dict):
        out["leak_gate"] = {"status": lg.get("status") if lg.get("status") in ("pass", "fail", "unknown") else "unknown",
                            "hits": lg.get("hits") if isinstance(lg.get("hits"), int) else None,
                            "problems": [_s(x, 200) for x in lg.get("problems") or [] if isinstance(x, str)][:5]}
    rg = t.get("roughcut_gates")
    if isinstance(rg, dict):
        out["roughcut_gates"] = {"ok": rg.get("ok") is True,
                                 "not_pass": [_s(x, 80) for x in rg.get("not_pass") or [] if isinstance(x, str)][:10]}
    r = t.get("render")
    if isinstance(r, dict) and out["review_ready"]:
        th = r.get("thumbnails") if isinstance(r.get("thumbnails"), dict) else {}
        out["render"] = {"folder": _s(r.get("folder"), 120),
                         "duration_s": r.get("duration_s") if isinstance(r.get("duration_s"), (int, float)) else None,
                         "thumbnails": th.get("status") if th.get("status") in ("present", "missing", "blocked") else "unknown",
                         "thumbnails_reason": _s(th.get("reason"), 200)}
    return out


class Store:
    def __init__(self, root):
        self.root = Path(root)

    def project_dir(self, slug):
        if not SLUG.match(slug or ""):
            return None
        d = self.root / "projects" / slug
        return d if d.is_dir() else None

    # ---- the media worker (#26)

    def worker(self):
        """→ ({take: shaped record}, {heartbeat_at, running}, problem or None)."""
        try:
            st = read_json(self.root / "state" / "worker.json")
        except Unreadable as e:
            return {}, None, str(e)
        if st is None:
            return {}, None, "the media worker hasn't written worker.json (not installed or not started)"
        if not isinstance(st, dict) or st.get("schema") != "jorah-media/worker@1" or not isinstance(st.get("takes"), dict):
            return {}, None, "worker.json in a shape this endpoint doesn't read"
        w = st.get("worker") if isinstance(st.get("worker"), dict) else {}
        running = _pid_alive(w.get("pid"))
        info = {"heartbeat_at": _s(w.get("heartbeat_at"), 40), "started_at": _s(w.get("started_at"), 40),
                "running": "unknown" if running is None else running}
        takes = {k: worker_take(v) for k, v in st["takes"].items() if SLUG.match(k) and isinstance(v, dict)}
        problem = None if running is not False else \
            "the media worker isn't running; a take shown as working is not moving"
        return takes, info, problem

    # ---- the project list

    def projects(self):
        intake, intake_problem = {}, None
        free = "unknown"
        try:
            status = read_json(self.root / "state" / "status.json")
            if status is None:
                intake_problem = "the intake daemon hasn't written status.json"
            elif not isinstance(status, dict) or status.get("schema") != "jorah-media/status@1":
                intake_problem = "status.json in a shape this endpoint doesn't read"
            else:
                free = status.get("free_bytes", "unknown")
                for t in status.get("takes") or []:
                    if isinstance(t, dict) and isinstance(t.get("take"), str):
                        intake[t["take"]] = t
        except Unreadable as e:
            intake_problem = str(e)

        worker, winfo, wproblem = self.worker()
        slugs = set(k for k in intake if SLUG.match(k)) | set(worker)
        pdir = self.root / "projects"
        if pdir.is_dir():
            slugs |= {p.name for p in pdir.iterdir() if p.is_dir() and SLUG.match(p.name)}

        out = []
        for slug in sorted(slugs):
            t = intake.get(slug)
            rec = {"slug": slug, "intake": (t or {}).get("status") if t else ("unknown" if intake_problem else "settling")}
            if t:
                rec["questions"] = [q for q in t.get("questions") or [] if isinstance(q, str)][:20]
                rec["notes"] = [n for n in t.get("notes") or [] if isinstance(n, str)][:20]
                if isinstance(t.get("updated_at"), str):
                    rec["updated_at"] = t["updated_at"]
            cut, why = self._cut_status(slug)
            if cut:
                rec["cut"] = cut
            else:
                rec["cut_unknown"] = why
            if slug in worker:
                rec["worker"] = worker[slug]
            out.append(rec)
        body = {"schema": "jorah-studio/projects@1", "free_bytes": free if isinstance(free, (int, float)) else "unknown",
                "projects": out}
        if intake_problem:
            body["intake_unknown"] = intake_problem
        if winfo:
            body["worker"] = winfo
        if wproblem:
            body["worker_unknown"] = wproblem
        return body

    def _cut_status(self, slug):
        d = self.project_dir(slug)
        if d is None:
            return None, "no rough cut yet"
        try:
            state = read_json(d / "state.json")
        except Unreadable as e:
            return None, str(e)
        if not isinstance(state, dict) or not isinstance(state.get("status"), str):
            return None, "no rough cut yet" if state is None else "state.json in a shape this endpoint doesn't read"
        return state["status"], None

    # ---- one project

    def _take(self, slug, proj):
        """→ (take.json dict or None, reason). The take is state.json's, else the slug itself."""
        take = slug
        try:
            state = read_json(proj / "state.json") if proj else None
            if isinstance(state, dict) and isinstance(state.get("take"), str) and SLUG.match(state["take"]):
                take = state["take"]
        except Unreadable:
            pass
        try:
            t = read_json(self.root / "spool" / take / "take.json")
        except Unreadable as e:
            return None, str(e)
        if not isinstance(t, dict) or not isinstance(t.get("files"), dict):
            return None, "the take isn't in the spool yet" if t is None else "take.json in a shape this endpoint doesn't read"
        return t, None

    def clips(self, slug, proj):
        """→ ({cNN: {status, path, color}}, reason). Clip ids are c01.. over the sorted video files, as in #27.

        color is the intake's reading of the clip (take.json files[rel].color.value: rec709, hlg, pq, …),
        or "unknown". Studio assumes no colour space of its own; proxies are 1080p Rec.709 either way."""
        take, why = self._take(slug, proj)
        if take is None:
            return None, why
        rels = sorted(r for r, i in take["files"].items() if isinstance(i, dict) and i.get("kind") == "video")
        proxies = take.get("proxies") if isinstance(take.get("proxies"), dict) else {}
        out = {}
        for n, rel in enumerate(rels, 1):
            p = proxies.get(rel) if isinstance(proxies.get(rel), dict) else {}
            c = take["files"][rel].get("color")
            color = c.get("value") if isinstance(c, dict) and isinstance(c.get("value"), str) and c.get("value") else "unknown"
            out[f"c{n:02d}"] = {"status": p.get("status") if isinstance(p.get("status"), str) else "unknown",
                                "path": p.get("path") if p.get("status") == "done" else None,
                                "color": color}
        return out, None

    def proxy_path(self, slug, clip):
        """→ the proxy file inside <root>/proxies, or None."""
        if not CLIP.match(clip or ""):
            return None
        clips, _ = self.clips(slug, self.project_dir(slug))
        rec = (clips or {}).get(clip)
        if not rec or not isinstance(rec.get("path"), str):
            return None
        p = Path(rec["path"])
        p = (p if p.is_absolute() else self.root / p).resolve()
        base = (self.root / "proxies").resolve()
        if not p.is_relative_to(base) or not p.is_file() or p.suffix.lower() not in (".mp4", ".mov"):
            return None
        return p

    def bundle(self, slug):
        proj = self.project_dir(slug)
        if proj is None and not (self.root / "spool" / slug).is_dir():
            return None
        unknown = {}
        body = {"schema": "jorah-studio/project@1", "slug": slug}

        clips, why = self.clips(slug, proj)
        if clips is None:
            unknown["clips"] = why
        else:
            body["clips"] = {k: v["status"] for k, v in clips.items()}
            body["colors"] = {k: v["color"] for k, v in clips.items()}

        def part(key, rel, missing):
            if proj is None:
                body[key] = None
                if missing:
                    unknown[key] = "no rough cut yet"
                return
            try:
                body[key] = read_json(proj / rel)
                if body[key] is None and missing:
                    unknown[key] = missing
            except Unreadable as e:
                body[key] = None if missing else {"unreadable": str(e)}
                if missing:
                    unknown[key] = str(e)

        part("phrases", "edit/phrases.json", "the transcript hasn't run")
        part("selection", "edit/selection.json", "Jorah hasn't picked the cut yet")
        part("overrides", "edit/overrides.json", None)
        part("notes", "edit/notes.json", None)
        part("gates", "evidence/gates.json", None)
        try:
            body["leak_gate"] = read_json(self.root / "renders" / slug / "gates.json")
        except Unreadable as e:
            body["leak_gate"] = {"unreadable": str(e)}
        worker, _, wproblem = self.worker()
        if slug in worker:
            body["worker"] = worker[slug]
        else:
            unknown["worker"] = wproblem or "the media worker hasn't seen this take yet"
        if wproblem and slug in worker:
            unknown["worker"] = wproblem
        body["pack"] = self.pack(slug)
        if unknown:
            body["unknown"] = unknown
        return body

    # ---- the upload pack

    def pack_dir(self, slug):
        """The newest `<date>-<name>` folder in the outbox for this take or its video."""
        outbox = self.root / "outbox"
        if not SLUG.match(slug or "") or not outbox.is_dir():
            return None
        names = {slug, video_of(slug)}
        found = [d for d in outbox.iterdir() if d.is_dir() and (m := PACK_DIR.match(d.name)) and m.group(2) in names]
        return max(found, key=lambda d: d.name) if found else None

    def pack(self, slug):
        d = self.pack_dir(slug)
        if d is None:
            return None
        def text(name):
            try:
                return (d / name).read_text(encoding="utf-8")
            except OSError:
                return None
        titles, desc = text("titles.txt"), text("description.txt")
        if titles is None or desc is None:
            return {"unreadable": "titles.txt or description.txt missing"}
        try:
            manifest = read_json(d / "pack.json") or {}
        except Unreadable:
            manifest = {}
        gate = manifest.get("leak_gate") if isinstance(manifest, dict) else None
        return {"name": d.name, "titles": [t for t in titles.splitlines() if t.strip()],
                "description": desc, "tags": (text("tags.txt") or "").strip(),
                "thumbnails": sorted(f.name for f in d.iterdir() if THUMB.match(f.name)),
                "video_sha256": gate.get("sha256") if isinstance(gate, dict) and isinstance(gate.get("sha256"), str) else None}

    def thumbnail_path(self, slug, name):
        d = self.pack_dir(slug)
        if d is None or not THUMB.match(name or ""):
            return None
        p = d / name
        return p if p.is_file() else None

    # ---- writes

    def _phrase_ids(self, proj):
        try:
            ph = read_json(proj / "edit" / "phrases.json")
        except Unreadable as e:
            raise Refused(str(e)) from None
        if not isinstance(ph, dict) or not isinstance(ph.get("phrases"), list):
            raise Refused("no transcript to edit yet")
        return [p["id"] for p in ph["phrases"] if isinstance(p, dict) and isinstance(p.get("id"), str)]

    def put_overrides(self, slug, body):
        proj = self.project_dir(slug)
        if proj is None:
            raise Refused("no such project")
        if not isinstance(body, dict) or body.get("schema") != "jorah-video/overrides@1":
            raise Refused("expected jorah-video/overrides@1")
        if set(body) - {"schema", "cut_phrases", "keep_phrases", "pad_ms"}:
            raise Refused("unexpected keys")
        ids = self._phrase_ids(proj)
        known = set(ids)
        lists = {}
        for key in ("cut_phrases", "keep_phrases"):
            v = body.get(key, [])
            if not isinstance(v, list) or not all(isinstance(i, str) and PHRASE.match(i) for i in v):
                raise Refused(f"{key} must be a list of phrase ids")
            if set(v) - known:
                raise Refused(f"{key} names a phrase that isn't in phrases.json")
            if len(set(v)) != len(v):
                raise Refused(f"{key} repeats a phrase")
            lists[key] = sorted(v, key=ids.index)
        if set(lists["cut_phrases"]) & set(lists["keep_phrases"]):
            raise Refused("a phrase can't be both cut and kept")
        pad = body.get("pad_ms", {})
        if not isinstance(pad, dict):
            raise Refused("pad_ms must be an object")
        for pid, v in pad.items():
            if pid not in known or not (isinstance(v, list) and len(v) == 2 and
                                        all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= MAX_PAD_MS for x in v)):
                raise Refused("pad_ms entries are [before, after] in 0..2000 ms for known phrases")
        out = {"schema": "jorah-video/overrides@1", **lists}
        if pad:
            out["pad_ms"] = pad
        write_json_atomic(proj / "edit" / "overrides.json", out)
        return out

    def put_notes(self, slug, body):
        proj = self.project_dir(slug)
        if proj is None:
            raise Refused("no such project")
        if not isinstance(body, dict) or body.get("schema") != "jorah-video/notes@1" or set(body) - {"schema", "notes"}:
            raise Refused("expected jorah-video/notes@1")
        notes = body.get("notes")
        if not isinstance(notes, list) or len(notes) > MAX_NOTES:
            raise Refused(f"notes must be a list of at most {MAX_NOTES}")
        out, seen = [], set()
        for n in notes:
            if not isinstance(n, dict) or set(n) != {"id", "clip", "t", "text"}:
                raise Refused("each note is {id, clip, t, text}")
            if not (isinstance(n["id"], str) and NOTE_ID.match(n["id"])) or n["id"] in seen:
                raise Refused("note ids are short, lowercase and unique")
            if not (isinstance(n["clip"], str) and CLIP.match(n["clip"])):
                raise Refused("a note's clip is cNN")
            t = n["t"]
            if isinstance(t, bool) or not isinstance(t, (int, float)) or not (0 <= t < 86400):
                raise Refused("a note's time is seconds into the clip")
            text = n["text"]
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_NOTE_TEXT or "\n" in text or "\r" in text:
                raise Refused(f"a note's text is one line of 1..{MAX_NOTE_TEXT} characters")
            seen.add(n["id"])
            out.append({"id": n["id"], "clip": n["clip"], "t": round(float(t), 1), "text": text.strip()})
        out.sort(key=lambda n: (n["clip"], n["t"], n["id"]))
        rec = {"schema": "jorah-video/notes@1", "notes": out}
        (proj / "edit").mkdir(exist_ok=True)
        write_json_atomic(proj / "edit" / "notes.json", rec)
        return rec
