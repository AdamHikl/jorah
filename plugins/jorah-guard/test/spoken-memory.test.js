// Spoken turns and memory writes (Dreaming follow-up, 2026-12-08). Dreaming may promote the daily
// note memory/YYYY-MM-DD.md into MEMORY.md, so after a spoken turn a memory flush or a daily-note
// line goes to the inbox (memory/inbox/inbox-YYYY-MM-DD.md) only, as after outside text. Spoken is
// not taint: turn rows, cards and learning keep their own "spoken" kind. Kept per conversation:
// a reset or a new session ends it.

import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { localDay } from "../lib/policy.js";

const here = dirname(fileURLToPath(import.meta.url));
const MATRIX = join(here, "..", "..", "..", "config", "permission-matrix.json");
const rows = (file) => (existsSync(file) ? readFileSync(file, "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)) : []);

const MAIN = "agent:main:main";
const TG = { channel: "telegram", senderId: "owner-id", senderIsOwner: true };

async function harness(dir = mkdtempSync(join(tmpdir(), "jorah-spoken-memory-")), sid = "sess-main") {
  const { default: plugin } = await import(`../index.js?spoken=${Math.random()}`);
  const hooks = {};
  plugin.register({
    pluginConfig: { stateDir: dir, matrixFile: MATRIX, sitesDir: join(dir, "none"), sitesPrivateFile: join(dir, "none.json"), workspace: "/home/jorah/workspace", learningSignalsFile: join(dir, "learning", "signals.jsonl"), learningDir: join(dir, "learning"), learningMetricsFile: join(dir, "lab", "metrics.jsonl"), learningConfigFile: join(dir, "learning.json") },
    logger: { info: () => {}, warn: () => {} },
    on: (name, fn) => { hooks[name] = fn; },
    registerCommand: () => {},
    registerGatewayMethod: () => {},
  });
  const base = { agentId: "main", sessionKey: MAIN, sessionId: sid };
  let n = 0;
  const runId = () => `r${++n}-${Math.random().toString(36).slice(2, 8)}`;
  const taintOfRun = (id) => rows(join(dir, "learning", "signals.jsonl")).find((r) => r.kind === "turn" && r.turn === id)?.taint;
  const day = localDay(Date.now());
  const h = {
    dir,
    day,
    // Adam's typed line on Telegram; returns its turn row's taint.
    typed: (prompt = "what's on today") => {
      const ctx = { ...base, runId: runId(), trigger: "user", channel: "telegram", messageProvider: "telegram" };
      hooks.before_agent_run({ prompt, senderId: "owner-id", senderIsOwner: true }, ctx);
      h.last = { ...base, runId: ctx.runId, requester: TG };
      return taintOfRun(ctx.runId);
    },
    // A spoken turn: jorah-voice's webchat line with the marker.
    spoken: (prompt = "I'm going to the gym after school") => {
      const ctx = { ...base, runId: runId(), trigger: "user", channel: "webchat", messageProvider: "webchat" };
      hooks.before_agent_run({ prompt: `[Spoken turn.]\n\n${prompt}`, senderIsOwner: true }, ctx);
      h.last = { ...base, runId: ctx.runId, requester: { channel: "webchat", senderIsOwner: true } };
      return taintOfRun(ctx.runId);
    },
    // OpenClaw's memory flush (run trigger "memory") appending one line to `path`.
    flush: (path, line = "Talked about the gym plan.") => {
      const id = runId();
      hooks.before_agent_run({ prompt: "Pre-compaction memory flush." }, { ...base, runId: id, trigger: "memory" });
      return hooks.before_tool_call({ toolName: "edit", params: { path, edits: [{ oldText: "", newText: line }] }, toolCallId: id }, { ...base, runId: id, toolCallId: id });
    },
    // A write in the last turn's run.
    write: (path, line) => hooks.before_tool_call({ toolName: "edit", params: { path, edits: [{ oldText: "", newText: line }] }, toolCallId: `w${++n}` }, { ...h.last, toolCallId: `w${n}` }),
    reset: () => hooks.before_reset({ messages: [], reason: "new" }, { agentId: "main", sessionKey: MAIN, sessionId: sid }),
  };
  return h;
}

test("spoken memory: a spoken turn then a memory flush goes to the inbox, never the daily note", async () => {
  const h = await harness();
  assert.deepEqual(h.spoken(), ["spoken"], "spoken stays its own taint kind, not outside text");
  const daily = h.flush(`memory/${h.day}.md`);
  assert.equal(daily?.block, true);
  assert.match(daily.blockReason, new RegExp(`memory/inbox/inbox-${h.day}\\.md`));
  assert.match(daily.blockReason, /spoken turn/);
  // Tagged lines don't get in either.
  assert.equal(h.flush(`memory/${h.day}.md`, `Adam goes to the gym [src: adam-said · ${h.day}]`)?.block, true);
  // The inbox takes the flush's lines, untagged too (no "observed" needed: this isn't outside text).
  assert.equal(h.flush(`memory/inbox/inbox-${h.day}.md`), undefined);
  // A later typed turn in the same conversation: its turn row is clean, the flush still goes to the inbox.
  assert.deepEqual(h.typed("ok thanks"), []);
  assert.equal(h.flush(`memory/${h.day}.md`)?.block, true, "the conversation keeps the spoken mark");
});

test("spoken memory: after a spoken turn the daily note takes only lines in Adam's typed words", async () => {
  const h = await harness();
  h.spoken("remember the plant needs water on Fridays");
  const said = ` [src: adam-said · ${h.day}]`;
  const v = h.write(`memory/${h.day}.md`, `The plant needs water on Fridays${said}`);
  assert.equal(v?.block, true, "a spoken line is not proved and doesn't reach the daily note");
  assert.match(v.blockReason, new RegExp(`inbox-${h.day}\\.md`));
  assert.ok(!v.requireApproval, "no card: it goes to the inbox");
  // The inbox takes it (the voice turn's usual card, never a block).
  assert.notEqual(h.write(`memory/inbox/inbox-${h.day}.md`, `The plant needs water on Fridays${said}`)?.block, true);
  // Typed later in the same conversation: his typed words still prove a daily-note line.
  h.typed("remember the balcony door sticks in winter");
  assert.equal(h.write(`memory/${h.day}.md`, `The balcony door sticks in winter${said}`), undefined);
});

test("spoken memory: a typed-only conversation's flush still writes the daily note", async () => {
  const h = await harness();
  assert.deepEqual(h.typed("let's plan the arm build"), []);
  assert.equal(h.flush(`memory/${h.day}.md`, "Talked about the arm build."), undefined);
  h.typed("remember the arm has 5 joints");
  assert.equal(h.write(`memory/${h.day}.md`, `The arm has 5 joints [src: adam-said · ${h.day}]`), undefined, "the adam-said rule as before");
});

test("spoken memory: after a reset the new conversation is clean; a restart keeps the mark, a new session ends it", async () => {
  const h = await harness();
  h.spoken();
  assert.equal(h.flush(`memory/${h.day}.md`)?.block, true);
  h.reset();
  h.typed("a new conversation");
  assert.equal(h.flush(`memory/${h.day}.md`), undefined, "the reset ended the spoken mark");

  // Persisted per conversation: a Gateway restart in the same conversation keeps it.
  const a = await harness();
  a.spoken();
  const again = await harness(a.dir);
  again.typed("back after a restart");
  assert.equal(again.flush(`memory/${again.day}.md`)?.block, true, "same conversation after a restart");
  // A daily or idle reset (a new sessionId) starts a new conversation without the mark.
  const next = await harness(a.dir, "sess-main-2");
  next.typed("next morning");
  assert.equal(next.flush(`memory/${next.day}.md`), undefined, "a new session is clean");
});

test("spoken memory: the state's mark is per conversation and isn't taint", async () => {
  const { GuardState } = await import("../lib/state.js");
  const s = new GuardState(mkdtempSync(join(tmpdir(), "jorah-spoken-state-")));
  assert.equal(s.spokeIn(MAIN, "2026-12-08T10:00:00.000Z"), false);
  s.markSpoken(MAIN, "2026-12-08T10:00:00.000Z");
  assert.equal(s.spokeIn(MAIN, "2026-12-08T10:00:00.000Z"), true);
  assert.equal(s.spokeIn(MAIN, "2026-12-08T11:00:00.000Z"), false, "another conversation");
  assert.equal(s.spokeIn(MAIN, null), true, "an unknown conversation counts (stricter)");
  assert.equal(s.taintOf(MAIN), null, "no taint record");
  s.reset(MAIN);
  assert.equal(s.spokeIn(MAIN, null), false);
});
