// Lanes (docs/plan/13-autonomy.md R5, docs/plan/14-lanes.md). A lane is a kind of job that may hold
// at most two of: outside text, Adam's private data or a secret, and a way out to someone else. The
// registry is config/lanes.json. "Lane" is not "room": a room (lib/rooms.js) is a project's agent;
// a lane is what kind of job runs, and a room's chat is in the orchestrator lane.
//
// Pure: no file reads, no network, no state. The caller reads the file and passes the parsed JSON.
// NOT WIRED YET: nothing in index.js or policy.js calls this module (14-lanes.md section 7 says where).
//
// Fails closed: a registry with any fault is refused whole (registry null), never half loaded, and
// every question about an unknown lane, tool or job kind answers no (or null).

import { posix } from "node:path";

export const TRAITS = Object.freeze(["outsideText", "privateData", "wayOut"]);
const TRAIT_SET = new Set(TRAITS);
const TOP_KEYS = new Set(["version", "about", "toolsAbout", "tools", "noLane", "lanes"]);
const LANE_KEYS = new Set(["about", "outsideText", "privateData", "wayOut", "wayOutIs", "tools", "jobKinds"]);
const NO_LANE_KEYS = new Set(["about", "tools"]);
const LANE_ID = /^[a-z][a-z0-9-]{0,31}$/;
const TOOL = /^[a-z][a-z0-9_]{0,63}$/;
const JOB_KIND = /^[a-z][a-z0-9-]{0,39}$/;

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const short = (v) => String(v).slice(0, 64);

// The registry, checked. Returns { registry, errors }: registry is null whenever errors isn't empty.
// knownTools: every tool the guard knows (the permission matrix's tool lists and the plugins'
// manifests). Each must be in the registry's catalogue, so a new tool can't arrive in no lane.
export function parseLanes(json, { knownTools = [] } = {}) {
  const errors = [];
  const fail = () => ({ registry: null, errors });
  if (!isObj(json) || json.version !== 1) { errors.push("lanes file: needs version 1"); return fail(); }
  for (const k of Object.keys(json)) if (!TOP_KEYS.has(k)) errors.push(`lanes file: unknown field ${short(k)}`);
  if (!isObj(json.tools)) errors.push("lanes file: needs a tools object (tool name to its traits)");
  if (!isObj(json.lanes) || Object.keys(json.lanes).length === 0) errors.push("lanes file: needs a lanes object with at least one lane");
  if (json.noLane !== undefined && !isObj(json.noLane)) errors.push("lanes file: noLane must be an object");
  if (errors.length) return fail();

  // The tool catalogue: name to traits.
  const tools = new Map();
  for (const [name, traits] of Object.entries(json.tools)) {
    if (!TOOL.test(name)) { errors.push(`tool ${short(name)}: bad name`); continue; }
    if (!Array.isArray(traits) || traits.some((t) => !TRAIT_SET.has(t)) || new Set(traits).size !== traits.length) {
      errors.push(`tool ${name}: traits must be a list drawn once each from ${TRAITS.join(", ")}`); continue;
    }
    tools.set(name, Object.freeze(new Set(traits)));
  }
  for (const t of knownTools) if (!tools.has(t)) errors.push(`tool ${short(t)}: the guard knows it but the lanes catalogue doesn't`);

  // Tools that no lane may use.
  const noLane = new Set();
  if (isObj(json.noLane)) {
    for (const k of Object.keys(json.noLane)) if (!NO_LANE_KEYS.has(k)) errors.push(`noLane: unknown field ${short(k)}`);
    const list = json.noLane.tools ?? [];
    if (!Array.isArray(list)) errors.push("noLane: tools must be a list");
    else for (const t of list) {
      if (!tools.has(t)) errors.push(`noLane: tool ${short(t)} isn't in the catalogue`);
      else noLane.add(t);
    }
  }

  // The lanes.
  const lanes = new Map();
  const jobLane = new Map();
  const used = new Set();
  for (const [id, l] of Object.entries(json.lanes)) {
    const bad = (why) => errors.push(`lane ${short(id)}: ${why}`);
    if (!LANE_ID.test(id)) { bad("the id must be lower-case letters, digits and dashes"); continue; }
    if (!isObj(l)) { bad("not an object"); continue; }
    const before = errors.length;
    for (const k of Object.keys(l)) if (!LANE_KEYS.has(k)) bad(`unknown field ${short(k)}`);
    for (const t of TRAITS) if (typeof l[t] !== "boolean") bad(`${t} must be true or false`);
    if (l.about !== undefined && typeof l.about !== "string") bad("about must be text");
    if (l.wayOutIs !== undefined && typeof l.wayOutIs !== "string") bad("wayOutIs must be text");
    if (!Array.isArray(l.tools)) bad("tools must be a list");
    if (!Array.isArray(l.jobKinds)) bad("jobKinds must be a list");
    if (errors.length > before) continue;
    if (TRAITS.every((t) => l[t] === true)) { bad("holds outside text, private data and a way out at once; a lane may hold at most two"); continue; }

    const laneTools = new Set();
    for (const t of l.tools) {
      if (!tools.has(t)) { bad(`tool ${short(t)} isn't in the catalogue`); continue; }
      if (noLane.has(t)) { bad(`tool ${t} is in noLane`); continue; }
      const missing = [...tools.get(t)].filter((tr) => l[tr] !== true);
      if (missing.length) { bad(`tool ${t} gives ${missing.join(" and ")}, which the lane doesn't declare`); continue; }
      if (laneTools.has(t)) { bad(`tool ${t} is listed twice`); continue; }
      laneTools.add(t);
    }
    const kinds = new Set();
    for (const k of l.jobKinds) {
      if (typeof k !== "string" || !JOB_KIND.test(k)) { bad(`job kind ${short(k)}: bad name`); continue; }
      if (jobLane.has(k)) { bad(`job kind ${k} is already in lane ${jobLane.get(k)}`); continue; }
      jobLane.set(k, id); kinds.add(k);
    }
    for (const t of laneTools) used.add(t);
    lanes.set(id, Object.freeze({
      id, outsideText: l.outsideText, privateData: l.privateData, wayOut: l.wayOut,
      tools: Object.freeze(laneTools), jobKinds: Object.freeze(kinds),
    }));
  }

  for (const t of tools.keys()) if (!used.has(t) && !noLane.has(t)) errors.push(`tool ${t}: in no lane (list it in a lane or in noLane)`);
  if (errors.length) return fail();
  return { registry: Object.freeze({ lanes, tools, noLane, jobLane }), errors };
}

const laneOf = (registry, laneId) => (registry?.lanes instanceof Map && typeof laneId === "string" ? registry.lanes.get(laneId) ?? null : null);

// Which lane a job kind is in, or null for a kind the registry doesn't name.
export function laneForJob(registry, jobKind) {
  if (!(registry?.jobLane instanceof Map) || typeof jobKind !== "string") return null;
  return registry.jobLane.get(jobKind) ?? null;
}

// May a job in this lane call this tool? Unknown lane or tool: no.
export function mayUseTool(registry, laneId, tool) {
  const lane = laneOf(registry, laneId);
  return !!lane && typeof tool === "string" && lane.tools.has(tool);
}

// What a lane holds, or null for an unknown lane.
export function laneHolds(registry, laneId) {
  const lane = laneOf(registry, laneId);
  return lane ? { outsideText: lane.outsideText, privateData: lane.privateData, wayOut: lane.wayOut } : null;
}

// May free text written by a job in lane `from` go into a tool argument of a job in lane `to`?
// No when `from` read outside text and `to` holds private data or a way out: that text goes only to
// Adam's eyes or to an observed file. No when `from` holds private data and `to` doesn't: the text
// would give `to` a trait it doesn't declare (so the orchestrator briefs a build job by a backlog
// task id, not by prose; 14-lanes.md section 4). Unknown lane: no. Everything else between lanes
// travels in the hand-off contract's fixed shape (packages/contracts/lanes), which has no free text.
export function freeTextMayEnter(registry, fromLaneId, toLaneId) {
  const from = laneOf(registry, fromLaneId);
  const to = laneOf(registry, toLaneId);
  if (!from || !to) return false;
  if (from.outsideText && (to.privateData || to.wayOut)) return false;
  if (from.privateData && !to.privateData) return false;
  return true;
}

// A project file marked observed: any path with a folder named "observed" in it, e.g.
// observed/research-2026-12-02.md. It holds free text from a lane that read outside text.
// Only a lane that already counts as having read outside text may read it.
export function isObservedPath(path) {
  if (typeof path !== "string" || path === "" || path.includes("\0")) return false;
  const parts = posix.normalize(path).split("/");
  return parts.slice(0, -1).includes("observed");
}

export function mayReadObserved(registry, laneId) {
  return laneOf(registry, laneId)?.outsideText === true;
}

// The two lane facts a log line or /jorah-today wants, in one place.
export function describeLane(registry, laneId) {
  const lane = laneOf(registry, laneId);
  if (!lane) return null;
  const held = TRAITS.filter((t) => lane[t]);
  return `${lane.id} (holds ${held.length ? held.join(", ") : "none"})`;
}
