// The wiring for the signed owner line (R1, ADR 0015 "For the wiring session"): where the HUD's
// side-channel entries wait for their run, and the one check before_agent_run makes. The pure
// signature check is owner.js; this file adds the bounded store, the counter and the modes.
//
// Never stores or logs the line's text, and never logs the signature or the key: a log row holds
// the reason code only.

import { OWNER_REASONS, parseOwnerEntry, parseOwnerKey, verifyOwnerLine } from "./owner.js";

export const BOOK_MAX = 300;
export const BOOK_TTL_MS = 120_000;
export const OWNER_MODES = Object.freeze(["shadow", "enforce"]);

// Entries from the HUD by id (the run id), first one wins and is never overwritten, kept about two
// minutes and at most BOOK_MAX at once (the oldest goes first). Each is taken once.
export class OwnerBook {
  constructor({ max = BOOK_MAX, ttlMs = BOOK_TTL_MS } = {}) {
    this.max = max;
    this.ttlMs = ttlMs;
    this.map = new Map(); // id -> { entry, at }
  }

  prune(now) {
    for (const [id, v] of this.map) if (now - v.at > this.ttlMs) this.map.delete(id);
    while (this.map.size > this.max) this.map.delete(this.map.keys().next().value);
  }

  // params: the Gateway method's params. Returns { ok: true } or { ok: false, error }.
  add(params, now) {
    const parsed = parseOwnerEntry(params);
    if (parsed.error) return { ok: false, error: parsed.error };
    this.prune(now);
    // First entry for an id wins: a second one (a replay, or another paired device racing the HUD)
    // is refused, never stored over the first.
    if (this.map.has(parsed.entry.id)) return { ok: false, error: "id already has an entry" };
    this.map.set(parsed.entry.id, { entry: parsed.entry, at: now });
    this.prune(now);
    return { ok: true };
  }

  take(id, now) {
    this.prune(now);
    if (typeof id !== "string" || !this.map.has(id)) return null;
    const v = this.map.get(id);
    this.map.delete(id);
    return v.entry;
  }
}

// The settings from the plugin config. No key, or a key that doesn't parse: off, and the guard
// works exactly as before. The mode is shadow unless ownerLineMode is exactly "enforce".
export function ownerSettings(cfg = {}) {
  const set = typeof cfg.ownerLineKey === "string" && cfg.ownerLineKey !== "";
  const key = set ? parseOwnerKey(cfg.ownerLineKey) : null;
  return {
    on: !!key,
    keyRefused: set && !key,
    key,
    mode: cfg.ownerLineMode === "enforce" ? "enforce" : "shadow",
  };
}

// One webchat run's check. `sent` is the line as sent (before_prompt_build), or undefined.
// ownTyped: the guard's ownTypedText, for the one retry on "edited" (ADR 0015 unproven point 3).
// counter: { get(), set(n) } over the guard's state file. Returns { owner, reason, retried }.
// Never throws: a counter that can't be read or saved gives owner false.
export function checkOwnerRun({ book, runId, sent, key, counter, now, ownTyped }) {
  const entry = book.take(runId, now);
  if (!entry) return { owner: false, reason: "no-signature", retried: false };
  if (typeof sent !== "string") return { owner: false, reason: "no-line", retried: false };
  let lastCounter;
  try { lastCounter = counter.get(); } catch { return { owner: false, reason: "state-unreadable", retried: false }; }
  const base = { ...entry, publicKey: key, lastCounter, now };
  let r = verifyOwnerLine({ text: sent, ...base });
  let retried = false;
  if (r.reason === "edited" && typeof ownTyped === "function") {
    const typed = ownTyped(sent);
    if (typeof typed === "string" && typed !== sent) {
      retried = true;
      r = verifyOwnerLine({ text: typed, ...base });
    }
  }
  if (r.owner) {
    try { counter.set(r.counter); } catch { return { owner: false, reason: "state-unsaved", retried }; }
  }
  return { owner: r.owner, reason: r.reason, retried };
}

const EXTRA_REASONS = Object.freeze({
  "no-line": "the guard had no line as sent for this run",
  "state-unreadable": "the guard's state file couldn't be read, so a replay can't be ruled out",
  "state-unsaved": "the guard's state file couldn't be saved",
});

export function ownerReasonText(reason) {
  return OWNER_REASONS[reason] ?? EXTRA_REASONS[reason] ?? "unknown";
}

// For /jorah-today: one line from the day's owner rows (verdict "owner"). Prints nothing when the
// owner line is off, so /jorah-today reads as before.
export function ownerLine(rows, { on, mode, keyRefused } = {}) {
  if (keyRefused) return ["Signed owner line: the key in ownerLineKey doesn't parse, so it is off."];
  if (!on) return [];
  if (!rows.length) return [`Signed owner line (${mode}): no HUD line checked today.`];
  const by = new Map();
  for (const r of rows) by.set(r.reason ?? "unknown", (by.get(r.reason ?? "unknown") ?? 0) + 1);
  const parts = [...by].sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k} ${n}`);
  const ok = by.get("ok") ?? 0;
  const tail = mode === "enforce" ? "lines that failed counted as outside text" : "ADR 0011 still decided";
  return [`Signed owner line (${mode}): ${ok} of ${rows.length} HUD lines verified (${parts.join(", ")}); ${tail}.`];
}
