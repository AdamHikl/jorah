// lib/cards.js (partaci postmortem, 2026-12-02): cards that expire unanswered are logged "expired"
// and told to the agent in plain words; an identical call while its card waits, or just after Adam
// approved it, raises no second card.

import { test, mock } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { APPROVED_WINDOW_MS, CARD_TIMEOUT_MS, CardBook, EXPIRED_TEXT, callKey } from "../lib/cards.js";

const here = dirname(fileURLToPath(import.meta.url));
const matrix = JSON.parse(readFileSync(join(here, "..", "..", "..", "config", "permission-matrix.json"), "utf8"));
const ADAM = { agentId: "main", sessionKey: "agent:main:main", requester: { channel: "telegram", senderId: "owner-id", senderIsOwner: true } };
const INSTALL = { id: "go", name: "go", version: "1.23.4" };

test("callKey: same call in any key order is one key; other args, tools or chats differ", () => {
  const a = callKey("s", "toolbox_install", { id: "go", opts: { b: 1, a: " x " } });
  assert.equal(a, callKey("s", "toolbox_install", { opts: { a: "x", b: 1 }, id: "go" }));
  assert.notEqual(a, callKey("s", "toolbox_install", { id: "node", opts: { a: "x", b: 1 } }));
  assert.notEqual(a, callKey("s", "toolbox_remove", { id: "go", opts: { a: "x", b: 1 } }));
  assert.notEqual(a, callKey("t", "toolbox_install", { id: "go", opts: { a: "x", b: 1 } }));
});

test("CardBook: a cancel after most of the wait is an expiry; an early cancel stays cancelled", () => {
  const b = new CardBook();
  b.raise({ cardId: "c1", key: "k1", run: "r1", session: "s", call: "t1", title: "x", now: 0 });
  assert.deepEqual(b.resolve("c1", null, CARD_TIMEOUT_MS), { outcome: "expired", waitedMs: CARD_TIMEOUT_MS });
  b.raise({ cardId: "c2", key: "k2", run: "r1", session: "s", call: "t2", title: "x", now: 0 });
  assert.equal(b.resolve("c2", "cancelled", 10_000).outcome, "cancelled");
  b.raise({ cardId: "c3", key: "k3", run: "r1", session: "s", call: "t3", title: "x", now: 0 });
  assert.equal(b.resolve("c3", "timeout", 1000).outcome, "expired");
  assert.equal(b.resolve("c3", "allow-once").outcome, "approved");
  assert.deepEqual(b.resolve("unknown", "deny"), { outcome: "denied", waitedMs: null });
});

test("CardBook: duplicates while pending and just after approval, same run only", () => {
  const b = new CardBook();
  b.raise({ cardId: "c1", key: "k", run: "r1", session: "s", call: "t1", title: "x", now: 0 });
  assert.equal(b.dupOf("k", "r1", 5000)?.state, "pending");
  assert.equal(b.dupOf("k", "r2", 5000), null, "a new turn is a new ask");
  assert.equal(b.dupOf("k", undefined, 5000), null);
  assert.equal(b.dupOf("other", "r1", 5000), null);
  b.resolve("c1", "allow-once", 10_000);
  assert.equal(b.dupOf("k", "r1", 10_000 + APPROVED_WINDOW_MS - 1)?.state, "approved");
  assert.equal(b.dupOf("k", "r1", 10_000 + APPROVED_WINDOW_MS), null);
  // An approved call that failed may be tried again.
  b.raise({ cardId: "c2", key: "k2", run: "r1", session: "s", call: "t2", title: "x", now: 0 });
  b.resolve("c2", "allow-once", 1000);
  b.failed("t2");
  assert.equal(b.dupOf("k2", "r1", 2000), null);
  // A pending card long past its timeout is forgotten.
  b.raise({ cardId: "c3", key: "k3", run: "r1", session: "s", call: "t3", title: "x", now: 0 });
  assert.equal(b.dupOf("k3", "r1", CARD_TIMEOUT_MS + 61_000), null);
});

test("CardBook: an expiry is told once, by the next retry or the next prompt, in any run", () => {
  const b = new CardBook();
  b.raise({ cardId: "c1", key: "k", run: "r1", session: "s", call: "t1", title: "Install go", now: 0 });
  b.resolve("c1", "cancelled", CARD_TIMEOUT_MS);
  const d = b.dupOf("k", "r2", CARD_TIMEOUT_MS + 1000);
  assert.equal(d?.state, "expired");
  assert.ok(d.reason.startsWith(EXPIRED_TEXT));
  assert.equal(b.dupOf("k", "r2", CARD_TIMEOUT_MS + 2000), null, "the next retry raises a new card");
  assert.deepEqual(b.notices("s", CARD_TIMEOUT_MS + 3000), [], "already told");
  b.raise({ cardId: "c2", key: "k2", run: "r3", session: "s", call: "t2", title: "Install node", now: 0 });
  b.resolve("c2", null, CARD_TIMEOUT_MS);
  assert.deepEqual(b.notices("other", CARD_TIMEOUT_MS), []);
  const n = b.notices("s", CARD_TIMEOUT_MS);
  assert.equal(n.length, 1);
  assert.match(n[0], /"Install node".*expired because nobody answered within 5 minutes/);
  assert.match(n[0], /no approval route/);
  assert.deepEqual(b.notices("s", CARD_TIMEOUT_MS), []);
  // Older than 30 minutes: never told.
  b.raise({ cardId: "c4", key: "k4", run: "r4", session: "s", call: "t4", title: "old", now: 0 });
  b.resolve("c4", null, CARD_TIMEOUT_MS);
  assert.deepEqual(b.notices("s", CARD_TIMEOUT_MS + 30 * 60 * 1000), []);
});

// ---- Through the plugin --------------------------------------------------------------------------

async function harness() {
  const { default: plugin } = await import("../index.js");
  const dir = mkdtempSync(join(tmpdir(), "jorah-guard-cards-"));
  const file = join(dir, "matrix.json");
  writeFileSync(file, JSON.stringify(matrix));
  const hooks = {};
  plugin.register({
    pluginConfig: { stateDir: dir, matrixFile: file, sitesDir: join(dir, "none"), sitesPrivateFile: join(dir, "none.json"), workspace: "/home/jorah/workspace" },
    logger: { info: () => {}, warn: () => {} },
    on: (name, fn) => { hooks[name] = fn; },
    registerCommand: () => {},
  });
  let n = 0;
  const turn = async (prompt) => {
    const ctx = { ...ADAM, runId: `r${++n}`, trigger: "user" };
    await hooks.before_agent_run({ prompt }, ctx);
    return ctx;
  };
  const call = (ctx, toolName, params) => {
    const id = `c${++n}`;
    return hooks.before_tool_call({ toolName, params, toolCallId: id }, { ...ctx, toolCallId: id });
  };
  const log = () => (existsSync(join(dir, "decisions.jsonl")) ? readFileSync(join(dir, "decisions.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l)) : []);
  return { hooks, turn, call, log };
}

test("plugin: the card carries the 5-minute timeout and the expiry text", async () => {
  const h = await harness();
  const ctx = await h.turn("install go from the toolbox");
  const r = await h.call(ctx, "toolbox_install", INSTALL);
  assert.equal(r.requireApproval.timeoutMs, CARD_TIMEOUT_MS);
  assert.equal(r.requireApproval.timeoutReason, EXPIRED_TEXT);
});

test("plugin: a second identical call in the run while the card waits is refused, not a second card", async () => {
  const h = await harness();
  const ctx = await h.turn("install go from the toolbox");
  const r1 = await h.call(ctx, "toolbox_install", INSTALL);
  assert.ok(r1.requireApproval);
  const r2 = await h.call(ctx, "toolbox_install", { version: "1.23.4", name: "go", id: "go" });
  assert.equal(r2?.block, true);
  assert.match(r2.blockReason, /waited for Adam since/);
  assert.match(h.log().at(-1).reason, /duplicate of card/);
  // After Adam approves, a copy in the same run still doesn't run on that yes.
  r1.requireApproval.onResolution("allow-once");
  const r3 = await h.call(ctx, "toolbox_install", INSTALL);
  assert.equal(r3?.block, true);
  assert.match(r3.blockReason, /A card covers one call/);
  // A new turn is a new ask: a new card.
  const ctx2 = await h.turn("install go again please");
  assert.ok((await h.call(ctx2, "toolbox_install", INSTALL)).requireApproval);
});

test("plugin: an unanswered card is logged expired, the retry and the next prompt say so in plain words", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: Date.parse("2026-12-02T10:00:00Z") });
  const h = await harness();
  const ctx = await h.turn("install go from the toolbox");
  const r1 = await h.call(ctx, "toolbox_install", INSTALL);
  t.mock.timers.tick(CARD_TIMEOUT_MS);
  r1.requireApproval.onResolution("cancelled"); // what OpenClaw 2026.11.6 reports for an expiry
  const out = h.log().findLast((l) => l.kind === "outcome");
  assert.equal(out.outcome, "expired");
  assert.equal(out.waitedS, CARD_TIMEOUT_MS / 1000);
  const r2 = await h.call(ctx, "toolbox_install", INSTALL);
  assert.equal(r2?.block, true);
  assert.match(r2.blockReason, /The card expired: nobody answered it within 5 minutes/);
  assert.ok((await h.call(ctx, "toolbox_install", INSTALL)).requireApproval, "the next retry asks again");

  // A second expiry, not retried: the next prompt carries the note once.
  const ctx2 = await h.turn("and node too");
  const r3 = await h.call(ctx2, "toolbox_install", { ...INSTALL, id: "node", name: "node" });
  t.mock.timers.tick(CARD_TIMEOUT_MS);
  r3.requireApproval.onResolution(null);
  const p = h.hooks.before_prompt_build({ prompt: "hi" }, { ...ADAM, runId: "r99" });
  assert.match(p?.prependContext ?? "", /expired because nobody answered within 5 minutes/);
  assert.equal(h.hooks.before_prompt_build({ prompt: "hi" }, { ...ADAM, runId: "r100" }), undefined);
});

test("plugin: a card cancelled early (the run ended) stays cancelled", async () => {
  const h = await harness();
  const ctx = await h.turn("install go from the toolbox");
  const r1 = await h.call(ctx, "toolbox_install", INSTALL);
  r1.requireApproval.onResolution("cancelled");
  assert.equal(h.log().findLast((l) => l.kind === "outcome").outcome, "cancelled");
});
