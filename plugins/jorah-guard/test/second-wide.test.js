// R2 and R6 of docs/plan/13-autonomy.md 10.2 (2026-12-02): where an action sits, the second check
// before more cards in shadow or enforced mode, the loader's refusal, and /jorah-today's counts.
// Deterministic: no network, a fake model.

import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { ALWAYS_CARD, COVER, PLACES, SHADOW_KINDS, checkSecondConfig, coverSpec, decide, enforceable, placeAction, secondMode } from "../lib/policy.js";
import { GuardState } from "../lib/state.js";
import { SECOND_DEFAULTS, eligible, refusal } from "../lib/second.js";
import { cardLines, pushLine, summarizeDay } from "../lib/today.js";
import { loadMatrix } from "../index.js";
import { cardlessRecord } from "../../jorah-github/private-push.js";

const here = dirname(fileURLToPath(import.meta.url));
const matrixFile = join(here, "..", "..", "..", "config", "permission-matrix.json");
const matrix = JSON.parse(readFileSync(matrixFile, "utf8"));
const WS = "/home/jorah/workspace";
const ADAM = { agentId: "main", sessionKey: "agent:main:main", requester: { channel: "telegram", senderId: "owner-id", senderIsOwner: true } };
const VOICE = { agentId: "main", sessionKey: "agent:main:main", requester: { channel: "voice", senderIsOwner: true } };

function fresh(m = matrix) {
  const state = new GuardState(mkdtempSync(join(tmpdir(), "jorah-guard-wide-")));
  const view = {
    taintOf: (k) => state.taintOf(k), hasSeen: (k, u) => state.hasSeen(k, u), wordsOf: (k) => state.wordsOf(k), typedOf: (k) => state.typedOf(k),
    readRepos: (k) => state.readRepos(k), countAcp: (k) => state.countAcp(k), frozen: () => state.frozen(), careful: () => state.careful(),
    parentOf: (k) => state.parentOf(k), cleanChild: (k) => state.cleanChild(k),
  };
  const settings = { workspace: WS, cleanSessionKeys: ["agent:main:main"] };
  const run = (tool, params, ctx = ADAM) => decide({ tool, params, ctx, matrix: m, view, settings, run: { trigger: "user" } });
  const taint = () => state.markTainted(ADAM.sessionKey, "web_fetch example.org");
  return { state, run, taint };
}
const withModes = (modes) => {
  const m = structuredClone(matrix);
  m.secondCheck.modes = { ...m.secondCheck.modes, ...modes };
  return m;
};
const deep = { agentId: "coder", task: "Look into why the arm project's tests are slow and fix it" };

// ---- R2: the two-by-two ------------------------------------------------------------------------

test("R2: each cell of the two-by-two", () => {
  assert.equal(placeAction({ reach: "adam", undo: true }), PLACES.FREE);
  assert.equal(placeAction({ reach: "others", undo: true }), PLACES.SECOND);
  assert.equal(placeAction({ reach: "adam", undo: false }), PLACES.UNDOABLE);
  assert.equal(placeAction({ reach: "others", undo: false }), PLACES.CARD);
  assert.deepEqual(Object.values(PLACES).sort(), ["card", "free", "second-then-free", "undoable-else-card"]);
});

test("R2: an unknown reach or undo is a card, never free", () => {
  for (const spec of [{}, undefined, { reach: "adam" }, { undo: true }, { reach: null, undo: true }, { reach: "adam", undo: null },
    { reach: "public", undo: true }, { reach: "adam", undo: "yes" }, { reach: "ADAM", undo: true }, { reach: "adam", undo: 1 }]) {
    assert.equal(placeAction(spec), PLACES.CARD, JSON.stringify(spec));
  }
});

test("R8: anything on the always-card list is a card whatever the cell says", () => {
  assert.deepEqual(Object.keys(ALWAYS_CARD).sort(), ["failed-check", "install", "merge", "message", "money", "public-no-undo", "rules", "schedule"]);
  for (const always of Object.keys(ALWAYS_CARD)) {
    assert.equal(placeAction({ reach: "adam", undo: true, always }), PLACES.CARD, always);
    assert.equal(enforceable({ reach: "adam", undo: true, always }), false, always);
  }
  // An R8 reason not on the list still keeps the card (fails safe).
  assert.equal(placeAction({ reach: "adam", undo: true, always: "something new" }), PLACES.CARD);
  assert.equal(placeAction({ reach: "adam", undo: true, always: false }), PLACES.FREE);
});

test("COVER: every R8 entry names a reason on the list; covered kinds have a check kind and no R8", () => {
  for (const [name, spec] of Object.entries(COVER)) {
    if (spec.always) assert.ok(ALWAYS_CARD[spec.always], name);
    if (!spec.always && !spec.keep) assert.equal(typeof spec.kind, "string", name);
    if (spec.always || spec.keep) assert.equal(spec.kind, undefined, name);
  }
  // The never-list of 6.3a stays out of the second check.
  for (const name of ["message", "schedule", "skill", "rules_file", "toolbox_install", "github", "personal_instructions", "browser_typing"]) {
    assert.ok(COVER[name].always || COVER[name].keep, name);
  }
  // Only job can be enforced today; the rest wait for R7 or an answer about undo.
  const can = Object.entries(COVER).filter(([, s]) => !s.always && !s.keep && enforceable(s)).map(([n]) => n);
  assert.deepEqual(can, ["job"]);
});

// ---- The loader's refusal ----------------------------------------------------------------------

test("config: the repo's matrix passes, and every new kind is in shadow", () => {
  assert.deepEqual(checkSecondConfig(matrix), []);
  for (const name of Object.keys(matrix.secondCheck.modes)) assert.equal(secondMode(matrix, name), "shadow", name);
  for (const [name, spec] of Object.entries(COVER)) if (!spec.always && !spec.keep) assert.equal(secondMode(matrix, name), "shadow", name);
});

test("config: an R8 kind or a kept card set to enforced (or shadow) is refused", () => {
  for (const name of ["message", "schedule", "skill", "rules_file", "toolbox_install", "github", "browser_typing"]) {
    const errs = checkSecondConfig(withModes({ [name]: "enforced" }));
    assert.equal(errs.length, 1, name);
    assert.match(errs[0], /R8/, name);
    assert.equal(checkSecondConfig(withModes({ [name]: "shadow" })).length, 1, name);
  }
  for (const name of ["personal_instructions", "project_set_level", "project_set_capabilities", "proactive_resume", "project_connect", "project_run_now", "project_resume"]) {
    const errs = checkSecondConfig(withModes({ [name]: "enforced" }));
    assert.equal(errs.length, 1, name);
    assert.match(errs[0], /card stays/, name);
  }
});

test("config: enforcing a kind R2 doesn't free is refused; job may be enforced", () => {
  for (const name of ["supply_forget", "project_start", "youtube_pack"]) {
    const errs = checkSecondConfig(withModes({ [name]: "enforced" }));
    assert.equal(errs.length, 1, name);
    assert.match(errs[0], /can't be enforced/, name);
  }
  assert.deepEqual(checkSecondConfig(withModes({ job: "enforced" })), []);
});

test("R7: supply_forget is undoable only when the matrix lists it; then it may be enforced", () => {
  assert.equal(placeAction(coverSpec(matrix, "supply_forget")), PLACES.UNDOABLE);
  const listed = { ...withModes({ supply_forget: "enforced" }), undoable: ["supply_forget"] };
  assert.equal(placeAction(coverSpec(listed, "supply_forget")), PLACES.FREE);
  assert.deepEqual(checkSecondConfig(listed), []);
  assert.equal(secondMode(listed, "supply_forget"), "enforced");
  // Listed but left in shadow: still a shadow card, so the list alone frees nothing.
  const shadowOnly = { ...structuredClone(matrix), undoable: ["supply_forget"] };
  assert.equal(secondMode(shadowOnly, "supply_forget"), "shadow");
  const d = fresh(shadowOnly).run("supply_forget", { id: "coffee" });
  assert.equal(d.verdict, "confirm");
  assert.equal(d.second?.shadow, "supply_forget");
  // Enforced: the card goes to the check (no shadow tag); the delete is still a card until it passes.
  const e = fresh(listed).run("supply_forget", { id: "coffee" });
  assert.equal(e.verdict, "confirm");
  assert.equal(e.second?.shadow, undefined);
  assert.equal(e.second?.cover, "supply_forget");
  // COVER itself is unchanged.
  assert.equal(COVER.supply_forget.undo, false);
});

test("R7: the undoable list refuses kinds with no undo, unknown names and bad shapes", () => {
  for (const name of ["project_start", "youtube_pack", "toolbox_install", "message"]) {
    const errs = checkSecondConfig({ ...structuredClone(matrix), undoable: [name] });
    assert.equal(errs.length, 1, name);
    assert.match(errs[0], /has no undo/, name);
    assert.equal(placeAction(coverSpec({ undoable: [name] }, name)), placeAction(COVER[name]), name);
  }
  assert.match(checkSecondConfig({ ...structuredClone(matrix), undoable: ["teleport"] })[0], /isn't a card kind/);
  assert.match(checkSecondConfig({ ...structuredClone(matrix), undoable: [7] })[0], /isn't a card kind/);
  assert.match(checkSecondConfig({ ...structuredClone(matrix), undoable: "supply_forget" })[0], /isn't a list/);
  assert.deepEqual(checkSecondConfig({ undoable: "x", secondCheck: 5 }), ["undoable isn't a list", "secondCheck isn't an object"]);
  // Not listed: enforcing it is still refused (the test above), and COVER's toString is no kind.
  assert.equal(coverSpec(matrix, "toString"), undefined);
});

test("config: unknown kinds, bad values and bad shapes are refused", () => {
  assert.match(checkSecondConfig(withModes({ teleport: "shadow" }))[0], /isn't a card kind/);
  assert.match(checkSecondConfig(withModes({ job: "on" }))[0], /"shadow" or "enforced"/);
  const m = structuredClone(matrix);
  m.secondCheck.kinds = [...m.secondCheck.kinds, "message"];
  assert.match(checkSecondConfig(m)[0], /isn't a second-check kind/);
  const m2 = structuredClone(matrix);
  m2.secondCheck.shadow = { ...m2.secondCheck.shadow, message: false };
  assert.match(checkSecondConfig(m2)[0], /has no shadow check/);
  const m3 = structuredClone(matrix);
  m3.secondCheck.modes = ["job"];
  assert.match(checkSecondConfig(m3)[0], /isn't an object/);
  assert.deepEqual(checkSecondConfig({ version: 1 }), []);
  assert.deepEqual(checkSecondConfig({ version: 1, secondCheck: "x" }), ["secondCheck isn't an object"]);
  // The older kinds keep working: their shadow flags and today's kinds list pass.
  assert.deepEqual(SECOND_DEFAULTS.kinds.filter((k) => !matrix.secondCheck.kinds.includes(k)), []);
});

test("loader: a refused matrix loads as null (every call blocks) and says why once per reason", () => {
  const dir = mkdtempSync(join(tmpdir(), "jorah-guard-wide-load-"));
  const good = join(dir, "good.json");
  const bad = join(dir, "bad.json");
  writeFileSync(good, JSON.stringify(matrix));
  writeFileSync(bad, JSON.stringify(withModes({ message: "enforced" })));
  const warned = [];
  assert.ok(loadMatrix(good, (w) => warned.push(w)));
  assert.equal(warned.length, 0);
  assert.equal(loadMatrix(bad, (w) => warned.push(w)), null);
  assert.equal(warned.length, 1);
  assert.match(warned[0], /refused/);
  assert.match(warned[0], /a message to a person/);
  assert.equal(loadMatrix(join(dir, "none.json")), null);
});

test("loader: the plugin with a refused matrix blocks every call", async () => {
  const { default: p } = await import("../index.js");
  const dir = mkdtempSync(join(tmpdir(), "jorah-guard-wide-plug-"));
  const file = join(dir, "matrix.json");
  writeFileSync(file, JSON.stringify(withModes({ schedule: "enforced" })));
  const hooks = {};
  const warns = [];
  p.register({
    pluginConfig: { stateDir: dir, matrixFile: file, sitesDir: join(dir, "none"), sitesPrivateFile: join(dir, "none.json"), workspace: join(dir, "ws"), projectsFile: join(dir, "projects.json") },
    logger: { info: () => {}, warn: (w) => warns.push(w) },
    on: (name, fn) => { hooks[name] = fn; }, registerCommand: () => {}, registerTool: () => {}, runtime: {},
  });
  const r = await hooks.before_tool_call({ toolName: "read", params: { path: "a.txt" }, toolCallId: "c1" }, { ...ADAM, toolCallId: "c1" });
  assert.equal(r?.block, true);
  await hooks.before_tool_call({ toolName: "read", params: { path: "b.txt" }, toolCallId: "c2" }, { ...ADAM, toolCallId: "c2" });
  assert.equal(warns.filter((w) => /refused/.test(w)).length, 1, "the same reason is said once");
});

// ---- R6: the mode logic ------------------------------------------------------------------------

test("modes: a newly covered kind is shadow unless enforced and R2 allows it", () => {
  assert.equal(secondMode(matrix, "job"), "shadow");
  assert.equal(secondMode(withModes({ job: "enforced" }), "job"), "enforced");
  // A matrix the loader would refuse still never enforces.
  for (const name of ["supply_forget", "message", "project_run_now", "nothing"]) assert.equal(secondMode(withModes({ [name]: "enforced" }), name), "shadow", name);
});

test("modes: the older shadow kinds keep their flag; modes may override it", () => {
  for (const name of SHADOW_KINDS) assert.equal(secondMode(matrix, name), "shadow", name);
  const m = structuredClone(matrix);
  m.secondCheck.shadow = { ...m.secondCheck.shadow, memory: false };
  assert.equal(secondMode(m, "memory"), "enforced");
  m.secondCheck.modes = { ...m.secondCheck.modes, memory: "shadow" };
  assert.equal(secondMode(m, "memory"), "shadow");
  assert.equal(secondMode(withModes({ project_note: "enforced" }), "project_note"), "enforced");
});

test("cards: a job for another agent after outside text carries a shadow check; enforced, it goes to the check", () => {
  const { run, taint, state } = fresh();
  taint();
  const d = run("sessions_spawn", deep);
  assert.equal(d.verdict, "confirm");
  assert.deepEqual({ kind: d.second?.kind, shadow: d.second?.shadow, cover: d.second?.cover }, { kind: "job", shadow: "job", cover: "job" });
  assert.match(d.second.text, /tests are slow/);

  const e = fresh(withModes({ job: "enforced" }));
  e.taint();
  const d2 = e.run("sessions_spawn", deep);
  assert.equal(d2.verdict, "confirm");
  assert.equal(d2.second?.shadow, undefined);
  assert.equal(d2.second?.cover, "job");
  // eligible() lets an enforced covered kind through, but never a shadow one.
  const before = { cleanEligible: true, typedByOwner: true };
  const settings = { ...SECOND_DEFAULTS, enabled: true };
  assert.equal(eligible({ d: d2, before, settings, hasModel: true, typed: ["start deep on the arm tests"] }), true);
  assert.equal(eligible({ d, before, settings, hasModel: true, typed: ["start deep on the arm tests"] }), false);
  assert.ok(state);
});

test("cards: the background agent keeps its enforced check; a helper needs no card", () => {
  const { run, taint } = fresh();
  taint();
  const d = run("sessions_spawn", { agentId: "background", task: "summarise the logs" });
  assert.equal(d.second?.kind, "background job");
  assert.equal(d.second?.shadow, undefined);
  assert.equal(d.second?.cover, undefined);
  assert.equal(run("sessions_spawn", { agentId: "deep", task: "look into it" }).verdict, "allow");
});

test("cards: supply_forget is a shadow card even in a clean chat; project_start and youtube_pack after outside text", () => {
  const { run, taint } = fresh();
  const s = run("supply_forget", { key: "coffee" });
  assert.equal(s.verdict, "confirm");
  assert.equal(s.second?.shadow, "supply_forget");
  assert.equal(s.second?.kind, "record delete");
  taint();
  for (const tool of ["project_start", "youtube_pack"]) {
    const d = run(tool, { name: "arm" });
    assert.equal(d.verdict, "confirm", tool);
    assert.equal(d.second?.shadow, tool, tool);
  }
});

test("cards: R8 and kept cards carry no check; voice and careful mode never do", () => {
  const { run, taint, state } = fresh();
  taint();
  for (const [tool, params] of [["message", { target: "x", text: "hi" }], ["cron", { action: "add", job: { prompt: "x" } }],
    ["project_run_now", { project: "arm" }], ["project_set_level", { project: "arm", level: 2 }], ["toolbox_install", { name: "x" }],
    ["browser", { action: "type", text: "hello" }]]) {
    const d = run(tool, params);
    assert.notEqual(d.verdict, "allow", tool);
    assert.equal(d.second, undefined, tool);
  }
  assert.equal(run("sessions_spawn", deep, VOICE).second, undefined, "voice");
  state.setCareful?.(Date.now() + 3600000);
  if (state.careful()) assert.equal(run("sessions_spawn", deep).second, undefined, "careful");
});

test("second.js: a job in Jorah's own workspace or repo is refused before the model", () => {
  const settings = { ...SECOND_DEFAULTS, enabled: true };
  assert.match(refusal({ kind: "job", text: "fix the tests", cwd: WS, settings, workspace: WS, selfRepos: ["jorah"] }), /own workspace/);
  assert.match(refusal({ kind: "job", text: "fix the tests", cwd: "/home/jorah/work/jorah", settings, workspace: WS, selfRepos: ["jorah"] }), /own repo/);
  assert.equal(refusal({ kind: "job", text: "fix the tests", cwd: "/home/jorah/work/arm", settings, workspace: WS, selfRepos: ["jorah"] }), null);
});

// ---- /jorah-today ------------------------------------------------------------------------------

const NOW = Date.parse("2026-12-02T15:00:00Z");
const T = "2026-12-02T10:00:00.000Z";
const tail = (rows) => ({ text: rows.map((r) => JSON.stringify({ t: T, ...r })).join("\n") });
const confirm = (cardId, tool = "sessions_spawn", extra = {}) => ({ verdict: "confirm", tool, cardId, agent: "main", ...extra });
const outcome = (cardId, o) => ({ kind: "outcome", verdict: "outcome", cardId, outcome: o });
const shadow = (cardId, wouldPass, extra = {}) => ({ kind: "shadow", verdict: "shadow", cardId, shadow: "job", wouldPass, ...extra });

test("today: cards shown, outcomes, would-skip and agreement", () => {
  const text = summarizeDay(tail([
    confirm("a", "sessions_spawn", { shadow: "job" }), shadow("a", true), outcome("a", "approved"),
    confirm("b", "sessions_spawn", { shadow: "job" }), shadow("b", true), outcome("b", "denied"),
    confirm("c", "sessions_spawn", { shadow: "job" }), shadow("c", false), outcome("c", "denied"),
    confirm("d", "supply_forget", { shadow: "supply_forget" }), shadow("d", null, { shadow: "supply_forget", skipped: "no model" }), outcome("d", "expired"),
    confirm("e", "message"),
  ]), { matrix, now: NOW });
  assert.match(text, /Cards shown: 5 /);
  assert.match(text, /Card outcomes: declined 2, approved 1, expired 1, no outcome logged 1\./);
  assert.match(text, /Second check in shadow: 3 checked, 1 not run \(no model 1\)\./);
  assert.match(text, /- cards it would have skipped: 2 \(job 2\)/);
  assert.match(text, /- agreement with Adam: 2 of 3 \(would pass, Adam declined 1\)/);
  assert.match(text, /Pushes without a card: unknown \(no push log configured\)\./);
});

test("today: no answered card means agreement unknown, never 0", () => {
  const lines = cardLines([confirm("a", "sessions_spawn", { shadow: "job" })], { outcomes: new Map([["a", "expired"]]), shadows: new Map([["a", shadow("a", true)]]) });
  assert.ok(lines.includes("- agreement with Adam: unknown (no checked card has Adam's answer yet)"), lines.join("\n"));
  const none = cardLines([confirm("a", "sessions_spawn", { shadow: "job" })], {});
  assert.ok(none.some((l) => /1 with no verdict logged/.test(l)), none.join("\n"));
  assert.ok(none.includes("- cards it would have skipped: unknown (no check ran)"), none.join("\n"));
  assert.deepEqual(cardLines([], {}), []);
  assert.ok(cardLines([confirm("x", "message")], {}).includes("Second check in shadow: no card today carried one."));
});

test("today: the cardless-push log is read only if there, and counts only today's cardless rows", () => {
  const today = "2026-12-02";
  assert.equal(pushLine(undefined, { today }), "Pushes without a card: unknown (no push log configured).");
  assert.equal(pushLine({ missing: true }, { today }), "Pushes without a card: unknown (no push log yet).");
  // The shape jorah-github really writes (private-push.js cardlessRecord).
  const rec = (at, kind) => cardlessRecord({ kind, repo: "AdamHikl/arm", branch: "jorah/fix", project: "arm", head: "a".repeat(40), base: "b".repeat(40), files: ["x"], pr: kind === "pr" ? { number: 3, url: "https://github.com/AdamHikl/arm/pull/3" } : null, at: new Date(at) });
  const rows = [rec("2026-12-02T09:00:00Z", "push"), rec("2026-12-02T11:00:00Z", "pr"), rec("2026-12-02T12:00:00Z", "push"), rec("2026-12-01T09:00:00Z", "push"),
    { at: "2026-12-02T12:30:00Z", by: "Adam's card" }];
  const text = `${rows.map((r) => JSON.stringify(r)).join("\n")}\nnot json\n`;
  assert.equal(pushLine({ text }, { today }), "Pushes without a card: 3 (2 pushes; 1 pull request; 2 lines unreadable).");
  assert.equal(pushLine({ text: "" }, { today }), "Pushes without a card: 0.");
  // A missing file through the plugin's own reader.
  const dir = mkdtempSync(join(tmpdir(), "jorah-guard-wide-push-"));
  assert.equal(existsSync(join(dir, "pushes.jsonl")), false);
  assert.match(summarizeDay(tail([]), { matrix, now: NOW, pushes: { missing: true } }), /unknown \(no push log yet\)/);
});

// ---- Through the plugin: the shadow row, the outcome row and /jorah-today ---------------------

test("plugin: a job card for another agent logs shown, the shadow verdict and Adam's answer, and /jorah-today joins them", async () => {
  const { default: p } = await import("../index.js");
  const dir = mkdtempSync(join(tmpdir(), "jorah-guard-wide-full-"));
  const hooks = {};
  const commands = {};
  p.register({
    pluginConfig: { stateDir: dir, matrixFile, sitesDir: join(dir, "none"), sitesPrivateFile: join(dir, "none.json"), workspace: join(dir, "ws"), projectsFile: join(dir, "projects.json"), cardlessPushLog: join(dir, "pushes.jsonl") },
    logger: { info: () => {}, warn: () => {} },
    on: (name, fn) => { hooks[name] = fn; },
    registerCommand: (def) => { commands[def.name] = def; },
    registerTool: () => {},
    runtime: { llm: { complete: async () => ({ text: JSON.stringify({ verdict: "pass", reason: "Adam asked", quotes: ["start deep on the arm tests"] }), stopReason: "stop", model: "test-model" }) } },
  });
  const ctx = { ...ADAM, runId: "r1", trigger: "user" };
  await hooks.before_agent_run({ prompt: "start deep on the arm tests" }, ctx);
  await hooks.before_tool_call({ toolName: "calendar_read", params: {}, toolCallId: "c1" }, { ...ctx, toolCallId: "c1" });
  const r = await hooks.before_tool_call({ toolName: "sessions_spawn", params: { agentId: "coder", task: "start deep on the arm tests" }, toolCallId: "c2" }, { ...ctx, toolCallId: "c2" });
  assert.ok(r?.requireApproval, "shadow mode still shows the card");
  await new Promise((res) => setTimeout(res, 30));
  r.requireApproval.onResolution("deny");
  const rows = readFileSync(join(dir, "decisions.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l));
  const shown = rows.find((e) => e.verdict === "confirm" && e.tool === "sessions_spawn");
  assert.ok(shown?.cardId);
  const sh = rows.find((e) => e.kind === "shadow");
  assert.deepEqual({ cardId: sh.cardId, cover: sh.cover, wouldPass: sh.wouldPass }, { cardId: shown.cardId, cover: "job", wouldPass: true });
  const out = rows.find((e) => e.kind === "outcome");
  assert.deepEqual({ cardId: out.cardId, outcome: out.outcome }, { cardId: shown.cardId, outcome: "denied" });
  const today = await commands["jorah-today"].handler({ senderIsOwner: true });
  assert.match(today.text, /Card outcomes: declined 1\./);
  assert.match(today.text, /cards it would have skipped: 1 \(job 1\)/);
  assert.match(today.text, /agreement with Adam: 0 of 1 \(would pass, Adam declined 1\)/);
  assert.match(today.text, /Pushes without a card: unknown \(no push log yet\)\./);
});
