// Every card says in plain words what happens if Adam allows it, then why it asks him, before the
// exact fields (Adam, 2026-12-06: "a short description of what it needs the card for and what it
// wants to do so that I can decide based on something"; ADR 0019 layer 2 finding, item 5). The
// Gateway refuses a card over 500 characters, so the plain lines must survive the cut.
// The follow-up card is checked in acp-followup.test.js, the upload pack card in pack-card.test.js.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { decide, CARD_WHAT } from "../lib/policy.js";
import { GuardState } from "../lib/state.js";

const here = dirname(fileURLToPath(import.meta.url));
const matrix = JSON.parse(readFileSync(join(here, "..", "..", "..", "config", "permission-matrix.json"), "utf8"));
const settings = { workspace: "/home/jorah/workspace", cleanSessionKeys: ["agent:main:main"], now: () => Date.parse("2026-12-07T12:00:00Z") };
const TAG = " [src: observed · 2026-12-07]";
const OWNER = { channel: "telegram", senderId: "owner-id", senderIsOwner: true };
const MAIN = { agentId: "main", sessionKey: "agent:main:main", requester: OWNER };
const LONG = "word ".repeat(400);

function fresh({ tainted = false, careful = null } = {}) {
  const state = new GuardState(mkdtempSync(join(tmpdir(), "jorah-guard-cards-")));
  if (tainted) state.markTainted(MAIN.sessionKey, "web_fetch example.org");
  const view = {
    taintOf: (k) => state.taintOf(k), hasSeen: (k, u) => state.hasSeen(k, u), wordsOf: (k) => state.wordsOf(k), typedOf: (k) => state.typedOf(k),
    readRepos: (k) => state.readRepos(k), countAcp: (k) => state.countAcp(k), frozen: () => state.frozen(),
    parentOf: (k) => state.parentOf(k), cleanChild: (k) => state.cleanChild(k), careful: () => careful,
  };
  return (tool, params) => decide({ tool, params, ctx: MAIN, matrix, view, settings, run: { trigger: "user" } });
}

// The card's first line is what happens, the second why Adam is asked (never a "field: value"
// line), and the whole card fits the Gateway's limit.
function plain(d, label, what) {
  assert.equal(d.verdict, "confirm", label);
  assert.ok(d.description.length <= 500, `${label}: ${d.description.length} chars`);
  const [first, second] = d.description.split("\n");
  assert.match(first, /^If you allow: \S/, label);
  assert.ok(first.length <= 140, `${label}: the plain line is short`);
  if (what) assert.match(first, what, label);
  assert.ok(second && !/^[\w-]+: /.test(second), `${label}: a why line follows, not a field: ${second}`);
}

const outside = /^This chat has read outside text \(web_fetch example\.org\), so this may come from that text, not from you\.$/m;

test("cards after outside text: what happens, then why it asks, then the fields", () => {
  const run = fresh({ tainted: true });
  const cases = [
    ["memory", "edit", { path: "memory/inbox/inbox-2026-12-07.md", edits: [{ newText: `The shop opens at nine${TAG}` }] }, /saved to Jorah's memory/],
    ["memory tool", "personal_instructions", { text: "Call me Adam." }, /saved to Jorah's memory/],
    ["type into a page", "browser", { request: { kind: "type", text: "hello" } }, /types this text into the open web page/],
    ["file with no target", "edit", { edits: [{ newText: "x" }] }, /doesn't say which file/],
    ["own rules", "write", { path: "IDENTITY.md", content: "Be bolder." }, /own rules change/],
    ["learned skill", "skill_workshop", { action: "create", name: "groceries", content: "Buy milk on Fridays." }, /learned skill/],
    ["schedule", "cron", { action: "add", job: { schedule: { kind: "every", everyMs: 3600000 }, payload: { kind: "agentTurn", message: "Check the news" } } }, /runs on its own/],
    ["coding job (ACP)", "sessions_spawn", { runtime: "acp", agentId: "claude", cwd: "/home/jorah/work/arm", task: "Fix the login test." }, /Claude Code starts working/],
    ["background job", "sessions_spawn", { agentId: "background", task: "Convert the photos." }, /shell with internet access/],
    ["coding job (runner)", "coding_job_start", { project: "arm", task: "Fix the login test.", brief: "Run the tests first." }, /Claude Code starts a job/],
    ["HUD branch push", "github_push_branch", { project: "jorah", branch: "jorah/hud-voice-memo" }, /pushes this branch to its own repo.*Not main/],
    ["draft pull request", "github_open_pr", { project: "jorah", branch: "jorah/hud-voice-memo", title: "Voice memos" }, /draft pull request.*Nothing is merged/],
    ["message", "message", { to: "123", text: "On my way." }, /can't be taken back/],
  ];
  for (const [label, tool, params, what] of cases) {
    const d = run(tool, params);
    plain(d, label, what);
    assert.match(d.description, outside, label);
  }
});

test("every record and always-ask tool has its own plain line", () => {
  for (const tool of [...matrix.localWrite, ...matrix.ownWordsWrite, ...matrix.confirmAlways]) {
    assert.ok(CARD_WHAT[tool], `${tool} has no CARD_WHAT line`);
    assert.ok(`If you allow: ${CARD_WHAT[tool]}`.length <= 140, tool);
  }
  const tainted = fresh({ tainted: true });
  for (const tool of matrix.localWrite) {
    const d = tainted(tool, { project: "arm", text: "Use the blue theme." });
    plain(d, tool, new RegExp(`^If you allow: ${CARD_WHAT[tool].replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`, "m"));
    assert.match(d.description, outside, tool);
  }
  // In Adam's clean chat these still ask, and say why.
  const clean = fresh();
  for (const tool of matrix.confirmAlways.filter((t) => t !== "youtube_pack")) {
    const d = clean(tool, { project: "arm", level: 1 });
    plain(d, tool);
    assert.match(d.description, /^This always asks you first\.$/m, tool);
  }
  const loop = clean("loop_propose", { who: "Peter", what: "sends the invoice" });
  plain(loop, "loop_propose", /open loop/);
  assert.match(loop.description, /can't match these words to a message you typed/);
});

test("cards in a clean chat that still ask say why: own rules, repeating schedules, messages, careful mode", () => {
  const clean = fresh();
  plain(clean("write", { path: "IDENTITY.md", content: "Be bolder." }), "own rules");
  plain(clean("cron", { action: "add", job: { schedule: { kind: "every", everyMs: 3600000 }, payload: { kind: "agentTurn", message: "Check the news" } } }), "schedule");
  assert.match(clean("cron", { action: "add", job: { schedule: { kind: "every", everyMs: 3600000 }, payload: { kind: "agentTurn", message: "x" } } }).description, /always asks you first/);
  const m = clean("message", { to: "123", text: "On my way." });
  plain(m, "message");
  assert.match(m.description, /^A message to anyone always asks you first\.$/m);
  const careful = fresh({ careful: Date.now() + 3600_000 });
  const d = careful("write", { path: "notes/a.md", content: "hello" });
  plain(d, "careful", /write runs with exactly the values below/);
  assert.match(d.description, /Careful mode is on until/);
});

test("long fields are cut, never the plain lines: every card stays within 500 characters", () => {
  const run = fresh({ tainted: true });
  const cases = [
    ["memory", "edit", { path: "memory/inbox/inbox-2026-12-07.md", edits: [{ newText: `${LONG.trim()}${TAG}` }] }],
    ["coding job", "coding_job_start", { project: "arm", hours: 2, task: LONG, brief: LONG }],
    ["ACP job", "sessions_spawn", { runtime: "acp", agentId: "claude", cwd: `/home/jorah/work/${"a".repeat(200)}`, task: LONG }],
    ["message", "message", { to: "x".repeat(300), text: LONG }],
    ["schedule", "cron", { action: "add", job: { schedule: { kind: "every", everyMs: 60000 }, payload: { kind: "agentTurn", message: LONG } } }],
    ["record", "supply_save", { item: LONG, note: LONG, where: LONG }],
    ["own rules", "write", { path: "IDENTITY.md", content: LONG }],
    ["memory and a rules file in one patch", "apply_patch", { input: `*** Begin Patch\n*** Update File: memory/inbox/inbox-2026-12-07.md\n+${LONG.trim()}${TAG}\n*** Update File: IDENTITY.md\n+${LONG}\n*** End Patch` }],
  ];
  for (const [label, tool, params] of cases) {
    const d = run(tool, params);
    plain(d, label);
    assert.match(d.description, outside, label);
  }
  // The patch card still names every file it changes, at its very end.
  const both = run("apply_patch", cases.at(-1)[2]);
  assert.match(both.description, /\nEvery file this call changes: memory\/inbox\/inbox-2026-12-07\.md, IDENTITY\.md$/);
  assert.equal(both.description.split("\n").filter((l) => outside.test(l)).length, 1, "the shared why line once");
});
