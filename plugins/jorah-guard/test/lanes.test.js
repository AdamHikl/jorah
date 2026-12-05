// Lanes (docs/plan/13-autonomy.md R5, docs/plan/14-lanes.md): config/lanes.json and lib/lanes.js.
// The registry is refused whole when a lane holds all three of outside text, private data and a
// way out, has an unknown field, or lists a tool whose traits it doesn't declare, and when any tool
// the guard knows is in no lane. Every question about something unknown answers no.

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, existsSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { MATRIX_TOOL_LISTS as SHADOW_TOOL_LISTS } from "../lib/lane-shadow.js";
import {
  TRAITS, parseLanes, laneForJob, mayUseTool, laneHolds, freeTextMayEnter, isObservedPath, mayReadObserved, describeLane,
} from "../lib/lanes.js";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..", "..");
const lanesJson = JSON.parse(readFileSync(join(root, "config", "lanes.json"), "utf8"));
const matrix = JSON.parse(readFileSync(join(root, "config", "permission-matrix.json"), "utf8"));

// The matrix's lists of tool names, and its lists of other things. A new list in the matrix must be
// put in one of the two, so a new kind of tool can't slip past the lanes catalogue unseen.
const MATRIX_TOOL_LISTS = [
  "read", "taintRead", "shapedRead", "viewRead", "search", "url", "fileWrite", "memoryWrite", "skill", "schedule",
  "spawn", "codingJob", "github", "message", "sandboxShell", "acpFollowup", "blocked", "proactiveSend",
  "localWrite", "ownWordsWrite", "confirmAlways", "cronOnly",
];
const MATRIX_OTHER_LISTS = [
  "readActions", "memoryFiles", "rulesFiles", "selfFiles", "redLineFiles", "selfRepos", "siteAllowlist", "urlSources",
  "consultTools", "consultBrowserActions", "urlCredentialParams", "consultAgents", "extensionAgents", "undoable",
];

function knownTools() {
  const out = new Set();
  for (const k of MATRIX_TOOL_LISTS) for (const t of matrix[k] ?? []) out.add(t);
  for (const dir of readdirSync(join(root, "plugins"))) {
    const f = join(root, "plugins", dir, "openclaw.plugin.json");
    if (!existsSync(f)) continue;
    for (const t of JSON.parse(readFileSync(f, "utf8")).contracts?.tools ?? []) out.add(t);
  }
  return [...out];
}

const load = (json = lanesJson, opts = { knownTools: knownTools() }) => parseLanes(json, opts);
const copy = () => structuredClone(lanesJson);

test("every list in the permission matrix is sorted into tools or other", () => {
  const lists = Object.entries(matrix).filter(([, v]) => Array.isArray(v)).map(([k]) => k);
  const unsorted = lists.filter((k) => !MATRIX_TOOL_LISTS.includes(k) && !MATRIX_OTHER_LISTS.includes(k));
  assert.deepEqual(unsorted, [], "a new list in config/permission-matrix.json: add it to MATRIX_TOOL_LISTS or MATRIX_OTHER_LISTS");
});

test("the guard's lane shadow knows the same matrix tool lists as this test", () => {
  assert.deepEqual([...SHADOW_TOOL_LISTS].sort(), [...MATRIX_TOOL_LISTS].sort());
});

test("the guard's copy of the hand-off contract is byte for byte packages/contracts/lanes/handoff.mjs", () => {
  const a = readFileSync(join(root, "packages", "contracts", "lanes", "handoff.mjs"));
  const b = readFileSync(join(root, "plugins", "jorah-guard", "lib", "handoff.js"));
  assert.ok(a.equals(b), "copy packages/contracts/lanes/handoff.mjs to plugins/jorah-guard/lib/handoff.js");
});

test("the checked-in registry loads, with every known tool in a lane or in noLane", () => {
  const { registry, errors } = load();
  assert.deepEqual(errors, []);
  assert.ok(registry);
  assert.deepEqual([...registry.lanes.keys()].sort(), ["build", "orchestrator", "private", "publish", "research"]);
});

test("build lane's way out is the egress proxy, public only (ADR 0018)", () => {
  const w = lanesJson.lanes.build.wayOutIs;
  assert.match(w, /egress proxy/);
  assert.match(w, /no loopback, LAN or tailnet/);
  assert.match(w, /ADR 0018/);
  assert.equal(lanesJson.lanes.build.wayOut, true);
});

test("the five lanes hold what R5 says (private corrected: mail is outside text)", () => {
  const { registry } = load();
  const holds = (id) => TRAITS.filter((t) => laneHolds(registry, id)[t]);
  assert.deepEqual(holds("research"), ["outsideText", "wayOut"]);
  assert.deepEqual(holds("build"), ["outsideText", "wayOut"]);
  assert.deepEqual(holds("private"), ["outsideText", "privateData"]);
  assert.deepEqual(holds("publish"), ["privateData", "wayOut"]);
  assert.deepEqual(holds("orchestrator"), ["privateData"]);
  for (const id of registry.lanes.keys()) assert.ok(holds(id).length <= 2, id);
});

test("a lane holding all three is refused, and the whole registry with it", () => {
  const j = copy();
  j.lanes.research.privateData = true;
  const { registry, errors } = load(j);
  assert.equal(registry, null);
  assert.ok(errors.some((e) => /lane research: holds outside text, private data and a way out/.test(e)), errors.join("\n"));
});

test("a lane listing a tool whose traits it doesn't declare is refused", () => {
  const j = copy();
  j.lanes.orchestrator.tools.push("web_fetch");
  const { registry, errors } = load(j);
  assert.equal(registry, null);
  assert.ok(errors.some((e) => e.includes("lane orchestrator: tool web_fetch gives outsideText and wayOut")), errors.join("\n"));
  const k = copy();
  k.lanes.research.tools.push("mail_read");
  assert.ok(load(k).errors.some((e) => e.includes("lane research: tool mail_read gives privateData")));
  const p = copy();
  p.lanes.private.tools.push("message");
  assert.ok(load(p).errors.some((e) => e.includes("lane private: tool message gives wayOut")));
});

test("unknown fields are refused at every level", () => {
  const top = copy(); top.extra = 1;
  assert.ok(load(top).errors.some((e) => e.includes("unknown field extra")));
  const lane = copy(); lane.lanes.build.network = "open";
  assert.ok(load(lane).errors.some((e) => e.includes("lane build: unknown field network")));
  const nl = copy(); nl.noLane.why = "x";
  assert.ok(load(nl).errors.some((e) => e.includes("noLane: unknown field why")));
  for (const j of [top, lane, nl]) assert.equal(load(j).registry, null);
});

test("traits must be real booleans, and trait names real", () => {
  const j = copy(); j.lanes.publish.outsideText = "no";
  assert.ok(load(j).errors.some((e) => e.includes("lane publish: outsideText must be true or false")));
  const m = copy(); delete m.lanes.publish.wayOut;
  assert.ok(load(m).errors.some((e) => e.includes("lane publish: wayOut must be true or false")));
  const t = copy(); t.tools.read = ["secret"];
  assert.ok(load(t).errors.some((e) => e.startsWith("tool read: traits must be")));
});

test("a tool in no lane is refused, whether it is in the catalogue or only known to the guard", () => {
  const j = copy(); j.tools.new_tool = [];
  assert.ok(load(j).errors.includes("tool new_tool: in no lane (list it in a lane or in noLane)"));
  const { registry, errors } = load(lanesJson, { knownTools: [...knownTools(), "brand_new_tool"] });
  assert.equal(registry, null);
  assert.ok(errors.includes("tool brand_new_tool: the guard knows it but the lanes catalogue doesn't"));
});

test("a lane naming a tool missing from the catalogue, or one in noLane, is refused", () => {
  const j = copy(); j.lanes.build.tools.push("made_up");
  assert.ok(load(j).errors.includes("lane build: tool made_up isn't in the catalogue"));
  const n = copy(); n.lanes.build.tools.push("gateway");
  assert.ok(load(n).errors.includes("lane build: tool gateway is in noLane"));
});

test("a job kind is in exactly one lane", () => {
  const j = copy(); j.lanes.research.jobKinds.push("coding-job");
  const { registry, errors } = load(j);
  assert.equal(registry, null);
  assert.ok(errors.some((e) => e.includes("job kind coding-job is already in lane")), errors.join("\n"));
});

test("garbage input is refused, not thrown", () => {
  for (const bad of [null, undefined, 1, "x", [], {}, { version: 2 }, { version: 1 }, { version: 1, tools: {}, lanes: {} }]) {
    const { registry, errors } = parseLanes(bad);
    assert.equal(registry, null);
    assert.ok(errors.length > 0);
  }
});

test("which lane is this job in", () => {
  const { registry } = load();
  assert.equal(laneForJob(registry, "web-research"), "research");
  assert.equal(laneForJob(registry, "coding-job"), "build");
  assert.equal(laneForJob(registry, "project-coding-run"), "build");
  assert.equal(laneForJob(registry, "site-read"), "private");
  assert.equal(laneForJob(registry, "publish"), "publish");
  assert.equal(laneForJob(registry, "chat"), "orchestrator");
  assert.equal(laneForJob(registry, "room-chat"), "orchestrator");
  for (const k of ["", "unknown", "constructor", "__proto__", null, undefined, 3]) assert.equal(laneForJob(registry, k), null);
  assert.equal(laneForJob(null, "chat"), null);
});

test("may this lane use this tool", () => {
  const { registry } = load();
  assert.equal(mayUseTool(registry, "research", "web_fetch"), true);
  assert.equal(mayUseTool(registry, "research", "github_push_branch"), false);
  assert.equal(mayUseTool(registry, "build", "exec"), true);
  assert.equal(mayUseTool(registry, "build", "message"), false);
  assert.equal(mayUseTool(registry, "publish", "github_push_branch"), true);
  assert.equal(mayUseTool(registry, "publish", "web_fetch"), false);
  assert.equal(mayUseTool(registry, "orchestrator", "coding_job_start"), true);
  assert.equal(mayUseTool(registry, "orchestrator", "web_search"), false);
  assert.equal(mayUseTool(registry, "private", "mail_read"), true);
  assert.equal(mayUseTool(registry, "private", "message"), false);
  for (const lane of registry.lanes.keys()) for (const t of registry.noLane) assert.equal(mayUseTool(registry, lane, t), false);
  assert.equal(mayUseTool(registry, "nope", "read"), false);
  assert.equal(mayUseTool(registry, "research", "nope"), false);
  assert.equal(mayUseTool(null, "research", "read"), false);
  assert.equal(mayUseTool(registry, "__proto__", "read"), false);
});

test("free text from a lane that read outside text never enters a lane with private data or a way out", () => {
  const { registry } = load();
  for (const from of ["research", "build", "private"]) {
    for (const to of registry.lanes.keys()) assert.equal(freeTextMayEnter(registry, from, to), false, `${from} -> ${to}`);
  }
  // Private data doesn't travel as prose into a lane that declares none: the orchestrator briefs a
  // build or research job by a backlog task id in the hand-off, not by free text.
  assert.equal(freeTextMayEnter(registry, "orchestrator", "build"), false);
  assert.equal(freeTextMayEnter(registry, "orchestrator", "research"), false);
  assert.equal(freeTextMayEnter(registry, "publish", "research"), false);
  // Between lanes that read no outside text and both hold private data, words may pass.
  assert.equal(freeTextMayEnter(registry, "orchestrator", "publish"), true);
  assert.equal(freeTextMayEnter(registry, "publish", "orchestrator"), true);
  assert.equal(freeTextMayEnter(registry, "nope", "build"), false);
  assert.equal(freeTextMayEnter(registry, "orchestrator", "nope"), false);
});

test("observed files: marked by a folder named observed, read only by lanes that read outside text", () => {
  for (const p of ["observed/research.md", "notes/observed/2026-12-02.md", "/home/jorah/work/arm/observed/x.md", "./observed/a"]) assert.equal(isObservedPath(p), true, p);
  for (const p of ["observed", "observed.md", "notes/observed-not.md", "README.md", "", null, 3, "a/observed\0/b", "observed/../secret.md"]) {
    assert.equal(isObservedPath(p), false, String(p));
  }
  const { registry } = load();
  assert.equal(mayReadObserved(registry, "research"), true);
  assert.equal(mayReadObserved(registry, "build"), true);
  assert.equal(mayReadObserved(registry, "orchestrator"), false);
  assert.equal(mayReadObserved(registry, "publish"), false);
  assert.equal(mayReadObserved(registry, "nope"), false);
});

test("director tools (contract 3): apply and music in orchestrator and private; review, which reads outside text, only in private", () => {
  const { registry, errors } = load();
  assert.deepEqual(errors, []);
  for (const tool of ["video_apply", "video_music"]) {
    assert.equal(mayUseTool(registry, "orchestrator", tool), true, tool);
    assert.equal(mayUseTool(registry, "private", tool), true, tool);
    assert.equal(mayUseTool(registry, "publish", tool), false, tool);
  }
  assert.equal(mayUseTool(registry, "private", "video_review"), true);
  for (const lane of ["orchestrator", "publish", "research", "build"]) assert.equal(mayUseTool(registry, lane, "video_review"), false, lane);
  assert.equal(mayReadObserved(registry, "private"), true);
  const j = copy(); j.lanes.orchestrator.tools.push("video_review");
  assert.ok(load(j).errors.some((e) => e.includes("lane orchestrator: tool video_review gives outsideText")), "video_review in the orchestrator lane is refused");
});

test("describeLane names what a lane holds", () => {
  const { registry } = load();
  assert.equal(describeLane(registry, "publish"), "publish (holds privateData, wayOut)");
  assert.equal(describeLane(registry, "nope"), null);
});

test("the loaded registry can't be changed afterwards", () => {
  const { registry } = load();
  assert.throws(() => { registry.lanes.get("research").outsideText = false; });
  assert.ok(Object.isFrozen(registry));
});
