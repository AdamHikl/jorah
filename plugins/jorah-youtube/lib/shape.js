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
