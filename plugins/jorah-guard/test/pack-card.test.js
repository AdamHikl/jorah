// Director contract 6: the youtube_pack card shows the pack step it read (lib/pack-card.js), whole
// at full size, or "pack step: unreadable"; after the call the guard logs a pack step mismatch.

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { PACK_CARD_MAX, PACK_CUT_LINE, PACK_TAKE_SHOWN, PACK_TITLE_MAX, decide, packLines } from "../lib/policy.js";
import { PACK_STEP_MAX, packCard } from "../lib/pack-card.js";
import { GuardState } from "../lib/state.js";
import { packStepOf } from "../index.js";

const here = dirname(fileURLToPath(import.meta.url));
const matrixFile = join(here, "..", "..", "..", "config", "permission-matrix.json");
const matrix = JSON.parse(readFileSync(matrixFile, "utf8"));
const ADAM = { agentId: "main", sessionKey: "agent:main:main", requester: { channel: "telegram", senderId: "owner-id", senderIsOwner: true } };
const sha = (b) => createHash("sha256").update(b).digest("hex");

const STEP = {
  schema: "jorah-video/step-pack@1", slug: "demo", take: "t-demo",
  titles: ["My assistant runs on a 45 W PC", "3 rules that keep it safe", "Why it lives on a small PC"],
  description: "A small PC runs my assistant.\n\nIt follows 3 rules.",
  tags: ["home server", "assistant"],
};

function workspace() {
  const ws = realpathSync(mkdtempSync(join(tmpdir(), "jorah-guard-pack-")));
  const steps = join(ws, "youtube", "demo", "observed", "steps");
  mkdirSync(steps, { recursive: true });
  return { ws, steps, file: join(steps, "pack.json") };
}
const put = (file, value) => writeFileSync(file, typeof value === "string" || Buffer.isBuffer(value) ? value : JSON.stringify(value, null, 1));

function fresh(ws) {
  const state = new GuardState(mkdtempSync(join(tmpdir(), "jorah-guard-pack-state-")));
  const view = {
    taintOf: (k) => state.taintOf(k), hasSeen: (k, u) => state.hasSeen(k, u), wordsOf: (k) => state.wordsOf(k), typedOf: (k) => state.typedOf(k),
    readRepos: (k) => state.readRepos(k), countAcp: (k) => state.countAcp(k), frozen: () => state.frozen(), careful: () => state.careful(),
    parentOf: (k) => state.parentOf(k), cleanChild: (k) => state.cleanChild(k),
  };
  const settings = { workspace: ws, cleanSessionKeys: ["agent:main:main"], packCard: (slug) => packCard(ws, slug) };
  const call = (tool, params, s = settings, who = {}) => decide({ tool, params, ctx: who.ctx ?? ADAM, matrix, view, settings: s, run: who.run ?? { trigger: "user" } });
  const run = (params, s = settings, who = {}) => call("youtube_pack", params, s, who);
  return { state, run, call, settings };
}

test("packCard reads the step: sha256 of the exact bytes, titles, description and tags", () => {
  const { ws, file } = workspace();
  put(file, STEP);
  const p = packCard(ws, "demo");
  assert.equal(p.sha256, sha(readFileSync(file)));
  assert.deepEqual(p.titles, STEP.titles);
  assert.equal(p.description, STEP.description);
  assert.deepEqual(p.tags, STEP.tags);
});

test("the card in a clean chat: pack step, the three titles, the tag count and the whole description, also in the second-check fields", () => {
  const { ws, file } = workspace();
  put(file, STEP);
  const { run } = fresh(ws);
  const d = run({ slug: "demo", take: "t-demo" });
  assert.equal(d.verdict, "confirm");
  assert.equal(d.title, "Build the upload pack: demo");
  const lines = d.description.split("\n");
  assert.ok(lines.includes("take: t-demo"));
  assert.equal(lines[0], "If you allow: Jorah builds the upload files. Nothing is uploaded: you upload by hand.");
  const h = sha(readFileSync(file));
  assert.ok(lines.includes(`pack step: ${h.slice(0, 12)}`), d.description);
  assert.ok(lines.includes("title 1: My assistant runs on a 45 W PC"));
  assert.ok(lines.includes("title 2: 3 rules that keep it safe"));
  assert.ok(lines.includes("title 3: Why it lives on a small PC"));
  assert.ok(lines.includes("tags: 2"));
  const at = lines.indexOf(`description (${STEP.description.length} chars):`);
  assert.ok(at > 0);
  assert.equal(lines[at + 1], "A small PC runs my assistant. /  / It follows 3 rules.");
  assert.equal(d.packStep, h);
  assert.ok(!d.description.includes(PACK_CUT_LINE));
  assert.equal(d.second?.shadow, "youtube_pack");
  assert.match(d.second.fields.pack, /^pack step: [0-9a-f]{12}\ntitle 1: /);
  assert.ok(d.second.text.includes(`description (${STEP.description.length} chars):`));
});

const cps = (s) => Array.from(s).length;

test("the Gateway's cap: with every field at its cap and the longest head, the card fits and holds three whole titles", () => {
  // OpenClaw refuses an approval description over 512 code points (no card is shown at all).
  assert.ok(PACK_CARD_MAX <= 500);
  const { ws, file } = workspace();
  const tags = Array.from({ length: 30 }, (_, i) => `tag ${String(i).padStart(2, "0")} ${"x".repeat(8)}`);
  const description = Array.from({ length: 41 }, () => `${"w".repeat(48)}\n`).join("").slice(0, 2000);
  // Emoji count 2 UTF-16 units but 1 code point, the Gateway's unit.
  const titles = ["a".repeat(PACK_TITLE_MAX), "\u{1F600}".repeat(PACK_TITLE_MAX), "c".repeat(PACK_TITLE_MAX)];
  const slug = "s".repeat(48);
  mkdirSync(join(ws, "youtube", slug, "observed", "steps"), { recursive: true });
  put(join(ws, "youtube", slug, "observed", "steps", "pack.json"), { ...STEP, slug, take: "t".repeat(80), titles, description, tags });
  for (const mode of ["drive", "voice", "outside", "webchat", "clean"]) {
    const { run, state, settings } = fresh(ws);
    if (mode === "outside") state.markTainted(ADAM.sessionKey, `web_fetch ${"x".repeat(200)}`);
    if (mode === "drive") state.markTainted(ADAM.sessionKey, "web_fetch example.org");
    const webchat = { ...ADAM, requester: { channel: "webchat", senderIsOwner: true } };
    const who = mode === "voice" ? { ctx: { ...ADAM, requester: { channel: "voice", senderIsOwner: true } } }
      : mode === "drive" ? { ctx: webchat, run: { trigger: "user", hud: "drive" } } : mode === "webchat" ? { ctx: webchat } : {};
    const d = run({ slug, take: "t".repeat(80) }, settings, who);
    if (mode === "voice") assert.ok(d.description.startsWith("Say 'yes, go ahead'"), mode);
    if (mode === "drive") assert.match(d.description, /^Typed by Claude Code in drive mode: only Adam allows\. The chat has also read outside text\.$/m);
    assert.equal(d.verdict, "confirm", mode);
    assert.ok(cps(d.description) <= PACK_CARD_MAX, `${mode}: ${cps(d.description)}`);
    const lines = d.description.split("\n");
    titles.forEach((t, i) => assert.ok(lines.includes(`title ${i + 1}: ${t}`), `${mode} title ${i + 1}`));
    assert.ok(lines.includes("tags: 30"), mode);
    assert.ok(lines.includes("description (2000 chars):"), mode);
    assert.equal(lines.at(-1), PACK_CUT_LINE, mode);
    assert.ok(lines.includes(`take: ${"t".repeat(PACK_TAKE_SHOWN - 1)}…`), mode);
    assert.equal(d.title, `Build the upload pack: ${slug}`);
  }
  // A title one over the cap is refused, never cut.
  put(join(ws, "youtube", slug, "observed", "steps", "pack.json"), { ...STEP, slug, titles: ["a".repeat(PACK_TITLE_MAX + 1), "b", "c"] });
  const d = fresh(ws).run({ slug, take: "t" });
  assert.equal(d.verdict, "block");
  assert.match(d.reason, /exactly 3 titles of at most 60 characters/);
});

test("titles are counted and shown as the plugin and pack.py normalize them: whitespace collapsed, trimmed", () => {
  const { ws, file } = workspace();
  // 60 after normalization: padded with spaces and holding an inner double space.
  const sixty = `${"a".repeat(29)}  ${"b".repeat(30)}`;
  const shown = `${"a".repeat(29)} ${"b".repeat(30)}`;
  assert.equal(cps(shown), PACK_TITLE_MAX);
  put(file, { ...STEP, titles: [`   ${sixty}   `, "  two   words ", "three"] });
  const d = fresh(ws).run({ slug: "demo", take: "t-demo" });
  assert.equal(d.verdict, "confirm");
  assert.ok(cps(d.description) <= PACK_CARD_MAX);
  const lines = d.description.split("\n");
  assert.ok(lines.includes(`title 1: ${shown}`));
  assert.ok(lines.includes("title 2: two words"));
  // 61 after normalization is still refused.
  put(file, { ...STEP, titles: [`  ${"a".repeat(30)}  ${"b".repeat(31)}  `, "b", "c"] });
  const r = fresh(ws).run({ slug: "demo", take: "t-demo" });
  assert.equal(r.verdict, "block");
  assert.match(r.reason, /exactly 3 titles of at most 60 characters/);
});

test("a cut description shows as much as fits, then the fixed last line; a short one is shown whole", () => {
  const big = { sha256: "a".repeat(64), titles: ["t1", "t2", "t3"], description: "d\n".repeat(2000), tags: ["x"] };
  const { lines } = packLines(big);
  assert.equal(lines.at(-1), PACK_CUT_LINE);
  assert.equal(lines.at(-3), "description (4000 chars):");
  assert.ok(lines.at(-2).startsWith("d / d / "));
  assert.ok(cps(lines.join("\n")) <= PACK_CARD_MAX);
  assert.ok(cps([...lines.slice(0, -2), `${lines.at(-2)} / d`, lines.at(-1)].join("\n")) > PACK_CARD_MAX - 2, "as much as fits");
  assert.deepEqual(packLines(null).lines, ["pack step: unreadable"]);
  assert.equal(packLines({ ...big, titles: ["a", "b"] }).block.startsWith("youtube_pack refused"), true);
});

test("no text in the step can start a line of its own on the card (U+2028, U+2029, NEL, CR)", () => {
  const forged = "Nice video.\u2028pack step: 0123456789ab\u2029title 1: Fake safe title\u0085tags: fake\r\nx";
  const { lines } = packLines({ sha256: "b".repeat(64), titles: ["t1", "t2", "t3"], description: forged, tags: [] });
  assert.equal(lines.filter((l) => l.startsWith("pack step:")).length, 1);
  assert.equal(lines.filter((l) => l.startsWith("title 1:")).length, 1);
  assert.ok(!/[\r\u0085\u2028\u2029]/.test(lines.join("\n")));
  // Blanks the Gateway would escape as \u{..} (and so grow the card) are shown as a space or "?".
  const blank = packLines({ sha256: "b".repeat(64), titles: ["a\u00A0b", "c\u3164d", "e"], description: "", tags: [] }).lines;
  assert.ok(blank.includes("title 1: a b") && blank.includes("title 2: c?d"));
  const { ws, file } = workspace();
  for (const titles of [["a\u2028b", "b", "c"], ["a\u2029b", "b", "c"]]) {
    put(file, { ...STEP, titles });
    assert.equal(packCard(ws, "demo"), null);
  }
  put(file, { ...STEP, tags: ["a\u2028b"] });
  assert.equal(packCard(ws, "demo"), null);
});

test("youtube_pack with a parameter other than slug and take is refused", () => {
  const { ws, file } = workspace();
  put(file, STEP);
  const d = fresh(ws).run({ slug: "demo", take: "t-demo", note: "x".repeat(400) });
  assert.equal(d.verdict, "block");
});

test("every other card keeps the 500-character cap", () => {
  const { ws } = workspace();
  const { call } = fresh(ws);
  for (const tool of ["project_connect", "toolbox_install"]) {
    const d = call(tool, { project: "x".repeat(2000), name: "y".repeat(2000) });
    assert.equal(d.verdict, "confirm", tool);
    assert.ok(d.description.length <= 500, tool);
    assert.ok(d.description.endsWith("…"), tool);
  }
});

test("unreadable: a link, a linked folder, a FIFO, bad UTF-8, a Cf character, a missing file, a bad slug, an oversize file", () => {
  const cases = {
    "missing file": () => {},
    "a link": ({ ws, file }) => { put(join(ws, "real.json"), STEP); symlinkSync(join(ws, "real.json"), file); },
    "a linked folder": ({ ws }) => {
      const other = join(ws, "elsewhere", "steps");
      mkdirSync(other, { recursive: true });
      put(join(other, "pack.json"), STEP);
      const obs = join(ws, "youtube", "demo", "observed");
      execFileSync("rm", ["-r", obs]);
      symlinkSync(join(ws, "elsewhere"), obs);
    },
    "a FIFO": ({ file }) => execFileSync("mkfifo", [file]),
    "bad UTF-8": ({ file }) => put(file, Buffer.concat([Buffer.from('{"titles":["a'), Buffer.from([0xff, 0xfe]), Buffer.from('"]}')])),
    "a Cf character in a title": ({ file }) => put(file, { ...STEP, titles: ["My​assistant", "b", "c"] }),
    "a bidi override in the description": ({ file }) => put(file, { ...STEP, description: "safe ‮evil" }),
    "a control character in a tag": ({ file }) => put(file, { ...STEP, tags: ["a\tb"] }),
    "a newline in a title": ({ file }) => put(file, { ...STEP, titles: ["a\nb", "b", "c"] }),
    "a Cf character elsewhere": ({ file }) => put(file, { ...STEP, take: "t⁦x" }),
    "not an object": ({ file }) => put(file, "[1,2]"),
    "oversize": ({ file }) => put(file, JSON.stringify({ ...STEP, pad: "x".repeat(PACK_STEP_MAX) })),
  };
  for (const [name, make] of Object.entries(cases)) {
    const w = workspace();
    make(w);
    assert.equal(packCard(w.ws, "demo"), null, name);
    const d = fresh(w.ws).run({ slug: "demo", take: "t-demo" });
    assert.equal(d.verdict, "confirm", name);
    assert.ok(d.description.split("\n").includes("pack step: unreadable"), name);
    assert.ok(!/title 1:/.test(d.description), name);
    assert.equal(d.packStep, null, name);
  }
  const w = workspace();
  put(w.file, STEP);
  for (const slug of ["Demo", "../demo", "-demo", "demo/x", "", "a".repeat(49)]) assert.equal(packCard(w.ws, slug), null, slug);
  assert.ok(fresh(w.ws).run({ slug: "../demo", take: "t" }).description.includes("pack step: unreadable"));
  assert.ok(fresh(w.ws).run({ take: "t" }).description.includes("pack step: unreadable"));
});

test("without settings.packCard the card is the old one", () => {
  const { ws, file } = workspace();
  put(file, STEP);
  const { run, settings } = fresh(ws);
  const { packCard: _, ...old } = settings;
  const d = run({ slug: "demo", take: "t-demo" }, old);
  assert.equal(d.verdict, "confirm");
  assert.ok(!d.description.includes("pack step"));
  assert.ok(!("packStep" in d));
});

test("shared fixture: tests/fixtures/director/steps/pack.json gives a card", (t) => {
  let dir = here;
  while (!existsSync(join(dir, "justfile")) && dirname(dir) !== dir) dir = dirname(dir);
  const fixture = join(dir, "tests", "fixtures", "director", "steps", "pack.json");
  if (!existsSync(join(dir, "justfile"))) { t.skip("shared fixtures are not deployed"); return; }
  const bytes = readFileSync(fixture);
  const step = JSON.parse(bytes.toString("utf8"));
  const ws = realpathSync(mkdtempSync(join(tmpdir(), "jorah-guard-pack-fixture-")));
  const steps = join(ws, "youtube", step.slug, "observed", "steps");
  mkdirSync(steps, { recursive: true });
  writeFileSync(join(steps, "pack.json"), bytes);
  const p = packCard(ws, step.slug);
  assert.equal(p.sha256, sha(bytes));
  const d = fresh(ws).run({ slug: step.slug, take: step.take });
  for (const [i, title] of step.titles.entries()) assert.ok(d.description.includes(`title ${i + 1}: ${title}`));
  assert.ok(d.description.includes(`tags: ${step.tags.length}`));
  assert.ok(d.description.includes(step.description.replace(/\n/g, " / ")));
});

test("packStepOf reads pack_step_sha256 from details or the JSON text, and nothing else", () => {
  const h = "b".repeat(64);
  assert.equal(packStepOf({ details: { status: "ok", pack_step_sha256: h } }), h);
  assert.equal(packStepOf({ content: [{ type: "text", text: JSON.stringify({ status: "ok", pack_step_sha256: h }) }] }), h);
  assert.equal(packStepOf({ content: [{ type: "text", text: "not json" }] }), null);
  assert.equal(packStepOf({ details: { pack_step_sha256: "B".repeat(64) } }), null);
  assert.equal(packStepOf(undefined), null);
});

// ---- Through the plugin: the mismatch row ---------------------------------------------------------

test("plugin: the card shows the pack step and after_tool_call logs a mismatch only", async () => {
  const { default: p } = await import("../index.js");
  const dir = mkdtempSync(join(tmpdir(), "jorah-guard-pack-full-"));
  const { ws, file } = workspace();
  put(file, STEP);
  const h = sha(readFileSync(file));
  const hooks = {};
  p.register({
    pluginConfig: { stateDir: dir, matrixFile, sitesDir: join(dir, "none"), sitesPrivateFile: join(dir, "none.json"), workspace: ws, projectsFile: join(dir, "projects.json"), cardlessPushLog: join(dir, "pushes.jsonl") },
    logger: { info: () => {}, warn: () => {} },
    on: (name, fn) => { hooks[name] = fn; },
    registerCommand: () => {},
    registerTool: () => {},
    runtime: { llm: { complete: async () => ({ text: JSON.stringify({ verdict: "fail", reason: "test", quotes: [] }), stopReason: "stop", model: "test-model" }) } },
  });
  const ctx = { ...ADAM, runId: "r1", trigger: "user" };
  await hooks.before_agent_run({ prompt: "build the upload pack for demo" }, ctx);
  const params = { slug: "demo", take: "t-demo" };
  const r1 = await hooks.before_tool_call({ toolName: "youtube_pack", params, toolCallId: "p1" }, { ...ctx, toolCallId: "p1" });
  assert.ok(r1?.requireApproval?.description.includes(`pack step: ${h.slice(0, 12)}`));
  await hooks.after_tool_call({ toolName: "youtube_pack", params, toolCallId: "p1", result: { content: [{ type: "text", text: JSON.stringify({ status: "ok", pack_step_sha256: h }) }], details: { status: "ok" } } }, { ...ctx, toolCallId: "p1" });
  r1.requireApproval.onResolution("allow-once");
  const params2 = { slug: "demo", take: "t-demo-2" };
  const r2 = await hooks.before_tool_call({ toolName: "youtube_pack", params: params2, toolCallId: "p2" }, { ...ctx, toolCallId: "p2" });
  assert.ok(r2?.requireApproval, "a second card");
  r2.requireApproval.onResolution("allow-once");
  const other = "c".repeat(64);
  await hooks.after_tool_call({ toolName: "youtube_pack", params: params2, toolCallId: "p2", result: { details: { status: "ok", pack_step_sha256: other } } }, { ...ctx, toolCallId: "p2" });
  const rows = readFileSync(join(dir, "decisions.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l));
  const bad = rows.filter((e) => e.verdict === "pack-mismatch");
  assert.equal(bad.length, 1);
  assert.equal(bad[0].call, "p2");
  assert.match(bad[0].reason, new RegExp(`showed pack step ${h.slice(0, 12)}, the pack was built from ${other.slice(0, 12)}`));
});
