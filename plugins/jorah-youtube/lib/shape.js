// Re-shapes the CLI's JSON into the fixed fields Jorah gets (packages/contracts/youtube/). Pure.
// The CLI already maps Google's answers; this is the second fence, so a CLI bug can't pass an
// unknown field, a long string or a made-up number. Anything not a clean value becomes null:
// unknown, never 0.

const CONTROL = /[\u0000-\u001f\u007f​-‏‪-‮⁦-⁩]/g;
const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:?\d{2})$/;
const SOURCE = /^[A-Z_]{2,40}$/;
const PRIVACY = new Set(["public", "unlisted", "private"]);
const METRICS = ["views", "watch_minutes", "avg_view_duration_s", "avg_percentage_viewed", "subscribers_gained", "impressions", "impressions_ctr"];

export function str(v, max) {
  if (typeof v !== "string") return null;
  const t = v.replace(CONTROL, "").replace(/\s+/g, " ").trim();
  if (!t) return null;
  const chars = [...t];
  return chars.length > max ? `${chars.slice(0, max - 1).join("")}…` : t;
}
export const num = (v) => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : null);
export const int = (v) => (Number.isInteger(v) && v >= 0 ? v : null);
const iso = (v) => (typeof v === "string" && ISO.test(v) ? v : null);
const date = (v) => (typeof v === "string" && DATE.test(v) ? v : null);
const strings = (a, max, n) => (Array.isArray(a) ? a.map((x) => str(x, max)).filter(Boolean).slice(0, n) : []);

export function video(v) {
  if (!v || typeof v !== "object") return null;
  return {
    id: typeof v.id === "string" && VIDEO_ID.test(v.id) ? v.id : null,
    title: str(v.title, 100),
    published: iso(v.published),
    privacy: PRIVACY.has(v.privacy) ? v.privacy : null,
    scheduled: iso(v.scheduled),
    duration_s: int(v.duration_s),
    views: int(v.views),
    likes: int(v.likes),
    comments: int(v.comments),
  };
}

const range = (r) => ({ start: date(r?.start), end: date(r?.end) });

export function channel(b) {
  const c = b.channel ?? {};
  return {
    channel: {
      id: str(c.id, 40), title: str(c.title, 100), handle: str(c.handle, 60), created: iso(c.created),
      subscribers: int(c.subscribers), subscribers_hidden: c.subscribers_hidden === true, views: int(c.views), videos: int(c.videos),
    },
  };
}

export function videos(b) {
  const list = Array.isArray(b.videos) ? b.videos.slice(0, 25).map(video).filter((v) => v?.id) : [];
  return { count: list.length, videos: list };
}

export function analytics(b) {
  const m = b.metrics ?? {};
  const metrics = Object.fromEntries(METRICS.map((k) => [k, num(m[k])]));
  // The CLI's list of unknowns, plus anything this fence turned into null.
  const unknown = [...new Set([...strings(b.unknown, 40, 20).filter((k) => /^[a-z_]+$/.test(k)), ...METRICS.filter((k) => metrics[k] === null)])];
  const sources = Array.isArray(b.traffic_sources)
    ? b.traffic_sources.slice(0, 25).map((s) => ({ source: SOURCE.test(String(s?.source)) ? s.source : "OTHER_UNLISTED", views: num(s?.views), watch_minutes: num(s?.watch_minutes) }))
    : null;
  if (sources === null && !unknown.includes("traffic_sources")) unknown.push("traffic_sources");
  return { video: video(b.video), range: range(b.range), metrics, traffic_sources: sources, unknown, notes: strings(b.notes, 200, 4) };
}

export function retention(b) {
  const points = Array.isArray(b.points)
    ? b.points.slice(0, 100).map((p) => ({ at: num(p?.at), at_s: int(p?.at_s), watch_ratio: num(p?.watch_ratio), relative: num(p?.relative) })).filter((p) => p.at !== null && p.at <= 1)
    : [];
  return { video: video(b.video), range: range(b.range), count: points.length, points, notes: strings(b.notes, 200, 4) };
}

export function pack(b) {
  return {
    pack: str(b.pack, 80),
    files: strings(b.files, 80, 20),
    caption_cues: int(b.caption_cues),
    chapters: int(b.chapters),
    video_sha256: typeof b.video_sha256 === "string" && /^[0-9a-f]{64}$/.test(b.video_sha256) ? b.video_sha256 : null,
  };
}

// --- #34: stored reports and growth notes (read from the private store, no YouTube call) ---------

const MILESTONE = new Set(["48h", "7d", "28d"]);
const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;
const SEG_ID = /^[A-Za-z0-9_-]{1,40}$/;
const TAG = /^(\[verified: channel data\]|\[inference\]|(\[inference\] from )?\[verified: https:\/\/support\.google\.com\/youtube\/answer\/\d{1,12}\])$/;
const COMPARED = ["views", "watch_minutes", "avg_view_duration_s", "avg_percentage_viewed", "subscribers_gained", "impressions", "impressions_ctr"];
const REACH_STATUS = new Set(["ok", "pending", "missing", "no_job", "before_job", "not_read"]);
const signed = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const ratio = (v) => (typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1 ? v : null);
const keys = (a, n) => strings(a, 60, n).filter((k) => /^[a-z_]+$/.test(k));

/** Multi-line text for chat or Studio mode: each line cleaned, at most `lines` lines and `max` characters. */
export function block(v, max = 4000, lines = 60) {
  if (typeof v !== "string") return null;
  const out = v.split("\n").slice(0, lines).map((l) => (l.trim() ? (str(l, 400) ?? "") : "")).join("\n").trim();
  return out ? (out.length > max ? `${out.slice(0, max - 1)}…` : out) : null;
}

export function report(b) {
  const r = b.report ?? {};
  const m = r.metrics ?? {};
  const ret = r.retention ?? {};
  const segs = Array.isArray(ret.segments) ? ret.segments : [];
  const drops = (Array.isArray(ret.biggest_drops) ? ret.biggest_drops : []).slice(0, 3).map((id) => segs.find((s) => s?.id === id)).filter(Boolean)
    .map((s) => ({ id: SEG_ID.test(String(s.id)) ? s.id : null, beat: str(s.beat, 60), start_s: num(s.start_s), end_s: num(s.end_s), lost: signed(s.lost) }));
  const sources = r.traffic?.status === "ok" && Array.isArray(r.traffic.sources)
    ? r.traffic.sources.slice(0, 25).map((s) => ({ source: SOURCE.test(String(s?.source)) ? s.source : "OTHER_UNLISTED", views: num(s?.views), share: ratio(s?.share) }))
    : null;
  const baseline = Object.fromEntries(COMPARED.map((k) => {
    const x = r.baseline?.[k] ?? {};
    return [k, { channel_median: num(x.channel_median), videos_in_median: int(x.videos_in_median) ?? 0, ratio: num(x.ratio) }];
  }));
  // impressions_ctr is a ratio (0.05 = 5%); anything outside 0..1 is dropped to unknown.
  const metrics = Object.fromEntries(COMPARED.map((k) => [k, k === "impressions_ctr" ? ratio(m[k]) : num(m[k])]));
  const history = Array.isArray(r.title_and_thumbnail?.title_history)
    ? r.title_and_thumbnail.title_history.slice(0, 10).map((h) => ({ title: str(h?.title, 100), first_seen: date(h?.first_seen) })) : [];
  return {
    report: {
      video_id: typeof r.video_id === "string" && VIDEO_ID.test(r.video_id) ? r.video_id : null,
      milestone: MILESTONE.has(r.milestone) ? r.milestone : null,
      window: range(r.window),
      partial: r.partial !== false,
      built_on: date(r.built_on),
      title: str(r.video?.title, 100),
      title_history: history,
      metrics,
      retention: {
        status: ret.status === "ok" ? "ok" : "unknown",
        at_30s: ratio(ret.at_30s), at_half: ratio(ret.at_half), at_end: ratio(ret.at_end),
        segments_status: str(ret.segments_status, 200), biggest_drops: drops,
      },
      traffic_sources: sources,
      // Old reports (built before the reach import) have no reach section: not read.
      reach: { status: r.reach ? (REACH_STATUS.has(r.reach.status) ? r.reach.status : "unknown") : "not_read", reason: str(r.reach?.reason, 200) },
      baseline,
      unknown: [...new Set([...keys(r.unknown, 20), ...COMPARED.filter((k) => metrics[k] === null)])],
    },
    text: block(b.text),
  };
}

const claims = (a, n) => (Array.isArray(a) ? a.slice(0, n).map((c) => ({ text: str(c?.text, 300), tag: TAG.test(String(c?.tag)) ? c.tag : "[inference]" })).filter((c) => c.text) : []);

export function growth(b) {
  const g = b.notes && !Array.isArray(b.notes) ? b.notes : {};  // the CLI's `growth` answer keeps the notes under `notes`
  return {
    growth_notes: {
      month: MONTH.test(String(g.month)) ? g.month : null,
      videos_considered: int(g.videos_considered), videos_this_month: int(g.videos_this_month),
      findings: claims(g.findings, 20), docs: claims(g.docs, 8), inferences: claims(g.inferences, 6), try_next: claims(g.try_next, 3),
      unknown: strings(g.unknown, 200, 10),
    },
    text: block(b.text),
  };
}
