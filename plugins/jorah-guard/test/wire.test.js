// WS5 wiring (docs/plan/13-autonomy.md section 10.3): the signed owner line (R1) and lanes (R5),
// both through the plugin, both off by default and shadow when on.

import { test } from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync, sign } from "node:crypto";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { ownerLinePayload, textDigest } from "../lib/owner.js";
import { BOOK_MAX, BOOK_TTL_MS, OwnerBook, ownerLine, ownerSettings } from "../lib/owner-book.js";
import { MATRIX_TOOL_LISTS, laneLines, loadLanes } from "../lib/lane-shadow.js";
import { jobKind } from "../lib/policy.js";
import { loadMatrix } from "../index.js";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..", "..");
const matrixFile = join(root, "config", "permission-matrix.json");
const lanesFile = join(root, "config", "lanes.json");
const TELEGRAM = { agentId: "main", sessionKey: "agent:main:main", requester: { channel: "telegram", senderId: "owner-id", senderIsOwner: true } };
const HUD = { agentId: "main", sessionKey: "agent:main:main", sessionId: "h1", requester: { channel: "webchat", senderIsOwner: true } };
const CTX = "Conversation info (untrusted metadata) ⟦openclaw:ctx⟧\n```json\n{\"pad\":1}\n```\n\n";

function keys() {
  const { publicKey, privateKey } = generateKeyPairSync("ed25519");
  return { privateKey, publicB64: Buffer.from(publicKey.export({ format: "jwk" }).x, "base64url").toString("base64url") };
}
function entry(privateKey, { text, id, counter, time = Date.now() - 1_000 }) {
  const digest = textDigest(text);
  const signature = sign(null, Buffer.from(ownerLinePayload({ id, counter, time, digest }), "utf8"), privateKey).toString("base64url");
  return { v: 1, id, counter, time, digest, signature };
}

async function plugin(extra = {}) {
  const { default: p } = await import("../index.js");
  const dir = mkdtempSync(join(tmpdir(), "jorah-guard-wire-"));
  const hooks = {};
  const commands = {};
  const methods = {};
  const warns = [];
  p.register({
    pluginConfig: { stateDir: dir, matrixFile, sitesDir: join(dir, "none"), sitesPrivateFile: join(dir, "none.json"), workspace: join(dir, "ws"), projectsFile: join(dir, "projects.json"), ...extra },
    logger: { info: () => {}, warn: (m) => warns.push(m) },
    on: (name, fn) => { hooks[name] = fn; },
    registerCommand: (def) => { commands[def.name] = def; },
    registerTool: () => {},
    registerGatewayMethod: (name, fn, opts) => { methods[name] = { fn, opts }; },
    runtime: { llm: { complete: async () => ({ text: "{}", stopReason: "stop", model: "test-model" }) } },
  });
  const rows = () => readFileSync(join(dir, "decisions.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l));
  const turn = async (prompt, ctx) => {
    await hooks.before_prompt_build({ prompt, messages: [] }, ctx);
    return hooks.before_agent_run({ prompt }, ctx);
  };
  const today = async () => (await commands["jorah-today"].handler({ senderIsOwner: true })).text;
  return { dir, hooks, commands, methods, warns, rows, turn, today };
}

// A project record: free in Adam's own typed chat, a card otherwise (guard.test.js, ADR 0011).
const MEMORY = { toolName: "project_note", params: { project: "garden", note: "watered" } };

// ---- R1: the signed owner line ----------------------------------------------------------------

test("owner line: with no key nothing is registered, nothing logged and /jorah-today reads as before", async () => {
  const g = await plugin();
  assert.deepEqual(Object.keys(g.methods), []);
  const ctx = { ...HUD, runId: "run-nokey" };
  await g.turn("Remember: the plant needs water on Fridays", ctx);
  await g.hooks.before_tool_call(MEMORY, { ...ctx, toolCallId: "c1" });
  assert.equal(g.rows().some((r) => r.kind === "owner"), false);
  assert.doesNotMatch(await g.today(), /Signed owner line/);
  assert.deepEqual(ownerSettings({}), { on: false, keyRefused: false, key: null, mode: "shadow" });
});

test("owner line: a key that doesn't parse leaves it off and says so", async () => {
  const g = await plugin({ ownerLineKey: "not-a-key" });
  assert.deepEqual(Object.keys(g.methods), []);
  assert.ok(g.warns.some((w) => /ownerLineKey doesn't parse/.test(w)));
  const ctx = { ...HUD, runId: "run-badkey" };
  await g.turn("hi", ctx);
  await g.hooks.before_tool_call(MEMORY, { ...ctx, toolCallId: "k1" });
  assert.equal(g.rows().some((r) => r.kind === "owner"), false);
  assert.match(await g.today(), /the key in ownerLineKey doesn't parse, so it is off/);
});

test("owner line in shadow: verified, replayed and unsigned lines are logged by reason; ADR 0011 still decides; nothing secret logged", async () => {
  const k = keys();
  const g = await plugin({ ownerLineKey: k.publicB64 });
  const m = g.methods["jorah-guard.owner.line"];
  assert.equal(m?.opts?.scope, "operator.write");

  // A verified line.
  const text = "Remember: the plant needs water on Fridays";
  const e1 = entry(k.privateKey, { text, id: "run-1", counter: 5 });
  let answer;
  m.fn({ params: e1, respond: (ok, payload, error) => { answer = { ok, payload, error }; } });
  assert.deepEqual(answer, { ok: true, payload: { ok: true }, error: undefined });
  // First entry wins: a second one for the same id is refused, never stored over the first.
  m.fn({ params: entry(k.privateKey, { text: "something else", id: "run-1", counter: 6 }), respond: (ok, payload, error) => { answer = { ok, error }; } });
  assert.equal(answer.ok, false);
  assert.match(answer.error.message, /already has an entry/);
  // Bad params are refused (plain return when there is no respond).
  assert.equal(m.fn({ v: 2 }).ok, false);

  const c1 = { ...HUD, runId: "run-1" };
  await g.turn(text, c1);
  assert.equal(await g.hooks.before_tool_call(MEMORY, { ...c1, toolCallId: "c1" }), undefined, "ADR 0011: typed in the HUD, no card");
  const counter = JSON.parse(readFileSync(join(g.dir, "taint.json"), "utf8")).owner;
  assert.deepEqual(counter, { counter: 5 });

  // A replay of counter 5 under a new run id fails, and in shadow the card decision is unchanged.
  m.fn({ params: entry(k.privateKey, { text, id: "run-2", counter: 5 }) });
  const c2 = { ...HUD, runId: "run-2" };
  await g.turn(text, c2);
  assert.equal(await g.hooks.before_tool_call(MEMORY, { ...c2, toolCallId: "c2" }), undefined, "shadow: ADR 0011 still decides");

  // No entry at all.
  const c3 = { ...HUD, runId: "run-3" };
  await g.turn(text, c3);

  // The line as sent carries OpenClaw's context block: "edited", then one retry with the typed text.
  m.fn({ params: entry(k.privateKey, { text, id: "run-4", counter: 9 }) });
  const c4 = { ...HUD, runId: "run-4" };
  await g.turn(CTX + text, c4);

  // Telegram runs are not checked.
  await g.turn(text, { ...TELEGRAM, runId: "run-tg" });

  const owners = g.rows().filter((r) => r.kind === "owner");
  assert.deepEqual(owners.map((r) => [r.reason, r.mode, r.hud, r.retried ?? false]), [
    ["ok", "shadow", "typed", false],
    ["replayed", "shadow", "typed", false],
    ["no-signature", "shadow", "typed", false],
    ["ok", "shadow", "typed", true],
  ]);
  assert.deepEqual(JSON.parse(readFileSync(join(g.dir, "taint.json"), "utf8")).owner, { counter: 9 });
  const log = readFileSync(join(g.dir, "decisions.jsonl"), "utf8");
  for (const secret of [e1.signature, k.publicB64, e1.digest]) assert.equal(log.includes(secret), false, "never the signature, key or digest");
  assert.match(await g.today(), /Signed owner line \(shadow\): 2 of 4 HUD lines verified \(ok 2, replayed 1, no-signature 1\); ADR 0011 still decided\./);
});

test("owner line in enforce: a typed HUD line that fails keeps every card; a verified one doesn't", async () => {
  const k = keys();
  const g = await plugin({ ownerLineKey: k.publicB64, ownerLineMode: "enforce" });
  const m = g.methods["jorah-guard.owner.line"];
  const text = "Remember: the plant needs water on Fridays";
  const bad = { ...HUD, runId: "run-e1" };
  await g.turn(text, bad);
  assert.ok((await g.hooks.before_tool_call(MEMORY, { ...bad, toolCallId: "e1" }))?.requireApproval, "unsigned: a card");
  m.fn({ params: entry(k.privateKey, { text, id: "run-e2", counter: 1 }) });
  const good = { ...HUD, runId: "run-e2" };
  await g.turn(text, good);
  assert.equal(await g.hooks.before_tool_call(MEMORY, { ...good, toolCallId: "e2" }), undefined);
  assert.match(await g.today(), /Signed owner line \(enforce\): 1 of 2 HUD lines verified .*lines that failed counted as outside text/);
});

test("owner book: bounded, about two minutes, each entry taken once", () => {
  const k = keys();
  const b = new OwnerBook({ max: 3, ttlMs: 1_000 });
  for (let i = 0; i < 5; i++) assert.deepEqual(b.add(entry(k.privateKey, { text: "x", id: `id-${i}`, counter: i }), 0), { ok: true });
  assert.equal(b.map.size, 3);
  assert.equal(b.take("id-0", 0), null, "the oldest went first");
  assert.equal(b.take("id-4", 0).counter, 4);
  assert.equal(b.take("id-4", 0), null, "taken once");
  assert.equal(b.take("id-3", 2_000), null, "expired");
  assert.ok(BOOK_MAX >= 200 && BOOK_MAX <= 500 && BOOK_TTL_MS === 120_000);
  assert.deepEqual(ownerLine([], { on: false }), []);
});

// ---- R5: lanes in shadow -----------------------------------------------------------------------

test("lanes: unset means no rows and no /jorah-today line", async () => {
  const g = await plugin();
  const ctx = { ...TELEGRAM, runId: "l0", trigger: "user" };
  await g.turn("look this up", ctx);
  await g.hooks.before_tool_call({ toolName: "web_fetch", params: { url: "https://example.com/" } }, { ...ctx, toolCallId: "x" });
  let rows = [];
  try { rows = g.rows(); } catch { /* no log yet */ }
  assert.equal(rows.some((r) => r.kind === "lane"), false);
  assert.doesNotMatch(await g.today(), /Lanes/);
});

test("lanes in shadow: what the lane rule would refuse is logged and counted, the verdict is unchanged", async () => {
  const off = await plugin();
  const g = await plugin({ lanesFile });
  const ctx = { ...TELEGRAM, runId: "l1", trigger: "user" };
  await off.turn("look up the arm tests", ctx);
  await g.turn("look up the arm tests", ctx);
  const calls = [
    { toolName: "web_fetch", params: { url: "https://example.com/" } }, // orchestrator may not fetch
    { toolName: "sessions_spawn", params: { runtime: "acp", task: "fix the arm tests" } }, // a free-text brief to build
    { toolName: "read", params: { path: "projects/arm/observed/page.md" } }, // an observed file
    { toolName: "read", params: { path: "projects/arm/notes.md" } }, // fine
  ];
  for (const [i, call] of calls.entries()) {
    const c = { ...ctx, toolCallId: `t${i}` };
    const verdict = (r) => (r?.block ? "block" : r?.requireApproval ? "confirm" : "allow");
    assert.equal(verdict(await g.hooks.before_tool_call(call, c)), verdict(await off.hooks.before_tool_call(call, c)), `same verdict for ${call.toolName}`);
  }
  await g.hooks.after_tool_call({ toolName: "coding_job_status", params: {}, result: { details: { status: "done" } } }, { ...ctx, toolCallId: "t9" });
  const lanes = g.rows().filter((r) => r.kind === "lane");
  assert.deepEqual(lanes.map((r) => r.would), [["tool"], ["brief"], ["observed"], ["handoff"]]);
  assert.ok(lanes.every((r) => r.verdict === "lane"));
  assert.ok(lanes.slice(0, 3).every((r) => typeof r.lane === "string" && typeof r.job === "string"), "a before-call row names the lane and job");
  assert.match(await g.today(), /Lanes \(shadow\): 4 calls the lane rule would have refused \(.*tool 1.*\); nothing was blocked\./);
});

test("lanes: a refused file warns once, logs no rows and /jorah-today says every lane is unknown", async () => {
  const dir = mkdtempSync(join(tmpdir(), "jorah-lanes-bad-"));
  const bad = join(dir, "lanes.json");
  writeFileSync(bad, "{ not json");
  const g = await plugin({ lanesFile: bad });
  assert.ok(g.warns.some((w) => /lanes/i.test(w)));
  const ctx = { ...TELEGRAM, runId: "l2", trigger: "user" };
  await g.turn("hi", ctx);
  await g.hooks.before_tool_call({ toolName: "web_fetch", params: { url: "https://example.com/" } }, { ...ctx, toolCallId: "b1" });
  assert.equal(g.rows().some((r) => r.kind === "lane"), false);
  assert.match(await g.today(), /the lanes file was refused, so every lane is unknown/);
  assert.deepEqual(laneLines([], { state: "off" }), []);
});

test("lanes: the repo's lanes file loads against the real matrix, and job kinds map as 14-lanes.md says", () => {
  const matrix = loadMatrix(matrixFile);
  assert.equal(loadLanes(lanesFile, matrix).state, "on");
  assert.ok(MATRIX_TOOL_LISTS.length > 10);
  const settings = { cleanSessionKeys: ["agent:main:main"] };
  const kind = (ctx, run = {}) => jobKind({ ctx, run, settings, matrix });
  assert.equal(kind({ agentId: "main", sessionKey: "agent:main:main" }), "chat");
  assert.equal(kind({ agentId: "main", sessionKey: "agent:main:main" }, { trigger: "heartbeat" }), "proactive");
  assert.equal(kind({ agentId: "main", sessionKey: "agent:main:acp:abc" }), "coding-job");
  assert.equal(kind({ agentId: "deep", sessionKey: "agent:deep:x" }), "deep-consult");
  assert.equal(kind({ agentId: "background", sessionKey: "agent:background:x" }), "background-shell");
  assert.equal(kind({ agentId: "reader-site", sessionKey: "agent:reader-site:x" }), "site-read");
  assert.equal(kind({ agentId: "stranger", sessionKey: "agent:stranger:x" }) ?? null, null);
});
