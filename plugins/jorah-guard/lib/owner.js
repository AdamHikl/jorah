// Signed owner line (rule R1 of docs/plan/13-autonomy.md §10.2, ADR 0015). The Mac HUD signs each
// line Adam types with an Ed25519 key only it holds; the guard holds the public key and checks the
// signature here. The model never sees the signature: it travels beside the line, on the guard's
// own Gateway method, never in the message (ADR 0015, "Transport").
//
// Pure: no I/O, no clock, no state. The caller passes `now` and the last accepted counter, and
// stores the returned counter after a verified line. Node's built-in crypto only.
//
// What the HUD signs (UTF-8, fields joined by "\n"):
//
//   jorah-owner-line/v1
//   <id>            the chat.send idempotency key (OpenClaw 2026.10.9 uses it as the run id)
//   <counter>       a whole number that only goes up
//   <time>          Unix time in milliseconds when the HUD signed
//   <sha256>        lowercase hex SHA-256 of the line's text, NFC-normalized, nothing trimmed
//
// So an edited line, a line moved to another run, a replayed counter and an old line all fail.

import { createHash, createPublicKey, verify as cryptoVerify } from "node:crypto";

export const OWNER_LINE_VERSION = "jorah-owner-line/v1";
// A line older than this when the guard checks it fails. The HUD signs right before chat.send,
// and the guard checks before the model runs, so a fresh line is seconds old.
export const MAX_AGE_MS = 120_000;
// The Mac's and the PC's clocks may differ a little.
export const MAX_FUTURE_MS = 60_000;

const B64URL = /^[A-Za-z0-9_-]+$/;
const HEX64 = /^[0-9a-f]{64}$/;
// The HUD's ids are UUIDs; anything the Gateway accepts as an idempotency key is at most 128 chars.
const ID = /^[A-Za-z0-9._:-]{1,128}$/;

const isCounter = (n) => Number.isSafeInteger(n) && n >= 0;
const isTime = (n) => Number.isSafeInteger(n) && n > 0;

/** Lowercase hex SHA-256 of the text, NFC-normalized (chat.send normalizes to NFC too). */
export function textDigest(text) {
  return createHash("sha256").update(String(text).normalize("NFC"), "utf8").digest("hex");
}

/** The exact bytes the HUD signs. Swift's `OwnerLine.payload` must build the same string. */
export function ownerLinePayload({ id, counter, time, digest }) {
  return [OWNER_LINE_VERSION, id, String(counter), String(time), digest].join("\n");
}

function fromB64url(s) {
  if (typeof s !== "string" || !B64URL.test(s)) return null;
  return Buffer.from(s, "base64url");
}

/**
 * The guard's public key from config: base64url (no padding) of the raw 32-byte Ed25519 key, as
 * the key script prints it. Also takes a KeyObject. Returns null for anything else.
 */
export function parseOwnerKey(value) {
  try {
    if (value && typeof value === "object" && value.type === "public") {
      return value.asymmetricKeyType === "ed25519" ? value : null;
    }
    const raw = fromB64url(value);
    if (!raw || raw.length !== 32) return null;
    return createPublicKey({ key: { kty: "OKP", crv: "Ed25519", x: raw.toString("base64url") }, format: "jwk" });
  } catch {
    return null;
  }
}

/**
 * Checks what the HUD sent on the guard's side channel before it is stored. Returns
 * `{ entry }` or `{ error }`. It doesn't check the signature: that needs the line's text.
 */
export function parseOwnerEntry(params) {
  if (!params || typeof params !== "object" || Array.isArray(params)) return { error: "not an object" };
  const { v, id, counter, time, digest, signature } = params;
  if (v !== 1) return { error: "unknown version" };
  if (typeof id !== "string" || !ID.test(id)) return { error: "bad id" };
  if (!isCounter(counter)) return { error: "bad counter" };
  if (!isTime(time)) return { error: "bad time" };
  if (typeof digest !== "string" || !HEX64.test(digest)) return { error: "bad digest" };
  const sig = fromB64url(signature);
  if (!sig || sig.length !== 64) return { error: "bad signature" };
  return { entry: { id, counter, time, digest, signature } };
}

/**
 * Is this line Adam's own typing? Pure.
 *
 * @param {object} a
 * @param {string} a.text         the line as the guard got it (before_prompt_build's line as sent)
 * @param {string} a.id           the id the entry was stored under (the run id)
 * @param {string} [a.signature]  base64url Ed25519 signature from the HUD
 * @param {number} [a.counter]
 * @param {number} [a.time]       ms
 * @param {string} [a.digest]     the HUD's text digest, only used to say why a line failed
 * @param {*} a.publicKey         parsed key (parseOwnerKey) or the config string
 * @param {number} [a.lastCounter] the highest counter accepted so far, or undefined for none
 * @param {number} a.now          ms
 * @returns {{ owner: boolean, reason: string, counter?: number }}
 *   `reason` is a short code for the log and the card: ok, no-signature, no-key, bad-fields,
 *   stale, future, replayed, edited, bad-signature.
 */
export function verifyOwnerLine({ text, id, signature, counter, time, digest, publicKey, lastCounter, now } = {}) {
  if (signature === undefined || signature === null || signature === "") return { owner: false, reason: "no-signature" };
  const key = parseOwnerKey(publicKey);
  if (!key) return { owner: false, reason: "no-key" };
  const sig = fromB64url(signature);
  if (typeof text !== "string" || typeof id !== "string" || !ID.test(id) || !isCounter(counter) || !isTime(time)
    || !isTime(now) || !sig || sig.length !== 64) {
    return { owner: false, reason: "bad-fields" };
  }
  if (now - time > MAX_AGE_MS) return { owner: false, reason: "stale" };
  if (time - now > MAX_FUTURE_MS) return { owner: false, reason: "future" };
  if (lastCounter !== undefined && lastCounter !== null && (!isCounter(lastCounter) || counter <= lastCounter)) {
    return { owner: false, reason: "replayed" };
  }
  const actual = textDigest(text);
  let ok = false;
  try {
    ok = cryptoVerify(null, Buffer.from(ownerLinePayload({ id, counter, time, digest: actual }), "utf8"), key, sig);
  } catch {
    ok = false;
  }
  if (ok) return { owner: true, reason: "ok", counter };
  // The HUD's own digest tells an edited line apart from a wrong key or a forged signature.
  if (typeof digest === "string" && HEX64.test(digest) && digest !== actual) return { owner: false, reason: "edited" };
  return { owner: false, reason: "bad-signature" };
}

/** Plain words for a card or the log, so Adam sees why a line didn't count as his. */
export const OWNER_REASONS = Object.freeze({
  "ok": "signed by the HUD",
  "no-signature": "the line carried no HUD signature",
  "no-key": "the guard has no HUD public key",
  "bad-fields": "the signature's fields were malformed",
  "stale": "the signature was more than two minutes old",
  "future": "the signature's time was ahead of the PC's clock",
  "replayed": "the signature's counter was already used",
  "edited": "the text differs from what the HUD signed",
  "bad-signature": "the signature didn't match the HUD's key",
});
