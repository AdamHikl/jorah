// ADR 0021 (2026-12-08): a HUD thread agent:main:hud:<uuid> is Adam's own chat, exactly like Main.
// Anchored, lower-case, agent main only, never a child, and off with hudThreads: false.

import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { isHudThreadKey, jobKind, ownMainChat, speaker, typedByOwner } from "../lib/policy.js";
import plugin, { ownChatForText, recentScope } from "../index.js";

const here = dirname(fileURLToPath(import.meta.url));
const MATRIX_FILE = join(here, "..", "..", "..", "config", "permission-matrix.json");
const matrix = JSON.parse(readFileSync(MATRIX_FILE, "utf8"));
const WS = "/home/jorah/workspace";
const SAID = " [src: adam-said · 2026-11-30]";
const UUID = "8f0c6a52-3f7e-4d4b-9d7e-0b1f2a3c4d5e";
const THREAD = `agent:main:hud:${UUID}`;
const settings = { workspace: WS, cleanSessionKeys: ["agent:main:main"] };
const off = { ...settings, hudThreads: false };
const HUD = { channel: "webchat", senderIsOwner: true };

const NOT_THREADS = [
  `agent:main:hud:${UUID.toUpperCase()}`,
  "agent:main:hud:8f0c6a52-3f7e-4d4b-9d7e",
  `agent:main:hud:${UUID}x`,
  `agent:main:hud:${UUID}:extra`,
  `agent:main:hud:${UUID}:subagent:4bdb2c9f`,
  `agent:deep:hud:${UUID}`,
  `agent:main:dashboard:${UUID}`,
  `xagent:main:hud:${UUID}`,
  `agent:main:hud:${UUID}\n`,
  "agent:main:hud:",
];

test("isHudThreadKey: only the anchored lower-case UUID shape", () => {
  assert.equal(isHudThreadKey(THREAD), true);
  for (const k of NOT_THREADS) assert.equal(isHudThreadKey(k), false, k);
  for (const k of [null, undefined, 42, {}]) assert.equal(isHudThreadKey(k), false);
});

test("ownMainChat: Main and threads for agent main; hudThreads false leaves only cleanSessionKeys", () => {
  assert.equal(ownMainChat(settings, "main", "agent:main:main"), true);
  assert.equal(ownMainChat(settings, "main", THREAD), true);
  assert.equal(ownMainChat(settings, undefined, THREAD), true, "no agent id means main, as before");
  assert.equal(ownMainChat(settings, "deep", THREAD), false, "run by another agent");
  for (const k of NOT_THREADS) assert.equal(ownMainChat(settings, "main", k), false, k);
  assert.equal(ownMainChat(off, "main", THREAD), false);
  assert.equal(ownMainChat(off, "main", "agent:main:main"), true);
});

test("typedByOwner: HUD typing in a thread is Adam's, like Main; children and look-alikes are not", () => {
  const run = (sessionKey, extra = {}) => ({ hud: "typed", agentId: "main", sessionKey, ...extra });
  assert.equal(typedByOwner(HUD, run("agent:main:main"), settings), true);
  assert.equal(typedByOwner(HUD, run(THREAD), settings), true);
  assert.equal(typedByOwner(HUD, run(THREAD, { child: true }), settings), false, "a run the guard saw spawned");
  assert.equal(typedByOwner(HUD, run(THREAD, { hud: "drive" }), settings), false);
  assert.equal(typedByOwner(HUD, run(THREAD, { hud: "spoken" }), settings), false);
  assert.equal(typedByOwner({ ...HUD, senderIsOwner: false }, run(THREAD), settings), false);
  assert.equal(typedByOwner(HUD, run(THREAD, { agentId: "deep" }), settings), false);
  for (const k of NOT_THREADS) assert.equal(typedByOwner(HUD, run(k), settings), false, k);
  assert.equal(typedByOwner(HUD, run(THREAD), off), false, "hudThreads: false");
  assert.equal(typedByOwner(HUD, run(THREAD), { ...settings, hudTypingIsAdam: false }), false);
  const s = speaker({ requester: HUD, agentId: "main", sessionKey: THREAD }, settings, { hud: "typed" });
  assert.equal(s.typedByOwner, true);
  assert.equal(s.cleanEligible, true);
});

test("jobKind: a thread is a chat like Main; a thread's child and look-alikes are not", () => {
  const kind = (sessionKey, agentId = "main", run = {}, s = settings) => jobKind({ ctx: { agentId, sessionKey }, run, settings: s, matrix });
  assert.equal(kind("agent:main:main"), "chat");
  assert.equal(kind(THREAD), "chat");
  assert.equal(kind(THREAD, "main", { trigger: "heartbeat" }), "proactive");
  for (const k of NOT_THREADS) assert.equal(kind(k) ?? null, null, k);
  assert.equal(kind(`agent:deep:hud:${UUID}`, "deep"), "deep-consult", "deep stays deep");
  assert.equal(kind(THREAD, "main", {}, off) ?? null, null);
});

test("ownChatForText and recentScope: a thread sees what Main sees", () => {
  assert.equal(ownChatForText(settings, "main", THREAD), true);
  assert.equal(ownChatForText(settings, "main", `agent:main:hud:${UUID}:subagent:x`), false);
  assert.equal(ownChatForText(off, "main", THREAD), false);
  const main = recentScope(settings, { agentId: "main", sessionKey: "agent:main:main" });
  const thread = recentScope(settings, { agentId: "main", sessionKey: THREAD });
  for (const row of [{ file: "MEMORY.md" }, { file: "/home/jorah/rooms/arm/workspace/MEMORY.md" }]) {
    assert.equal(thread(row), main(row), row.file);
  }
  assert.equal(recentScope(settings, { agentId: "main", sessionKey: `agent:main:dashboard:${UUID}` }), false);
  assert.equal(recentScope(off, { agentId: "main", sessionKey: THREAD }), false);
});

// The plugin, with a stand-in API (as in guard.test.js).
function loadPlugin(config = {}) {
  const dir = mkdtempSync(join(tmpdir(), "jorah-guard-threads-"));
  const file = join(dir, "matrix.json");
  writeFileSync(file, JSON.stringify(matrix));
  const hooks = {};
  plugin.register({
    pluginConfig: { stateDir: dir, matrixFile: file, workspace: WS, sitesDir: join(dir, "none"), sitesPrivateFile: join(dir, "none.json"), learningSignalsFile: join(dir, "learning", "signals.jsonl"), learningDir: join(dir, "learning"), ...config },
    logger: { info() {}, warn() {} },
    on: (name, fn) => { (hooks[name] ??= []).push(fn); },
    registerCommand: () => {},
    registerGatewayMethod: () => {},
  });
  const call = (name, ev, ctx) => hooks[name][0](ev, ctx);
  const turn = (prompt, ctx) => { call("before_prompt_build", { prompt, messages: [] }, ctx); return call("before_agent_run", { prompt, senderIsOwner: true }, ctx); };
  const log = () => readFileSync(join(dir, "decisions.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l));
  const signals = () => { try { return readFileSync(join(dir, "learning", "signals.jsonl"), "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)); } catch { return []; } };
  return { call, turn, log, signals };
}

test("plugin: typing in a thread is hud-typed like Main; a dashboard chat and hudThreads false keep cards", () => {
  const note = { toolName: "project_note", params: { project: "garden", note: "watered" } };
  const ask = "Remember: the plant needs water on Fridays";
  const ctx = (sessionKey, runId) => ({ agentId: "main", sessionKey, sessionId: `s-${runId}`, runId, trigger: "user", channel: "webchat", messageProvider: "webchat" });
  const bare = (sessionKey, runId) => ({ agentId: "main", sessionKey, sessionId: `s-${runId}`, runId });

  const p = loadPlugin();
  p.turn(ask, ctx(THREAD, "T1"));
  assert.equal(p.call("before_tool_call", note, bare(THREAD, "T1")), undefined, "a thread is Adam's own chat");
  assert.equal(p.log().at(-1).from, "hud-typed");
  const dash = `agent:main:dashboard:${UUID}`;
  p.turn(ask, ctx(dash, "T2"));
  assert.ok(p.call("before_tool_call", note, bare(dash, "T2")).requireApproval, "an old dashboard chat stays less trusted");
  const childKey = `${THREAD}:subagent:4bdb2c9f`;
  p.turn(ask, ctx(childKey, "T3"));
  assert.ok(p.call("before_tool_call", note, bare(childKey, "T3")).requireApproval, "a thread's child is never typing");

  const q = loadPlugin({ hudThreads: false });
  q.turn(ask, ctx(THREAD, "T4"));
  assert.ok(q.call("before_tool_call", note, bare(THREAD, "T4")).requireApproval, "hudThreads: false");
});

test("plugin: learning doesn't mark a thread sandboxed; a dashboard chat still is", async () => {
  const p = loadPlugin();
  const ctx = (sessionKey, sessionId) => ({ agentId: "main", sessionKey, sessionId, runId: `r-${sessionId}`, trigger: "user", requester: { channel: "telegram", senderId: "owner-id", senderIsOwner: true } });
  await p.call("before_agent_run", { prompt: "no, that's wrong" }, ctx(THREAD, "sess-thread"));
  await p.call("before_agent_run", { prompt: "no, that's wrong" }, ctx(`agent:main:dashboard:${UUID}`, "sess-dash"));
  const taints = (s) => p.signals().filter((r) => r.session === s).flatMap((r) => r.taint ?? []);
  assert.ok(!taints("sess-thread").includes("sandboxed"), "a thread runs unsandboxed (ADR 0021)");
  assert.ok(taints("sess-dash").includes("sandboxed"));

  const q = loadPlugin({ hudThreads: false });
  await q.call("before_agent_run", { prompt: "no, that's wrong" }, ctx(THREAD, "sess-off"));
  assert.ok(q.signals().filter((r) => r.session === "sess-off").flatMap((r) => r.taint ?? []).includes("sandboxed"));
});
