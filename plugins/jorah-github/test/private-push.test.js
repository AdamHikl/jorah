// R3 (the private-repo rule) and R4 (the facts block) of docs/plan/13-autonomy.md section 10.2.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { generateKeyPairSync } from "node:crypto";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { PROBE_BRANCH, check, logCardless, prFacts, prFlow, privatePushDecision, settings } from "../github.js";
import {
  CARDLESS_CLOSING, CARD_CLOSING, DRIVE_LINE, FACTS_END, FACTS_START, actionsCheck, branchCheck, cardlessRecord, collaboratorsCheck, decide, dependencies, diffFacts,
  factsBlock, frozenCheck, gitleaksCheck, hostsIn, isBuildFile, isLockfile, isManifest, lifecycleScripts, pathsCheck, prBody, privateCheck, reasonLine,
  rulesCheck, runsCode, scanChain, selfRepoCheck, sizesCheck, TURNS, turnCard, turnSort, OTHER_LINE, UNKNOWN_LINE, UNSORTED_LINE,
} from "../private-push.js";
import guardPlugin from "../../jorah-guard/index.js";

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
  const raw = { appId: "5686503", keyFile, owner: "AdamHikl", workDir: work, mirrorDir: join(root, "mirrors"), repos: { proj: "AdamHikl/proj" },
    projectsRegistry: registry, projectsStateDir: stateDir, guardStateDir: guard, privatePush, cardlessLog: join(root, "gh-state", "cardless.jsonl") };
  const config = settings(raw);
  const target = check(config, { project: "proj", branch: "jorah/task" });
  const files = g(project, "diff", "--name-only", "main", "jorah/task").split("\n").filter(Boolean).map((path) => ({ status: "added", path }));
  return { root, project, raw, config, target, guard, stateDir, base, head, listing: { head, base: "main", files } };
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

// ---- who typed the turn (2026-12-03, fail closed): a push skips its card only on the guard's proof --

// The guard's table (jorah-guard lib/turns.js, v2): facts by run id, never the tool call's requester.
const fact = (f) => ({ known: true, channel: null, owner: false, sender: false, cli: false, trigger: "user", hud: null, drive: false, ...f });
const TURN_BOOK = {
  "run-typed": fact({ channel: "webchat", owner: true, hud: "typed" }),
  "run-drive": fact({ channel: "webchat", owner: true, hud: "drive", drive: true }),
  "run-drive-spoken": fact({ channel: "webchat", owner: true, hud: "spoken", drive: true }), // a drive line that also says "[Spoken turn."
  "run-unknown": fact({ channel: "webchat", owner: true, hud: "unknown" }),
  "run-unsigned": fact({ channel: "webchat", owner: true, hud: "unsigned" }),
  "run-webchat-nohud": fact({ channel: "webchat", owner: true }),
  "run-spoken": fact({ channel: "webchat", hud: "spoken" }),
  "run-http": fact({ channel: "webchat", hud: "http" }),
  "run-background": fact({ trigger: "heartbeat" }),
  "run-cron-webchat": fact({ channel: "webchat", trigger: "cron", hud: "background" }),
  "run-telegram": fact({ channel: "telegram", owner: true, sender: true }),
  "run-telegram-other": fact({ channel: "telegram", owner: false, sender: true }),
  "run-voice": fact({ channel: "voice" }),
  "run-cli": fact({ owner: true, cli: true }),
  "run-no-channel": fact({}),
  "run-discord": fact({ channel: "discord", owner: true, sender: true }),
  "run-not-known": { ...fact({ channel: "webchat", hud: "typed" }), known: false },
};
const turns = { version: 2, of: (id) => TURN_BOOK[id] ?? (typeof id === "string" && id ? { known: false } : null) };
const only = (runId) => ({ runId, sessionKey: "agent:main:main", agentId: "main" }); // as live: no requester
const hud = (runId) => ({ runId, requester: { channel: "webchat", senderIsOwner: true } });

test("turnSort: drive and everything the guard can't place keep the card; R3's sources are left to R3", () => {
  // The live 16:56 case: a drive run, and the tool call carries only its run id.
  assert.equal(turnCard(only("run-drive"), turns), DRIVE_LINE);
  assert.equal(turnCard(only("run-drive-spoken"), turns), DRIVE_LINE, "the spoken marker doesn't hide the drive marker");
  assert.equal(turnCard(hud("run-drive"), turns), DRIVE_LINE);
  // R3's sources, placed by the guard: no line, with or without a requester on the call.
  for (const id of ["run-typed", "run-spoken", "run-http", "run-background", "run-cron-webchat", "run-telegram", "run-voice", "run-cli"]) {
    assert.equal(turnCard(only(id), turns), null, id);
  }
  assert.equal(turnCard(hud("run-typed"), turns), null);
  // Webchat runs the guard couldn't sort, or sorted as not Adam's.
  for (const id of ["run-unknown", "run-unsigned", "run-webchat-nohud"]) assert.equal(turnCard(only(id), turns), UNSORTED_LINE, id);
  // Known runs from somewhere else.
  assert.equal(turnCard(only("run-telegram-other"), turns), OTHER_LINE);
  assert.equal(turnCard(only("run-discord"), turns), OTHER_LINE);
  assert.equal(turnCard(only("run-no-channel"), turns), UNKNOWN_LINE);
  // Missing information never means "no card".
  assert.equal(turnCard(only("run-typed"), undefined), UNKNOWN_LINE, "registry missing");
  assert.equal(turnCard(only("run-typed"), { version: 1, of: (id) => TURN_BOOK[id] }), UNKNOWN_LINE, "registry v1");
  assert.equal(turnCard(only("run-typed"), { version: 3, of: (id) => TURN_BOOK[id] }), UNKNOWN_LINE, "registry from a newer guard");
  assert.equal(turnCard(only("run-typed"), { version: 2 }), UNKNOWN_LINE, "no of()");
  assert.equal(turnCard(only(undefined), turns), UNKNOWN_LINE, "no run id");
  assert.equal(turnCard({}, turns), UNKNOWN_LINE);
  assert.equal(turnCard(undefined, turns), UNKNOWN_LINE);
  assert.equal(turnCard(only("run-never-seen"), turns), UNKNOWN_LINE, "a run the guard never saw");
  assert.equal(turnCard(only("run-not-known"), turns), UNKNOWN_LINE, "facts without known: true");
  assert.equal(turnCard(only("run-typed"), { version: 2, of() { throw new Error("x"); } }), UNKNOWN_LINE);
  assert.equal(turnCard(only("run-typed"), { version: 2, of: () => "typed" }), UNKNOWN_LINE);
  // The old fail-open cases: a requester on the call no longer stands in for the guard's answer.
  assert.equal(turnCard({ runId: "x", requester: { channel: "voice" } }, undefined), UNKNOWN_LINE);
  assert.equal(turnCard({ runId: "x", requester: { channel: "telegram", senderId: "1", senderIsOwner: true } }, turns), UNKNOWN_LINE);
  // What the log line gets.
  assert.deepEqual(turnSort(only("run-drive"), turns), { registry: true, known: true, sort: "drive", line: DRIVE_LINE });
  assert.deepEqual(turnSort(only("run-typed"), undefined), { registry: false, known: false, sort: "no-registry", line: UNKNOWN_LINE });
  assert.deepEqual(turnSort(only("run-never-seen"), turns), { registry: true, known: false, sort: "unseen-run", line: UNKNOWN_LINE });
  assert.equal(turnSort(only("run-typed"), turns).sort, "webchat-typed");
});

async function hookWorld(privatePush) {
  const w = world({ privatePush });
  const { default: plugin } = await import("../index.js");
  const hooks = {}, tools = {}, logs = [];
  plugin.register({ pluginConfig: w.raw, logger: { info: (m) => logs.push(m), warn: (m) => logs.push(m) }, on: (n, f) => (hooks[n] = f), registerTool: (t) => (tools[t.name] = t) });
  return { w, hooks, tools, logs };
}

const NONE = Symbol("no registry");
async function withTurns(fetchImpl, fn, table = turns) {
  const saved = { fetch: globalThis.fetch, turns: globalThis[TURNS] };
  globalThis.fetch = fetchImpl;
  if (table === NONE) delete globalThis[TURNS];
  else globalThis[TURNS] = table;
  try { return await fn(); } finally {
    globalThis.fetch = saved.fetch;
    if (saved.turns === undefined) delete globalThis[TURNS];
    else globalThis[TURNS] = saved.turns;
  }
}

const PUSH = { toolName: "github_push_branch", params: { project: "proj", branch: "jorah/task" } };
const PR = { toolName: "github_open_pr", params: { project: "proj", branch: "jorah/task", title: "T", body: "B" } };
const firstLine = (card) => card.requireApproval.description.split("\n")[0];

test("R3 in the hook: a drive turn with every check passing gets one card saying Claude Code typed it, and no cardless record", async () => {
  const { w, hooks, tools, logs } = await hookWorld(true);
  await withTurns(api().fetchImpl, async () => {
    for (const ctx of [only("run-drive"), only("run-drive-spoken"), hud("run-drive")]) {
      const card = await hooks.before_tool_call(PUSH, ctx);
      assert.ok(card?.requireApproval, `${ctx.runId}: a card`);
      assert.equal(firstLine(card), DRIVE_LINE);
      assert.match(card.requireApproval.description, /Push branch jorah\/task from ~\/work\/proj to AdamHikl\/proj/);
      assert.equal(card.requireApproval.pluginId, "jorah-github");
      assert.equal(card.requireApproval.severity, "critical");
    }
    // The control: the same push typed by Adam in the HUD goes without a card, as before.
    assert.equal(await hooks.before_tool_call(PUSH, only("run-typed")), undefined);
  });
  assert.equal(logs.filter((l) => l === "jorah-github: push decision: registry yes, run known yes, sort drive, card: drive line").length, 3);
  assert.ok(logs.includes("jorah-github: push decision: registry yes, run known yes, sort webchat-typed, R3"));
  assert.equal(logs.filter((l) => /under the private-repo rule/.test(l)).length, 1, "only Adam's typed push went under R3");

  // A pull request: the drive card, then after Adam allows it the pull request opens as a carded one.
  await withTurns(api({ ref: w.head }).fetchImpl, async () => {
    const card = await hooks.before_tool_call(PR, only("run-drive"));
    assert.equal(firstLine(card), DRIVE_LINE);
    const out = await tools.github_open_pr.execute("call-1", PR.params);
    assert.equal(out.details.ok, true, out.content[0].text);
  });
  assert.equal(existsSync(w.config.cardlessLog), false, "no record of a push or pull request without a card");

  // Adam's typed pull request with every check passing: no card, and the cardless record.
  await withTurns(api({ ref: w.head }).fetchImpl, async () => {
    assert.equal(await hooks.before_tool_call(PR, only("run-typed")), undefined);
    const out = await tools.github_open_pr.execute("call-2", PR.params);
    assert.equal(out.details.ok, true, out.content[0].text);
  });
  const lines = readFileSync(w.config.cardlessLog, "utf8").trim().split("\n");
  assert.equal(lines.length, 1);
  assert.equal(JSON.parse(lines[0]).kind, "pr");
});

test("R3 in the hook: anything the guard can't place keeps the card; Adam's HUD, Telegram, voice, the CLI and background runs reach R3", async () => {
  const { hooks, logs } = await hookWorld(true);
  await withTurns(api().fetchImpl, async () => {
    assert.equal(firstLine(await hooks.before_tool_call(PUSH, only("run-unknown"))), UNSORTED_LINE);
    assert.equal(firstLine(await hooks.before_tool_call(PUSH, only(undefined))), UNKNOWN_LINE, "no run id");
    assert.equal(firstLine(await hooks.before_tool_call(PUSH, only("run-never-seen"))), UNKNOWN_LINE, "unknown run id");
    assert.equal(firstLine(await hooks.before_tool_call(PUSH, only("run-discord"))), OTHER_LINE);
    for (const id of ["run-typed", "run-telegram", "run-voice", "run-cli", "run-background"]) {
      assert.equal(await hooks.before_tool_call(PUSH, only(id)), undefined, `${id}: R3`);
    }
  });
  assert.ok(logs.includes("jorah-github: push decision: registry yes, run known no, sort unseen-run, card: unknown line"));
  assert.ok(logs.includes("jorah-github: push decision: registry yes, run known yes, sort telegram, R3"));
  // Registry missing or of another version: the card, even for Adam's typed run.
  for (const table of [NONE, { version: 1, of: (id) => ({ kind: "typed", drive: false, id }) }]) {
    await withTurns(api().fetchImpl, async () => {
      const card = await hooks.before_tool_call(PUSH, only("run-typed"));
      assert.equal(firstLine(card), UNKNOWN_LINE);
    }, table);
  }
  assert.ok(logs.includes("jorah-github: push decision: registry no, run known no, sort no-registry, card: unknown line"));
  assert.ok(logs.includes("jorah-github: push decision: registry no, run known no, sort registry-version, card: unknown line"));
  for (const l of logs.filter((x) => x.includes("push decision"))) assert.doesNotMatch(l, /proj|jorah\/task|b\.txt/, "no names or files in the decision line");
});

test("R3 in the hook: with privatePush off every push keeps today's card", async () => {
  const { hooks, logs } = await hookWorld(false);
  await withTurns(api().fetchImpl, async () => {
    const typed = await hooks.before_tool_call(PUSH, only("run-typed"));
    assert.match(typed.requireApproval.description, /^Push branch jorah\/task from ~\/work\/proj to AdamHikl\/proj\n/);
    assert.doesNotMatch(typed.requireApproval.description, /Typed by Claude Code|R3|rule/);
    const drive = await hooks.before_tool_call(PUSH, only("run-drive"));
    assert.equal(firstLine(drive), DRIVE_LINE);
  });
  assert.ok(!logs.some((l) => /under the private-repo rule/.test(l)));
  assert.ok(logs.includes("jorah-github: push decision: registry yes, run known yes, sort webchat-typed, card: privatePush off"));
});

// As live: the guard's real hooks sort the turns (registered twice, as on the PC at startup, with
// the FIRST registration's hooks handling them), then jorah-github's hook gets a call with only a
// run id. One card, from jorah-github; the guard itself lets the push through to it.
test("guard and jorah-github together: a drive turn keeps its card with the guard registered twice", async () => {
  const saved = globalThis[TURNS];
  delete globalThis[TURNS];
  try {
    const here = new URL(".", import.meta.url).pathname;
    const guard = () => {
      const hooks = {};
      guardPlugin.register({
        pluginConfig: { stateDir: mkdtempSync(join(tmpdir(), "jorah-guard-x-")), matrixFile: join(here, "..", "..", "..", "config", "permission-matrix.json"), workspace: "/home/jorah/workspace" },
        logger: { info() {}, warn() {} },
        on: (name, fn) => { (hooks[name] ??= []).push(fn); },
        registerCommand() {},
      });
      return (name, ev, ctx) => hooks[name][0](ev, ctx);
    };
    const first = guard();
    guard(); // the second registration, whose hooks never run
    // before_agent_run as OpenClaw 2026.11.6 gives it: channel and trigger on the context, the
    // sender on the event, no requester.
    const start = (runId, prompt) => {
      const ctx = { runId, agentId: "main", sessionKey: "agent:main:main", sessionId: "s1", channel: "webchat", trigger: "user" };
      first("before_prompt_build", { prompt, messages: [] }, ctx);
      first("before_agent_run", { prompt, senderIsOwner: true }, ctx);
    };
    start("live-drive", "[Typed by Claude Code in HUD drive mode.]\n\npush jorah/task of proj");
    start("live-typed", "push jorah/task of proj");
    const { hooks, logs } = await hookWorld(true);
    await withTurns(api().fetchImpl, async () => {
      // The guard's own hook first (priority 1000): it allows, because jorah-github shows the card.
      assert.equal(first("before_tool_call", PUSH, only("live-drive")), undefined);
      const card = await hooks.before_tool_call(PUSH, only("live-drive"));
      assert.equal(firstLine(card), DRIVE_LINE);
      // Adam's typed turn, same path: R3 as before.
      assert.equal(first("before_tool_call", PUSH, only("live-typed")), undefined);
      assert.equal(await hooks.before_tool_call(PUSH, only("live-typed")), undefined);
      // A run the guard never saw: the card.
      assert.equal(firstLine(await hooks.before_tool_call(PUSH, only("live-unseen"))), UNKNOWN_LINE);
    }, globalThis[TURNS]);
    assert.ok(logs.includes("jorah-github: push decision: registry yes, run known yes, sort drive, card: drive line"));
  } finally {
    if (saved === undefined) delete globalThis[TURNS];
    else globalThis[TURNS] = saved;
  }
});
