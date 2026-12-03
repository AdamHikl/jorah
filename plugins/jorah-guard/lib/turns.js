// How the guard sorted each agent run, shared with jorah-github (2026-12-03, registry v2).
//
// jorah-github is a separate plugin in the same Gateway process with no conversation access, so it
// reads here how the guard sorted the run behind a push: a HUD drive-mode turn, or any run the
// guard can't place, keeps the push card even when the private-repo rule (R3) passes.
//
// v1 (356c9ad) was one object per register() call, closing over that registration's own maps. On
// the PC the guard's register() ran twice at startup (journal, 2026-12-03 16:40:05 and 16:40:18),
// so the registry jorah-github saw could belong to a registration whose hooks never handled a call.
// v2 is one table per process, created by the first registration and written by every one. The
// guard's own run maps ARE this table's maps, so what jorah-github reads comes from the same data
// as the `from` the guard logs, and the two can't disagree.
//
// The table answers by run id only (set by the Gateway, not the model); it never needs the tool
// call's requester, which live before_tool_call contexts mostly lack.

export const TURNS = Symbol.for("jorah.guard.turns");
export const TURNS_VERSION = 2;
const CAP = 500;

/** Facts the guard holds about one run, or null without a usable run id. */
export function runFacts(maps, runId) {
  if (typeof runId !== "string" || runId.length === 0) return null;
  const r = maps.runs.get(runId);
  const hud = maps.hud.get(runId) ?? null;
  const known = maps.runs.has(runId) || maps.triggers.has(runId) || maps.hud.has(runId) || maps.drive.has(runId);
  return Object.freeze({
    known,
    channel: typeof r?.channel === "string" && r.channel.length > 0 ? r.channel : null,
    owner: r?.senderIsOwner === true,
    sender: typeof r?.senderId === "string" && r.senderId.length > 0,
    // The CLI: an owner requester with no channel and no sender (policy.js typedByOwner).
    cli: !!r && r.senderIsOwner === true && r.channel === undefined && r.senderId === undefined,
    trigger: maps.triggers.get(runId) ?? null,
    hud,
    drive: maps.drive.has(runId) || hud === "drive",
  });
}

function newTable() {
  const maps = Object.freeze({ runs: new Map(), triggers: new Map(), hud: new Map(), drive: new Set() });
  return Object.freeze({ version: TURNS_VERSION, maps, of: (runId) => runFacts(maps, runId) });
}

/** The process's one table: the existing v2 table, or a new one (also replacing any other version). */
export function turnTable(g = globalThis) {
  const have = g[TURNS];
  if (have && have.version === TURNS_VERSION && have.maps?.runs instanceof Map) return have;
  const table = newTable();
  g[TURNS] = table;
  return table;
}

/** Map.set or Set.add with the guard's usual cap of 500 newest entries. */
export function capPut(coll, key, value) {
  if (coll instanceof Map) {
    coll.delete(key);
    coll.set(key, value);
  } else {
    coll.delete(key);
    coll.add(key);
  }
  if (coll.size > CAP) coll.delete(coll.keys().next().value);
}
