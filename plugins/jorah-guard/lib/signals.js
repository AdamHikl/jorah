// Learning signals (docs/plan/15-self-learning.md L1, contract docs/contracts/jorah-learning-v1.md §1).
//
// The guard records what happened, never the text: a row holds ids, enums, a tool or skill name and,
// for a correction, a 64-bit simhash of the normalised words so the metrics can find the same
// correction twice. No message text, no argument value and no result ever reaches the file.
//
// Writing a signal must never block or slow a turn: every write is one small synchronous append
// (the guard's own decision log works the same way), and any failure is swallowed and counted
// (SignalLog.failed), never thrown into a hook.

import { appendFileSync, chmodSync, closeSync, fstatSync, mkdirSync, openSync, readdirSync, readFileSync, readSync, renameSync, statSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { dirname, join } from "node:path";
import { homedir } from "node:os";

// "turn" (contract v1 amendments, 2026-12-05): one row per Adam turn to main, no text, so the
// repeat-correction rate has a real denominator. "reset" (amendments, 2026-12-07): one row when a
// conversation ends with /new, /reset or sessions.reset, naming it (`conv`) and a transcript entry
// in it (`anchor`), so L3 can open it from the reset archive later.
export const SIGNAL_KINDS = new Set(["correction", "undo", "learned", "forget", "card", "tool_error", "check_fail", "session_taint", "unlearn_request", "turn", "reset"]);
const TURN_SOURCES = new Set(["adam-typed", "adam-spoken"]);
export const SOURCES = new Set(["adam-typed", "adam-spoken", "deterministic", "tool", "guard"]);
export const CARD_OUTCOMES = new Set(["approved", "denied", "expired", "undone"]);
export const TAINTS = ["outside_text", "spoken", "cron", "hook", "subagent", "sandboxed"];
const TAINT_SET = new Set(TAINTS);

// L-0012 (a lesson) or A-0031 (an applied change). Four or more digits, as the contract's examples.
export const LEARN_ID = /^[LA]-\d{4,8}$/;
// Names the guard may write: a skill or a tool, never free text.
const NAME = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$/;
// Ids the Gateway sets (session keys, session ids, run ids). Capped; anything else is dropped.
const ID = /^[A-Za-z0-9][A-Za-z0-9_.:@+\-/]{0,199}$/;

/** Where signals go: the plugin config, then JORAH_LEARNING_DIR, then the contract's path. */
export function signalsFile(cfg = {}, env = process.env) {
  if (typeof cfg.learningSignalsFile === "string" && cfg.learningSignalsFile) return cfg.learningSignalsFile;
  return join(learningDir(cfg, env), "signals.jsonl");
}
export function learningDir(cfg = {}, env = process.env) {
  if (typeof cfg.learningDir === "string" && cfg.learningDir) return cfg.learningDir;
  if (typeof env.JORAH_LEARNING_DIR === "string" && env.JORAH_LEARNING_DIR) return env.JORAH_LEARNING_DIR;
  return join(homedir(), ".local", "state", "jorah-learning");
}

const idOrNull = (v) => (typeof v === "string" && ID.test(v) ? v : null);
const nameOrNull = (v) => (typeof v === "string" && NAME.test(v) ? v : null);

/**
 * One contract row from loose input. Only known fields, only allowed values: a value that doesn't
 * fit is dropped to null (or the row refused when the kind or source is unknown), never passed on.
 */
export function signalRow(input, now = new Date()) {
  const kind = input?.kind;
  if (!SIGNAL_KINDS.has(kind)) return null;
  const source = SOURCES.has(input?.source) ? input.source : null;
  if (!source) return null;
  if (kind === "turn" && !TURN_SOURCES.has(source)) return null;
  if (kind === "reset" && source !== "guard") return null;
  const taint = [...new Set(Array.isArray(input?.taint) ? input.taint.filter((t) => TAINT_SET.has(t)) : [])].sort((a, b) => TAINTS.indexOf(a) - TAINTS.indexOf(b));
  const simhash = kind !== "turn" && typeof input?.simhash === "string" && /^[0-9a-f]{16}$/.test(input.simhash) ? input.simhash : null;
  let ref = null;
  if (kind === "unlearn_request") {
    if (typeof input?.ref !== "string" || !LEARN_ID.test(input.ref)) return null;
    ref = input.ref;
  } else if (kind === "tool_error" || kind === "check_fail") ref = nameOrNull(input?.ref);
  const card = kind === "card";
  const outcome = card && CARD_OUTCOMES.has(input?.outcome) ? input.outcome : null;
  if (card && !outcome) return null;
  return {
    v: 1,
    ts: now.toISOString().replace(/\.\d{3}Z$/, "Z"),
    kind,
    agent: nameOrNull(input?.agent),
    // The sessionId when the guard has seen it, else the key (so `session` alone is ambiguous).
    session: idOrNull(input?.session),
    // The OpenClaw session key (agent:main:main), always when the guard knows it.
    session_key: idOrNull(input?.session_key),
    // OpenClaw's sessionId, only when the guard actually saw it, never the key: L3 reads the
    // transcript with chat.history pinned to this id and skips a row without it (amendments).
    session_id: idOrNull(input?.session_id),
    turn: idOrNull(input?.turn),
    // The conversation (the span between resets) the row belongs to, as ConvBook names it, or null
    // when the guard doesn't know it (amendments 2026-12-07). L3 judges taint per conversation.
    conv: idOrNull(input?.conv),
    // A transcript entry id (OpenClaw's `__openclaw.id`) inside that conversation: chat.history
    // takes it as `messageId`, with the sessionId, to open the conversation from the reset archive.
    // Only the reset row carries one (the hooks that write the other rows don't see entry ids).
    anchor: kind === "reset" ? idOrNull(input?.anchor) : null,
    skill: kind === "turn" || kind === "reset" ? null : nameOrNull(input?.skill),
    source,
    simhash,
    card_class: card ? nameOrNull(input?.card_class) : null,
    outcome,
    taint,
    ref,
  };
}

// ---- Conversations (amendments 2026-12-07) -------------------------------------------------------
// OpenClaw keeps the sessionId across /new, /reset and sessions.reset (the HUD's "+"), so one
// session holds many conversations. The guard names each with `conv`: the time it started as the
// guard saw it (ISO, milliseconds). A new one starts at a reset (before_reset) and when a key shows
// a sessionId new to the book (a daily or idle reset, or a key the guard meets for the first time).
// The names are kept in conversations.json beside signals.jsonl (keys, ids and times only), so a
// Gateway restart doesn't start a new one. A key without a known sessionId gets null (unknown),
// which L3 treats as tainted for that day and never auto-applies.
const MAX_CONVS = 500;

export class ConvBook {
  constructor({ file, now = () => Date.now() } = {}) {
    this.file = file;
    this.now = now;
    this.map = new Map(); // sessionKey -> { sid, conv }
    this.failed = 0;
    try {
      if (file) {
        const data = JSON.parse(readFileSync(file, "utf8"));
        for (const [k, v] of Object.entries(data?.convs ?? {})) {
          if (ID.test(k) && typeof v?.sid === "string" && typeof v?.conv === "string" && ID.test(v.sid) && ID.test(v.conv)) this.map.set(k, { sid: v.sid, conv: v.conv });
        }
      }
    } catch (e) {
      if (e?.code !== "ENOENT") this.failed++;
    }
  }

  mint(prev) {
    let t = this.now();
    let conv = new Date(t).toISOString();
    while (conv === prev) conv = new Date(++t).toISOString();
    return conv;
  }

  save() {
    if (!this.file) return;
    try {
      while (this.map.size > MAX_CONVS) this.map.delete(this.map.keys().next().value);
      mkdirSync(dirname(this.file), { recursive: true, mode: 0o700 });
      const tmp = `${this.file}.${process.pid}.tmp`;
      writeFileSync(tmp, JSON.stringify({ v: 1, convs: Object.fromEntries(this.map) }), { mode: 0o600 });
      renameSync(tmp, this.file);
    } catch {
      this.failed++;
    }
  }

  /** The conversation this key is in now; starts one when the sessionId is new to the book. */
  current(key, sid) {
    if (typeof key !== "string" || !ID.test(key) || typeof sid !== "string" || !ID.test(sid)) return null;
    const rec = this.map.get(key);
    if (rec && rec.sid === sid) return rec.conv;
    const conv = this.mint(rec?.conv);
    this.map.delete(key);
    this.map.set(key, { sid, conv });
    this.save();
    return conv;
  }

  /** When this key's current conversation started (ms), or null when the book doesn't know it. */
  startOf(key) {
    const t = Date.parse(this.map.get(key)?.conv ?? "");
    return Number.isFinite(t) ? t : null;
  }

  /** A reset of this key: the conversation that ended (null when unknown), and the next one starts. */
  reset(key, sid) {
    if (typeof key !== "string" || !ID.test(key)) return { ended: null, next: null };
    const rec = this.map.get(key);
    const known = typeof sid === "string" && ID.test(sid);
    const ended = rec && (!known || rec.sid === sid) ? rec.conv : null;
    const id = known ? sid : rec?.sid;
    this.map.delete(key);
    if (!id) { this.save(); return { ended, next: null }; }
    const next = this.mint(rec?.conv);
    this.map.set(key, { sid: id, conv: next });
    this.save();
    return { ended, next };
  }
}

/** The last transcript entry id (`__openclaw.id`) in before_reset's messages, or null. */
export function anchorOf(messages) {
  if (!Array.isArray(messages)) return null;
  for (let i = messages.length - 1; i >= 0; i--) {
    const id = messages[i]?.__openclaw?.id;
    if (typeof id === "string" && ID.test(id)) return id;
  }
  return null;
}

/** Append-only writer. File mode 600, directory 700. Never throws. */
export class SignalLog {
  constructor({ file, now = () => new Date() } = {}) {
    this.file = file;
    this.now = now;
    this.written = 0;
    this.failed = 0; // writes that failed (disk, permissions), swallowed
    this.refused = 0; // rows that didn't fit the contract
    this.lastError = null;
    this.dirReady = false;
  }

  /** Writes one row; returns true when it reached the file. */
  write(input) {
    let row;
    try {
      row = signalRow(input, this.now());
    } catch {
      row = null;
    }
    if (!row) { this.refused++; return false; }
    try {
      if (!this.file) throw new Error("no signals file");
      if (!this.dirReady) {
        const dir = dirname(this.file);
        mkdirSync(dir, { recursive: true, mode: 0o700 });
        try { if ((statSync(dir).mode & 0o077) !== 0) chmodSync(dir, 0o700); } catch { /* best effort */ }
        this.dirReady = true;
      }
      appendFileSync(this.file, `${JSON.stringify(row)}\n`, { mode: 0o600 });
      this.written++;
      return true;
    } catch (e) {
      this.failed++;
      this.lastError = String(e?.code ?? e?.name ?? "error").slice(0, 40);
      return false;
    }
  }
}

// ---- Text, read once and dropped ---------------------------------------------------------------

/** Lower case, no diacritics (Slovak č, š, ž, ä, ô, ľ...), letters and digits only, single spaces. */
export function normaliseText(text) {
  return String(text ?? "")
    .normalize("NFKD").replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/https?:\S+/g, " ")
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

const MASK = (1n << 64n) - 1n;
// Function words in English and Slovak (normalised). Removing them keeps "I told you to put the
// subtitles at the bottom" and "told you put subtitles at bottom" the same correction.
const STOP = new Set(("a an the to of for in on at by with and or but is are was be it this that these those i you me my your we "
  + "he she they them do did does please just so then there here as from into up out can could would should will "
  + "v vo na do z zo s so k ku o a aj ale je su bol bola som si sa to ten ta tie tu ze by ma mi ti ty ja my vy uz este len prosim").split(" "));
// English plurals and -ing/-ed, Slovak's commonest endings. Crude on purpose: it only has to make
// the same correction typed twice look the same.
const stem = (w) => (w.length <= 3 ? w : w.replace(/(ing|ed|es|s|ov|ami|ach|om|ou|y|e|a|u|i)$/, "")) || w;
const h64 = (s) => BigInt(`0x${createHash("sha256").update(s).digest("hex").slice(0, 16)}`);

/**
 * 64-bit simhash (16 hex) of the set of content words (normalised, stop words out, light stemming),
 * so a plural, a dropped "the" or another word order changes nothing. null when no words are left.
 * Short lines make the hash coarse: one changed word moves many bits, so the metrics' "distance <= 3"
 * finds the same correction typed again, not a paraphrase.
 */
export function simhash(text) {
  const feats = [...new Set(normaliseText(text).split(" ").filter((w) => w && !STOP.has(w)).map(stem))];
  if (feats.length === 0) return null;
  const v = new Array(64).fill(0);
  for (const f of feats) {
    const h = h64(f);
    for (let b = 0; b < 64; b++) v[b] += (h >> BigInt(b)) & 1n ? 1 : -1;
  }
  let out = 0n;
  for (let b = 0; b < 64; b++) if (v[b] > 0) out |= 1n << BigInt(b);
  return (out & MASK).toString(16).padStart(16, "0");
}

const HEX16 = /^[0-9a-f]{16}$/;
export function hamming(a, b) {
  if (!HEX16.test(a ?? "") || !HEX16.test(b ?? "")) return null;
  let x = BigInt(`0x${a}`) ^ BigInt(`0x${b}`);
  let n = 0;
  while (x) { n += Number(x & 1n); x >>= 1n; }
  return n;
}

// Deterministic phrase lists, matched on normalised text (so Slovak without diacritics). A phrase
// at the start of the line, or one of the strong phrases anywhere. Kept short on purpose: a missed
// correction costs less than a false one, and 05 §7.9 counts the misses separately.
const START = [
  // English
  "no ", "nope", "wrong", "that s wrong", "thats wrong", "that is wrong", "not what i", "not like that", "that s not", "thats not",
  "that is not", "i said", "i told you", "you forgot", "you missed", "incorrect", "try again", "redo",
  // Slovak (normalised)
  "nie ", "nie tak", "zle", "to je zle", "to nie je", "nespravne", "povedal som", "hovoril som", "zabudol si", "nerob",
  "zase", "znova", "opat ", "oprav to", "skus znova", "este raz", "to som nechcel", "nechcel som",
];
const ANYWHERE = [
  "that s wrong", "that is wrong", "not what i asked", "not what i meant", "i told you", "i already told you", "you forgot",
  "how many times", "as i said", "i said ", "again you", "you did it again", "that s not right", "that is not right",
  "to je zle", "to nie je to", "nie to som", "uz som ti", "povedal som ti", "hovoril som ti", "zabudol si", "zase si", "znova si", "opat si",
  "to som nechcel", "nie takto", "don t do that", "stop doing that", "never do that",
];
// Openings that look like a correction and aren't.
const NOT = ["no problem", "no worries", "no thanks", "no rush", "no need", "nie je problem", "nie dakujem", "nie nevadi"];
const UNDO = /^(undo|revert|roll ?back|vrat (to|spat)|zrus to|spat)\b/;
const FORGET = /^(forget|zabudni)\b/;

/** What one line of Adam's says, as signal kinds: "undo", "forget" or "correction" (or none). */
export function classifyAdamText(text) {
  const n = normaliseText(text);
  if (!n) return null;
  if (UNDO.test(n)) return "undo";
  if (FORGET.test(n)) return "forget";
  const padded = `${n} `;
  if (NOT.some((p) => padded.startsWith(`${p} `))) return null;
  if (START.some((p) => padded.startsWith(p)) || ANYWHERE.some((p) => ` ${padded}`.includes(` ${p}`))) return "correction";
  return null;
}

/** Does Jorah's reply carry a `💾 Learned:` line (workspace/AGENTS.md)? */
export const hasLearnedLine = (text) => typeof text === "string" && /(^|\n)\s*💾\s*Learned:/u.test(text);

// ---- The learning commands (contract §7): read-only views and the unlearn request ---------------

export const MODES = new Set(["off", "shadow", "propose", "auto"]);
const DIGEST = /^\d{4}-W\d{2}\.md$/;
const DIGEST_MAX = 3000;
const METRICS_TAIL = 262144;

/** ~/.jorah-lab/metrics.jsonl, or JORAH_LAB_DIR, or the plugin config. */
export function metricsFile(cfg = {}, env = process.env) {
  if (typeof cfg.learningMetricsFile === "string" && cfg.learningMetricsFile) return cfg.learningMetricsFile;
  const lab = typeof env.JORAH_LAB_DIR === "string" && env.JORAH_LAB_DIR ? env.JORAH_LAB_DIR : join(homedir(), ".jorah-lab");
  return join(lab, "metrics.jsonl");
}

/** The newest weekly digest: { name, text } or { missing } or { unreadable }. */
export function latestDigest(dir) {
  let names;
  try {
    names = readdirSync(dir).filter((n) => DIGEST.test(n)).sort();
  } catch (e) {
    return e?.code === "ENOENT" ? { missing: true } : { unreadable: String(e?.code ?? "error") };
  }
  if (names.length === 0) return { missing: true };
  const name = names.at(-1);
  try {
    const text = readFileSync(join(dir, name), "utf8");
    return { name, text: text.length > DIGEST_MAX ? `${text.slice(0, DIGEST_MAX)}\n(digest cut at ${DIGEST_MAX} characters)` : text };
  } catch (e) {
    return { unreadable: String(e?.code ?? "error") };
  }
}

/**
 * The latest metrics run: every row (v 1) sharing the last row's `run`. { rows, skipped } or
 * { missing } or { unreadable }. Rows with an unknown `v` are skipped and counted, never guessed.
 */
export function latestMetrics(file) {
  let text;
  try {
    const fd = openSync(file, "r");
    try {
      const size = fstatSync(fd).size;
      const n = Math.min(size, METRICS_TAIL);
      const buf = Buffer.alloc(n);
      readSync(fd, buf, 0, n, size - n);
      text = buf.toString("utf8");
      if (n < size) text = text.slice(text.indexOf("\n") + 1);
    } finally {
      closeSync(fd);
    }
  } catch (e) {
    return e?.code === "ENOENT" ? { missing: true } : { unreadable: String(e?.code ?? "error") };
  }
  const rows = [];
  let skipped = 0;
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    try {
      const r = JSON.parse(line);
      if (r?.v === 1 && typeof r.metric === "string") rows.push(r);
      else skipped++;
    } catch {
      skipped++;
    }
  }
  if (rows.length === 0) return { missing: true, skipped };
  const run = rows.at(-1).run;
  return { rows: rows.filter((r) => r.run === run), skipped };
}

const fmtValue = (r) => {
  if (r.value === null || r.value === undefined) return `no data${r.reason ? ` (${String(r.reason).slice(0, 120)})` : ""}`;
  const v = typeof r.value === "number" ? String(Math.round(r.value * 100) / 100) : String(r.value).slice(0, 60);
  return `${v}${r.unit ? ` ${String(r.unit).slice(0, 30)}` : ""}${Number.isInteger(r.n) ? ` (n=${r.n})` : ""}`;
};

/** /jorah-learned: the digest and the metrics, "no data" where a source is missing, never 0. */
export function learnedText({ digestDir, metrics }) {
  const out = [];
  const d = latestDigest(digestDir);
  if (d.text !== undefined) out.push(`Digest ${d.name.replace(/\.md$/, "")}:`, d.text.trim());
  else if (d.unreadable) out.push(`Digest: unreadable (${d.unreadable}), so applied changes and proposals are unknown.`);
  else out.push("Digest: no data yet (no weekly digest has been written), so applied changes and proposals are unknown.");
  const m = latestMetrics(metrics);
  if (m.rows) {
    out.push(`Metrics (${String(m.rows[0].ts ?? "time unknown").slice(0, 20)}):`);
    for (const r of m.rows) out.push(`- ${String(r.metric).slice(0, 40)}: ${fmtValue(r)}`);
  } else if (m.unreadable) out.push(`Metrics: unreadable (${m.unreadable}), so no numbers.`);
  else out.push("Metrics: no data yet.");
  if (m.skipped) out.push(`${m.skipped} metrics line${m.skipped === 1 ? "" : "s"} skipped (unreadable or another version).`);
  return out.join("\n");
}

/** The modes in config/learning.json: [{ layer, mode }] from { layers: {...} } or top-level keys. */
export function learningModes(config) {
  const src = config?.layers && typeof config.layers === "object" ? config.layers : config;
  const out = [];
  if (!src || typeof src !== "object") return out;
  for (const [layer, v] of Object.entries(src)) {
    const mode = typeof v === "string" ? v : v && typeof v === "object" ? v.mode : undefined;
    if (typeof mode === "string" && MODES.has(mode)) out.push({ layer: layer.slice(0, 40), mode });
  }
  return out;
}

/** /jorah-learn-mode: read-only. "not configured" without the file. */
export function learnModeText(file) {
  let raw;
  try {
    raw = readFileSync(file, "utf8");
  } catch (e) {
    return e?.code === "ENOENT" ? "Learning modes: not configured (no config/learning.json on this machine). Nothing learns on its own." : `Learning modes: unreadable (${String(e?.code ?? "error")}), so unknown.`;
  }
  let config;
  try { config = JSON.parse(raw); } catch { return "Learning modes: config/learning.json doesn't parse, so unknown."; }
  const modes = learningModes(config);
  if (modes.length === 0) return "Learning modes: config/learning.json names no layer with a mode (off, shadow, propose or auto), so unknown.";
  return ["Learning modes (read-only; Adam changes them in the repo):", ...modes.map((m) => `- ${m.layer}: ${m.mode}`)].join("\n");
}
