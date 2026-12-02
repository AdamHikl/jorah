// The hand-off contract between lanes (docs/plan/14-lanes.md section 4; schema: handoff.schema.json).
// What one lane may pass to another: done or failed, counts, a branch, a commit, ids and file paths.
// No free text: every string is a name, id or path with no spaces, unknown fields are refused, and
// the whole hand-off is capped in size. This bounds what an injected instruction can carry from a
// lane that read outside text (an id or file name can still spell a word or two); it does not make
// it zero, which is why the publish lane still has R2, R3 and the cards.
//
// Pure, no dependencies, so a plugin can copy it into its own lib (plugins deploy as one folder and
// can't import packages/). A copy must keep test/handoff.test.mjs passing against it.
// jorah-guard keeps a byte-for-byte copy in plugins/jorah-guard/lib/handoff.js (its lanes test
// checks the two match) and runs it in shadow on the cross-lane results (14-lanes.md section 7).

export const CONTRACT = "jorah-handoff-v1";
export const MAX_BYTES = 4096;
export const FIELDS = Object.freeze(["contract", "from", "to", "job", "outcome", "reason", "project", "branch", "commit", "counts", "ids", "files", "observed"]);
export const REQUIRED = Object.freeze(["contract", "from", "to", "job", "outcome"]);
export const OUTCOMES = Object.freeze(["done", "failed"]);
export const REASONS = Object.freeze(["timeout", "refused", "error", "limit", "cancelled"]);
export const LIMITS = Object.freeze({ counts: 20, list: 50, countMax: 1_000_000_000, pathMax: 200, branchMax: 100 });

// The schema's patterns, the same strings (the test compares them).
export const PATTERNS = Object.freeze({
  lane: "^[a-z][a-z0-9-]{0,31}$",
  id: "^[A-Za-z0-9._:-]{1,64}$",
  project: "^[a-z0-9][a-z0-9-]{0,39}$",
  branch: "^jorah/(?!\\.)(?!.*\\.\\.)(?!.*/\\.)(?!.*\\.(/|$))(?!.*\\.lock(/|$))[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$",
  commit: "^[0-9a-f]{40}$",
  countName: "^[a-z][a-z0-9_]{0,31}$",
  file: "^(?!\\.git(/|$))(?!.*(^|/)\\.\\.?(/|$))[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$",
  observed: "^(?!\\.git(/|$))(?!.*(^|/)\\.\\.?(/|$))(?=(.*/)?observed/)[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$",
});
const RE = Object.fromEntries(Object.entries(PATTERNS).map(([k, v]) => [k, new RegExp(v)]));

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v) && Object.getPrototypeOf(v) === Object.prototype;
const isStr = (v, re, max = Infinity) => typeof v === "string" && v.length <= max && re.test(v);
const short = (v) => String(v).replace(/[^\x20-\x7e]/g, "?").slice(0, 40);

function list(obj, key, re, max, errors) {
  const v = obj[key];
  if (!Array.isArray(v)) { errors.push(`${key}: must be a list`); return; }
  if (v.length > LIMITS.list) errors.push(`${key}: more than ${LIMITS.list}`);
  const seen = new Set();
  v.forEach((x, i) => {
    if (!isStr(x, re, max)) errors.push(`${key}[${i}]: not allowed`);
    else if (seen.has(x)) errors.push(`${key}[${i}]: listed twice`);
    else seen.add(x);
  });
}

// Checks a hand-off. Returns { ok, errors }. Never throws. knownLanes (optional): the lane ids of
// the loaded registry; when given, from and to must be in it.
export function validateHandoff(obj, { knownLanes } = {}) {
  const errors = [];
  if (!isObj(obj)) return { ok: false, errors: ["hand-off: must be a plain object"] };
  let size;
  try { size = Buffer.byteLength(JSON.stringify(obj), "utf8"); } catch { return { ok: false, errors: ["hand-off: can't be serialized"] }; }
  if (size > MAX_BYTES) errors.push(`hand-off: ${size} bytes, more than ${MAX_BYTES}`);

  for (const k of Object.keys(obj)) if (!FIELDS.includes(k)) errors.push(`unknown field ${short(k)}`);
  for (const k of REQUIRED) if (!Object.hasOwn(obj, k)) errors.push(`${k}: missing`);

  if (Object.hasOwn(obj, "contract") && obj.contract !== CONTRACT) errors.push(`contract: must be ${CONTRACT}`);
  for (const k of ["from", "to"]) if (Object.hasOwn(obj, k) && !isStr(obj[k], RE.lane)) errors.push(`${k}: not a lane id`);
  if (isStr(obj.from, RE.lane) && obj.from === obj.to) errors.push("to: same lane as from");
  if (knownLanes !== undefined) {
    const known = new Set(knownLanes);
    for (const k of ["from", "to"]) if (isStr(obj[k], RE.lane) && !known.has(obj[k])) errors.push(`${k}: unknown lane ${obj[k]}`);
  }
  if (Object.hasOwn(obj, "job") && !isStr(obj.job, RE.id)) errors.push("job: not an id");
  if (Object.hasOwn(obj, "outcome") && !OUTCOMES.includes(obj.outcome)) errors.push("outcome: must be done or failed");
  if (Object.hasOwn(obj, "reason") && !REASONS.includes(obj.reason)) errors.push(`reason: must be one of ${REASONS.join(", ")}`);
  if (obj.outcome === "failed" && !Object.hasOwn(obj, "reason")) errors.push("reason: required when failed");
  if (obj.outcome === "done" && Object.hasOwn(obj, "reason")) errors.push("reason: only when failed");
  if (Object.hasOwn(obj, "project") && !isStr(obj.project, RE.project)) errors.push("project: not a project name");
  if (Object.hasOwn(obj, "branch") && !isStr(obj.branch, RE.branch, LIMITS.branchMax)) errors.push("branch: must be a jorah/ branch");
  if (Object.hasOwn(obj, "commit") && !isStr(obj.commit, RE.commit)) errors.push("commit: must be 40 hex characters");

  if (Object.hasOwn(obj, "counts")) {
    const c = obj.counts;
    if (!isObj(c)) errors.push("counts: must be an object");
    else {
      const keys = Object.keys(c);
      if (keys.length > LIMITS.counts) errors.push(`counts: more than ${LIMITS.counts}`);
      for (const k of keys) {
        if (!RE.countName.test(k)) errors.push(`counts: bad name ${short(k)}`);
        else if (!Number.isSafeInteger(c[k]) || c[k] < 0 || c[k] > LIMITS.countMax) errors.push(`counts.${k}: must be a whole number from 0 to ${LIMITS.countMax}`);
      }
    }
  }
  if (Object.hasOwn(obj, "ids")) list(obj, "ids", RE.id, 64, errors);
  if (Object.hasOwn(obj, "files")) list(obj, "files", RE.file, LIMITS.pathMax, errors);
  if (Object.hasOwn(obj, "observed")) list(obj, "observed", RE.observed, LIMITS.pathMax, errors);

  return { ok: errors.length === 0, errors };
}
