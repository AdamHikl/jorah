// OpenClaw plugin: Jorah on YouTube, phase A (ADR 0013 point 7, issue #31). Read-only.
//
// lib/cli.js runs the pinned jorah-youtube CLI, which holds the only Google code, the read-only
// scopes (youtube.readonly, yt-analytics.readonly) and the token file (mode 600, owned by jorah,
// read per call, never mounted into the sandbox). lib/shape.js re-shapes its JSON into fixed fields.
// A number YouTube didn't send, hid or failed to give is null (unknown), never 0. Impressions and
// click-through rate are always null until the Reporting API is proven on Adam's channel.
//
// The four reads are jorah-guard taintRead tools (config/permission-matrix.json): titles and
// traffic labels come from outside this process, so after one of these anything Jorah wants to do
// needs Adam's tap. youtube_pack is confirmAlways (ADR 0016): Adam approves it on a card that shows
// the director's pack step. It only writes into the outbox Adam opens from Windows Explorer, and the
// CLI refuses it unless the leak gate (#29) passed for that exact file.
// Nothing here uploads, edits or deletes on YouTube (phases B and C are separate issues).
//
// youtube_pack takes only {slug, take}. The titles, description and tags come from the director's
// pack step (<workspace>/youtube/<slug>/observed/steps/pack.json) and the numbers they may use from
// plan.md's Proof; the files and chapters come from the take's render folder. The CLI gets the step,
// plan.md's text and the sha256 of the exact pack.json bytes read here (spec v2), and checks it all.

import { closeSync, constants, fstatSync, lstatSync, openSync, readSync } from "node:fs";
import { createHash } from "node:crypto";
import { join } from "node:path";
import { runCli } from "./lib/cli.js";
import * as shape from "./lib/shape.js";

const VIDEO_PARAM = { type: "string", pattern: "^(latest|[A-Za-z0-9_-]{11})$", description: "\"latest\" (default: the newest public or unlisted video) or an 11-character id from youtube_videos" };
const DATE_PARAM = { type: "string", pattern: "^\\d{4}-\\d{2}-\\d{2}$" };
const VIDEO = /^(latest|[A-Za-z0-9_-]{11})$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const NAME = "^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$";
const SLUG = /^[a-z0-9][a-z0-9-]{0,47}$/;
const TAKE = new RegExp(NAME);
const STEP_PACK = "jorah-video/step-pack@1";
const STEP_KEYS = new Set(["schema", "slug", "take", "titles", "description", "tags"]);
const STEP_MAX = 64 * 1024;
const TITLE_MAX = 60;      // code points, after the collapse (lead's ruling B); the CLI checks it again
const PLAN_MAX = 64 * 1024;
const STDIN_MAX = 200000;   // what the CLI reads of its stdin
const UNKNOWN_NOTE = "A null number is unknown (YouTube didn't give it), not zero: say \"unknown\".";

const reply = (body) => ({ content: [{ type: "text", text: JSON.stringify(body) }], details: { status: body.status } });
const failed = (b) => reply({ v: 1, status: b.status === "ok" ? "unavailable" : b.status, reason: shape.str(b.reason, 200) ?? "YouTube couldn't be read just now" });

/** CLI flags for a per-video read, or null if the model's values don't pass. */
export function videoArgs(cmd, p) {
  const video = p?.video ?? "latest";
  if (!VIDEO.test(String(video))) return null;
  const argv = [cmd, "--video", video];
  for (const k of ["start", "end"]) {
    if (p?.[k] === undefined) continue;
    if (!DATE.test(String(p[k]))) return null;
    argv.push(`--${k}`, p[k]);
  }
  return argv;
}

class Unreadable extends Error {}

/**
 * <workspace>/<parts…> → the file's bytes, or null when it isn't there. Every part is lstat-ed and a
 * link anywhere is refused; the last part must be a regular file, opened O_NOFOLLOW|O_NONBLOCK and
 * fstat-ed again, so a FIFO or a device is refused, never waited on. Over max is refused, never cut
 * short. Anything else throws Unreadable.
 */
export function readWorkspaceFile(workspace, parts, max) {
  let p = workspace;
  for (const [i, part] of parts.entries()) {
    p = join(p, part);
    let st;
    try { st = lstatSync(p); } catch (e) {
      if (e.code === "ENOENT") return null;
      throw new Unreadable();
    }
    if (st.isSymbolicLink() || (i < parts.length - 1 ? !st.isDirectory() : !st.isFile())) throw new Unreadable();
  }
  let fd;
  try { fd = openSync(p, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK); } catch { throw new Unreadable(); }
  try {
    const st = fstatSync(fd);
    if (!st.isFile() || st.size > max) throw new Unreadable();
    const buf = Buffer.alloc(max + 1);
    let got = 0;
    while (got < buf.length) { const r = readSync(fd, buf, got, buf.length - got, null); if (!r) break; got += r; }
    if (got > max) throw new Unreadable();
    return buf.subarray(0, got);
  } catch (e) {
    throw e instanceof Unreadable ? e : new Unreadable();
  } finally { closeSync(fd); }
}

// ignoreBOM keeps a BOM in the text, so the CLI hashes the same bytes as the file.
const utf8 = (bytes) => new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);

/**
 * The pack spec v2 for {slug, take}: {spec} or {reason}. Reasons are fixed words only; nothing from
 * the files is echoed. The CLI checks every value again (text rules, numbers against plan.md's Proof).
 */
export function packSpec(workspace, p) {
  const slug = p?.slug, take = p?.take;
  if (typeof take !== "string" || !TAKE.test(take)) return { reason: "take must be a take name" };
  if (typeof slug !== "string" || !SLUG.test(slug)) return { reason: "slug must be a slug" };
  const folder = ["youtube", slug, "observed"];
  let bytes, step;
  try { bytes = readWorkspaceFile(workspace, [...folder, "steps", "pack.json"], STEP_MAX); } catch { return { reason: "the step file can't be read" }; }
  if (bytes === null) return { reason: "write the pack step first" };
  let text;
  try { text = utf8(bytes); } catch { return { reason: "the step file can't be read" }; }
  try { step = JSON.parse(text); } catch { return { reason: "the step file is not valid JSON" }; }
  if (!step || typeof step !== "object" || Array.isArray(step)) return { reason: "the step file is not valid JSON" };
  if (Object.keys(step).some((k) => !STEP_KEYS.has(k))) return { reason: "the step file has an unknown key" };
  if (step.schema !== STEP_PACK) return { reason: "the step file is not a pack step" };
  if (step.slug !== slug || step.take !== take) return { reason: "the step file names another slug or take" };
  // The card shows each title whole, so a long one stops here. Any other shape is the CLI's to refuse.
  if (Array.isArray(step.titles) && step.titles.length === 3) {
    for (const [i, t] of step.titles.entries()) {
      if (typeof t === "string" && [...t.replace(/\s+/g, " ").trim()].length > TITLE_MAX) return { reason: `titles[${i}] is too long (max ${TITLE_MAX})` };
    }
  }
  let plan;
  try { plan = readWorkspaceFile(workspace, [...folder, "plan.md"], PLAN_MAX); } catch { return { reason: "plan.md can't be read" }; }
  if (plan === null) return { reason: "plan.md can't be read" };   // as video_apply says it
  try { plan = utf8(plan); } catch { return { reason: "plan.md can't be read" }; }
  const spec = {
    v: 2, slug, render: take,
    pack: { titles: step.titles, description: step.description, tags: step.tags },
    plan,
    pack_step_sha256: createHash("sha256").update(bytes).digest("hex"),
  };
  if (JSON.stringify(spec).length > STDIN_MAX) return { reason: "plan.md can't be read" };
  return { spec };
}

export default {
  id: "jorah-youtube",
  name: "Jorah YouTube",
  description: "Read-only YouTube channel and analytics reads, stored milestone reports and growth notes, and the upload pack for Adam's hand upload.",
  register(api) {
    const cfg = api.pluginConfig ?? {};
    const cli = {
      cliPath: cfg.cliPath ?? "/opt/jorah-tools/youtube/bin/jorah-youtube",
      tokenFile: cfg.tokenFile ?? "/home/jorah/.config/jorah-youtube/token.json",
      home: cfg.home ?? "/home/jorah",
      timeoutMs: Number.isInteger(cfg.timeoutMs) ? Math.min(120000, Math.max(5000, cfg.timeoutMs)) : 30000,
    };
    const storeFile = cfg.storeFile ?? "/home/jorah/.local/share/jorah-youtube/analytics.sqlite";
    const packTimeoutMs = Number.isInteger(cfg.packTimeoutMs) ? Math.min(1800000, Math.max(30000, cfg.packTimeoutMs)) : 600000;
    const rendersDir = cfg.rendersDir ?? "/srv/jorah-media/renders";
    const outboxDir = cfg.outboxDir ?? "/srv/jorah-media/outbox";
    const workspace = cfg.workspace ?? "/home/jorah/workspace";
    const log = (tool, status) => api.logger.info(`jorah-youtube: ${tool} ${status}`);

    async function read(tool, argv, map, extra = {}) {
      const b = await runCli(cli, argv);
      log(tool, b.status);
      if (b.status !== "ok") return failed(b);
      return reply({ v: 1, status: "ok", ...map(b), ...extra });
    }

    api.registerTool(() => ({
      name: "youtube_channel",
      label: "Adam's YouTube channel",
      description: "Adam's YouTube channel, read-only: title, handle, subscribers (null if hidden), total views and video count.",
      parameters: { type: "object", additionalProperties: false, properties: {} },
      execute: () => read("youtube_channel", ["channel"], shape.channel, { note: UNKNOWN_NOTE }),
    }), { name: "youtube_channel" });

    api.registerTool(() => ({
      name: "youtube_videos",
      label: "Adam's YouTube videos",
      description: "The newest uploads on Adam's channel (read-only), newest first: id, title, published, privacy, "
        + "duration and public views, likes and comments (null when hidden or not given). max 1-25, default 10.",
      parameters: { type: "object", additionalProperties: false, properties: { max: { type: "integer", minimum: 1, maximum: 25 } } },
      execute(_id, p) {
        const max = Number.isInteger(p?.max) ? Math.min(25, Math.max(1, p.max)) : 10;
        return read("youtube_videos", ["videos", "--max", String(max)], shape.videos, { note: UNKNOWN_NOTE });
      },
    }), { name: "youtube_videos" });

    api.registerTool(() => ({
      name: "youtube_video_stats",
      label: "How a video did",
      description: "YouTube Analytics for one video (read-only): views, watch minutes, average view duration, average "
        + "percentage viewed, subscribers gained and traffic sources, from its publish date to today unless start/end "
        + "(YYYY-MM-DD) are given. Impressions and click-through rate are unknown for now. Use for \"how did my last video do?\".",
      parameters: { type: "object", additionalProperties: false, properties: { video: VIDEO_PARAM, start: DATE_PARAM, end: DATE_PARAM } },
      execute(_id, p) {
        const argv = videoArgs("analytics", p);
        if (!argv) return reply({ v: 1, status: "refused", reason: "video must be \"latest\" or an 11-character id; dates YYYY-MM-DD" });
        return read("youtube_video_stats", argv, shape.analytics, { note: UNKNOWN_NOTE });
      },
    }), { name: "youtube_video_stats" });

    api.registerTool(() => ({
      name: "youtube_retention",
      label: "Where viewers left",
      description: "The audience retention curve of one video (read-only): up to 100 points, each the share of the video "
        + "(at, 0-1, and at_s in seconds), the share still watching (watch_ratio) and how that compares with similar videos (relative).",
      parameters: { type: "object", additionalProperties: false, properties: { video: VIDEO_PARAM, start: DATE_PARAM, end: DATE_PARAM } },
      execute(_id, p) {
        const argv = videoArgs("retention", p);
        if (!argv) return reply({ v: 1, status: "refused", reason: "video must be \"latest\" or an 11-character id; dates YYYY-MM-DD" });
        return read("youtube_retention", argv, shape.retention, { note: UNKNOWN_NOTE });
      },
    }), { name: "youtube_retention" });

    // #34: stored reports and growth notes, read from the private store only. They never call
    // YouTube, so a slow or failed API can't change them; the daily snapshot (a timer, Adam's yes)
    // builds them. A missing one is not_found, never an empty report.
    api.registerTool(() => ({
      name: "youtube_report",
      label: "A video's milestone report",
      description: "The stored 48h, 7d or 28d report for one video (read-only): views, watch time, retention at 0:30, half and end, "
        + "the EDL segments that lost the most viewers, traffic sources, and the channel median at the same milestone. "
        + "Unknown numbers are null. Includes `text` for chat or Studio mode. Needs the video's 11-character id from youtube_videos.",
      parameters: { type: "object", additionalProperties: false, required: ["video", "milestone"], properties: {
        video: { type: "string", pattern: "^[A-Za-z0-9_-]{11}$" }, milestone: { enum: ["48h", "7d", "28d"] } } },
      execute(_id, p) {
        if (!/^[A-Za-z0-9_-]{11}$/.test(String(p?.video)) || !["48h", "7d", "28d"].includes(p?.milestone)) {
          return reply({ v: 1, status: "refused", reason: "video must be an 11-character id and milestone 48h, 7d or 28d" });
        }
        return read("youtube_report", ["--store", storeFile, "report", "--video", p.video, "--milestone", p.milestone, "--stored"], shape.report, { note: UNKNOWN_NOTE });
      },
    }), { name: "youtube_report" });

    api.registerTool(() => ({
      name: "youtube_growth_notes",
      label: "Monthly growth notes",
      description: "The stored growth notes for a month (YYYY-MM, read-only). Every claim is tagged [verified: channel data], "
        + "[verified: <YouTube Help link>] or [inference]; say the tag when you repeat a claim. They end with 3 things to try in the next video.",
      parameters: { type: "object", additionalProperties: false, required: ["month"], properties: { month: { type: "string", pattern: "^\\d{4}-(0[1-9]|1[0-2])$" } } },
      execute(_id, p) {
        if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(String(p?.month))) return reply({ v: 1, status: "refused", reason: "month must be YYYY-MM" });
        return read("youtube_growth_notes", ["--store", storeFile, "growth", "--month", p.month, "--stored"], shape.growth);
      },
    }), { name: "youtube_growth_notes" });

    api.registerTool(() => ({
      name: "youtube_pack",
      label: "Build the upload pack",
      description: "Build the upload pack for Adam's hand upload in YouTube Studio, in the outbox he opens from Windows Explorer. "
        + "Give the video's slug and the take. The titles, description and tags come from the director's pack step "
        + "(youtube/<slug>/observed/steps/pack.json), every number in them must be in plan.md's ## 2. Proof, and the "
        + "chapters, captions and thumbnails come from the take's render. Only after the director run has ended, and only "
        + "after the leak gate passed on this exact final file (it refuses otherwise; never try to get around that). "
        + "Adam approves it on a card. It uploads nothing.",
      parameters: {
        type: "object", additionalProperties: false,
        required: ["slug", "take"],
        properties: {
          slug: { type: "string", pattern: "^[a-z0-9][a-z0-9-]{0,47}$" },
          take: { type: "string", pattern: NAME },
        },
      },
      async execute(_id, p) {
        const { spec, reason } = packSpec(workspace, p);
        if (!spec) {
          log("youtube_pack", "refused");
          return reply({ v: 1, status: "refused", reason });
        }
        const b = await runCli({ ...cli, timeoutMs: packTimeoutMs }, ["pack", "--renders", rendersDir, "--outbox", outboxDir], JSON.stringify(spec));
        log("youtube_pack", b.status);
        if (b.status !== "ok") return failed(b);
        const packStep = typeof b.pack_step_sha256 === "string" && /^[0-9a-f]{64}$/.test(b.pack_step_sha256) ? b.pack_step_sha256 : null;
        return reply({ v: 1, status: "ok", ...shape.pack(b), pack_step_sha256: packStep,
          note: "Tell Adam the pack's folder name; he opens the outbox in Windows Explorer and uploads by hand. pack.md's first line names the pack step it was built from." });
      },
    }), { name: "youtube_pack" });
  },
};
