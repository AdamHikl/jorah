// Director contract 6 (a): reading, listing, viewing or editing a file in an observed folder marks
// the chat as having read outside text. Ordinary workspace files stay clean.

import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, realpathSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { decide, observedTarget, redLines } from "../lib/policy.js";
import { GuardState } from "../lib/state.js";

const here = dirname(fileURLToPath(import.meta.url));
const matrix = JSON.parse(readFileSync(join(here, "..", "..", "..", "config", "permission-matrix.json"), "utf8"));
const ADAM = { agentId: "main", sessionKey: "agent:main:main", requester: { channel: "telegram", senderId: "owner-id", senderIsOwner: true } };

function fresh() {
  const ws = realpathSync(mkdtempSync(join(tmpdir(), "jorah-guard-observed-")));
  mkdirSync(join(ws, "youtube", "demo", "observed", "steps"), { recursive: true });
  mkdirSync(join(ws, "notes"), { recursive: true });
  writeFileSync(join(ws, "youtube", "demo", "observed", "plan.md"), "# plan\n");
  writeFileSync(join(ws, "youtube", "demo", "observed", "frame.png"), "png");
  writeFileSync(join(ws, "observed-notes.md"), "mine\n");
  const state = new GuardState(mkdtempSync(join(tmpdir(), "jorah-guard-observed-state-")));
  const view = {
    taintOf: (k) => state.taintOf(k), hasSeen: (k, u) => state.hasSeen(k, u), wordsOf: (k) => state.wordsOf(k), typedOf: (k) => state.typedOf(k),
    readRepos: (k) => state.readRepos(k), countAcp: (k) => state.countAcp(k), frozen: () => state.frozen(), careful: () => state.careful(),
    parentOf: (k) => state.parentOf(k), cleanChild: (k) => state.cleanChild(k),
  };
  const settings = { workspace: ws, cleanSessionKeys: ["agent:main:main"] };
  const run = (tool, params) => decide({ tool, params, ctx: ADAM, matrix, view, settings, run: { trigger: "user" } });
  return { ws, run, settings };
}

const PATCH = (p) => `*** Begin Patch\n*** Update File: ${p}\n@@\n-a\n+b\n*** End Patch`;

test("each of the five tools marks the chat when it touches an observed file, with the taint string '<tool> observed file'", () => {
  const { ws, run } = fresh();
  const calls = [
    ["read", { path: "youtube/demo/observed/plan.md" }],
    ["ls", { path: "youtube/demo/observed/steps" }],
    ["view_image", { path: `${ws}/youtube/demo/observed/frame.png` }],
    ["edit", { path: "youtube/demo/observed/plan.md", oldText: "# plan", newText: "# plan 2" }],
    ["apply_patch", { input: PATCH("youtube/demo/observed/plan.md") }],
  ];
  for (const [tool, params] of calls) {
    const d = run(tool, params);
    assert.notEqual(d.verdict, "block", `${tool}: ${d.reason}`);
    assert.equal(d.taint, `${tool} observed file`, tool);
  }
});

test("view_image's paths list counts too", () => {
  const { ws, run } = fresh();
  const d = run("view_image", { paths: [`${ws}/notes/a.png`, `${ws}/youtube/demo/observed/frame.png`] });
  assert.equal(d.taint, "view_image observed file");
});

test("ls of the observed folder itself marks the chat (its last part is observed); read of a file named observed doesn't", () => {
  const { run } = fresh();
  for (const path of ["youtube/demo/observed", "youtube/demo/observed/", "./youtube/demo/observed"]) {
    assert.equal(run("ls", { path }).taint, "ls observed file", path);
  }
  assert.equal(run("read", { path: "notes/observed" }).taint, undefined);
});

test("the ls tool's path parameter is 'path' (OpenClaw 2026.10.9 ls schema: path, limit, after)", () => {
  const { settings } = fresh();
  assert.ok(observedTarget({ tool: "ls", params: { path: "youtube/demo/observed" }, ctx: ADAM, settings }));
  assert.equal(observedTarget({ tool: "ls", params: { dir: "youtube/demo/observed" }, ctx: ADAM, settings }), null);
  assert.equal(observedTarget({ tool: "ls", params: {}, ctx: ADAM, settings }), null);
});

test("a percent-encoded file: URL to an observed file marks the chat", () => {
  const { ws, run } = fresh();
  const d = run("read", { path: `file://${ws}/youtube/demo/obs%65rved/plan.md` });
  assert.notEqual(d.verdict, "block", d.reason);
  assert.equal(d.taint, "read observed file");
});

test("a link to an observed file counts as the file", () => {
  const { ws, run } = fresh();
  symlinkSync(join(ws, "youtube", "demo", "observed", "plan.md"), join(ws, "notes", "plan-link.md"));
  symlinkSync(join(ws, "youtube", "demo", "observed"), join(ws, "notes", "obs"));
  assert.equal(run("read", { path: "notes/plan-link.md" }).taint, "read observed file");
  assert.equal(run("ls", { path: "notes/obs" }).taint, "ls observed file");
});

test("ordinary workspace reads stay clean, including names that only contain 'observed'", () => {
  const { ws, run } = fresh();
  const clean = [
    ["read", { path: "observed-notes.md" }],
    ["read", { path: "notes/observed-notes.md" }],
    ["read", { path: "youtube/demo/observed-old/plan.md" }],
    ["read", { path: "youtube/demo/unobserved/plan.md" }],
    ["read", { path: "AGENTS.md" }],
    ["read", { path: `${ws}/MEMORY.md` }],
    ["ls", { path: "youtube/demo" }],
    ["ls", { path: "notes/observed-notes" }],
    ["ls", {}],
    ["view_image", { path: `${ws}/notes/a.png` }],
    ["edit", { path: "notes/today.md", oldText: "a", newText: "b" }],
    ["apply_patch", { input: PATCH("notes/observed-notes.md") }],
  ];
  for (const [tool, params] of clean) {
    const d = run(tool, params);
    assert.equal(d.taint, undefined, `${tool} ${JSON.stringify(params)}`);
  }
});

test("the built-in red lines (no redLineFiles in the matrix) include DIRECTOR.md and youtube/strategy.md", () => {
  const ws = "/home/jorah/workspace";
  for (const path of ["DIRECTOR.md", "director.md", "youtube/strategy.md", `${ws}/youtube/STRATEGY.md`, "SOUL.md", "LESSONS.md", "memory/inbox/skill-proposals.md"]) {
    assert.equal(redLines("write", { path }, undefined, ws, {}).length, 1, path);
  }
  for (const path of ["youtube/demo/strategy.md", "notes/DIRECTOR.md", "strategy.md", "memory/LESSONS.md", "memory/inbox/other.md", "skill-proposals.md"]) assert.deepEqual(redLines("write", { path }, undefined, ws, {}), [], path);
});

test("other tools never get the observed mark, and a block stays a block without it", () => {
  const { settings } = fresh();
  assert.equal(observedTarget({ tool: "write", params: { path: "youtube/demo/observed/plan.md" }, ctx: ADAM, settings }), null);
  const { run } = fresh();
  const d = run("exec", { command: "cat youtube/demo/observed/plan.md" });
  assert.notEqual(d.taint, "exec observed file");
});
