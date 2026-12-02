// The checks and git plumbing behind Jorah's GitHub tools. No OpenClaw imports, so it tests alone.
//
// Safety model:
// - Any repo of Adam's GitHub account (config `owner`) can be cloned and synced, read-only.
// - Only branches named jorah/<something> are pushed, never forced, and only after a live check
//   that the repo's rulesets confine the App to jorah/** (checkRules). A repo without them is
//   sync-only: "this repo isn't protected yet".
// - The work repo was written by a sandboxed Claude Code session, so it is untrusted: its hooks and
//   .git/config could run code or redirect the push. Nothing runs inside it except a fetch *from*
//   it into a mirror this plugin owns (git treats serving a fetch from an untrusted repo as safe).
//   The push runs from that mirror, with hooks off, no credential helper and the token supplied
//   through GIT_ASKPASS to that one process.
// - GitHub rulesets on each repo enforce jorah/** server-side too (scripts/github/protect-repo.sh).
// - A clone in ~/work comes from the plugin's mirror, never from GitHub straight into the work
//   folder, so no token or network is ever used inside a folder the sandbox can write.

import { execFile } from "node:child_process";
import { createSign, randomBytes } from "node:crypto";
import { appendFileSync, closeSync, constants as fsc, lstatSync, openSync, readSync, mkdirSync, readFileSync, realpathSync, rmSync, statSync, writeFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import { promisify } from "node:util";
import { shapeFiles } from "./shape.js";

const run = promisify(execFile);

export const DEFAULTS = Object.freeze({
  keyFile: "/home/jorah/.config/jorah-github/app.pem",
  workDir: "/home/jorah/work",
  mirrorDir: "/home/jorah/.jorah-github/mirrors",
  // Project mode (services/jorah-projects): the runner sets pushBlocked in its state.json after a
  // gitleaks finding or a scan that couldn't run; pushes and pull requests refuse until it's cleared.
  projectsRegistry: "/home/jorah/.config/jorah-projects/projects.json",
  projectsStateDir: "/home/jorah/.jorah-projects",
  // Level 2's standing push grant (docs/plan/11-project-mode.md section 6, WS5, issue #19). Off
  // until Adam's written yes after the P5 guard review and a week at level 1 without incident.
  standingGrant: false,
  guardStateDir: "/home/jorah/.jorah-guard",
  selfRepos: ["jorah"],
});

const BRANCH = /^jorah\/[A-Za-z0-9][A-Za-z0-9._-]*(\/[A-Za-z0-9][A-Za-z0-9._-]*)*$/;
const REPO = /^[A-Za-z0-9-]+\/[A-Za-z0-9._-]+$/;
const PROJECT = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const OWNER = /^[A-Za-z0-9-]+$/;

export function settings(pluginConfig = {}) {
  const owner = pluginConfig.owner == null ? "" : String(pluginConfig.owner);
  if (owner && !OWNER.test(owner)) throw new Error("jorah-github: owner must be a GitHub account name");
  const repos = pluginConfig.repos && typeof pluginConfig.repos === "object" ? pluginConfig.repos : {};
  for (const [project, repo] of Object.entries(repos)) {
    if (!PROJECT.test(project) || typeof repo !== "string" || !REPO.test(repo)) throw new Error(`jorah-github: bad repos entry ${project}`);
    if (owner && repo.split("/")[0].toLowerCase() !== owner.toLowerCase()) throw new Error(`jorah-github: repos entry ${project} isn't ${owner}'s`);
  }
  const appId = String(pluginConfig.appId ?? "");
  if (appId && !/^[0-9]+$/.test(appId)) throw new Error("jorah-github: appId must be the App's number");
  return {
    appId,
    keyFile: pluginConfig.keyFile ?? DEFAULTS.keyFile,
    workDir: pluginConfig.workDir ?? DEFAULTS.workDir,
    mirrorDir: pluginConfig.mirrorDir ?? DEFAULTS.mirrorDir,
    projectsRegistry: pluginConfig.projectsRegistry ?? DEFAULTS.projectsRegistry,
    projectsStateDir: pluginConfig.projectsStateDir ?? DEFAULTS.projectsStateDir,
    standingGrant: pluginConfig.standingGrant === true,
    guardStateDir: pluginConfig.guardStateDir ?? DEFAULTS.guardStateDir,
    selfRepos: Array.isArray(pluginConfig.selfRepos) ? pluginConfig.selfRepos.map((r) => String(r).toLowerCase()) : DEFAULTS.selfRepos,
    owner,
    repos,
  };
}

/**
 * Checks a project name. Returns {project, repo}. The repos map wins (a folder named differently
 * from its repo); otherwise the folder name is the repo name under the configured owner.
 */
export function checkProject(config, project) {
  if (typeof project !== "string" || !PROJECT.test(project)) throw new Error("project must be a folder name under ~/work");
  const repo = config.repos[project] ?? (config.owner ? `${config.owner}/${project}` : undefined);
  if (!repo || !REPO.test(repo)) throw new Error(`${project} isn't one of Adam's repos Jorah may work on`);
  return { project, repo };
}

/** For github_clone: "robot_tour" or "AdamHikl/robot_tour" (the owner's only). */
export function checkCloneName(config, name) {
  if (typeof name !== "string") throw new Error("repo must be a repo name, e.g. robot_tour");
  let project = name;
  if (name.includes("/")) {
    const [owner, rest] = name.split("/", 2);
    if (!config.owner || owner.toLowerCase() !== config.owner.toLowerCase() || name.split("/").length !== 2) {
      throw new Error(`only ${config.owner || "the configured owner"}'s repos can be cloned`);
    }
    project = rest;
  }
  return checkProject(config, project);
}

/** Checks a request. Returns {project, repo, branch, source} or throws with a reason Jorah can say. */
export function check(config, { project, branch }) {
  const { repo } = checkProject(config, project);
  if (typeof branch !== "string" || !BRANCH.test(branch) || branch.includes("..") || branch.endsWith(".lock")) {
    throw new Error("only branches named jorah/<task> can be pushed");
  }
  const work = realpathSync(config.workDir);
  const source = realpathSync(join(config.workDir, project));
  if (!source.startsWith(work + "/")) throw new Error("project folder must be inside ~/work");
  return { project, repo, branch, source };
}

export function readKey(path) {
  if (statSync(path).mode & 0o077) throw new Error("the App's key file must be readable by its owner only");
  const key = readFileSync(path, "utf8");
  if (!key.includes("PRIVATE KEY")) throw new Error("the App's key file holds no private key");
  return key;
}

function lexists(path) {
  try { lstatSync(path); return true; } catch { return false; }
}

const b64url = (data) => Buffer.from(data).toString("base64url");

/** A 9-minute JSON Web Token proving "I am this App", signed with its private key. */
export function appJwt(appId, key, now = Date.now()) {
  const iat = Math.floor(now / 1000) - 60;
  const head = b64url(JSON.stringify({ alg: "RS256", typ: "JWT" }));
  const body = b64url(JSON.stringify({ iat, exp: iat + 540, iss: appId }));
  const signature = createSign("RSA-SHA256").update(`${head}.${body}`).sign(key);
  return `${head}.${body}.${b64url(signature)}`;
}

const API = { Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "jorah-github" };

export const WRITE = Object.freeze({ contents: "write", pull_requests: "write" });
export const READ = Object.freeze({ contents: "read" });

/** A 1-hour token for one repo, with only the given permissions (default: push and pull requests). */
// Installation tokens last an hour. Reuse each one, per repo and permission set, until 10 minutes
// before it expires: minting a fresh one cost about a second per GitHub action (measured
// 2026-11-11). Kept in the Gateway's memory only, never on disk. One cache per fetch function, so
// tests with their own stand-in GitHub never share tokens.
const TOKEN_MARGIN_MS = 10 * 60 * 1000;
const tokenCaches = new WeakMap();
function tokenCache(fetchImpl) {
  let cache = tokenCaches.get(fetchImpl);
  if (!cache) tokenCaches.set(fetchImpl, (cache = new Map()));
  return cache;
}

export async function repoToken(config, repo, { fetchImpl = fetch, now = Date.now(), permissions = WRITE } = {}) {
  if (!config.appId) throw new Error("the App's ID isn't set");
  const key = `${config.appId}|${config.keyFile}|${repo.toLowerCase()}|${JSON.stringify(permissions)}`;
  const cache = tokenCache(fetchImpl);
  const hit = cache.get(key);
  if (hit && now < hit.expiresAt - TOKEN_MARGIN_MS) return hit.token;
  const jwt = appJwt(config.appId, readKey(config.keyFile), now);
  const headers = { ...API, Authorization: `Bearer ${jwt}` };
  const found = await fetchImpl(`https://api.github.com/repos/${repo}/installation`, { headers });
  // 404 here mostly means a misspelt or misheard name (2026-11-11: "Partatsy" for partaci).
  if (found.status === 404) throw new Error(`there's no repo named ${repo} that jorah-bot can see; check the spelling (github_list_repos lists Adam's repos)`);
  if (!found.ok) throw new Error(`GitHub said ${found.status} finding the App on ${repo}`);
  const { id } = await found.json();
  const res = await fetchImpl(`https://api.github.com/app/installations/${id}/access_tokens`, {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify({ repositories: [repo.split("/")[1]], permissions }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.token) throw new Error(`GitHub said ${res.status} making a token: ${data.message ?? "no reason given"}`);
  const expires = Date.parse(data.expires_at ?? "");
  cache.set(key, { token: data.token, expiresAt: Number.isFinite(expires) ? expires : now + 60 * 60 * 1000 });
  return data.token;
}

// Settings for every git call: ignore global and system config, no hooks, no prompts, no helpers.
function gitEnv(extra = {}) {
  return {
    PATH: "/usr/bin:/bin",
    HOME: "/nonexistent",
    GIT_CONFIG_NOSYSTEM: "1",
    GIT_CONFIG_GLOBAL: "/dev/null",
    GIT_TERMINAL_PROMPT: "0",
    LANG: "C",
    ...extra,
  };
}
const SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "credential.helper=", "-c", "protocol.file.allow=always"];

async function git(args, opts = {}) {
  const { stdout } = await run("git", [...SAFE, ...args], { env: gitEnv(opts.env), cwd: opts.cwd, timeout: opts.timeout ?? 120000, maxBuffer: 4 << 20 });
  return stdout.trim();
}

/** Fetch the branch from the untrusted work repo into this plugin's own bare mirror. */
export async function mirrorBranch(config, { project, repo, branch, source }, { remoteBase = "https://github.com/" } = {}) {
  mkdirSync(config.mirrorDir, { recursive: true, mode: 0o700 });
  const mirror = join(config.mirrorDir, `${project}.git`);
  if (!existsSync(mirror)) await git(["init", "--bare", "--quiet", mirror]);
  // Only this repo, set every time, so a stale or edited remote can't redirect the push.
  await git(["--git-dir", mirror, "config", "remote.origin.url", `${remoteBase}${repo}.git`]);
  await git(["--git-dir", mirror, "fetch", "--no-tags", "--quiet", source, `+refs/heads/${branch}:refs/heads/${branch}`]);
  const head = await git(["--git-dir", mirror, "rev-parse", `refs/heads/${branch}`]);
  const log = await git(["--git-dir", mirror, "log", "--format=%h %s", "-n", "10", `refs/heads/${branch}`]);
  return { mirror, head, log };
}

function writeAskpass(config) {
  const askpass = join(config.mirrorDir, "askpass.sh");
  writeFileSync(askpass, '#!/bin/sh\ncase "$1" in Username*) printf %s "$JORAH_GH_USER";; *) printf %s "$JORAH_GH_TOKEN";; esac\n', { mode: 0o700 });
  return askpass;
}

/**
 * Refresh the mirror from GitHub: every branch lands under refs/remotes/github/*, apart from the
 * refs/heads/jorah/* branches waiting to be pushed. The work repo then fetches from the mirror
 * inside Claude Code's sandbox (remote "github"), with no network and no token.
 */
export async function syncMirror(config, { project, repo }, token, { gitImpl = git, remoteBase = "https://github.com/" } = {}) {
  mkdirSync(config.mirrorDir, { recursive: true, mode: 0o700 });
  const mirror = join(config.mirrorDir, `${project}.git`);
  if (!existsSync(mirror)) await gitImpl(["init", "--bare", "--quiet", mirror]);
  // remoteBase is a test seam only; nothing in the plugin's config can change it.
  await gitImpl(["--git-dir", mirror, "config", "remote.origin.url", `${remoteBase}${repo}.git`]);
  const askpass = writeAskpass(config);
  await gitImpl(["--git-dir", mirror, "fetch", "--prune", "--no-tags", "--quiet", "origin", "+refs/heads/*:refs/remotes/github/*"], {
    env: { GIT_ASKPASS: askpass, JORAH_GH_USER: "x-access-token", JORAH_GH_TOKEN: token },
    timeout: 10 * 60 * 1000,
  });
  // Remember the default branch, so an approval card can list changed files without the network.
  const head = await gitImpl(["--git-dir", mirror, "ls-remote", "--symref", "origin", "HEAD"], {
    env: { GIT_ASKPASS: askpass, JORAH_GH_USER: "x-access-token", JORAH_GH_TOKEN: token },
  });
  const defaultName = String(head ?? "").match(/^ref: refs\/heads\/(\S+)\tHEAD$/m)?.[1];
  if (defaultName) await gitImpl(["--git-dir", mirror, "config", "jorah.defaultBranch", defaultName]);
  const branches = await gitImpl(["--git-dir", mirror, "for-each-ref", "--format=%(refname:lstrip=3) %(objectname:short)", "refs/remotes/github/"]);
  return { mirror, branches: String(branches ?? "").split("\n").filter(Boolean), defaultBranch: defaultName };
}

const STATUS = { A: "added", M: "changed", D: "deleted", R: "renamed", C: "copied", T: "type changed" };

/**
 * What Adam is asked to approve: the branch's head and the files it changes against the base
 * branch (three dots: since they parted). Push: the branch is first copied from the work repo into
 * the mirror, the same safe fetch the push uses. Pull request: the copy already pushed, if any.
 * Local only: the base is the mirror's copy of GitHub's branch from the last sync or clone.
 */
export async function changedFiles(config, target, { base, pushed = false, fetchImpl = fetch } = {}) {
  const mirror = join(config.mirrorDir, `${target.project}.git`);
  let head = null;
  if (pushed && existsSync(mirror)) head = await git(["--git-dir", mirror, "rev-parse", "--verify", "-q", `refs/heads/${target.branch}`]).catch(() => null);
  if (!head) head = (await mirrorBranch(config, target)).head;
  let baseName = base;
  if (!baseName) baseName = await git(["--git-dir", mirror, "config", "jorah.defaultBranch"]).catch(() => "");
  if (!baseName) baseName = await defaultBranch(target.repo, await repoToken(config, target.repo, { fetchImpl, permissions: READ }), fetchImpl);
  if (!BASE.test(baseName) || baseName.includes("..")) throw new Error("the base branch name looks wrong");
  const baseRef = `refs/remotes/github/${baseName}`;
  if (!(await git(["--git-dir", mirror, "rev-parse", "--verify", "-q", baseRef]).catch(() => ""))) throw new Error(`no copy of ${baseName} in the mirror; github_sync first`);
  const out = await git(["--git-dir", mirror, "-c", "core.quotePath=false", "diff", "--name-status", "-M", `${baseRef}...${head}`]);
  const files = out.split("\n").filter(Boolean).map((line) => {
    const [code, a, b] = line.split("\t");
    const status = STATUS[code[0]] ?? code;
    return b ? { status, path: b, from: a } : { status, path: a };
  });
  return { head, base: baseName, files };
}

const BASE = /^[A-Za-z0-9][A-Za-z0-9._\/-]*$/;
const DESCRIPTION_MAX = 512; // the Gateway's cap on an approval description

/** The approval text plus as many changed files as fit, then "and N more". */
export function describeWithFiles(first, listing) {
  if (listing?.error) return clip(`${first}\n(Files not listed: ${listing.error})`);
  const { head, base, files } = listing;
  let text = `${first}\nAt ${head.slice(0, 7)}, ${files.length} file${files.length === 1 ? "" : "s"} changed against ${base}:`;
  if (!files.length) return clip(text.replace(/:$/, "."));
  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    const line = `\n${f.status} ${f.from ? `${f.from} → ${f.path}` : f.path}`;
    const more = i < files.length - 1 ? `\n…and ${files.length - i - 1} more` : "";
    if ((text + line + more).length > DESCRIPTION_MAX) return clip(`${text}\n…and ${files.length - i} more`);
    text += line;
  }
  return text;
}

function clip(t) {
  return t.length <= DESCRIPTION_MAX ? t : `${t.slice(0, DESCRIPTION_MAX - 1)}…`;
}

/** Push from the mirror. Never forced: GitHub refuses anything that isn't a fast-forward. */
export async function pushBranch(config, target, token, { gitImpl = git } = {}) {
  const { mirror } = target;
  const askpass = writeAskpass(config);
  await gitImpl(["--git-dir", mirror, "push", "--porcelain", "origin", `refs/heads/${target.branch}:refs/heads/${target.branch}`], {
    env: { GIT_ASKPASS: askpass, JORAH_GH_USER: "x-access-token", JORAH_GH_TOKEN: token },
    timeout: 10 * 60 * 1000,
  });
  return { pushed: `${target.repo}:${target.branch}` };
}

/** The repo's exact name (GitHub's spelling and case) and default branch, from the API. */
export async function repoInfo(repo, token, fetchImpl = fetch) {
  const info = await fetchImpl(`https://api.github.com/repos/${repo}`, { headers: { ...API, Authorization: `Bearer ${token}` } });
  if (!info.ok) throw new Error(`GitHub said ${info.status} reading ${repo}`);
  const data = await info.json();
  const name = data.default_branch;
  if (typeof name !== "string" || !name || name.startsWith("-") || name.includes("..")) throw new Error(`GitHub gave no usable default branch for ${repo}`);
  const exact = typeof data.name === "string" && PROJECT.test(data.name) ? data.name : repo.split("/")[1];
  return { name: exact, defaultBranch: name };
}

/** The repo's default branch, from the API. */
export async function defaultBranch(repo, token, fetchImpl = fetch) {
  const info = await fetchImpl(`https://api.github.com/repos/${repo}`, { headers: { ...API, Authorization: `Bearer ${token}` } });
  if (!info.ok) throw new Error(`GitHub said ${info.status} reading ${repo}`);
  const name = (await info.json()).default_branch;
  if (typeof name !== "string" || !name || name.startsWith("-") || name.includes("..")) throw new Error(`GitHub gave no usable default branch for ${repo}`);
  return name;
}

// A branch name outside jorah/**: the "jorah: only jorah/**" ruleset must cover it as well.
export const PROBE_BRANCH = "jorah-bot-rules-probe";

async function branchRules(repo, branch, token, fetchImpl) {
  const path = branch.split("/").map(encodeURIComponent).join("/");
  const res = await fetchImpl(`https://api.github.com/repos/${repo}/rules/branches/${path}?per_page=100`, { headers: { ...API, Authorization: `Bearer ${token}` } });
  if (!res.ok) throw new Error(`couldn't read ${repo}'s branch rules (GitHub said ${res.status}), so nothing was pushed`);
  const rules = await res.json().catch(() => null);
  if (!Array.isArray(rules)) throw new Error(`GitHub's answer about ${repo}'s branch rules made no sense, so nothing was pushed`);
  return new Set(rules.map((r) => r?.type).filter((t) => typeof t === "string"));
}

/**
 * Live check, with the installation token, right before every push and pull request: the default
 * branch must refuse updates, and a branch outside jorah/** must refuse creation and updates. That
 * is what the "jorah: only jorah/**" ruleset does. Without it, the repo is sync-only. Fails closed.
 */
export async function checkRules(repo, token, { fetchImpl = fetch, branch } = {}) {
  const main = branch ?? (await defaultBranch(repo, token, fetchImpl));
  const notProtected = `this repo isn't protected yet: ${repo} has no "jorah: only jorah/**" ruleset`;
  const onMain = await branchRules(repo, main, token, fetchImpl);
  if (!onMain.has("update")) throw new Error(`${notProtected} (its ${main} branch accepts updates), so Jorah can only sync it`);
  const onProbe = await branchRules(repo, PROBE_BRANCH, token, fetchImpl);
  if (!onProbe.has("creation") || !onProbe.has("update")) throw new Error(`${notProtected} (branches outside jorah/** aren't covered), so Jorah can only sync it`);
  return { defaultBranch: main, rules: [...onMain].sort() };
}

export async function openPullRequest(config, { repo, branch }, { title, body, base }, token, fetchImpl = fetch) {
  const headers = { ...API, Authorization: `Bearer ${token}` };
  const target = base || (await defaultBranch(repo, token, fetchImpl));
  const res = await fetchImpl(`https://api.github.com/repos/${repo}/pulls`, {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify({ title, body: `${body ?? ""}\n\nOpened by Jorah, approved by Adam.`.trim(), head: branch, base: target, draft: true }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(`GitHub said ${res.status}: ${data.message ?? "no reason given"}`);
  return { url: data.html_url, number: data.number, base: target };
}

// Hidden from `git status` in the work repo's own .git/info/exclude: the placeholder files Claude
// Code's sandbox mounts into the repo while a job runs. Same list as scripts/pc/prepare-work-repo.sh.
export const EXCLUDE_MARKER = "# Claude Code sandbox placeholders (jorah prepare-work-repo.sh)";
export const PLACEHOLDERS = ["/.bash_profile", "/.bashrc", "/.profile", "/.zprofile", "/.zshrc", "/.gitconfig", "/.gitmodules", "/.ripgreprc", "/.mcp.json",
  "/.idea", "/.vscode", "/.claude/agents", "/.claude/commands", "/.claude/hooks", "/.claude/launch.json", "/.claude/loop.md",
  "/.claude/output-styles", "/.claude/settings.json", "/.claude/settings.local.json", "/.claude/skills",
  "/.claude/scheduled_tasks.json", "/.claude/routines", "/.claude/workflows"];

/**
 * Make ~/work/<project> from the plugin's mirror (already synced from GitHub): remote "github"
 * reads the mirror, the default branch is checked out, sandbox placeholders are excluded. Refuses
 * if the folder exists. No token and no network: the mirror is a local path.
 */
export async function cloneFromMirror(config, { project, repo }, { mirror, branch }, { gitImpl = git } = {}) {
  const dest = join(config.workDir, project);
  if (lexists(dest)) throw new Error(`~/work/${project} already exists; use github_sync to update it`);
  if (!existsSync(join(mirror, "HEAD"))) throw new Error(`no mirror of ${repo} yet`);
  mkdirSync(config.workDir, { recursive: true });
  await gitImpl(["init", "--quiet", "-b", branch, dest]);
  try {
    await gitImpl(["-C", dest, "remote", "add", "github", mirror]);
    await gitImpl(["-C", dest, "config", "remote.github.fetch", "+refs/remotes/github/*:refs/remotes/github/*"]);
    await gitImpl(["-C", dest, "fetch", "--no-tags", "--quiet", "github"], { timeout: 10 * 60 * 1000 });
    await gitImpl(["-C", dest, "checkout", "--quiet", "--no-track", "-B", branch, `refs/remotes/github/${branch}`]);
    const exclude = join(dest, ".git", "info", "exclude");
    mkdirSync(join(dest, ".git", "info"), { recursive: true });
    const before = existsSync(exclude) ? readFileSync(exclude, "utf8") : "";
    if (!before.includes(EXCLUDE_MARKER)) writeFileSync(exclude, `${before}${before && !before.endsWith("\n") ? "\n" : ""}${EXCLUDE_MARKER}\n${PLACEHOLDERS.join("\n")}\n`);
  } catch (error) {
    // Leave no half-made folder behind, so a retry isn't refused as "already exists".
    rmSync(dest, { recursive: true, force: true });
    throw error;
  }
  // The hash only: a commit subject is text someone else wrote (github_clone's result is shaped).
  const head = await gitImpl(["-C", dest, "rev-parse", "--short=7", "HEAD"]);
  return { path: dest, branch, head };
}

/** Text for Adam's approval prompt. */
export function describe(toolName, params, config) {
  let repo = "a repo Jorah may not use";
  try { repo = checkProject(config, params?.project).repo; } catch { /* stays as above */ }
  if (toolName === "github_open_pr") return `Open a draft pull request on ${repo} from ${params?.branch}: "${params?.title ?? ""}"`;
  return `Push branch ${params?.branch} from ~/work/${params?.project} to ${repo}`;
}

const unreadable = (what) => `${what} can't be read, so pushes stay refused until it can`;
const oneLine = (t) => String(t).replace(/\s+/g, " ").trim().slice(0, 200);

/**
 * Project mode's push block. Returns null, or the reason a push or pull request from this work
 * folder must refuse: the project runner set `pushBlocked` in a project's state.json (a gitleaks
 * finding, or a scan that couldn't run), or its registry or state can't be read (fails closed).
 * A project is matched by its runner name equal to the folder name, or by a registry entry whose
 * workDir is this folder. No registry and no state file means project mode isn't in use here.
 */
export function projectPushBlock(config, { project, source }) {
  const names = new Set([project]);
  let raw = null;
  try {
    raw = readFileSync(config.projectsRegistry, "utf8");
  } catch (error) {
    if (error?.code !== "ENOENT") return unreadable("the project registry");
  }
  if (raw !== null) {
    let registry;
    try {
      registry = JSON.parse(raw);
    } catch {
      return unreadable("the project registry");
    }
    if (!registry || typeof registry !== "object" || Array.isArray(registry)) return unreadable("the project registry");
    for (const [name, entry] of Object.entries(registry)) {
      if (typeof entry?.workDir !== "string") continue;
      let real;
      try {
        real = realpathSync(entry.workDir);
      } catch {
        continue;
      }
      if (real === source) names.add(name);
    }
  }
  for (const name of names) {
    if (!PROJECT.test(name)) return `the project registry names a project "${oneLine(name).slice(0, 40)}" that isn't a plain name`;
    let text;
    try {
      text = readFileSync(join(config.projectsStateDir, name, "state.json"), "utf8");
    } catch (error) {
      if (error?.code === "ENOENT") continue;
      return unreadable(`the project runner's state for ${name}`);
    }
    let state;
    try {
      state = JSON.parse(text);
    } catch {
      return unreadable(`the project runner's state for ${name}`);
    }
    if (!state || typeof state !== "object" || ![true, false, undefined].includes(state.pushBlocked)) {
      return unreadable(`the project runner's state for ${name}`);
    }
    if (state.pushBlocked === true) {
      const why = typeof state.pushBlockedReason === "string" && state.pushBlockedReason ? `: ${oneLine(state.pushBlockedReason)}` : "";
      return `the project runner blocked pushes for ${name}${why}. Adam checks the finding and resumes the project to clear it`;
    }
  }
  return null;
}

export const GRANT_MAX_FILE = 5 * 1024 * 1024;
const GRANT_MAX_FILES = 300;

// The registry entry and runner state for the project in this folder, or a reason why not.
function projectOf(config, source) {
  let registry;
  try { registry = JSON.parse(readFileSync(config.projectsRegistry, "utf8")); } catch { return { why: "the project registry can't be read" }; }
  if (!registry || typeof registry !== "object" || Array.isArray(registry)) return { why: "the project registry can't be read" };
  const found = Object.entries(registry).filter(([, e]) => {
    try { return typeof e?.workDir === "string" && realpathSync(e.workDir) === source; } catch { return false; }
  });
  if (found.length !== 1) return { why: found.length ? "two projects share this folder" : "this folder isn't a project" };
  const [name, entry] = found[0];
  if (!PROJECT.test(name)) return { why: "the project's name isn't plain" };
  let state;
  try { state = JSON.parse(readFileSync(join(config.projectsStateDir, name, "state.json"), "utf8")); } catch { return { why: `the runner's state for ${name} can't be read` }; }
  if (!state || typeof state !== "object") return { why: `the runner's state for ${name} can't be read` };
  return { name, entry, state };
}

/**
 * Level 2's standing push grant (WS5): may this push go without Adam's card? Every invariant must
 * hold, read now; anything unreadable means no. pushFlow still checks the repo's jorah/** ruleset
 * live and refuses without it, and pushes exactly the head checked here.
 * Returns { ok: true, project } or { ok: false, why }.
 */
export async function standingGrant(config, target, listing, { gitImpl = git } = {}) {
  const no = (why) => ({ ok: false, why });
  if (config.standingGrant !== true) return no("the standing push grant is off");
  const repoName = String(target.repo ?? "").split("/").pop().toLowerCase();
  if ((config.selfRepos ?? []).includes(repoName)) return no("Jorah's own repo always asks");
  try {
    if (existsSync(join(config.guardStateDir, "FROZEN"))) return no("Jorah is frozen");
  } catch {
    return no("the freeze can't be checked");
  }
  const p = projectOf(config, target.source);
  if (!p.entry) return no(p.why);
  const { name, entry, state } = p;
  if (entry.level !== 2) return no(`${name} is at level ${entry.level}, not 2`);
  if (entry.paused === true || state.paused === true) return no(`${name} is paused`);
  if (typeof entry.repo !== "string" || entry.repo.toLowerCase() !== String(target.repo).toLowerCase()) return no(`${name}'s registry repo isn't ${target.repo}`);
  if (target.branch !== (entry.branch ?? "jorah/line")) return no(`only ${entry.branch ?? "jorah/line"} goes without a card`);
  if (state.pushBlocked !== false) return no("the runner's push block isn't clear");
  if (!listing || listing.error || typeof listing.head !== "string" || !Array.isArray(listing.files)) return no(`the changed files can't be listed${listing?.error ? `: ${oneLine(listing.error)}` : ""}`);
  if (typeof state.cleanHead !== "string" || state.cleanHead !== listing.head) return no("this head isn't the one the runner's secret scan passed");
  if (listing.files.length > GRANT_MAX_FILES) return no(`more than ${GRANT_MAX_FILES} files change`);
  for (const f of listing.files) {
    for (const path of [f.path, f.from]) if (typeof path === "string" && (path === ".github" || path.startsWith(".github/"))) return no(`${oneLine(path).slice(0, 60)} is under .github/`);
  }
  const mirror = join(config.mirrorDir, `${target.project}.git`);
  for (const f of listing.files) {
    if (f.status === "deleted") continue;
    let size;
    try { size = Number(await gitImpl(["--git-dir", mirror, "cat-file", "-s", `${listing.head}:${f.path}`])); } catch { return no(`${oneLine(f.path).slice(0, 60)}'s size can't be read`); }
    if (!Number.isFinite(size) || size > GRANT_MAX_FILE) return no(`${oneLine(f.path).slice(0, 60)} is over 5 MB`);
  }
  return { ok: true, project: name };
}

/** Every push of a project's branch, for its digest (append only, one JSON line each). */
export function logProjectPush(config, target, { head, base, files, by, at = new Date() }) {
  const p = projectOf(config, target.source);
  if (!p.entry) return false;
  const line = { v: 1, at: at.toISOString(), repo: target.repo, branch: target.branch, head, base: base ?? null, by,
    files: (files ?? []).slice(0, 200).map((f) => ({ status: f.status, path: f.path })), more: Math.max(0, (files ?? []).length - 200) };
  appendFileSync(join(config.projectsStateDir, p.name, "pushes.jsonl"), `${JSON.stringify(line)}\n`, { mode: 0o600 });
  return true;
}

/** check() plus project mode's push block, for the push and pull request flows. */
export function checkPushable(config, p) {
  const target = check(config, p);
  const blocked = projectPushBlock(config, target);
  if (blocked) throw new Error(blocked);
  return target;
}

// The tools' whole flows, with GitHub and git swappable so tests can use a stand-in GitHub.
// `remoteBase` is a test seam only; nothing in the plugin's config can change it.

/** github_push_branch: name and folder checks, project mode's push block, live rule check, mirror, push. */
export async function pushFlow(config, p, { fetchImpl = fetch, gitImpl, remoteBase, approvedHead } = {}) {
  const target = checkPushable(config, p);
  const token = await repoToken(config, target.repo, { fetchImpl });
  await checkRules(target.repo, token, { fetchImpl });
  const mirrored = await mirrorBranch(config, target, remoteBase ? { remoteBase } : {});
  // Push exactly what Adam's card showed: a commit made after it means asking again.
  if (approvedHead && mirrored.head !== approvedHead) {
    throw new Error(`${target.branch} moved after Adam approved (approved ${approvedHead.slice(0, 7)}, now ${mirrored.head.slice(0, 7)}); ask again`);
  }
  const result = await pushBranch(config, { ...target, ...mirrored }, token, gitImpl ? { gitImpl } : {});
  return { target, mirrored, result };
}

/** github_open_pr: name and folder checks, project mode's push block, live rule check, draft pull request. */
export async function prFlow(config, p, { fetchImpl = fetch } = {}) {
  const target = checkPushable(config, p);
  const token = await repoToken(config, target.repo, { fetchImpl });
  await checkRules(target.repo, token, { fetchImpl });
  return { target, pr: await openPullRequest(config, target, p, token, fetchImpl) };
}

/**
 * github_branch_report: facts about a jorah/<task> branch, computed in the plugin's own mirror.
 * The branch is copied from the untrusted work repo with the same safe fetch a push uses, into
 * refs/jorah-report/* (never the push staging refs), compared with the mirror's copy of GitHub's
 * default branch from the last sync, then the copy is deleted. Nothing runs in the work repo, and
 * no commit subject or file text is read: hashes, counts, a date and file paths only. Also the
 * branch checked out there (read from .git/HEAD) and the manifests (package.json, go.mod...) in
 * each branch's last commit, from git's tree, so uncommitted files and sandbox masks don't count.
 */
export async function branchReport(config, p, { gitImpl = git } = {}) {
  const { repo } = checkProject(config, p?.project);
  if (typeof p?.branch !== "string" || !BRANCH.test(p.branch) || p.branch.includes("..") || p.branch.endsWith(".lock")) {
    throw new Error("only branches named jorah/<task> can be reported");
  }
  if (!lexists(join(config.workDir, p.project))) throw new Error(`~/work/${p.project} doesn't exist; github_clone it first`);
  const target = check(config, p);
  const mirror = join(config.mirrorDir, `${target.project}.git`);
  if (!existsSync(join(mirror, "HEAD"))) throw new Error(`no mirror of ${repo} yet; github_sync first`);
  const facts = { project: target.project, branch: target.branch, exists: false };
  const listed = await gitImpl(["--git-dir", mirror, "ls-remote", "--heads", target.source, `refs/heads/${target.branch}`]);
  if (!String(listed ?? "").trim()) {
    facts.checkout = await checkoutFacts(mirror, target, null, gitImpl);
    return facts;
  }
  const ref = `refs/jorah-report/${target.branch}`;
  await gitImpl(["--git-dir", mirror, "fetch", "--no-tags", "--quiet", target.source, `+refs/heads/${target.branch}:${ref}`]);
  try {
    facts.exists = true;
    facts.manifests = await manifests(mirror, ref, gitImpl);
    facts.checkout = await checkoutFacts(mirror, target, facts.manifests, gitImpl);
    const full = await gitImpl(["--git-dir", mirror, "rev-parse", "--verify", ref]);
    facts.head = full.slice(0, 7);
    facts.date = await gitImpl(["--git-dir", mirror, "log", "-1", "--format=%cI", ref]);
    const base = await gitImpl(["--git-dir", mirror, "config", "--get", "jorah.defaultBranch"]).catch(() => "");
    const baseRef = base ? `refs/remotes/github/${base}` : "";
    const hasBase = baseRef && (await gitImpl(["--git-dir", mirror, "rev-parse", "--verify", "-q", baseRef]).catch(() => ""));
    if (hasBase) {
      facts.base = base;
      const counts = String(await gitImpl(["--git-dir", mirror, "rev-list", "--left-right", "--count", `${baseRef}...${ref}`])).match(/^(\d+)\s+(\d+)$/);
      if (counts) { facts.behind = Number(counts[1]); facts.ahead = Number(counts[2]); }
      facts.files = shapeFiles(await gitImpl(["--git-dir", mirror, "diff", "--name-status", "--no-renames", "--no-ext-diff", "--no-textconv", "-z", `${baseRef}...${ref}`]));
    }
    const pushed = await gitImpl(["--git-dir", mirror, "rev-parse", "--verify", "-q", `refs/remotes/github/${target.branch}`]).catch(() => "");
    facts.onGitHub = pushed ? (pushed === full ? "same" : "different") : "absent";
    return facts;
  } finally {
    await gitImpl(["--git-dir", mirror, "update-ref", "-d", ref]).catch(() => {});
  }
}

// Project manifests github_branch_report looks for, at the top or one folder down (app/package.json).
export const MANIFESTS = ["package.json", "go.mod", "pyproject.toml", "Cargo.toml"];
const CHECKOUT = /^[A-Za-z0-9][A-Za-z0-9._\/-]{0,99}$/;

/** Manifest paths in a commit of the mirror, from git's tree (not a working folder), or null. */
async function manifests(mirror, ref, gitImpl) {
  try {
    const dirs = String(await gitImpl(["--git-dir", mirror, "ls-tree", "-d", "--name-only", "-z", ref])).split("\0")
      .filter((d) => /^[A-Za-z0-9._@+-]{1,100}$/.test(d) && d !== "." && d !== "..").slice(0, 200);
    const wanted = [...MANIFESTS, ...dirs.flatMap((d) => MANIFESTS.map((m) => `${d}/${m}`))];
    const out = await gitImpl(["--literal-pathspecs", "--git-dir", mirror, "ls-tree", "-z", ref, "--", ...wanted]);
    return String(out).split("\0").map((line) => line.match(/^\d+ blob [0-9a-f]+\t(.+)$/)?.[1])
      .filter((x) => x && wanted.includes(x)).sort();
  } catch {
    return null;
  }
}

/** The work repo's .git/HEAD, read as a file (no git runs there): {branch} or {detached} or null. */
function readHead(source) {
  try {
    if (!lstatSync(join(source, ".git")).isDirectory()) return null;
    if (!lstatSync(join(source, ".git", "HEAD")).isFile()) return null;
    const fd = openSync(join(source, ".git", "HEAD"), fsc.O_RDONLY | fsc.O_NOFOLLOW | fsc.O_NONBLOCK);
    try {
      const buf = Buffer.alloc(300);
      const head = buf.subarray(0, readSync(fd, buf, 0, 300, 0)).toString("utf8");
      const branch = head.match(/^ref: refs\/heads\/(\S+)\n?$/)?.[1];
      if (branch) return CHECKOUT.test(branch) && !branch.includes("..") && !branch.endsWith(".lock") ? { branch } : null;
      const hash = head.match(/^([0-9a-f]{40}|[0-9a-f]{64})\n?$/)?.[1];
      return hash ? { detached: hash.slice(0, 7) } : null;
    } finally {
      closeSync(fd);
    }
  } catch {
    return null;
  }
}

/** Which branch ~/work/<project> has checked out, and the manifests in that branch's last commit. */
async function checkoutFacts(mirror, target, branchManifests, gitImpl) {
  const head = readHead(target.source);
  if (!head) return null;
  if (head.detached) return { detached: head.detached };
  if (head.branch === target.branch) return { branch: head.branch, manifests: branchManifests };
  // A random prefix plus the branch, so two reports at once never share a temporary ref.
  const ref = `refs/jorah-report-checkout/${randomBytes(6).toString("hex")}/${head.branch}`;
  try {
    await gitImpl(["--git-dir", mirror, "fetch", "--no-tags", "--quiet", target.source, `+refs/heads/${head.branch}:${ref}`]);
    return { branch: head.branch, manifests: await manifests(mirror, ref, gitImpl) };
  } catch {
    // An unborn branch (no commit yet) or a refused fetch: the name only.
    return { branch: head.branch, manifests: null };
  } finally {
    await gitImpl(["--git-dir", mirror, "update-ref", "-d", ref]).catch(() => {});
  }
}

/** github_sync: read-only token, every branch into the mirror. */
export async function syncFlow(config, project, { fetchImpl = fetch, remoteBase } = {}) {
  const target = checkProject(config, project);
  const token = await repoToken(config, target.repo, { fetchImpl, permissions: READ });
  return { target, synced: await syncMirror(config, target, token, remoteBase ? { remoteBase } : {}) };
}

/** github_clone: read-only token, sync the mirror, then make ~/work/<repo> from the mirror. */
export async function cloneFlow(config, name, { fetchImpl = fetch, remoteBase } = {}) {
  let target = checkCloneName(config, name);
  if (lexists(join(config.workDir, target.project))) throw new Error(`~/work/${target.project} already exists; use github_sync to update it`);
  const token = await repoToken(config, target.repo, { fetchImpl, permissions: READ });
  // Use GitHub's own spelling for the folder, so "Partaci" and "partaci" can't become two copies.
  const info = await repoInfo(target.repo, token, fetchImpl);
  if (!config.repos[target.project] && info.name !== target.project) {
    target = checkProject(config, info.name);
  }
  if (lexists(join(config.workDir, target.project))) throw new Error(`~/work/${target.project} already exists; use github_sync to update it`);
  const branch = info.defaultBranch;
  const synced = await syncMirror(config, target, token, remoteBase ? { remoteBase } : {});
  const cloned = await cloneFromMirror(config, target, { mirror: synced.mirror, branch });
  return { target, synced, cloned };
}

/**
 * github_list_repos: every repo of the owner that jorah-bot can see, with its description, so
 * Jorah can find one by what it's about or match a misheard name. Read-only (metadata).
 */
export async function listRepos(config, { fetchImpl = fetch, now = Date.now() } = {}) {
  if (!config.appId) throw new Error("the App's ID isn't set");
  if (!config.owner) throw new Error("no owner is configured");
  const listKey = `${config.appId}|${config.keyFile}|list:${config.owner.toLowerCase()}`;
  const cache = tokenCache(fetchImpl);
  let listToken = cache.get(listKey);
  if (!listToken || now >= listToken.expiresAt - TOKEN_MARGIN_MS) listToken = undefined;
  const jwt = listToken ? "" : appJwt(config.appId, readKey(config.keyFile), now);
  const headers = { ...API, Authorization: `Bearer ${jwt}` };
  const data = listToken ? { token: listToken.token } : await mintListToken();
  async function mintListToken() {
  const found = await fetchImpl(`https://api.github.com/users/${config.owner}/installation`, { headers });
  if (!found.ok) throw new Error(`GitHub said ${found.status} finding jorah-bot on ${config.owner}'s account`);
  const { id } = await found.json();
  const res = await fetchImpl(`https://api.github.com/app/installations/${id}/access_tokens`, {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify({ permissions: { metadata: "read" } }),
  });
  const minted = await res.json().catch(() => ({}));
  if (!res.ok || !minted.token) throw new Error(`GitHub said ${res.status} making a token: ${minted.message ?? "no reason given"}`);
  const expires = Date.parse(minted.expires_at ?? "");
  cache.set(listKey, { token: minted.token, expiresAt: Number.isFinite(expires) ? expires : now + 60 * 60 * 1000 });
  return minted;
  }
  const repos = [];
  for (let page = 1; page <= 10; page++) {
    const r = await fetchImpl(`https://api.github.com/installation/repositories?per_page=100&page=${page}`, { headers: { ...API, Authorization: `Bearer ${data.token}` } });
    if (!r.ok) throw new Error(`GitHub said ${r.status} listing repos`);
    const body = await r.json();
    for (const x of body.repositories ?? []) {
      if (x?.owner?.login?.toLowerCase() !== config.owner.toLowerCase()) continue;
      repos.push({ name: x.name, description: x.description ?? "", private: Boolean(x.private), pushedAt: x.pushed_at ?? "" });
    }
    if ((body.repositories ?? []).length < 100) break;
  }
  return repos.sort((a, b) => (b.pushedAt || "").localeCompare(a.pushedAt || ""));
}
