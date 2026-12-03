// The director flow (ADR 0016, contract 2.1-2.6, 2.10, 3): video_apply turns one checked step file
// from the workspace into a request for the media worker, video_music writes the track pick, and
// video_review copies the worker's evidence back for the director.
//
// Echo rule: a refusal reason holds fixed words, key names from this code, integer indexes and
// values that already passed their shape check (a phrase id, an integer of at most 4 digits). Never
// a mood, an overlay id, a slug read from a file, an unknown key or any other text from a file.

import { createHash } from "node:crypto";
import { lstatSync, readdirSync, unlinkSync } from "node:fs";
import { join } from "node:path";
import * as v from "./video.js";
import { TextRuleError, checkText, numbersInProof, proofTokens, scriptLines } from "./text-rules.js";

export const STEPS = ["cut", "overlays", "thumbnail", "music"];
const PLAN = "jorah-video/plan@1";
const SELECTION = "jorah-video/selection@1";
const HEX64 = /^[0-9a-f]{64}$/;
const OVERLAY_ID = /^[a-z0-9][a-z0-9_-]{0,31}$/;
const ACCENTS = ["teal", "blue", "green", "amber", "red", "violet"];
export const STILL = /^\d{2}-(hook|overlay|chapter)-\d{7}\.jpg$/;
const STILL_MAX = 200 * 1024;
const MAX_STILLS = 40;
const CAPTIONS_MAX = 6000;
// A copy of the worker's PLAN_PROBLEMS (worker.py): the only problem strings video_review passes.
export const PLAN_PROBLEMS = [
  "roughcut plan-lines failed",
  "an overlay asked for was not placed",
  "fewer thumbnails were made than asked",
  "fewer chapters were published than asked",
  "render.json can't be read",
];

const fail = (reason) => { throw new v.VideoError(reason); };
const isObj = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
// An integer for a reason: at most 4 digits, else a fixed phrase.
const shown = (n) => (Number.isInteger(n) && Math.abs(n) <= 9999 ? String(n) : "more than 9999");

function text(value, field, max, family) {
  try { return checkText(value, field, max, family); } catch (e) {
    if (e instanceof TextRuleError) fail(e.message);
    throw e;
  }
}
function list(value, field, lo, hi) {
  if (!Array.isArray(value) || value.length < lo || value.length > hi) fail(`${field} must be a list of ${lo} to ${hi}`);
  return value;
}
function whole(value, field, lo, hi) {
  if (!Number.isInteger(value)) fail(`${field} must be a whole number`);
  if (value < lo || value > hi) fail(`${field} must be from ${lo} to ${hi}`);
  return value;
}
function number(value, field, lo, hi) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < lo || value > hi)
    fail(`${field} must be a number from ${lo} to ${hi}`);
  return value;
}
function pid(value, field) {
  if (typeof value !== "string" || !v.PID.test(value)) fail(`${field} is not a phrase id`);
  return value;
}
function keys(o, field, allowed) {
  if (!isObj(o)) fail(`${field} must be an object`);
  if (Object.keys(o).some((k) => !allowed.includes(k))) fail(`${field} has an unknown key`);
  return o;
}

// ---- workspace files ----

const observed = (slug, ...rest) => ["youtube", slug, "observed", ...rest];

/** steps/<step>.json → the checked object (schema, slug, take, known keys). */
export function readStep(ws, slug, take, step, allowed) {
  let bytes;
  try { bytes = v.readWorkspaceFile(ws, observed(slug, "steps", `${step}.json`)); } catch (e) {
    if (e instanceof v.VideoError) fail("the step file can't be read");
    throw e;
  }
  if (bytes === null) fail("there is no step file for this step");
  let d;
  try { d = JSON.parse(v.utf8(bytes)); } catch (e) {
    if (e instanceof v.VideoError) fail("the step file can't be read");
    fail("the step file is not valid JSON");
  }
  if (!isObj(d)) fail("the step file is not valid JSON");
  if (Object.keys(d).some((k) => !["schema", "slug", "take", ...allowed].includes(k))) fail("the step file has an unknown key");
  if (d.schema !== `jorah-video/step-${step}@1`) fail(`schema must be jorah-video/step-${step}@1`);
  if (d.slug !== slug) fail("the step file names another slug or take");
  if (step === "cut" && d.take === null) fail("the cut step has no selection yet");
  if (d.take !== take) fail("the step file names another slug or take");
  return d;
}

/** observed/<slug>.txt → {bytes, lines}, or null when absent. */
function readScript(ws, slug) {
  let bytes, t;
  try {
    bytes = v.readWorkspaceFile(ws, observed(slug, `${slug}.txt`));
    if (bytes === null) return null;
    t = v.utf8(bytes);
  } catch (e) {
    if (e instanceof v.VideoError) fail("the script can't be read");
    throw e;
  }
  try { return { bytes, lines: scriptLines(t) }; } catch (e) {
    if (e instanceof TextRuleError) fail(e.message);
    throw e;
  }
}

function readProof(ws, slug) {
  let t;
  try {
    const b = v.readWorkspaceFile(ws, observed(slug, "plan.md"));
    if (b === null) fail("plan.md can't be read");
    t = v.utf8(b);
  } catch (e) {
    if (e instanceof v.VideoError) fail("plan.md can't be read");
    throw e;
  }
  const proof = proofTokens(t);
  if (proof === null) fail("plan.md has no ## 2. Proof section");
  return proof;
}

// ---- media-root files ----

/** requests/<take>/plan.json → the marker when valid, else null (an invalid one counts as absent). */
export function readMarker(root, take) {
  let m;
  try { m = v.readMediaJson(root, ["requests", take, "plan.json"], 64 * 1024); } catch (e) {
    if (e instanceof v.VideoError) return null;
    throw e;
  }
  if (!isObj(m) || m.schema !== PLAN || typeof m.slug !== "string" || !v.SLUG.test(m.slug)) return null;
  if ("cut_lines" in m && !(Array.isArray(m.cut_lines) && m.cut_lines.every((n) => Number.isInteger(n) && n >= 1))) return null;
  if ("script_sha256" in m && !(typeof m.script_sha256 === "string" && HEX64.test(m.script_sha256))) return null;
  return m;
}

/** requests/<take>/selection.json → {selected: Set of phrase ids, chapters: count}; refuses without one. */
function readSelection(root, take) {
  let s;
  try { s = v.readMediaJson(root, ["requests", take, "selection.json"], 1024 * 1024); } catch (e) {
    if (e instanceof v.VideoError) fail("apply the cut step first");
    throw e;
  }
  if (!isObj(s) || s.schema !== SELECTION || !Array.isArray(s.segments)) fail("apply the cut step first");
  const selected = new Set();
  for (const seg of s.segments) {
    if (!isObj(seg) || !Array.isArray(seg.phrase_ids)) fail("apply the cut step first");
    for (const id of seg.phrase_ids) if (typeof id === "string" && v.PID.test(id)) selected.add(id);
  }
  return { selected, chapters: Array.isArray(s.chapters) ? s.chapters.length : 0 };
}

// ---- the steps ----

function cutStep(ws, root, d, now) {
  const list_ = v.phrases(root, d.take);
  const where = new Map();
  const perClip = new Map();
  for (const p of list_) {
    const n = perClip.get(p.clip) ?? 0;
    where.set(p.id, { clip: p.clip, n });
    perClip.set(p.clip, n + 1);
  }
  if ("rules" in d) list(d.rules, "rules", 1, 12).forEach((r, i) => text(r, `rules[${i}]`, 200));
  const seen = new Set();
  const segments = list(d.segments, "segments", 1, 200).map((s, i) => {
    keys(s, `segments[${i}]`, ["phrase_ids", "beat", "reason"]);
    const ids = list(s.phrase_ids, `segments[${i}].phrase_ids`, 1, 400);
    ids.forEach((id, j) => {
      pid(id, `segments[${i}].phrase_ids[${j}]`);
      if (!where.has(id)) fail(`segments[${i}].phrase_ids[${j}] is not in the take's transcript`);
    });
    for (let j = 1; j < ids.length; j++) {
      const a = where.get(ids[j - 1]), b = where.get(ids[j]);
      if (a.clip !== b.clip || b.n !== a.n + 1) fail(`segments[${i}] is not consecutive phrases of one clip`);
    }
    ids.forEach((id, j) => {
      if (seen.has(id)) fail(`segments[${i}].phrase_ids[${j}] is listed twice`);
      seen.add(id);
    });
    return { phrase_ids: [...ids], beat: text(s.beat, `segments[${i}].beat`, 80), reason: text(s.reason, `segments[${i}].reason`, 200) };
  });
  const chaptersIn = d.chapters === undefined ? [] : list(d.chapters, "chapters", 0, 30);
  if (chaptersIn.length > 0 && chaptersIn.length < 3) fail("chapters must be 0 or 3 to 30");
  const firsts = segments.map((s) => s.phrase_ids[0]);
  let prev = -1;
  const chapters = chaptersIn.map((c, i) => {
    keys(c, `chapters[${i}]`, ["at_phrase", "title"]);
    pid(c.at_phrase, `chapters[${i}].at_phrase`);
    const seg = firsts.indexOf(c.at_phrase);
    if (seg < 0) fail(`chapters[${i}] must start a segment`);
    if (seg === prev) fail(`chapters[${i}] must start a segment`);
    if (i === 0 && seg !== 0) fail("chapters[0] must start at the first segment");
    if (seg < prev) fail(`chapters[${i}] must follow the segment order`);
    prev = seg;
    return { at_phrase: c.at_phrase, title: text(c.title, `chapters[${i}].title`, 80) };
  });
  if (chapters.length) {
    const proof = readProof(ws, d.slug);
    chapters.forEach((c, i) => {
      if (!numbersInProof(c.title, proof)) fail(`chapters[${i}].title uses a number that isn't in plan.md's Proof`);
    });
  }
  const script = readScript(ws, d.slug);
  const cutLines = d.cut_lines === undefined ? [] : list(d.cut_lines, "cut_lines", 0, 500);
  if (cutLines.length && !script) fail("the script can't be read");
  cutLines.forEach((n, i) => {
    whole(n, `cut_lines[${i}]`, -Infinity, Infinity);
    if (n < 1 || n > script.lines.length) fail(`line ${shown(n)} is outside the script's ${shown(script.lines.length)} lines`);
    if (cutLines.indexOf(n) !== i) fail(`cut_lines[${i}] is listed twice`);
  });
  const marker = { cut_lines: [...cutLines] };
  if (script) marker.script_sha256 = createHash("sha256").update(script.bytes).digest("hex");
  const selection = { schema: SELECTION, author: "director", requested_at: stamp(now), segments, chapters };
  return { marker, files: [["selection.json", v.requestBytes(selection)]] };
}

const stamp = (now) => now.toISOString().replace(/\.\d{3}Z$/, "Z");

// type → [required keys, {key: TEXT cap | a special checker name}]
const OVERLAY_TYPES = {
  title_card: [["title"], { title: 60, kicker: 24, subtitle: 80, accent: "accent" }],
  lower_third: [["name"], { name: 40, role: 48, accent: "accent", side: "side" }],
  number_card: [["figure", "caption"], { figure: 12, caption: 60, kicker: 24, note: 60, accent: "accent" }],
  before_after: [[], { title: 60, before: "pair", after: "pair", rows: "rows", before_label: 16, after_label: 16,
    show: "show", note: 60, accent: "accent" }],
  diagram: [["nodes"], { nodes: "nodes", heading: 60, kicker: 24, accent: "accent", step: "step" }],
  code_callout: [["lines"], { lines: "lines", title: 40, caption: 60, side: "side", step: "step" }],
};
const COMMON = ["id", "type", "from", "to", "duration_s", "lead_s", "tail_s"];

function hasSrc(x) {
  if (Array.isArray(x)) return x.some(hasSrc);
  if (isObj(x)) return Object.entries(x).some(([k, val]) => k === "src" || hasSrc(val));
  return false;
}

function overlayParam(kind, value, field) {
  if (typeof kind === "number") return text(value, field, kind);
  switch (kind) {
    case "accent":
      if (!ACCENTS.includes(value)) fail(`${field} must be one of ${ACCENTS.join(", ")}`);
      return value;
    case "side":
      if (value !== "left" && value !== "right") fail(`${field} must be left or right`);
      return value;
    case "show":
      if (value !== "both" && value !== "before") fail(`${field} must be both or before`);
      return value;
    case "step": return number(value, field, 0, 5);
    case "pair": {
      keys(value, field, ["value", "sub"]);
      const o = { value: text(value.value, `${field}.value`, 60) };
      if ("sub" in value) o.sub = text(value.sub, `${field}.sub`, 60);
      return remap(value, o);
    }
    case "rows":
      return list(value, field, 1, 6).map((r, j) => {
        keys(r, `${field}[${j}]`, ["label", "before", "after"]);
        return remap(r, { label: text(r.label, `${field}[${j}].label`, 48), before: text(r.before, `${field}[${j}].before`, 48),
          after: text(r.after, `${field}[${j}].after`, 48) });
      });
    case "nodes":
      return list(value, field, 2, 6).map((n, j) => {
        keys(n, `${field}[${j}]`, ["label", "sub", "color"]);
        const o = { label: text(n.label, `${field}[${j}].label`, 24) };
        if ("sub" in n) o.sub = text(n.sub, `${field}[${j}].sub`, 40);
        if ("color" in n) o.color = overlayParam("accent", n.color, `${field}[${j}].color`);
        return remap(n, o);
      });
    case "lines":
      return list(value, field, 1, 8).map((l, j) => text(l, `${field}[${j}]`, 60, "code_line"));
    default: throw new Error("unknown overlay parameter kind");
  }
}

// The checked values in the key order the director wrote.
const remap = (orig, checked) => Object.fromEntries(Object.keys(orig).map((k) => [k, checked[k]]));

function overlaysStep(ws, root, d) {
  const sel = readSelection(root, d.take);
  const script = readScript(ws, d.slug);
  if (!script) fail("the script can't be read");
  const ids = new Set();
  const anchor = (a, field) => {
    if (!isObj(a) || Object.keys(a).length !== 1 || !("phrase" in a || "line" in a))
      fail(`${field} must be {"phrase": id} or {"line": n}`);
    if ("phrase" in a) {
      pid(a.phrase, `${field}.phrase`);
      if (!sel.selected.has(a.phrase)) fail(`phrase ${a.phrase} is not in the cut`);
      return { phrase: a.phrase };
    }
    whole(a.line, `${field}.line`, -Infinity, Infinity);
    if (a.line < 1 || a.line > script.lines.length)
      fail(`line ${shown(a.line)} is outside the script's ${shown(script.lines.length)} lines`);
    return { line: a.line };
  };
  const overlays = list(d.overlays, "overlays", 0, 20).map((o, i) => {
    const f = `overlays[${i}]`;
    if (!isObj(o)) fail(`${f} must be an object`);
    if (o.type === "still" || o.type === "insert" || hasSrc(o)) fail("overlays are text only (no still, insert or src)");
    if (typeof o.type !== "string" || !Object.hasOwn(OVERLAY_TYPES, o.type)) fail(`${f}.type must be one of ${Object.keys(OVERLAY_TYPES).join(", ")}`);
    const [required, params] = OVERLAY_TYPES[o.type];
    keys(o, f, [...COMMON, ...Object.keys(params)]);
    if (typeof o.id !== "string" || !OVERLAY_ID.test(o.id)) fail(`${f}.id must be 1-32 of a-z, 0-9, _ or -`);
    if (ids.has(o.id)) fail(`${f}.id is used twice`);
    ids.add(o.id);
    for (const k of required) if (!(k in o)) fail(`${f}.${k} is missing`);
    if (!("from" in o)) fail(`${f}.from is missing`);
    if ("to" in o && "duration_s" in o) fail(`${f} gives both to and duration_s`);
    const out = { id: o.id, type: o.type, from: anchor(o.from, `${f}.from`) };
    if ("to" in o) out.to = anchor(o.to, `${f}.to`);
    if ("duration_s" in o) out.duration_s = number(o.duration_s, `${f}.duration_s`, 1, 60);
    if ("lead_s" in o) out.lead_s = number(o.lead_s, `${f}.lead_s`, 0, 1);
    if ("tail_s" in o) out.tail_s = number(o.tail_s, `${f}.tail_s`, 0, 2);
    for (const [k, kind] of Object.entries(params)) if (k in o) out[k] = overlayParam(kind, o[k], `${f}.${k}`);
    // roughcut's _check_before_after: a pair (both halves) or rows, never both and never neither
    if (o.type === "before_after") {
      const pair = "before" in o || "after" in o;
      if (pair === "rows" in o || (pair && !("before" in o && "after" in o)))
        fail(`${f} needs before and after, or rows, not both`);
    }
    return remap(o, out);
  });
  const body = { schema: "jorah-video/overlays@1", overlays };
  // The script lands first, overlays.json last: the worker waits for the pair to settle.
  return { files: [["script.txt", script.bytes], ["overlays.json", v.requestBytes(body)]] };
}

const noDash = (s, field) => { if (s.startsWith("-")) fail(`${field} can't start with -`); return s; };
const bare = (w) => w.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "").toLowerCase();

function thumbnailStep(_ws, _root, d) {
  const specs = d.specs;
  if (!Array.isArray(specs) || specs.length !== 3) fail("specs must be a list of 3");
  const out = specs.map((s, i) => {
    const f = `specs[${i}]`;
    keys(s, f, ["text", "at", "highlight", "kicker", "focus"]);
    const t = noDash(text(s.text, `${f}.text`, 40), `${f}.text`);
    if (t.split(" ").length > 4) fail("thumbnail text is more than 4 words");
    const o = { text: t, at: number(s.at, `${f}.at`, 0, 36000) };
    if ("highlight" in s) {
      o.highlight = noDash(text(s.highlight, `${f}.highlight`, 40), `${f}.highlight`);
      if (o.highlight.includes(" ") || !t.split(" ").some((w) => bare(w) && bare(w) === bare(o.highlight)))
        fail(`${f}.highlight must be one word of the text`);
    }
    if ("kicker" in s) o.kicker = noDash(text(s.kicker, `${f}.kicker`, 24), `${f}.kicker`);
    if ("focus" in s) {
      if (!Array.isArray(s.focus) || s.focus.length !== 2) fail(`${f}.focus must be [x, y]`);
      o.focus = s.focus.map((x, j) => number(x, `${f}.focus[${j}]`, 0, 1));
    }
    return { schema: "jorah-video/thumbnail@1", ...remap(s, o) };
  });
  return { files: [["thumbnail.json", v.requestBytes({ schema: "jorah-video/thumbnail-set@1", specs: out })]] };
}

function musicStep(_ws, root, d) {
  if (typeof d.mood !== "string" || !v.MOOD.test(d.mood)) fail("mood must be a mood name (a-z, 0-9 and -)");
  const body = { schema: "jorah-video/music-brief@1", mood: d.mood, energy: whole(d.energy, "energy", 1, 5) };
  if ("intro_max_s" in d) body.intro_max_s = number(d.intro_max_s, "intro_max_s", 0, 60);
  if ("outro" in d) {
    const o = d.outro;
    if (o === "none") body.outro = "none";
    else {
      if (isObj(o) && "line" in o) fail("music anchors are phrases or chapters, not lines");
      if (!isObj(o) || Object.keys(o).length !== 1 || !["chapter", "phrase", "last_s"].some((k) => k in o))
        fail('outro must be {"chapter": n}, {"phrase": id}, {"last_s": s} or "none"');
      if ("chapter" in o) {
        const n = whole(o.chapter, "outro.chapter", 2, 9999);
        const k = readSelection(root, d.take).chapters;
        if (n > k) fail(`chapter ${shown(n)} is above the take's ${shown(k)} chapters`);
        body.outro = { chapter: n };
      } else if ("phrase" in o) {
        pid(o.phrase, "outro.phrase");
        if (!readSelection(root, d.take).selected.has(o.phrase)) fail(`phrase ${o.phrase} is not in the cut`);
        body.outro = { phrase: o.phrase };
      } else body.outro = { last_s: number(o.last_s, "outro.last_s", 3, 60) };
    }
  }
  let shelf;
  try { shelf = v.musicShelf(root); } catch (e) {
    if (!(e instanceof v.VideoError)) throw e;
    shelf = new Map();
  }
  if (!(shelf.get(d.mood) > 0)) fail("the shelf has no tracks for that mood");
  body.author = "director";
  return { files: [["music.json", v.requestBytes(body)]] };
}

const STEP_KEYS = {
  cut: ["rules", "segments", "chapters", "cut_lines"],
  overlays: ["overlays"],
  thumbnail: ["specs"],
  music: ["mood", "energy", "intro_max_s", "outro"],
};
const STEP_FN = { cut: cutStep, overlays: overlaysStep, thumbnail: thumbnailStep, music: musicStep };

/** video_apply: checks the step file completely, then writes plan.json and the step's requests. */
export function apply(root, ws, { slug, take, step }, now = new Date()) {
  const marker = readMarker(root, take);
  if (marker && marker.slug !== slug) fail("this take belongs to another slug");
  const d = readStep(ws, slug, take, step, STEP_KEYS[step]);
  const r = STEP_FN[step](ws, root, d, now);
  const plan = { schema: PLAN, slug };
  const keep = r.marker ?? marker ?? {};
  if (keep.cut_lines !== undefined) plan.cut_lines = keep.cut_lines;
  if (keep.script_sha256 !== undefined) plan.script_sha256 = keep.script_sha256;
  const dir = v.requestDir(root, take);
  v.writeAtomic(dir, "plan.json", v.requestBytes(plan));
  for (const [name, data] of r.files) v.writeAtomic(dir, name, data);
  return ["plan.json", ...r.files.map(([name]) => name)];
}

/** video_music: the track pick for a take that has a music brief. */
export function pickMusic(root, take, pick) {
  if (!(pick === "none" || (Number.isInteger(pick) && pick >= 1 && pick <= 5))) fail("pick must be 1 to 5 or none");
  let briefThere = false;
  try { briefThere = lstatSync(v.safePath(root, ["requests", take, "music.json"])).isFile(); } catch (e) {
    if (!(e instanceof v.VideoError) && e.code !== "ENOENT") throw e;
  }
  if (!briefThere) fail("write the music step first (no music brief for this take)");
  v.writeAtomic(v.requestDir(root, take), "music-pick.json", v.requestBytes({ schema: "jorah-video/music-pick@1", pick }));
}

// ---- video_review ----

const count = (x, lo = 0) => (Number.isInteger(x) && x >= lo && x <= 99999 ? x : "unknown");

function shapePlanCheck(pc) {
  const o = (x) => (isObj(x) ? x : {});
  const s = o(pc.script), ov = o(pc.overlays), th = o(pc.thumbnails), mu = o(pc.music), ch = o(pc.chapters);
  return {
    script: { total: count(s.total), kept: count(s.kept), listed_cut: count(s.listed_cut), neither: count(s.neither) },
    overlays: { asked: count(ov.asked), placed: count(ov.placed), dropped: count(ov.dropped, -99999) },
    thumbnails: { asked: [0, 1, 3].includes(th.asked) ? th.asked : "unknown", made: count(th.made) },
    music: { cues: count(mu.cues) },
    chapters: { asked: count(ch.asked), published: count(ch.published) },
    problems: (Array.isArray(pc.problems) ? pc.problems : []).filter((p) => PLAN_PROBLEMS.includes(p)).slice(0, PLAN_PROBLEMS.length),
  };
}

function evidence(root, take, name) {
  try { return v.readMediaJson(root, ["projects", take, "evidence", name], 1024 * 1024); } catch (e) {
    if (e instanceof v.VideoError) return null;
    throw e;
  }
}

function captions(root, take) {
  let r;
  try { r = v.readBytes(v.safePath(root, ["renders", take, "master.srt"]), CAPTIONS_MAX * 4); } catch (e) {
    if (e instanceof v.VideoError) return { text: "", truncated: false };
    throw e;
  }
  if (!r) return { text: "", truncated: false };
  const all = [...new TextDecoder("utf-8").decode(r.bytes).replace(/\r\n?/g, "\n")
    .replace(/[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Cn}]/gu, (c) => (c === "\n" ? c : ""))];
  return { text: all.slice(0, CAPTIONS_MAX).join(""), truncated: r.truncated || all.length > CAPTIONS_MAX };
}

function gates(root, take) {
  let st;
  try { st = v.readMediaJson(root, ["state", "worker.json"], 8 * 1024 * 1024); } catch (e) {
    if (!(e instanceof v.VideoError)) throw e;
  }
  const t = isObj(st) && isObj(st.takes) && isObj(st.takes[take]) ? st.takes[take] : {};
  const rg = t.roughcut_gates, lg = t.leak_gate;
  return {
    roughcut: isObj(rg) ? (rg.ok === true ? "pass" : rg.ok === false ? "fail" : "unknown") : "unknown",
    leak_gate: isObj(lg) ? (lg.status === "pass" ? "pass" : lg.status === "fail" ? "blocked" : "unknown") : "unknown",
  };
}

/** observed/review/<take>, made one part at a time, emptied of earlier stills. */
function reviewDir(ws, slug, take) {
  const parts = observed(slug, "review", take);
  let dir;
  for (let i = 1; i <= parts.length; i++) dir = v.makeDir(ws, parts.slice(0, i));
  for (const name of readdirSync(dir)) {
    if (!STILL.test(name)) continue;
    try { if (lstatSync(join(dir, name)).isFile()) unlinkSync(join(dir, name)); } catch { /* gone */ }
  }
  return dir;
}

/** video_review: gates, plan check, cut, captions and the contact-sheet stills, all shaped. */
export function review(root, ws, take, slug) {
  const marker = readMarker(root, take);
  if (!marker) fail("this take has no plan marker");
  if (marker.slug !== slug) fail("this take belongs to another slug");
  let render;
  try { render = v.readMediaJson(root, ["renders", take, "render.json"], 1024 * 1024); } catch (e) {
    if (!(e instanceof v.VideoError)) throw e;
  }
  if (!isObj(render) || typeof render.sha256 !== "string" || !HEX64.test(render.sha256))
    fail("the take has no published render yet");
  const pc = evidence(root, take, "plan-check.json");
  const contact = evidence(root, take, "contact.json");
  const mismatch = [pc, contact].some((x) => isObj(x) && x.master_sha256 !== render.sha256);
  const planCheck = !mismatch && isObj(pc) && pc.schema === "jorah-video/plan-check@1" ? shapePlanCheck(pc) : "unknown";
  const dir = reviewDir(ws, slug, take);
  const stills = [];
  if (!mismatch && isObj(contact) && contact.schema === "jorah-video/contact-sheet@1" && Array.isArray(contact.stills)) {
    for (const s of contact.stills) {
      if (stills.length >= MAX_STILLS) break;
      if (!isObj(s) || typeof s.file !== "string" || !STILL.test(s.file)) continue;
      const kind = s.file.match(STILL)[1];
      if (s.kind !== kind || typeof s.t !== "number" || !Number.isFinite(s.t) || s.t < 0 || !Number.isInteger(s.ref)) continue;
      let r;
      try { r = v.readBytes(v.safePath(root, ["projects", take, "evidence", "contact", s.file]), STILL_MAX); } catch (e) {
        if (e instanceof v.VideoError) continue;
        throw e;
      }
      if (!r || r.truncated) continue;
      v.writeAtomic(dir, s.file, r.bytes);
      stills.push({ file: `review/${take}/${s.file}`, kind, t: Math.round(s.t * 1000) / 1000, ref: s.ref });
    }
  }
  const chapters = (Array.isArray(render.chapters) ? render.chapters : [])
    .filter((c) => isObj(c) && typeof c.t === "number" && Number.isFinite(c.t) && c.t >= 0).slice(0, 30)
    .map((c, i) => ({ n: i + 1, t: Math.round(c.t * 1000) / 1000 }));
  const segs = isObj(render.cut) && Number.isInteger(render.cut.segments) && render.cut.segments >= 0 ? render.cut.segments : null;
  return { take, slug, gates: gates(root, take), plan_check: planCheck, cut: { segments: segs, chapters },
    captions: captions(root, take), stills,
    note: "Stills are copied into observed/review/<take>/. Read them with view_image." };
}
