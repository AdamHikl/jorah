// jorah-hud with a stand-in api: the tool's schema matches config/hud-settings.json, changes are
// checked and written atomically, and the Gateway method answers both ways (respond and return).
// No Gateway, model or network.

import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import plugin, { DEFAULT_LIST, METHOD, TOOL, register } from "../index.js";
import { checkChange, parseList, toolSchema } from "../lib/settings.js";
import { REVIEWED_TREE, repoPath } from "../lib/repo-path.js";

const here = dirname(fileURLToPath(import.meta.url));
const LIST_FILE = join(here, "..", "..", "..", "config", "hud-settings.json");
const FILE_LIST = JSON.parse(readFileSync(LIST_FILE, "utf8"));
const NOW = new Date("2026-12-06T10:00:00Z");

function load({ stateFile = join(mkdtempSync(join(tmpdir(), "jorah-hud-")), "hud", "settings.json"), listFile, gateway = true } = {}) {
  const tools = new Map();
  const methods = {};
  const logs = [];
  register({
    pluginConfig: { stateFile, ...(listFile ? { listFile } : {}) },
    logger: { info: (m) => logs.push(m), warn: (m) => logs.push(m) },
    registerTool: (t) => tools.set(t.name, t),
    ...(gateway ? { registerGatewayMethod: (name, fn, opts) => { methods[name] = { fn, opts }; } } : {}),
  }, { now: () => NOW });
  const call = async (params) => JSON.parse((await tools.get(TOOL).execute("call-1", params)).content[0].text);
  const get = () => {
    let responded;
    const returned = methods[METHOD].fn({ params: {}, respond: (ok, payload, error) => { responded = { ok, payload, error }; } });
    return { responded, returned };
  };
  return { tools, methods, logs, call, get, stateFile };
}

test("sync: the tool's schema is generated from config/hud-settings.json, one typed field per key", () => {
  assert.equal(DEFAULT_LIST, LIST_FILE);
  const { tools } = load();
  const schema = tools.get(TOOL).parameters;
  assert.equal(schema.additionalProperties, false);
  assert.equal(schema.required, undefined, "every field is optional");
  const keys = FILE_LIST.settings.map((s) => s.key);
  assert.deepEqual(Object.keys(schema.properties).sort(), [...keys, "reset"].sort());
  for (const s of FILE_LIST.settings) {
    const p = schema.properties[s.key];
    if (s.type === "bool") assert.equal(p.type, "boolean", s.key);
    if (s.type === "int") assert.deepEqual([p.type, p.minimum, p.maximum], ["integer", s.min, s.max], s.key);
    if (s.type === "enum") assert.deepEqual([p.type, p.enum], ["string", s.values], s.key);
  }
  assert.deepEqual(schema.properties.reset.items.enum, keys);
  // No free text anywhere: every string is an enum.
  const strings = JSON.stringify(schema).match(/"type":"string"(?!,"enum")/g) ?? [];
  assert.equal(strings.length, 0);
});

test("manifest, package and registration agree", () => {
  const manifest = JSON.parse(readFileSync(join(here, "..", "openclaw.plugin.json"), "utf8"));
  const pkg = JSON.parse(readFileSync(join(here, "..", "package.json"), "utf8"));
  assert.equal(manifest.id, plugin.id);
  assert.deepEqual(manifest.contracts.tools, [TOOL]);
  assert.deepEqual(pkg.openclaw.extensions, ["./index.js"]);
  const { tools, methods } = load();
  assert.deepEqual([...tools.keys()], [TOOL]);
  assert.deepEqual(Object.keys(methods), [METHOD]);
  assert.deepEqual(methods[METHOD].opts, { scope: "operator.read" });
});

test("matrix: hud_settings_set is a localWrite with a card title", () => {
  const matrix = JSON.parse(readFileSync(join(here, "..", "..", "..", "config", "permission-matrix.json"), "utf8"));
  assert.ok(matrix.localWrite.includes(TOOL));
  assert.equal(typeof matrix.cardTitles[TOOL], "string");
});

test("the list never names the ADR's never-live things", () => {
  for (const bad of ["approvals_visible", "kill_switch", "brain_switch", "owner_line", "drive_mode", "command_mode",
    "gateway_url", "pc_stats_url", "scopes", "pairing", "alert_sound", "unknown_marker"]) {
    const text = JSON.stringify({ schema: 1, settings: [{ key: bad, type: "bool" }] });
    assert.throws(() => parseList(text), /never live/, bad);
  }
  assert.throws(() => parseList(JSON.stringify({ schema: 2, settings: [{ key: "a", type: "bool" }] })), /schema/);
  assert.throws(() => parseList(JSON.stringify({ schema: 1, settings: [{ key: "a", type: "int", min: 5, max: 1 }] })), /min/);
  assert.throws(() => parseList(JSON.stringify({ schema: 1, settings: [{ key: "a", type: "text" }] })), /type/);
  assert.throws(() => parseList(JSON.stringify({ schema: 1, settings: [{ key: "a", type: "bool" }, { key: "a", type: "bool" }] })), /twice/);
});

test("checks: unknown keys, wrong types and out-of-range values are refused", () => {
  const list = parseList(JSON.stringify({ schema: 1, settings: [
    { key: "panel_pc", type: "bool" }, { key: "pc_poll_seconds", type: "int", min: 1, max: 60 },
    { key: "look", type: "enum", values: ["calm", "dense"] },
  ] }));
  assert.equal(checkChange(list, { nope: 1 }).ok, false);
  assert.equal(checkChange(list, { panel_pc: "yes" }).ok, false);
  assert.equal(checkChange(list, { pc_poll_seconds: 0 }).ok, false);
  assert.equal(checkChange(list, { pc_poll_seconds: 61 }).ok, false);
  assert.equal(checkChange(list, { pc_poll_seconds: 2.5 }).ok, false);
  assert.equal(checkChange(list, { look: "loud" }).ok, false);
  assert.equal(checkChange(list, {}).ok, false);
  assert.equal(checkChange(list, { reset: ["nope"] }).ok, false);
  assert.equal(checkChange(list, { panel_pc: true, reset: ["panel_pc"] }).ok, false);
  assert.deepEqual(checkChange(list, { panel_pc: false, look: "dense", reset: ["pc_poll_seconds"] }),
    { ok: true, set: { panel_pc: false, look: "dense" }, reset: ["pc_poll_seconds"] });
  assert.equal(toolSchema(list).properties.look.enum.length, 2);
});

test("set, read back over the method, then reset: atomic, private, with who and when", async () => {
  const { call, get, stateFile } = load();
  // Before anything is written: an empty document, not an error.
  assert.deepEqual(get().returned, { schema: 1, updatedAt: null, updatedBy: null, values: {} });

  const r = await call({ panel_pc: false, pc_poll_seconds: 5 });
  assert.equal(r.status, "saved");
  assert.deepEqual(r.was, { panel_pc: "default", pc_poll_seconds: "default" });
  assert.equal(statSync(stateFile).mode & 0o777, 0o600);
  assert.equal(statSync(dirname(stateFile)).mode & 0o777, 0o700);
  assert.deepEqual(readdirSync(dirname(stateFile)), ["settings.json"], "no temp file left");

  const { responded, returned } = get();
  assert.equal(responded.ok, true);
  assert.deepEqual(responded.payload, returned);
  assert.deepEqual(returned, { schema: 1, updatedAt: NOW.toISOString(), updatedBy: "jorah", values: { panel_pc: false, pc_poll_seconds: 5 } });

  const undo = await call({ reset: ["panel_pc"] });
  assert.deepEqual(undo.was, { panel_pc: false });
  assert.deepEqual(get().returned.values, { pc_poll_seconds: 5 });

  const bad = await call({ approvals_visible: false });
  assert.equal(bad.status, "refused");
  assert.deepEqual(get().returned.values, { pc_poll_seconds: 5 });
});

test("an unreadable file: the method fails and the tool changes nothing; keys not in the list are dropped", async () => {
  const { call, get, stateFile } = load();
  await call({ panel_rooms: false });
  writeFileSync(stateFile, JSON.stringify({ schema: 1, updatedAt: "x", updatedBy: "jorah", values: { panel_rooms: false, approvals: "off" } }));
  assert.deepEqual(get().returned.values, { panel_rooms: false });
  writeFileSync(stateFile, "{not json");
  const { responded, returned } = get();
  assert.equal(responded.ok, false);
  assert.equal(responded.error.code, "UNAVAILABLE");
  assert.equal(returned.ok, false);
  assert.equal((await call({ panel_rooms: true })).status, "failed");
  assert.equal(readFileSync(stateFile, "utf8"), "{not json");
});

test("a refused list registers nothing; no registerGatewayMethod still gives the tool", () => {
  const dir = mkdtempSync(join(tmpdir(), "jorah-hud-list-"));
  const listFile = join(dir, "list.json");
  writeFileSync(listFile, JSON.stringify({ schema: 1, settings: [{ key: "owner_line", type: "bool" }] }));
  const refused = load({ listFile });
  assert.equal(refused.tools.size, 0);
  assert.equal(Object.keys(refused.methods).length, 0);
  assert.match(refused.logs.join("\n"), /refused/);
  const noMethod = load({ gateway: false });
  assert.equal(noMethod.tools.size, 1);
  assert.match(noMethod.logs.join("\n"), /no registerGatewayMethod/);
  assert.equal(existsSync(noMethod.stateFile), false);
});

// S2 on 2026-12-06: OpenClaw 2026.11.6 loads the plugin from a copy under plugin-captures/, where
// "../../config" doesn't exist, so the plugin turned itself off. The default falls back to /opt/jorah.
test("repo path: a copied plugin falls back to the reviewed tree; a checkout uses its own repo", () => {
  const copy = join(mkdtempSync(join(tmpdir(), "plugin-captures-")), "package-0", "x", "jorah-hud");
  assert.equal(repoPath(copy, "config", "hud-settings.json"), join(REVIEWED_TREE, "config", "hud-settings.json"));
  assert.equal(REVIEWED_TREE, "/opt/jorah");
  assert.equal(repoPath(join(here, ".."), "config", "hud-settings.json"), LIST_FILE);
});

test("repo path: jorah-hud, jorah-proactive and jorah-phone carry the same helper", () => {
  const plugins = join(here, "..", "..");
  const mine = readFileSync(join(here, "..", "lib", "repo-path.js"), "utf8");
  for (const p of ["jorah-proactive", "jorah-phone"]) {
    assert.equal(readFileSync(join(plugins, p, "lib", "repo-path.js"), "utf8"), mine, `${p}/lib/repo-path.js differs`);
  }
});

test("install patch: names the key list outright, so the live plugin never relies on its default", () => {
  const patch = readFileSync(join(here, "..", "..", "..", "config", "pc", "hud.patch.json5"), "utf8");
  assert.match(patch, /^\s*listFile: "\/opt\/jorah\/config\/hud-settings\.json",$/m);
  assert.match(patch, /^\s*stateFile: "\/home\/jorah\/\.jorah-hud\/settings\.json",$/m);
});
