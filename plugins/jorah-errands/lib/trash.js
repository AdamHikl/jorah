// R7 (docs/plan/13-autonomy.md section 10.2): a trash for deleted records, so a delete can be undone
// for a set number of days. One store file, trash.json (mode 600 in the 700 state folder, like every
// other file here): { entries: [{ n, kind, id, at, record }] }.
//
// Off unless the plugin's trashDays setting is set: then a delete goes here first and is removed
// from the live record only after the trash write succeeded, so a failure in between leaves a copy
// in both places, never in neither.
//
// purgeTrash() is a function only. No timer, schedule or hook calls it (2026-12-02): until Adam
// approves one, a trashed record stays until it is restored or purged by hand. That matters for
// privacy: a supply can hold health details (a prescription), and in the trash it is kept, not gone.

export const TRASH = "trash";
const EMPTY = { entries: [] };
export const TRASH_DAYS_MAX = 90;
const DAY_MS = 86_400_000;

export class TrashError extends Error {}

/** trashDays from the config: a whole number of days from 1 to 90, else null (the trash is off). */
export function trashDays(value) {
  return Number.isInteger(value) && value >= 1 && value <= TRASH_DAYS_MAX ? value : null;
}

const valid = (e) => e && Number.isSafeInteger(e.n) && typeof e.kind === "string" && typeof e.id === "string" && typeof e.at === "string";

/** Put a copy of a record in the trash. Returns { n, at }. */
export function trashPut(store, { kind, id, record, now = new Date() }) {
  if (typeof kind !== "string" || typeof id !== "string" || record === undefined) throw new TrashError("bad trash entry");
  return store.update(TRASH, EMPTY, (data) => {
    if (!Array.isArray(data.entries)) throw new TrashError("trash.json has an unknown shape; left as it is");
    const n = data.entries.reduce((m, e) => (valid(e) && e.n > m ? e.n : m), 0) + 1;
    const at = now.toISOString();
    data.entries.push({ n, kind, id, at, record });
    return { n, at };
  });
}

/** What the trash holds of one kind, newest first, without the records: [{ n, id, at, until }]. */
export function trashList(store, { kind, days }) {
  const data = store.read(TRASH, EMPTY);
  if (!Array.isArray(data.entries)) throw new TrashError("trash.json has an unknown shape; left as it is");
  return data.entries.filter((e) => valid(e) && e.kind === kind).sort((a, b) => b.n - a.n)
    .map((e) => ({ n: e.n, id: e.id, at: e.at, until: until(e.at, days) }));
}

/** Take a record out of the trash: the newest entry for `id`, or the entry numbered `n`. */
export function trashTake(store, { kind, id, n }) {
  return store.update(TRASH, EMPTY, (data) => {
    if (!Array.isArray(data.entries)) throw new TrashError("trash.json has an unknown shape; left as it is");
    const mine = data.entries.filter((e) => valid(e) && e.kind === kind && (n !== undefined ? e.n === n : e.id === id));
    if (!mine.length) throw new TrashError(`nothing in the trash for ${String(n ?? id).slice(0, 40)}`);
    const pick = mine.reduce((a, b) => (b.n > a.n ? b : a));
    data.entries = data.entries.filter((e) => e !== pick);
    return pick;
  });
}

/** When an entry trashed at `at` may be purged: an ISO time, or null when the time is unreadable. */
export function until(at, days) {
  const t = Date.parse(at);
  return Number.isNaN(t) || !days ? null : new Date(t + days * DAY_MS).toISOString();
}

/**
 * Remove entries older than `days`. A function only: nothing calls it on a timer. An entry whose
 * time can't be read is kept (a missing fact never deletes). Returns { purged, kept }.
 */
export function purgeTrash(store, { days, now = new Date() }) {
  if (!trashDays(days)) throw new TrashError("purgeTrash needs days from 1 to 90");
  return store.update(TRASH, EMPTY, (data) => {
    if (!Array.isArray(data.entries)) throw new TrashError("trash.json has an unknown shape; left as it is");
    const cut = now.getTime() - days * DAY_MS;
    const keep = data.entries.filter((e) => { const t = Date.parse(e?.at); return Number.isNaN(t) || t > cut; });
    const purged = data.entries.length - keep.length;
    data.entries = keep;
    return { purged, kept: keep.length };
  });
}
