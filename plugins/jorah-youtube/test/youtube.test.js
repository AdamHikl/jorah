// jorah-youtube: the CLI only ever runs with the token path and checked flags, nothing it says
// passes unshaped, unknown numbers stay null, and failures say so. The reads run against a stand-in
// CLI; the pack runs the real Python CLI (it needs no Google libraries), so the leak-gate refusal is
// tested end to end.

import { test } from "node:test";
import assert from "node:assert/strict";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import plugin, { packSpec, videoArgs } from "../index.js";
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
  const run = async (name, params = {}) => validate(RESULT, JSON.parse((await factories[name]({ messageChannel: "webchat" }).execute("c1", params)).content[0].text));
  return { run, logs, names: Object.keys(factories).sort() };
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
  assert.ok(matrix.localWrite.includes("youtube_pack"));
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

// --- the pack, through the real Python CLI -------------------------------------------------------

function renderWorld({ gate = "pass" } = {}) {
  const root = mkdtempSync(join(tmpdir(), "jorah-youtube-pack-"));
  const render = join(root, "renders", "ep01-r3");
  mkdirSync(render, { recursive: true });
  mkdirSync(join(root, "outbox"));
  const video = Buffer.from("video bytes".repeat(1000));
  writeFileSync(join(render, "final.mp4"), video);
  writeFileSync(join(render, "captions.srt"), "1\n00:00:00,000 --> 00:00:02,000\nHi.\n");
  for (const n of [1, 2, 3]) writeFileSync(join(render, `t${n}.jpg`), Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.alloc(50)]));
  const sha = createHash("sha256").update(video).digest("hex");
  writeFileSync(join(render, "gates.json"), JSON.stringify({ schema: "jorah-media/leak-gate@1", status: gate, hits: gate === "pass" ? [] : [{ at: "00:00:01.0", match: "[REDACTED]" }], render: { sha256: sha } }));
  return { root, sha };
}

const SPEC = {
  render: "ep01-r3", slug: "jorah-intro", video: "final.mp4", titles: ["One", "Two", "Three"], description: "About Jorah.",
  chapters: [{ at: "0:00", title: "Intro" }, { at: "1:00", title: "Middle" }, { at: "2:00", title: "End", extra: "x" }],
  tags: ["ai"], captions: "captions.srt", thumbnails: ["t1.jpg", "t2.jpg", "t3.jpg"],
};

test("pack spec: known keys only", () => {
  const s = packSpec({ ...SPEC, outbox: "/etc", v: 9 });
  assert.equal(s.v, 1);
  assert.ok(!("outbox" in s));
  assert.deepEqual(s.chapters[2], { at: "2:00", title: "End" });
});

test("pack: built in the outbox after a passed leak gate", { timeout: 20000 }, async () => {
  const { root, sha } = renderWorld();
  const { run } = load({ cliPath: REAL_CLI, tokenFile: join(root, "none.json"), home: root, rendersDir: join(root, "renders"), outboxDir: join(root, "outbox") });
  const r = await run("youtube_pack", SPEC);
  assert.equal(r.status, "ok", JSON.stringify(r));
  assert.equal(r.video_sha256, sha);
  assert.match(r.pack, /^\d{4}-\d{2}-\d{2}-jorah-intro$/);
  assert.ok(r.files.includes("disclosure-checklist.md") && r.files.includes("jorah-intro.mp4"));
  assert.deepEqual(readdirSync(join(root, "outbox")), [r.pack]);
});

test("pack: a failed leak gate stops it, and nothing is left in the outbox", { timeout: 20000 }, async () => {
  const { root } = renderWorld({ gate: "fail" });
  const { run } = load({ cliPath: REAL_CLI, tokenFile: join(root, "none.json"), home: root, rendersDir: join(root, "renders"), outboxDir: join(root, "outbox") });
  const r = await run("youtube_pack", SPEC);
  assert.equal(r.status, "refused");
  assert.match(r.reason, /leak gate/);
  assert.deepEqual(readdirSync(join(root, "outbox")), []);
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
