// Project rooms (issue #37, stage 1 of the #36 spike). A room is one OpenClaw agent per project
// whose own main session, agent:<room>:main, is where Adam talks about that project from the Mac
// HUD and by voice. The registry (config/rooms.json, deployed to /opt/jorah/config/rooms.json and
// named by the guard's roomsFile setting) says which agents are rooms and what each may touch.
//
// What the guard does with a room (lib/policy.js):
// - Trust: only the exact key agent:<room>:main, run by agent <room>, counts as Adam's own chat, on
//   the same terms as agent:main:main (HUD typing, the PC's CLI; voice keeps voice rules). A "+"
//   chat or a child of the room doesn't. cleanSessionKeys is not used for rooms.
// - The room acts as main for its own actions: under sandbox mode "non-main" its :main session
//   isn't sandboxed, so no shell, file-write checks (its own AGENTS.md is a rules file) and careful
//   mode, and a run with no requester and no trigger counts as proactive.
// - The fence below: a room touches only its own repo, folder and project.
// - A room never marks main: nothing links the two. It can't ask deep (an extension of main).

import { posix } from "node:path";

export const WORK_ROOT = "/home/jorah/work";
const HOME = "/home/jorah";
const ID = /^[a-z][a-z0-9-]{0,39}$/;
// Agents that already have a meaning to the guard or the config can't be rooms.
const RESERVED = new Set(["main", "deep", "background", "reader", "claude", "codex", "gemini", "jorah"]);
const OWNER = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/;
const NAME = /^[A-Za-z0-9._-]{1,100}$/;
const PROJECT = /^[a-z0-9][a-z0-9-]{0,62}$/;
const ALIAS = /^[a-z][a-z0-9 -]{0,39}$/;

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const norm = (p) => posix.normalize(String(p).replace(/^~(?=\/|$)/, HOME)).replace(/\/+$/, "") || "/";
const under = (p, dir) => p === dir || p.startsWith(`${dir}/`);

// The registry, checked. A room with a bad field is left out (and named in errors), so a typo never
// widens what an agent may do: an agent that isn't a room keeps today's rules.
export function parseRooms(json, { mainWorkspace = `${HOME}/workspace` } = {}) {
  const rooms = new Map();
  const errors = [];
  if (!isObj(json) || json.version !== 1 || !isObj(json.rooms)) return { rooms, errors: ["rooms file: needs version 1 and a rooms object"] };
  const seen = { folder: new Set(), repo: new Set(), workspace: new Set() };
  for (const [id, r] of Object.entries(json.rooms)) {
    const bad = (why) => errors.push(`room ${String(id).slice(0, 40)}: ${why}`);
    if (!ID.test(id) || RESERVED.has(id)) { bad("the id must be lower-case letters, digits and dashes, and not a reserved agent"); continue; }
    if (!isObj(r)) { bad("not an object"); continue; }
    const [owner, name, extra] = String(r.repo ?? "").split("/");
    if (extra !== undefined || !OWNER.test(owner ?? "") || !NAME.test(name ?? "") || name === "." || name === "..") { bad("repo must be owner/name"); continue; }
    const workDir = typeof r.workDir === "string" ? norm(r.workDir) : "";
    const folder = posix.basename(workDir);
    if (posix.dirname(workDir) !== WORK_ROOT || !NAME.test(folder) || folder === "." || folder === "..") { bad(`workDir must be one folder directly under ${WORK_ROOT}`); continue; }
    const workspace = typeof r.workspace === "string" ? norm(r.workspace) : "";
    if (!posix.isAbsolute(workspace) || !under(workspace, HOME) || workspace === HOME || under(workspace, WORK_ROOT)
      || under(workspace, norm(mainWorkspace)) || under(norm(mainWorkspace), workspace)) {
      bad(`workspace must be its own folder under ${HOME}, outside ~/work and main's workspace`); continue;
    }
    const project = r.project === undefined || r.project === null ? null : String(r.project);
    if (project !== null && !PROJECT.test(project)) { bad("project must be a jorah-projects name"); continue; }
    const aliases = Array.isArray(r.aliases) ? r.aliases.map((a) => String(a).trim().toLowerCase()) : [];
    if (aliases.some((a) => !ALIAS.test(a))) { bad("aliases must be short lower-case words"); continue; }
    const repo = `${owner}/${name}`.toLowerCase();
    if (seen.folder.has(folder) || seen.repo.has(repo) || seen.workspace.has(workspace)) { bad("another room already has this repo, folder or workspace"); continue; }
    seen.folder.add(folder); seen.repo.add(repo); seen.workspace.add(workspace);
    rooms.set(id, Object.freeze({ id, key: `agent:${id}:main`, repo, repoName: name.toLowerCase(), folder, workDir, workspace, project, aliases: Object.freeze([id, ...aliases.filter((a) => a !== id)]) }));
  }
  return { rooms, errors };
}

// The room an agent is, or null. settings.rooms is the Map parseRooms returned.
export function roomFor(settings, agentId) {
  const rooms = settings?.rooms;
  if (!(rooms instanceof Map) || typeof agentId !== "string") return null;
  return rooms.get(agentId.toLowerCase()) ?? null;
}

// Adam's own chat in a room: the exact key, run by the room's own agent.
export function isRoomChat(settings, agentId, sessionKey) {
  const room = roomFor(settings, agentId);
  return !!room && sessionKey === room.key;
}

// The same repo as the room's: "name" (the folder jorah-github uses) or "owner/name".
function sameRepo(value, room) {
  const v = String(value ?? "").trim().toLowerCase();
  if (!v) return false;
  return v.includes("/") ? v === room.repo : v === room.repoName || v === room.folder.toLowerCase();
}

const FILE_KEYS = ["path", "file_path", "filePath", "file", "target", "dir", "directory", "cwd"];
function pathsIn(params, derived) {
  const out = [];
  for (const k of FILE_KEYS) if (typeof params[k] === "string") out.push(params[k]);
  for (const k of ["paths", "files"]) if (Array.isArray(params[k])) for (const p of params[k]) if (typeof p === "string") out.push(p);
  if (Array.isArray(derived)) for (const p of derived) if (typeof p === "string") out.push(p);
  return out;
}
// Where a path points, from the room's workspace (OpenClaw resolves relative paths there).
const resolveIn = (p, room) => norm(posix.isAbsolute(p.replace(/^~(?=\/|$)/, HOME)) ? p : posix.join(room.workspace, p));

const SESSION_TOOLS = new Set(["sessions_history", "sessions_search", "sessions_list", "session_status", "sessions_yield", "sessions_send", "subagents"]);
const FILE_READS = new Set(["read", "ls", "view_image"]);
const FILE_WRITES = new Set(["write", "edit", "apply_patch"]);

// Why a room may not make this call, or null. Checked before every other rule for a room's
// agent (any of its sessions); the policy's own rules then apply as for main.
// writePaths: the paths a write touches (policy.targetPaths, before it makes them relative).
export function roomFence({ tool, params = {}, room, derivedPaths, writePaths = [], view = {} }) {
  const p = isObj(params) ? params : {};
  const own = `the ${room.id} room`;

  // GitHub: only the room's own repo, by name, owner/name or its folder under ~/work.
  if (tool.startsWith("github_") && tool !== "github_list_repos") {
    const named = [p.repo, p.project].filter((v) => v !== undefined);
    if (named.length === 0) return `${tool} from ${own} must name its repo (${room.repoName})`;
    if (!named.every((v) => sameRepo(v, room))) return `${own} works only on ${room.repo}; ask about other repos in main or in their own room`;
  }

  // Project mode: only the room's own project. New projects start from main. The runner's coding
  // jobs (coding_job_start, coding_job_status) name a project too, so the same fence holds.
  if ((tool.startsWith("project_") && tool !== "project_list") || tool.startsWith("coding_job_")) {
    if (tool === "project_start") return `new projects start from main, not from ${own}`;
    if (room.project === null) return `${own} has no project in Project mode`;
    if (String(p.project ?? "").toLowerCase() !== room.project) return `${own} works only on the ${room.project} project`;
    if (p.repo !== undefined && !sameRepo(p.repo, room)) return `${own} works only on ${room.repo}`;
  }

  // Jobs: only Claude Code (or another coding runtime) in the room's own folder. Not deep (an
  // extension of main, outside the fence), not background, not another agent.
  if (tool === "sessions_spawn") {
    if (p.runtime !== "acp") return `${own} starts only coding jobs in ${room.workDir}; ask main for other help`;
    const cwd = typeof p.cwd === "string" ? norm(p.cwd) : "";
    if (!cwd || !under(cwd, room.workDir)) return `${own} starts coding jobs only in ${room.workDir}`;
  }

  // Sessions: only the room's own sessions and the jobs it started.
  if (SESSION_TOOLS.has(tool)) {
    const ownTree = (k) => {
      if (k.startsWith(`agent:${room.id}:`)) return true;
      let parent = view.parentOf?.(k) ?? null;
      for (let i = 0; parent && i < 10; i++, parent = view.parentOf?.(parent) ?? null) if (parent === room.key) return true;
      return false;
    };
    const keys = Object.values(p).flatMap((v) => (Array.isArray(v) ? v : [v])).filter((v) => typeof v === "string" && v.startsWith("agent:"));
    if (keys.some((k) => !ownTree(k))) return `${own} reads only its own sessions and the jobs it started`;
  }

  // Files: never another project's folder under ~/work; writes only in the room's own workspace or
  // its folder (a coding job does the real work there).
  if (FILE_READS.has(tool) || FILE_WRITES.has(tool)) {
    const paths = FILE_WRITES.has(tool) ? writePaths : pathsIn(p, derivedPaths);
    const abs = paths.filter((x) => typeof x === "string" && !/^[a-z][a-z0-9+.-]*:/i.test(x)).map((x) => resolveIn(x, room));
    if (abs.some((x) => under(x, WORK_ROOT) && !under(x, room.workDir))) return `${own} touches only its own folder, ${room.workDir}`;
    if (FILE_WRITES.has(tool) && abs.some((x) => !under(x, room.workspace) && !under(x, room.workDir))) {
      return `${own} writes only in its workspace (${room.workspace}) and ${room.workDir}`;
    }
  }
  return null;
}
