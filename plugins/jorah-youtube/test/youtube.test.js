// jorah-youtube: the CLI only ever runs with the token path and checked flags, nothing it says
// passes unshaped, unknown numbers stay null, and failures say so. The reads run against a stand-in
// CLI; the pack runs the real Python CLI (it needs no Google libraries), so the leak-gate refusal is
// tested end to end.

import { test } from "node:test";
import assert from "node:assert/strict";
import { chmodSync, copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import plugin, { videoArgs } from "../index.js";
import * as shape from "../lib/shape.js";
import { loadSchema, validate } from "../../jorah-phone/lib/schema.js";

const here = dirname(fileURLToPath(import.meta.url));
const ROOT = join(here, "..", "..", "..");
const RESULT = loadSchema(join(ROOT, "packages", "contracts", "youtube"), "result");
const REAL_CLI = join(ROOT, "services", "jorah-youtube", "bin", "jorah-youtube");
const VID = "dQw4w9WgXcQ";

const VIDEO = { id: VID, title: "Jorah reads my calendar", published: "2026-11-20T16:00:00Z", privacy: "public", scheduled: null, duration_s: 492, views: 800, likes: null, comments: 12 };
const ANSWERS = {
  channel: { v: 1, status: "ok", channel: { id: "UC0123", title: "Adam builds Jorah", handle: "@adambuilds", created: "2026-10-01T10:00:00Z", subscribers: 56, subscribers_hidden: false, views: 1234, videos: 3 } },
  videos: { v: 1, status: "ok", count: 2, videos: [VIDEO, { ...VIDEO, id: "bad", title: "x" }, { ...VIDEO, id: "aaaaaaaaaaa", views: -5, likes: "30", title: "a‮b" }] },
  analytics: { v: 1, status: "ok", video: VIDEO, range: { start: "2026-11-20", end: "2026-11-28" },
    metrics: { views: 800, watch_minutes: 3080.5, avg_view_duration_s: 231, avg_percentage_viewed: 46.9, subscribers_gained: null, impressions: null, impressions_ctr: null, invented: 5 },
    traffic_sources: [{ source: "YT_SEARCH", views: 300, watch_minutes: 1200 }, { source: "<script>", views: 1, watch_minutes: 1 }],
    unknown: ["subscribers_gained", "impressions", "impressions_ctr"], notes: ["Impressions and click-through rate are unknown."], extra: "dropped" },
  retention: { v: 1, status: "ok", video: VIDEO, range: { start: "2026-11-20", end: "2026-11-28" }, count: 2,
    points: [{ at: 0.01, at_s: 5, watch_ratio: 1, relative: 0.55 }, { at: 3, at_s: 1, watch_ratio: 1, relative: 1 }], notes: [] },
  report: { v: 1, status: "ok", text: "**Jorah reads my calendar**, 48h report\n- Views 420 (channel median unknown)\u202e\n\n- Lost 34% in cold open (0:00-0:25).",
    report: { v: 1, video_id: VID, milestone: "48h", window: { start: "2026-11-20", end: "2026-11-22" }, partial: false, built_on: "2026-11-26",
      video: VIDEO, title_and_thumbnail: { title_history: [{ title: "Jorah reads my calendar", first_seen: "2026-11-21" }], thumbnail_url: null },
      metrics: { views: 420, watch_minutes: 1610, avg_view_duration_s: 230, avg_percentage_viewed: 46.7, subscribers_gained: -3, invented: 1 },
      retention: { status: "ok", at_30s: 0.61, at_half: 0.3, at_end: 7, segments_status: "ok", biggest_drops: ["seg01", "seg02"],
        segments: [{ id: "seg01", beat: "cold open", start_s: 0, end_s: 25, lost: 0.34, reason: "private" }, { id: "seg02", beat: "demo", start_s: 25, end_s: 200, lost: -0.02 }] },
      traffic: { status: "ok", sources: [{ source: "SUBSCRIBER", views: 210, share: 0.5 }, { source: "<b>", views: 1, share: 2 }] },
      baseline: { views: { this: 420, channel_median: null, videos_in_median: 0, ratio: null } },
      unknown: ["impressions", "impressions_ctr", "Not A Key"], notes: ["x"] } },
  growth: { v: 1, status: "ok", text: "**Growth notes, 2026-11**",
    notes: { v: 1, month: "2026-11", videos_considered: 2, videos_this_month: 1,
      findings: [{ text: "\"Jorah\" at 28d: 500 views.", tag: "[verified: channel data]" }, { text: "Made up.", tag: "[verified: blog.example]" }],
      docs: [{ text: "Judge CTR after many impressions.", tag: "[verified: https://support.google.com/youtube/answer/7628154]" }],
      inferences: [], try_next: [{ text: "a", tag: "[inference]" }, { text: "b", tag: "[inference] from [verified: https://support.google.com/youtube/answer/12340300]" }, { text: "c", tag: "[inference]" }, { text: "d", tag: "[inference]" }],
      unknown: ["impressions and click-through rate"] } },
};

/** A stand-in CLI that logs how it was run and answers from fixtures, or fails in a given way. */
function fakeCli(mode = "ok") {
  const dir = mkdtempSync(join(tmpdir(), "jorah-youtube-"));
  const log = join(dir, "calls.jsonl");
  const bin = join(dir, "jorah-youtube");
  writeFileSync(bin, `#!${process.execPath}
const fs = require("node:fs");
const argv = process.argv.slice(2);
fs.appendFileSync(${JSON.stringify(log)}, JSON.stringify({ argv, env: Object.keys(process.env).sort() }) + "\\n");
const mode = ${JSON.stringify(mode)};
if (mode === "signed_out") { process.stdout.write(JSON.stringify({ v: 1, status: "signed_out", reason: "the YouTube sign-in needs renewing" }) + "\\n"); process.exit(1); }
if (mode === "garbage") { process.stdout.write("Traceback: token ya29.SECRET"); process.exit(1); }
if (mode === "shape") { process.stdout.write(JSON.stringify({ status: "great" })); process.exit(0); }
if (mode === "slow") { setTimeout(() => process.exit(0), 20000); return; }
const answers = ${JSON.stringify(ANSWERS)};
const out = answers[argv.slice(2).find((a) => !a.startsWith("--") && answers[a])];
if (!out) { process.exit(2); }
process.stdout.write("noise line\\n" + JSON.stringify(out) + "\\n");
`);
  chmodSync(bin, 0o755);
  return { bin, dir, calls: () => (existsSync(log) ? readFileSync(log, "utf8").trim().split("\n").map((l) => JSON.parse(l)) : []) };
}

function load(cfg) {
  const factories = {};
  const logs = [];
  plugin.register({
    pluginConfig: cfg,
    logger: { info: (l) => logs.push(l), warn: (l) => logs.push(l) },
    registerTool: (factory, opts) => { factories[opts.name] = factory; },
  });
  const raw = async (name, params = {}) => JSON.parse((await factories[name]({ messageChannel: "webchat" }).execute("c1", params)).content[0].text);
  const run = async (name, params = {}) => validate(RESULT, await raw(name, params));
  return { run, raw, logs, tool: (name) => factories[name]({ messageChannel: "webchat" }), names: Object.keys(factories).sort() };
}

const withFake = (mode, extra = {}) => {
  const cli = fakeCli(mode);
  return { cli, ...load({ cliPath: cli.bin, tokenFile: join(cli.dir, "token.json"), home: cli.dir, timeoutMs: 5000, ...extra }) };
};

test("the seven tools, and the guard knows every one of them", () => {
  const { names } = withFake("ok");
  assert.deepEqual(names, ["youtube_channel", "youtube_growth_notes", "youtube_pack", "youtube_report", "youtube_retention", "youtube_video_stats", "youtube_videos"]);
  const matrix = JSON.parse(readFileSync(join(ROOT, "config", "permission-matrix.json"), "utf8"));
  for (const t of ["youtube_channel", "youtube_videos", "youtube_video_stats", "youtube_retention", "youtube_report", "youtube_growth_notes"]) assert.ok(matrix.taintRead.includes(t), t);
  assert.ok(matrix.confirmAlways.includes("youtube_pack"));
  assert.ok(!matrix.localWrite.includes("youtube_pack"));
  assert.equal(matrix.cardTitles.youtube_pack, "Build the upload pack");
  const manifest = JSON.parse(readFileSync(join(here, "..", "openclaw.plugin.json"), "utf8"));
  assert.deepEqual([...manifest.contracts.tools].sort(), names);
});

test("channel: the token path first, a bare environment, fixed fields", async () => {
  const { cli, run } = withFake("ok");
  const r = await run("youtube_channel");
  assert.equal(r.status, "ok");
  assert.equal(r.channel.subscribers, 56);
  const call = cli.calls()[0];
  assert.deepEqual(call.argv, ["--token", join(cli.dir, "token.json"), "channel"]);
  assert.deepEqual(call.env.filter((k) => !["__CF_USER_TEXT_ENCODING"].includes(k)), ["HOME", "LANG", "PATH"]);
});

test("videos: bad ids dropped, negative or string counts unknown, max capped", async () => {
  const { cli, run } = withFake("ok");
  const r = await run("youtube_videos", { max: 400 });
  assert.equal(r.count, 2);
  const [, second] = r.videos;
  assert.equal(second.views, null);
  assert.equal(second.likes, null);
  assert.equal(second.title, "ab");
  assert.deepEqual(cli.calls()[0].argv.slice(2), ["videos", "--max", "25"]);
});

test("video stats: unknowns stay null and are listed, unknown fields and labels never pass", async () => {
  const { cli, run } = withFake("ok");
  const r = await run("youtube_video_stats", {});
  assert.deepEqual(cli.calls()[0].argv.slice(2), ["analytics", "--video", "latest"]);
  assert.equal(r.metrics.views, 800);
  assert.equal(r.metrics.subscribers_gained, null);
  assert.equal(r.metrics.impressions, null);
  assert.equal(r.metrics.impressions_ctr, null);
  assert.ok(!("invented" in r.metrics) && !("extra" in r));
  assert.deepEqual(r.unknown.sort(), ["impressions", "impressions_ctr", "subscribers_gained"]);
  assert.deepEqual(r.traffic_sources.map((s) => s.source), ["YT_SEARCH", "OTHER_UNLISTED"]);
  assert.match(r.note, /unknown/);
});

test("per-video flags: only checked values reach the CLI", async () => {
  assert.deepEqual(videoArgs("analytics", { video: VID, start: "2026-11-01", end: "2026-11-28" }),
    ["analytics", "--video", VID, "--start", "2026-11-01", "--end", "2026-11-28"]);
  for (const bad of [{ video: "--token=/etc/shadow" }, { video: "x".repeat(12) }, { start: "1.11.2026" }, { video: VID, end: "--help" }]) {
    assert.equal(videoArgs("retention", bad), null, JSON.stringify(bad));
  }
  const { cli, run } = withFake("ok");
  assert.equal((await run("youtube_retention", { video: "--help" })).status, "refused");
  assert.equal(cli.calls().length, 0);
});

test("report: read from the store only, fenced, unknowns stay null", async () => {
  const { cli, run } = withFake("ok", { storeFile: "/x/analytics.sqlite" });
  const r = await run("youtube_report", { video: VID, milestone: "48h" });
  assert.deepEqual(cli.calls()[0].argv.slice(2), ["--store", "/x/analytics.sqlite", "report", "--video", VID, "--milestone", "48h", "--stored"]);
  assert.equal(r.status, "ok");
  assert.equal(r.report.metrics.views, 420);
  assert.equal(r.report.metrics.subscribers_gained, null);
  assert.ok(!("invented" in r.report.metrics));
  assert.equal(r.report.retention.at_end, null);
  assert.deepEqual(r.report.retention.biggest_drops.map((d) => [d.id, d.lost]), [["seg01", 0.34], ["seg02", -0.02]]);
  assert.ok(!JSON.stringify(r).includes("private"));
  assert.deepEqual(r.report.traffic_sources.map((s) => [s.source, s.share]), [["SUBSCRIBER", 0.5], ["OTHER_UNLISTED", null]]);
  assert.equal(r.report.baseline.views.channel_median, null);
  assert.deepEqual(r.report.unknown.sort(), ["impressions", "impressions_ctr", "subscribers_gained"]);
  assert.deepEqual(r.report.reach, { status: "not_read", reason: null });  // a report from before the reach import
  assert.ok(r.text.includes("\n- Lost 34% in cold open") && !r.text.includes("\u202e"));
  for (const bad of [{ video: "latest", milestone: "48h" }, { video: VID, milestone: "1y" }]) {
    assert.equal((await run("youtube_report", bad)).status, "refused");
  }
  assert.equal(cli.calls().length, 1);
});

test("growth notes: tags fenced, three tries at most", async () => {
  const { cli, run } = withFake("ok");
  const r = await run("youtube_growth_notes", { month: "2026-11" });
  assert.deepEqual(cli.calls()[0].argv.slice(2), ["--store", "/home/jorah/.local/share/jorah-youtube/analytics.sqlite", "growth", "--month", "2026-11", "--stored"]);
  assert.equal(r.growth_notes.findings[1].tag, "[inference]");  // an unknown source is never "verified"
  assert.equal(r.growth_notes.docs[0].tag, "[verified: https://support.google.com/youtube/answer/7628154]");
  assert.equal(r.growth_notes.try_next.length, 3);
  assert.equal((await run("youtube_growth_notes", { month: "2026-13" })).status, "refused");
});

test("retention: out-of-range points are dropped", async () => {
  const { run } = withFake("ok");
  const r = await run("youtube_retention", { video: VID });
  assert.equal(r.count, 1);
  assert.deepEqual(r.points[0], { at: 0.01, at_s: 5, watch_ratio: 1, relative: 0.55 });
});

test("failures are statuses, never CLI text", async () => {
  for (const [mode, status] of [["signed_out", "signed_out"], ["garbage", "unavailable"], ["shape", "unavailable"]]) {
    const { run } = withFake(mode);
    const r = await run("youtube_channel");
    assert.equal(r.status, status, mode);
    assert.ok(!JSON.stringify(r).includes("SECRET"));
  }
  const missing = load({ cliPath: "/nonexistent/jorah-youtube", tokenFile: "/nonexistent/t.json" });
  assert.equal((await missing.run("youtube_videos")).status, "not_set_up");
});

test("a CLI that hangs is stopped and reported", { timeout: 15000 }, async () => {
  const { run } = withFake("slow", { timeoutMs: 5000 });
  assert.equal((await run("youtube_channel")).status, "unavailable");
});

// --- the pack (spec v2, ADR 0016), through the real Python CLI ----------------------------------

/** The shared director fixtures, found by walking up to the repo's justfile. */
function fixtures() {
  for (let d = here; ; d = dirname(d)) {
    if (existsSync(join(d, "justfile"))) return join(d, "tests", "fixtures", "director");
    if (dirname(d) === d) return null;
  }
}
const FIX = fixtures();
const skip = FIX ? false : "shared fixtures are not deployed";

function packWorld({ gate = "pass" } = {}) {
  const root = mkdtempSync(join(tmpdir(), "jorah-youtube-pack-"));
  const render = join(root, "renders", "t-demo");
  mkdirSync(render, { recursive: true });
  mkdirSync(join(root, "outbox"));
  const video = Buffer.from("video bytes".repeat(1000));
  writeFileSync(join(render, "master.mp4"), video);
  writeFileSync(join(render, "master.srt"), "1\n00:00:00,000 --> 00:00:02,000\nHi.\n");
  for (const n of [1, 2, 3]) writeFileSync(join(render, `thumbnail-${n}.jpg`), Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.alloc(50)]));
  copyFileSync(join(FIX, "render.json"), join(render, "render.json"));
  const sha = createHash("sha256").update(video).digest("hex");
  writeFileSync(join(render, "gates.json"), JSON.stringify({ schema: "jorah-media/leak-gate@1", status: gate, hits: gate === "pass" ? [] : [{ at: "00:00:01.0", match: "[REDACTED]" }], render: { sha256: sha } }));
  const ws = join(root, "workspace");
  const observed = join(ws, "youtube", "demo-video", "observed");
  mkdirSync(join(observed, "steps"), { recursive: true });
  copyFileSync(join(FIX, "steps", "pack.json"), join(observed, "steps", "pack.json"));
  copyFileSync(join(FIX, "plan.md"), join(observed, "plan.md"));
  const step = JSON.parse(readFileSync(join(FIX, "steps", "pack.json"), "utf8"));
  const cfg = { tokenFile: join(root, "none.json"), home: root, rendersDir: join(root, "renders"), outboxDir: join(root, "outbox"), workspace: ws };
  return { root, sha, ws, observed, step, stepFile: join(observed, "steps", "pack.json"), cfg };
}

const writeStep = (w, obj) => writeFileSync(w.stepFile, JSON.stringify(obj, null, 1) + "\n");
const ARGS = { slug: "demo-video", take: "t-demo" };

test("pack: takes exactly {slug, take}", () => {
  const { tool } = load({});
  const p = tool("youtube_pack").parameters;
  assert.equal(p.additionalProperties, false);
  assert.deepEqual(Object.keys(p.properties).sort(), ["slug", "take"]);
  assert.deepEqual([...p.required].sort(), ["slug", "take"]);
  const manifest = JSON.parse(readFileSync(join(here, "..", "openclaw.plugin.json"), "utf8"));
  assert.equal(manifest.configSchema.properties.workspace.default, "/home/jorah/workspace");
});

test("pack: built from the pack step, plan.md and the render, with the step's sha256", { skip, timeout: 20000 }, async () => {
  const w = packWorld();
  const { raw } = load({ ...w.cfg, cliPath: REAL_CLI });
  const r = await raw("youtube_pack", ARGS);
  assert.equal(r.status, "ok", JSON.stringify(r));
  const stepSha = createHash("sha256").update(readFileSync(w.stepFile)).digest("hex");
  assert.equal(r.pack_step_sha256, stepSha);
  validate(RESULT, r);
  assert.throws(() => validate(RESULT, { ...r, pack_step_sha256: "A".repeat(64) }));
  assert.equal(r.video_sha256, w.sha);
  assert.equal(r.chapters, 3);
  assert.match(r.pack, /^\d{4}-\d{2}-\d{2}-demo-video$/);
  assert.ok(r.files.includes("pack.md") && r.files.includes("demo-video.mp4"));
  assert.deepEqual(readdirSync(join(w.root, "outbox")), [r.pack]);
  const md = readFileSync(join(w.root, "outbox", r.pack, "pack.md"), "utf8");
  assert.equal(md.split("\n")[0], `pack step ${stepSha.slice(0, 12)}`);
  const manifest = JSON.parse(readFileSync(join(w.root, "outbox", r.pack, "pack.json"), "utf8"));
  assert.equal(manifest.pack_step_sha256, stepSha);
  assert.equal(manifest.plan_sha256, createHash("sha256").update(readFileSync(join(w.observed, "plan.md"))).digest("hex"));
});

test("pack: a failed leak gate stops it, and nothing is left in the outbox", { skip, timeout: 20000 }, async () => {
  const w = packWorld({ gate: "fail" });
  const { run } = load({ ...w.cfg, cliPath: REAL_CLI });
  const r = await run("youtube_pack", ARGS);
  assert.equal(r.status, "refused");
  assert.match(r.reason, /leak gate/);
  assert.deepEqual(readdirSync(join(w.root, "outbox")), []);
});

test("pack: refusals before the CLI runs, word for word", { skip, timeout: 20000 }, async () => {
  const cases = [
    ["no step", (w) => rmSync(w.stepFile), ARGS, "write the pack step first"],
    ["another slug", (w) => writeStep(w, { ...w.step, slug: "other-video" }), ARGS, "the step file names another slug or take"],
    ["another take", (w) => writeStep(w, { ...w.step, take: "t-other" }), ARGS, "the step file names another slug or take"],
    ["unknown key", (w) => writeStep(w, { ...w.step, extra: 1 }), ARGS, "the step file has an unknown key"],
    ["chapters key", (w) => writeStep(w, { ...w.step, chapters: [] }), ARGS, "the step file has an unknown key"],
    ["not JSON", (w) => writeFileSync(w.stepFile, "{nope"), ARGS, "the step file is not valid JSON"],
    ["a JSON list", (w) => writeFileSync(w.stepFile, "[]"), ARGS, "the step file is not valid JSON"],
    ["bad UTF-8", (w) => writeFileSync(w.stepFile, Buffer.from([0x7b, 0xff, 0x7d])), ARGS, "the step file can't be read"],
    ["over 64 KB", (w) => writeStep(w, { ...w.step, description: "x".repeat(70000) }), ARGS, "the step file can't be read"],
    ["a link as the step", (w) => { const t = join(w.root, "real.json"); copyFileSync(w.stepFile, t); rmSync(w.stepFile); symlinkSync(t, w.stepFile); }, ARGS, "the step file can't be read"],
    ["a link on the way", (w) => { const real = join(w.root, "elsewhere"); execFileSync("mv", [w.observed, real]); symlinkSync(real, w.observed); }, ARGS, "the step file can't be read"],
    ["a directory as the step", (w) => { rmSync(w.stepFile); mkdirSync(w.stepFile); }, ARGS, "the step file can't be read"],
    ["a FIFO as the step", (w) => { rmSync(w.stepFile); execFileSync("mkfifo", [w.stepFile]); }, ARGS, "the step file can't be read"],
    ["no plan.md", (w) => rmSync(join(w.observed, "plan.md")), ARGS, "plan.md can't be read"],
    ["bad take", () => {}, { slug: "demo-video", take: "../x" }, "take must be a take name"],
    ["bad slug", () => {}, { slug: "Demo", take: "t-demo" }, "slug must be a slug"],
    ["a title of 61 characters", (w) => writeStep(w, { ...w.step, titles: [w.step.titles[0], "t".repeat(61), w.step.titles[2]] }), ARGS, "titles[1] is too long (max 60)"],
    ["a title of 61 emoji", (w) => writeStep(w, { ...w.step, titles: ["\u{1F600}".repeat(61), w.step.titles[1], w.step.titles[2]] }), ARGS, "titles[0] is too long (max 60)"],
  ];
  for (const [name, mutate, args, reason] of cases) {
    const w = packWorld();
    mutate(w);
    const cli = fakeCli();
    const { run } = load({ ...w.cfg, cliPath: cli.bin });
    const r = await run("youtube_pack", args);
    assert.deepEqual([r.status, r.reason], ["refused", reason], name);
    assert.deepEqual(cli.calls(), [], name);
    assert.deepEqual(readdirSync(join(w.root, "outbox")), [], name);
  }
});

test("pack: a title of 60 characters or 60 emoji passes the tool and the CLI", { skip, timeout: 30000 }, async () => {
  for (const title of ["t".repeat(60), "\u{1F600}".repeat(60), `  ${"t".repeat(60)}  `]) {
    const w = packWorld();
    writeStep(w, { ...w.step, titles: [w.step.titles[0], title, w.step.titles[2]] });
    const { raw } = load({ ...w.cfg, cliPath: REAL_CLI });
    const r = await raw("youtube_pack", ARGS);
    assert.equal(r.status, "ok", JSON.stringify(r));
    const titles = readFileSync(join(w.root, "outbox", r.pack, "titles.txt"), "utf8");
    assert.equal(titles.split("\n")[1], `2. ${title.trim()}`);
  }
});

test("pack: the CLI's checks still refuse (links, the Proof)", { skip, timeout: 20000 }, async () => {
  for (const [step, plan, reason] of [
    [(s) => ({ ...s, titles: ["see example.blog", s.titles[1], s.titles[2]] }), null, "titles[0] holds a link"],
    [(s) => ({ ...s, titles: ["We cut it to 4.", s.titles[1], s.titles[2]] }), null, "titles[0] uses the number 4, which isn't in plan.md's Proof"],
    [(s) => s, "# Plan\n\n## 1. Promise\nx\n", "plan.md has no ## 2. Proof section"],
  ]) {
    const w = packWorld();
    writeStep(w, step(w.step));
    if (plan) writeFileSync(join(w.observed, "plan.md"), plan);
    const { run } = load({ ...w.cfg, cliPath: REAL_CLI });
    const r = await run("youtube_pack", ARGS);
    assert.deepEqual([r.status, r.reason], ["refused", reason]);
    assert.deepEqual(readdirSync(join(w.root, "outbox")), []);
  }
});

test("pack: a reason never echoes a slug from the file, a key or the step's text", { skip, timeout: 20000 }, async () => {
  const M = "zqxmarker";
  for (const step of [
    (s) => ({ ...s, slug: `${M}-video` }),
    (s) => ({ ...s, [M]: 1 }),
    (s) => ({ ...s, schema: M }),
    (s) => ({ ...s, titles: [`${M}.com`, s.titles[1], s.titles[2]] }),
    (s) => ({ ...s, tags: [`@${M}`] }),
  ]) {
    const w = packWorld();
    writeStep(w, step(w.step));
    const { run } = load({ ...w.cfg, cliPath: REAL_CLI });
    const r = await run("youtube_pack", ARGS);
    assert.equal(r.status, "refused");
    assert.ok(!JSON.stringify(r).includes(M), JSON.stringify(r));
  }
});

test("report: thumbnail impressions and CTR against the median; a CTR outside 0..1 or an odd status is unknown", () => {
  const base = ANSWERS.report;
  const withReach = (metrics, reach) => ({ ...base, report: { ...base.report, metrics: { ...base.report.metrics, ...metrics }, reach, unknown: [],
    baseline: { ...base.report.baseline, impressions_ctr: { this: metrics.impressions_ctr, channel_median: 0.05, videos_in_median: 3, ratio: 0.4 } } } });
  const ok = validate(RESULT, { v: 1, status: "ok", ...shape.report(withReach({ impressions: 1500, impressions_ctr: 0.02 }, { status: "ok", reason: null, impressions: 1500 })) });
  assert.deepEqual([ok.report.metrics.impressions, ok.report.metrics.impressions_ctr], [1500, 0.02]);
  assert.deepEqual([ok.report.baseline.impressions_ctr.channel_median, ok.report.baseline.impressions_ctr.ratio], [0.05, 0.4]);
  assert.deepEqual(ok.report.reach, { status: "ok", reason: null });
  assert.ok(!ok.report.unknown.includes("impressions_ctr"));
  const odd = validate(RESULT, { v: 1, status: "ok", ...shape.report(withReach({ impressions: 1500, impressions_ctr: 4.5 }, { status: "<b>", reason: "x" })) });
  assert.equal(odd.report.metrics.impressions_ctr, null);
  assert.equal(odd.report.reach.status, "unknown");
  assert.ok(odd.report.unknown.includes("impressions_ctr"));
});
