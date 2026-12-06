// The HUD's live settings (ADR 0019, layer 1): the closed key list from config/hud-settings.json,
// the tool schema made from it, change checks, and the settings document on disk.
//
// The HUD decides in the end (it clamps and ignores unknown keys), but nothing outside the list is
// ever written here either: unknown keys, wrong types and out-of-range values are refused.

import { closeSync, fsyncSync, mkdirSync, openSync, readFileSync, renameSync, writeSync } from "node:fs";
import { dirname } from "node:path";

export const SCHEMA = 1;
const KEY = /^[a-z][a-z0-9_]{0,40}$/;
// ADR 0019's "Never live" column, by word. A list naming any of these is refused whole, so a bad
// commit to config/hud-settings.json can't reach the approval path through this plugin.
const NEVER = /approv|kill|brain|owner|drive|command|url|address|scope|pair|alert|unknown|token|key_|secret|voice|gateway/;

/** Parses and checks the key list. Throws with a plain reason. */
export function parseList(text) {
  const doc = JSON.parse(text);
  if (doc?.schema !== SCHEMA) throw new Error(`hud-settings: schema ${doc?.schema} isn't ${SCHEMA}`);
  if (!Array.isArray(doc.settings) || doc.settings.length === 0) throw new Error("hud-settings: no settings");
  const seen = new Set();
  const list = doc.settings.map((s) => {
    if (typeof s?.key !== "string" || !KEY.test(s.key)) throw new Error(`hud-settings: bad key ${JSON.stringify(s?.key)}`);
    if (NEVER.test(s.key)) throw new Error(`hud-settings: ${s.key} names something that is never live (ADR 0019)`);
    if (seen.has(s.key)) throw new Error(`hud-settings: ${s.key} twice`);
    seen.add(s.key);
    const description = typeof s.description === "string" ? s.description.slice(0, 200) : "";
    if (s.type === "bool") return { key: s.key, type: "bool", description };
    if (s.type === "int") {
      if (!Number.isInteger(s.min) || !Number.isInteger(s.max) || s.min > s.max) throw new Error(`hud-settings: ${s.key} needs integer min <= max`);
      return { key: s.key, type: "int", min: s.min, max: s.max, description };
    }
    if (s.type === "enum") {
      if (!Array.isArray(s.values) || s.values.length === 0 || !s.values.every((v) => typeof v === "string" && KEY.test(v))
          || new Set(s.values).size !== s.values.length) throw new Error(`hud-settings: ${s.key} needs distinct simple values`);
      return { key: s.key, type: "enum", values: [...s.values], description };
    }
    throw new Error(`hud-settings: ${s.key} has type ${JSON.stringify(s.type)}`);
  });
  return list;
}

export function loadList(file) {
  return parseList(readFileSync(file, "utf8"));
}

function fieldSchema(s) {
  if (s.type === "bool") return { type: "boolean", description: s.description };
  if (s.type === "int") return { type: "integer", minimum: s.min, maximum: s.max, description: s.description };
  return { type: "string", enum: [...s.values], description: s.description };
}

/** hud_settings_set's input: one optional typed field per key, plus reset (keys back to the HUD's default). */
export function toolSchema(list) {
  const properties = Object.fromEntries(list.map((s) => [s.key, fieldSchema(s)]));
  properties.reset = {
    type: "array",
    items: { type: "string", enum: list.map((s) => s.key) },
    uniqueItems: true,
    maxItems: list.length,
    description: "Keys to put back to the HUD's built-in default (undo)",
  };
  return { type: "object", additionalProperties: false, minProperties: 1, properties };
}

/** Checks a tool call. { ok: true, set, reset } or { ok: false, error }. */
export function checkChange(list, params) {
  if (!params || typeof params !== "object" || Array.isArray(params)) return { ok: false, error: "no settings given" };
  const byKey = new Map(list.map((s) => [s.key, s]));
  const set = {};
  let reset = [];
  for (const [k, v] of Object.entries(params)) {
    if (k === "reset") {
      if (!Array.isArray(v) || !v.every((x) => typeof x === "string")) return { ok: false, error: "reset must be a list of setting names" };
      const bad = v.filter((x) => !byKey.has(x));
      if (bad.length) return { ok: false, error: `unknown setting(s) in reset: ${bad.slice(0, 5).join(", ")}` };
      reset = [...new Set(v)];
      continue;
    }
    const s = byKey.get(k);
    if (!s) return { ok: false, error: `unknown setting: ${String(k).slice(0, 40)}` };
    if (s.type === "bool" && typeof v !== "boolean") return { ok: false, error: `${k} must be true or false` };
    if (s.type === "int" && (!Number.isInteger(v) || v < s.min || v > s.max)) return { ok: false, error: `${k} must be a whole number from ${s.min} to ${s.max}` };
    if (s.type === "enum" && !s.values.includes(v)) return { ok: false, error: `${k} must be one of ${s.values.join(", ")}` };
    set[k] = v;
  }
  const both = reset.filter((k) => k in set);
  if (both.length) return { ok: false, error: `set and reset at once: ${both.join(", ")}` };
  if (!Object.keys(set).length && !reset.length) return { ok: false, error: "no settings given" };
  return { ok: true, set, reset };
}

export function emptyDoc() {
  return { schema: SCHEMA, updatedAt: null, updatedBy: null, values: {} };
}

/** The document on disk, keeping only listed keys. A missing file is the empty document;
 *  a file that doesn't parse throws (the HUD then shows its defaults as "PC unreadable"). */
export function readDoc(file, list) {
  let text;
  try { text = readFileSync(file, "utf8"); } catch (e) { if (e?.code === "ENOENT") return emptyDoc(); throw e; }
  const doc = JSON.parse(text);
  if (doc?.schema !== SCHEMA || typeof doc.values !== "object" || doc.values === null || Array.isArray(doc.values)) {
    throw new Error("hud settings file isn't schema 1");
  }
  const keys = new Set(list.map((s) => s.key));
  const values = Object.fromEntries(Object.entries(doc.values).filter(([k]) => keys.has(k)));
  return {
    schema: SCHEMA,
    updatedAt: typeof doc.updatedAt === "string" ? doc.updatedAt : null,
    updatedBy: typeof doc.updatedBy === "string" ? doc.updatedBy : null,
    values,
  };
}

/** Writes atomically: a private temp file next to it, fsync, rename. Folder mode 700, file 600. */
export function writeDoc(file, doc) {
  mkdirSync(dirname(file), { recursive: true, mode: 0o700 });
  const tmp = `${file}.${process.pid}.${Date.now()}.tmp`;
  const fd = openSync(tmp, "wx", 0o600);
  try {
    writeSync(fd, JSON.stringify(doc, null, 2) + "\n");
    fsyncSync(fd);
  } finally {
    closeSync(fd);
  }
  renameSync(tmp, file);
}

/** The new document after a checked change. */
export function applyChange(doc, change, { now, by }) {
  const values = { ...doc.values, ...change.set };
  for (const k of change.reset) delete values[k];
  return { schema: SCHEMA, updatedAt: now.toISOString(), updatedBy: by, values };
}
