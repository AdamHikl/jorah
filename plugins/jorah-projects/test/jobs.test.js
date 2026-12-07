// Coding jobs: coding_job_start writes a request for the runner; coding_job_status reads its records.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { register } from "../index.js";
import { buildDigest } from "../lib/digest.js";
import { readOutbox } from "../lib/runner.js";

const NOW = new Date("2026-12-02T10:00:00Z");
const ADAM = { agentId: "main", sessionKey: "agent:main:main", requester: { channel: "telegram", senderId: "owner-id", senderIsOwner: true } };

function fixture() {
  const root = mkdtempSync(join(tmpdir(), "jorah-jobs-"));
  const state = join(root, "state");
  const guard = join(root, "guard");
  for (const d of [state, guard, join(root, "proc")]) mkdirSync(d, { recursive: true });
  const regFile = join(root, "projects.json");
  writeFileSync(regFile, JSON.stringify({ robot: { workDir: join(root, "work", "robot"), branch: "jorah/line", level: 0 } }), { mode: 0o600 });
  return { root, state, guard, regFile, sdir: join(state, "robot") };
}

function load(fx) {
  const tools = new Map();
  register({
    pluginConfig: { registryFile: fx.regFile, stateRoot: fx.state, workRoot: join(fx.root, "work"), guardStateDir: fx.guard, procRoot: join(fx.root, "proc"), mediaRoots: [] },
    logger: { info() {}, warn() {} },
    on() {},
    registerTool: (t) => tools.set(t.name, t),
  }, { now: () => NOW });
  return async (name, params) => JSON.parse((await tools.get(name).execute("c1", params, ADAM)).content[0].text);
}

const pending = (fx) => readdirSync(join(fx.sdir, "jobs", "requests")).filter((n) => n.endsWith(".json"));

function record(fx, id, fields) {
  mkdirSync(join(fx.sdir, "jobs"), { recursive: true });
  writeFileSync(join(fx.sdir, "jobs", `${id}.json`), JSON.stringify({ v: 1, kind: "job", id, project: "robot", ...fields }));
}

function liveLock(fx) {
  mkdirSync(join(fx.root, "proc", "4242"), { recursive: true });
  writeFileSync(join(fx.root, "proc", "4242", "cmdline"), "python\0-m\0jorah_projects\0jobs\0");
  writeFileSync(join(fx.sdir, "lock"), "4242\n");
}

test("coding_job_start: only a registered project, a kebab-case task, a brief, and 0 < hours <= 6 (default 2)", async () => {
  const fx = fixture();
  const call = load(fx);
  assert.match((await call("coding_job_start", { project: "nope", task: "x", brief: "b" })).reason, /ask Adam to register it/);
  assert.match((await call("coding_job_start", { project: "robot", task: "Bad Name", brief: "b" })).reason, /kebab-case/);
  assert.match((await call("coding_job_start", { project: "robot", task: "line", brief: "b" })).reason, /kebab-case/);
  assert.match((await call("coding_job_start", { project: "robot", task: "x", brief: "  " })).reason, /brief is required/);
  assert.match((await call("coding_job_start", { project: "robot", task: "x", brief: "b", hours: 5 })).reason, /at most 4/);
  assert.match((await call("coding_job_start", { project: "robot", task: "x", brief: "b", hours: 0 })).reason, /above 0/);
  const r = await call("coding_job_start", { project: "robot", task: "add-sensor", brief: "Add the moisture sensor driver." });
  assert.equal(r.status, "requested");
  assert.equal(r.branch, "jorah/add-sensor");
  assert.equal(r.hours, 2);
  const [name] = pending(fx);
  const req = JSON.parse(readFileSync(join(fx.sdir, "jobs", "requests", name), "utf8"));
  assert.deepEqual({ v: req.v, type: req.type, task: req.task, brief: req.brief, hours: req.hours, by: req.by }, { v: 1, type: "job", task: "add-sensor", brief: "Add the moisture sensor driver.", hours: 2, by: "adam" });
  assert.equal(name, `${req.id}.json`);
  assert.ok(readdirSync(fx.state).includes("requests.signal"));
});

test("coding_job_start: one job per project; a waiting or running job makes it busy", async () => {
  const fx = fixture();
  const call = load(fx);
  assert.equal((await call("coding_job_start", { project: "robot", task: "one", brief: "b", hours: 1 })).status, "requested");
  assert.match((await call("coding_job_start", { project: "robot", task: "two", brief: "b" })).reason, /busy: a coding job \(one\) is already waiting/);
  const fx2 = fixture();
  const call2 = load(fx2);
  record(fx2, "j1", { task: "one", status: "running", startedAt: "2026-12-02T09:00:00Z" });
  liveLock(fx2);
  assert.match((await call2("coding_job_start", { project: "robot", task: "two", brief: "b" })).reason, /busy: the coding job one is running/);
  // A "running" record with no live runner is a crash the runner closes: a new job may queue.
  writeFileSync(join(fx2.sdir, "lock"), "");
  assert.equal((await call2("coding_job_start", { project: "robot", task: "two", brief: "b" })).status, "requested");
});

test("coding_job_status: queued, then the record: branch, last commit, checks with unknowns, the report cut", async () => {
  const fx = fixture();
  const call = load(fx);
  assert.equal((await call("coding_job_status", { project: "robot" })).status, "none yet");
  assert.match((await call("coding_job_status", { project: "nope" })).reason, /ask Adam to register it/);
  await call("coding_job_start", { project: "robot", task: "add-sensor", brief: "b" });
  const q = await call("coding_job_status", { project: "robot" });
  assert.equal(q.status, "queued");
  assert.equal(q.branch, "jorah/add-sensor");
  const fx2 = fixture();
  const call2 = load(fx2);
  record(fx2, "j0", { task: "old", status: "done", startedAt: "2026-12-01T09:00:00Z" });
  record(fx2, "j1", {
    task: "add-sensor", branch: "jorah/add-sensor", status: "done", hours: 2, base: "new from main", startedAt: "2026-12-02T08:00:00Z", endedAt: "2026-12-02T09:00:00Z",
    commits: [{ sha: "a".repeat(40), message: "first" }, { sha: "b".repeat(40), message: "Add the driver" }],
    ran: { started: true, seconds: 3600, turns: 80, toolUses: null }, exit: { code: 0, timedOut: false },
    gitleaks: { ran: true, findings: [] }, report: { present: true, bytes: 5000, text: "x".repeat(5000) }, problems: [],
  });
  const r = await call2("coding_job_status", { project: "robot" });
  assert.equal(r.status, "done");
  assert.equal(r.branch, "jorah/add-sensor");
  assert.deepEqual(r.last_commit, { sha: "b".repeat(12), message: "Add the driver" });
  assert.equal(r.commits, 2);
  assert.deepEqual(r.checks, { claude_started: true, seconds: 3600, turns: 80, tool_uses: "unknown", exit_code: 0, timed_out: false, secret_scan: "clean", report_written: true, leftovers: "unknown" });
  assert.ok(r.report.startsWith("x".repeat(3000)));
  assert.match(r.report, /cut: 2000 more characters/);
  assert.equal(r.earlier[0].task, "old");
});

test("coding_job_status: leftovers left for review and brief branches the job didn't use are shown", async () => {
  const fx = fixture();
  const call = load(fx);
  record(fx, "j1", {
    task: "sync", branch: "jorah/sync", status: "done", base: "new from main", startedAt: "2026-12-07T08:00:00Z",
    leftover: { where: "the job, on jorah/sync", committed: false, refused: true, files: 30310, bytes: 1 },
    briefBranches: ["jorah/mac-ios-run", 7], problems: ["uncommitted changes left for review: the job, on jorah/sync, 30310 files"],
  });
  const r = await call("coding_job_status", { project: "robot" });
  assert.equal(r.checks.leftovers, "uncommitted changes left for review");
  assert.deepEqual(r.brief_branches_not_used, ["jorah/mac-ios-run"]);
  assert.match(r.problems[0], /^uncommitted changes left for review/);
});

test("coding_job_status: a running record is unknown without a live runner; a record missing everything stays unknown", async () => {
  const fx = fixture();
  const call = load(fx);
  record(fx, "j1", { task: "t", status: "running", startedAt: "2026-12-02T09:00:00Z" });
  const dead = await call("coding_job_status", { project: "robot" });
  assert.equal(dead.status, "unknown");
  assert.match(dead.reason, /no runner holds/);
  assert.equal(dead.commits, "unknown");
  assert.equal(dead.last_commit, "unknown");
  assert.ok(Object.values(dead.checks).every((v) => v === "unknown"));
  assert.equal(dead.report, null);
  liveLock(fx);
  assert.equal((await call("coding_job_status", { project: "robot" })).status, "running");
});

test("the outbox and digest carry a job's end, code-shaped", () => {
  const fx = fixture();
  mkdirSync(join(fx.sdir, "outbox"), { recursive: true });
  writeFileSync(join(fx.sdir, "outbox", "job-j1.json"), JSON.stringify({
    v: 1, run: "job-j1", at: "2026-12-02T09:00:00Z", outcome: "job-killed", problems: ["coding job t killed: stopped at the 2-hour limit"], urgent: [],
    job: { id: "j1", task: "t", branch: "jorah/t", status: "killed", commits: 3, lastCommit: { sha: "c".repeat(40), message: "m" }, report: false },
  }));
  const out = readOutbox(fx.sdir);
  assert.deepEqual(out.items[0].job, { id: "j1", task: "t", branch: "jorah/t", status: "killed", commits: 3, last_commit: "c".repeat(12), report: false });
  const d = buildDigest({ entry: { name: "robot", title: "Robot", level: 0 }, runs: { ok: true, runs: [] }, project: { backlog: { status: "ok", entries: [] }, questions: { status: "ok", entries: [] }, tasks: { status: "ok", entries: [] } }, outbox: out, setup: "done" }, { since: new Date("2026-12-01T10:00:00Z"), now: NOW, timeZone: "Europe/Bratislava" });
  assert.equal(d.coding_jobs.length, 1);
  assert.match(d.line, /1 coding job ended, 0 done/);
});
