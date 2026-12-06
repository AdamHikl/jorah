// R3 and R4 of docs/plan/13-autonomy.md section 10.2, as pure functions: no network, no disk, no
// git. github.js gathers the facts (GitHub's answers, the mirror's diff, the runner's records) and
// these decide. Each check answers "pass", "fail" or "unknown"; only all "pass" skips Adam's card.
// Unknown is never a pass.

export const PASS = "pass";
export const FAIL = "fail";
export const UNKNOWN = "unknown";

const result = (state) => (check, why = "") => ({ check, state, why: String(why) });
export const pass = result(PASS);
export const fail = result(FAIL);
export const unknown = result(UNKNOWN);

// A short, safe piece of outside text for a card or a reason: one line, plain characters.
export function plain(text, max = 60) {
  const t = String(text ?? "").replace(/[^A-Za-z0-9._@+/:,=~^<>*!()' -]/g, "?").replace(/\s+/g, " ").trim();
  return t.length > max ? `${t.slice(0, max - 1)}…` : t;
}

const BRANCH = /^jorah\/[A-Za-z0-9][A-Za-z0-9._-]*(\/[A-Za-z0-9][A-Za-z0-9._-]*)*$/;
const LOGIN = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:\[bot\])?$/;

// ---- Who typed the turn (2026-12-03) ---------------------------------------------------------

// A HUD drive-mode line can make Jorah ask, never act on a guarded step alone (ADR 0012). Fails
// closed (fix of 2026-12-03, after a live drive-mode push went without a card): a push may skip
// its card (standing grant or R3) only when the guard's table positively places the run as one of
// R3's sources. Anything else keeps the card: no table or another version, no run id, a run the
// guard hasn't seen, a drive turn, a webchat turn it couldn't sort, any other source. The table
// (jorah-guard lib/turns.js, v2) answers by run id alone; the tool call's requester isn't needed,
// because live before_tool_call contexts mostly don't carry one.
export const TURNS = Symbol.for("jorah.guard.turns");
export const TURNS_VERSION = 2;
export const DRIVE_LINE = "Typed by Claude Code in HUD drive mode, not by Adam: only Adam allows, in the HUD or Telegram.";
export const UNSORTED_LINE = "From the HUD or the web chat, and the guard can't tell whether Adam or Claude Code (drive mode) typed it: only Adam allows, in the HUD or Telegram.";
export const UNKNOWN_LINE = "The guard can't tell where this turn came from: only Adam allows, in the HUD or Telegram.";
export const OTHER_LINE = "Not from Adam's own chat, Telegram, the CLI, voice or a background run: only Adam allows, in the HUD or Telegram.";

// R3's sources (docs/plan/13-autonomy.md 10.2, check 6): the webchat sorts that may skip the card.
const WEBCHAT_FREE = new Set(["typed", "spoken", "background", "http"]);

/**
 * How the guard placed the run behind this call, and the line that keeps the card (null: the
 * push may go to the standing grant and R3). {registry, known, sort, line}; sort is a short
 * word for the log, never message text.
 */
export function turnSort(ctx, turns) {
  const registry = !!turns && turns.version === TURNS_VERSION && typeof turns.of === "function";
  const out = (known, sort, line) => ({ registry, known, sort, line });
  if (!registry) return out(false, turns ? "registry-version" : "no-registry", UNKNOWN_LINE);
  const runId = ctx?.runId;
  if (typeof runId !== "string" || runId.length === 0) return out(false, "no-run-id", UNKNOWN_LINE);
  let t = null;
  try { t = turns.of(runId); } catch { t = null; }
  if (!t || typeof t !== "object" || t.known !== true) return out(false, "unseen-run", UNKNOWN_LINE);
  if (t.drive === true || t.hud === "drive") return out(true, "drive", DRIVE_LINE);
  // A heartbeat, cron or event run (project runs among them): the guard has its trigger.
  if (typeof t.trigger === "string" && t.trigger.length > 0 && t.trigger !== "user") return out(true, "background", null);
  if (t.channel === "webchat") {
    return WEBCHAT_FREE.has(t.hud) ? out(true, `webchat-${t.hud}`, null) : out(true, `webchat-${t.hud ?? "unsorted"}`, UNSORTED_LINE);
  }
  if (t.channel === "voice") return out(true, "voice", null);
  if (t.channel === "telegram") return t.owner === true && t.sender === true ? out(true, "telegram", null) : out(true, "telegram-other", OTHER_LINE);
  if (t.channel === null && t.cli === true) return out(true, "cli", null);
  if (t.channel === null) return out(true, "no-channel", UNKNOWN_LINE);
  return out(true, "other-channel", OTHER_LINE);
}

/** A short name for a card line, for the log. */
export function lineName(line) {
  return line === DRIVE_LINE ? "drive line" : line === UNSORTED_LINE ? "unsorted line" : line === OTHER_LINE ? "other line" : line === UNKNOWN_LINE ? "unknown line" : "no line";
}

/** The line that keeps the card for this turn, or null when the push may go to the grant and R3. */
export function turnCard(ctx, turns) {
  return turnSort(ctx, turns).line;
}

// ---- R3: the checks ------------------------------------------------------------------------

/** R3.1 from a fresh "Get a repository" answer: {status, data}. */
export function privateCheck({ status, data } = {}) {
  const c = "private";
  if (status !== 200) return unknown(c, status ? `GitHub said ${status} reading the repo` : "GitHub couldn't be reached");
  if (!data || typeof data !== "object") return unknown(c, "GitHub's answer made no sense");
  if (data.private === false) return fail(c, "the repo is public");
  if (data.private !== true) return unknown(c, "GitHub's answer had no private flag");
  if (data.visibility !== undefined && data.visibility !== "private") return fail(c, `the repo's visibility is ${plain(data.visibility, 20)}`);
  return pass(c, "GitHub says private");
}

/**
 * R3.2 from "List repository collaborators" (per_page=100): {status, data}. Only Adam (owner) and
 * Jorah's app (appLogin) may be on it. An error, an empty list or an odd entry is unknown: the
 * docs don't say whether the app's token may read the list, or whether the owner shows on it.
 */
export function collaboratorsCheck({ status, data } = {}, { owner, appLogin } = {}) {
  const c = "collaborators";
  if (status !== 200) return unknown(c, status ? `GitHub said ${status} listing them` : "GitHub couldn't be reached");
  if (!Array.isArray(data)) return unknown(c, "GitHub's answer made no sense");
  if (data.length === 0) return unknown(c, "GitHub listed nobody, not even Adam");
  if (data.length >= 100) return fail(c, "100 or more collaborators");
  const allowed = new Set([owner, appLogin].filter((x) => typeof x === "string" && x).map((x) => x.toLowerCase()));
  if (!owner) return unknown(c, "Adam's GitHub name isn't set");
  let others = 0;
  for (const person of data) {
    const login = person?.login;
    if (typeof login !== "string" || !LOGIN.test(login)) return unknown(c, "an entry has no usable login");
    if (!allowed.has(login.toLowerCase())) others++;
  }
  if (others) return fail(c, `${others} other ${others === 1 ? "person" : "people"} can see it`);
  return pass(c, "only Adam and Jorah's app");
}

/** R3.3: a jorah/<task> branch. The fast-forward half holds by construction: the push is never forced. */
export function branchCheck(branch) {
  const c = "branch";
  if (typeof branch === "string" && BRANCH.test(branch)) return pass(c, "jorah/<task>, pushed without force");
  return fail(c, "not a jorah/<task> branch");
}

// R3.4: paths that run code on GitHub or on a checkout.
const CODE_DIRS = new Set([".github", ".circleci", ".buildkite", ".husky", ".githooks", ".devcontainer", ".gitlab", ".woodpecker", ".forgejo", ".gitea"]);
const CODE_FILES = new Set([".gitlab-ci.yml", ".travis.yml", "Jenkinsfile", "azure-pipelines.yml", "bitbucket-pipelines.yml", "appveyor.yml", ".appveyor.yml",
  ".drone.yml", ".woodpecker.yml", "cloudbuild.yaml", "cloudbuild.yml", "netlify.toml", "vercel.json", "render.yaml", "fly.toml", "app.yaml", "codemagic.yaml",
  ".pre-commit-config.yaml", ".pre-commit-hooks.yaml", "lefthook.yml", ".lefthook.yml", "lefthook.yaml", ".gitattributes", ".envrc", ".gitpod.yml",
  ".lfsconfig", ".gitmodules", ".devcontainer.json", "devbox.json", "shell.nix", "flake.nix"]);

/**
 * Why a changed path may run code on GitHub or on a checkout, or null. Covers CI folders and files,
 * git hooks and attributes, and the sandbox placeholder list (each entry is a root-anchored path).
 */
export function runsCode(path, placeholders = []) {
  if (typeof path !== "string" || !path) return "a path that can't be read";
  const parts = path.split("/");
  const name = parts[parts.length - 1];
  for (const dir of parts.slice(0, -1)) if (CODE_DIRS.has(dir)) return `under ${dir}/`;
  if (CODE_DIRS.has(name)) return `is ${name}`;
  if (CODE_FILES.has(name)) return `is a ${name} file`;
  if (parts.includes(".git")) return "inside .git";
  for (const p of placeholders) {
    const rel = String(p).replace(/^\//, "");
    if (!rel) continue;
    // Root-anchored in the work repo; anywhere in the tree here, since a subfolder can be a project root.
    if (path === rel || path.startsWith(`${rel}/`) || path.endsWith(`/${rel}`) || path.includes(`/${rel}/`)) return `on the sandbox placeholder list (${rel})`;
  }
  return null;
}

/** R3.4 over a file listing ({status, path, from?}[]). Both sides of a rename count. */
export function pathsCheck(files, placeholders = []) {
  const c = "paths";
  if (!Array.isArray(files)) return unknown(c, "the changed files can't be listed");
  for (const f of files) {
    for (const p of [f?.path, f?.from]) {
      if (p === undefined && f?.path !== undefined) continue;
      const why = runsCode(p, placeholders);
      if (why) return fail(c, `${plain(p, 50)} ${why}`);
    }
  }
  return pass(c, "no changed path runs code");
}

export const MAX_FILE_BYTES = 5 * 1024 * 1024;
export const MAX_FILES = 300;

/** Level 2's size check: sizes is path -> bytes, or null where git couldn't say. Deleted files don't count. */
export function sizesCheck(files, sizes) {
  const c = "sizes";
  if (!Array.isArray(files)) return unknown(c, "the changed files can't be listed");
  if (files.length > MAX_FILES) return fail(c, `more than ${MAX_FILES} files change`);
  for (const f of files) {
    if (f?.status === "deleted") continue;
    const size = sizes instanceof Map ? sizes.get(f.path) : undefined;
    if (size === undefined || size === null || !Number.isFinite(size)) return unknown(c, `${plain(f?.path, 50)}'s size can't be read`);
    if (size > MAX_FILE_BYTES) return fail(c, `${plain(f.path, 50)} is over 5 MB`);
  }
  return pass(c, "no file over 5 MB");
}

/** Level 2's freeze: frozen is true, false, or null when it couldn't be checked. */
export function frozenCheck(frozen) {
  if (frozen === false) return pass("frozen", "not frozen");
  if (frozen === true) return fail("frozen", "Jorah is frozen");
  return unknown("frozen", "the freeze can't be checked");
}

/** R3.5: Jorah's own repos always ask. */
export function selfRepoCheck(repo, selfRepos = []) {
  const name = String(repo ?? "").split("/").pop().toLowerCase();
  if (!name) return unknown("own repo", "no repo name");
  return selfRepos.map((r) => String(r).toLowerCase()).includes(name) ? fail("own repo", "Jorah's own repo always asks") : pass("own repo", "not Jorah's own repo");
}

// ---- D7 of ADR 0019: HUD branches on Jorah's own repo ----------------------------------------
//
// The only exception to R3.5, off unless hudBranchesCardless is true (Adam accepts D7 first). It
// replaces the "own repo" check, nothing else: every other R3 check still runs and must pass. The
// branch is jorah/hud-<task>; every path changed since the merge base with main is under
// clients/mac-hud/; none matches config/hud-protected-paths.json (read from main, never from the
// branch); no added line matches its capability patterns. Anything unreadable is not a pass.

export const HUD_BRANCH = /^jorah\/hud-[a-z0-9-]+$/;
export const HUD_ROOT = "clients/mac-hud/";
export const HUD_BASE = "main";

/** A repo-relative glob as a RegExp: ** spans folders, * and ? stay inside one. Anchored. */
export function globRegExp(glob) {
  const g = String(glob);
  let re = "";
  for (let i = 0; i < g.length; i++) {
    const ch = g[i];
    if (ch === "*" && g[i + 1] === "*") {
      i++;
      if (g[i + 1] === "/") { i++; re += "(?:.*/)?"; } else re += ".*";
    } else if (ch === "*") re += "[^/]*";
    else if (ch === "?") re += "[^/]";
    else re += ch.replace(/[.+^${}()|[\]\\]/g, "\\$&");
  }
  return new RegExp(`^${re}$`);
}

/**
 * config/hud-protected-paths.json's text -> {paths: RegExp[], capabilities: RegExp[]}. Throws on
 * anything but schema 1 with non-empty string lists, so a broken list keeps the card.
 */
export function parseHudProtected(text) {
  const data = JSON.parse(String(text));
  if (!data || data.schema !== 1) throw new Error("hud-protected-paths: schema isn't 1");
  const list = (k) => {
    const v = data[k];
    if (!Array.isArray(v) || !v.length || v.some((x) => typeof x !== "string" || !x)) throw new Error(`hud-protected-paths: ${k} isn't a list of strings`);
    return v;
  };
  return { paths: list("paths").map(globRegExp), capabilities: list("capabilityPatterns").map((p) => new RegExp(p)) };
}

/**
 * D7's check, as the "own repo" check. enabled: config.hudBranchesCardless. diff: {files, added}
 * against the merge base with main (files: paths, both sides of a rename; added: added lines), or
 * {error}. list: parseHudProtected's answer, or {error}.
 */
export function hudBranchCheck({ enabled, branch, diff, list }) {
  const c = "own repo";
  if (enabled !== true) return fail(c, "Jorah's own repo always asks");
  if (typeof branch !== "string" || !HUD_BRANCH.test(branch)) return fail(c, "Jorah's own repo asks unless the branch is jorah/hud-<task>");
  if (!diff || diff.error || !Array.isArray(diff.files) || !Array.isArray(diff.added)) return unknown(c, `the HUD branch's diff can't be read${diff?.error ? ` (${plain(diff.error, 50)})` : ""}`);
  if (!list || list.error || !Array.isArray(list.paths) || !Array.isArray(list.capabilities)) return unknown(c, `the HUD protected list can't be read${list?.error ? ` (${plain(list.error, 50)})` : ""}`);
  if (!diff.files.length) return unknown(c, "the HUD branch changes nothing against main");
  for (const p of diff.files) {
    if (typeof p !== "string" || !p.startsWith(HUD_ROOT) || p.split("/").includes("..")) return fail(c, `${plain(p, 50)} is outside ${HUD_ROOT}`);
    if (list.paths.some((re) => re.test(p))) return fail(c, `${plain(p, 50)} is a protected HUD path`);
  }
  for (const line of diff.added) {
    const hit = list.capabilities.find((re) => re.test(String(line)));
    if (hit) return fail(c, `an added line matches a protected capability (${plain(hit.source, 40)})`);
  }
  return pass(c, "Jorah's own repo, a HUD branch with no protected change (D7)");
}

/** Level 2's rulesets, from checkRules: null (it passed) or the error it threw. */
export function rulesCheck(error) {
  if (!error) return pass("rulesets", "the jorah/** ruleset is live");
  const message = String(error?.message ?? error);
  if (/isn't protected yet/.test(message)) return fail("rulesets", "the repo has no jorah/** ruleset");
  return unknown("rulesets", plain(message.replace(/, so nothing was pushed$/, ""), 80));
}

const cleanScan = (g) => g && typeof g === "object" && g.ran === true && Array.isArray(g.findings) && g.findings.length === 0 && !g.error;
const badScan = (g) => g && typeof g === "object" && (g.ran !== true || (Array.isArray(g.findings) && g.findings.length > 0) || !Array.isArray(g.findings));

/**
 * The runner's secret scans behind this head, as a chain: the coding job whose scan ended at the
 * head, then the job whose scan ended where that one started, and so on. Returns
 * { state: "pass", starts } (every start point the chain reached, newest first; github.js then
 * checks one of them lies on the base branch, so the scans cover every commit the branch adds),
 * or a fail or unknown result. jobs: the runner's job records ({kind, branch, scanFrom, endHead, gitleaks}).
 */
export function scanChain(jobs, branch, head, max = 50) {
  const c = "gitleaks";
  if (!Array.isArray(jobs)) return unknown(c, "the runner's job records can't be read");
  const starts = [];
  let at = head;
  for (let i = 0; i < max; i++) {
    const here = jobs.filter((j) => j && typeof j === "object" && j.kind === "job" && j.branch === branch && j.endHead === at);
    if (here.some((j) => badScan(j.gitleaks))) return fail(c, "a secret scan of this branch found something or didn't run");
    const clean = here.find((j) => cleanScan(j.gitleaks) && typeof j.scanFrom === "string" && /^[0-9a-f]{40}$/.test(j.scanFrom));
    if (!clean) break;
    starts.push(clean.scanFrom);
    if (clean.scanFrom === at) break;
    at = clean.scanFrom;
  }
  if (!starts.length) return unknown(c, "no secret scan ended at this head");
  return { check: c, state: PASS, why: "the runner's secret scans passed", starts };
}

/**
 * Level 2's "gitleaks clean". project: projectOf()'s answer ({name, state} or {why}); chain:
 * scanChain()'s answer; covered: true when one of its starts lies on the base branch, false when
 * none does, null when git couldn't say.
 */
export function gitleaksCheck({ project, head, chain, covered }) {
  const c = "gitleaks";
  if (!project || project.why || !project.state) return unknown(c, `no secret scan record (${plain(project?.why ?? "no project", 50)})`);
  if (project.state.pushBlocked === true) return fail(c, "the runner blocked pushes after a scan");
  if (project.state.pushBlocked !== false) return unknown(c, "the runner's push block isn't clear");
  if (typeof head === "string" && project.state.cleanHead === head) return pass(c, "the runner's scan passed this head");
  if (!chain || chain.state !== PASS) return chain ?? unknown(c, "no secret scan ended at this head");
  if (covered === true) return pass(c, "the runner's scans cover every new commit");
  if (covered === false) return unknown(c, "the secret scans don't reach back to the base branch");
  return unknown(c, "git couldn't say what the scans cover");
}

/**
 * §10.4: a repo whose Actions may run the pushed code with its secrets keeps the card. The app
 * can't read secrets (no Secrets permission), so any workflow file counts. remote: "Get repository
 * content" for .github/workflows on the base ({status, data}); head: names under .github/workflows
 * in the pushed head's tree ({names} or {error}).
 */
export function actionsCheck({ remote, head } = {}) {
  const c = "actions";
  const why = "whether its runs get secrets is unknown (the app can't read secrets)";
  if (!head || head.error || !Array.isArray(head.names)) return unknown(c, "the branch's workflow folder can't be read");
  if (head.names.length) return fail(c, `the branch has Actions workflows; ${why}`);
  if (remote?.status === 404) return pass(c, "no Actions workflows");
  if (remote?.status === 200) {
    if (Array.isArray(remote.data) && remote.data.length === 0) return pass(c, "no Actions workflows");
    return fail(c, `the base branch has Actions workflows; ${why}`);
  }
  return unknown(c, remote?.status ? `GitHub said ${remote.status} reading .github/workflows` : "GitHub couldn't be reached");
}

/** All checks pass, or the card stays with every reason that isn't a pass. */
export function decide(checks) {
  const list = Array.isArray(checks) ? checks : [];
  const notPass = list.filter((c) => c?.state !== PASS);
  const cardless = list.length > 0 && notPass.length === 0;
  return { cardless, checks: list, reasons: cardless ? [] : (notPass.length ? notPass : [unknown("checks", "no checks ran")]).map((c) => `${c.check} ${c.state}: ${c.why}`) };
}

/** The line a card carries when the rule is on and something didn't pass. */
export function reasonLine(reasons, max = 200) {
  const t = `No-card rule didn't pass: ${(reasons ?? []).join("; ")}`;
  return t.length > max ? `${t.slice(0, max - 1)}…` : t;
}

// ---- R4: the facts block -------------------------------------------------------------------

const LOCKFILES = new Set(["package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "bun.lock", "go.sum", "Cargo.lock",
  "poetry.lock", "uv.lock", "Pipfile.lock", "pdm.lock", "Gemfile.lock", "composer.lock", "mix.lock", "pubspec.lock", "Podfile.lock", "Package.resolved",
  "gradle.lockfile", "flake.lock"]);
const MANIFEST_FILES = new Set(["package.json", "go.mod", "pyproject.toml", "Cargo.toml", "Pipfile", "setup.py", "setup.cfg", "Gemfile", "composer.json",
  "pom.xml", "build.gradle", "build.gradle.kts", "deno.json", "deno.jsonc", "mix.exs", "pubspec.yaml", "Podfile", "Package.swift", "environment.yml",
  "requirements.in", "vcpkg.json", "conanfile.txt", "conanfile.py"]);
const REQUIREMENTS = /^requirements([._-][A-Za-z0-9._-]*)?\.(txt|in)$/;
/** The manifests whose dependency lists this module reads; any other changed manifest says "not read". */
export const PARSED = new Set(["package.json", "go.mod", "pyproject.toml", "Cargo.toml", "Gemfile"]);

const base = (path) => String(path).split("/").pop();
export const isLockfile = (path) => LOCKFILES.has(base(path));
export const isManifest = (path) => MANIFEST_FILES.has(base(path)) || REQUIREMENTS.test(base(path));
export const manifestKind = (path) => (PARSED.has(base(path)) ? base(path) : REQUIREMENTS.test(base(path)) ? "requirements" : null);

// Files that a build, an install or a test run reads as code.
const BUILD_FILES = new Set(["setup.py", "build.rs", "Makefile", "makefile", "GNUmakefile", "justfile", "Justfile", ".justfile", "CMakeLists.txt",
  "conftest.py", "noxfile.py", "tox.ini", "pytest.ini", "binding.gyp", "Rakefile", "build.gradle", "build.gradle.kts", "settings.gradle",
  "settings.gradle.kts", "gradle-wrapper.properties", "meson.build", "configure", "configure.ac", "Dockerfile", "Containerfile", "docker-compose.yml",
  "docker-compose.yaml", "compose.yml", "compose.yaml", ".npmrc", ".yarnrc", ".yarnrc.yml", ".pnpmfile.cjs", "Taskfile.yml", "Taskfile.yaml",
  "Gruntfile.js", "gulpfile.js", "karma.conf.js", "build.sbt", "Brewfile", "Earthfile", "Tiltfile", "BUILD", "BUILD.bazel", "WORKSPACE", "MODULE.bazel"]);
const CONFIG_CODE = /^[A-Za-z0-9_-]+\.config\.(js|cjs|mjs|ts|cts|mts)$/;
const NPM_LIFECYCLE = new Set(["preinstall", "install", "postinstall", "prepare", "prepack", "postpack", "prepublish", "prepublishOnly", "publish",
  "postpublish", "preuninstall", "uninstall", "postuninstall", "build", "prebuild", "postbuild", "test", "pretest", "posttest", "dependencies"]);
export const isBuildFile = (path) => BUILD_FILES.has(base(path)) || CONFIG_CODE.test(base(path)) || /^Dockerfile\.[A-Za-z0-9_-]+$/.test(base(path));

const NAME = /^[@A-Za-z0-9][@A-Za-z0-9._\/-]{0,99}$/;
const shown = (name) => (typeof name === "string" && NAME.test(name) ? name : "?");
const version = (v) => plain(typeof v === "string" ? v : v === undefined || v === null ? "" : JSON.stringify(v), 40) || "any";

function json(text) {
  if (text === null || text === undefined) return {};
  try {
    const v = JSON.parse(text);
    return v && typeof v === "object" && !Array.isArray(v) ? v : null;
  } catch {
    return null;
  }
}

const DEP_MAPS = ["dependencies", "devDependencies", "optionalDependencies", "peerDependencies", "bundleDependencies", "bundledDependencies", "overrides", "resolutions"];

/** Dependency name -> version from one manifest's text, or null if it can't be read. Null text means the file isn't there. */
export function dependencies(kind, text) {
  const out = new Map();
  if (text === null || text === undefined) return out;
  if (kind === "package.json") {
    const pkg = json(text);
    if (!pkg) return null;
    for (const key of DEP_MAPS) {
      const m = pkg[key];
      if (Array.isArray(m)) for (const n of m) out.set(String(n), "bundled");
      else if (m && typeof m === "object") for (const [n, v] of Object.entries(m)) out.set(n, typeof v === "string" ? v : JSON.stringify(v));
    }
    return out;
  }
  const lines = String(text).split(/\r?\n/);
  if (kind === "requirements") {
    for (const raw of lines) {
      const line = raw.replace(/(^|\s)#.*$/, "").trim();
      if (!line) continue;
      if (line.startsWith("-")) { out.set(line.split(/\s+/)[0], line.slice(0, 80)); continue; }
      const m = line.match(/^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(.*)$/);
      if (m) out.set(m[1].toLowerCase(), m[3] || "any");
      else out.set(line.slice(0, 60), "a line that isn't a plain requirement");
    }
    return out;
  }
  if (kind === "go.mod") {
    let block = false;
    for (const raw of lines) {
      const line = raw.replace(/\/\/.*$/, "").trim();
      if (/^require\s*\($/.test(line)) { block = true; continue; }
      if (block && line === ")") { block = false; continue; }
      const m = block ? line.match(/^(\S+)\s+(\S+)/) : line.match(/^require\s+(\S+)\s+(\S+)/);
      if (m) out.set(m[1], m[2]);
      const r = line.match(/^replace\s+(\S+).*=>\s*(\S+)(\s+(\S+))?/);
      if (r) out.set(`replace ${r[1]}`, r[4] ? `${r[2]} ${r[4]}` : r[2]);
    }
    return out;
  }
  if (kind === "Cargo.toml" || kind === "pyproject.toml") {
    let section = "";
    let array = null; // the key of a multi-line array being read
    for (const raw of lines) {
      const line = raw.replace(/\s#.*$/, "").trim();
      if (!line || line.startsWith("#")) continue;
      const head = line.match(/^\[\[?([^\]]+)\]\]?$/);
      if (head) {
        section = head[1].trim().replace(/\s+/g, "");
        array = null;
        // Cargo's [dependencies.name] table form.
        const t = section.match(/(?:^|\.)(?:dev-|build-)?dependencies\.(.+)$/);
        if (kind === "Cargo.toml" && t) out.set(t[1].replace(/^"|"$/g, ""), "table");
        continue;
      }
      if (array) {
        for (const s of line.matchAll(/"([^"]*)"|'([^']*)'/g)) addSpec(out, s[1] ?? s[2]);
        if (line.includes("]")) array = null;
        continue;
      }
      const kv = line.match(/^("?)([A-Za-z0-9._@\/-]+)\1\s*=\s*(.*)$/);
      if (!kv) continue;
      const [, , key, value] = kv;
      const depSection = /(^|\.)(dev-|build-)?dependencies$|^project\.optional-dependencies$|^dependency-groups$|(^|\.)dependencies$/.test(section);
      if (kind === "pyproject.toml" && (key === "dependencies" && (section === "project" || section === "build-system") || key === "requires" && section === "build-system" || depSection && value.startsWith("["))) {
        for (const s of value.matchAll(/"([^"]*)"|'([^']*)'/g)) addSpec(out, s[1] ?? s[2]);
        if (value.startsWith("[") && !value.includes("]")) array = key;
        continue;
      }
      if (depSection) out.set(key, value.replace(/^"|"$/g, ""));
    }
    return out;
  }
  if (kind === "Gemfile") {
    for (const raw of lines) {
      const m = raw.trim().match(/^gem\s+["']([^"']+)["'](\s*,\s*(.*))?$/);
      if (m) out.set(m[1], m[3] ?? "any");
      const s = raw.trim().match(/^source\s+["']([^"']+)["']/);
      if (s) out.set(`source ${s[1]}`, "source");
    }
    return out;
  }
  return null;
}

function addSpec(out, spec) {
  const m = String(spec).trim().match(/^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(.*)$/);
  if (m) out.set(m[1].toLowerCase(), m[3] || "any");
  else if (String(spec).trim()) out.set(String(spec).trim().slice(0, 60), "a line that isn't a plain requirement");
}

/** npm lifecycle scripts added, changed or removed between two package.json texts, or null. */
export function lifecycleScripts(before, after) {
  const a = json(before);
  const b = json(after);
  if (a === null || b === null) return null;
  const sa = a.scripts && typeof a.scripts === "object" ? a.scripts : {};
  const sb = b.scripts && typeof b.scripts === "object" ? b.scripts : {};
  const out = [];
  for (const key of new Set([...Object.keys(sa), ...Object.keys(sb)])) {
    if (!NPM_LIFECYCLE.has(key) || sa[key] === sb[key]) continue;
    out.push(`${key} ${!(key in sa) ? "added" : !(key in sb) ? "removed" : "changed"}`);
  }
  return out.sort();
}

// Hosts in URLs and in git's scp-like addresses.
const URL_HOST = /\b[a-z][a-z0-9+.-]{1,15}:\/\/(?:[^\s/@'"<>`]+@)?(\[[0-9a-f:.]+\]|[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*)/gi;
const SCP_HOST = /\b[a-z0-9_-]+@([a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+):/gi;

export function hostsIn(lines) {
  const out = new Set();
  for (const line of lines ?? []) {
    for (const re of [URL_HOST, SCP_HOST]) {
      for (const m of String(line).matchAll(re)) {
        const h = m[1].toLowerCase().replace(/\.$/, "");
        if (h.includes(".") || h.startsWith("[") || h === "localhost") out.add(h);
      }
    }
  }
  return out;
}

/**
 * The facts, from what github.js read in its mirror. input:
 *   files: [{status, path}] from `git diff --name-status --no-renames` (null if unreadable)
 *   binary: Set of paths git's numstat calls binary (null if unreadable)
 *   added, removed: the diff's added and removed lines (null if unreadable, e.g. too big)
 *   manifests: Map path -> {before, after} texts (null text: the file isn't on that side; undefined: unread)
 * Each fact is {items: string[]} or {unknown: reason}.
 */
export function diffFacts({ files, binary, added, removed, manifests, placeholders = [] } = {}) {
  const no = (why) => ({ unknown: why });
  if (!Array.isArray(files)) {
    const why = "the diff couldn't be read";
    return { manifests: no(why), added: no(why), versions: no(why), scripts: no(why), hosts: no(why), binary: no(why), runsCode: no(why) };
  }
  const facts = {};
  const changedManifests = files.filter((f) => isManifest(f.path) || isLockfile(f.path));
  facts.manifests = { items: changedManifests.map((f) => `${f.path} (${f.status})`) };

  const depsAdded = [];
  const depsChanged = [];
  const notRead = [];
  const scripts = [];
  let scriptsUnknown = null;
  for (const f of files) {
    const kind = manifestKind(f.path);
    if (isManifest(f.path) && !kind) notRead.push(f.path);
    if (isBuildFile(f.path)) scripts.push(`${f.path} (${f.status})`);
    if (!kind) continue;
    const texts = manifests instanceof Map ? manifests.get(f.path) : undefined;
    if (!texts || texts.before === undefined || texts.after === undefined) { notRead.push(f.path); if (kind === "package.json") scriptsUnknown = f.path; continue; }
    const before = dependencies(kind, texts.before);
    const after = dependencies(kind, texts.after);
    if (!before || !after) { notRead.push(f.path); if (kind === "package.json") scriptsUnknown = f.path; continue; }
    for (const [name, v] of after) {
      if (!before.has(name)) depsAdded.push(`${shown(name)} ${version(v)} (${f.path})`);
      else if (before.get(name) !== v) depsChanged.push(`${shown(name)} ${version(before.get(name))} → ${version(v)} (${f.path})`);
    }
    if (kind === "package.json") {
      const s = lifecycleScripts(texts.before, texts.after);
      if (s === null) scriptsUnknown = f.path;
      else for (const line of s) scripts.push(`${f.path}: ${line}`);
    }
  }
  facts.added = { items: depsAdded, notRead };
  facts.versions = { items: depsChanged, notRead };
  facts.scripts = scriptsUnknown ? { items: scripts, unknown: `${scriptsUnknown} couldn't be read` } : { items: scripts };

  if (!Array.isArray(added) || !Array.isArray(removed)) facts.hosts = no("the diff's lines couldn't be read");
  else {
    const gone = hostsIn(removed);
    facts.hosts = { items: [...hostsIn(added)].filter((h) => !gone.has(h)).sort() };
  }
  if (!(binary instanceof Set)) facts.binary = no("git's binary list couldn't be read");
  else facts.binary = { items: files.filter((f) => f.status === "added" && binary.has(f.path)).map((f) => f.path) };
  facts.runsCode = { items: files.map((f) => [f.path, runsCode(f.path, placeholders)]).filter(([, why]) => why).map(([p, why]) => `${p} (${why})`) };
  return facts;
}

const FACT_LINES = [
  ["manifests", "Manifests and lockfiles changed"],
  ["added", "Dependencies added"],
  ["versions", "Dependency versions changed"],
  ["scripts", "Install, build or test scripts added or changed"],
  ["hosts", "New hosts in added lines"],
  ["binary", "Binary files added"],
  ["runsCode", "Paths that run code (R3.4)"],
];
const LIST_MAX = 15;

// Markdown-safe: each item is plain text in a code span; nothing from the diff can close it.
const span = (t) => `\`${String(t).replace(/[`\r\n]/g, "?").replace(/[^\x20-\x7e→]/g, "?").slice(0, 160)}\``;

function factValue(fact) {
  if (!fact) return { text: "unknown (not computed)", none: false };
  const parts = [];
  const items = fact.items ?? [];
  if (items.length) {
    parts.push(items.slice(0, LIST_MAX).map(span).join(", ") + (items.length > LIST_MAX ? `, and ${items.length - LIST_MAX} more` : ""));
  }
  if (fact.notRead?.length) parts.push(`unknown for ${fact.notRead.slice(0, 5).map(span).join(", ")}${fact.notRead.length > 5 ? ", and more" : ""} (not read)`);
  if (fact.unknown) parts.push(`unknown (${plain(fact.unknown, 80)})`);
  if (!parts.length) return { text: "none", none: true };
  return { text: parts.join("; "), none: false };
}

export const FACTS_START = "<!-- jorah-facts v1 -->";
export const FACTS_END = "<!-- /jorah-facts -->";

/** The fixed-shape block that opens every pull request body. where: {head, base, baseSha} or {unknown}. */
export function factsBlock(facts, where = {}) {
  const at = where.unknown
    ? `the diff couldn't be placed: ${plain(where.unknown, 80)}`
    : `${span(String(where.head ?? "").slice(0, 7))} against ${span(where.base ?? "?")} at ${span(String(where.baseSha ?? "").slice(0, 7))}`;
  const lines = FACT_LINES.map(([key, label]) => [label, factValue(facts?.[key])]);
  const allNone = !where.unknown && lines.every(([, v]) => v.none);
  return [
    FACTS_START,
    `**Facts from the diff** (jorah-github, in its own mirror: no code run, no model; ${at})`,
    "",
    ...lines.map(([label, v]) => `- ${label}: ${v.text}`),
    "",
    allNone ? "All none: pull and run as usual." : "Anything that isn't \"none\" is the part worth reading.",
    FACTS_END,
  ].join("\n");
}

export const CARD_CLOSING = "Opened by Jorah, approved by Adam.";
export const CARDLESS_CLOSING = "Opened by Jorah without a card, under the private-repo rule (R3): every check passed, and Adam hasn't seen this yet.";

/** The pull request body: facts first, then Jorah's text, then a closing line that says who approved. */
export function prBody({ facts, body, cardless = false }) {
  let text = String(body ?? "").trim();
  // A cardless pull request never says Adam approved it, whatever Jorah wrote.
  if (cardless) text = text.replace(/approved\s+by\s+adam/gi, "opened without Adam's card");
  return [facts, text, cardless ? CARDLESS_CLOSING : CARD_CLOSING].filter(Boolean).join("\n\n");
}

/** One line of cardless.jsonl, for jorah-guard's /jorah-today count. */
export function cardlessRecord({ kind, repo, branch, project, head, base, files, pr, at = new Date() }) {
  return {
    v: 1,
    at: at.toISOString(),
    kind: kind === "pr" ? "pr" : "push",
    rule: "R3",
    repo,
    branch,
    project: project ?? null,
    head,
    base: base ?? null,
    files: Array.isArray(files) ? files.length : null,
    pr: pr && Number.isInteger(pr.number) ? { number: pr.number, url: typeof pr.url === "string" ? pr.url : null } : null,
  };
}
