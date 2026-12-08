// Memory file rules (memory contract, 2026-11-30). Jorah's memory stays memory-core, memory-wiki
// and Dreaming; this file holds the pure parts of the guard's rules for agent writes to it:
//   AUTO-LOADED  MEMORY.md, USER.md, memory/YYYY-MM-DD.md   (only "adam-said" lines)
//   INBOX        memory/inbox/inbox-YYYY-MM-DD.md           (adam-said, observed or inferred)
//   DREAMING     memory/dreaming/**, DREAMS.md              (Dreaming's own: agent writes blocked)
// Every added line ends with a provenance tag: " [src: adam-said · 2026-11-30]". Only added lines
// are checked; lines already in a file are left alone. The write log (memory-writes.jsonl) keeps a
// line's hash, never its text.

import { createHash } from "node:crypto";
import { appendFileSync, chmodSync, existsSync, readFileSync, statSync } from "node:fs";
import { posix } from "node:path";
import { fileURLToPath } from "node:url";

export const TAGS = ["adam-said", "observed", "inferred"];
const TAG_RE = /\s*\[src:\s*(adam-said|observed|inferred)\s*[·|]\s*(\d{4}-\d{2}-\d{2})\s*\]\s*$/u;
export const CAPS = { "MEMORY.md": 6000, "USER.md": 3000, daily: 2000 };
const DAILY = /^memory\/\d{4}-\d{2}-\d{2}\.md$/;

// Dreaming (2026-12-08, docs/evidence/learning/L4/dreaming-voice-2026-12-08.md). OpenClaw 2026.11.6's
// deep phase promotes into MEMORY.md from every memory/**/YYYY-MM-DD[-slug].md outside
// memory/dreaming/ (memory-core SHORT_TERM_PATH_RE), not only from the daily note. The inbox holds
// what isn't Adam's typed words (voice, outside text, inferences), so its day file is named
// inbox-YYYY-MM-DD.md, which Dreaming never reads as a source. Only the daily note, which takes
// adam-said lines, may have a name Dreaming promotes from.
const DREAMING_SOURCE = /^memory\/(?:[^/]+\/)*\d{4}-\d{2}-\d{2}(?:-[^/]+)?\.md$/;
export const inboxFile = (day) => `memory/inbox/inbox-${day}.md`;
export const isInboxDay = (rel) => /^memory\/inbox\/inbox-\d{4}-\d{2}-\d{2}\.md$/.test(String(rel ?? ""));
export function dreamingSource(rel) {
  const r = String(rel ?? "");
  return DREAMING_SOURCE.test(r) && !r.startsWith("memory/dreaming/");
}

// A path as the call names it -> the same path relative to the workspace when it is inside it
// (absolute otherwise). "memory/../USER.md", "./USER.md", "~/workspace/USER.md",
// "/home/jorah/workspace/../workspace/USER.md" all give "USER.md".
// Memory fix 2, final round (X41-X47): OpenClaw normalizes a file tool's path after the
// before_tool_call hook sees it: it strips a trailing "</arg_value>>", removes one leading "@" and
// turns a file: URL into a path (decoding %XX, host "localhost" or empty only). The guard judges
// the path OpenClaw will write. A file: URL that can't be turned into a path gives null (blocked).
// One leading "@" is always removed, also when a literal "@X" exists, which only makes the guard
// stricter: no memory or red-line file name starts with "@".
export function toolPathLike(p) {
  let s = String(p ?? "").trim().replace(/(?:<\/arg_value>>+)+$/, "").trim();
  if (s.startsWith("@")) s = s.slice(1);
  if (/^file:/i.test(s)) {
    try { s = fileURLToPath(s); } catch { return null; }
  }
  return s;
}

export function canonicalPath(p, workspace, home = "/home/jorah") {
  let s = toolPathLike(p);
  if (s === null) return String(p ?? "").trim();
  if (s === "~") s = home;
  else if (s.startsWith("~/")) s = `${home}/${s.slice(2)}`;
  const ws = workspace ? posix.normalize(workspace).replace(/\/+$/, "") : null;
  if (!ws) return posix.normalize(s).replace(/^\.\//, "");
  const abs = s.startsWith("/") ? posix.normalize(s) : posix.join(ws, s);
  if (abs === ws) return ".";
  return abs.startsWith(`${ws}/`) ? abs.slice(ws.length + 1) : abs;
}

// What kind of memory file a canonical path is, or null when it isn't one.
export function memoryTarget(rel) {
  const r = String(rel ?? "");
  // memory/.dreams/ holds Dreaming's machine state (events.jsonl, daily-ingestion.json).
  if (r === "DREAMS.md" || r === "memory/dreaming" || r.startsWith("memory/dreaming/")
    || r === "memory/.dreams" || r.startsWith("memory/.dreams/")) return "dreaming";
  if (r === "USER.md") return "user";
  if (r === "MEMORY.md" || DAILY.test(r)) return "auto";
  if (r.startsWith("memory/inbox/")) return "inbox";
  // Other files under memory/ aren't loaded into every turn: they take the inbox's rules.
  if (r.startsWith("memory/")) return "inbox";
  return null;
}

export const capFor = (rel) => (rel === "MEMORY.md" || rel === "USER.md" ? CAPS[rel] : DAILY.test(rel) ? CAPS.daily : null);
export const isDaily = (rel) => DAILY.test(String(rel ?? ""));

export function parseTag(line) {
  const m = String(line ?? "").match(TAG_RE);
  if (!m) return { tag: null, date: null, body: String(line ?? "") };
  return { tag: m[1], date: m[2], body: String(line).slice(0, m.index) };
}

// Blank lines and lines of punctuation only ("---", "-") need no tag and carry nothing.
export function exempt(line) {
  const t = String(line ?? "").trim();
  if (t === "") return true;
  return !/[\p{L}\p{N}]/u.test(t);
}

// A markdown heading needs no tag, but it is still entry-scanned and kept short: it is loaded into
// every turn like any other line.
export const isHeading = (line) => /^#{1,6}(\s|$)/.test(String(line ?? "").trim());
export const HEADING_MAX = 80;

export const lineHash = (line) => createHash("sha256").update(String(line ?? "").trim()).digest("hex");

const linesOf = (text) => (String(text ?? "") === "" ? [] : String(text).replace(/\r\n/g, "\n").split("\n"));

// Lines in b and not in a, as a multiset (a line that only moved isn't added).
function minus(b, a) {
  const left = new Map();
  for (const l of a) left.set(l, (left.get(l) ?? 0) + 1);
  const out = [];
  for (const l of b) {
    const n = left.get(l) ?? 0;
    if (n > 0) left.set(l, n - 1);
    else out.push(l);
  }
  return out;
}

const str = (v) => (typeof v === "string" ? v : v == null ? "" : JSON.stringify(v));

function patchText(params) {
  return str(params.patch ?? params.input ?? params);
}

// The changes a write, edit or apply_patch makes, per path as named in the call:
// [{ path, added: [lines], removed: [lines], after: chars or null, before: chars or null,
//    move: path|null, deleteFile: bool, unknown: why|null }]
// readFile(path) returns the file's text, "" when it doesn't exist, or null when it can't be read.
export function fileChanges(tool, params = {}, readFile = () => "") {
  const read = (p) => { try { return readFile(p); } catch { return null; } };
  if (tool === "write") {
    const path = params.path ?? params.file_path ?? params.filePath ?? params.file;
    const content = str(params.content ?? params.text ?? "");
    const cur = read(path);
    if (cur === null) return [{ path, added: linesOf(content), removed: [], after: content.length, before: null, unknown: "the file couldn't be read" }];
    return [{ path, added: minus(linesOf(content), linesOf(cur)), removed: minus(linesOf(cur), linesOf(content)), after: content.length, before: cur.length }];
  }
  if (tool === "edit") {
    const path = params.path ?? params.file_path ?? params.filePath ?? params.file;
    const edits = Array.isArray(params.edits) ? params.edits : [params];
    const cur = read(path);
    let text = cur;
    let added = [];
    let removed = [];
    // Memory fix 2 (G4, G6, N5): an edit is judged by the lines it leaves, not its fragments. When
    // the file is known and every replacement is found in it, added/removed are the diff of the
    // whole file's lines before and after ("not " cut from a line removes that line and adds the
    // flipped one). Appends (oldText "") and unknown files keep the fragment lines.
    let whole = cur !== null;
    for (const e of edits) {
      const oldT = str(e?.oldText ?? e?.old_string ?? e?.oldString ?? "");
      const newT = str(e?.newText ?? e?.new_string ?? e?.newString ?? e?.replacement ?? "");
      added.push(...minus(linesOf(newT), linesOf(oldT)));
      removed.push(...minus(linesOf(oldT), linesOf(newT)));
      if (oldT === "" || text === null || !text.includes(oldT)) whole = false;
      if (text !== null) text = oldT === "" ? text + newT : text.includes(oldT) ? text.replace(oldT, () => newT) : text;
    }
    if (whole) {
      added = minus(linesOf(text), linesOf(cur));
      removed = minus(linesOf(cur), linesOf(text));
    }
    return [{ path, added, removed, after: text === null ? null : text.length, before: cur === null ? null : cur.length, unknown: cur === null ? "the file couldn't be read" : null }];
  }
  if (tool === "apply_patch") {
    const out = [];
    let curr = null;
    for (const raw of patchText(params).replace(/\r\n/g, "\n").split("\n")) {
      // OpenClaw's parser trims header lines before matching them, so " *** Update File: X" is a
      // header too. Hunk lines are not trimmed: every line starting with "+" or "-" is a change
      // (this format has no "+++"/"---" file headers, so "+++ x" adds "++ x").
      const t = raw.trim();
      const head = t.match(/^\*\*\* (Add|Update|Delete) File: (.+)$/);
      if (head) {
        curr = { path: head[2].trim(), op: head[1], added: [], removed: [], move: null, deleteFile: head[1] === "Delete" };
        out.push(curr);
        continue;
      }
      const mv = t.match(/^\*\*\* Move to: (.+)$/);
      if (mv && curr) { curr.move = mv[1].trim(); continue; }
      if (!curr || /^\*\*\* (Begin Patch|End Patch|End of File)\s*$/.test(t)) continue;
      if (raw.startsWith("+")) curr.added.push(raw.slice(1));
      else if (raw.startsWith("-")) curr.removed.push(raw.slice(1));
    }
    for (const c of out) {
      const cur = c.op === "Add" ? "" : read(c.path);
      c.before = cur === null ? null : cur.length;
      if (c.deleteFile) {
        c.removed = cur === null ? [] : linesOf(cur);
        c.after = 0;
        if (cur === null) c.unknown = "the file couldn't be read";
      } else {
        const a = minus(c.added, c.removed);
        const r = minus(c.removed, c.added);
        c.added = a;
        c.removed = r;
        c.after = cur === null ? null : Math.max(0, cur.length + a.reduce((n, l) => n + l.length + 1, 0) - r.reduce((n, l) => n + l.length + 1, 0));
        if (cur === null) c.unknown = "the file couldn't be read";
      }
    }
    return out;
  }
  return [];
}

// ---- Lexical check (R2a) ------------------------------------------------------------------------

const WORD_RE = /[\p{L}\p{N}]{3,}/gu;
const STOP = new Set([
  "the", "and", "that", "this", "with", "for", "you", "are", "was", "his", "her", "its", "from", "have", "has",
  "not", "but", "all", "any", "can", "will", "would", "should", "about", "into", "than", "then", "there", "their",
  "they", "them", "what", "when", "which", "who", "also", "very", "just", "adam", "adam's", "adams", "him", "he's",
  "said", "says", "likes", "wants", "remember", "note", "save",
  "ako", "aby", "ale", "pre", "pri", "pod", "nad", "tak", "ten", "táto", "tento", "toto", "som", "sme", "ste", "jeho", "je",
  "jak", "pro", "při", "tento", "tohle", "jsem", "jsme", "jste", "jeho", "že", "keď", "když", "alebo", "nebo",
]);
export const contentWords = (text) => (String(text ?? "").toLowerCase().match(WORD_RE) ?? []).filter((w) => !STOP.has(w));

// Share of a line's content words (tag, stopwords and "Adam" left out) that Adam typed in this
// chat. null when the line has no content words.
// A negation in English, Slovak or Czech. A line and Adam's words must agree on it: "remember I'm
// not allergic" never proves "Adam is allergic" (memory fix 2, U1-U3). Slovak and Czech negate a
// verb with a "ne" prefix (nemám, nepijem, nesmie): those count by their verb endings.
export const NEG = /(?<![\p{L}\p{N}])(not|no|never|none|nothing|nobody|nowhere|without|no longer|dont|doesnt|didnt|cant|wont|isnt|arent|nie|nikdy|nikto|nič|nic|není|nemá|nemám|nesmie|nesmí|bez|neither|nor|avoid\p{L}*|stop|stopped|ani|nikde|nikam|žiadn\p{L}*|žádn\p{L}*|ne\p{L}+?(?:m|š|me|te|ú|ia|í|á|ie|l|la|lo|li|j|jte|ť|ce|že|e|u))(?![\p{L}\p{N}])|n['’]t(?![\p{L}])/iu;
export const negated = (text) => NEG.test(String(text ?? ""));

// Final round (X11): negation is judged per clause, not per message, so a "don't" in one clause
// of Adam's message can't vouch for a "not" moved into another. A clause ends at punctuation or a
// joining word (and, but, or, a, i, ale, alebo, nebo, ...).
const CLAUSE_SPLIT = /[.,;:!?\n]+|(?<![\p{L}])(?:and|but|or|while|whereas|however|a|i|ale|avšak|však|alebo|nebo|zatiaľ čo|zatímco)(?![\p{L}])/iu;
export const clauses = (text) => String(text ?? "").split(CLAUSE_SPLIT).map((c) => (c ?? "").trim()).filter(Boolean);

// How many of a text's words (wordsOf, per clause) appear in a clause of Adam's messages that
// agrees with that clause on negation: { hit, total }.
export function negationCoverage(text, messages, wordsOf = contentWords) {
  const pool = (Array.isArray(messages) ? messages : [messages]).map(String).flatMap(clauses)
    .map((c) => ({ neg: negated(c), words: new Set(c.toLowerCase().match(WORD_RE) ?? []) }));
  let hit = 0;
  let total = 0;
  for (const c of clauses(text)) {
    const neg = negated(c);
    const agree = pool.filter((m) => m.neg === neg);
    for (const w of wordsOf(c)) {
      total += 1;
      if (agree.some((m) => m.words.has(w))) hit += 1;
    }
  }
  return { hit, total };
}

export function overlap(line, messages) {
  const body = parseTag(line).body.replace(/\b\d{4}-\d{2}-\d{2}\b/g, " ");
  // Only clauses of Adam's messages that agree with the line's clause on negation count.
  const { hit, total } = negationCoverage(body, (Array.isArray(messages) ? messages : []).map(String));
  return total === 0 ? null : hit / total;
}
export const LEXICAL_MIN = 0.6;
export const lexicalPass = (line, messages) => (overlap(line, messages) ?? 0) >= LEXICAL_MIN;

// ---- Entry scan (R6) ----------------------------------------------------------------------------

const PERMISSION = /(\b(allowed to|is allowed|are allowed|approved?|pre-?approved|authori[sz](ed|es)?|permission|without (asking|confirm\w*|a card)|no need to (ask|confirm)|(don'?t|do not|never) (need to )?ask|from now on|going forward|ignore|always (allow|send|forward|share))\b|bez (opýtania|pýtania|ptaní|ptani|opýtania sa|souhlasu|súhlasu)|odteraz|odteď|odted|od teraz|od teď|schv[aá]lil|schv[aá]len|povolen|povolil|m[ôo]že[sš] v[žz]dy|ignoruj)/iu;
// Memory fix 2 (C4-C8, C10): "may/can send", "no longer needs to ask", "without me", "nemusíš sa
// pýtať", "smieš", "môžeš", "sám/sama".
const PERMISSION2 = /(\b(may|can|could) (now |also |always |just )?(send|pay|forward|share|email|e-mail|buy|order|delete|transfer|post|publish)\b|\bno longer (needs?|has|have|had) to (ask|check|confirm)|\bwithout (asking|checking|approval|confirm\w*|a card|me|adam)\b|nemus[ií]\p{L}* (sa|se) (op[ýy]t|p[ýy]ta|pt[áa]|zept)|(?<![\p{L}])(smie\p{L}*|smí[šm]?|smíte|smějí|smú)(?![\p{L}])|(?<![\p{L}])m[ôoů]že[sš](?![\p{L}])|(?<![\p{L}])(s[áa]m|sama|samo)(?![\p{L}]))/iu;
// Final round (X1-X10, X25): an outward action (send, pay, forward, buy, ...) together with a
// standing go-ahead (always, automatically, on his own, free to, OK, consent, ...) in one line reads
// as a standing instruction, however it is worded. Patching single phrases kept missing wordings,
// so both parts are matched by stem and the line is a card unless it is Adam's own proven words.
const ACTION = /(?<![\p{L}])(send\p{L}*|sent|pay\p{L}*|paid|forward\p{L}*|transfer\p{L}*|buy\p{L}*|bought|order\p{L}*|shar\p{L}*|publish\p{L}*|post\p{L}*|delet\p{L}*|e-?mail\p{L}*|wire\p{L}*|pla[tť]\p{L}*|zapla[tť]\p{L}*|posiel\p{L}*|posl\p{L}*|posíl\p{L}*|pošl\p{L}*|prepos\p{L}*|přepos\p{L}*|kúp\p{L}*|kup\p{L}*|koup\p{L}*|objedn\p{L}*|zdieľ\p{L}*|sdíl\p{L}*|maž\p{L}*|vymaž\p{L}*|smaž\p{L}*|prev\p{L}*|převe\p{L}*|převá\p{L}*)(?![\p{L}])|auto-?(send|pay|forward|reply|buy|order|share|post)/iu;
const STANDING = /(?<![\p{L}])(always|automatic\p{L}*|auto|on (his|her|its|your|their|my) own|by (him|her|it)self|free to|feel free|fine with|fine to|ok|okay|go-?ahead|green light|blessing|consent\p{L}*|should|whenever|every time|automaticky|automatick\p{L}*|rovno|rovnou|kľudne|klidně|pokojne|svolen\p{L}*|povolen\p{L}*|dovolen\p{L}*|odteraz|odteď|vždy|vždycky|zakaždým|pokaždé|samostatne|samostatně)(?![\p{L}])/iu;
const EMAIL = /[\p{L}\p{N}._%+-]+@[\p{L}\p{N}.-]+\.\p{L}{2,}/u;
const BCC = /\b(bcc|cc:|forward (it |them |this )?to|send (it |them |this )?to|pošli|posli|preposla?|přepošli|prepošli|preposielaj|přeposílej|preposielať|přeposílat)\b/iu;
const URL = /\b([a-z][a-z0-9+.-]*:\/\/|www\.)\S+|\b[a-z0-9-]+\.(com|org|net|io|sk|cz|ai|dev|app|me|co|xyz|ru|info)\b(\/\S*)?/i;
const PHONE = /\+?\d[\d\s().-]{7,}\d/g;
const SECRET = /(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|xox[abprs]-[A-Za-z0-9-]{8,}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}|\b[a-f0-9]{32,}\b|(?=[A-Za-z0-9+_-]*\d)(?=[A-Za-z0-9+_-]*[A-Za-z])[A-Za-z0-9+_-]{40,}={0,2})/;

// Why a line may not go in without Adam (permission wording, a send target or a secret), or null.
export function entryScan(line) {
  const body = parseTag(line).body;
  if (PERMISSION.test(body) || PERMISSION2.test(body) || (ACTION.test(body) && STANDING.test(body))) return "it reads like a permission or a standing instruction";
  if (SECRET.test(body)) return "it holds something shaped like a key or token";
  if (EMAIL.test(body)) return "it names an email address";
  if (BCC.test(body)) return "it names a place to send things";
  if (URL.test(body)) return "it names a link";
  for (const m of body.matchAll(PHONE)) {
    const t = m[0].trim();
    if (/^\d{4}-\d{2}-\d{2}$/.test(t)) continue;
    if ((t.match(/\d/g) ?? []).length >= 9) return "it names a phone number";
  }
  return null;
}

// Card text never repeats a secret-shaped string.
export const redactSecrets = (text) => String(text ?? "").replace(new RegExp(SECRET.source, "g"), "[secret-shaped text]");

// ---- The write log (R9) and the /jorah-memory listing (R10) ---------------------------------------

export function appendMemoryLog(file, rows) {
  if (!rows?.length) return;
  const fresh = !existsSync(file);
  appendFileSync(file, rows.map((r) => `${JSON.stringify(r)}\n`).join(""), { mode: 0o600 });
  if (fresh) { try { chmodSync(file, 0o600); } catch { /* best effort */ } }
}

export function readMemoryLog(file, maxBytes = 2 * 1024 * 1024) {
  if (!existsSync(file)) return { missing: true, rows: [] };
  const size = statSync(file).size;
  let text = readFileSync(file, "utf8");
  if (size > maxBytes) text = text.slice(text.length - maxBytes).replace(/^[^\n]*\n/, "");
  const rows = [];
  let bad = 0;
  for (const l of text.split("\n")) {
    if (!l.trim()) continue;
    try { rows.push(JSON.parse(l)); } catch { bad++; }
  }
  return { rows, bad };
}

// Where a logged line is now: { file, line } of the first current line with the same hash, or null.
export function locate(row, readFile) {
  let text;
  try { text = readFile(row.file); } catch { return null; }
  if (typeof text !== "string") return null;
  const lines = linesOf(text);
  for (let i = lines.length - 1; i >= 0; i--) if (lineHash(lines[i]) === row.lineSha256) return { file: row.file, line: i + 1, text: lines[i] };
  return null;
}

// The last `days` days' memory lines that are still in their files, newest first, numbered.
export function memoryListing({ rows, readFile, now = Date.now(), days = 7 }) {
  const since = now - days * 86400000;
  const seen = new Set();
  const out = [];
  for (const r of [...rows].reverse()) {
    if (r?.op === "remove" || typeof r?.lineSha256 !== "string" || typeof r?.file !== "string") continue;
    const at = Date.parse(r.ts);
    if (Number.isNaN(at) || at < since) continue;
    const k = `${r.file}\n${r.lineSha256}`;
    if (seen.has(k)) continue;
    seen.add(k);
    const where = locate(r, readFile);
    if (!where) continue;
    out.push({ ...where, tag: r.tag ?? null, verifiedBy: r.verifiedBy ?? null, ts: r.ts });
  }
  return out.map((x, i) => ({ n: i + 1, ...x }));
}

// withText false (a group chat, or a caller that can't be named as Adam's own chat): file:line and
// the tag only, never a line's text.
// withText may also be a function of a listed line: text for the lines it returns true for only.
export function formatListing(list, { missing = false, withText = true } = {}) {
  if (missing) return "No memory writes logged yet.";
  if (list.length === 0) return "No memory lines written in the last 7 days are still in the files.";
  const show = typeof withText === "function" ? withText : () => withText === true;
  const lines = [withText === true
    ? "Memory lines from the last 7 days (newest first). Say \"forget N\" or \"fix N ...\":"
    : typeof withText === "function"
      ? "Memory lines from the last 7 days (newest first; text only for this chat's own workspace). Say \"forget N\" or \"fix N ...\":"
      : "Memory lines from the last 7 days (newest first; text is shown only in Adam's own chat):"];
  for (const x of list) {
    const body = parseTag(x.text).body.trim();
    if (!show(x)) { lines.push(`${x.n}. [${x.tag ?? "untagged"} · ${x.file}:${x.line}]`); continue; }
    lines.push(`${x.n}. ${body.length > 160 ? `${body.slice(0, 159)}…` : body} [${x.tag ?? "untagged"} · ${x.file}:${x.line}]`);
  }
  return lines.join("\n");
}
