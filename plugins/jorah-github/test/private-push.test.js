// R3 (the private-repo rule) and R4 (the facts block) of docs/plan/13-autonomy.md section 10.2.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { generateKeyPairSync } from "node:crypto";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { PROBE_BRANCH, check, logCardless, prFacts, prFlow, privatePushDecision, settings } from "../github.js";
import {
  CARDLESS_CLOSING, CARD_CLOSING, FACTS_END, FACTS_START, actionsCheck, branchCheck, cardlessRecord, collaboratorsCheck, decide, dependencies, diffFacts,
  factsBlock, frozenCheck, gitleaksCheck, hostsIn, isBuildFile, isLockfile, isManifest, lifecycleScripts, pathsCheck, prBody, privateCheck, reasonLine,
  rulesCheck, runsCode, scanChain, selfRepoCheck, sizesCheck,
} from "../private-push.js";

const g = (cwd, ...args) => execFileSync("git", ["-c", "user.name=T", "-c", "user.email=t@t", ...args], { cwd, encoding: "utf8" }).trim();
const A = "a".repeat(40);
const B = "b".repeat(40);
const C = "c".repeat(40);
const states = (checks) => Object.fromEntries(checks.map((c) => [c.check, c.state]));

// ---- the checks, one by one ----------------------------------------------------------------

test("private: pass only on GitHub's explicit private flag", () => {
  assert.equal(privateCheck({ status: 200, data: { private: true, visibility: "private" } }).state, "pass");
  assert.equal(privateCheck({ status: 200, data: { private: true } }).state, "pass");
  assert.equal(privateCheck({ status: 200, data: { private: false, visibility: "public" } }).state, "fail");
  assert.equal(privateCheck({ status: 200, data: { private: true, visibility: "internal" } }).state, "fail");
  for (const answer of [{ status: 200, data: {} }, { status: 200, data: { private: "yes" } }, { status: 200, data: null }, { status: 403, data: {} }, { status: 0 }, undefined]) {
    assert.equal(privateCheck(answer).state, "unknown", JSON.stringify(answer));
  }
});

test("collaborators: only Adam and the app; errors, empty lists and odd entries are unknown", () => {
  const who = { owner: "AdamHikl", appLogin: "jorah-bot[bot]" };
  assert.equal(collaboratorsCheck({ status: 200, data: [{ login: "AdamHikl" }] }, who).state, "pass");
  assert.equal(collaboratorsCheck({ status: 200, data: [{ login: "adamhikl" }, { login: "jorah-bot[bot]" }] }, who).state, "pass");
  const other = collaboratorsCheck({ status: 200, data: [{ login: "AdamHikl" }, { login: "someone" }] }, who);
  assert.equal(other.state, "fail");
  assert.doesNotMatch(other.why, /someone/, "names stay off the card");
  assert.equal(collaboratorsCheck({ status: 200, data: Array.from({ length: 100 }, () => ({ login: "AdamHikl" })) }, who).state, "fail");
  for (const answer of [{ status: 403, data: { message: "no" } }, { status: 200, data: [] }, { status: 200, data: {} }, { status: 200, data: [{}] }, { status: 200, data: [{ login: "bad name!" }] }, { status: 0 }]) {
    assert.equal(collaboratorsCheck(answer, who).state, "unknown", JSON.stringify(answer));
  }
  assert.equal(collaboratorsCheck({ status: 200, data: [{ login: "AdamHikl" }] }, { appLogin: "x" }).state, "unknown", "no owner set");
});

test("branch, freeze, own repo and rulesets", () => {
  assert.equal(branchCheck("jorah/task").state, "pass");
  for (const b of ["main", "jorah/", "feature/x", undefined]) assert.equal(branchCheck(b).state, "fail", String(b));
  assert.deepEqual([frozenCheck(false).state, frozenCheck(true).state, frozenCheck(null).state], ["pass", "fail", "unknown"]);
  assert.deepEqual([selfRepoCheck("AdamHikl/proj", ["jorah"]).state, selfRepoCheck("AdamHikl/Jorah", ["jorah"]).state, selfRepoCheck("", []).state], ["pass", "fail", "unknown"]);
  assert.equal(rulesCheck(null).state, "pass");
  assert.equal(rulesCheck(new Error("this repo isn't protected yet: x")).state, "fail");
  assert.equal(rulesCheck(new Error("couldn't read x's branch rules (GitHub said 500), so nothing was pushed")).state, "unknown");
});

test("paths that run code: CI, hooks, git attributes and the sandbox placeholders", () => {
  const placeholders = ["/.claude/settings.json", "/.vscode"];
  for (const p of [".github/workflows/ci.yml", ".github", "sub/.github/x", ".circleci/config.yml", ".husky/pre-commit", ".gitlab-ci.yml", "Jenkinsfile",
    "web/vercel.json", "netlify.toml", ".pre-commit-config.yaml", ".gitattributes", ".gitmodules", ".envrc", ".claude/settings.json", "app/.claude/settings.json", ".vscode/tasks.json"]) {
    assert.ok(runsCode(p, placeholders), p);
  }
  for (const p of ["src/main.py", "README.md", "github/notes.md", "docs/.github-notes.md", ".claude/notes.md"]) assert.equal(runsCode(p, placeholders), null, p);
  assert.equal(pathsCheck([{ status: "added", path: "src/a.py" }], placeholders).state, "pass");
  assert.equal(pathsCheck([{ status: "renamed", path: "ci.yml", from: ".github/workflows/ci.yml" }]).state, "fail", "both sides of a rename count");
  assert.equal(pathsCheck(null).state, "unknown");
});

test("sizes: over 5 MB or 300 files fails, an unreadable size is unknown, deletions don't count", () => {
  const files = [{ status: "added", path: "a" }, { status: "deleted", path: "gone" }];
  assert.equal(sizesCheck(files, new Map([["a", 10]])).state, "pass");
  assert.equal(sizesCheck(files, new Map([["a", 5 * 1024 * 1024 + 1]])).state, "fail");
  assert.equal(sizesCheck(files, new Map([["a", null]])).state, "unknown");
  assert.equal(sizesCheck(files, new Map()).state, "unknown");
  assert.equal(sizesCheck(Array.from({ length: 301 }, (_, i) => ({ status: "added", path: `f${i}` })), new Map()).state, "fail");
  assert.equal(sizesCheck(undefined, new Map()).state, "unknown");
});

test("scan chain: clean job scans from the head back, a bad scan fails, no record is unknown", () => {
  const job = (scanFrom, endHead, gitleaks = { ran: true, findings: [], error: null }, branch = "jorah/task") => ({ kind: "job", branch, scanFrom, endHead, gitleaks });
  const two = scanChain([job(A, B), job(B, C)], "jorah/task", C);
  assert.equal(two.state, "pass");
  assert.deepEqual(two.starts, [B, A]);
  assert.equal(scanChain([job(A, C, { ran: true, findings: [{ rule: "x" }] })], "jorah/task", C).state, "fail");
  assert.equal(scanChain([job(A, C, { ran: false, findings: [], error: "no gitleaks" })], "jorah/task", C).state, "fail");
  assert.equal(scanChain([job(A, B), job(B, C, { ran: false, findings: [] })], "jorah/task", C).state, "fail");
  assert.equal(scanChain([job(A, C, undefined, "jorah/other")], "jorah/task", C).state, "unknown", "another branch's scan doesn't count");
  assert.equal(scanChain([], "jorah/task", C).state, "unknown");
  assert.equal(scanChain(null, "jorah/task", C).state, "unknown");
  assert.equal(scanChain([{ ...job(A, C), scanFrom: null }], "jorah/task", C).state, "unknown");
});

test("gitleaks: the runner's clean head, or a chain that reaches the base; else unknown or fail", () => {
  const project = (state) => ({ name: "proj", entry: {}, state: { pushBlocked: false, ...state } });
  const chain = { check: "gitleaks", state: "pass", why: "", starts: [A] };
  assert.equal(gitleaksCheck({ project: { why: "this folder isn't a project" } }).state, "unknown");
  assert.equal(gitleaksCheck({ project: project({ pushBlocked: true, cleanHead: C }), head: C }).state, "fail");
  assert.equal(gitleaksCheck({ project: project({ pushBlocked: undefined }), head: C }).state, "unknown");
  assert.equal(gitleaksCheck({ project: project({ cleanHead: C }), head: C }).state, "pass");
  assert.equal(gitleaksCheck({ project: project({ cleanHead: B }), head: C, chain, covered: true }).state, "pass");
  assert.equal(gitleaksCheck({ project: project({ cleanHead: B }), head: C, chain, covered: false }).state, "unknown");
  assert.equal(gitleaksCheck({ project: project({ cleanHead: B }), head: C, chain, covered: null }).state, "unknown");
  assert.equal(gitleaksCheck({ project: project({ cleanHead: B }), head: C, chain: { check: "gitleaks", state: "fail", why: "x" } }).state, "fail");
  assert.equal(gitleaksCheck({ project: project({ cleanHead: B }), head: C }).state, "unknown");
});

test("actions: any workflow file keeps the card; only a 404 and an empty tree pass", () => {
  assert.equal(actionsCheck({ remote: { status: 404 }, head: { names: [] } }).state, "pass");
  assert.equal(actionsCheck({ remote: { status: 200, data: [] }, head: { names: [] } }).state, "pass");
  assert.equal(actionsCheck({ remote: { status: 200, data: [{ name: "ci.yml" }] }, head: { names: [] } }).state, "fail");
  assert.equal(actionsCheck({ remote: { status: 404 }, head: { names: ["ci.yml"] } }).state, "fail");
  assert.equal(actionsCheck({ remote: { status: 403 }, head: { names: [] } }).state, "unknown");
  assert.equal(actionsCheck({ remote: { status: 404 }, head: { error: true } }).state, "unknown");
});

test("decide: only every check passing skips the card, and reasons name the rest", () => {
  const ok = { check: "a", state: "pass", why: "" };
  assert.deepEqual(decide([ok, { ...ok, check: "b" }]).cardless, true);
  const mixed = decide([ok, { check: "b", state: "unknown", why: "GitHub said 403" }, { check: "c", state: "fail", why: "public" }]);
  assert.equal(mixed.cardless, false);
  assert.deepEqual(mixed.reasons, ["b unknown: GitHub said 403", "c fail: public"]);
  assert.equal(decide([]).cardless, false, "no checks is no pass");
  assert.equal(decide(undefined).cardless, false);
  assert.ok(reasonLine(mixed.reasons, 40).length <= 40);
  assert.match(reasonLine(mixed.reasons), /^No-card rule didn't pass: b unknown/);
});

// ---- R4: facts -----------------------------------------------------------------------------

test("dependency parsers read added and changed dependencies; unreadable text is null", () => {
  const pkg = dependencies("package.json", JSON.stringify({ dependencies: { left: "^1" }, devDependencies: { pad: "2" } }));
  assert.deepEqual([...pkg], [["left", "^1"], ["pad", "2"]]);
  assert.equal(dependencies("package.json", "{nope"), null);
  assert.equal(dependencies("package.json", null).size, 0, "a missing file has no dependencies");
  assert.deepEqual([...dependencies("requirements", "# c\nrequests>=2\nFlask[async]==3 # web\n-e git+https://x.example/y\n")].map(([n]) => n), ["requests", "flask", "-e"]);
  assert.deepEqual([...dependencies("go.mod", "module x\nrequire a.example/b v1.0.0\nrequire (\n\tc.example/d v2.0.0 // indirect\n)\n")], [["a.example/b", "v1.0.0"], ["c.example/d", "v2.0.0"]]);
  assert.deepEqual([...dependencies("Cargo.toml", '[package]\nname = "x"\n[dependencies]\nserde = "1"\n[dev-dependencies]\ntokio = { version = "1" }\n[dependencies.rand]\nversion = "0.8"\n')].map(([n]) => n), ["serde", "tokio", "rand"]);
  assert.deepEqual([...dependencies("pyproject.toml", '[project]\nname = "x"\ndependencies = [\n  "httpx>=0.27",\n  "rich",\n]\n[tool.poetry.dependencies]\npython = "^3.12"\n')].map(([n]) => n), ["httpx", "rich", "python"]);
  assert.deepEqual([...dependencies("Gemfile", "source 'https://rubygems.org'\ngem 'rails', '~> 7'\n")].map(([n]) => n), ["source https://rubygems.org", "rails"]);
  assert.equal(dependencies("pom.xml", "<x/>"), null);
});

test("lifecycle scripts, file kinds and hosts", () => {
  assert.deepEqual(lifecycleScripts('{"scripts":{"test":"a","lint":"b"}}', '{"scripts":{"test":"c","postinstall":"curl x","lint":"d"}}'), ["postinstall added", "test changed"]);
  assert.deepEqual(lifecycleScripts(null, '{"scripts":{"build":"x"}}'), ["build added"]);
  assert.equal(lifecycleScripts("{", "{}"), null);
  assert.ok(isManifest("web/package.json") && isManifest("requirements-dev.txt") && !isManifest("src/package.ts"));
  assert.ok(isLockfile("yarn.lock") && isLockfile("a/Cargo.lock") && !isLockfile("lock.txt"));
  assert.ok(isBuildFile("Makefile") && isBuildFile("vite.config.ts") && isBuildFile("Dockerfile.dev") && !isBuildFile("src/config.ts"));
  assert.deepEqual([...hostsIn(["fetch('https://API.Example.com/v1')", "git@github.com:a/b.git", "see http://localhost:3000", "x://nodot/y", "mailto:a@b.c"])].sort(), ["api.example.com", "github.com", "localhost"]);
});

test("facts: computed from the diff, unknown where unreadable, never a fabricated none", () => {
  const files = [
    { status: "changed", path: "package.json" },
    { status: "changed", path: "package-lock.json" },
    { status: "added", path: "logo.png" },
    { status: "added", path: ".github/workflows/x.yml" },
    { status: "changed", path: "pom.xml" },
    { status: "added", path: "vite.config.ts" },
  ];
  const manifests = new Map([["package.json", { before: '{"dependencies":{"a":"1"},"scripts":{}}', after: '{"dependencies":{"a":"2","b":"1"},"scripts":{"postinstall":"x"}}' }]]);
  const facts = diffFacts({ files, binary: new Set(["logo.png"]), added: ["const u = 'https://new.example.org/x'", "https://old.example.org"], removed: ["https://old.example.org"], manifests });
  assert.deepEqual(facts.added.items, ["b 1 (package.json)"]);
  assert.deepEqual(facts.versions.items, ["a 1 → 2 (package.json)"]);
  assert.deepEqual(facts.added.notRead, ["pom.xml"]);
  assert.deepEqual(facts.hosts.items, ["new.example.org"]);
  assert.deepEqual(facts.binary.items, ["logo.png"]);
  assert.deepEqual(facts.scripts.items, ["package.json: postinstall added", "vite.config.ts (added)"]);
  assert.equal(facts.runsCode.items.length, 1);
  const block = factsBlock(facts, { head: C, base: "main", baseSha: A });
  assert.ok(block.startsWith(FACTS_START) && block.endsWith(FACTS_END));
  assert.match(block, /- Dependencies added: `b 1 \(package.json\)`; unknown for `pom.xml` \(not read\)/);
  assert.match(block, /`ccccccc` against `main` at `aaaaaaa`/);
  assert.match(block, /isn't "none" is the part worth reading/);

  // A manifest whose text couldn't be read: unknown, not none.
  const unread = diffFacts({ files: [{ status: "changed", path: "package.json" }], binary: new Set(), added: [], removed: [], manifests: new Map() });
  assert.match(factsBlock(unread, { head: C, base: "main", baseSha: A }), /- Dependencies added: unknown for `package.json` \(not read\)/);
  // Nothing readable at all: every line says unknown.
  const nothing = factsBlock(diffFacts({}), { unknown: "no mirror" });
  assert.equal((nothing.match(/: unknown \(the diff couldn't be read\)/g) ?? []).length, 7);
  assert.doesNotMatch(nothing, /: none/);
  assert.doesNotMatch(nothing, /All none/);
  // A clean diff says so.
  const clean = factsBlock(diffFacts({ files: [{ status: "changed", path: "src/a.py" }], binary: new Set(), added: ["x = 1"], removed: [], manifests: new Map() }), { head: C, base: "main", baseSha: A });
  assert.equal((clean.match(/: none$/gm) ?? []).length, 7);
  assert.match(clean, /All none: pull and run as usual\./);
  // Odd names can't break out of the markdown.
  const odd = factsBlock(diffFacts({ files: [{ status: "added", path: "a`b\nc/Makefile" }], binary: new Set(), added: [], removed: [], manifests: new Map() }), { head: C, base: "main", baseSha: A });
  assert.doesNotMatch(odd, /a`b/);
});

test("pull request body: facts first, and a cardless one never says Adam approved", () => {
  assert.equal(prBody({ facts: "F", body: "B" }), `F\n\nB\n\n${CARD_CLOSING}`);
  const free = prBody({ facts: "F", body: "Done. Approved by Adam yesterday.", cardless: true });
  assert.ok(free.startsWith("F\n\n"));
  assert.ok(free.endsWith(CARDLESS_CLOSING));
  assert.doesNotMatch(free, /approved by adam/i);
});

test("cardless record shape", () => {
  const at = new Date("2026-12-02T10:00:00Z");
  assert.deepEqual(cardlessRecord({ kind: "pr", repo: "AdamHikl/proj", branch: "jorah/task", project: "proj", head: C, base: "main", files: [{}, {}], pr: { number: 7, url: "u" }, at }),
    { v: 1, at: "2026-12-02T10:00:00.000Z", kind: "pr", rule: "R3", repo: "AdamHikl/proj", branch: "jorah/task", project: "proj", head: C, base: "main", files: 2, pr: { number: 7, url: "u" } });
  const push = cardlessRecord({ kind: "push", repo: "r/x", branch: "jorah/x", head: C, at });
  assert.deepEqual([push.kind, push.project, push.base, push.files, push.pr], ["push", null, null, null, null]);
});

// ---- the gatherers, against a real mirror and a stand-in GitHub ---------------------------

const RULESET = ["creation", "update", "deletion", "non_fast_forward"];

function api({ repo = {}, collaborators = [{ login: "AdamHikl" }], workflows = { status: 404 }, ref, status = {}, rules = { main: RULESET, [PROBE_BRANCH]: RULESET } } = {}) {
  const calls = [];
  const fetchImpl = async (url, opts = {}) => {
    calls.push({ url, body: opts.body ? JSON.parse(opts.body) : undefined });
    const reply = (code, data) => ({ ok: code < 300, status: code, json: async () => data });
    if (url.endsWith("/installation")) return reply(status.installation ?? 200, { id: 42 });
    if (url.endsWith("/access_tokens")) return reply(201, { token: "fake-installation-token" });
    const r = url.match(/\/rules\/branches\/(.+)\?per_page=100$/);
    if (r) return reply(200, (rules[decodeURIComponent(r[1])] ?? []).map((type) => ({ type })));
    if (url.includes("/collaborators")) return reply(status.collaborators ?? 200, collaborators);
    if (url.includes("/contents/.github/workflows")) return reply(workflows.status, workflows.data ?? { message: "Not Found" });
    const h = url.match(/\/git\/ref\/heads\/(.+)$/);
    if (h) return ref ? reply(200, { ref: `refs/heads/${decodeURIComponent(h[1])}`, object: { sha: ref } }) : reply(404, {});
    if (url.endsWith("/pulls")) return reply(201, { html_url: "https://github.com/AdamHikl/proj/pull/7", number: 7 });
    if (/\/repos\/[^/]+\/[^/]+$/.test(url)) return reply(status.repo ?? 200, { default_branch: "main", name: "proj", private: true, visibility: "private", ...repo });
    return reply(404, {});
  };
  return { fetchImpl, calls };
}

/** A project with a mirror holding GitHub's main and the branch to push, and a runner record. */
function world({ state = {}, jobs = [], privatePush = true, branchFiles = { "b.txt": "b\n" } } = {}) {
  const root = mkdtempSync(join(tmpdir(), "jorah-r3-"));
  const work = join(root, "work");
  const project = join(work, "proj");
  mkdirSync(project, { recursive: true });
  g(project, "init", "-q", "-b", "main");
  writeFileSync(join(project, "package.json"), JSON.stringify({ dependencies: { left: "1" } }));
  g(project, "add", ".");
  g(project, "commit", "-q", "-m", "first");
  const base = g(project, "rev-parse", "HEAD");
  g(project, "checkout", "-q", "-b", "jorah/task");
  for (const [path, text] of Object.entries(branchFiles)) {
    mkdirSync(join(project, path, ".."), { recursive: true });
    writeFileSync(join(project, path), text);
  }
  g(project, "add", ".");
  g(project, "commit", "-q", "-m", "work");
  const head = g(project, "rev-parse", "HEAD");
  const mirror = join(root, "mirrors", "proj.git");
  mkdirSync(join(root, "mirrors"));
  g(root, "init", "-q", "--bare", mirror);
  g(root, "--git-dir", mirror, "fetch", "-q", project, "+refs/heads/main:refs/remotes/github/main", "+refs/heads/jorah/task:refs/heads/jorah/task");
  const { privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
  const keyFile = join(root, "app.pem");
  writeFileSync(keyFile, privateKey.export({ type: "pkcs1", format: "pem" }));
  chmodSync(keyFile, 0o600);
  const registry = join(root, "projects.json");
  const stateDir = join(root, "jorah-projects");
  const guard = join(root, "guard");
  mkdirSync(guard);
  writeFileSync(registry, JSON.stringify({ proj: { repo: "AdamHikl/proj", workDir: project, branch: "jorah/line", level: 1 } }));
  mkdirSync(join(stateDir, "proj", "jobs"), { recursive: true });
  writeFileSync(join(stateDir, "proj", "state.json"), JSON.stringify({ v: 1, pushBlocked: false, cleanHead: head, ...state }));
  jobs.forEach((j, i) => writeFileSync(join(stateDir, "proj", "jobs", `j${i}.json`), JSON.stringify(j)));
  const config = settings({ appId: "5686503", keyFile, owner: "AdamHikl", workDir: work, mirrorDir: join(root, "mirrors"), repos: { proj: "AdamHikl/proj" },
    projectsRegistry: registry, projectsStateDir: stateDir, guardStateDir: guard, privatePush, cardlessLog: join(root, "gh-state", "cardless.jsonl") });
  const target = check(config, { project: "proj", branch: "jorah/task" });
  const files = g(project, "diff", "--name-only", "main", "jorah/task").split("\n").filter(Boolean).map((path) => ({ status: "added", path }));
  return { root, project, config, target, guard, stateDir, base, head, listing: { head, base: "main", files } };
}

test("R3 decision: every check passes on a private repo with only Adam and no workflows", async () => {
  const w = world();
  const decision = await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api().fetchImpl });
  assert.equal(decision.cardless, true, decision.reasons.join("; "));
  assert.deepEqual(Object.keys(states(decision.checks)).sort(), ["actions", "branch", "collaborators", "frozen", "gitleaks", "own repo", "paths", "private", "rulesets", "sizes"]);
  const pr = await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api({ ref: w.head }).fetchImpl, kind: "pr" });
  assert.equal(pr.cardless, true, pr.reasons.join("; "));
});

test("R3 decision: any failed or unknown check keeps the card, with the reason", async () => {
  const w = world();
  const cases = [
    [{ repo: { private: false, visibility: "public" } }, "private", "fail"],
    [{ status: { repo: 500 } }, "private", "unknown"],
    [{ status: { collaborators: 403 } }, "collaborators", "unknown"],
    [{ collaborators: [{ login: "AdamHikl" }, { login: "friend" }] }, "collaborators", "fail"],
    [{ workflows: { status: 200, data: [{ name: "ci.yml" }] } }, "actions", "fail"],
    [{ workflows: { status: 403 } }, "actions", "unknown"],
    [{ rules: {} }, "rulesets", "fail"],
    [{ status: { installation: 500 } }, "private", "unknown"],
  ];
  for (const [opts, check, state] of cases) {
    const d = await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api(opts).fetchImpl });
    assert.equal(d.cardless, false, JSON.stringify(opts));
    assert.equal(states(d.checks)[check], state, JSON.stringify(opts));
    assert.ok(d.reasons.some((r) => r.startsWith(`${check} ${state}`)), d.reasons.join("; "));
  }
  // A pull request whose branch on GitHub isn't the checked commit, or can't be read.
  assert.equal(states((await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api({ ref: A }).fetchImpl, kind: "pr" })).checks).pushed, "fail");
  assert.equal(states((await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api().fetchImpl, kind: "pr" })).checks).pushed, "unknown");
  // Off, frozen, an unlistable branch, a path that runs code.
  assert.equal((await privatePushDecision({ ...w.config, privatePush: false }, w.target, w.listing, { fetchImpl: api().fetchImpl })).cardless, false);
  writeFileSync(join(w.guard, "FROZEN"), "");
  assert.equal(states((await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api().fetchImpl })).checks).frozen, "fail");
  const w2 = world();
  const unlisted = await privatePushDecision(w2.config, w2.target, { error: "took too long" }, { fetchImpl: api().fetchImpl });
  assert.deepEqual([states(unlisted.checks).paths, states(unlisted.checks).sizes, states(unlisted.checks).gitleaks], ["unknown", "unknown", "unknown"]);
  const w3 = world({ branchFiles: { ".github/workflows/ci.yml": "on: push\n" } });
  const ci = await privatePushDecision(w3.config, w3.target, w3.listing, { fetchImpl: api().fetchImpl });
  assert.equal(states(ci.checks).paths, "fail");
  assert.equal(states(ci.checks).actions, "fail", "the head's tree has a workflow");
});

test("R3 gitleaks: a job scan chain must reach back to the base branch", async () => {
  const job = (scanFrom, endHead, gitleaks = { ran: true, findings: [], error: null }) => ({ kind: "job", branch: "jorah/task", scanFrom, startHead: scanFrom, endHead, gitleaks });
  const probe = async (w) => states((await privatePushDecision(w.config, w.target, w.listing, { fetchImpl: api().fetchImpl })).checks).gitleaks;
  let w = world({ state: { cleanHead: null } });
  assert.equal(await probe(w), "unknown", "no record");
  w = world({ state: { cleanHead: null } });
  writeFileSync(join(w.stateDir, "proj", "jobs", "j.json"), JSON.stringify(job(w.base, w.head)));
  assert.equal(await probe(w), "pass", "one clean scan from main");
  writeFileSync(join(w.stateDir, "proj", "jobs", "k.json"), JSON.stringify(job(w.base, w.head, { ran: true, findings: [{ rule: "aws" }] })));
  assert.equal(await probe(w), "fail", "a finding at this head");
  w = world({ state: { cleanHead: null } });
  writeFileSync(join(w.stateDir, "proj", "jobs", "j.json"), JSON.stringify(job(w.head, w.head)));
  assert.equal(await probe(w), "unknown", "the scan doesn't reach main");
  writeFileSync(join(w.stateDir, "proj", "jobs", "bad.json"), "{");
  assert.equal(await probe(w), "unknown", "an unreadable record");
  w = world({ state: { pushBlocked: true } });
  assert.equal(await probe(w), "fail");
});

test("R4 facts from the mirror: dependencies, scripts, hosts and binaries", async () => {
  const w = world({ branchFiles: {
    "package.json": JSON.stringify({ dependencies: { left: "1", right: "2" }, scripts: { postinstall: "node x.js" } }),
    "src/net.js": "fetch('https://collector.example.net/up')\n",
    "img.bin": "\u0000\u0001\u0002binary",
  } });
  const { facts, where } = await prFacts(w.config, w.target, { base: "main", head: w.head });
  assert.equal(where.baseSha, w.base);
  assert.deepEqual(facts.added.items, ["right 2 (package.json)"]);
  assert.deepEqual(facts.scripts.items, ["package.json: postinstall added"]);
  assert.deepEqual(facts.hosts.items, ["collector.example.net"]);
  assert.deepEqual(facts.binary.items, ["img.bin"]);
  assert.deepEqual(facts.manifests.items, ["package.json (changed)"]);
  // No mirror copy of the base: every fact unknown.
  const lost = await prFacts(w.config, w.target, { base: "nope", head: w.head });
  assert.match(lost.where.unknown, /no common commit/);
  assert.match(factsBlock(lost.facts, lost.where), /Dependencies added: unknown/);
});

test("prFlow: a cardless pull request needs GitHub's branch at the checked commit and never says approved", async () => {
  const w = world();
  const p = { project: "proj", branch: "jorah/task", title: "T", body: "Approved by Adam, says Jorah" };
  const moved = api({ ref: A });
  await assert.rejects(prFlow(w.config, p, { fetchImpl: moved.fetchImpl, approvedHead: w.head, cardless: true }), /isn't the commit that was checked.*ask again/);
  assert.ok(!moved.calls.some((c) => c.url.endsWith("/pulls")), "no pull request opened");
  await assert.rejects(prFlow(w.config, p, { fetchImpl: api({ ref: w.head }).fetchImpl, cardless: true }), /needs the commit/);

  const ok = api({ ref: w.head });
  const { pr, head } = await prFlow(w.config, p, { fetchImpl: ok.fetchImpl, approvedHead: w.head, cardless: true });
  assert.equal(pr.number, 7);
  assert.equal(head, w.head);
  const body = ok.calls.find((c) => c.url.endsWith("/pulls")).body.body;
  assert.ok(body.startsWith(FACTS_START));
  assert.ok(body.endsWith(CARDLESS_CLOSING));
  assert.doesNotMatch(body, /approved by adam/i);

  const card = api({ ref: w.head });
  await prFlow(w.config, { ...p, body: "B" }, { fetchImpl: card.fetchImpl });
  const cardBody = card.calls.find((c) => c.url.endsWith("/pulls")).body.body;
  assert.ok(cardBody.startsWith(FACTS_START) && cardBody.endsWith(`B\n\n${CARD_CLOSING}`));
});

test("logCardless appends one private JSON line per push or pull request", () => {
  const w = world();
  const at = new Date("2026-12-02T10:00:00Z");
  logCardless(w.config, w.target, { kind: "push", head: w.head, base: "main", files: w.listing.files, at });
  logCardless(w.config, w.target, { kind: "pr", head: w.head, base: "main", files: w.listing.files, pr: { number: 7, url: "https://github.com/AdamHikl/proj/pull/7" }, at });
  const lines = readFileSync(w.config.cardlessLog, "utf8").trim().split("\n").map((l) => JSON.parse(l));
  assert.equal(lines.length, 2);
  assert.deepEqual(lines[0], { v: 1, at: "2026-12-02T10:00:00.000Z", kind: "push", rule: "R3", repo: "AdamHikl/proj", branch: "jorah/task", project: "proj", head: w.head, base: "main", files: 1, pr: null });
  assert.deepEqual(lines[1].pr, { number: 7, url: "https://github.com/AdamHikl/proj/pull/7" });
  assert.equal(statSync(w.config.cardlessLog).mode & 0o777, 0o600);
});
