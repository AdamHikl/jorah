// lib/signals.js and its hooks (docs/plan/15-self-learning.md L1, contract docs/contracts/jorah-learning-v1.md §1):
// what happened is written, never what was said.

import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, existsSync, statSync, mkdirSync, chmodSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import {
  LEARN_ID, SignalLog, classifyAdamText, hamming, hasLearnedLine, learnModeText, learnedText, latestDigest,
  latestMetrics, signalRow, signalsFile, simhash,
} from "../lib/signals.js";
import { CardBook } from "../lib/cards.js";

const here = dirname(fileURLToPath(import.meta.url));
const matrix = JSON.parse(readFileSync(join(here, "..", "..", "..", "config", "permission-matrix.json"), "utf8"));
const NOW = new Date("2026-12-05T10:00:00.123Z");
const tmp = (p) => mkdtempSync(join(tmpdir(), `jorah-signals-${p}-`));
const rows = (file) => (existsSync(file) ? readFileSync(file, "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)) : []);

// ---- Rows -----------------------------------------------------------------------------------------

test("signalRow: every contract field, enums checked, no extra fields", () => {
  const r = signalRow({ kind: "correction", source: "adam-typed", agent: "main", session: "s-1", turn: "run-1", skill: "tea", simhash: "0123456789abcdef", taint: ["spoken", "cron", "spoken"], text: "secret words", note: "x" }, NOW);
  assert.deepEqual(Object.keys(r).sort(), ["agent", "card_class", "kind", "outcome", "ref", "session", "session_id", "session_key", "simhash", "skill", "source", "taint", "ts", "turn", "v"].sort());
  assert.equal(r.v, 1);
  assert.equal(r.ts, "2026-12-05T10:00:00Z");
  assert.deepEqual(r.taint, ["spoken", "cron"], "deduped, in the contract's order");
  assert.equal(signalRow({ kind: "nope", source: "guard" }), null);
  assert.equal(signalRow({ kind: "undo", source: "someone" }), null);
  assert.equal(signalRow({ kind: "card", source: "guard" }), null, "a card needs its outcome");
  assert.equal(signalRow({ kind: "card", source: "guard", outcome: "cancelled" }), null);
  assert.equal(signalRow({ kind: "unlearn_request", source: "adam-typed", ref: "drop table" }), null);
  assert.equal(signalRow({ kind: "unlearn_request", source: "adam-typed", ref: "L-0012" }).ref, "L-0012");
  assert.equal(signalRow({ kind: "correction", source: "adam-typed", simhash: "not hex" }).simhash, null);
  assert.equal(signalRow({ kind: "tool_error", source: "tool", ref: "web fetch: boom happened" }).ref, null, "a ref is a name, never a message");
});

test("signalRow: session_key (amendments 2026-12-05) is an id or null", () => {
  const r = signalRow({ kind: "correction", source: "adam-typed", session: "sess-1", session_key: "agent:main:main" }, NOW);
  assert.equal(r.session, "sess-1");
  assert.equal(r.session_key, "agent:main:main");
  assert.equal(signalRow({ kind: "correction", source: "adam-typed", session_key: "has spaces in it" }, NOW).session_key, null);
  assert.equal(signalRow({ kind: "correction", source: "adam-typed" }, NOW).session_key, null);
});

test("signalRow: session_id (amendments 2026-12-05) is an id or null, never guessed", () => {
  assert.equal(signalRow({ kind: "correction", source: "adam-typed", session: "sess-1", session_id: "sess-1" }, NOW).session_id, "sess-1");
  assert.equal(signalRow({ kind: "correction", source: "adam-typed", session: "sess-1" }, NOW).session_id, null, "not copied from session");
  assert.equal(signalRow({ kind: "correction", source: "adam-typed", session_id: "has spaces" }, NOW).session_id, null);
});

test("plugin: session_id only when the guard saw the sessionId; a key-only session gets null", async () => {
  const h = await harness();
  await h.turn("no, that's wrong");
  const { sessionId: _drop, ...noId } = ADAM;
  await h.turn("no, that's wrong", { ...noId, sessionKey: "agent:main:other" });
  const all = h.signals();
  const withId = all.filter((r) => r.session_key === "agent:main:main");
  assert.ok(withId.length > 0);
  for (const r of withId) assert.equal(r.session_id, "sess-adam", r.kind);
  const keyOnly = all.filter((r) => r.session_key === "agent:main:other");
  assert.ok(keyOnly.length > 0);
  for (const r of keyOnly) {
    assert.equal(r.session, "agent:main:other", "session falls back to the key");
    assert.equal(r.session_id, null, r.kind);
  }
});

test("signalRow: a turn row is Adam's only, with no text, hash, skill or ref", () => {
  const r = signalRow({ kind: "turn", source: "adam-spoken", agent: "main", session: "s", session_key: "agent:main:main", turn: "r1", simhash: "0123456789abcdef", skill: "tea", ref: "x", text: "words" }, NOW);
  assert.equal(r.kind, "turn");
  assert.equal(r.source, "adam-spoken");
  assert.equal(r.simhash, null);
  assert.equal(r.skill, null);
  assert.equal(r.ref, null);
  assert.ok(!JSON.stringify(r).includes("words"));
  for (const source of ["guard", "tool", "deterministic"]) assert.equal(signalRow({ kind: "turn", source }, NOW), null, source);
});

test("LEARN_ID: lesson and applied-change ids only", () => {
  for (const ok of ["L-0012", "A-0031", "L-12345678"]) assert.ok(LEARN_ID.test(ok), ok);
  for (const bad of ["L-12", "B-0012", "L-0012 x", "../L-0012", ""]) assert.ok(!LEARN_ID.test(bad), bad);
});

// ---- The file -------------------------------------------------------------------------------------

test("SignalLog: file 600 and folder 700, appended, path from config", () => {
  const dir = join(tmp("modes"), "learning");
  const file = signalsFile({ learningDir: dir });
  assert.equal(file, join(dir, "signals.jsonl"));
  assert.equal(signalsFile({ learningSignalsFile: "/x/y.jsonl" }), "/x/y.jsonl");
  const log = new SignalLog({ file, now: () => NOW });
  assert.equal(log.write({ kind: "undo", source: "adam-typed" }), true);
  assert.equal(log.write({ kind: "forget", source: "adam-typed" }), true);
  assert.equal(statSync(dir).mode & 0o777, 0o700);
  assert.equal(statSync(file).mode & 0o777, 0o600);
  assert.deepEqual(rows(file).map((r) => r.kind), ["undo", "forget"]);
  assert.equal(log.written, 2);
});

test("SignalLog: a bad row is refused and a write failure is swallowed and counted", () => {
  const dir = tmp("fail");
  const log = new SignalLog({ file: join(dir, "signals.jsonl") });
  assert.equal(log.write({ kind: "bogus", source: "guard" }), false);
  assert.equal(log.refused, 1);
  const ro = join(dir, "ro");
  mkdirSync(ro, { mode: 0o500 });
  const bad = new SignalLog({ file: join(ro, "sub", "signals.jsonl") });
  assert.doesNotThrow(() => bad.write({ kind: "undo", source: "adam-typed" }));
  assert.equal(bad.failed, 1);
  chmodSync(ro, 0o700);
});

test("SignalLog: 1,000 writes stay fast", () => {
  const log = new SignalLog({ file: join(tmp("fast"), "signals.jsonl") });
  const t0 = performance.now();
  for (let i = 0; i < 1000; i++) log.write({ kind: "tool_error", source: "tool", ref: "web_fetch" });
  assert.ok(performance.now() - t0 < 2000, "under 2 ms a write");
});

// ---- Text -----------------------------------------------------------------------------------------

test("classifyAdamText: corrections, undo and forget in English and Slovak; ordinary lines are not", () => {
  const cases = {
    "undo that": "undo", "revert the last change": "undo", "vráť to späť": "undo", "zruš to": "undo",
    "forget what I said about tea": "forget", "zabudni na to": "forget",
    "no, I meant the other file": "correction", "that's wrong, use the 4K export": "correction",
    "nie, myslel som ten druhý súbor": "correction", "to je zle, použi iný": "correction",
    "I told you to use HLG": "correction", "uz som ti hovoril, ze nie": "correction",
    "what's the weather": null, "no problem, thanks": null, "nie je problém": null, "make a video please": null, "": null,
  };
  for (const [text, want] of Object.entries(cases)) assert.equal(classifyAdamText(text), want, text);
});

test("simhash: near repeats are close, different requests are far, empty is null", () => {
  const a = simhash("No, upload the video in 4K HDR");
  const b = simhash("no upload the videos in 4k hdr!");
  const c = simhash("Book a table for two tomorrow evening");
  assert.match(a, /^[0-9a-f]{16}$/);
  assert.ok(hamming(a, b) <= 3, `repeat distance ${hamming(a, b)}`);
  assert.ok(hamming(a, c) > 3, `different distance ${hamming(a, c)}`);
  assert.ok(hamming(simhash("nie, nahraj to v 4K"), simhash("Nie, nahraj to v 4K")) <= 3);
  assert.equal(simhash("the a of"), null);
  assert.equal(hamming("zz", a), null);
});

test("hasLearnedLine: only Jorah's line at the start of a line", () => {
  assert.ok(hasLearnedLine("Done.\n💾 Learned: created tea (how Adam likes it)"));
  assert.ok(!hasLearnedLine("he said 💾 Learned: x mid-line"));
  assert.ok(!hasLearnedLine(null));
});

// ---- Cards ----------------------------------------------------------------------------------------

test("CardBook: approved, denied, expired and undone are told once with the class; cancelled is not", () => {
  const told = [];
  const b = new CardBook({ onOutcome: (o) => told.push(o) });
  const raise = (id) => b.raise({ cardId: id, key: id, run: "r", session: "s", call: id, title: "x", now: 0, cls: "install", agent: "main" });
  raise("c1"); b.resolve("c1", "allow-once", 1000); b.resolve("c1", "allow-once", 1001);
  raise("c2"); b.resolve("c2", "deny", 1000);
  raise("c3"); b.resolve("c3", "timeout", 1000);
  raise("c4"); b.resolve("c4", "cancelled", 1000);
  b.undone("c1"); b.undone("c2");
  assert.deepEqual(told.map((o) => [o.cardId, o.outcome, o.cls]), [["c1", "approved", "install"], ["c2", "denied", "install"], ["c3", "expired", "install"], ["c1", "undone", "install"]]);
  const loud = new CardBook({ onOutcome: () => { throw new Error("disk full"); } });
  loud.raise({ cardId: "x", key: "x", run: "r", session: "s", call: "x", title: "x", now: 0 });
  assert.doesNotThrow(() => loud.resolve("x", "deny", 1));
});

// ---- Through the plugin ---------------------------------------------------------------------------

const ADAM = { agentId: "main", sessionKey: "agent:main:main", sessionId: "sess-adam", requester: { channel: "telegram", senderId: "owner-id", senderIsOwner: true } };
const SECRET = "Kvetinka-Zelena-77 my private sentence about Marta";

async function harness(extra = {}) {
  const { default: plugin } = await import("../index.js");
  const dir = tmp("plugin");
  const file = join(dir, "matrix.json");
  writeFileSync(file, JSON.stringify(matrix));
  const signalsAt = join(dir, "learning", "signals.jsonl");
  const hooks = {};
  const cmds = {};
  plugin.register({
    pluginConfig: { stateDir: dir, matrixFile: file, sitesDir: join(dir, "none"), sitesPrivateFile: join(dir, "none.json"), workspace: "/home/jorah/workspace", learningSignalsFile: signalsAt, learningDir: join(dir, "learning"), learningMetricsFile: join(dir, "lab", "metrics.jsonl"), learningConfigFile: join(dir, "learning.json"), ...extra },
    logger: { info: () => {}, warn: () => {} },
    on: (name, fn) => { hooks[name] = fn; },
    registerCommand: (c) => { cmds[c.name] = c; },
  });
  let n = 0;
  const turn = async (prompt, base = ADAM) => {
    const ctx = { ...base, runId: `r${++n}-${Math.random().toString(36).slice(2, 8)}`, trigger: base.trigger ?? "user" };
    await hooks.before_agent_run({ prompt }, ctx);
    return ctx;
  };
  const call = (ctx, toolName, params) => {
    const id = `c${++n}`;
    return Promise.resolve(hooks.before_tool_call({ toolName, params, toolCallId: id }, { ...ctx, toolCallId: id })).then((r) => ({ r, id }));
  };
  const after = (ctx, toolName, params, id, error) => hooks.after_tool_call({ toolName, params, toolCallId: id, error, result: error ? undefined : { ok: true } }, { ...ctx, toolCallId: id });
  return { dir, hooks, cmds, turn, call, after, signals: () => rows(signalsAt), signalsAt };
}

test("plugin: Adam's correction, undo and forget become signals with a hash, never the words", async () => {
  const h = await harness();
  await h.turn(`no, that's wrong: ${SECRET}`);
  await h.turn("undo that");
  await h.turn("zabudni na to");
  await h.turn(`what time is it ${SECRET}`);
  const s = h.signals().filter((r) => r.kind !== "session_taint" && r.kind !== "turn");
  assert.deepEqual(s.map((r) => [r.kind, r.source]), [["correction", "adam-typed"], ["undo", "adam-typed"], ["forget", "adam-typed"]]);
  assert.match(s[0].simhash, /^[0-9a-f]{16}$/);
  assert.equal(s[0].session, "sess-adam");
  assert.equal(s[0].agent, "main");
  assert.ok(!readFileSync(h.signalsAt, "utf8").includes("Kvetinka"));
});

test("plugin: every row carries the session key; one turn row per Adam turn to main, none for others", async () => {
  const h = await harness();
  const ctx = await h.turn(`no, that's wrong: ${SECRET}`);
  await h.hooks.before_agent_run({ prompt: "again" }, ctx); // the same run twice: one turn row
  await h.turn("what time is it");
  await h.turn("hello", { agentId: "main", sessionKey: "agent:main:telegram:dm:999", requester: { channel: "telegram", senderId: "stranger", senderIsOwner: false } });
  await h.turn("hello", { agentId: "deep", sessionKey: "agent:deep:main", requester: { channel: "telegram", senderId: "owner-id", senderIsOwner: true } });
  const all = h.signals();
  const turns = all.filter((r) => r.kind === "turn");
  assert.equal(turns.length, 2);
  for (const t of turns) {
    assert.equal(t.source, "adam-typed");
    assert.equal(t.agent, "main");
    assert.equal(t.session, "sess-adam");
    assert.equal(t.session_key, "agent:main:main");
    assert.equal(t.simhash, null);
  }
  assert.equal(all.find((r) => r.kind === "correction").session_key, "agent:main:main");
  for (const r of all) assert.ok(typeof r.session_key === "string" && r.session_key.startsWith("agent:"), r.kind);
  assert.ok(!readFileSync(h.signalsAt, "utf8").includes("Kvetinka"));
});

test("plugin: someone else's line is never Adam's correction", async () => {
  const h = await harness();
  await h.turn("no, that's wrong, delete it", { agentId: "main", sessionKey: "agent:main:telegram:dm:999", requester: { channel: "telegram", senderId: "stranger", senderIsOwner: false } });
  assert.deepEqual(h.signals().filter((r) => r.kind === "correction"), []);
});

test("plugin: a skill change after Adam's turn is a correction once and a learned signal; failed tools are tool_error", async () => {
  const h = await harness();
  const ctx = await h.turn(`remember how I like my tea: ${SECRET}`);
  const params = { action: "create", name: "tea", content: SECRET };
  const { r, id } = await h.call(ctx, "skill_workshop", params);
  assert.notEqual(r?.block, true, "the guard still decides the call as before");
  await h.after(ctx, "skill_workshop", params, id);
  const second = await h.call(ctx, "skill_workshop", { ...params, action: "update" });
  await h.after(ctx, "skill_workshop", { ...params, action: "update" }, second.id);
  const view = await h.call(ctx, "skill_workshop", { action: "view", name: "tea" });
  await h.after(ctx, "skill_workshop", { action: "view", name: "tea" }, view.id);
  const fail = await h.call(ctx, "web_search", { query: SECRET });
  await h.after(ctx, "web_search", { query: SECRET }, fail.id, `boom ${SECRET}`);
  const s = h.signals().filter((x) => x.kind !== "session_taint" && x.kind !== "turn");
  assert.deepEqual(s.map((x) => [x.kind, x.source, x.skill, x.ref]), [
    ["correction", "adam-typed", "tea", null],
    ["learned", "tool", "tea", null],
    ["learned", "tool", "tea", null],
    ["tool_error", "tool", null, "web_search"],
  ]);
  // Jorah's "💾 Learned:" line right after is the same learning, not a second one.
  await h.hooks.message_sending({ content: `Done.\n💾 Learned: created tea (${SECRET})` }, ctx);
  assert.equal(h.signals().filter((x) => x.kind === "learned").length, 2);
  // A line with no skill change seen is still logged, by the guard.
  await h.hooks.message_sending({ content: "💾 Learned: updated coffee (x)" }, { ...ADAM, sessionKey: "agent:main:other" });
  assert.equal(h.signals().filter((x) => x.kind === "learned" && x.source === "guard").length, 1);
  assert.ok(!readFileSync(h.signalsAt, "utf8").includes("Kvetinka"));
});

test("plugin: a card's outcome is a card signal with its class", async () => {
  const h = await harness();
  const ctx = await h.turn("install go from the toolbox");
  const { r } = await h.call(ctx, "toolbox_install", { id: "go", name: "go", version: "1.23.4" });
  assert.ok(r.requireApproval);
  r.requireApproval.onResolution("deny");
  const card = h.signals().filter((x) => x.kind === "card");
  assert.equal(card.length, 1);
  assert.equal(card[0].outcome, "denied");
  assert.equal(card[0].source, "guard");
  assert.equal(typeof card[0].card_class, "string");
});

test("plugin: spoken and cron sessions are tainted once per new kind", async () => {
  const h = await harness();
  await h.turn("[Spoken turn. Keep it short.] what's next", { ...ADAM, requester: { channel: "webchat", senderIsOwner: true } });
  await h.turn("check the feed", { agentId: "main", sessionKey: "agent:main:cron:daily", sessionId: "sess-cron", trigger: "cron", requester: { channel: "cron" } });
  await h.turn("check the feed again", { agentId: "main", sessionKey: "agent:main:cron:daily", sessionId: "sess-cron", trigger: "cron", requester: { channel: "cron" } });
  const t = h.signals().filter((x) => x.kind === "session_taint" && x.session === "sess-cron");
  assert.equal(t.length, 1);
  assert.ok(t[0].taint.includes("cron"));
});

test("plugin: a broken signals path never breaks a turn", async () => {
  const dir = tmp("ro");
  mkdirSync(join(dir, "locked"), { mode: 0o500 });
  const h = await harness({ learningSignalsFile: join(dir, "locked", "deep", "signals.jsonl") });
  const ctx = await h.turn("no, that's wrong");
  const { r } = await h.call(ctx, "read", { path: "/home/jorah/workspace/notes.md" });
  assert.notEqual(r?.block, true);
  chmodSync(join(dir, "locked"), 0o700);
});

// ---- Commands -------------------------------------------------------------------------------------

const OWNER_CMD = { senderIsOwner: true, channel: "telegram", sessionKey: "agent:main:main", agentId: "main" };

test("/jorah-learned: no data when missing (never 0), the digest and the latest metrics when present", async () => {
  const h = await harness();
  const none = (await h.cmds["jorah-learned"].handler(OWNER_CMD)).text;
  assert.match(none, /Digest: no data/);
  assert.match(none, /Metrics: no data/);
  assert.ok(!/\b0\b/.test(none));
  assert.match((await h.cmds["jorah-learned"].handler({ senderIsOwner: false, channel: "telegram" })).text, /Only Adam/);
  mkdirSync(join(h.dir, "learning", "digest"), { recursive: true });
  writeFileSync(join(h.dir, "learning", "digest", "2026-W48.md"), "old week");
  writeFileSync(join(h.dir, "learning", "digest", "2026-W49.md"), "# Week 49\nL-0012 applied");
  mkdirSync(join(h.dir, "lab"), { recursive: true });
  writeFileSync(join(h.dir, "lab", "metrics.jsonl"), [
    { v: 1, ts: "2026-12-04T03:00:00Z", run: "a", metric: "repeat_correction_rate", value: 9, unit: "per_100_tasks", n: 10 },
    { v: 1, ts: "2026-12-05T03:00:00Z", run: "b", metric: "repeat_correction_rate", value: 4.5, unit: "per_100_tasks", n: 22 },
    { v: 1, ts: "2026-12-05T03:00:00Z", run: "b", metric: "undo_rate_learned", value: null, unit: "ratio", n: 0, reason: "no applied.jsonl" },
    { v: 9, metric: "future" },
  ].map((r) => JSON.stringify(r)).join("\n") + "\n");
  const text = (await h.cmds["jorah-learned"].handler(OWNER_CMD)).text;
  assert.match(text, /Week 49/);
  assert.ok(!text.includes("old week"));
  assert.match(text, /repeat_correction_rate: 4\.5/);
  assert.ok(!text.includes(": 9 "), "only the latest run");
  assert.match(text, /undo_rate_learned: no data \(no applied\.jsonl\)/);
  assert.equal(latestDigest(join(h.dir, "nope")).missing, true);
  assert.equal(latestMetrics(join(h.dir, "nope.jsonl")).missing, true);
  assert.match(learnedText({ digestDir: join(h.dir, "nope"), metrics: join(h.dir, "nope.jsonl") }), /no data/);
});

test("/jorah-unlearn: validates the id, writes one request, confirms only when written", async () => {
  const h = await harness();
  const run = (args, ctx = OWNER_CMD) => h.cmds["jorah-unlearn"].handler({ ...ctx, args });
  assert.match((await run("")).text, /Give one id/);
  assert.match((await run("rm -rf /")).text, /Give one id/);
  assert.match((await run("l-0012")).text, /Recorded: undo L-0012/);
  assert.match((await run("A-0031", { senderIsOwner: false, channel: "telegram" })).text, /Only Adam/);
  const req = h.signals().filter((x) => x.kind === "unlearn_request");
  assert.deepEqual(req.map((x) => [x.ref, x.source]), [["L-0012", "adam-typed"]]);
  const dir = tmp("ro2");
  mkdirSync(join(dir, "locked"), { mode: 0o500 });
  const broken = await harness({ learningSignalsFile: join(dir, "locked", "x", "signals.jsonl") });
  assert.match((await broken.cmds["jorah-unlearn"].handler({ ...OWNER_CMD, args: "L-0012" })).text, /Couldn't record/);
  chmodSync(join(dir, "locked"), 0o700);
});

test("/jorah-learn-mode: read only; not configured when the file is missing", async () => {
  const h = await harness();
  assert.match((await h.cmds["jorah-learn-mode"].handler(OWNER_CMD)).text, /not configured/);
  writeFileSync(join(h.dir, "learning.json"), JSON.stringify({ v: 1, layers: { lessons: { mode: "shadow" }, skills: "propose", memory: "bogus" } }));
  const text = (await h.cmds["jorah-learn-mode"].handler(OWNER_CMD)).text;
  assert.match(text, /lessons: shadow/);
  assert.match(text, /skills: propose/);
  assert.match(learnModeText(join(h.dir, "nope.json")), /not configured/);
  assert.equal(readFileSync(join(h.dir, "learning.json"), "utf8").includes("shadow"), true, "unchanged");
});

// ---- The no-text guarantee ------------------------------------------------------------------------

test("no fixture message text ever reaches the signals file", async () => {
  const h = await harness();
  const lines = [`no, ${SECRET}`, `that's wrong ${SECRET}`, `nie, ${SECRET}`, `undo ${SECRET}`, `forget ${SECRET}`, `I told you ${SECRET}`];
  for (const l of lines) {
    const ctx = await h.turn(l);
    const { id } = await h.call(ctx, "skill_workshop", { action: "update", name: "tea", content: SECRET });
    await h.after(ctx, "skill_workshop", { action: "update", name: "tea", content: SECRET }, id, ctx.runId.endsWith("x") ? SECRET : undefined);
    await h.hooks.message_sending({ content: `💾 Learned: ${SECRET}` }, ctx);
  }
  await h.cmds["jorah-unlearn"].handler({ ...OWNER_CMD, args: SECRET });
  const raw = readFileSync(h.signalsAt, "utf8");
  for (const word of ["Kvetinka", "Zelena", "private", "sentence", "Marta"]) assert.ok(!raw.includes(word), word);
  assert.ok(rows(h.signalsAt).length >= lines.length);
});
