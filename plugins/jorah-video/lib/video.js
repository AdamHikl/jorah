// jorah-video: path rules, the worker state shaped for Jorah, and the cut request (#26).
//
// Every path is <root>/<fixed dir>/<take>/<fixed file>. The take name must match the worker's own
// rule, and every component under the root is lstat-ed: a symlink anywhere refuses the call, so a
// planted link can't make these tools read or write outside the media root.

import { closeSync, constants, fstatSync, lstatSync, mkdirSync, openSync, readdirSync, readSync, renameSync, unlinkSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { randomBytes } from "node:crypto";

export const TAKE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/;
export const PID = /^p\d{4,6}$/;
export const STAGES = ["intake", "transcribe", "cut", "render", "leak_gate", "publish", "review"];
export const STATES = ["waiting", "working", "ready", "stopped", "failed"];
const GATE_NAME = /^[a-z0-9_]{1,40}$/;
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$/;
const SELECTION = "jorah-video/selection@1";
const PHRASES = "jorah-video/phrases@1";
const WORKER = "jorah-media/worker@1";
const MAX_JSON = 8 * 1024 * 1024;

export class VideoError extends Error {}

/** <root>/<parts…>, refusing a symlink or a non-directory on the way; the last part may be absent. */
export function safePath(root, parts) {
  let p = root;
  for (const [i, part] of parts.entries()) {
    if (typeof part !== "string" || part === "" || part.includes("/") || part === "." || part === "..")
      throw new VideoError("bad path");
    p = join(p, part);
    let st;
    try { st = lstatSync(p); } catch (e) {
      if (e.code === "ENOENT") return p;
      throw new VideoError("unreadable");
    }
    if (st.isSymbolicLink()) throw new VideoError(`${parts.slice(0, i + 1).join("/")} is a link; refused`);
    if (i < parts.length - 1 && !st.isDirectory()) throw new VideoError("bad path");
  }
  return p;
}

/** A regular file, no link, at most max bytes → {bytes, truncated}, or null when it isn't there.
 * O_NONBLOCK so a FIFO is refused by the fstat instead of waited on. */
export function readBytes(path, max) {
  let fd;
  try { fd = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK); } catch (e) {
    if (e.code === "ENOENT") return null;
    throw new VideoError(e.code === "ELOOP" ? "a link; refused" : "unreadable");
  }
  try {
    const st = fstatSync(fd);
    if (!st.isFile()) throw new VideoError("not a regular file");
    const n = Math.min(st.size, max + 1);
    const buf = Buffer.alloc(n);
    let got = 0;
    while (got < n) { const r = readSync(fd, buf, got, n - got, got); if (!r) break; got += r; }
    return { bytes: buf.subarray(0, Math.min(got, max)), truncated: st.size > max || got > max };
  } finally { closeSync(fd); }
}

/** A regular file, no link, at most max bytes → its text, or null when it isn't there. */
export function readCapped(path, max) {
  const r = readBytes(path, max);
  return r && { text: r.bytes.toString("utf8"), truncated: r.truncated };
}

function readJson(path) {
  const r = readCapped(path, MAX_JSON);
  if (r === null) return null;
  if (r.truncated) throw new VideoError("too large");
  try { return JSON.parse(r.text); } catch { throw new VideoError("not JSON"); }
}

const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const int = (v) => (Number.isInteger(v) && v >= 0 ? v : null);
const iso = (v) => (typeof v === "string" && ISO.test(v) ? v : null);

/** One take of state/worker.json → fixed fields only: enums, numbers, times. The worker's message
 * can carry tool output (file names, a leak-gate hit), so it never reaches Jorah: Studio shows it. */
export function shapeTake(t) {
  t = t && typeof t === "object" ? t : {};
  const stage = STAGES.includes(t.stage) ? t.stage : "unknown";
  const state = STATES.includes(t.state) ? t.state : "unknown";
  const out = { stage, state, updated_at: iso(t.updated_at), attempts: int(t.attempts),
    review_ready: state === "ready" && t.review_ready === true };
  const c = t.cut;
  if (c && typeof c === "object")
    out.cut = { source: ["auto", "jorah", "existing"].includes(c.source) ? c.source : "unknown",
      segments: int(c.segments), phrases: int(c.phrases), of_phrases: int(c.of_phrases), seconds: num(c.seconds) };
  const lg = t.leak_gate;
  if (lg && typeof lg === "object")
    out.leak_gate = { status: ["pass", "fail", "unknown"].includes(lg.status) ? lg.status : "unknown",
      hits: int(lg.hits), problems: Array.isArray(lg.problems) ? lg.problems.length : null };
  const rg = t.roughcut_gates;
  if (rg && typeof rg === "object")
    out.roughcut_gates = { ok: rg.ok === true,
      not_pass: (Array.isArray(rg.not_pass) ? rg.not_pass : []).filter((x) => typeof x === "string" && GATE_NAME.test(x)).slice(0, 10) };
  const r = t.render;
  if (out.review_ready && r && typeof r === "object") {
    const th = r.thumbnails && typeof r.thumbnails === "object" ? r.thumbnails : {};
    out.render = { duration_s: num(r.duration_s),
      thumbnails: ["present", "missing", "blocked"].includes(th.status) ? th.status : "unknown" };
  }
  if (state === "stopped" || state === "failed" || state === "unknown")
    out.why = "Adam sees the reason in Studio; you see only the stage";
  return out;
}

/** Is the worker's pid alive? true, false, or "unknown". Another user's process answers EPERM. */
export function alive(pid, kill = process.kill.bind(process)) {
  if (!Number.isInteger(pid) || pid <= 1) return "unknown";
  try { kill(pid, 0); return true; } catch (e) {
    if (e.code === "EPERM") return true;
    if (e.code === "ESRCH") return false;
    return "unknown";
  }
}

/** state/worker.json → {worker, takes} or {unknown: why}. take narrows to one. */
export function status(root, take, kill) {
  let st;
  try { st = readJson(safePath(root, ["state", "worker.json"])); } catch (e) {
    return { unknown: `the worker's state can't be read (${e.message})` };
  }
  if (st === null) return { unknown: "the media worker hasn't written its state (not installed or not started)" };
  if (!st || st.schema !== WORKER || !st.takes || typeof st.takes !== "object")
    return { unknown: "the worker's state is in a shape this tool doesn't read" };
  const w = st.worker && typeof st.worker === "object" ? st.worker : {};
  const running = alive(w.pid, kill);
  const worker = { running, started_at: iso(w.started_at), heartbeat_at: iso(w.heartbeat_at) };
  const names = Object.keys(st.takes).filter((k) => TAKE.test(k)).sort();
  const takes = {};
  for (const k of names) {
    if (take !== undefined && k !== take) continue;
    const t = st.takes[k];
    takes[k] = shapeTake(t);
    takes[k].music = shapeMusic(root, k, t && typeof t === "object" ? t.music : undefined);
    if (t && typeof t === "object" && "plan_check" in t) takes[k].plan_check = shapePlanCheckState(t.plan_check);
  }
  const out = { worker, music_shelf: shelfSummary(root), takes };
  if (running !== true) out.unknown = running === false
    ? "the media worker isn't running: a take shown as working is not moving"
    : "can't tell whether the media worker is running";
  if (take !== undefined && !takes[take]) out.take_unknown = "the worker hasn't seen this take";
  return out;
}

/** edit/takes_packed.md, capped. */
export function transcript(root, take, max) {
  const r = readCapped(safePath(root, ["projects", take, "edit", "takes_packed.md"]), max);
  if (r === null) throw new VideoError("this take has no transcript yet (the worker's transcribe stage writes it)");
  return r;
}

/** edit/phrases.json → the phrase list. */
export function phrases(root, take) {
  const d = readJson(safePath(root, ["projects", take, "edit", "phrases.json"]));
  if (d === null) throw new VideoError("this take has no phrases yet (the worker's transcribe stage writes them)");
  if (!d || d.schema !== PHRASES || !Array.isArray(d.phrases)) throw new VideoError("edit/phrases.json is not jorah-video/phrases@1");
  for (const p of d.phrases)
    if (!p || typeof p.id !== "string" || !PID.test(p.id) || typeof p.clip !== "string")
      throw new VideoError("edit/phrases.json holds a malformed phrase");
  if (!d.phrases.length) throw new VideoError("the transcript has no phrases");
  return d.phrases;
}

/** Ordered phrase IDs → segments of consecutive phrases of one clip (as the worker's Phrases.runs). */
export function segmentsFor(ids, list) {
  if (!Array.isArray(ids) || !ids.length) throw new VideoError("phrase_ids must be a non-empty list");
  const byId = new Map(), pos = new Map(), counts = new Map();
  for (const p of list) {
    byId.set(p.id, p);
    pos.set(p.id, counts.get(p.clip) ?? 0);
    counts.set(p.clip, pos.get(p.id) + 1);
  }
  const seen = new Set();
  const segs = [];
  for (const id of ids) {
    if (typeof id !== "string" || !byId.has(id)) throw new VideoError(`unknown phrase ID ${JSON.stringify(String(id).slice(0, 12))}`);
    if (seen.has(id)) throw new VideoError(`phrase ${id} is listed twice`);
    seen.add(id);
    const last = segs.at(-1)?.at(-1);
    if (last && byId.get(last).clip === byId.get(id).clip && pos.get(id) === pos.get(last) + 1) segs.at(-1).push(id);
    else segs.push([id]);
  }
  return segs;
}

/** Writes requests/<take>/selection.json atomically (0644, so the worker's user reads it). */
export function writeRequest(root, take, segs, now = new Date()) {
  const reqs = safePath(root, ["requests"]);
  let st;
  try { st = lstatSync(reqs); } catch { throw new VideoError("requests/ is missing (the install's worker part makes it)"); }
  if (!st.isDirectory()) throw new VideoError("requests/ is not a folder");
  const dir = safePath(root, ["requests", take]);
  try { mkdirSync(dir, { mode: 0o755 }); } catch (e) { if (e.code !== "EEXIST") throw new VideoError("can't make the request folder"); }
  const dest = safePath(root, ["requests", take, "selection.json"]);
  const body = { schema: SELECTION, author: "jorah", requested_at: now.toISOString(),
    segments: segs.map((ids) => ({ phrase_ids: ids, beat: "", reason: "" })) };
  const tmp = join(dir, `.selection.${randomBytes(6).toString("hex")}.tmp`);
  writeFileSync(tmp, JSON.stringify(body, null, 1) + "\n", { mode: 0o644, flag: "wx" });
  renameSync(tmp, dest);
  return body;
}

// ---- The director flow (ADR 0016): workspace readers, request files, the music shelf ----

export const SLUG = /^[a-z0-9][a-z0-9-]{0,47}$/;
export const MOOD = /^[a-z0-9][a-z0-9-]{0,31}$/;
export const WORKSPACE_MAX = 64 * 1024;
const AUDIO_EXT = [".mp3", ".wav", ".m4a", ".flac"];
// roughcut music.py REJECT_KEYS: the only rejection counts video_status passes on.
export const REJECT_KEYS = ["no_record", "missing_file", "hash_mismatch", "vocals", "vocals_unknown", "unmeasured", "too_short", "recent"];
const MAX_SHELF_MOODS = 50;

/** Strict UTF-8: bad bytes throw. The BOM is kept, as Python's decode keeps it. */
export function utf8(bytes) {
  try { return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes); } catch {
    throw new VideoError("not UTF-8");
  }
}

/** <ws>/<parts…> in the workspace → its bytes, or null when it isn't there. Every part is lstat-ed
 * (a link refuses), the last must be a regular file, and a file over max refuses (never cut short). */
export function readWorkspaceFile(ws, parts, max = WORKSPACE_MAX) {
  const path = safePath(ws, parts);
  let st;
  try { st = lstatSync(path); } catch (e) {
    if (e.code === "ENOENT") return null;
    throw new VideoError("unreadable");
  }
  if (!st.isFile()) throw new VideoError("not a regular file");
  const r = readBytes(path, max);
  if (r === null) return null;
  if (r.truncated) throw new VideoError("too large");
  return r.bytes;
}

/** A small JSON file in the media root → the parsed value, null when absent; VideoError otherwise. */
export function readMediaJson(root, parts, max = 256 * 1024) {
  const r = readBytes(safePath(root, parts), max);
  if (r === null) return null;
  if (r.truncated) throw new VideoError("too large");
  try { return JSON.parse(utf8(r.bytes)); } catch { throw new VideoError("not JSON"); }
}

/** requests/<take>/, made when missing (requests/ itself is the install's). */
export function requestDir(root, take) {
  const reqs = safePath(root, ["requests"]);
  let st;
  try { st = lstatSync(reqs); } catch { throw new VideoError("requests/ is missing (the install's worker part makes it)"); }
  if (!st.isDirectory()) throw new VideoError("requests/ is not a folder");
  return makeDir(root, ["requests", take]);
}

/** <base>/<parts…> as a real folder: a missing one is made (not recursively) and lstat-ed again. */
export function makeDir(base, parts) {
  const dir = safePath(base, parts);
  try { mkdirSync(dir, { mode: 0o755 }); } catch (e) { if (e.code !== "EEXIST") throw new VideoError("can't make a folder"); }
  const st = lstatSync(dir);
  if (st.isSymbolicLink() || !st.isDirectory()) throw new VideoError("bad path");
  return dir;
}

/** Writes dir/name atomically: a new temp file (wx, 0644) renamed over the name. */
export function writeAtomic(dir, name, data) {
  const tmp = join(dir, `.${name}.${randomBytes(6).toString("hex")}.tmp`);
  try {
    writeFileSync(tmp, data, { mode: 0o644, flag: "wx" });
    renameSync(tmp, join(dir, name));
  } catch {
    try { unlinkSync(tmp); } catch { /* already gone */ }
    throw new VideoError(`can't write ${name}`);
  }
}

/** A request file as the worker reads them: JSON with 1-space indent and a final newline. */
export const requestBytes = (body) => JSON.stringify(body, null, 1) + "\n";

function moodSlug(name) {
  const s = name.trim().toLowerCase().replaceAll(" ", "-");
  return MOOD.test(s) ? s : null;
}

const realDir = (p) => { try { const st = lstatSync(p); return st.isDirectory() && !st.isSymbolicLink(); } catch { return false; } };

/** music/<licence>/<mood>/*.{mp3,wav,m4a,flac} → Map(mood → tracks), across licences. Links are
 * skipped, as roughcut skips them. Throws VideoError when the shelf can't be read. */
export function musicShelf(root) {
  const dir = safePath(root, ["music"]);
  if (!realDir(dir)) throw new VideoError("the music shelf can't be read");
  const counts = new Map();
  try {
    for (const lic of readdirSync(dir).sort()) {
      const ld = join(dir, lic);
      if (!realDir(ld)) continue;
      for (const mood of readdirSync(ld).sort()) {
        const md = join(ld, mood);
        const m = moodSlug(mood);
        if (!m || !realDir(md)) continue;
        let n = 0;
        for (const f of readdirSync(md)) {
          if (!AUDIO_EXT.some((x) => f.toLowerCase().endsWith(x))) continue;
          try { if (lstatSync(join(md, f)).isFile()) n += 1; } catch { /* gone */ }
        }
        counts.set(m, (counts.get(m) ?? 0) + n);
      }
    }
  } catch (e) {
    if (e instanceof VideoError) throw e;
    throw new VideoError("the music shelf can't be read");
  }
  return counts;
}

/** video_status's music_shelf: [{mood, tracks}] (at most 50 moods) or "unknown". */
export function shelfSummary(root) {
  try {
    return [...musicShelf(root)].sort(([a], [b]) => (a < b ? -1 : 1)).slice(0, MAX_SHELF_MOODS)
      .map(([mood, tracks]) => ({ mood, tracks }));
  } catch (e) {
    if (!(e instanceof VideoError)) throw e;
    return "unknown";
  }
}

/** A take's music for video_status: the brief's presence and state.music, shaped; or "unknown". */
export function shapeMusic(root, take, m) {
  let brief;
  try { lstatSync(safePath(root, ["requests", take, "music.json"])); brief = "present"; } catch (e) {
    if (e?.code !== "ENOENT") return "unknown";
    brief = "absent";
  }
  if (m === undefined || m === null) return { brief, candidates: null, pick: "absent", rejected: {} };
  if (typeof m !== "object" || Array.isArray(m)) return "unknown";
  const rejected = {};
  if (m.rejected && typeof m.rejected === "object")
    for (const k of REJECT_KEYS) if (Number.isInteger(m.rejected[k]) && m.rejected[k] >= 0) rejected[k] = m.rejected[k];
  return { brief,
    candidates: Number.isInteger(m.candidates) && m.candidates >= 0 && m.candidates <= 5 ? m.candidates : null,
    pick: m.pick === "none" ? "none" : Number.isInteger(m.pick) && m.pick >= 1 && m.pick <= 5 ? m.pick : "absent",
    rejected };
}

/** state.plan_check → {status, stills}; the worker's reason text never passes. */
export function shapePlanCheckState(pc) {
  if (!pc || typeof pc !== "object") return { status: "unknown", stills: null };
  return { status: ["ok", "failed"].includes(pc.status) ? pc.status : "unknown",
    stills: Number.isInteger(pc.stills) && pc.stills >= 0 && pc.stills <= 40 ? pc.stills : null };
}
