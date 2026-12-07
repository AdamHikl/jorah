// Coding jobs (services/jorah-projects/README.md "Coding jobs"): one long Claude Code session on a
// project's own jorah/<task> branch, started by the runner outside OpenClaw. The plugin writes only
// <project>/jobs/requests/<id>.json (then touches requests.signal) and reads the runner's records,
// <project>/jobs/<id>.json. Requests the runner took move to jobs/requests/taken/ or bad/.

import { mkdirSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { writeAtomic } from "./registry.js";
import { wakeRunner } from "./runner.js";

export const TASK = /^[a-z0-9][a-z0-9-]{0,47}$/;
export const BRIEF_MAX = 20000; // the runner's JOB_BRIEF_MAX
export const HOURS_DEFAULT = 2;
export const HOURS_MAX = 4; // the runner's limit while jobs run inside the 5-hour tick (JOBS_IN_TICK_MAX_HOURS)
export const REPORT_SHOWN = 3000;
const STATES = new Set(["running", "done", "failed", "killed"]);
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/;
const SHA = /^[0-9a-f]{7,64}$/;

const iso = (v) => (typeof v === "string" && ISO.test(v) && !Number.isNaN(Date.parse(v)) ? v : null);
const text = (v, n) => (typeof v === "string" ? v.slice(0, n) : null);
const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
// Unknown stays unknown: a missing or odd field is "unknown", never false or 0.
const known = (v) => (v === undefined || v === null ? "unknown" : v);

function readJson(file) {
  try {
    return JSON.parse(readFileSync(file, "utf8"));
  } catch {
    return undefined;
  }
}

function jsonNames(dir) {
  try {
    return { ok: true, names: readdirSync(dir).filter((n) => n.endsWith(".json") && !n.startsWith(".")) };
  } catch (e) {
    return e?.code === "ENOENT" ? { ok: true, names: [] } : { ok: false };
  }
}

/** Checks a start request's fields. Returns { task, brief, hours } or throws an Error with the reason. */
export function checkJob({ task, brief, hours }) {
  const t = String(task ?? "").trim();
  if (!TASK.test(t) || t === "line") throw new Error("task must be a short kebab-case name (a-z, 0-9 and -, up to 48 characters, not 'line'); it becomes the branch jorah/<task>");
  const b = typeof brief === "string" ? brief.trim() : "";
  if (!b) throw new Error("brief is required: what the job should do, its goal and how to tell it's done");
  if (b.length > BRIEF_MAX) throw new Error(`the brief is too long (at most ${BRIEF_MAX} characters)`);
  const h = hours === undefined || hours === null ? HOURS_DEFAULT : hours;
  if (typeof h !== "number" || !Number.isFinite(h) || h <= 0 || h > HOURS_MAX) throw new Error(`hours must be a number above 0 and at most ${HOURS_MAX}`);
  return { task: t, brief: b, hours: h };
}

/** Start requests the runner hasn't taken yet, oldest first: { ok, pending: [{ id, task, hours, at }] }. */
export function readJobRequests(dir) {
  const folder = join(dir, "jobs", "requests");
  const listed = jsonNames(folder);
  if (!listed.ok) return { ok: false, reason: "the coding-job request folder can't be read" };
  const pending = [];
  for (const n of listed.names) {
    const r = readJson(join(folder, n));
    // An unreadable request still holds the project's one job slot: the runner moves it to bad/.
    pending.push(r && typeof r === "object"
      ? { id: text(r.id, 64) ?? n.slice(0, -5), task: text(r.task, 48), hours: num(r.hours), at: iso(r.at) }
      : { id: n.slice(0, -5), task: null, hours: null, at: null });
  }
  pending.sort((a, b) => String(a.at ?? "").localeCompare(String(b.at ?? "")));
  return { ok: true, pending };
}

/** The runner's job records, newest first, reduced to what Jorah sees. { ok, jobs, broken }. */
export function readJobs(dir) {
  const folder = join(dir, "jobs");
  const listed = jsonNames(folder);
  if (!listed.ok) return { ok: false, reason: "the coding-job folder can't be read" };
  const jobs = [];
  let broken = 0;
  for (const n of listed.names) {
    const r = readJson(join(folder, n));
    if (!r || typeof r !== "object" || r.kind !== "job") { broken += 1; continue; }
    jobs.push(r);
  }
  jobs.sort((a, b) => String(b.startedAt ?? "").localeCompare(String(a.startedAt ?? "")));
  return { ok: true, jobs, broken };
}

/** One record for coding_job_status. `lock` is readLock's answer for the project. */
export function jobView(r, lock, reportChars = REPORT_SHOWN) {
  let status = STATES.has(r.status) ? r.status : "unknown";
  let reason = text(r.reason, 300);
  if (status === "running" && lock.held === false) {
    status = "unknown";
    reason = "the record says running, but no runner holds the project's lock: the runner stopped mid-job, and its next check marks the job killed";
  } else if (status === "running" && lock.held === null) {
    status = "unknown";
    reason = "the record says running, but whether the runner is still alive can't be told";
  }
  const commits = Array.isArray(r.commits) ? r.commits.filter((c) => c && typeof c.sha === "string" && SHA.test(c.sha)) : null;
  const last = commits?.length ? commits[commits.length - 1] : null;
  const ran = r.ran && typeof r.ran === "object" ? r.ran : null;
  const exit = r.exit && typeof r.exit === "object" ? r.exit : null;
  const scan = r.gitleaks && typeof r.gitleaks === "object" ? r.gitleaks : null;
  const report = r.report && typeof r.report === "object" ? r.report : {};
  const full = typeof report.text === "string" ? report.text : null;
  const left = r.leftover && typeof r.leftover === "object" ? r.leftover : null;
  const named = Array.isArray(r.briefBranches) ? r.briefBranches.filter((b) => typeof b === "string").slice(0, 8).map((b) => b.slice(0, 80)) : [];
  return {
    id: text(r.id, 64), task: text(r.task, 48), status, reason,
    branch: text(r.branch, 60), base: text(r.base, 120), hours: num(r.hours),
    requested_at: iso(r.requestedAt), started_at: iso(r.startedAt), ended_at: iso(r.endedAt),
    commits: commits ? commits.length : "unknown",
    last_commit: last ? { sha: last.sha.slice(0, 12), message: text(last.message, 120) } : commits ? "none" : "unknown",
    // Checks that the job ran: what the runner saw, each "unknown" when it has no answer.
    checks: {
      claude_started: known(ran?.started),
      seconds: known(num(ran?.seconds ?? exit?.seconds)),
      turns: known(num(ran?.turns)),
      tool_uses: known(num(ran?.toolUses)),
      exit_code: known(num(exit?.code)),
      timed_out: known(typeof exit?.timedOut === "boolean" ? exit.timedOut : null),
      secret_scan: scan ? (scan.ran !== true ? "didn't run" : Array.isArray(scan.findings) && scan.findings.length ? "found a secret" : "clean") : "unknown",
      report_written: known(typeof report.present === "boolean" ? report.present : null),
      // The runner's own commit of what the job left: refused over its size/file cap, the changes
      // stay in the work folder (since 2026-12-07; older records are "unknown").
      leftovers: !left ? "unknown" : left.refused === true ? "uncommitted changes left for review" : left.committed === true ? "committed by the runner" : "none",
    },
    ...(named.length ? { brief_branches_not_used: named } : {}),
    problems: Array.isArray(r.problems) ? r.problems.filter((p) => typeof p === "string").slice(0, 10).map((p) => p.slice(0, 300)) : [],
    report: full === null ? null : full.length > reportChars ? `${full.slice(0, reportChars)}\n[... cut: ${full.length - reportChars} more characters]` : full,
  };
}

/** A start request: jobs/requests/<id>.json, whole, then a touch of the runner's signal file. */
export function writeJobRequest(root, dir, record) {
  const folder = join(dir, "jobs", "requests");
  mkdirSync(folder, { recursive: true, mode: 0o700 });
  writeAtomic(join(folder, `${record.id}.json`), `${JSON.stringify(record)}\n`);
  return wakeRunner(root);
}
