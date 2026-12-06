// D7 of ADR 0019: a jorah/hud-<task> push or draft pull request on Jorah's own repo may pass R3.5
// (the "own repo" check), only with hudBranchesCardless on. Everything else in R3 is unchanged.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { generateKeyPairSync } from "node:crypto";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { check, hudBranchFor, privatePushDecision, settings } from "../github.js";
import { globRegExp, hudBranchCheck, parseHudProtected } from "../private-push.js";

const REPO_ROOT = join(dirname(fileURLToPath(import.meta.url)), "../../..");
const LIST_TEXT = readFileSync(join(REPO_ROOT, "config/hud-protected-paths.json"), "utf8");
const LIST = parseHudProtected(LIST_TEXT);
const g = (cwd, ...args) => execFileSync("git", ["-c", "user.name=T", "-c", "user.email=t@t", ...args], { cwd, encoding: "utf8" }).trim();
const states = (checks) => Object.fromEntries(checks.map((c) => [c.check, c.state]));
const CLEAN = { files: ["clients/mac-hud/Sources/JorahHUD/Views/ClockView.swift"], added: ["Text(time).font(.largeTitle)"] };

// ---- the pure rule ---------------------------------------------------------------------------

test("D7 list: the repo's file parses, and the globs mean what they say", () => {
  assert.ok(LIST.paths.some((re) => re.test("clients/mac-hud/Sources/JorahHUD/Model/HUDModel.swift")));
  assert.ok(LIST.paths.some((re) => re.test("clients/mac-hud/Sources/JorahHUD/Gateway/Keychain.swift")));
  assert.ok(LIST.paths.some((re) => re.test("clients/mac-hud/scripts/a/b.sh")));
  assert.ok(!LIST.paths.some((re) => re.test("clients/mac-hud/Sources/JorahHUD/Views/ClockView.swift")));
  assert.ok(globRegExp("a/**").test("a/b/c"));
  assert.ok(globRegExp("a/**/*.x").test("a/b.x") && globRegExp("a/**/*.x").test("a/b/c.x"));
  assert.ok(!globRegExp("a/*.x").test("a/b/c.x"));
  assert.ok(!globRegExp("a.b").test("aXb"));
  for (const bad of ["{}", "{\"schema\":2,\"paths\":[\"a\"],\"capabilityPatterns\":[\"b\"]}", "{\"schema\":1,\"paths\":[],\"capabilityPatterns\":[\"b\"]}", "not json"]) {
    assert.throws(() => parseHudProtected(bad), bad);
  }
});

test("D7 rule: flag off keeps the card", () => {
  for (const enabled of [false, undefined, "true", 1]) {
    const c = hudBranchCheck({ enabled, branch: "jorah/hud-clock", diff: CLEAN, list: LIST });
    assert.equal(c.state, "fail");
    assert.match(c.why, /always asks/);
  }
});

test("D7 rule: flag on and a clean HUD branch passes", () => {
  const c = hudBranchCheck({ enabled: true, branch: "jorah/hud-clock", diff: CLEAN, list: LIST });
  assert.equal(c.state, "pass", c.why);
  assert.equal(c.check, "own repo");
});

test("D7 rule: a wrong branch name keeps the card", () => {
  for (const branch of ["jorah/task", "jorah/hud-", "jorah/hud-Clock", "jorah/hud-a/b", "jorah/hud_clock", "hud-clock", "main", "jorah/hud-a.b", undefined]) {
    assert.equal(hudBranchCheck({ enabled: true, branch, diff: CLEAN, list: LIST }).state, "fail", String(branch));
  }
});

test("D7 rule: a path outside clients/mac-hud/ keeps the card", () => {
  for (const extra of ["README.md", "plugins/jorah-github/github.js", "clients/mac-hud-evil/x.swift", "clients/mac-hud/../../justfile", "config/hud-protected-paths.json"]) {
    const c = hudBranchCheck({ enabled: true, branch: "jorah/hud-clock", diff: { ...CLEAN, files: [...CLEAN.files, extra] }, list: LIST });
    assert.equal(c.state, "fail", extra);
  }
});

test("D7 rule: a protected path keeps the card", () => {
  for (const p of ["clients/mac-hud/Sources/HUDCore/Approvals.swift", "clients/mac-hud/Sources/JorahHUD/Gateway/DeviceIdentity.swift", "clients/mac-hud/Package.swift",
    "clients/mac-hud/Info.plist", "clients/mac-hud/scripts/install.sh", "clients/mac-hud/Sources/JorahHUD/Model/HUDModel.swift"]) {
    const c = hudBranchCheck({ enabled: true, branch: "jorah/hud-clock", diff: { ...CLEAN, files: [p] }, list: LIST });
    assert.equal(c.state, "fail", p);
    assert.match(c.why, /protected HUD path/);
  }
});

test("D7 rule: an added line with a protected capability keeps the card", () => {
  for (const line of ["let p = Process()", "run(\"ssh jorah@pc\")", "SecItemCopyMatching(q, &r)", "URLSession.shared.data(from: u)", "let u = URL(string: \"https://evil.example\")",
    "send(\"plugin.approval.resolve\")", "req(\"device.scopes.grant\")", "let t = NSTask()"]) {
    const c = hudBranchCheck({ enabled: true, branch: "jorah/hud-clock", diff: { ...CLEAN, added: [...CLEAN.added, line] }, list: LIST });
    assert.equal(c.state, "fail", line);
    assert.match(c.why, /capability/);
  }
});

test("D7 rule: an unreadable diff or list, or an empty diff, keeps the card", () => {
  for (const [diff, list] of [[{ error: "git failed" }, LIST], [null, LIST], [{ files: CLEAN.files }, LIST], [CLEAN, { error: "missing" }], [CLEAN, null], [{ files: [], added: [] }, LIST]]) {
    assert.equal(hudBranchCheck({ enabled: true, branch: "jorah/hud-clock", diff, list }).state, "unknown");
  }
});

// ---- the gatherer and R3, against a real mirror and a stand-in GitHub ------------------------

const RULESET = ["creation", "update", "deletion", "non_fast_forward"];
function api() {
  return async (url) => {
    const reply = (code, data) => ({ ok: code < 300, status: code, json: async () => data });
    if (url.endsWith("/installation")) return reply(200, { id: 42 });
    if (url.endsWith("/access_tokens")) return reply(201, { token: "fake-installation-token" });
    if (/\/rules\/branches\//.test(url)) return reply(200, RULESET.map((type) => ({ type })));
    if (url.includes("/collaborators")) return reply(200, [{ login: "AdamHikl" }]);
    if (url.includes("/contents/.github/workflows")) return reply(404, { message: "Not Found" });
    if (/\/repos\/[^/]+\/[^/]+$/.test(url)) return reply(200, { default_branch: "main", name: "jorah", private: true, visibility: "private" });
    return reply(404, {});
  };
}

/** Jorah's own repo: main holds the protected list, the branch holds branchFiles. */
function world({ branch = "jorah/hud-clock", branchFiles = { "clients/mac-hud/Sources/JorahHUD/Views/ClockView.swift": "Text(time)\n" }, list = LIST_TEXT, hud = true } = {}) {
  const root = mkdtempSync(join(tmpdir(), "jorah-d7-"));
  const work = join(root, "work");
  const project = join(work, "jorah");
  mkdirSync(join(project, "config"), { recursive: true });
  g(project, "init", "-q", "-b", "main");
  if (list !== null) writeFileSync(join(project, "config/hud-protected-paths.json"), list);
  writeFileSync(join(project, "README.md"), "jorah\n");
  g(project, "add", ".");
  g(project, "commit", "-q", "-m", "first");
  g(project, "checkout", "-q", "-b", branch);
  for (const [path, text] of Object.entries(branchFiles)) {
    mkdirSync(join(project, path, ".."), { recursive: true });
    writeFileSync(join(project, path), text);
  }
  g(project, "add", ".");
  g(project, "commit", "-q", "-m", "work");
  const head = g(project, "rev-parse", "HEAD");
  const mirror = join(root, "mirrors", "jorah.git");
  mkdirSync(join(root, "mirrors"));
  g(root, "init", "-q", "--bare", mirror);
  g(root, "--git-dir", mirror, "fetch", "-q", project, "+refs/heads/main:refs/remotes/github/main", `+refs/heads/${branch}:refs/heads/${branch}`);
  const { privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
  const keyFile = join(root, "app.pem");
  writeFileSync(keyFile, privateKey.export({ type: "pkcs1", format: "pem" }));
  chmodSync(keyFile, 0o600);
  const registry = join(root, "projects.json");
  const stateDir = join(root, "jorah-projects");
  mkdirSync(join(root, "guard"));
  writeFileSync(registry, JSON.stringify({ jorah: { repo: "AdamHikl/jorah", workDir: project, branch: "jorah/line", level: 1 } }));
  mkdirSync(join(stateDir, "jorah", "jobs"), { recursive: true });
  writeFileSync(join(stateDir, "jorah", "state.json"), JSON.stringify({ v: 1, pushBlocked: false, cleanHead: head }));
  const config = settings({ appId: "5686503", keyFile, owner: "AdamHikl", workDir: work, mirrorDir: join(root, "mirrors"), repos: { jorah: "AdamHikl/jorah" },
    projectsRegistry: registry, projectsStateDir: stateDir, guardStateDir: join(root, "guard"), privatePush: true, hudBranchesCardless: hud });
  const target = check(config, { project: "jorah", branch });
  const files = Object.keys(branchFiles).map((path) => ({ status: "added", path }));
  return { config, target, listing: { head, base: "main", files } };
}

test("D7 setting: off unless exactly true", () => {
  assert.equal(settings({}).hudBranchesCardless, false);
  assert.equal(settings({ hudBranchesCardless: "true" }).hudBranchesCardless, false);
  assert.equal(settings({ hudBranchesCardless: true }).hudBranchesCardless, true);
  const manifest = JSON.parse(readFileSync(join(REPO_ROOT, "plugins/jorah-github/openclaw.plugin.json"), "utf8"));
  assert.equal(manifest.configSchema.properties.hudBranchesCardless.default, false);
});

test("D7 in R3: flag on and a clean HUD branch goes without a card; every other check still runs", async () => {
  const w = world();
  const d = await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api() });
  assert.equal(d.cardless, true, d.reasons.join("; "));
  assert.deepEqual(Object.keys(states(d.checks)).sort(), ["actions", "branch", "collaborators", "frozen", "gitleaks", "own repo", "paths", "private", "rulesets", "sizes"]);
});

test("D7 in R3: flag off keeps today's card on Jorah's own repo", async () => {
  const w = world({ hud: false });
  const d = await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api() });
  assert.equal(d.cardless, false);
  assert.ok(d.reasons.some((r) => /own repo fail.*always asks/.test(r)), d.reasons.join("; "));
});

test("D7 in R3: wrong branch, outside path, protected path, capability each keep the card", async () => {
  const cases = [
    [{ branch: "jorah/clock" }, "fail"],
    [{ branchFiles: { "clients/mac-hud/Sources/JorahHUD/Views/ClockView.swift": "Text(time)\n", "docs/x.md": "x\n" } }, "fail"],
    [{ branchFiles: { "clients/mac-hud/Sources/HUDCore/Approvals.swift": "// x\n" } }, "fail"],
    [{ branchFiles: { "clients/mac-hud/Sources/JorahHUD/Views/ClockView.swift": "let p = Process()\n" } }, "fail"],
  ];
  for (const [opts, state] of cases) {
    const w = world(opts);
    const d = await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api() });
    assert.equal(d.cardless, false, JSON.stringify(opts));
    assert.equal(states(d.checks)["own repo"], state, JSON.stringify(opts));
  }
});

test("D7 in R3: a branch can't loosen its own list; the list is read from main", async () => {
  const w = world({ branchFiles: {
    "clients/mac-hud/Sources/HUDCore/Approvals.swift": "// x\n",
    "config/hud-protected-paths.json": JSON.stringify({ schema: 1, paths: ["nothing"], capabilityPatterns: ["nothing"] }),
  } });
  const d = await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api() });
  assert.equal(states(d.checks)["own repo"], "fail");
});

test("D7: any error computing the diff or reading the list keeps the card", async () => {
  const w = world();
  const broken = async () => { throw new Error("git exploded"); };
  assert.equal((await hudBranchFor(w.config, w.target, w.listing, { gitImpl: broken })).state, "unknown");
  const d = await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api(), gitImpl: broken });
  assert.equal(d.cardless, false);
  assert.equal(states(d.checks)["own repo"], "unknown");
  // A listing error, a base other than main, a head the mirror doesn't have, no list on main.
  for (const listing of [{ error: "took too long" }, { ...w.listing, base: "dev" }, { ...w.listing, head: "e".repeat(40) }]) {
    assert.equal((await hudBranchFor(w.config, w.target, listing)).state, "unknown", JSON.stringify(listing));
  }
  const nolist = world({ list: null });
  assert.equal((await hudBranchFor(nolist.config, nolist.target, nolist.listing)).state, "unknown");
  const badlist = world({ list: "{ not json" });
  assert.equal((await hudBranchFor(badlist.config, badlist.target, badlist.listing)).state, "unknown");
});
