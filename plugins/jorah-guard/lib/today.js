// /jorah-today (docs/plan/13-autonomy.md 6.5): what Jorah did alone today, from the guard's own
// decision log. Pure apart from readTail. The log holds no arguments, so this counts tool calls,
// not what they did; a missing or unreadable log says so instead of showing zeros.

import { closeSync, existsSync, fstatSync, openSync, readSync } from "node:fs";
import { classify } from "./policy.js";
import { locate } from "./memory.js";

const TAIL_BYTES = 4 * 1024 * 1024;

// The last maxBytes of the log, without a cut first line. { text, cut } or { missing: true }.
export function readTail(file, maxBytes = TAIL_BYTES) {
  if (!existsSync(file)) return { missing: true };
  const fd = openSync(file, "r");
  try {
    const size = fstatSync(fd).size;
    const n = Math.min(size, maxBytes);
    const buf = Buffer.alloc(n);
    readSync(fd, buf, 0, n, size - n);
    let text = buf.toString("utf8");
    const cut = n < size;
    if (cut) text = text.slice(text.indexOf("\n") + 1);
    return { text, cut };
  } finally {
    closeSync(fd);
  }
}

const WRITES = [
  ["fileWrite", "Files"], ["memoryWrite", "Memory"], ["skill", "Skills"], ["schedule", "Schedules"],
  ["spawn", "Jobs started"], ["localWrite", "Records"], ["ownWordsWrite", "Open loops"],
  ["proactiveSend", "Notices queued"], ["message", "Messages"], ["github", "GitHub (then its own card)"],
];

const localDate = (ms, timeZone) => new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(ms);

function countBy(list, key) {
  const m = new Map();
  for (const e of list) m.set(key(e), (m.get(key(e)) ?? 0) + 1);
  return [...m.entries()].sort((a, b) => b[1] - a[1]);
}

const listed = (pairs, max = 4) => pairs.slice(0, max).map(([k, n]) => `${k} ${n}`).join(", ") + (pairs.length > max ? ", …" : "");

// The "done without asking" ledger (memory contract, 2026-11-30): each reminder, loop, record and
// memory line Jorah wrote today without a card, numbered, with what undoing it takes. The decision
// log holds no arguments, so a call is named by its tool and time; a memory line by file:line
// (memory-writes.jsonl rows, matched to the file by hash; never the text).
const REVERSAL = {
  schedule: "cancel it: ask Jorah to remove that reminder (cron remove)",
  loop_propose: "drop it: ask Jorah to drop that loop (loop_drop)",
  loop_done: "reopen it: ask Jorah to propose the loop again (loop_propose)",
  loop_drop: "bring it back: ask Jorah to propose the loop again (loop_propose)",
  project_note: "ask Jorah to remove the note from the project's notes",
  project_answer: "ask Jorah to answer the project's question again",
  project_task_result: "ask Jorah to correct the task's result",
  project_start: "ask Jorah to pause the project",
  supply_save: "ask Jorah to remove or correct the supply record",
  youtube_pack: "ask Jorah to delete the pack it saved",
};
const LEDGER_CLASSES = ["schedule", "ownWordsWrite", "localWrite"];

function timeOf(ms, timeZone) {
  return new Intl.DateTimeFormat("en-GB", { timeZone, hour: "2-digit", minute: "2-digit", hour12: false }).format(ms);
}

export function doneLedger({ entries, matrix, memory, readFile, today, timeZone = "Europe/Bratislava" }) {
  const items = [];
  for (const e of entries) {
    if (e.verdict !== "allow" || e.readAction === true) continue;
    const cls = classify(matrix, e.tool);
    if (!LEDGER_CLASSES.includes(cls)) continue;
    const at = Date.parse(e.t);
    const what = cls === "schedule" ? "reminder" : cls === "ownWordsWrite" ? "open loop" : "record";
    const undo = REVERSAL[e.tool] ?? REVERSAL[cls] ?? `ask Jorah to undo that ${e.tool} call`;
    items.push({ at, text: `${timeOf(at, timeZone)} ${what} (${e.tool}): ${undo}` });
  }
  const notes = [];
  if (memory?.unreadable) notes.push("Memory writes: unknown (the memory log couldn't be read).");
  for (const r of memory?.rows ?? []) {
    const at = Date.parse(r?.ts);
    if (Number.isNaN(at) || localDate(at, timeZone) !== today) continue;
    if (r.verifiedBy === "card" || typeof r.file !== "string") continue;
    if (r.op === "remove") {
      items.push({ at, text: `${timeOf(at, timeZone)} memory line removed from ${r.file} (Adam typed the ask): add it back by hand if it was wrong` });
      continue;
    }
    const where = typeof readFile === "function" ? locate(r, readFile) : null;
    const place = where ? `${where.file}:${where.line}` : `${r.file} (no longer in the file)`;
    const undo = where ? "forget it: /jorah-memory, then \"forget N\"" : "nothing to undo";
    items.push({ at, text: `${timeOf(at, timeZone)} memory line (${r.tag ?? "untagged"}, ${r.verifiedBy}) at ${place}: ${undo}` });
  }
  items.sort((a, b) => a.at - b.at);
  if (items.length === 0 && notes.length === 0) return [];
  return ["Done without asking (say which number to undo):", ...items.map((x, i) => `${i + 1}. ${x.text}`), ...notes];
}

export function summarizeDay(tail, { matrix, now = Date.now(), timeZone = "Europe/Bratislava", memory, readFile } = {}) {
  if (!tail || tail.missing) return "No decision log yet, so what Jorah did today is unknown.";
  if (!matrix) return "The permission list is unreadable, so today's log can't be sorted.";
  const today = localDate(now, timeZone);
  let unreadable = 0;
  const entries = [];
  for (const line of String(tail.text ?? "").split("\n")) {
    if (!line.trim()) continue;
    let e;
    try { e = JSON.parse(line); } catch { unreadable++; continue; }
    const at = Date.parse(e?.t);
    if (Number.isNaN(at) || localDate(at, timeZone) !== today) continue;
    if (!["allow", "confirm", "block"].includes(e.verdict)) continue;
    entries.push(e);
  }
  const head = `Today (${today}), from the guard's log:`;
  const notes = [];
  if (tail.cut && entries.length > 0) notes.push("Only the last 4 MB of the log were read, so earlier calls today may be missing.");
  if (unreadable > 0) notes.push(`${unreadable} log line${unreadable === 1 ? "" : "s"} couldn't be read.`);
  if (entries.length === 0) return [head, "Nothing logged today.", ...notes].join("\n");

  const allowed = entries.filter((e) => e.verdict === "allow");
  const alone = allowed.filter((e) => e.readAction !== true && WRITES.some(([c]) => classify(matrix, e.tool) === c));
  const lines = [head, "Done without a card:"];
  let any = false;
  for (const [cls, label] of WRITES) {
    const mine = alone.filter((e) => classify(matrix, e.tool) === cls);
    if (mine.length === 0) continue;
    any = true;
    lines.push(`- ${label}: ${mine.length} (${listed(countBy(mine, (e) => e.tool))})`);
  }
  if (!any) lines.push("- no writes");
  const second = alone.filter((e) => e.second === "pass");
  if (second.length) lines.push(`- of these, allowed by the second check: ${second.length} (${listed(countBy(second, (e) => e.tool))})`);
  const secondNo = entries.filter((e) => e.verdict === "confirm" && typeof e.second === "string" && e.second !== "pass");
  if (secondNo.length) lines.push(`- second check said ask Adam: ${secondNo.length} (${listed(countBy(secondNo, (e) => e.second))})`);
  lines.push(`Reads and searches: ${allowed.length - alone.length}.`);
  const cards = entries.filter((e) => e.verdict === "confirm");
  lines.push(cards.length ? `Cards shown: ${cards.length} (${listed(countBy(cards, (e) => e.tool))}).` : "Cards shown: 0.");
  const blocks = entries.filter((e) => e.verdict === "block");
  lines.push(blocks.length ? `Blocked: ${blocks.length} (${listed(countBy(blocks, (e) => e.tool))}).` : "Blocked: 0.");
  lines.push(`By agent: ${listed(countBy(entries, (e) => e.agent ?? "unknown"), 5)}.`);
  lines.push(...doneLedger({ entries, matrix, memory, readFile, today, timeZone }));
  return [...lines, ...notes].join("\n");
}
