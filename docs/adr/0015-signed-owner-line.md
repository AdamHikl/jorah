# ADR 0015: Adam's line, signed for the guard and never for the model

**Status:** proposed on 2026-12-02 (`docs/plan/13-autonomy.md` §10.3, workstream WS3
`signed-line`, rule R1). Built to source and unit tests on `claude/signed-line-45d51b`. The guard
side is a pure verifier that nothing calls yet; wiring it is a separate session. Nothing is
installed, no key exists, and nothing ran on the PC.

Amended by ADR 0021 (2026-12-08): "`agent:main:main` only" below extends to HUD threads
(`agent:main:hud:<uuid>`) when the signed line goes live.

**Question:** ADR 0011 lets typing in the paired Mac HUD count as Adam's clean chat on a weaker
anchor than the sending device's id (a waived gate). Rule R1 asks for a stronger one: the HUD signs
each line Adam types with a key only the HUD holds, and the guard checks the signature. The model
must never see the signature, so web text that steers the model still can't make a line Adam's.
How does a signature get from the HUD to the guard's hooks?

## Decision

1. **Transport: a side channel on the guard's own Gateway method.** Before `chat.send`, the HUD
   calls `jorah-guard.owner.line` over its existing paired, authenticated WebSocket with
   `{ v: 1, id, counter, time, digest, signature }`, where `id` is the `idempotencyKey` it then
   passes to `chat.send`. The guard stores the entry by id. In `before_agent_run` it takes the entry
   for the run's id and checks it against the line as sent (`before_prompt_build`). The signature
   never enters the message, the prompt, the transcript or the log. This needs no change to
   OpenClaw, only a method the guard registers. Two links in it are **unproven** (see "Unproven").
2. **The message format** below: the signature binds the exact text (as a digest), the run id, a
   counter and a time.
3. **Ed25519**, private key in the Mac's login Keychain under the HUD's service, made by a script
   Adam runs. The HUD looks the key up and never creates one. With no key it sends exactly as
   before.
4. **A failed check means outside text, never a block.** The line still runs; its guarded actions
   get cards, and the card or log says why in plain words.
5. **This replaces ADR 0011's waived device-id anchor** once the guard is wired and the live test
   passes. Until then ADR 0011's rule stands unchanged.

## Spike, 2026-12-02: how can a signature reach the hooks?

Read on the Mac's OpenClaw **2026.10.9** (`/opt/homebrew/lib/node_modules/openclaw`, its `docs/`
and `dist/`). The PC runs **2026.11.6** (`config/versions.env`), which this session could not
read: every 11.6 fact below is unknown until checked there.

| Candidate | What the 10.9 docs and dist show | Unproven | What a web-text attacker can do |
|---|---|---|---|
| **A. A metadata field on `chat.send`** | `ChatSendParamsSchema` is a closed object, so an unknown field is rejected (`sessions-*.mjs`, the schema). Of the fields it has: `workContext` is formatted into the model's message (`modelMessage = [rawMessage, formatChatWorkContext(...)]`); `systemProvenanceReceipt` is put in front of the body and needs admin scope; `systemInputProvenance` needs admin scope (`chat-send-handler-*.mjs`); `mentions` needs a signed-in Control UI. None reaches a hook without entering the prompt or needing admin. | Whether 11.6 added a field that reaches hooks unseen. | With a field the model sees, it reads the signature. A signature is bound to one run id, counter and text, so a copy fails, but a model that sees signatures is what the research verdict ruled out. **Rejected.** |
| **B. A side channel: the guard's Gateway method** (chosen) | Plugins can register Gateway methods: `api.registerGatewayMethod(name, handler, { scope })` (`docs/plugins/sdk-runtime/gateway-and-nodes.md`, `sdk-overview/infrastructure.md`). `chat.send` uses `clientRunId = p.idempotencyKey`, and the run id the Gateway acks is that key (`chat-send-handler-*.mjs`). ADR 0011 found `before_prompt_build` and `before_agent_run` share one run id on 11.6. | (1) That the hooks' `ctx.runId` equals the idempotency key on 11.6. (2) That the HUD's paired device, with `operator.write`, may call a plugin method registered at that scope. (3) That the line as sent in `before_prompt_build` equals the text the HUD signed byte for byte (after NFC). | Web text can steer the model, but the model has no tool that calls Gateway methods with the HUD's device key, and it never sees the signature or the owner key. It can't sign. A junk entry under a guessed id fails the check, and can't replace the real one (first entry wins, ids are fresh UUIDs). |
| **B′. The same, as a plugin HTTP route** | `api.registerHttpRoute({ path, auth: "gateway" \| "plugin", ... })` (`docs/plugins/architecture-internals/gateway-routes.md`). | Which credential the HUD would use: `auth: "gateway"` wants the shared Gateway token, which the HUD never stores (`Keychain.swift`); `auth: "plugin"` means a second secret. | As B. Kept as the fallback if (2) above fails. |
| **C. An in-band trailer the guard strips** | `before_prompt_build` can only add context, not rewrite the prompt. `api.registerTextTransforms({ input: [{ from, to }] })` rewrites only the CLI runner's prompt, with static patterns; the transcript and history keep the line as sent. `before_message_write` ("rewrite or block a message before transcript persistence") is listed under tool hooks. | Whether `before_message_write` sees user messages. Even then, the history the next turn replays, and any runner other than the CLI, would carry the trailer. | The model would or could see the signature. **Rejected**, as for A. |

**Answer:** no transport works with what OpenClaw gives today **and is proven end to end**. B needs
no OpenClaw change and keeps the signature away from the model, so it is built; its three links
are unproven until the wiring session tests them against the PC's 11.6 (steps in "For the wiring
session"). If (1) fails, there is no way to tie a side-channel entry to a run without an OpenClaw
change, and R1 waits for one (asking upstream for the device id or a hook-visible field, as ADR
0011 already does).

## The message format

The HUD signs these UTF-8 bytes, fields joined by `\n`:

```text
jorah-owner-line/v1
<id>        the chat.send idempotency key (the run id)
<counter>   a whole number that only goes up
<time>      Unix time in ms when the HUD signed
<sha256>    lowercase hex SHA-256 of the line's text, NFC-normalized, nothing trimmed
```

What goes on the side channel: `{ v: 1, id, counter, time, digest, signature }`, with the
signature as base64url without padding (64 bytes). The text itself never travels on the side
channel. Built in `clients/mac-hud/Sources/HUDCore/OwnerLine.swift` and checked by
`plugins/jorah-guard/lib/owner.js`; both test files hold the same vectors.

The guard's checks, in order (`verifyOwnerLine`): a signature is present; the guard has a public
key; the fields are well formed; the time is at most 2 minutes old and at most 1 minute ahead of
the PC's clock; the counter is above the last one accepted; the signature verifies over the
payload built from the guard's **own** digest of the line as sent. So:

- an edited line fails (`edited`), a signature moved to another run fails (`bad-signature`, the id
  is in the payload), a replay fails (`replayed`), an old line fails (`stale`);
- the counter is `max(last + 1, now in ms)` on the HUD, stored before signing, so a crash or
  cleared defaults never reuses one.

**Not bound:** attached images. A signed line with an image swapped in transit would still count.
The HUD's WebSocket is already authenticated, so this needs a Gateway-side attacker; noted, not
built. A later `v: 2` can add a digest of the attachments.

## Key handling

- **Make:** `clients/mac-hud/scripts/make-owner-key.swift`, run by Adam in a Terminal attached to
  no agent. It creates an Ed25519 key with CryptoKit and stores the 32-byte private key as a
  generic password: service `jorah-hud` (or `jorah-hud-<profile>`), account `owner-line-key`,
  `kSecAttrAccessibleWhenUnlockedThisDeviceOnly` (no iCloud sync, no backup restore to another
  Mac). It refuses if the item exists. It prints only the public key.
- **Use:** the HUD reads the item once per launch (`OwnerLineSigner.lookUp`) and never writes it.
  The first read may show the macOS prompt that JorahHUD wants to use the item (the script made it,
  not the HUD); "Always Allow" ends it. **Unproven:** how a rebuilt, re-signed HUD changes that
  allowance (it may ask again after each build).
- **Guard:** holds only the public key, as base64url of the raw 32 bytes, in its plugin config
  (key name for the wiring session to choose, e.g. `ownerLineKey`). Not a secret, but changing it
  is a config change: Adam's yes first.
- **Never:** the private key, a signature or a signed payload in a log, a file, an environment
  variable or a chat. The HUD logs nothing about signing; the guard logs only the reason code.
- **Later option:** the Secure Enclave can't hold Ed25519 (P-256 only) and can't import a key. A
  `v: 2` could move to a P-256 Enclave key the HUD generates itself; that changes "the HUD never
  creates the key" and needs its own decision.
- **Lost or leaked key:** delete the item in Keychain Access, run the script again, put the new
  public key in the guard's config. Until then every HUD line counts as outside text (safe side).

## What happens when it fails

- **On the HUD:** if the side-channel call fails (not connected, timeout, unknown method, refused),
  the HUD still sends the line, unsigned, and shows one notice per distinct reason:
  "Sent unsigned: <why>. Jorah treats this line like outside text, so its actions get cards."
  Before the guard is wired, every line shows "the guard on the PC doesn't take signed lines yet"
  once. With no key in the Keychain the HUD makes no call and shows nothing: as today.
- **In the guard:** a missing or failed signature makes the line outside text: its guarded actions
  get cards, and the card or log gives the reason in plain words (`OWNER_REASONS` in `owner.js`).
  Never a block: a broken signer must not stop Adam talking to Jorah.
- **What signing doesn't change:** ADR 0011's other conditions stay (`agent:main:main` only, no
  child sessions, no spoken or drive markers, `trigger: "user"`, the chat turns unclean after
  outside text). A signed line in a "+" chat or a room is still signed, and still doesn't count.

## Telegram, voice and drive

- **Telegram** keeps its anchor: Adam's sender id, which Telegram's servers vouch for. R1 covers
  the HUD only.
- **Voice** (jorah-voice, jorah-phone) is never signed and never counts (ADR 0011: Chat Completions
  run ids).
- **Drive mode** (ADR 0012) is never signed: `deliver(..., viaDrive: true)` skips signing, and a
  line whose wire text differs from what Adam typed is skipped too. Lines Claude Code types keep
  their marker and their cards.

## What it replaces in ADR 0011

ADR 0011 waived the device-id gate and accepted that **any** paired `operator.write` device (the
Control UI in a browser, a stolen device token) types as Adam. Once wired and tested, `typedByOwner`
requires a verified signature for HUD typing instead of trusting the paired-device channel. Those
devices then type as outside text. The waived gate is closed by this ADR, not by the device id; the
device-id re-check after upgrades can stay as a second check.

## Unproven (each one is unknown until tested on the PC's 2026.11.6)

1. Hooks' `ctx.runId` equals `chat.send`'s `idempotencyKey` (10.9: the acked run id is the key).
2. The HUD's paired device may call a plugin Gateway method registered with `operator.write`.
3. The line as sent in `before_prompt_build` equals the HUD's text after NFC (a timestamp envelope
   or Gateway sanitizing would break it; try `sent` and `ownTypedText(sent)`).
4. The side-channel call always finishes before `before_agent_run` (the HUD awaits it before
   `chat.send`, so it should, but a Gateway that runs plugin methods off the socket's order is not
   ruled out).
5. The Keychain allowance across HUD rebuilds.

## Risks

- **Someone at Adam's unlocked Mac** can still type in the HUD as Adam, as with Telegram.
- **Malware running as Adam on the Mac** may read the Keychain item after a prompt, or drive the
  HUD. Out of scope, as in ADR 0011.
- **Guard counter lost** (state file reset): the HUD's counter is at least the time in ms, so old
  lines still fail on time; the counter guard is a second line of defense.
- **Clock skew over 1 minute** between Mac and PC makes every line fail as `future` or `stale`:
  safe side, and the reason says so.

## Undo

Delete the Keychain item (`owner-line-key` under `jorah-hud`): the HUD sends unsigned as before.
Remove the public key from the guard's config (Adam's yes), and the guard falls back to ADR 0011's
rule or to cards, as the wiring session decides. Revert this branch's commit to drop the code.

## For the wiring session

Do not change `owner.js`'s format without changing `OwnerLine.swift` and both test vectors.

1. **Register the method** in `plugins/jorah-guard/index.js`:
   `api.registerGatewayMethod("jorah-guard.owner.line", handler, { scope: "operator.write" })`.
   The handler calls `parseOwnerEntry(params)`; on `{ error }` it answers with an error (the HUD
   shows "refused the signature (<error>)"); on `{ entry }` it stores it by `entry.id` in a bounded
   map (a few hundred entries, about 2 minutes' TTL, **first entry for an id wins, never
   overwritten**) and answers ok. It never logs the signature.
2. **Check in `before_agent_run`**, right after `const sent = takeSent(ctx?.runId)` (around line 660
   today), for `webchat` runs only: take the entry for `ctx.runId` once, then
   `verifyOwnerLine({ text: sent, ...entry, publicKey: parseOwnerKey(settings.ownerLineKey), lastCounter: state.ownerCounter, now: Date.now() })`.
   If it fails with `edited`, try once more with `ownTypedText(sent)` (unproven point 3).
3. **On `owner: true`** store the returned counter in the guard's state file (it must survive a
   Gateway restart), and pass the result into `typedByOwner` in `lib/policy.js` in place of the
   waived anchor. On `owner: false` the line is outside text.
4. **Log and cards:** log the reason code only; show `OWNER_REASONS[reason]` on the card.
5. **Config:** a plugin config key for the public key (e.g. `ownerLineKey`). Adam's yes first.
6. **Test on the PC** with a canary profile first (unproven points 1–4), then live: a typed line
   with no key (unchanged), a typed line with the key (`from: "hud-typed"`, reason `ok`), a drive
   line (marker, cards), a line from the Control UI (outside text).

## Related

ADR 0007 (HUD pairing and approval cards), ADR 0011 (HUD typing as Adam's chat; the waived gate this closes), ADR 0012
(drive mode), `docs/plan/13-autonomy.md` §10.
