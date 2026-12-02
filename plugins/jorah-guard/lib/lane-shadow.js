// R5 lanes in shadow (docs/plan/14-lanes.md section 7, docs/plan/13-autonomy.md section 10.2 R5).
// What the lane rule WOULD refuse, for a log row and a count in /jorah-today. Nothing here blocks:
// the guard's verdict is decided as before, and these checks only add a row beside it.
//
// The lanes file is read once at start. Unset: nothing runs and nothing is logged. Set but refused:
// one warning, no rows, and /jorah-today says the file was refused, since every call's lane would
// be unknown and an enforced lane rule would block them all (fail closed). That is said, not done:
// in shadow nothing is enforced, so a refused file can't loosen anything.

import { readFileSync } from "node:fs";
import { describeLane, freeTextMayEnter, isObservedPath, laneForJob, mayReadObserved, mayUseTool, parseLanes } from "./lanes.js";
import { validateHandoff } from "./handoff.js";
import { agentJobKind, jobKind } from "./policy.js";

// The permission matrix's lists of tool names (lanes.test.js keeps its own copy and checks they
// match). Their union is what the guard knows, and every one must be in the lanes catalogue.
export const MATRIX_TOOL_LISTS = Object.freeze([
  "read", "taintRead", "shapedRead", "viewRead", "search", "url", "fileWrite", "memoryWrite", "skill", "schedule",
  "spawn", "codingJob", "github", "message", "sandboxShell", "acpFollowup", "blocked", "proactiveSend",
  "localWrite", "ownWordsWrite", "confirmAlways", "cronOnly",
]);

export function matrixTools(matrix) {
  const out = new Set();
  for (const k of MATRIX_TOOL_LISTS) for (const t of Array.isArray(matrix?.[k]) ? matrix[k] : []) if (typeof t === "string") out.add(t);
  return [...out];
}

// { state: "off" } | { state: "on", registry } | { state: "refused", errors }
export function loadLanes(file, matrix) {
  if (typeof file !== "string" || file === "") return { state: "off" };
  let json;
  try {
    json = JSON.parse(readFileSync(file, "utf8"));
  } catch (e) {
    return { state: "refused", errors: [`lanes file unreadable: ${e?.code ?? e?.name ?? "error"}`] };
  }
  const { registry, errors } = parseLanes(json, { knownTools: matrixTools(matrix) });
  if (!registry) return { state: "refused", errors: errors.length ? errors : ["lanes file refused"] };
  return { state: "on", registry };
}

// Tools that read or change a file by path, for the observed-file rule (step 6).
const FILE_TOOLS = new Set(["read", "edit", "apply_patch"]);
const pathsOf = (params, derivedPaths) => {
  const out = [];
  for (const v of [params?.path, params?.file_path, params?.filePath]) if (typeof v === "string") out.push(v);
  if (Array.isArray(derivedPaths)) for (const v of derivedPaths) if (typeof v === "string") out.push(v);
  return out;
};

// The lane a spawn's brief goes to: an ACP coding job, or a helper agent named in agentId.
function targetLane(registry, params) {
  if (params?.runtime === "acp") return laneForJob(registry, "coding-job");
  const kind = agentJobKind(params?.agentId);
  return kind ? laneForJob(registry, kind) : null;
}

// Before a call: { job, lane, would: [{ rule, why }] }. `would` is empty when the lane rule has
// nothing against the call.
export function laneBefore({ registry, tool, params = {}, derivedPaths, ctx = {}, run = {}, settings = {}, matrix = {} }) {
  const job = jobKind({ ctx, run, settings, matrix });
  const lane = job ? laneForJob(registry, job) : null;
  const would = [];
  if (!lane) {
    would.push({ rule: "unknown-lane", why: `job kind ${job ?? "unknown"} is in no lane` });
    return { job, lane: null, label: null, would };
  }
  const label = describeLane(registry, lane);
  if (!mayUseTool(registry, lane, tool)) would.push({ rule: "tool", why: `lane ${label} may not use ${tool}` });
  if (tool === "sessions_spawn") {
    const to = targetLane(registry, params);
    const brief = [params.task, params.message, params.prompt].some((v) => typeof v === "string" && v.trim() !== "");
    if (brief && !freeTextMayEnter(registry, lane, to)) {
      would.push({ rule: "brief", why: `a free-text brief from ${lane} to ${to ?? "an unknown lane"} needs the second check or a card` });
    }
  }
  if (FILE_TOOLS.has(tool) && !mayReadObserved(registry, lane) && pathsOf(params, derivedPaths).some(isObservedPath)) {
    would.push({ rule: "observed", why: `lane ${lane} may not read an observed file` });
  }
  return { job, lane, label, would };
}

// Results that cross lanes (step 5): checked against the hand-off contract.
export const HANDOFF_TOOLS = Object.freeze(["coding_job_status", "project_status", "project_task_result"]);

// After a call: null when the tool isn't a crossing, else { ok, why }. The result's structured part
// (details) is what would be checked; a result with none is checked as it is.
export function laneAfter({ registry, tool, result }) {
  if (!HANDOFF_TOOLS.includes(tool)) return null;
  const body = result && typeof result === "object" && "details" in result ? result.details : result;
  const r = validateHandoff(body, { knownLanes: registry?.lanes instanceof Map ? [...registry.lanes.keys()] : undefined });
  return r.ok ? { ok: true } : { ok: false, why: `result is not a hand-off (${r.errors.length} problem${r.errors.length === 1 ? "" : "s"}: ${String(r.errors[0]).slice(0, 60)})` };
}

// For /jorah-today: nothing when lanes are off, so the summary reads as before.
export function laneLines(rows, status) {
  if (!status || status.state === "off") return [];
  if (status.state === "refused") return ["Lanes (shadow): the lanes file was refused, so every lane is unknown; enforced, the lane rule would block every call."];
  if (!rows.length) return ["Lanes (shadow): nothing today the lane rule would have refused."];
  const by = new Map();
  for (const r of rows) for (const w of Array.isArray(r.would) ? r.would : ["unknown"]) by.set(w, (by.get(w) ?? 0) + 1);
  const parts = [...by].sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k} ${n}`);
  return [`Lanes (shadow): ${rows.length} call${rows.length === 1 ? "" : "s"} the lane rule would have refused (${parts.join(", ")}); nothing was blocked.`];
}
