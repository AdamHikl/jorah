// Project rooms. The first part is the spike (issue #36): what the guard does with a per-project
// "room" session when no room is registered. Two shapes are compared: (a) a visible deep session
// per project, spawned by main (agent:deep:subagent:<id>, an extension of main), and (b) one
// OpenClaw agent per project (agent:arm:main). Findings are in docs/evidence/36/. The second part
// is stage 1 (issue #37): a room registered in config/rooms.json (lib/rooms.js) is Adam's own chat,
// gets main's rules for its own actions, and is fenced to its own repo, folder, project and sessions.

import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { decide, proactiveRun, sessionState } from "../lib/policy.js";
import { parseRooms } from "../lib/rooms.js";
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

function fresh(s = settings, { careful = null } = {}) {
  const dir = mkdtempSync(join(tmpdir(), "jorah-guard-rooms-"));
  const state = new GuardState(dir);
  const view = {
    taintOf: (k) => state.taintOf(k), hasSeen: (k, u) => state.hasSeen(k, u), wordsOf: (k) => state.wordsOf(k), typedOf: (k) => state.typedOf(k),
    readRepos: (k) => state.readRepos(k), countAcp: (k) => state.countAcp(k), frozen: () => state.frozen(),
    parentOf: (k) => state.parentOf(k), cleanChild: (k) => state.cleanChild(k), careful: () => careful,
  };
  // As index.js does after a decision: taint and read repos land on the calling session's key.
  const run = (tool, params, ctx = MAIN, r = { trigger: "user" }) => {
    const d = decide({ tool, params, ctx, matrix, view, settings: s, run: r });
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
  // /new or the daily reset gives main a new session: the old room, once its run ended, no longer
  // marks it (plan 15 §7 item 11: a room still running would).
  state.childEnded(DEEP_ARM.sessionKey);
  state.enter(MAIN.sessionKey, "main-session-2");
  assert.equal(tainted(state, MAIN.sessionKey), false);
  assert.equal(tainted(state, DEEP_ARM.sessionKey), true, "the room keeps its own mark");
});

test("(a) /new or the HUD's \"+\" (same sessionId, before_reset) ends the room's mark on main too", () => {
  const { state, run, spawnDeepRoom } = fresh();
  state.enter(MAIN.sessionKey, "main-session-1");
  spawnDeepRoom(DEEP_ARM);
  run("sessions_spawn", JOB("arm"), DEEP_ARM);
  assert.match(state.taintOf(MAIN.sessionKey)?.source ?? "", /^worker result/);
  state.childEnded(DEEP_ARM.sessionKey);
  state.reset(MAIN.sessionKey);
  assert.equal(tainted(state, MAIN.sessionKey), false);
  assert.equal(state.cleanChild(DEEP_ARM.sessionKey), true, "the room is still judged by its own record");
  assert.equal(tainted(state, DEEP_ARM.sessionKey), true, "the room keeps its own mark");
  // A room asked after the reset marks main again.
  spawnDeepRoom(DEEP_PARTACI);
  run("sessions_spawn", JOB("partaci"), DEEP_PARTACI);
  assert.equal(tainted(state, MAIN.sessionKey), true);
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

test("sessions_send to another chat stays refused from main and from either kind of room", () => {
  const { run, spawnDeepRoom } = fresh();
  // Only a coding job the chat started itself takes a follow-up (matrix.acpFollowup, test/acp-followup.test.js).
  assert.ok(matrix.acpFollowup.includes("sessions_send") && !matrix.blocked.includes("sessions_send"));
  spawnDeepRoom(DEEP_ARM);
  for (const ctx of [MAIN, ARM, DEEP_ARM]) {
    for (const mode of ["followup", "steer", "notify", "resume"]) {
      const d = run("sessions_send", { sessionKey: "agent:arm:main", message: "arm: fix the login test", mode }, ctx);
      assert.equal(d.verdict, "block", `${ctx.sessionKey} ${mode}`);
    }
  }
});

// ---- stage 1 (issue #37): registered rooms -----------------------------------------------------

const ROOMS = {
  version: 1,
  rooms: {
    arm: { repo: "AdamHikl/jorah-arm", workDir: "/home/jorah/work/jorah-arm", project: "jorah-arm", aliases: ["arm", "arm room"], workspace: "/home/jorah/rooms/arm" },
    partaci: { repo: "AdamHikl/partaci", workDir: "/home/jorah/work/partaci", workspace: "/home/jorah/rooms/partaci" },
  },
};
const parsed = parseRooms(ROOMS, { mainWorkspace: WS });
// No cleanSessionKeys: the default (agent:main:main) stays, and a room needs none.
const roomSettings = { workspace: WS, rooms: parsed.rooms };
const roomed = (opts) => fresh(roomSettings, opts);

const HUD = { channel: "webchat", senderIsOwner: true };
const CLI = { senderIsOwner: true };
const VOICE = { channel: "voice", senderIsOwner: true };
const TYPED = { trigger: "user", hud: "typed" };
const ROOM_HUD = { agentId: "arm", sessionKey: "agent:arm:main", requester: HUD };
const OWN = (repo = "jorah-arm") => JOB(repo);

test("rooms: the repo's config/rooms.json parses with no errors, and arm is the jorah-arm room", () => {
  const live = parseRooms(JSON.parse(readFileSync(join(here, "..", "..", "..", "config", "rooms.json"), "utf8")));
  assert.deepEqual(live.errors, []);
  const arm = live.rooms.get("arm");
  assert.equal(arm.key, "agent:arm:main");
  assert.equal(arm.repo, "adamhikl/jorah-arm");
  assert.equal(arm.workDir, "/home/jorah/work/jorah-arm");
  assert.equal(arm.project, "jorah-arm");
  assert.deepEqual([...arm.aliases], ["arm", "arm room"]);
  assert.deepEqual(parsed.errors, []);
  assert.equal(parsed.rooms.get("partaci").project, null);
});

test("rooms: a bad room is left out with a reason, so a typo never widens what an agent may do", () => {
  const base = { repo: "AdamHikl/x", workDir: "/home/jorah/work/x", workspace: "/home/jorah/rooms/x" };
  const bad = {
    main: base, deep: base, background: base, reader: base, claude: base, jorah: base, "Bad Id": base,
    r1: { ...base, repo: "noslash" }, r2: { ...base, repo: "a/b/c" }, r3: { ...base, repo: "a/.." },
    r4: { ...base, workDir: "/home/jorah/work" }, r5: { ...base, workDir: "/home/jorah/work/a/b" }, r6: { ...base, workDir: "/home/jorah/other/x" },
    r7: { ...base, workDir: "/home/jorah/work/x/../y/z" },
    r8: { ...base, workspace: WS }, r9: { ...base, workspace: `${WS}/rooms/x` }, r10: { ...base, workspace: "/home/jorah" },
    r11: { ...base, workspace: "/home/jorah/work/x" }, r12: { ...base, workspace: "rooms/x" }, r13: { ...base, workspace: "/tmp/x" },
    r14: { ...base, project: "Not A Project" }, r15: { ...base, aliases: ["ok", "no;way"] }, r16: "not an object",
  };
  const { rooms, errors } = parseRooms({ version: 1, rooms: bad }, { mainWorkspace: WS });
  assert.equal(rooms.size, 0);
  assert.equal(errors.length, Object.keys(bad).length);
  // Two rooms can't share a repo, folder or workspace: the first one stays.
  const dup = parseRooms({ version: 1, rooms: { a: base, b: { ...base, workspace: "/home/jorah/rooms/y" }, c: { ...base, repo: "AdamHikl/y", workDir: "/home/jorah/work/y" } } });
  assert.deepEqual([...dup.rooms.keys()], ["a"]);
  assert.equal(dup.errors.length, 2);
  for (const json of [null, {}, { version: 2, rooms: {} }, { version: 1, rooms: [] }]) {
    const r = parseRooms(json);
    assert.equal(r.rooms.size, 0);
    assert.equal(r.errors.length, 1);
  }
});

test("rooms: a room's own chat is Adam's own chat: Telegram, the HUD's typing and the PC's CLI", () => {
  const { view } = roomed();
  assert.equal(sessionState(view, ARM, roomSettings, { trigger: "user" }, matrix).tainted, false);
  assert.equal(sessionState(view, ROOM_HUD, roomSettings, TYPED, matrix).tainted, false);
  assert.equal(sessionState(view, { ...ARM, requester: CLI }, roomSettings, { trigger: "user" }, matrix).tainted, false);
  // HUD typing doesn't count when hudTypingIsAdam is off, as in main.
  assert.equal(sessionState(view, ROOM_HUD, { ...roomSettings, hudTypingIsAdam: false }, TYPED, matrix).tainted, true);
  // Main stays Adam's own chat next to the rooms.
  assert.equal(sessionState(view, MAIN, roomSettings, { trigger: "user" }, matrix).tainted, false);
});

test("rooms: so the room's first coding job in its own folder needs no card (the spike's card is gone)", () => {
  assert.equal(roomed().run("sessions_spawn", OWN(), ARM).verdict, "allow");
  assert.equal(roomed().run("sessions_spawn", { ...OWN(), cwd: "/home/jorah/work/jorah-arm/firmware" }, ROOM_HUD, TYPED).verdict, "allow");
  // Its result marks the room, so the next job is a card, as in main.
  const { run } = roomed();
  run("sessions_spawn", OWN(), ARM);
  assert.equal(run("sessions_spawn", OWN(), ARM).verdict, "confirm");
});

test("rooms: only the exact room key, run by the room's agent: a + chat, a child or another agent stays untrusted", () => {
  const { view } = roomed();
  const untrusted = [
    [{ agentId: "arm", sessionKey: "agent:arm:dashboard:5f1c", requester: HUD }, TYPED],
    [{ agentId: "arm", sessionKey: "agent:arm:telegram:direct:1", requester: OWNER }, { trigger: "user" }],
    [ARM, { trigger: "user", child: true }],
    [ROOM_HUD, { ...TYPED, child: true }],
    [{ agentId: "main", sessionKey: "agent:arm:main", requester: OWNER }, { trigger: "user" }],
    [{ agentId: "partaci", sessionKey: "agent:arm:main", requester: OWNER }, { trigger: "user" }],
    [{ agentId: "arm", sessionKey: "agent:arm:subagent:x", requester: OWNER }, { trigger: "user" }],
    [{ agentId: "arm", sessionKey: "agent:arm:main", requester: { channel: "telegram", senderIsOwner: true } }, { trigger: "user" }],
    [{ agentId: "arm", sessionKey: "agent:arm:main", requester: { channel: "telegram", senderId: "x", senderIsOwner: false } }, { trigger: "user" }],
    [{ agentId: "arm", sessionKey: "agent:arm:main", requester: { channel: "whatsapp", senderId: "x", senderIsOwner: true } }, { trigger: "user" }],
    [{ ...ROOM_HUD }, { trigger: "user", hud: "unknown" }],
    [{ ...ROOM_HUD }, { trigger: "user", hud: "http" }],
  ];
  for (const [ctx, r] of untrusted) assert.equal(sessionState(view, ctx, roomSettings, r, matrix).tainted, true, `${ctx.agentId} ${ctx.sessionKey} ${JSON.stringify(r)}`);
});

test("rooms: a room key in cleanSessionKeys alone still changes nothing (the registry decides)", () => {
  const { view } = fresh();
  assert.equal(sessionState(view, ARM, settings, { trigger: "user" }, matrix).tainted, true);
  // An unregistered agent with a registry loaded is not a room either.
  const other = { agentId: "mizyun", sessionKey: "agent:mizyun:main", requester: OWNER };
  assert.equal(sessionState(roomed().view, other, roomSettings, { trigger: "user" }, matrix).tainted, true);
});

test("rooms: voice and drive mode in a room keep their own rules", () => {
  const { view, run } = roomed();
  const voice = sessionState(view, { ...ARM, requester: VOICE }, roomSettings, { trigger: "user" }, matrix);
  assert.equal(voice.voice, true);
  assert.equal(voice.tainted, true);
  assert.match(voice.source, /asked by voice/);
  const spoken = sessionState(view, ROOM_HUD, roomSettings, { trigger: "user", hud: "spoken" }, matrix);
  assert.equal(spoken.voice, true);
  assert.equal(spoken.tainted, true);
  const drive = sessionState(view, ROOM_HUD, roomSettings, { trigger: "user", hud: "drive" }, matrix);
  assert.equal(drive.tainted, true);
  assert.match(drive.source, /drive mode/);
  // A coding job asked by voice gets a voice card, never the second check.
  const d = run("sessions_spawn", OWN(), { ...ARM, requester: VOICE });
  assert.equal(d.verdict, "confirm");
  assert.equal(d.second, undefined);
});

test("rooms: after outside text a room's coding job is a card the second check may pass, as in main", () => {
  const { run } = roomed();
  run("web_fetch", { url: "https://news.example/a" }, ARM);
  const d = run("sessions_spawn", OWN(), ARM);
  assert.equal(d.verdict, "confirm");
  assert.equal(d.second?.kind, "coding job");
  assert.equal(d.second?.cwd, "/home/jorah/work/jorah-arm");
});

test("rooms fence: coding jobs only in the room's own folder; never deep, background or another agent", () => {
  const { run } = roomed();
  const refused = [
    OWN("partaci"), OWN("jorah"), OWN("jorah-arm-old"), { ...OWN(), cwd: "/home/jorah/work/jorah-arm/../partaci" },
    { ...OWN(), cwd: "/home/jorah/work" }, { ...OWN(), cwd: "/home/jorah/workspace" }, { ...OWN(), cwd: undefined }, { ...OWN(), cwd: 7 },
    { agentId: "deep", task: "Think about the arm's gripper." }, { agentId: "background", task: "Run the tests." },
    { runtime: "subagent", agentId: "arm", task: "x" }, { agentId: "partaci", task: "x" },
  ];
  for (const p of refused) {
    const d = run("sessions_spawn", p, ARM);
    assert.equal(d.verdict, "block", JSON.stringify(p));
    assert.match(d.reason, /arm room/);
  }
});

test("rooms fence: GitHub tools name only the room's own repo, as its folder, name or owner/name", () => {
  for (const [tool, p] of [["github_clone", { repo: "jorah-arm" }], ["github_clone", { repo: "AdamHikl/jorah-arm" }], ["github_clone", { repo: "adamhikl/JORAH-ARM" }],
    ["github_sync", { project: "jorah-arm" }], ["github_branch_report", { project: "jorah-arm", branch: "jorah/x" }], ["github_list_repos", {}],
    ["github_push_branch", PUSH("jorah-arm")], ["github_open_pr", { project: "jorah-arm", branch: "jorah/x", title: "Fix" }]]) {
    assert.equal(roomed().run(tool, p, ARM).verdict, "allow", `${tool} ${JSON.stringify(p)}`); // a push: jorah-github then shows its own card
  }
  const { run } = roomed();
  run("github_clone", { repo: "jorah-arm" }, ARM);
  assert.equal(run("github_push_branch", PUSH("jorah-arm"), ARM).verdict, "allow");
  const refused = [
    ["github_clone", { repo: "partaci" }], ["github_clone", { repo: "AdamHikl/partaci" }], ["github_clone", { repo: "someone/jorah-arm" }], ["github_clone", { repo: "jorah" }],
    ["github_clone", {}], ["github_clone", { repo: "" }], ["github_clone", { repo: "jorah-arm", project: "partaci" }],
    ["github_sync", { project: "partaci" }], ["github_branch_report", { project: "partaci", branch: "main" }],
    ["github_push_branch", PUSH("partaci")], ["github_push_branch", PUSH("jorah")], ["github_push_branch", { branch: "jorah/x" }],
    ["github_open_pr", { project: "partaci", branch: "jorah/x" }],
  ];
  for (const [tool, p] of refused) assert.equal(run(tool, p, ARM).verdict, "block", `${tool} ${JSON.stringify(p)}`);
});

test("rooms fence: the cross-repo rule stays the backstop; a room's read repos hold only its own", () => {
  const { state, run } = roomed();
  run("github_clone", { repo: "jorah-arm" }, ARM);
  run("github_clone", { repo: "partaci" }, ARM); // refused, so not recorded
  run("web_fetch", { url: "https://news.example/a" }, ARM);
  assert.deepEqual(state.readRepos(ARM.sessionKey), ["jorah-arm"]);
  assert.equal(run("github_push_branch", PUSH("jorah-arm"), ARM).verdict, "allow");
  // If another repo is ever recorded for the room (an older state file), the github case still refuses.
  state.markReadPrivateRepo(ARM.sessionKey, "partaci");
  const d = run("github_push_branch", PUSH("jorah-arm"), ARM);
  assert.equal(d.verdict, "block");
  assert.match(d.reason, /also read partaci/);
});

test("rooms fence: Project mode tools reach only the room's own project; new projects start from main", () => {
  const { run } = roomed();
  assert.equal(run("project_note", { project: "jorah-arm", text: "The gripper arrives Friday." }, ARM).verdict, "allow");
  assert.equal(run("project_status", { project: "jorah-arm" }, ARM).verdict, "allow");
  assert.equal(run("project_list", {}, ARM).verdict, "allow");
  assert.equal(run("project_connect", { project: "jorah-arm", repo: "AdamHikl/jorah-arm" }, ARM).verdict, "confirm");
  for (const [tool, p] of [["project_note", { project: "partaci", text: "x" }], ["project_status", { project: "mizyun" }], ["project_digest", { project: "partaci" }],
    ["project_answer", {}], ["project_start", { name: "jorah-arm-2" }], ["project_connect", { project: "jorah-arm", repo: "AdamHikl/partaci" }],
    ["project_run_now", { project: "JORAH-ARM-X" }], ["coding_job_start", { project: "partaci", task: "x", brief: "x" }], ["coding_job_status", { project: "partaci" }]]) {
    assert.equal(run(tool, p, ARM).verdict, "block", `${tool} ${JSON.stringify(p)}`);
  }
  // A room with no project in Project mode has none of these tools.
  const partaci = { agentId: "partaci", sessionKey: "agent:partaci:main", requester: OWNER };
  assert.equal(run("project_status", { project: "partaci" }, partaci).verdict, "block");
  // Main keeps every project.
  assert.equal(run("project_note", { project: "partaci", text: "x" }, MAIN).verdict, "allow");
});

test("rooms fence: session tools see only the room's own sessions and the jobs it started", () => {
  const { state, run } = roomed();
  const job = "agent:claude:acp:7d1e";
  state.linkChild(job, ARM.sessionKey);
  state.linkChild("agent:claude:acp:sub", job);
  state.linkChild("agent:claude:acp:main-job", MAIN.sessionKey);
  for (const k of ["agent:arm:main", "agent:arm:dashboard:5f1c", job, "agent:claude:acp:sub"]) {
    assert.equal(run("sessions_history", { sessionKey: k }, ARM).verdict, "allow", k);
  }
  assert.equal(run("sessions_list", {}, ARM).verdict, "allow");
  for (const [tool, p] of [["sessions_history", { sessionKey: "agent:main:main" }], ["sessions_history", { sessionKey: "agent:partaci:main" }],
    ["sessions_history", { sessionKey: "agent:claude:acp:main-job" }], ["sessions_history", { key: "agent:deep:subagent:x" }],
    ["sessions_search", { query: "x", sessionKeys: ["agent:arm:main", "agent:main:main"] }], ["session_status", { sessionKey: "agent:main:main" }],
    ["subagents", { target: "agent:background:main" }]]) {
    const d = run(tool, p, ARM);
    assert.equal(d.verdict, "block", `${tool} ${JSON.stringify(p)}`);
    assert.match(d.reason, /its own sessions/);
  }
});

test("rooms fence: files never in another project's folder; writes only in the room's workspace or folder", () => {
  const { run } = roomed();
  for (const p of [{ path: "notes.md" }, { path: "/home/jorah/work/jorah-arm/README.md" }, { path: "~/work/jorah-arm/src" }, { file_path: "/home/jorah/rooms/arm/AGENTS.md" }]) {
    assert.equal(run("read", p, ARM).verdict, "allow", JSON.stringify(p));
  }
  for (const [tool, p] of [["read", { path: "/home/jorah/work/partaci/README.md" }], ["read", { path: "~/work/partaci/x" }], ["read", { path: "../../work/partaci/x" }],
    ["read", { path: "/home/jorah/work/jorah-arm/../partaci/x" }], ["ls", { path: "/home/jorah/work" }], ["ls", { dir: "~/work/" }],
    ["read", { paths: ["/home/jorah/work/jorah-arm/a", "/home/jorah/work/partaci/b"] }], ["view_image", { path: "/home/jorah/work/partaci/a.png" }]]) {
    assert.equal(run(tool, p, ARM).verdict, "block", `${tool} ${JSON.stringify(p)}`);
  }
  // Writes in the room's workspace or its own folder are decided as main's are (clean: allowed).
  for (const p of [{ path: "notes/today.md", content: "x" }, { path: "/home/jorah/work/jorah-arm/TODO.md", content: "x" }]) {
    assert.equal(run("write", p, ARM).verdict, "allow", JSON.stringify(p));
  }
  for (const [tool, p] of [["write", { path: "/home/jorah/workspace/MEMORY.md", content: "x" }], ["write", { path: "../../workspace/AGENTS.md", content: "x" }],
    ["write", { path: "../../../../home/jorah/workspace/AGENTS.md", content: "x" }], ["write", { path: "/tmp/x", content: "x" }],
    ["write", { path: "/home/jorah/work/partaci/x", content: "x" }], ["edit", { file_path: "/home/jorah/rooms/partaci/AGENTS.md", old_string: "a", new_string: "b" }],
    ["apply_patch", { input: "*** Begin Patch\n*** Add File: notes/a.md\n+x\n*** Update File: /home/jorah/workspace/SOUL.md\n+y\n*** End Patch" }],
    ["apply_patch", { input: "*** Begin Patch\n*** Update File: notes/a.md\n*** Move to: ../partaci/a.md\n*** End Patch" }]]) {
    assert.equal(run(tool, p, ARM).verdict, "block", `${tool} ${JSON.stringify(p)}`);
  }
});

// The memory contract (2026-11-30) made SOUL.md, AGENTS.md and DEEP.md red lines: blocked, in a
// room's workspace too. The other rules files (IDENTITY.md, HEARTBEAT.md) stay a card.
test("rooms: the room's own AGENTS.md is a red line (blocked); its other rules files are always a card", () => {
  const { run } = roomed();
  for (const p of [{ path: "AGENTS.md", content: "x" }, { path: "/home/jorah/rooms/arm/AGENTS.md", content: "x" }, { path: "./SOUL.md", content: "x" }]) {
    const d = run("write", p, ARM);
    assert.equal(d.verdict, "block", JSON.stringify(p));
    assert.match(d.reason, /red line/);
  }
  for (const p of [{ path: "IDENTITY.md", content: "x" }, { path: "/home/jorah/rooms/arm/HEARTBEAT.md", content: "x" }]) {
    const d = run("write", p, ARM);
    assert.equal(d.verdict, "confirm", JSON.stringify(p));
    assert.equal(d.title, "Jorah wants to change its own rules");
  }
});

test("rooms: a room has no shell (its :main session isn't sandboxed)", () => {
  const { run } = roomed();
  for (const tool of ["exec", "process"]) {
    const d = run(tool, { command: "ls" }, ARM);
    assert.equal(d.verdict, "block");
    assert.match(d.reason, /arm room has no shell; a coding job in \/home\/jorah\/work\/jorah-arm/);
  }
});

test("rooms: careful mode covers a room's writes", () => {
  const { run } = roomed({ careful: "2026-11-30T20:00:00Z" });
  const d = run("project_note", { project: "jorah-arm", text: "x" }, ARM);
  assert.equal(d.verdict, "confirm");
  assert.match(d.description, /Careful mode is on/);
  assert.equal(run("project_status", { project: "jorah-arm" }, ARM).verdict, "allow");
});

test("rooms: a room run with no requester and no trigger, or a cron run, is proactive and can't message Adam", () => {
  const { run } = roomed();
  const bare = { agentId: "arm", sessionKey: "agent:arm:main" };
  assert.equal(proactiveRun({ ctx: bare, run: {}, matrix, settings: roomSettings }).proactive, true);
  assert.equal(proactiveRun({ ctx: ARM, run: { trigger: "user" }, matrix, settings: roomSettings }).proactive, false);
  assert.equal(run("message", { text: "hi" }, bare, {}).verdict, "block");
  assert.equal(run("message", { text: "hi" }, ARM, { trigger: "cron" }).verdict, "block");
  assert.equal(run("message", { text: "hi" }, ARM).verdict, "allow");
});

test("rooms: a room never marks main, and main reading a room's transcript marks main as before", () => {
  const { state, run } = roomed();
  state.enter(MAIN.sessionKey, "main-session-1");
  run("web_fetch", { url: "https://news.example/a" }, ARM);
  run("sessions_spawn", OWN(), ARM);
  assert.equal(tainted(state, ARM.sessionKey), true);
  assert.equal(tainted(state, MAIN.sessionKey), false);
  assert.equal(tainted(state, "agent:partaci:main"), false);
  assert.equal(run("sessions_spawn", OWN("partaci"), MAIN).verdict, "allow", "main's own first job still needs no card");
  run("sessions_history", { sessionKey: ARM.sessionKey }, MAIN);
  assert.equal(tainted(state, MAIN.sessionKey), true);
});

test("every agent's own :main session gets main's rules, room or not: no shell outside a sandbox", () => {
  const { run } = roomed();
  const bgMain = { agentId: "background", sessionKey: "agent:background:main", requester: OWNER };
  assert.equal(run("exec", { command: "ls" }, bgMain).verdict, "block");
  // background's sandboxed sessions keep their shell.
  assert.equal(run("exec", { command: "ls" }, { agentId: "background", sessionKey: "agent:background:subagent:x" }).verdict, "allow");
  // An unregistered agent's :main session: no shell either.
  assert.equal(run("exec", { command: "ls" }, { agentId: "mizyun", sessionKey: "agent:mizyun:main", requester: OWNER }).verdict, "block");
});
