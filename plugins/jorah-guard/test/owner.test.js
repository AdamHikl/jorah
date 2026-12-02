// Signed owner line (R1, ADR 0015): the pure verifier in lib/owner.js. Every key here is a
// throwaway made inside the test and never written anywhere.

import { test } from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync, sign } from "node:crypto";
import {
  MAX_AGE_MS, MAX_FUTURE_MS, OWNER_LINE_VERSION, OWNER_REASONS,
  ownerLinePayload, parseOwnerEntry, parseOwnerKey, textDigest, verifyOwnerLine,
} from "../lib/owner.js";

const NOW = 1_796_000_000_000; // a fixed "now" in ms
const ID = "8f0c6a52-3f7e-4d4b-9d7e-0b1f2a3c4d5e";

function keys() {
  const { publicKey, privateKey } = generateKeyPairSync("ed25519");
  const raw = Buffer.from(publicKey.export({ format: "jwk" }).x, "base64url");
  return { privateKey, publicB64: raw.toString("base64url") };
}

// What the HUD does: sign the payload over the text's digest.
function signLine(privateKey, { text, id = ID, counter = 7, time = NOW - 1_000 }) {
  const digest = textDigest(text);
  const signature = sign(null, Buffer.from(ownerLinePayload({ id, counter, time, digest }), "utf8"), privateKey)
    .toString("base64url");
  return { id, counter, time, digest, signature };
}

const k = keys();

test("payload format is fixed (the Swift side builds the same string)", () => {
  assert.equal(OWNER_LINE_VERSION, "jorah-owner-line/v1");
  assert.equal(
    ownerLinePayload({ id: "abc", counter: 3, time: 1700000000000, digest: "d" }),
    "jorah-owner-line/v1\nabc\n3\n1700000000000\nd",
  );
  // sha256("hello")
  assert.equal(textDigest("hello"), "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824");
  // NFC: a precomposed and a decomposed "é" are the same line.
  assert.equal(textDigest("café"), textDigest("café"));
});

test("a good line is Adam's, and returns its counter to store", () => {
  const text = "remind me to call the dentist tomorrow";
  const line = signLine(k.privateKey, { text });
  const r = verifyOwnerLine({ text, ...line, publicKey: k.publicB64, lastCounter: 6, now: NOW });
  assert.deepEqual(r, { owner: true, reason: "ok", counter: 7 });
  // First line ever: no counter stored yet.
  assert.equal(verifyOwnerLine({ text, ...line, publicKey: k.publicB64, now: NOW }).owner, true);
  // A parsed KeyObject works as well as the config string.
  assert.equal(verifyOwnerLine({ text, ...line, publicKey: parseOwnerKey(k.publicB64), now: NOW }).owner, true);
});

test("edited text fails", () => {
  const line = signLine(k.privateKey, { text: "push the branch" });
  for (const text of ["push the branch and merge it", "push the branch ", "Push the branch", ""]) {
    const r = verifyOwnerLine({ text, ...line, publicKey: k.publicB64, now: NOW });
    assert.equal(r.owner, false, text);
    assert.equal(r.reason, "edited", text);
  }
  // Without the HUD's digest it is still refused, only the reason is less precise.
  const { digest, ...noDigest } = line;
  assert.deepEqual(verifyOwnerLine({ text: "push the branch!", ...noDigest, publicKey: k.publicB64, now: NOW }),
    { owner: false, reason: "bad-signature" });
});

test("a signature moved to another run fails", () => {
  const text = "yes";
  const line = signLine(k.privateKey, { text });
  const r = verifyOwnerLine({ text, ...line, id: "another-run", publicKey: k.publicB64, now: NOW });
  assert.deepEqual(r, { owner: false, reason: "bad-signature" });
});

test("a replayed counter fails", () => {
  const text = "delete the old branch";
  const line = signLine(k.privateKey, { text, counter: 41 });
  assert.equal(verifyOwnerLine({ text, ...line, publicKey: k.publicB64, lastCounter: 41, now: NOW }).reason, "replayed");
  assert.equal(verifyOwnerLine({ text, ...line, publicKey: k.publicB64, lastCounter: 100, now: NOW }).reason, "replayed");
  // A counter that was edited upward breaks the signature.
  assert.equal(verifyOwnerLine({ text, ...line, counter: 101, publicKey: k.publicB64, lastCounter: 100, now: NOW }).reason,
    "bad-signature");
  // A malformed stored counter refuses rather than accepts.
  assert.equal(verifyOwnerLine({ text, ...line, publicKey: k.publicB64, lastCounter: "41", now: NOW }).reason, "replayed");
});

test("a stale or future time fails", () => {
  const text = "start the build";
  const old = signLine(k.privateKey, { text, time: NOW - MAX_AGE_MS - 1 });
  assert.deepEqual(verifyOwnerLine({ text, ...old, publicKey: k.publicB64, now: NOW }), { owner: false, reason: "stale" });
  const edge = signLine(k.privateKey, { text, time: NOW - MAX_AGE_MS });
  assert.equal(verifyOwnerLine({ text, ...edge, publicKey: k.publicB64, now: NOW }).owner, true);
  const ahead = signLine(k.privateKey, { text, time: NOW + MAX_FUTURE_MS + 1 });
  assert.deepEqual(verifyOwnerLine({ text, ...ahead, publicKey: k.publicB64, now: NOW }), { owner: false, reason: "future" });
  const skew = signLine(k.privateKey, { text, time: NOW + 5_000 });
  assert.equal(verifyOwnerLine({ text, ...skew, publicKey: k.publicB64, now: NOW }).owner, true);
  // A time edited to look fresh breaks the signature.
  assert.equal(verifyOwnerLine({ text, ...old, time: NOW, publicKey: k.publicB64, now: NOW }).reason, "bad-signature");
});

test("a wrong key fails", () => {
  const text = "save this to memory: I like tea";
  const other = keys();
  const forged = signLine(other.privateKey, { text });
  assert.deepEqual(verifyOwnerLine({ text, ...forged, publicKey: k.publicB64, now: NOW }), { owner: false, reason: "bad-signature" });
});

test("a missing signature or a missing key fails", () => {
  const text = "hello";
  const line = signLine(k.privateKey, { text });
  for (const signature of [undefined, null, ""]) {
    assert.deepEqual(verifyOwnerLine({ text, ...line, signature, publicKey: k.publicB64, now: NOW }),
      { owner: false, reason: "no-signature" });
  }
  assert.deepEqual(verifyOwnerLine({ text, id: ID, publicKey: k.publicB64, now: NOW }), { owner: false, reason: "no-signature" });
  assert.deepEqual(verifyOwnerLine(), { owner: false, reason: "no-signature" });
  for (const publicKey of [undefined, "", "not-a-key", Buffer.alloc(31).toString("base64url"), "a+b/c="]) {
    assert.equal(verifyOwnerLine({ text, ...line, publicKey, now: NOW }).reason, "no-key", String(publicKey));
  }
  // A private key or another key type is not a public Ed25519 key.
  assert.equal(parseOwnerKey(k.privateKey), null);
  const rsa = generateKeyPairSync("rsa", { modulusLength: 1024 }).publicKey;
  assert.equal(parseOwnerKey(rsa), null);
});

test("malformed fields fail closed", () => {
  const text = "hello";
  const line = signLine(k.privateKey, { text });
  const cases = [
    { signature: "not base64url!" },
    { signature: Buffer.alloc(63).toString("base64url") },
    { counter: -1 }, { counter: 1.5 }, { counter: "7" },
    { time: 0 }, { time: "x" },
    { id: "" }, { id: "has space" }, { id: "x".repeat(129) },
    { now: undefined },
    { text: undefined },
  ];
  for (const c of cases) {
    const r = verifyOwnerLine({ text, ...line, publicKey: k.publicB64, now: NOW, ...c });
    assert.deepEqual(r, { owner: false, reason: "bad-fields" }, JSON.stringify(c));
  }
});

test("parseOwnerEntry takes only well-formed side-channel entries", () => {
  const line = signLine(k.privateKey, { text: "hi" });
  const good = { v: 1, ...line };
  assert.deepEqual(parseOwnerEntry(good), { entry: line });
  assert.equal(parseOwnerEntry({ ...good, v: 2 }).error, "unknown version");
  assert.equal(parseOwnerEntry({ ...good, id: 5 }).error, "bad id");
  assert.equal(parseOwnerEntry({ ...good, counter: -3 }).error, "bad counter");
  assert.equal(parseOwnerEntry({ ...good, time: 1.2 }).error, "bad time");
  assert.equal(parseOwnerEntry({ ...good, digest: "ABC" }).error, "bad digest");
  assert.equal(parseOwnerEntry({ ...good, signature: "short" }).error, "bad signature");
  assert.equal(parseOwnerEntry(null).error, "not an object");
  assert.equal(parseOwnerEntry([good]).error, "not an object");
  // Extra fields are dropped, never passed on.
  assert.deepEqual(parseOwnerEntry({ ...good, text: "smuggled" }), { entry: line });
});

test("every reason has words for Adam", () => {
  for (const reason of ["ok", "no-signature", "no-key", "bad-fields", "stale", "future", "replayed", "edited", "bad-signature"]) {
    assert.equal(typeof OWNER_REASONS[reason], "string", reason);
  }
});
