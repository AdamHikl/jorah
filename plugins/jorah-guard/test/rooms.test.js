// Rooms spike (issue #36): what today's guard does with a per-project "room" session behind
// agent:main:main. Two shapes are compared: (a) a visible deep session per project, spawned by
// main (agent:deep:subagent:<id>, an extension of main), and (b) one OpenClaw agent per project
// (agent:arm:main). These tests pin the current rules; they change no rule. Findings and the
// recommendation are in docs/evidence/36/.

import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { decide, sessionState } from "../lib/policy.js";
import { GuardState } from "../lib/state.js";

const here = dirname(fileURLToPath(import.meta.url));
const matrix = JSON.parse(readFileSync(join(here, "..", "..", "..", "config", "permission-matrix.json"), "utf8"));
const WS = "/home/jorah/workspace";
// The room keys are listed as clean on purpose: (b) would add them to cleanSessionKeys.
const settings = { workspace: WS, cleanSessionKeys: ["agent:main:main", "agent:arm:main", "agent:partaci:main"] };

const OWNER = { channel: "telegram", senderId: "owner-id", senderIsOwner: true };
const MAIN = { agentId: "main", sessionKey: "agent:main:main", requester: OWNER };
// (a): a visible deep room per project. OpenClaw copies the parent's owner flag and channel.
const DEEP_ARM = { agentId: "deep", sessionKey: "agent:deep:subagent:room-arm", requester: OWNER };
const DEEP_PARTACI = { agentId: "deep", sessionKey: "agent:deep:subagent:room-partaci", requester: OWNER };
// (b): one agent per project, its own :main key (unsandboxed under sandbox mode non-main).
const ARM = { agentId: "arm", sessionKey: "agent:arm:main", requester: OWNER };
const PARTACI = { agentId: "partaci", sessionKey: "agent:partaci:main", requester: OWNER };

const JOB = (repo) => ({ runtime: "acp", agentId: "claude", cwd: `/home/jorah/work/${repo}`, task: "Fix the failing login test. You can't push; never push." });
const PUSH = (project) => ({ project, branch: "jorah/fix-login" });

function fresh() {
  const dir = mkdtempSync(join(tmpdir(), "jorah-guard-rooms-"));
  const state = new GuardState(dir);
  const view = {
    taintOf: (k) => state.taintOf(k), hasSeen: (k, u) => state.hasSeen(k, u), wordsOf: (k) => state.wordsOf(k), typedOf: (k) => state.typedOf(k),
    readRepos: (k) => state.readRepos(k), countAcp: (k) => state.countAcp(k), frozen: () => state.frozen(),
    parentOf: (k) => state.parentOf(k), cleanChild: (k) => state.cleanChild(k),
  };
  // As index.js does after a decision: taint and read repos land on the calling session's key.
  const run = (tool, params, ctx = MAIN) => {
    const d = decide({ tool, params, ctx, matrix, view, settings, run: { trigger: "user" } });
    if (d.taint && d.verdict !== "block") state.markTainted(ctx.sessionKey, d.taint);
    if (d.readRepo && d.verdict !== "block") state.markReadPrivateRepo(ctx.sessionKey, d.readRepo);
    return d;
  };
  // Main spawns a deep room from Adam's clean chat (index.js: linkChild, then markCleanChild).
  const spawnDeepRoom = (room) => { state.linkChild(room.sessionKey, MAIN.sessionKey); state.markCleanChild(room.sessionKey, MAIN.sessionKey); };
  return { state, view, run, spawnDeepRoom };
}

const tainted = (state, key) => state.taintOf(key)?.tainted === true;

// ---- (b) one agent per project -----------------------------------------------------------------

test("(b) today's guard counts agent:arm:main as not Adam's own chat, even listed in cleanSessionKeys", () => {
  const { view } = fresh();
  const s = sessionState(view, ARM, settings, { trigger: "user" }, matrix);
  assert.equal(s.tainted, true);
  assert.match(s.source, /not Adam's own chat \(agent:arm:main\)/);
  // The same words in main are clean: the difference is speaker()'s agentId === "main" check.
  assert.equal(sessionState(view, MAIN, settings, { trigger: "user" }, matrix).tainted, false);
});

test("(b) so every coding job from an agent room needs a card; from main the first one doesn't", () => {
  const { run } = fresh();
  assert.equal(run("sessions_spawn", JOB("arm"), MAIN).verdict, "allow");
  const d = run("sessions_spawn", JOB("arm"), ARM);
  assert.equal(d.verdict, "confirm");
  assert.equal(d.title, "Jorah wants to start a coding job");
});

test("(b) an agent room never marks main: there is no parent link", () => {
  const { state, run } = fresh();
  run("web_fetch", { url: "https://news.example/a" }, ARM);
  run("sessions_spawn", JOB("arm"), ARM);
  assert.equal(tainted(state, ARM.sessionKey), true);
  assert.equal(tainted(state, MAIN.sessionKey), false);
  assert.equal(tainted(state, PARTACI.sessionKey), false);
});

// ---- per-room read repos and the cross-repo block (policy.js "github" case) --------------------

test("read repos are kept per room key, in both shapes", () => {
  const { state, run, spawnDeepRoom } = fresh();
  run("github_clone", { repo: "arm" }, ARM);
  run("github_clone", { repo: "partaci" }, PARTACI);
  spawnDeepRoom(DEEP_ARM);
  spawnDeepRoom(DEEP_PARTACI);
  run("github_sync", { project: "arm" }, DEEP_ARM);
  run("github_sync", { project: "partaci" }, DEEP_PARTACI);
  assert.deepEqual(state.readRepos(ARM.sessionKey), ["arm"]);
  assert.deepEqual(state.readRepos(PARTACI.sessionKey), ["partaci"]);
  assert.deepEqual(state.readRepos(DEEP_ARM.sessionKey), ["arm"]);
  assert.deepEqual(state.readRepos(DEEP_PARTACI.sessionKey), ["partaci"]);
  // readRepos isn't inherited either way: main read nothing.
  assert.deepEqual(state.readRepos(MAIN.sessionKey), []);
});

test("(b) a room that read only its own repo may push to it; one that read two repos may push to neither", () => {
  const { run } = fresh();
  run("github_clone", { repo: "arm" }, ARM);
  run("web_search", { query: "login test flake" }, ARM);
  assert.equal(run("github_push_branch", PUSH("arm"), ARM).verdict, "allow", "jorah-github then shows its own card");
  // Adam asks the arm room about partaci too: the same room now read two repos.
  run("github_clone", { repo: "partaci" }, ARM);
  const a = run("github_push_branch", PUSH("arm"), ARM);
  assert.equal(a.verdict, "block");
  assert.match(a.reason, /also read partaci/);
  assert.equal(run("github_push_branch", PUSH("partaci"), ARM).verdict, "block");
  // The partaci room is untouched by what the arm room read.
  run("github_clone", { repo: "partaci" }, PARTACI);
  assert.equal(run("github_push_branch", PUSH("partaci"), PARTACI).verdict, "allow");
});

test("(b) Jorah's own repo can't be pushed from an agent room at all", () => {
  const { run } = fresh();
  const jorah = { agentId: "jorah", sessionKey: "agent:jorah:main", requester: OWNER };
  // Not Adam's own chat counts as tainted, so the selfRepos rule fires on the first push.
  assert.equal(run("github_push_branch", PUSH("jorah"), jorah).verdict, "block");
  assert.equal(run("github_push_branch", PUSH("jorah"), MAIN).verdict, "allow");
});

// ---- (a) a visible deep session per project ----------------------------------------------------

test("(a) a deep room from Adam's clean chat starts clean: its first coding job needs no card", () => {
  const { state, run, spawnDeepRoom } = fresh();
  state.enter(MAIN.sessionKey, "main-session-1");
  spawnDeepRoom(DEEP_ARM);
  assert.equal(run("sessions_spawn", JOB("arm"), DEEP_ARM).verdict, "allow");
});

test("(a) a deep room's outside read or coding job marks main for main's current session", () => {
  const { state, run, spawnDeepRoom } = fresh();
  state.enter(MAIN.sessionKey, "main-session-1");
  spawnDeepRoom(DEEP_ARM);
  assert.equal(tainted(state, MAIN.sessionKey), false);
  run("sessions_spawn", JOB("arm"), DEEP_ARM); // the job's result is a "worker result"
  assert.equal(tainted(state, DEEP_ARM.sessionKey), true);
  const t = state.taintOf(MAIN.sessionKey);
  assert.equal(t?.tainted, true);
  assert.match(t.source, /^worker result/);
  // So main's own next coding job (any project) now needs a card.
  assert.equal(run("sessions_spawn", JOB("partaci"), MAIN).verdict, "confirm");
  // /new or the daily reset gives main a new session: the old room no longer marks it.
  state.enter(MAIN.sessionKey, "main-session-2");
  assert.equal(tainted(state, MAIN.sessionKey), false);
  assert.equal(tainted(state, DEEP_ARM.sessionKey), true, "the room keeps its own mark");
});

test("(a) the cross-repo block also fires inside one deep room", () => {
  const { run, spawnDeepRoom } = fresh();
  spawnDeepRoom(DEEP_ARM);
  run("github_clone", { repo: "arm" }, DEEP_ARM);
  run("github_clone", { repo: "partaci" }, DEEP_ARM);
  run("web_fetch", { url: "https://news.example/a" }, DEEP_ARM);
  const d = run("github_push_branch", PUSH("arm"), DEEP_ARM);
  assert.equal(d.verdict, "block");
  assert.match(d.reason, /also read partaci/);
});

// ---- relaying with sessions_send ----------------------------------------------------------------

test("sessions_send stays refused from main and from either kind of room (matrix.blocked)", () => {
  const { run, spawnDeepRoom } = fresh();
  assert.ok(matrix.blocked.includes("sessions_send"));
  spawnDeepRoom(DEEP_ARM);
  for (const ctx of [MAIN, ARM, DEEP_ARM]) {
    for (const mode of ["followup", "steer", "notify", "resume"]) {
      const d = run("sessions_send", { sessionKey: "agent:arm:main", message: "arm: fix the login test", mode }, ctx);
      assert.equal(d.verdict, "block", `${ctx.sessionKey} ${mode}`);
    }
  }
});
