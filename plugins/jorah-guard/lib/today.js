// /jorah-today (docs/plan/13-autonomy.md 6.5): what Jorah did alone today, from the guard's own
// decision log. Pure apart from readTail. The log holds no arguments, so this counts tool calls,
// not what they did; a missing or unreadable log says so instead of showing zeros.

import { closeSync, existsSync, fstatSync, openSync, readSync } from "node:fs";
import { classify } from "./policy.js";
import { locate } from "./memory.js";
import { ownerLine } from "./owner-book.js";
import { laneLines } from "./lane-shadow.js";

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
  supply_restore: "ask Jorah to delete the supply record again (supply_forget)",
  youtube_pack: "ask Jorah to delete the pack it saved",
};
const LEDGER_CLASSES = ["schedule", "ownWordsWrite", "localWrite"];

function timeOf(ms, timeZone) {
  return new Intl.DateTimeFormat("en-GB", { timeZone, hour: "2-digit", minute: "2-digit", hour12: false }).format(ms);
}

// What a ledger entry can be reversed by (memory fix 2): the reminder's cron job id, the loop's id.
// Logged by after_tool_call as a "ref" row keyed by the call id. A reminder's name is never logged
// or shown (it is Adam's wording, and the ledger also reaches groups and the model): with no id,
// the entry says to look it up in the automations list. An old row with a name shows the same.
export function refText(ref) {
  if (!ref || typeof ref !== "object") return null;
  if (typeof ref.jobId === "string" && ref.jobId) return `job ${ref.jobId.slice(0, 80)}`;
  if (ref.noId === true || (typeof ref.name === "string" && ref.name)) return "job id unknown: check the automations list (cron list)";
  if (typeof ref.loopId === "string" && ref.loopId) return `loop ${ref.loopId.slice(0, 20)}`;
  return null;
}

export function doneLedger({ entries, matrix, memory, readFile, today, timeZone = "Europe/Bratislava", refs = new Map() }) {
  const items = [];
  for (const e of entries) {
    if (e.verdict !== "allow" || e.readAction === true) continue;
    const cls = classify(matrix, e.tool);
    if (!LEDGER_CLASSES.includes(cls)) continue;
    const at = Date.parse(e.t);
    const what = cls === "schedule" ? "reminder" : cls === "ownWordsWrite" ? "open loop" : "record";
    const undo = REVERSAL[e.tool] ?? REVERSAL[cls] ?? `ask Jorah to undo that ${e.tool} call`;
    const id = typeof e.call === "string" ? refText(refs.get(e.call)) : null;
    items.push({ at, text: `${timeOf(at, timeZone)} ${what} (${e.tool}${id ? `, ${id}` : ""}): ${undo}` });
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
    const undo = where ? "forget it: \"forget N\" (N from the memory list)" : "nothing to undo";
    items.push({ at, text: `${timeOf(at, timeZone)} memory line (${r.tag ?? "untagged"}, ${r.verifiedBy}) at ${place}: ${undo}` });
  }
  items.sort((a, b) => a.at - b.at);
  if (items.length === 0 && notes.length === 0) return [];
  return ["Done without asking (say which number to undo):", ...items.map((x, i) => `${i + 1}. ${x.text}`), ...notes];
}

// The decision-log entries of one local day, the per-call references, the unreadable count, and
// (R6, 2026-12-02) each card's outcome and shadow verdict by cardId.
export function dayEntries(tail, { now = Date.now(), timeZone = "Europe/Bratislava" } = {}) {
  const today = localDate(now, timeZone);
  let unreadable = 0;
  const entries = [];
  const refs = new Map();
  const outcomes = new Map();
  const shadows = new Map();
  const owners = [];
  const lanes = [];
  for (const line of String(tail?.text ?? "").split("\n")) {
    if (!line.trim()) continue;
    let e;
    try { e = JSON.parse(line); } catch { unreadable++; continue; }
    const at = Date.parse(e?.t);
    if (Number.isNaN(at) || localDate(at, timeZone) !== today) continue;
    if (e.verdict === "ref" && typeof e.call === "string") { refs.set(e.call, e.ref); continue; }
    if (e.verdict === "outcome" && typeof e.cardId === "string") { outcomes.set(e.cardId, e.outcome); continue; }
    if (e.verdict === "shadow" && typeof e.cardId === "string") { shadows.set(e.cardId, e); continue; }
    if (e.verdict === "owner") { owners.push(e); continue; }
    if (e.verdict === "lane") { lanes.push(e); continue; }
    if (!["allow", "confirm", "block"].includes(e.verdict)) continue;
    entries.push(e);
  }
  return { today, entries, refs, unreadable, outcomes, shadows, owners, lanes };
}

// Cards and the second check beside Adam (R6). cards: today's confirm rows. A count with no source
// says "unknown", never 0: a card whose outcome row is missing is "no outcome logged", and with no
// card that has both a shadow verdict and Adam's answer the agreement is unknown.
export function cardLines(cards, { outcomes = new Map(), shadows = new Map() } = {}) {
  if (cards.length === 0) return [];
  const lines = [];
  const named = { approved: "approved", denied: "declined", expired: "expired", cancelled: "cancelled", unknown: "outcome unknown" };
  const out = cards.map((e) => (typeof e.cardId === "string" && outcomes.has(e.cardId) ? outcomes.get(e.cardId) : null));
  const counted = countBy(out.filter((o) => o !== null), (o) => named[o] ?? "outcome unknown");
  const none = out.filter((o) => o === null).length;
  const parts = counted.map(([k, n]) => `${k} ${n}`);
  if (none) parts.push(`no outcome logged ${none}`);
  lines.push(`Card outcomes: ${parts.join(", ")}.`);

  const checked = cards.filter((e) => typeof e.cardId === "string" && shadows.has(e.cardId)).map((e) => ({ e, s: shadows.get(e.cardId), o: outcomes.get(e.cardId) ?? null }));
  const pending = cards.filter((e) => e.shadow && !(typeof e.cardId === "string" && shadows.has(e.cardId))).length;
  if (checked.length === 0 && pending === 0) {
    lines.push("Second check in shadow: no card today carried one.");
    return lines;
  }
  const ran = checked.filter((x) => typeof x.s.wouldPass === "boolean");
  const skip = ran.filter((x) => x.s.wouldPass === true);
  const notRun = checked.filter((x) => typeof x.s.wouldPass !== "boolean");
  const parts2 = [`${ran.length} checked`];
  if (notRun.length) parts2.push(`${notRun.length} not run (${listed(countBy(notRun, (x) => x.s.skipped ?? "unknown"))})`);
  if (pending) parts2.push(`${pending} with no verdict logged`);
  lines.push(`Second check in shadow: ${parts2.join(", ")}.`);
  lines.push(ran.length
    ? `- cards it would have skipped: ${skip.length}${skip.length ? ` (${listed(countBy(skip, (x) => x.s.shadow ?? x.e.tool))})` : ""}`
    : "- cards it would have skipped: unknown (no check ran)");
  const answered = ran.filter((x) => x.o === "approved" || x.o === "denied");
  if (answered.length === 0) {
    lines.push("- agreement with Adam: unknown (no checked card has Adam's answer yet)");
    return lines;
  }
  const agree = answered.filter((x) => (x.s.wouldPass === true) === (x.o === "approved"));
  const passDenied = answered.filter((x) => x.s.wouldPass === true && x.o === "denied").length;
  const failApproved = answered.filter((x) => x.s.wouldPass === false && x.o === "approved").length;
  const miss = [passDenied ? `would pass, Adam declined ${passDenied}` : "", failApproved ? `would ask, Adam approved ${failApproved}` : ""].filter(Boolean);
  lines.push(`- agreement with Adam: ${agree.length} of ${answered.length}${miss.length ? ` (${miss.join("; ")})` : ""}`);
  return lines;
}

// Pushes and pull requests jorah-github made with no card (R3), from its cardless log
// (plugins/jorah-github private-push.js cardlessRecord): one JSON line each,
// { v: 1, at: ISO, kind: "push" | "pr", rule: "R3", repo, branch, project, head, base, files, pr }.
// pushes: readTail() of that file, { missing: true }, or undefined when none is configured. A line
// of any other shape is counted as unreadable, never as a push.
export function pushLine(pushes, { today, timeZone = "Europe/Bratislava" }) {
  if (pushes === undefined || pushes === null) return "Pushes without a card: unknown (no push log configured).";
  if (pushes.missing) return "Pushes without a card: unknown (no push log yet).";
  let push = 0;
  let pr = 0;
  let bad = 0;
  for (const line of String(pushes.text ?? "").split("\n")) {
    if (!line.trim()) continue;
    let r;
    try { r = JSON.parse(line); } catch { bad++; continue; }
    const at = Date.parse(r?.at);
    if (r?.v !== 1 || r.rule !== "R3" || (r.kind !== "push" && r.kind !== "pr") || Number.isNaN(at)) { bad++; continue; }
    if (localDate(at, timeZone) !== today) continue;
    if (r.kind === "pr") pr++;
    else push++;
  }
  const n = push + pr;
  const split = n ? [`${push} push${push === 1 ? "" : "es"}`, `${pr} pull request${pr === 1 ? "" : "s"}`] : [];
  const notes = [...split, pushes.cut ? "only the end of the log was read" : "", bad ? `${bad} line${bad === 1 ? "" : "s"} unreadable` : ""].filter(Boolean);
  return `Pushes without a card: ${n}${notes.length ? ` (${notes.join("; ")})` : ""}.`;
}

export function summarizeDay(tail, { matrix, now = Date.now(), timeZone = "Europe/Bratislava", memory, readFile, pushes, owner, lanes: laneStatus } = {}) {
  if (!tail || tail.missing) return "No decision log yet, so what Jorah did today is unknown.";
  if (!matrix) return "The permission list is unreadable, so today's log can't be sorted.";
  const { today, entries, refs, unreadable, outcomes, shadows, owners, lanes } = dayEntries(tail, { now, timeZone });
  // R1 and R5 in shadow: nothing printed while they are off, so the summary reads as before.
  const shadowLines = [...ownerLine(owners, owner), ...laneLines(lanes, laneStatus)];
  const head = `Today (${today}), from the guard's log:`;
  const notes = [];
  if (tail.cut && entries.length > 0) notes.push("Only the last 4 MB of the log were read, so earlier calls today may be missing.");
  if (unreadable > 0) notes.push(`${unreadable} log line${unreadable === 1 ? "" : "s"} couldn't be read.`);
  if (entries.length === 0) return [head, "Nothing logged today.", pushLine(pushes, { today, timeZone }), ...shadowLines, ...notes].join("\n");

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
  lines.push(...cardLines(cards, { outcomes, shadows }));
  lines.push(pushLine(pushes, { today, timeZone }));
  lines.push(...shadowLines);
  const blocks = entries.filter((e) => e.verdict === "block");
  lines.push(blocks.length ? `Blocked: ${blocks.length} (${listed(countBy(blocks, (e) => e.tool))}).` : "Blocked: 0.");
  lines.push(`By agent: ${listed(countBy(entries, (e) => e.agent ?? "unknown"), 5)}.`);
  lines.push(...doneLedger({ entries, matrix, memory, readFile, today, timeZone, refs }));
  return [...lines, ...notes].join("\n");
}
