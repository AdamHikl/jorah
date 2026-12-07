// Coding-job work on a project, beside the runner's (2026-12-07: Adam asked how partaci was going,
// and Jorah said it hadn't started, because project_status read only the runner's state while
// about 18 commits, two branches and two draft pull requests had come from coding jobs).
//
// Three sources, each shown as unknown when it fails, never as 0 or "none":
// - acp-jobs.jsonl in the project's runner-state folder: one line per Claude Code session Jorah
//   spawned (sessions_spawn, runtime acp) with its cwd in the project's folder. This plugin writes
//   it when it sees the spawn (recordSpawn); ids and times only, never the brief;
// - the runner's own coding-job records (jobs/<id>.json, coding_job_start), read by lib/jobs.js;
// - the project's jorah/* branches and open pull requests, from the jorah-github plugin, which owns
//   the mirror and the App token (github.js projectWork, published on globalThis).

import { appendFileSync, mkdirSync, readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { writeAtomic } from "./registry.js";
import { jobView, readJobs } from "./jobs.js";

export const ACP_FILE = "acp-jobs.jsonl";
export const ACP_SHOWN = 5;
export const RUNNER_JOBS_SHOWN = 5;
export const ACP_KEEP = 200; // lines kept when the file is trimmed
const ACP_TRIM_BYTES = 128 * 1024;
export const GITHUB_WORK = Symbol.for("jorah.github.projectWork");
export const GITHUB_WORK_VERSION = 1;
export const GITHUB_WAIT_MS = 20_000;
const SESSION = /^[A-Za-z0-9][A-Za-z0-9:._-]{0,199}$/;
const RUN_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;
const SPAWN_STATUS = new Set(["accepted", "started", "running", "ok"]);
const BRANCH = /^jorah\/[A-Za-z0-9][A-Za-z0-9._-]*(\/[A-Za-z0-9][A-Za-z0-9._-]*)*$/;
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/;
const iso = (v) => (typeof v === "string" && ISO.test(v) && !Number.isNaN(Date.parse(v)) ? v : null);
const count = (v) => (Number.isInteger(v) && v >= 0 ? v : "unknown");
const firstLine = (e) => String(e?.message ?? e).split("\n")[0].slice(0, 200);

/**
 * The registered project a coding job's cwd belongs to, or null. The cwd may be absolute or start
 * with ~/ (the home is workRoot's parent, /home/jorah). It counts when it is the project's folder
 * (entry.workDir) or inside it, or ~/work/<name> for a registered <name>.
 */
export function projectForCwd(projects, cwd, workRoot) {
  if (typeof cwd !== "string" || !cwd.trim() || cwd.length > 500) return null;
  let raw = cwd.trim();
  if (raw === "~" || raw.startsWith("~/")) raw = join(dirname(workRoot), raw.slice(1));
  if (!raw.startsWith("/")) return null;
  const path = resolve(raw);
  const inside = (folder) => typeof folder === "string" && folder.startsWith("/") && (path === resolve(folder) || path.startsWith(`${resolve(folder)}/`));
  for (const entry of projects.values()) {
    if (inside(entry.workDir) || inside(join(workRoot, entry.name))) return entry;
  }
  return null;
}

/** One line for a spawned Claude Code session: { v, ts, kind, session, run_id?, status }. */
export function spawnRecord(details, at) {
  const session = details?.childSessionKey;
  if (typeof session !== "string" || !SESSION.test(session)) return null;
  const runId = details?.runId ?? details?.run_id;
  const status = typeof details?.status === "string" && SPAWN_STATUS.has(details.status) ? details.status : "started";
  return { v: 1, ts: at.toISOString(), kind: "acp", session, ...(typeof runId === "string" && RUN_ID.test(runId) ? { run_id: runId } : {}), status };
}

/** Appends a record to <dir>/acp-jobs.jsonl, keeping the newest ACP_KEEP lines once it grows. */
export function appendSpawn(dir, record) {
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  const file = join(dir, ACP_FILE);
  appendFileSync(file, `${JSON.stringify(record)}\n`, { mode: 0o600 });
  let size = 0;
  try { size = statSync(file).size; } catch { size = 0; }
  if (size > ACP_TRIM_BYTES) {
    const lines = readFileSync(file, "utf8").split("\n").filter((l) => l.trim());
    writeAtomic(file, `${lines.slice(-ACP_KEEP).join("\n")}\n`);
  }
}

/** The recorded sessions, newest first: { ok, jobs, broken } or { ok: false, reason }. Missing file: { ok: true, jobs: [] , none: true }. */
export function readSpawns(dir) {
  let text;
  try {
    text = readFileSync(join(dir, ACP_FILE), "utf8");
  } catch (e) {
    return e?.code === "ENOENT" ? { ok: true, jobs: [], none: true } : { ok: false, reason: `${ACP_FILE} can't be read` };
  }
  const jobs = [];
  let broken = 0;
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    let r;
    try { r = JSON.parse(line); } catch { broken += 1; continue; }
    const ts = iso(r?.ts);
    if (!ts || typeof r.session !== "string" || !SESSION.test(r.session)) { broken += 1; continue; }
    jobs.push({ started_at: ts, session: r.session, ...(typeof r.run_id === "string" && RUN_ID.test(r.run_id) ? { run_id: r.run_id } : {}),
      status: SPAWN_STATUS.has(r.status) ? r.status : "unknown", branch: typeof r.branch === "string" && BRANCH.test(r.branch) ? r.branch : "unknown" });
  }
  jobs.sort((a, b) => b.started_at.localeCompare(a.started_at));
  return { ok: true, jobs, broken };
}

/** The jorah-github plugin's reader, if it is loaded in this Gateway. */
export function githubReader() {
  const g = globalThis[GITHUB_WORK];
  return g && g.version === GITHUB_WORK_VERSION && typeof g.of === "function" ? g.of : null;
}

function withTimeout(promise, ms) {
  let timer;
  const late = new Promise((_, reject) => { timer = setTimeout(() => reject(new Error("GitHub facts took too long")), ms); timer.unref?.(); });
  return Promise.race([promise, late]).finally(() => clearTimeout(timer));
}

// jorah-github's words for where a branch stands on GitHub (its shape.js onGitHubText). Anything
// else is "unknown"; a count is re-written from the parsed number, so no other text gets through.
const ON_GITHUB_WORDS = ["pushed", "not pushed", "pushed, but the local branch differs", "not in the local mirror's copy of GitHub", "on GitHub (open PR), not fetched locally", "on GitHub, not fetched locally"];
const LOCAL_N = "(\\d{1,6}) local commits? not on GitHub";
const GITHUB_N = "GitHub is (\\d{1,6}) commits? ahead of the local copy";
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const localText = (n) => `${plural(n, "local commit")} not on GitHub`;
const githubText = (n) => `GitHub is ${plural(n, "commit")} ahead of the local copy`;
export function onGitHub(s) {
  if (typeof s !== "string") return "unknown";
  if (ON_GITHUB_WORDS.includes(s)) return s;
  const pos = (m) => Number(m) > 0 ? Number(m) : null;
  let m = s.match(new RegExp(`^${LOCAL_N}$`));
  if (m && pos(m[1])) return localText(pos(m[1]));
  m = s.match(new RegExp(`^${GITHUB_N}$`));
  if (m && pos(m[1])) return githubText(pos(m[1]));
  m = s.match(new RegExp(`^diverged: ${LOCAL_N}, ${GITHUB_N}$`));
  if (m && pos(m[1]) && pos(m[2])) return `diverged: ${localText(pos(m[1]))}, ${githubText(pos(m[2]))}`;
  return "unknown";
}

// What jorah-github returned, re-checked here: names that fit, counts, flags. Titles only when asked.
function branchesPart(b) {
  if (!b || b.status !== "ok" || !Array.isArray(b.list)) return { status: "unknown", reason: typeof b?.reason === "string" ? b.reason.slice(0, 200) : "no branch facts" };
  const list = b.list.filter((x) => typeof x?.branch === "string" && BRANCH.test(x.branch)).map((x) => ({
    branch: x.branch, ahead: count(x.ahead),
    on_github: onGitHub(x.on_github),
    last_commit_at: iso(x.last_commit_at) ?? "unknown",
  }));
  return { status: "ok", as_of: "the last github_sync", list, ...(Number.isInteger(b.not_checked) ? { not_checked: b.not_checked } : {}) };
}

function pullsPart(p, titles) {
  if (!p || p.status !== "ok" || !Array.isArray(p.list)) return { status: "unknown", reason: typeof p?.reason === "string" ? p.reason.slice(0, 200) : "no pull request facts" };
  const list = p.list.filter((x) => Number.isInteger(x?.number) && typeof x.branch === "string" && BRANCH.test(x.branch)).map((x) => ({
    number: x.number, branch: x.branch, draft: x.draft === true,
    ...(titles ? { title: typeof x.title === "string" ? x.title.slice(0, 120) : "" } : {}),
  }));
  return { status: "ok", list, ...(titles ? {} : { titles: "in project_digest" }), ...(typeof p.more === "string" ? { more: p.more.slice(0, 80) } : {}) };
}

/**
 * The "Coding-job work" section. `titles`: pull request titles too (project_digest only: they are
 * text someone wrote, and project_status stays a plain read). `github` is jorah-github's reader.
 */
export async function codingWork({ entry, dir, lock, github, titles = false, waitMs = GITHUB_WAIT_MS }) {
  const out = {};
  const folder = entry.workDir ? entry.workDir.split("/").filter(Boolean).pop() : null;
  if (!entry.repo) {
    out.branches = { status: "unknown", reason: "the project isn't on GitHub yet" };
    out.pull_requests = { status: "unknown", reason: "the project isn't on GitHub yet" };
  } else if (!github) {
    const why = "the jorah-github plugin isn't loaded";
    out.branches = { status: "unknown", reason: why };
    out.pull_requests = { status: "unknown", reason: why };
  } else {
    try {
      const facts = await withTimeout(Promise.resolve().then(() => github(folder, { exclude: [entry.branch] })), waitMs);
      out.branches = branchesPart(facts?.branches);
      out.pull_requests = pullsPart(facts?.pulls, titles);
    } catch (e) {
      out.branches = { status: "unknown", reason: firstLine(e) };
      out.pull_requests = { status: "unknown", reason: firstLine(e) };
    }
  }
  const acp = readSpawns(dir);
  out.claude_code_sessions = acp.ok
    ? { status: "ok", recorded: acp.jobs.length, recent: acp.jobs.slice(0, ACP_SHOWN), ...(acp.none ? { note: "none recorded (recording started 2026-12-07; older ones are only in sessions_history)" } : {}), ...(acp.broken ? { unreadable_lines: acp.broken } : {}) }
    : { status: "unknown", reason: acp.reason };
  const runner = readJobs(dir);
  out.runner_jobs = runner.ok
    ? { status: "ok", recorded: runner.jobs.length, recent: runner.jobs.slice(0, RUNNER_JOBS_SHOWN).map((r) => { const v = jobView(r, lock, 0); return { id: v.id, status: v.status, branch: v.branch ?? "unknown", started_at: v.started_at ?? "unknown", commits: v.commits }; }), ...(runner.broken ? { unreadable_records: runner.broken } : {}) }
    : { status: "unknown", reason: runner.reason };
  return out;
}

/**
 * "Registered without founder input": no inbox/intake.md, no setup state and no run ever asked for
 * (no run record, none waiting, none taken). Null when any of it can't be told.
 */
export function withoutFounderInput({ dir, state, runs, requests, intake }) {
  if (intake !== null || !state.ok || state.setup !== null) return null;
  if (runs.ok ? runs.runs.length > 0 : !/no run records yet|no state/.test(runs.reason ?? "")) return null;
  if (!requests.ok || requests.pending.some((r) => r.type === "run-now")) return null;
  try {
    if (readdirSync(join(dir, "requests", "done")).some((n) => n.endsWith(".json"))) return null;
  } catch (e) {
    if (e?.code !== "ENOENT") return null;
  }
  return "registered without founder input; setup never requested. Two paths: the runner (Adam's words via project_note, then a setup run: project_run_now) or coding jobs (sessions_spawn, coding_job_start)";
}
