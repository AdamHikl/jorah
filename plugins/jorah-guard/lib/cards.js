// The guard's own record of the cards it raised (partaci postmortem, 2026-12-02). Kept in memory
// only: a Gateway restart forgets it, which at worst means one more card.
//
// Two jobs:
// 1. Expired cards. OpenClaw 2026.11.6 answers an in-process card that nobody answered with
//    decision:null, says "Plugin approval unavailable (no approval route)" to the agent and tells
//    onResolution "cancelled" (agent-tools.before-tool-call.wrapper, requestPluginToolApprovalDecision).
//    A card that ends "cancelled" after most of its wait (EXPIRED_SHARE of the timeout) expired:
//    nobody answered in time. The guard logs it as "expired" and tells the agent so (expiredNote).
// 2. Duplicates. The same tool with the same arguments in the same run, while its card waits or
//    just after Adam approved it, raises no second card (dupOf). Only within one run: the duplicates
//    seen (two toolbox_install cards for go 5 s apart, repeated freecad cards) each came from one
//    run, and a new turn asking again is Adam's new ask. A call with no run id is never a duplicate.

import { createHash } from "node:crypto";

export const CARD_TIMEOUT_MS = 5 * 60 * 1000;
// "cancelled" this long after the card was raised means it expired (a run that ends or is aborted
// cancels sooner). 0.8 of the timeout leaves room for clocks and the Gateway's own grace.
export const EXPIRED_SHARE = 0.8;
// After Adam approves a card, an identical call this soon after is a duplicate.
export const APPROVED_WINDOW_MS = 2 * 60 * 1000;
// A pending card with no outcome after its timeout plus this grace is forgotten.
const PENDING_GRACE_MS = 60 * 1000;
// How long an expired card's notice waits to be told.
const NOTICE_MS = 30 * 60 * 1000;
const MAX = 300;

// The text OpenClaw shows when the wait ends as a timeout it can tell apart (requireApproval.timeoutReason),
// and the text the guard uses for the cases it can't.
export const EXPIRED_TEXT = "The card expired: nobody answered it within 5 minutes, so the call did not run. It did reach Adam; this is not a routing problem. Raise it again when Adam is around, or ask him in chat.";

// Same arguments in any key order, with outer spaces trimmed, give the same key.
function sorted(v) {
  if (Array.isArray(v)) return v.map(sorted);
  if (v && typeof v === "object") return Object.fromEntries(Object.keys(v).sort().map((k) => [k, sorted(v[k])]));
  return typeof v === "string" ? v.trim() : v;
}
export function callKey(session, tool, params) {
  let text;
  try { text = JSON.stringify(sorted(params ?? {})); } catch { return null; }
  return `${session ?? "?"}\n${tool}\n${createHash("sha256").update(text).digest("hex").slice(0, 24)}`;
}

const hhmm = (ms) => new Date(ms).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Bratislava" });

// Card outcomes the learning signals take (contract jorah-learning-v1 §1, 13-autonomy §9.3).
// "cancelled" (the run ended first) and "unknown" are not outcomes Adam gave, so they aren't told.
const TOLD = new Set(["approved", "denied", "expired", "undone"]);

export class CardBook {
  // onOutcome({ cardId, outcome, cls, session, run, agent }) is told every approved, denied, expired
  // or undone card (lib/signals.js writes it as a "card" signal). Its errors are swallowed: a
  // listener can never change a card's outcome or break the hook.
  constructor({ timeoutMs = CARD_TIMEOUT_MS, onOutcome = null } = {}) {
    this.timeoutMs = timeoutMs;
    this.onOutcome = typeof onOutcome === "function" ? onOutcome : null;
    this.cards = new Map(); // cardId -> { key, session, call, title, cls, raisedAt, state, at, noticed }
  }

  tell(cardId, c, outcome) {
    if (!this.onOutcome || !TOLD.has(outcome)) return;
    try {
      this.onOutcome({ cardId, outcome, cls: c?.cls ?? null, session: c?.session ?? null, run: c?.run ?? null, agent: c?.agent ?? null });
    } catch { /* never breaks a card */ }
  }

  raise({ cardId, key, run, session, call, title, cls = null, agent = null, now = Date.now() }) {
    if (typeof cardId !== "string" || !key) return;
    this.cards.set(cardId, { key, run: typeof run === "string" && run ? run : null, session: session ?? null, call: call ?? null, title: String(title ?? ""), cls: typeof cls === "string" ? cls : null, agent: typeof agent === "string" ? agent : null, raisedAt: now, state: "pending", at: now, noticed: false });
    while (this.cards.size > MAX) this.cards.delete(this.cards.keys().next().value);
  }

  // The card's outcome as the log names it. Returns { outcome, waitedMs } (waitedMs null for a card
  // this book doesn't know).
  resolve(cardId, decision, now = Date.now()) {
    const c = this.cards.get(cardId);
    const waitedMs = c ? now - c.raisedAt : null;
    let outcome = decision === "allow-once" || decision === "allow-always" ? "approved" : decision === "deny" ? "denied"
      : decision === "timeout" ? "expired" : decision === "cancelled" || decision == null ? "cancelled" : "unknown";
    if (outcome === "cancelled" && waitedMs !== null && waitedMs >= EXPIRED_SHARE * this.timeoutMs) outcome = "expired";
    // A second answer for the same card (OpenClaw calling onResolution twice) is told once.
    const told = c ? c.state === outcome : false;
    if (c) { c.state = outcome; c.at = now; }
    if (!told) this.tell(cardId, c, outcome);
    return { outcome, waitedMs };
  }

  // An approved card whose effect Adam undid. Only an approved card can be undone; returns whether
  // it was. (Nothing in the guard links an "undo" to a card yet: the hook is here for when one does.)
  undone(cardId, now = Date.now()) {
    const c = this.cards.get(cardId);
    if (!c || c.state !== "approved") return false;
    c.state = "undone";
    c.at = now;
    this.tell(cardId, c, "undone");
    return true;
  }

  // Did this call have a card that wasn't approved (denied, expired, cancelled, still waiting)? Its
  // tool never ran, so the error OpenClaw returns for it is the card's answer, not a tool failure:
  // the learning signals log the card row only (live check, 2026-12-07).
  unapproved(call) {
    if (typeof call !== "string") return false;
    for (const c of this.cards.values()) if (c.call === call && c.state !== "approved" && c.state !== "undone") return true;
    return false;
  }

  // An approved call that then failed may be tried again with a fresh card.
  failed(call) {
    if (typeof call !== "string") return;
    for (const [id, c] of this.cards) if (c.call === call && c.state === "approved") this.cards.delete(id);
  }

  // Is this call a duplicate of a card? Returns { state, card, reason } or null.
  // - pending: a card for the same call still waits. Block: never a second card for one ask.
  // - approved: Adam approved the same call less than APPROVED_WINDOW_MS ago. Block too. Cards are
  //   allow-once (index.js toApproval): one yes covers one call. Letting the copy run on the old yes
  //   would turn allow-once into allow-twice, and a second toolbox_install or coding job is exactly
  //   the harm (two go installs 5 s apart on 2026-12-02). So the copy is refused with the reason,
  //   never run.
  // - expired: the first retry after an expiry, before the agent has been told, is refused once with
  //   the plain reason, in any run of the chat. The next call raises a new card as usual.
  dupOf(key, run, now = Date.now()) {
    if (!key) return null;
    const sameRun = (c) => c.run !== null && c.run === run;
    for (const [id, c] of [...this.cards].reverse()) {
      if (c.key !== key) continue;
      if ((c.state === "pending" || c.state === "approved") && !sameRun(c)) return null;
      if (c.state === "pending") {
        if (now - c.raisedAt > this.timeoutMs + PENDING_GRACE_MS) { this.cards.delete(id); continue; }
        return { state: "pending", cardId: id, reason: `a card for this exact call has waited for Adam since ${hhmm(c.raisedAt)}. Don't call it again: wait for his answer to that card.` };
      }
      if (c.state === "approved" && now - c.at < APPROVED_WINDOW_MS) {
        return { state: "approved", cardId: id, reason: `Adam approved this exact call at ${hhmm(c.at)} and it was let through once. A card covers one call, so this copy did not run. If it really must run again, say why in chat first.` };
      }
      if (c.state === "expired" && !c.noticed && now - c.at < NOTICE_MS) {
        c.noticed = true;
        return { state: "expired", cardId: id, reason: `${EXPIRED_TEXT} (The card was raised at ${hhmm(c.raisedAt)}.) This retry raised no new card; call it again only when Adam can answer.` };
      }
      return null;
    }
    return null;
  }

  // One line per expired card of this chat not yet told, for the next turn's prompt. Told once.
  notices(session, now = Date.now()) {
    const out = [];
    for (const c of this.cards.values()) {
      if (c.session !== session || c.state !== "expired" || c.noticed || now - c.at >= NOTICE_MS) continue;
      c.noticed = true;
      out.push(`jorah-guard: the card "${c.title.slice(0, 80)}" raised at ${hhmm(c.raisedAt)} expired because nobody answered within 5 minutes, so that call did not run. If its tool result said "no approval route", that was OpenClaw's label for the expiry: the card did reach Adam. Raise it again when Adam is around, or ask him in chat.`);
    }
    return out;
  }
}
