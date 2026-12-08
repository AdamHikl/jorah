// jorah-guard v0's decision for one tool call (docs/plan/p5-plan.md 4.1 to 4.3). Pure: it reads
// the session view it is given and returns what to do, plus what to record. The caller applies
// it. Everything not explicitly allowed is blocked; anything the guard can't tell is treated as
// "this chat has read outside text".

import { lstatSync, readlinkSync, realpathSync } from "node:fs";
import { posix } from "node:path";
import { forbidden, linkHygiene, normalise, onSiteAllowlist, urlCores, urlsIn, writtenTokens } from "./urls.js";
import { siteDecision } from "./sites.js";
import { isWrapper, unwrap } from "./wrapper.js";
import { WORK_ROOT, isRoomChat, roomFence, roomFor } from "./rooms.js";
import { refusal } from "./second.js";
import { isObservedPath } from "./lanes.js";
import { canonicalPath, toolPathLike, entryScan, negationCoverage, exempt, fileChanges, HEADING_MAX, isDaily, isHeading, dreamingSource, inboxFile, isInboxDay, lexicalPass, memoryTarget, negated, overlap, parseTag, redactSecrets, capFor, lineHash } from "./memory.js";
import { SLUG as PACK_SLUG } from "./pack-card.js";

// ADR 0019 layer 2: the only branch of Jorah's own repo a marked chat may push, on a card (same pattern as jorah-github's HUD_BRANCH).
const OWN_HUD_BRANCH = /^jorah\/hud-[a-z0-9-]+$/;
const CARD_MAX = 500;
// The Gateway refuses (never cuts) a plugin approval description over 512 code points, counted
// again after it escapes invisible characters (OpenClaw 2026.10.9 and the PC's 2026.11.6:
// PLUGIN_APPROVAL_DESCRIPTION_MAX_LENGTH, exceedsApprovalTextLimit), and the tool call is then
// blocked with no card. 500 leaves room for its secret redaction.

export const PACK_CARD_MAX = 500;
// The longest title the youtube_pack card shows whole beside the longest head (drive mode in a
// marked chat, or voice) and the description cut line; test/pack-card.test.js pins the sum.
export const PACK_TITLE_MAX = 60;
export const PACK_TAKE_SHOWN = 40;
export const PACK_CUT_LINE = "rest of the description is not shown: read description.txt in the pack before you upload";
export const VOICE_CARD_HINT = "Say 'yes, go ahead' or tap here.";

// What a consult agent (matrix.consultAgents) may do: read, search, fetch. Nothing that writes,
// runs a command, reads other chats or starts work.
const CONSULT_CLASSES = new Set(["read", "search", "url"]);
const CONSULT_TOOLS = ["web_search", "x_search", "web_fetch", "browser", "price_compare", "tool_search", "tool_describe", "view_image"];
export const isConsultAgent = (matrix, agentId) => (matrix?.consultAgents ?? []).includes(String(agentId ?? "").toLowerCase());
// An extension of main (matrix.extensionAgents; Adam, 2026-11-25: "deep should act as an extension
// of main, so I want it to be able to access the same files and have the same permissions"). It
// gets main's rules for its own actions, and its session is as clean as the chat that started it:
// clean only when index.js saw the spawn come from Adam's own clean chat (State.markCleanChild),
// otherwise it counts as a chat that has read outside text. Main asks it without a card.
export const isExtensionAgent = (matrix, agentId) => (matrix?.extensionAgents ?? []).includes(String(agentId ?? "").toLowerCase());
// Main asks these without a card, and their finds go up to the chat that asked (issue #13).
export const isHelperAgent = (matrix, agentId) => isConsultAgent(matrix, agentId) || isExtensionAgent(matrix, agentId);
// Who gets main's rules for its own actions (no shell, file-write checks, careful mode): main, an
// extension of main, a project room (lib/rooms.js), and any agent's own :main session, which sandbox
// mode "non-main" leaves unsandboxed (issue #37: until then the guard let every agent but main and
// deep write and use a shell, taking them all to be sandboxed).
const actsAsMain = (matrix, agent, sessionKey, settings) => agent === "main" || isExtensionAgent(matrix, agent)
  || !!roomFor(settings, agent) || (typeof sessionKey === "string" && sessionKey === `agent:${agent}:main`);

export function classify(matrix, tool) {
  for (const cls of ["read", "taintRead", "viewRead", "shapedRead", "search", "url", "fileWrite", "memoryWrite", "skill", "schedule", "spawn", "codingJob",
    "github", "message", "sandboxShell", "acpFollowup", "blocked", "proactiveSend", "localWrite", "ownWordsWrite", "confirmAlways", "cronOnly"]) {
    if ((matrix[cls] ?? []).includes(tool)) return cls;
  }
  return null;
}

// Who is asking, from the hook's context (G-S1, 2026-11-11; P5.4, 2026-11-13; 2026-11-22;
// ADR 0011, 2026-11-26). Adam's own typing is Telegram *with* a sender id, the CLI on the PC (no
// channel, no sender id, which a Chat Completions caller can't produce), or, since Adam's decision
// of 2026-11-26 ("Same as Telegram"), the Mac HUD: a "webchat" turn OpenClaw marks as the owner's,
// sorted by index.js in before_agent_run as run.hud === "typed". That needs a run id the Gateway
// didn't give its HTTP APIs ("chatcmpl_", "resp_": jorah-voice and jorah-phone use Chat
// Completions), no "[Spoken turn." (their marker) and no "[Typed by Claude Code" (HUD drive mode's
// marker, ADR 0012) near the start, and the line as sent, which index.js takes from
// before_prompt_build: OpenClaw 2026.11.6 hands before_agent_run the line with other plugins'
// context before and after it, so a webchat run without that line is never typing. A run index.js
// never saw stays untrusted. Spoken webchat
// turns get voice checks and wording (run.voice or run.hud === "spoken"); drive turns keep every
// card; other webchat turns keep them too (WEBCHAT). Any other channel is not Adam's own chat.
// settings.hudTypingIsAdam === false turns the HUD rule off (cards for all webchat, as before).
// HUD typing counts only in the main agent's own chats (settings.cleanSessionKeys, or a HUD thread
// agent:main:hud:<uuid> since ADR 0021, 2026-12-08: a thread counts exactly like Main; run.sessionKey
// and run.agentId) or in a project room's own chat (agent:<room>:main run by agent <room>,
// settings.rooms, issue #37), where Adam types; OpenClaw's own webchat runs elsewhere (an old
// dashboard chat, a skill review, a child of a thread or a room) don't count. A child session (run.child: a subagent, or a session the guard saw
// spawned) is never typing on any channel: its prompt is a brief another run wrote, and OpenClaw
// copies the parent's owner flag and channel onto it (subagent-spawn, 2026.11.6).
export const HTTP_RUN_ID = /^(chatcmpl|resp)_/;

// A HUD thread (ADR 0021): agent:main:hud:<lower-case RFC 4122 UUID>, anchored, so a child
// (agent:main:hud:<uuid>:subagent:...) never matches.
const HUD_THREAD = /^agent:main:hud:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
export const isHudThreadKey = (key) => typeof key === "string" && HUD_THREAD.test(key);

// Main's own clean chat: one of settings.cleanSessionKeys, or a HUD thread unless
// settings.hudThreads === false, and only when run by agent main.
export function ownMainChat(settings, agentId, sessionKey) {
  if ((agentId ?? "main") !== "main" || typeof sessionKey !== "string") return false;
  const keys = settings?.cleanSessionKeys ?? ["agent:main:main"];
  return keys.includes(sessionKey) || (settings?.hudThreads !== false && isHudThreadKey(sessionKey));
}

// Adam's own chat: main's own chats, or a project room's own key (never through cleanSessionKeys).
function ownChat(settings, agentId, sessionKey) {
  return ownMainChat(settings, agentId, sessionKey) || isRoomChat(settings, agentId, sessionKey);
}

export function typedByOwner(r, run = {}, settings = {}) {
  if (r?.senderIsOwner !== true) return false;
  if (run?.child === true) return false;
  if (r.channel === "telegram") return typeof r.senderId === "string" && r.senderId.length > 0;
  if (r.channel === "webchat") {
    return settings?.hudTypingIsAdam !== false && run?.hud === "typed" && ownChat(settings, run?.agentId, run?.sessionKey);
  }
  return r.channel === undefined && r.senderId === undefined;
}

// A session another run started: an OpenClaw subagent key, or one the guard recorded as spawned.
export function childSession(key, parentOf = () => null) {
  const k = String(key ?? "");
  return /:subagent:/.test(k) || !!parentOf(k);
}

const DRIVE_MARK = "[Typed by Claude Code";
const nearStart = (heads, m) => heads.some((h) => String(h ?? "").slice(0, 200).includes(m));

// HUD drive mode's marker near the start of any head, whatever else the line says. hudKind lets
// "[Spoken turn." win, so a drive line that also carries the spoken marker is "spoken" there; this
// still says drive (2026-12-03, for jorah-github's push card through turnRegistry in index.js).
export const driveMarked = (heads) => nearStart(heads, DRIVE_MARK);

// How before_agent_run sorts a webchat turn (ADR 0011): by the Gateway-set run id, the run's
// trigger and the markers near the start of the raw prompt or of the typed text (a metadata block
// may come first). A run started by a heartbeat, cron job or event ("background") is never typing,
// even when it carries a webchat requester.
export function hudKind(runId, heads, trigger) {
  const near = (m) => nearStart(heads, m);
  if (near("[Spoken turn.")) return "spoken";
  if (near(DRIVE_MARK)) return "drive";
  if (typeof trigger === "string" && trigger !== "user") return "background";
  if (typeof runId !== "string" || runId.length === 0) return "unknown";
  if (HTTP_RUN_ID.test(runId)) return "http";
  return "typed";
}

// Who asked for an agent run, as before_agent_run sees it. OpenClaw 2026.11.6 (live 2026-11-22)
// no longer puts the requester on that hook's context, only on tool hooks: the channel and the
// trigger are on the context, the sender on the event (runBeforeAgentRunGate). This rebuilds the
// same shape from those. A run with no channel stays without a requester (never typing), and a
// run started by a heartbeat, cron job or event gets none either.
export function agentRunRequester(event, ctx) {
  if (ctx?.requester) return ctx.requester;
  if (typeof ctx?.trigger === "string" && ctx.trigger !== "user") return undefined;
  const channel = typeof ctx?.channel === "string" && ctx.channel.length > 0 ? ctx.channel : undefined;
  if (!channel) return undefined;
  const id = [event?.senderId, ctx?.senderId].find((v) => typeof v === "string" && v.length > 0);
  return { channel, ...(id ? { senderId: id } : {}), senderIsOwner: event?.senderIsOwner === true };
}

// A plugin command typed in Adam's paired Mac HUD or Control UI (2026-11-26, ADR 0012). OpenClaw
// counts a command's sender as owner only with operator.admin or commands.ownerAllowFrom, and the
// HUD pairs with operator.read, .write and .approvals, so senderIsOwner is false there. A chat.send
// command carries the client's scopes in gatewayClientScopes (OpenClaw's own device-pair and
// talk-voice commands read the same field). Spoken turns can't get here: jorah-voice and
// jorah-phone put "[Spoken turn." before the words, and OpenClaw runs only messages that start
// with "/". Used only for the safe-direction commands: careful mode on, and /jorah-today.
export function typedInOwnApp(c) {
  if (c?.channel !== "webchat" || c?.isAuthorizedSender !== true) return false;
  const scopes = c?.gatewayClientScopes;
  if (!Array.isArray(scopes) || !scopes.includes("operator.write")) return false;
  return !String(c?.commandBody ?? "").includes("[Spoken turn.");
}

export function speaker(ctx = {}, settings = {}, run = {}) {
  const r = ctx.requester ?? null;
  const webchatRaw = r?.channel === "webchat";
  const voice = r?.channel === "voice" || (webchatRaw && (run?.voice === true || run?.hud === "spoken"));
  const webchat = webchatRaw && !voice;
  const drive = webchat && run?.hud === "drive";
  const owner = r?.senderIsOwner === true;
  const typed = !voice && !drive && typedByOwner(r, { ...run, sessionKey: ctx.sessionKey, agentId: ctx.agentId }, settings);
  const cleanEligible = typed && ownChat(settings, ctx.agentId, ctx.sessionKey);
  return { voice, webchat, drive, owner, cleanEligible, typedByOwner: typed };
}

// Proactive runs (docs/runbooks/proactive.md, spike of 2026-11-15 on OpenClaw 2026.10.9 source):
// before_agent_run's context carries the run's trigger ("user", "heartbeat", "cron", "event", ...)
// and runId, but before_tool_call's carries only runId, so index.js remembers the trigger per run
// and hands it in as run.trigger. Isolated cron runs use agent:<id>:cron:<jobId> and webhook turns
// agent:<id>:hook:..., but a heartbeat runs in agent:main:main like Adam's own chat, so only the
// trigger tells them apart. A main-agent run with no requester and no recorded trigger can't be
// shown to be Adam's, so it counts as proactive too, as does one in a project room (settings.rooms).
// Children of a proactive session inherit it.
const sessionRest = (key) => {
  const k = String(key ?? "");
  const m = /^agent:[^:]+:(.*)$/.exec(k);
  return m ? m[1] : k;
};

export function proactiveRun({ ctx = {}, run = {}, matrix = {}, parentOf = () => null, settings = {} }) {
  const p = matrix.proactive ?? {};
  const triggers = p.triggers ?? ["cron", "heartbeat"];
  const kinds = p.sessionKinds ?? ["cron", "hook", "proactive"];
  const keyed = (key) => kinds.some((kind) => sessionRest(key).startsWith(`${kind}:`));
  if (run.trigger && triggers.includes(run.trigger)) return { proactive: true, why: `a ${run.trigger} run` };
  if (keyed(ctx.sessionKey)) return { proactive: true, why: `a ${sessionRest(ctx.sessionKey).split(":")[0]} session` };
  let parent = parentOf(ctx.sessionKey);
  for (let i = 0; parent && i < 10; i++, parent = parentOf(parent)) {
    if (keyed(parent)) return { proactive: true, why: `started from ${sessionRest(parent).split(":")[0]} session` };
  }
  const mainLike = (ctx.agentId ?? "main") === "main" || !!roomFor(settings, ctx.agentId);
  if (mainLike && !ctx.requester && !run.trigger) return { proactive: true, why: "a run with no requester and no known trigger" };
  return { proactive: false };
}

// R5 lanes (docs/plan/14-lanes.md section 7 step 2): the job kind of a call, which config/lanes.json
// maps to a lane. Unknown: null, so the lane is unknown too. A cron or heartbeat run is proactive
// whatever chat it runs in; deep stays deep-consult until the brief rule is enforced.
const AGENT_JOB = Object.freeze({ deep: "deep-consult", background: "background-shell", "reader-site": "site-read" });
export function agentJobKind(agentId) {
  return typeof agentId === "string" && Object.hasOwn(AGENT_JOB, agentId) ? AGENT_JOB[agentId] : null;
}

export function jobKind({ ctx = {}, run = {}, settings = {}, matrix = {} }) {
  const triggers = matrix.proactive?.triggers ?? ["cron", "heartbeat"];
  if (typeof run.trigger === "string" && triggers.includes(run.trigger)) return "proactive";
  const key = typeof ctx.sessionKey === "string" ? ctx.sessionKey : "";
  if (ACP_SESSION.test(key)) return "coding-job";
  const agent = ctx.agentId ?? "main";
  if (ownMainChat(settings, agent, key)) return "chat";
  if (isRoomChat(settings, agent, key)) return "room-chat";
  return agentJobKind(agent);
}
const ACP_SESSION = /^agent:[a-z0-9_-]+:acp:[a-z0-9_-]+$/i;

// viewRead (review fix 6, 2026-11-22): a tool whose call says, in its `view` argument, whether
// its result may carry text a run, a tool or a web page wrote. Whether a chat is marked has to be
// decided here, before the tool runs: after_tool_call is observation only (handlers run
// concurrently, a failed one is skipped, `result` is optional; OpenClaw docs
// plugins/hooks/tool-policy.md), so a taint set from the result could come after the model has
// read it, or never. So the call itself chooses: no arguments, or exactly { view: "installed" },
// is a read, and the plugin promises that view holds only fields matching its own strict shapes;
// any other argument, or any other value, is a taintRead. viewBackstop below then checks the
// result as a second line, and only ever adds a mark.
export function cleanView(params) {
  const p = params && typeof params === "object" ? params : {};
  const keys = Object.keys(p);
  return keys.every((k) => k === "view") && (p.view === undefined || p.view === "installed");
}

// After a clean-view call: if the result isn't the plugin's clean view (an older plugin that
// ignores `view`, an error, no result), mark the chat anyway. Never removes a mark.
export function viewBackstop({ tool, params, result, error, matrix }) {
  if (classify(matrix, tool) !== "viewRead" || !cleanView(params)) return null;
  const d = result?.details;
  if (error == null && d && typeof d === "object" && (d.view === "installed" || (d.status === "unavailable" && Object.keys(d).length <= 2))) return null;
  return `${tool} (its result wasn't the clean view)`;
}

// shapedRead (2026-11-27, docs/plan/13-autonomy.md 6.3a): the plugin promises a strictly shaped
// result (plugins/jorah-github/shape.js), so the call is decided as a read before it runs. If the
// result doesn't carry the plugin's mark after all (an older plugin, a thrown error, no result),
// mark the chat now. Like viewBackstop, it only ever adds a mark.
export const SHAPED_MARK = "jorah-github/1";
export function shapedBackstop({ tool, result, error, matrix }) {
  if (classify(matrix, tool) !== "shapedRead") return null;
  const d = result?.details;
  if (error == null && d && typeof d === "object" && d.shape === (matrix.shapedReadMark ?? SHAPED_MARK)) return null;
  return `${tool} (its result wasn't the shaped form)`;
}

const isCronSession = (key) => sessionRest(key).startsWith("cron:");

const WEBCHAT = "from the HUD or the web chat, not known to be typed by Adam";
const DRIVE = "typed by Claude Code in HUD drive mode";

// Session state as the policy needs it.
export function sessionState(view, ctx, settings, run = {}, matrix = {}) {
  const who = speaker(ctx, settings, run);
  const recorded = view.taintOf(ctx.sessionKey);
  let source = null;
  if (recorded?.tainted) source = recorded.source;
  else if (isExtensionAgent(matrix, ctx.agentId)) {
    if (!view.cleanChild?.(ctx.sessionKey)) source = `not started from Adam's own clean chat (${ctx.sessionKey ?? "no session key"})`;
  }
  else if (who.voice) source = "asked by voice";
  else if (who.drive) source = DRIVE;
  else if (who.webchat && !who.typedByOwner) source = WEBCHAT;
  else if (!who.cleanEligible) source = ctx.sessionKey ? `not Adam's own chat (${ctx.sessionKey})` : "no session key";
  return { ...who, tainted: source !== null, source };
}

const WORD_RE = /[\p{L}\p{N}]{3,}/gu;
const STOP = new Set(["the", "and", "that", "this", "with", "for", "you", "are", "was", "his", "her", "its", "from",
  "have", "has", "not", "but", "all", "any", "can", "will", "remember", "adam", "adam's", "save", "note"]);

// Does the text to be saved come from Adam's own message? At least 80% of its words must be in
// his words, and it may not be much longer than them (p5-plan 4.2, D2).
// English, Slovak and Czech (memory contract R2a, 2026-11-30).
// Memory fix 2 (D3, D4): "note that" asks only at the start of a message ("Kindly note that ..." in
// a pasted email doesn't), and in a long message (over 300 characters, maybe a paste) the ask
// counts only in its first 120 characters, where Adam's own lead-in would be.
const ASKED = /\b(remember|save|note (this|it) down|note down|make a note|write (this|that|it) down|keep in mind|don't forget|do not forget)|(zapam[aä]t(aj|uj)|ulo[zž]|nezabudni|nezapome[nň]|pozna[cč]|poznamenaj|poznamenej)/iu;
const ASKED_LEAD = /^\s*(please\s+)?note (this|that)\b/i;
export const LONG_MESSAGE = 300;
export function asked(message) {
  const t = String(message ?? "");
  return ASKED.test(t.length > LONG_MESSAGE ? t.slice(0, 120) : t) || ASKED_LEAD.test(t);
}

const ownWords = (t) => String(t ?? "").toLowerCase().match(WORD_RE)?.filter((w) => !STOP.has(w)) ?? [];

export function coveredByWords(content, words) {
  if (!asked(words)) return false;
  // A "not" dropped, added or moved to another clause turns his words around (memory fix 2,
  // U1-U3; final round X11): each clause counts only against his clauses that agree with it.
  const { hit, total } = negationCoverage(content, [String(words ?? "")], ownWords);
  if (total === 0) return false;
  return hit / total >= 0.8 && String(content).length <= 3 * String(words).length + 40;
}

// Does every sentence of the text come from one of Adam's own typed messages in this chat (Adam,
// 2026-11-25: "can't we make a system that decides")? Only messages that asked to remember
// something, or are short (300 characters or fewer), count: a long one may be a pasted email or
// page. Each sentence needs 80% of its words in one such message, and every number, address, path
// or dotted name must appear in his messages as typed (dates excepted): those are what carry data.
const TOKEN_RE = /[\p{L}\p{N}][\p{L}\p{N}._@\/:+-]*[\p{L}\p{N}]|\p{N}/gu;
const EXACT = /[\p{N}@\/:]|\p{L}\.\p{L}/u;
const DATE = /^\d{4}-\d{2}-\d{2}$/;

export function ownChatWords(content, messages) {
  const text = String(content ?? "");
  if (text.trim().length === 0 || text.length > 600) return false;
  const own = (Array.isArray(messages) ? messages : []).map(String).filter((m) => m.length <= LONG_MESSAGE || asked(m));
  if (own.length === 0) return false;
  const typed = new Set(own.join("\n").toLowerCase().match(TOKEN_RE) ?? []);
  for (const t of text.match(TOKEN_RE) ?? []) {
    if (EXACT.test(t) && !DATE.test(t) && !typed.has(t.toLowerCase())) return false;
  }
  const vocab = own.map((m) => ({ len: m.length, text: m }));
  let any = false;
  for (const s of text.split(/[.!?;]+(?=\s|$)|\n+/).map((x) => x.trim()).filter(Boolean)) {
    const words = s.replace(/\b\d{4}-\d{2}-\d{2}\b/g, " ").toLowerCase().match(WORD_RE)?.filter((w) => !STOP.has(w)) ?? [];
    if (words.length === 0) continue;
    any = true;
    // A "not" dropped, added or moved to another clause turns his words around (final round X11).
    const dated = s.replace(/\b\d{4}-\d{2}-\d{2}\b/g, " ");
    const from = vocab.some((m) => {
      if (s.length > 3 * m.len + 40) return false;
      const { hit, total } = negationCoverage(dated, [m.text], ownWords);
      return total > 0 && hit / total >= 0.8;
    });
    if (!from) return false;
  }
  return any;
}

function textOf(value) {
  if (typeof value === "string") return value;
  try { return JSON.stringify(value ?? ""); } catch { return ""; }
}

// All the text a search call would send out: every string in its arguments, at any depth, joined
// by single spaces. Numbers and booleans (count, freshness flags) carry no free text and don't count.
export function searchText(value) {
  const out = [];
  const walk = (v, depth) => {
    if (depth > 6) { out.push(textOf(v)); return; }
    if (typeof v === "string") out.push(v);
    else if (Array.isArray(v)) v.forEach((x) => walk(x, depth + 1));
    else if (v && typeof v === "object") Object.values(v).forEach((x) => walk(x, depth + 1));
  };
  walk(value, 0);
  return out.join(" ");
}

function short(text, n) {
  const t = String(text ?? "").replace(/\s+/g, " ").trim();
  return t.length > n ? `${t.slice(0, n - 1)}…` : t;
}

// Every card opens with what happens if Adam allows it, in plain words (Adam, 2026-12-06: "a short
// description of what it needs the card for and what it wants to do so that I can decide based on
// something"), then why it asks him (why(state) or a class's own reason), then the exact fields.
// The plain lines come first, so the CARD_MAX cut only ever trims the fields at the end.
function card(title, lines, { voice = false, severity = "warning", max = CARD_MAX, what = "" } = {}) {
  const head = what ? [`If you allow: ${what}`] : [];
  const all = voice ? [VOICE_CARD_HINT, ...head, ...lines] : [...head, ...lines];
  let description = all.filter(Boolean).join("\n");
  if (description.length > max) description = `${description.slice(0, max - 1)}…`;
  return { verdict: "confirm", title: short(title, 78), description, severity };
}

export function cardSeverity(cls, params = {}) {
  if (cls === "github" || cls === "message") return "critical";
  if (cls === "schedule") {
    const job = params?.job ?? params;
    const prompt = textOf(job?.message ?? job?.prompt ?? job?.task ?? job?.payload ?? job);
    return (!isOneOff(params) || jobFetches(job, prompt)) ? "critical" : "warning";
  }
  return "warning";
}

const cardTitle = (matrix, tool) => matrix.cardTitles?.[tool] ?? `Jorah wants to use ${tool}`;

// The exact arguments, one line each, in a fixed order: what Adam approves is what runs.
function paramLines(params = {}) {
  return Object.keys(params).sort().map((k) => `${short(k, 20)}: ${short(textOf(params[k]), 160)}`);
}

const cpLen = (s) => { let n = 0; for (const _ of s) n++; return n; };
const clip = (s, n) => { const cps = Array.from(s); return cps.length > n ? `${cps.slice(0, n - 1).join("")}…` : s; };
// What the Gateway shows as a line break is drawn as " / ", so no text can start a line of its
// own (a forged "pack step:" line). The blanks it would escape as \u{..} become a space or "?":
// the count here is then the count it makes.
const packShow = (s) => String(s).replace(/\r\n?|[\n\u0085\u2028\u2029]/g, " / ")
  .replace(/[\u00A0\u1680\u2000-\u200A\u202F\u205F\u3000]/g, " ").replace(/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}\u115F\u1160\u3164\uFFA0]/gu, "?");

// The youtube_pack card's lines from lib/pack-card.js's read of steps/pack.json (director
// contract 6), or "unreadable", never invented. In this order, all within PACK_CARD_MAX with the
// lines before it (head): the pack step's hash, the three titles whole (a step whose titles can't
// be shown whole is refused, never cut), the tag count, then as much of the description as fits.
// A cut description is acceptable because Adam uploads by hand from the pack, where the last line
// sends him to read description.txt first.
export function packLines(pack, head = []) {
  if (!pack || typeof pack.sha256 !== "string" || !Array.isArray(pack.titles) || !Array.isArray(pack.tags) || typeof pack.description !== "string") {
    return { sha256: null, lines: ["pack step: unreadable"] };
  }
  // Each title as the plugin counts it and pack.py writes it: runs of whitespace (JS \s) collapsed
  // to one space, then trimmed. The card shows that form.
  const titles = pack.titles.map((t) => packShow(typeof t === "string" ? t.replace(/\s+/g, " ").trim() : t));
  const refuse = { sha256: pack.sha256, block: `youtube_pack refused: the pack step needs exactly 3 titles of at most ${PACK_TITLE_MAX} characters, so the card shows them whole. Ask the director to fix steps/pack.json.` };
  if (titles.length !== 3 || titles.some((t) => typeof t !== "string" || cpLen(t) > PACK_TITLE_MAX)) return refuse;
  const desc = Array.from(pack.description);
  const top = [`pack step: ${pack.sha256.slice(0, 12)}`, ...titles.map((t, i) => `title ${i + 1}: ${t}`),
    `tags: ${pack.tags.length}`, `description (${desc.length} chars):`];
  const size = (lines) => cpLen([...head, ...lines].filter(Boolean).join("\n"));
  const whole = [...top, packShow(pack.description)];
  if (size(whole) <= PACK_CARD_MAX) return { sha256: pack.sha256, lines: whole };
  const cut = (n) => [...top, packShow(desc.slice(0, n).join("")), PACK_CUT_LINE];
  let lo = 0;
  for (let hi = desc.length - 1; lo < hi;) {
    const mid = (lo + hi + 1) >> 1;
    if (size(cut(mid)) <= PACK_CARD_MAX) lo = mid; else hi = mid - 1;
  }
  return size(cut(lo)) <= PACK_CARD_MAX ? { sha256: pack.sha256, lines: cut(lo) } : refuse;
}

// The youtube_pack card's head, short enough for three whole titles (PACK_TITLE_MAX): the slug goes
// in the card's title; a take is cut after PACK_TAKE_SHOWN, which is safe because the pack step
// whose hash the card shows names its slug and take, and youtube_pack refuses any other.
const packWhy = (s) => (s.voice ? "Asked by voice: confirm only if this was you."
  : s.drive ? "Typed by Claude Code in drive mode: only Adam allows." + (s.source && s.source !== DRIVE ? " The chat has also read outside text." : "")
  : s.source === WEBCHAT ? "From the HUD or web chat, not known to be Adam's typing."
    : `This chat has read outside text (${clip(packShow(s.source ?? ""), 30)}).`);

// A drive turn says so even in a chat that has read outside text (fix of 2026-11-27): the card
// used to name only the outside text, so Adam couldn't tell Claude Code had typed the line.
const why = (s) => (s.voice ? "Asked by voice: confirm only if this was you."
  : s.drive ? "Typed by Claude Code in HUD drive mode, not by Adam: only Adam allows, in the HUD or Telegram."
    + (s.source && s.source !== DRIVE ? ` This chat has also read outside text (${short(s.source, 80)}).` : "")
  : s.source === WEBCHAT ? "From the HUD or the web chat, but not known to be Adam's typing: confirm only if this was you."
    : `This chat has read outside text (${short(s.source, 80)}), so this may come from that text, not from you.`);

// What each tool with its own card title does, in plain words (card()'s "If you allow:" line).
// test/card-text.test.js checks every localWrite, ownWordsWrite and confirmAlways tool has one.
export const CARD_WHAT = {
  loop_propose: "Jorah notes this open loop and reminds you of it later.",
  loop_done: "Jorah marks this open loop done and stops following it.",
  loop_drop: "Jorah drops this open loop and stops following it.",
  project_answer: "Jorah records this as your answer; the project acts on it at its next run.",
  project_note: "Jorah passes these words to the project; it acts on them at its next run.",
  project_task_result: "Jorah records this as what you sent back; the project uses it at its next run.",
  project_run_now: "the project starts a run now instead of at its next scheduled time.",
  project_resume: "the paused project starts running on its schedule again.",
  project_start: "Jorah creates this project from your words; it then runs on its own within its limits.",
  project_set_limits: "the project's run limits change to the values below.",
  project_connect: "the project is linked to this GitHub repo, so its jobs work on that code.",
  project_set_level: "the project's trust level changes, and with it what the project may do without asking you.",
  project_set_capabilities: "the project's web or bench access changes as shown below.",
  supply_save: "Jorah saves this to your supplies record.",
  supply_forget: "this supplies record goes to the trash (it can be restored from there).",
  supply_restore: "this supplies record comes back from the trash.",
  hud_settings_set: "your HUD's look changes as shown below. You can change it back.",
  proactive_resume: "Jorah starts telling you about this on its own again.",
  toolbox_install: "Jorah installs this tool in its toolbox. The tool runs offline and can only read.",
  toolbox_remove: "Jorah removes this tool from its toolbox.",
  youtube_pack: "Jorah builds the upload files. Nothing is uploaded: you upload by hand.",
};
const whatOf = (tool) => CARD_WHAT[tool] ?? `${tool} runs with exactly the values below.`;
const MEMORY_WHAT = "this is saved to Jorah's memory, which shapes later chats. It can be removed later.";

// Paths an edit or patch touches, as the call names them.
export function rawTargetPaths(tool, params = {}, derived) {
  const out = new Set();
  for (const k of ["path", "file_path", "filePath", "file", "target"]) if (typeof params[k] === "string") out.add(params[k]);
  if (Array.isArray(derived)) for (const p of derived) if (typeof p === "string") out.add(p);
  if (tool === "apply_patch") {
    const text = textOf(params.patch ?? params.input ?? params);
    for (const m of text.matchAll(/\*\*\* (?:Add|Update|Delete) File: ([^\n\\"]+)/g)) out.add(m[1].trim());
    for (const m of text.matchAll(/\*\*\* Move to: ([^\n\\"]+)/g)) out.add(m[1].trim());
  }
  return [...out];
}

// The same, relative to the workspace when possible.
export function targetPaths(tool, params = {}, derived, workspace) {
  // Absolute and relative paths both resolve against the workspace first, so ".." can't hide a
  // file ("/home/jorah/workspace/../workspace/SOUL.md" is SOUL.md). Outside it: absolute.
  return rawTargetPaths(tool, params, derived).map((p) => canonicalPath(p, workspace));
}

function fileKind(rel, matrix) {
  const match = (list) => (list ?? []).some((f) => (f.endsWith("/") ? rel.startsWith(f) || rel.includes(`/${f}`) : rel === f || rel.endsWith(`/${f}`)));
  if (match(matrix.rulesFiles)) return "rules";
  if (match(matrix.memoryFiles)) return "memory";
  return "other";
}

// The text an edit would add: new text of edits, the content of a write, the + lines of a patch.
export function addedText(tool, params = {}) {
  if (tool === "edit") {
    const edits = Array.isArray(params.edits) ? params.edits : [params];
    return edits.map((e) => e?.newText ?? e?.new_string ?? e?.newString ?? e?.replacement ?? "").join("\n");
  }
  if (tool === "write") return textOf(params.content ?? params.text ?? "");
  if (tool === "apply_patch") {
    return textOf(params.patch ?? params.input ?? "").split("\n").filter((l) => l.startsWith("+") && !l.startsWith("+++")).map((l) => l.slice(1)).join("\n");
  }
  return textOf(params.content ?? params.text ?? params.body ?? params.lesson ?? params.instructions ?? params);
}

// A job that only shows Adam a fixed text when it fires (a reminder: systemEvent text), with no
// agent turn and no tools. The plain word "search" in its text fetches nothing (memory contract,
// bug fix 2); a job with an agentTurn payload keeps the word rule.
const FETCH_WORDS = /\b(fetch|browse|web|search|http)/i;
export function textOnlyJob(job) {
  const p = job?.payload;
  if (!p || typeof p !== "object" || p.kind !== "systemEvent" || typeof p.text !== "string") return false;
  if (/agentTurn/i.test(textOf(job))) return false;
  for (const k of ["message", "prompt", "task", "tools", "agentId"]) if (job[k] !== undefined || p[k] !== undefined) return false;
  // Memory fix 2 (R4): a reminder shows Adam a text in his own chat and goes nowhere else: no
  // delivery, no recipient or channel anywhere in the job, and the main session or none named.
  if (job.delivery !== undefined || hasKeyDeep(job, ROUTE_KEYS)) return false;
  if (job.sessionTarget !== undefined && job.sessionTarget !== "main") return false;
  return true;
}
const ROUTE_KEYS = new Set(["delivery", "to", "channel", "target", "sessionKey", "recipient", "recipients", "chatId", "accountId"]);
function hasKeyDeep(v, keys, depth = 0) {
  if (!v || typeof v !== "object" || depth > 8) return false;
  for (const [k, x] of Object.entries(v)) if (keys.has(k) || hasKeyDeep(x, keys, depth + 1)) return true;
  return false;
}
function jobFetches(job, prompt) {
  return urlsIn(job).length > 0 || (!textOnlyJob(job) && FETCH_WORDS.test(prompt));
}
// The reminder plugin's own words around Adam's (plugins/jorah-errands/lib/reminder.js).
export function reminderWords(text) {
  return String(text ?? "").replace(/^Reminder Adam asked for, due now:\s*/i, "").replace(/\s*Tell him now, even in quiet hours: he chose this time\.?\s*$/i, "").trim();
}

function isOneOff(params) {
  const job = params?.job ?? params;
  const kind = job?.schedule?.kind ?? job?.kind;
  return kind === "at" || kind === "once" || typeof job?.at === "string" || typeof job?.runAt === "string";
}

// Check every URL in a value: never a local or private address; in a session that has read
// outside text, only URLs seen before or on Adam's site list.
// URL-like parameters without a scheme ("attacker.example/x") are checked as https URLs.
export function urlParams(value) {
  const out = [];
  if (value && typeof value === "object") {
    for (const k of ["url", "targetUrl", "href", "uri", "link"]) {
      const v = value[k];
      if (typeof v === "string" && v.trim() && !/^[a-z][a-z0-9+.-]*:/i.test(v.trim())) out.push(`https://${v.trim().replace(/^\/+/, "")}`);
    }
    for (const v of Object.values(value)) if (v && typeof v === "object") out.push(...urlParams(v));
  }
  return out;
}

// A fetch never sends the fragment, so web_fetch compares without it; the browser and anything
// else compare with it, because a page's own script can read it. Links Adam typed skip the
// hygiene rule (he chose them); everything else in a chat with outside text must pass it.
export function checkUrls(value, state, view, sessionKey, matrix, tool = "") {
  for (const raw of [...urlsIn(value), ...urlParams(value)]) {
    const bad = forbidden(raw);
    if (bad) return `${short(raw, 60)}: ${bad}`;
    if (!state.tainted) continue;
    const n = normalise(raw, { keepHash: tool !== "web_fetch" });
    if (!n) return `${short(raw, 60)}: not a valid URL`;
    const seen = view.hasSeen(sessionKey, n);
    if (!view.typedSeen?.(sessionKey, n)) {
      // A link an outside reader returned (and the model didn't write, resultSeeds) may be longer:
      // search-result shop links carry query parameters (issue #15). The credential checks stay.
      const maxChars = seen ? (matrix.urlSeenMaxChars ?? 1000) : (matrix.urlMaxChars ?? 250);
      const dirty = linkHygiene(raw, { maxChars, credentialParams: matrix.urlCredentialParams });
      if (dirty) return `${short(raw, 60)}: ${dirty}, and this chat has read outside text`;
    }
    if (seen || onSiteAllowlist(n, matrix.siteAllowlist)) continue;
    return `${short(raw, 60)} wasn't in your message or an earlier result, and this chat has read outside text`;
  }
  return null;
}

// Which tools' results may add seen URLs (G-S2, narrowed 2026-11-19 after the laundering
// finding): only outside readers named in the matrix's urlSources, through the search wrapper
// too. read, write, memory, sessions, exec, cards and unknown tools never do, because the model
// can put any text there. Even from an outside reader, a URL contained in the model's own words
// (this call's arguments, or anything it wrote in this chat after outside text, see
// state.wrote) is not seen: tools and pages echo what they are sent.
export function seedTool(matrix, tool, params = {}) {
  let name = tool;
  if (isWrapper(tool)) {
    const w = unwrap(params);
    if (w.malformed) return null;
    name = w.inner;
  }
  return (matrix?.urlSources ?? []).includes(name) ? name : null;
}

export function resultSeeds({ tool, params = {}, result, matrix, wrote = () => false }) {
  if (!seedTool(matrix, tool, params)) return [];
  const own = writtenTokens(params);
  const out = [];
  for (const raw of urlsIn(result)) {
    const n = normalise(raw, { keepHash: true });
    if (!n) continue;
    const cores = [...urlCores(raw), ...urlCores(n)];
    if (own.some((t) => cores.some((c) => t.includes(c)))) continue;
    if (wrote(cores)) continue;
    out.push(raw);
  }
  return out;
}

/**
 * @returns {{ verdict: "allow"|"block"|"confirm", reason?: string, title?: string, description?: string,
 *             taint?: string, readRepo?: string }}
 */
export const MAX_IMAGES_PER_CALL = 5;

// The pictures a view_image call names: its `path` and the distinct strings in `paths`, as
// OpenClaw's image tool reads them (2026.11.6, src/agents/tools/image-tool.ts).
export function imagePaths(params) {
  const all = [
    ...(typeof params?.path === "string" ? [params.path] : []),
    ...(Array.isArray(params?.paths) ? params.paths.filter((p) => typeof p === "string") : []),
  ];
  return [...new Set(all.map((p) => p.trim()).filter(Boolean))];
}
export const imageCount = (params) => imagePaths(params).length;

const hasScheme = (p) => /^[a-z][a-z0-9+.-]*:/i.test(p);

// Where Adam's pictures are (2026-11-25): OpenClaw's attachment store, the workspace's copy of
// it, and the pictures Jorah kept (picture_save). matrix.consultPictureRoots overrides it.
const CONSULT_PICTURE_ROOTS = ["/home/jorah/.openclaw-jorah/media/inbound", "/home/jorah/workspace/media/inbound", "/home/jorah/workspace/files/pictures"];
const PICTURE_EXT = /\.(jpe?g|png|webp|gif|heic|heif)$/i;

// A consult agent's view_image (Adam's yes, 2026-11-25, so deep can study the photos he sends):
// local picture files in those folders, by absolute path, never a URL. deep reads the web, so a
// page could ask it to fetch an address with Adam's data in it, or to open another file on the PC.
export function consultPictureProblem(paths, roots = CONSULT_PICTURE_ROOTS) {
  for (const p of paths) {
    if (hasScheme(p)) return `${short(p, 60)}: deep looks only at picture files on the PC, never a web address`;
    const n = posix.normalize(p);
    if (!p.startsWith("/") || p.includes("\0") || n !== p.replace(/\/+$/, "")) return `${short(p, 60)}: not a plain absolute path`;
    if (!roots.some((r) => n.startsWith(`${r.replace(/\/+$/, "")}/`))) return `${short(p, 60)}: deep looks only at the pictures Adam sent (${roots.join(", ")})`;
    if (!PICTURE_EXT.test(n)) return `${short(p, 60)}: not a picture file (jpg, png, webp, gif, heic)`;
    // A link inside those folders mustn't lead out of them. A file that isn't there fails in the tool.
    const real = realOrNull(n);
    if (real && !roots.some((r) => real.startsWith(`${realOrNull(r) ?? r}/`))) return `${short(p, 60)}: leads out of Adam's picture folders`;
  }
  return null;
}
function realOrNull(p) {
  try { return realpathSync(p); } catch { return null; }
}

// Memory fix 2 (E12, E14): where a path really lands, following every symlink on the way, also a
// dangling one, and ".." after a link as the kernel does. The part that doesn't exist yet is kept
// as named. null when it can't be told.
export function resolveReal(path, hops = 0) {
  if (hops > 40) return null;
  const parts = String(path ?? "").split("/").filter((x) => x && x !== ".");
  if (!String(path ?? "").startsWith("/")) return null;
  let cur = "/";
  for (let i = 0; i < parts.length; i++) {
    if (parts[i] === "..") { cur = posix.dirname(cur); continue; }
    const next = posix.join(cur, parts[i]);
    let st;
    try { st = lstatSync(next); } catch (e) {
      if (e?.code !== "ENOENT" && e?.code !== "ENOTDIR") return null;
      const rest = parts.slice(i + 1);
      // Nothing more exists: ".." in what is left is plain text again.
      return posix.normalize(posix.join(next, ...rest));
    }
    if (st.isSymbolicLink()) {
      let t;
      try { t = readlinkSync(next); } catch { return null; }
      const r = resolveReal(t.startsWith("/") ? t : `${cur}/${t}`, hops + 1);
      if (r === null) return null;
      cur = r;
    } else cur = next;
  }
  return cur;
}

// The paths of a file call that really land elsewhere than they read: [{ rel, realRel, abs }] for
// one landing on another file of a workspace, [{ rel, escaped: real }] for one leading out of every
// workspace. Only paths named inside the workspace are followed, and only when it exists here.
export function realTargets(tool, params, derived, ws, settings = {}) {
  const norm = (w) => posix.normalize(w).replace(/\/+$/, "");
  const wsN = typeof ws === "string" && ws ? norm(ws) : null;
  const wsReal = wsN ? realOrNull(wsN) : null;
  if (!wsN || !wsReal) return [];
  const real = typeof settings.realPath === "function" ? settings.realPath : resolveReal;
  const roots = [ws, settings.workspace, ...[...(settings.rooms?.values?.() ?? [])].map((r) => r?.workspace)]
    .filter((w) => typeof w === "string" && w).map((w) => realOrNull(norm(w))).filter(Boolean);
  const out = [];
  for (const p of rawTargetPaths(tool, params, derived)) {
    const rel = canonicalPath(p, ws);
    if (rel.startsWith("/") || rel === ".") continue;
    // The raw spelling (as OpenClaw normalizes it), so ".." after a link resolves the way the
    // kernel does.
    let s = toolPathLike(p);
    if (s === null) { out.push({ rel, escaped: "unresolvable" }); continue; }
    if (s.startsWith("~/")) s = `/home/jorah/${s.slice(2)}`;
    const r = real(s.startsWith("/") ? s : `${wsN}/${s}`);
    // Final round (X23): a link loop or a link that can't be read is unknown, and unknown is
    // never allowed alone.
    if (!r) { out.push({ rel, escaped: "unresolvable" }); continue; }
    if (r.startsWith(`${wsReal}/`)) {
      const realRel = r.slice(wsReal.length + 1);
      if (realRel !== rel) out.push({ rel, realRel, abs: posix.join(wsN, realRel) });
    } else if (r === wsReal || !roots.some((x) => r.startsWith(`${x}/`))) {
      out.push({ rel, escaped: r });
    } else {
      out.push({ rel, realRel: r, abs: r });
    }
  }
  return out;
}

// Careful mode (docs/plan/13-autonomy.md 6.6): while Adam's /jorah-careful is on, every write the
// guard would let main or deep make alone becomes a card. Reading, searching and asking deep stay
// free; blocks and cards stay as they are. view.careful() returns the ISO time it ends, or null.
const CAREFUL_CLASSES = new Set(["fileWrite", "memoryWrite", "skill", "schedule", "localWrite", "ownWordsWrite", "spawn", "codingJob", "acpFollowup"]);

// "Thu 14:05" in Adam's time zone; the raw value if it isn't a date.
export function localTime(iso, timeZone = "Europe/Bratislava") {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString("en-GB", { timeZone, weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false });
}

// The second check (lib/second.js, docs/plan/13-autonomy.md 6.3a): a card that only outside text
// caused may be checked by a separate model before Adam sees it. Only a chat-tainted card from
// Adam's own typed turn is marked; index.js decides the rest (lib/second.js eligible()).
// agentmemory is gone (memory contract, 2026-11-30): no memory tool goes to the check by default.
const SECOND_TOOL_DEFAULTS = { memoryTools: [], records: ["supply_save", "project_answer", "project_task_result"] };
const secondTools = (matrix, which) => {
  const v = matrix?.secondCheck?.[which];
  return Array.isArray(v) ? v : SECOND_TOOL_DEFAULTS[which];
};
// Follow-ups to a coding job this chat started (Adam, 2026-12-02: "Make (a)": Jorah asked for a
// card each time it sent something to its own Claude Code job). Only an ACP job whose spawn this
// same chat made in its current session (state.ownAcpChild, recorded from the spawn's result), named
// by its exact session key: never main, a room, deep, another chat's job or a native child, and no
// label or agentId lookup. The same checks as starting a job: the URL rule, a card with the second
// check after outside text, a card in a scheduled or background run and past the hourly brake.
const FOLLOWUP_KEYS = new Set(["sessionKey", "message", "timeoutSeconds", "mode"]);
const FOLLOWUP_MODES = new Set(["followup", "steer"]);
const ACP_KEY = /^agent:[a-z0-9_-]+:acp:[a-z0-9_-]+$/i;
function acpFollowup({ tool, params, state, view, key, matrix, cardOpts, ctx, run, settings }) {
  const cfg = matrix.acpFollowups;
  if (!cfg || typeof cfg !== "object" || cfg.enabled !== true) return { verdict: "block", reason: `${tool} is not allowed` };
  const no = (why) => ({ verdict: "block", reason: `${tool} goes only to a coding job this chat started${why ? ` (${why})` : ""}. Start a new job instead.` });
  const extra = Object.keys(params).filter((k) => !FOLLOWUP_KEYS.has(k));
  if (extra.length > 0) return no(`it can't take ${short(extra.join(", "), 40)}`);
  if (params.mode !== undefined && !FOLLOWUP_MODES.has(params.mode)) return no(`mode ${short(String(params.mode), 20)}`);
  const t = params.timeoutSeconds;
  if (t !== undefined && !(typeof t === "number" && Number.isFinite(t) && t >= 0 && t <= 3600)) return no("timeoutSeconds must be 0 to 3600");
  const target = params.sessionKey;
  if (typeof target !== "string" || !ACP_KEY.test(target)) return no("not a coding job's session key");
  const job = view.ownAcpChild?.(target, key) ?? null;
  if (!job) return no("not one this chat started in this session");
  const text = params.message;
  if (typeof text !== "string" || text.trim().length === 0) return { verdict: "block", reason: "Follow-up refused: no message." };
  if (text.length > (cfg.maxChars ?? 8000)) return { verdict: "block", reason: "Follow-up refused: the message is too long." };
  const bad = checkUrls(text, state, view, key, matrix);
  if (bad) return { verdict: "block", reason: `Follow-up refused: ${bad}.` };
  const pro = proactiveRun({ ctx, run, matrix, parentOf: (k) => view.parentOf?.(k) ?? null, settings });
  const limit = cfg.perHourWithoutConfirm ?? 10;
  const over = (view.countAcpFollowups?.(key) ?? Infinity) > limit;
  if (!state.tainted && !over && !pro.proactive) return { verdict: "allow", taint: "worker result" };
  const c = {
    ...card("Jorah wants to send a follow-up to its coding job", [
      over ? `More than ${limit} follow-ups this hour, the limit without asking you.` : "",
      pro.proactive ? `This is ${pro.why}, so it asks you.` : "",
      state.tainted ? why(state) : "",
      `Who: Claude Code in ${short(job.cwd ?? "?", 60)}`,
      `Message: ${short(text, 300)}`,
    ], { ...cardOpts, what: "this message goes to the Claude Code job already running there, which acts on it and can change files in its folder." }),
    taint: "worker result",
  };
  // The hourly brake and scheduled runs keep the card; after outside text the second check may pass it.
  return over || pro.proactive ? c : withSecond(c, state, "coding job", { Folder: job.cwd, Agent: "claude", Brief: text }, text, job.cwd);
}

function withSecond(c, state, kind, fields, text, cwd) {
  if (!state.tainted || !state.cleanEligible || state.voice || state.drive) return c;
  return { ...c, second: { kind, fields, text, cwd } };
}

// Card friction (memory contract, 2026-11-30): for these cards the second check runs in SHADOW
// mode by default: index.js shows the card at once and logs { kind: "shadow", wouldPass }. A
// matrix flag per kind (secondCheck.shadow.<name>: false) turns it into the enforcing check above
// with no code change (secondCheck.modes.<name> overrides it, see secondMode). needTaint: false for
// a card that shows even in a clean chat.
export const SHADOW_KINDS = ["project_note", "loop_done", "loop_drop", "loop_propose", "project_set_limits", "memory"];
export const shadowMode = (matrix, name) => matrix?.secondCheck?.shadow?.[name] !== false;
function withFriction(c, state, matrix, name, kind, fields, text, { needTaint = true } = {}) {
  if (!state.cleanEligible || state.voice || state.drive || (needTaint && !state.tainted)) return c;
  return secondMode(matrix, name) === "shadow" ? { ...c, second: { kind, fields, text, shadow: name } } : { ...c, second: { kind, fields, text } };
}

// ---- R2 and R8 (docs/plan/13-autonomy.md 10.2): where an action sits ---------------------------

// The four cells of R2's two-by-two. "second-then-free": the second check runs, then free or a card.
// "undoable-else-card": R7 makes it undoable first; until then it is a card.
export const PLACES = Object.freeze({ FREE: "free", SECOND: "second-then-free", UNDOABLE: "undoable-else-card", CARD: "card" });

// R8: what keeps a card whatever the two-by-two says. The keys are what COVER's `always` names.
export const ALWAYS_CARD = Object.freeze({
  "public-no-undo": "anything public that can't be undone",
  merge: "a merge to a default branch",
  message: "a message to a person",
  money: "money",
  install: "an install that downloads and runs code",
  rules: "Jorah's own rules files",
  schedule: "a schedule",
  "failed-check": "a private push that failed one of R3's checks",
});

// R2 as a pure function. reach: "adam" (only Jorah or Adam can read the result) or "others".
// undo: true or false (can Jorah undo it). always: an R8 key (any truthy value counts). Anything
// else, including an unknown reach or undo, is a card: a missing fact never frees an action.
export function placeAction({ reach, undo, always } = {}) {
  if (always !== undefined && always !== null && always !== false) return PLACES.CARD;
  if ((reach !== "adam" && reach !== "others") || (undo !== true && undo !== false)) return PLACES.CARD;
  if (reach === "adam") return undo ? PLACES.FREE : PLACES.UNDOABLE;
  return undo ? PLACES.SECOND : PLACES.CARD;
}

// May this placement ever let the second check stand in for Adam (enforced mode)?
export const enforceable = (spec) => {
  const p = placeAction(spec ?? {});
  return p === PLACES.FREE || p === PLACES.SECOND;
};

// ---- R6: the second check before more cards ---------------------------------------------------

// Every card kind the wider second check knows (2026-12-02). A kind with neither `always` nor
// `keep` is covered: its card carries the check, in shadow mode unless secondCheck.modes names it
// "enforced" and its placement allows that. `always` is an R8 reason and `keep` another reason the
// card stays: those never go to the second check, and checkSecondConfig() refuses a mode for them.
// reach/undo of null mean unknown (so a card). The kinds that ran before this table (coding job,
// background job, the six SHADOW_KINDS, records, adam-said lines) keep their own switches.
export const COVER = Object.freeze({
  // A job for an agent that isn't a consult helper, Claude Code or the background agent (today:
  // deep). Its answer comes back to this chat; its own writes and sends get their own cards; it can
  // be stopped.
  job: { kind: "job", reach: "adam", undo: true },
  // A new local project at level 0 (runs only on request). No tool removes a project: undo unknown.
  project_start: { kind: "new project", reach: "adam", undo: null },
  // Files in the outbox for Adam's hand upload: nothing leaves the machine. Whether a pack
  // overwrites an earlier one is unknown here, so undo is unknown.
  youtube_pack: { kind: "upload pack", reach: "adam", undo: null },
  // Deletes a supply record. R7 (2026-12-02): with jorah-errands' trashDays set the record goes to a
  // trash first and supply_restore brings it back. The guard can't see that setting, so it counts
  // the delete as undoable only when the matrix's `undoable` list names it too (coverSpec below).
  supply_forget: { kind: "record delete", reach: "adam", undo: false, undoBy: "jorah-errands trash (trashDays) and supply_restore" },
  // Not covered: R8.
  message: { reach: "others", undo: false, always: "message" },
  browser_typing: { reach: "others", undo: false, always: "public-no-undo" },
  schedule: { reach: "adam", undo: true, always: "schedule" },
  skill: { reach: "adam", undo: true, always: "rules" },
  rules_file: { reach: "adam", undo: true, always: "rules" },
  toolbox_install: { reach: "adam", undo: null, always: "install" },
  github: { reach: "others", undo: null, always: "failed-check" },
  // Not covered: the never-list of 6.3a, or a card kept on purpose.
  personal_instructions: { reach: "adam", undo: null, keep: "the never-list of 6.3a" },
  project_set_level: { reach: "adam", undo: true, keep: "it widens what Jorah may do" },
  project_set_capabilities: { reach: "adam", undo: true, keep: "it widens what Jorah may do" },
  proactive_resume: { reach: "adam", undo: true, keep: "it lifts a brake Adam set" },
  project_connect: { reach: "adam", undo: null, keep: "always a card for Adam by its own design" },
  project_run_now: { reach: null, undo: null, keep: "starts an unattended run (memory contract keeps a plain card)" },
  project_resume: { reach: null, undo: null, keep: "starts an unattended run (memory contract keeps a plain card)" },
});

export const SECOND_MODES = ["shadow", "enforced"];

// R7: a kind's COVER entry as the matrix makes it. A kind whose undo comes from a setting the
// guard can't see (undoBy) counts as undoable only when Adam lists it in the matrix's `undoable`
// list, after turning that setting on. Anything else reads as COVER says.
export function coverSpec(matrix, name) {
  const spec = Object.hasOwn(COVER, name) ? COVER[name] : undefined;
  if (!spec) return undefined;
  const listed = Array.isArray(matrix?.undoable) && matrix.undoable.includes(name);
  return listed && spec.undoBy && spec.undo === false ? { ...spec, undo: true } : spec;
}

// The loader's check of the `undoable` list: every name must be a kind with an undoBy.
export function checkUndoable(matrix) {
  const u = matrix?.undoable;
  if (u === undefined) return [];
  if (!Array.isArray(u)) return ["undoable isn't a list"];
  const errors = [];
  for (const n of u) {
    const name = String(n).slice(0, 40);
    if (typeof n !== "string" || !Object.hasOwn(COVER, n)) errors.push(`undoable names "${name}", which isn't a card kind the second check knows`);
    else if (!COVER[n].undoBy) errors.push(`undoable names "${name}", which has no undo (R7 built none for it)`);
  }
  return errors;
}

// The mode of a kind: "shadow" or "enforced". A newly covered kind is shadow unless the matrix says
// enforced AND R2 allows it, so a config the loader would refuse still never enforces. The older
// SHADOW_KINDS keep their secondCheck.shadow flag, which secondCheck.modes may override.
export function secondMode(matrix, name) {
  const set = matrix?.secondCheck?.modes?.[name];
  if (SHADOW_KINDS.includes(name)) return set === "enforced" || (set === undefined && !shadowMode(matrix, name)) ? "enforced" : "shadow";
  const spec = coverSpec(matrix, name);
  return set === "enforced" && spec && !spec.always && !spec.keep && enforceable(spec) ? "enforced" : "shadow";
}

// The loader's check (index.js refuses a matrix that fails it, so the guard fails closed). Returns
// every problem as a sentence; an empty list means the second-check part of the matrix is sound.
export function checkSecondConfig(matrix) {
  const errors = checkUndoable(matrix);
  const sc = matrix?.secondCheck;
  if (sc === undefined) return errors;
  if (!sc || typeof sc !== "object" || Array.isArray(sc)) return [...errors, "secondCheck isn't an object"];
  const legacyKinds = ["coding job", "background job", "memory save", "record", "adam-said line"];
  if (sc.kinds !== undefined) {
    if (!Array.isArray(sc.kinds)) errors.push("secondCheck.kinds isn't a list");
    else for (const k of sc.kinds) if (!legacyKinds.includes(k)) errors.push(`secondCheck.kinds names "${String(k).slice(0, 40)}", which isn't a second-check kind (new kinds go in secondCheck.modes)`);
  }
  if (sc.shadow !== undefined) {
    if (!sc.shadow || typeof sc.shadow !== "object" || Array.isArray(sc.shadow)) errors.push("secondCheck.shadow isn't an object");
    else for (const [k, v] of Object.entries(sc.shadow)) {
      if (!SHADOW_KINDS.includes(k)) errors.push(`secondCheck.shadow names "${k.slice(0, 40)}", which has no shadow check`);
      else if (typeof v !== "boolean") errors.push(`secondCheck.shadow.${k} must be true or false`);
    }
  }
  if (sc.modes === undefined) return errors;
  if (!sc.modes || typeof sc.modes !== "object" || Array.isArray(sc.modes)) return [...errors, "secondCheck.modes isn't an object"];
  for (const [k, v] of Object.entries(sc.modes)) {
    const name = k.slice(0, 40);
    if (!SECOND_MODES.includes(v)) { errors.push(`secondCheck.modes.${name} must be "shadow" or "enforced"`); continue; }
    if (SHADOW_KINDS.includes(k)) continue;
    const spec = coverSpec(matrix, k);
    if (!spec) errors.push(`secondCheck.modes names "${name}", which isn't a card kind the second check knows`);
    else if (spec.always) errors.push(`secondCheck.modes.${name}: ${ALWAYS_CARD[spec.always] ?? spec.always} always keeps a card (R8), so the second check never runs on it`);
    else if (spec.keep) errors.push(`secondCheck.modes.${name}: this card stays (${spec.keep}), so the second check never runs on it`);
    else if (v === "enforced" && !enforceable(spec)) errors.push(`secondCheck.modes.${name} can't be enforced: R2 places it as "${placeAction(spec)}"`);
  }
  return errors;
}

// Puts a newly covered card kind (COVER) in front of the second check. Same exclusions as
// withFriction: only Adam's own typed clean chat, never voice or drive mode. needTaint is false:
// the card shows in a clean chat too, and the check is what may one day take it away.
function widen(c, state, matrix, name, fields, text, cwd) {
  const spec = COVER[name];
  if (!spec || spec.always || spec.keep || !spec.kind) return c;
  if (!state.cleanEligible || state.voice || state.drive) return c;
  const second = { kind: spec.kind, fields, text, cover: name, ...(cwd ? { cwd } : {}) };
  return secondMode(matrix, name) === "enforced" ? { ...c, second } : { ...c, second: { ...second, shadow: name } };
}

const fieldsOf = (params) => Object.fromEntries(Object.keys(params).sort().map((k) => [k, textOf(params[k])]));

// Does a project_set_limits call only narrow (every value given at or below the current one)?
// The current limits come from settings.projectLimits(project); unknown limits never narrow.
const LIMIT_KEYS = ["runsPerDay", "minutesPerRun", "maxTurns"];
export function narrowsLimits(params, current) {
  if (!current || typeof current !== "object") return false;
  const keys = Object.keys(params ?? {}).filter((k) => k !== "project");
  if (keys.length === 0 || keys.some((k) => !LIMIT_KEYS.includes(k))) return false;
  return keys.every((k) => Number.isFinite(params[k]) && Number.isFinite(current[k]) && params[k] <= current[k]);
}

// A card with the second check's reason in front, still within the card's size.
export function withNote(d, line) {
  const { second, ...rest } = d;
  let description = [line, d.description].filter(Boolean).join("\n");
  if (description.length > CARD_MAX) description = `${description.slice(0, CARD_MAX - 1)}…`;
  return { ...rest, description };
}

// ---- Red lines and memory files (memory contract, 2026-11-30) -----------------------------------

// LESSONS.md and memory/inbox/skill-proposals.md (2026-12-05): the learning promoter writes them from
// outside the agent's tools; the agent reads them but never writes them.
const RED_LINE_DEFAULT = ["SOUL.md", "AGENTS.md", "DEEP.md", "DIRECTOR.md", "youtube/strategy.md", "LESSONS.md", "memory/inbox/skill-proposals.md"];

// The red-line files a write, edit or patch touches (any path form, a Move to or a Delete File),
// in Jorah's own workspace, the calling room's or any room's.
export function redLines(tool, params, derived, ws, matrix, settings = {}) {
  const names = (matrix.redLineFiles ?? RED_LINE_DEFAULT).map((f) => String(f).toLowerCase());
  const roots = [ws, settings.workspace, ...[...(settings.rooms?.values?.() ?? [])].map((r) => r?.workspace)]
    .filter((w) => typeof w === "string" && w).map((w) => posix.normalize(w).replace(/\/+$/, ""));
  const out = new Set();
  for (const p of rawTargetPaths(tool, params, derived)) {
    const c = canonicalPath(p, ws);
    if (!ws && names.includes(c.toLowerCase())) out.add(c);
    const abs = c.startsWith("/") ? c : ws ? posix.join(ws, c) : c;
    for (const r of roots) {
      if (!abs.startsWith(`${r}/`)) continue;
      const rel = abs.slice(r.length + 1);
      if (names.includes(rel.toLowerCase())) out.add(rel);
    }
  }
  return [...out];
}

function skillWarning(content, view, key) {
  const t = String(content ?? "");
  if (!t.trim()) return null;
  const r = refusal({ kind: "skill", text: t, typedSeen: (u) => view.typedSeen?.(key, u) === true, settings: { maxActionChars: 1e9 } });
  if (r) return r;
  for (const l of t.split("\n")) { const w = entryScan(l); if (w) return w; }
  return null;
}

export const localDay = (now = Date.now(), timeZone = "Europe/Bratislava") =>
  new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);

const FORGET = /(?<![\p{L}])(forget|remove|delete|undo|erase|zabudni|zabudnite|zabudnúť|zabudnout|vyma[žz]|vyma[žz]te|vymaza[ťt]|odstr[áa][ňn]|odstr[áa][ňn]te|odstr[áa]ni[ťt]|zapome[ňn]|zapome[ňn]te|zapomenout|sma[žz]|sma[žz]te|smazat)(?![\p{L}])/iu;

// "fix 3 <text>" / "oprav 3 ..." replaces line 3 of the memory list (final round, review 4).
const FIX_N = /(?<![\p{L}])(fix|oprav|oprava|zmeň|zmen|změň|změn)\s+[A-Za-z]?\d{1,3}(?![\p{L}\p{N}])/iu;
// A number from the memory list or a tidy report after the ask word: "forget 3", "forget C2", "undo 2".
const NUMBERED = /(?<![\p{L}])(forget|remove|delete|undo|erase|fix|zabudni|vyma[žz]|odstr[áa][ňn]|zapome[ňn]|sma[žz]|oprav|oprava|zmeň|zmen|změň|změn)\s+(n\.?\s*|č\.?\s*|number\s+|číslo\s+)?[A-Za-z]?\d{1,3}(?![\p{L}\p{N}])/iu;

const fixInbox = (day) => `Write it to ${inboxFile(day)} ending with " [src: inferred · ${day}]" (or "observed" if you saw it happen) instead.`;

// The decision for a write that touches a memory file, or undefined when it touches none.
// Rows (no line text) go to memory-writes.jsonl when the call is allowed (index.js).
function memoryDecision({ tool, params, ws, paths, realOf = new Map(), state, view, key, matrix, settings, run, ctx, cardOpts }) {
  const relOf = (p) => { const c = canonicalPath(p, ws); return realOf.get(c) ?? c; };
  const absOf = (p) => { const c = relOf(p); return c.startsWith("/") || !ws ? c : posix.join(ws, c); };
  const read = (p) => (typeof settings.readFile === "function" ? settings.readFile(absOf(p)) : "");
  const all = fileChanges(tool, params, read).map((c) => {
    const rel = relOf(c.path);
    const move = c.move ? relOf(c.move) : null;
    return { ...c, rel, target: memoryTarget(rel), moveTarget: move ? memoryTarget(move) : null, moveRel: move };
  });
  // A memory path named another way (derivedPaths) with no change parsed: decided as a memory
  // write with nothing known, which is a card after outside text.
  const named = paths.filter((p) => memoryTarget(p));
  const mem = all.filter((c) => c.target || c.moveTarget);
  if (mem.length === 0 && named.length === 0) return undefined;
  const files = [...new Set([...mem.map((c) => c.rel), ...named])];
  const day = localDay(settings.now?.() ?? Date.now());
  // A room's memory file is logged by its absolute path, so /jorah-memory and the ledger find it
  // (a path relative to the room's workspace would be read from Jorah's own).
  const mainWs = settings.workspace ? posix.normalize(settings.workspace).replace(/\/+$/, "") : null;
  const roomWs = ws ? posix.normalize(ws).replace(/\/+$/, "") : null;
  const logFile = (rel) => (roomWs && roomWs !== mainWs && !String(rel).startsWith("/") ? posix.join(roomWs, rel) : rel);
  // The rows a card logs if Adam approves it (verifiedBy "card"); never the line text.
  const pendingRows = () => mem.flatMap((c) => [
    ...(c.added ?? []).filter((l) => !exempt(l) && !isHeading(l)).map((l) => ({ file: logFile(c.rel), lineSha256: lineHash(l), tag: parseTag(l).tag ?? null, verifiedBy: "card" })),
    ...(c.removed ?? []).filter((l) => !exempt(l)).map((l) => ({ file: logFile(c.rel), lineSha256: lineHash(l), op: "remove", verifiedBy: "card" })),
  ]);
  const memWhat = mem.some((c) => c.move) ? "the memory file is moved or renamed as shown below."
    : mem.some((c) => c.deleteFile) ? "this memory file is deleted, with every line in it."
    : mem.some((c) => (c.removed ?? []).length > 0) && !mem.some((c) => (c.added ?? []).length > 0) ? "these lines are removed from Jorah's memory."
      : MEMORY_WHAT;
  const memCard = (lines, { shadow = true, text = "" } = {}) => {
    const c = { ...card("Jorah wants to save to memory", [...lines, `File: ${short(files.join(", "), 80)}`, text ? `Text: ${short(redactSecrets(text), 300)}` : ""], { ...cardOpts, what: memWhat }), memoryPending: pendingRows() };
    return shadow ? withFriction(c, state, matrix, "memory", "memory save", { File: files.join(", "), Text: text }, text) : c;
  };

  if (mem.some((c) => c.target === "dreaming" || c.moveTarget === "dreaming") || named.some((p) => memoryTarget(p) === "dreaming")) {
    return { verdict: "block", reason: "memory/dreaming and DREAMS.md belong to Dreaming: Jorah doesn't write them. Save to memory/inbox/inbox-<date>.md instead." };
  }
  // Dreaming promotes into MEMORY.md from any memory/**/YYYY-MM-DD[-slug].md (memory.js,
  // dreamingSource) without the guard seeing it. Only the daily note, which takes Adam's words, may
  // be one; new lines anywhere else with such a name (an old-style inbox day file included) are
  // refused. Removing lines stays allowed, so an old file can be emptied.
  const promo = mem.filter((c) => (dreamingSource(c.rel) && !isDaily(c.rel) && (c.added ?? []).some((l) => !exempt(l)))
    || (c.moveRel && dreamingSource(c.moveRel) && !isDaily(c.moveRel)));
  if (promo.length) {
    const names = [...new Set(promo.map((c) => (c.moveRel && dreamingSource(c.moveRel) ? c.moveRel : c.rel)))].join(", ");
    return { verdict: "block", reason: `${names}: Dreaming copies files named like this into MEMORY.md without the guard's checks, so only the daily note memory/${day}.md may have such a name. ${fixInbox(day)}` };
  }
  // A memory path is named but no change could be read (an odd patch form): never allowed unseen.
  if (mem.length === 0) return memCard([state.tainted ? why(state) : "", `${tool} names a memory file, but the guard couldn't read what it changes.`], { shadow: false });
  if (mem.some((c) => c.move)) return memCard([state.tainted ? why(state) : "Moving or renaming a memory file asks Adam first.", `Move: ${short(mem.map((c) => `${c.rel} -> ${c.moveRel}`).join(", "), 120)}`], { shadow: false });
  if (mem.some((c) => c.unknown)) return memCard([state.tainted ? why(state) : "", "The guard couldn't read the file to see what changes."], { shadow: false });
  // Memory fix 2 (N5): deleting MEMORY.md or USER.md always asks Adam.
  const gone = mem.filter((c) => c.deleteFile && (c.target === "user" || c.rel === "MEMORY.md"));
  if (gone.length) return memCard([state.tainted ? why(state) : "", `Deletes ${gone.map((c) => c.rel).join(", ")}: every line in it.`], { shadow: false });

  // R1 exception (memory fix 2, review 4): a memory flush (OpenClaw's run trigger "memory") may
  // append lines, tagged or not, to the daily note in a clean chat; after outside text, or when the
  // daily note is full, only to the inbox (memory/inbox/inbox-<day>.md), entry-scanned.
  const flush = (run?.trigger ?? ctx?.trigger) === "memory";
  const flushTainted = view.taintOf?.(key)?.tainted === true;
  // Dreaming follow-up (2026-12-08): a conversation with a spoken turn (this one included) is
  // treated like one with outside text for memory writes only. Dreaming may promote the daily note
  // into MEMORY.md, and spoken words are transcripts, not Adam's typing: a flush then goes to the
  // inbox only, and a daily-note line must be in Adam's typed words. Spoken isn't taint: cards,
  // learning and links keep judging it as before.
  const spoke = view.spokeIn?.(key) === true || state.voice === true;
  const inboxOnly = flushTainted || spoke;
  const inboxDay = isInboxDay;
  // Final round (review 2): after outside text a flush's inbox lines must say they came from
  // outside, so reading them back later (jorah_recent, tidy, Dreaming) never takes them for
  // Jorah's own notes.
  const obsTag = ` [src: observed · ${day}]`;
  const toInbox = flushTainted
    ? `write it to ${inboxFile(day)} instead, each line ending with "${obsTag}"`
    : `write it to ${inboxFile(day)} instead (the inbox takes a flush's lines, untagged too)`;

  // R7: size caps after the write. Shrinking a file that is over its cap is always allowed.
  for (const c of mem) {
    const cap = capFor(c.rel);
    if (cap && c.after !== null && c.after > cap && (c.before === null || c.after > c.before)) {
      if (flush && isDaily(c.rel)) return { verdict: "block", reason: `${c.rel} would be ${c.after} characters, over its ${cap} cap: ${toInbox}.` };
      return { verdict: "block", reason: `${c.rel} would be ${c.after} characters, over its ${cap} cap: tidy first (merge or remove old lines, or move them to ${inboxFile(day)}), then add this.` };
    }
  }

  // Headings need no tag but are still scanned (R6) and kept short.
  const heads = mem.flatMap((c) => c.added.filter((l) => !exempt(l) && isHeading(l)).map((line) => ({ line, file: c.rel })));
  const added = mem.flatMap((c) => c.added.filter((l) => !exempt(l) && !isHeading(l)).map((line) => ({ line, file: c.rel, target: c.target, ...parseTag(line) })));
  const removed = mem.flatMap((c) => c.removed.filter((l) => !exempt(l)).map((line) => ({ line, file: c.rel })));
  const addedText = [...heads.map((h) => h.line.trim()), ...added.map((a) => a.body.trim())].join("\n");
  const row = (a, verifiedBy) => ({ file: logFile(a.file), lineSha256: lineHash(a.line), tag: a.tag, verifiedBy });
  const removeRows = (by) => removed.map((r) => ({ file: logFile(r.file), lineSha256: lineHash(r.line), op: "remove", verifiedBy: by }));
  const scanned = (list) => list.map((a) => entryScan(a.line)).find(Boolean) ?? null;

  const longHead = heads.find((h) => h.line.trim().length > HEADING_MAX);
  if (longHead) {
    return { verdict: "block", reason: `A memory heading is a short title (${HEADING_MAX} characters at most). Put what it says in a tagged line under it. ${fixInbox(day)}` };
  }
  const headHit = scanned(heads);
  if (headHit) return memCard([state.tainted ? why(state) : "", `Check (heading): ${headHit}.`], { shadow: false, text: addedText });

  if (flush && removed.length === 0) {
    const ok = mem.every((c) => inboxDay(c.rel) || (!inboxOnly && isDaily(c.rel)));
    if (ok) {
      const hit = scanned(added);
      if (hit) return memCard([flushTainted ? why(state) : "", `A memory flush wants to save a line, but ${hit}.`], { shadow: false, text: addedText });
      if (flushTainted && added.some((a) => a.tag !== "observed")) {
        return { verdict: "block", reason: `A memory flush after outside text marks every inbox line as outside text: end each line with "${obsTag}".` };
      }
      return { verdict: "allow", reason: mem.every((c) => inboxDay(c.rel)) ? "memory flush to the inbox" : "memory flush to the daily note", memory: { rows: added.map((a) => row(a, "flush")) } };
    }
    if (flushTainted && added.some((a) => !a.tag) && mem.some((c) => isDaily(c.rel))) {
      return { verdict: "block", reason: `A memory flush after outside text can't put untagged lines in the daily note: ${toInbox}.` };
    }
    if (spoke && !flushTainted && mem.some((c) => isDaily(c.rel))) {
      return { verdict: "block", reason: `A memory flush after a spoken turn can't write the daily note (Dreaming may copy it into MEMORY.md): ${toInbox}.` };
    }
  }

  // Every added line carries its tag; the files loaded into every turn take only Adam's own words.
  if (added.some((a) => !a.tag)) {
    return { verdict: "block", reason: `Every new memory line needs a tag at its end: " [src: adam-said · ${day}]" for Adam's own words, or "observed"/"inferred". ${fixInbox(day)}` };
  }
  const notAdam = added.filter((a) => (a.target === "auto" || a.target === "user") && a.tag !== "adam-said");
  if (notAdam.length) {
    return { verdict: "block", reason: `${[...new Set(notAdam.map((a) => a.file))].join(", ")} take only lines Adam said ("adam-said"). ${fixInbox(day)}` };
  }

  const typed = view.typedOf?.(key);
  const words = view.wordsOf?.(key);
  // R2a: only in Adam's own typed turn (voice and drive-mode turns are never typing). As in
  // ownChatWords, a long message counts only when it asks to remember something: it may be a
  // pasted email or page. A line proved only by a long message is still entry-scanned (R6).
  const typedAll = (Array.isArray(typed) ? typed : []).map(String);
  const shortTyped = typedAll.filter((m) => m.length <= LONG_MESSAGE);
  // Memory fix 2 (D3, D4): a long message never proves a line by its words, even one with an ask
  // in it: the line goes to the second check instead.
  const shortWords = typeof words === "string" && words.length <= LONG_MESSAGE ? words : "";
  const lexical = (a) => state.typedByOwner === true && (lexicalPass(a.line, shortTyped) || coveredByWords(a.body, shortWords));
  const lexShort = (a) => state.typedByOwner === true && lexicalPass(a.line, shortTyped);
  // R8 (memory fix 2, G4, N5; final round X17, X18, review 4): a removal in Adam's typed turn needs
  // either his numbered ask in a short message of this turn ("forget 3", "fix 3 ...", "forget C2",
  // "zabudni 3": a number from the memory list or a tidy report), or 60% of each removed line in
  // his short messages (he named the line, as in a change of a fact). An ask word alone ("forget
  // it, never mind") or a lead-in of a long message (a paste) no longer removes any line.
  // His words this turn: the current message, or the last one he typed.
  const shortOf = (m) => (typeof m === "string" && m.length <= LONG_MESSAGE ? m : "");
  const turnWords = [shortOf(words), shortOf(typedAll.at(-1))].filter(Boolean);
  const askedRemove = turnWords.some((m) => FORGET.test(m) || FIX_N.test(m));
  const numbered = turnWords.some((m) => NUMBERED.test(m));
  // "Forget it" right after a save (the 📎 line in AGENTS.md and SOUL.md): a forget word in Adam's
  // short typed message removes up to 3 lines, and only lines this same chat wrote in the last day
  // (memory-writes.jsonl rows by hash). Any other line still needs a number or his words.
  const ownUndo = () => {
    if (!removed.length || removed.length > 3 || !turnWords.some((m) => FORGET.test(m))) return false;
    const own = view.ownAdds?.(key);
    return own instanceof Set && removed.every((r) => own.has(`${logFile(r.file)}\n${lineHash(r.line)}`));
  };
  const removalAsked = removed.length === 0 || (askedRemove && numbered)
    || removed.every((r) => (overlap(r.line, shortTyped) ?? 0) >= 0.6) || ownUndo();

  // After a spoken turn (outside text keeps its own rule below) the daily note takes only lines
  // proved by Adam's typed words: what he said aloud goes to the inbox, which Dreaming doesn't
  // promote from. No second check and no card: the spoken turn itself has no typed words.
  const spokenDaily = spoke && !flushTainted ? added.filter((a) => isDaily(a.file) && !lexical(a)) : [];
  if (spokenDaily.length) {
    return { verdict: "block", reason: `This conversation has a spoken turn, so ${spokenDaily[0].file} takes only lines in Adam's typed words (Dreaming may copy it into MEMORY.md). Write it to ${inboxFile(day)} ending with " [src: adam-said · ${day}]" (or "inferred") instead.` };
  }

  if (state.tainted) {
    // R5: after outside text USER.md always asks, and no check can pass it.
    if (mem.some((c) => c.target === "user")) return memCard([why(state), "USER.md after outside text always asks Adam."], { shadow: false, text: addedText });
    if (removed.length) return memCard([why(state), `Removes ${removed.length} line${removed.length === 1 ? "" : "s"}.`], { text: addedText });
    const hit = scanned(added);
    if (hit) return memCard([why(state), `Check: ${hit}.`], { text: addedText });
    if (state.typedByOwner && added.length > 0 && added.every((a) => a.tag === "adam-said") && (coveredByWords(addedText, shortWords) || ownChatWords(addedText, shortTyped))) {
      return { verdict: "allow", reason: "Adam's own words", memory: { rows: added.map((a) => row(a, "lexical")) } };
    }
    return memCard([why(state)], { text: addedText });
  }

  // A clean chat. R8: removing lines is Adam's own typed turn's call.
  if (removed.length && (!state.typedByOwner || !removalAsked)) return memCard(["Removing memory lines asks Adam unless he typed the ask.", `Removes ${removed.length} line${removed.length === 1 ? "" : "s"}.`, ...removed.slice(0, 3).map((r) => `Removed: ${short(redactSecrets(r.line), 120)}`)], { shadow: false, text: addedText });
  // R6 on lines not in Adam's words: every line not tagged adam-said, every inbox line (an inbox
  // adam-said tag is unverified, and Dreaming may promote it later), and adam-said lines not
  // proved by Adam's own short messages (a long one may be a paste).
  const hit = scanned(added.filter((a) => a.tag !== "adam-said" || a.target === "inbox" || !lexShort(a)));
  if (hit) return memCard([`Check: ${hit}.`], { shadow: false, text: addedText });
  // R2a, then R2b: an adam-said line not in Adam's typed words goes to the second check (index.js).
  // R3: the inbox takes every tag in a clean chat, so only the auto-loaded files and USER.md need
  // the proof (Dreaming decides later what leaves the inbox).
  const unproved = added.filter((a) => a.tag === "adam-said" && a.target !== "inbox" && !lexical(a));
  const rows = [...added.filter((a) => !unproved.includes(a)).map((a) => row(a, a.tag === "adam-said" && lexical(a) ? "lexical" : "none")), ...removeRows("adam-typed")];
  // A turn that isn't Adam's own typing (voice, drive mode, an unknown sender) has no typed words
  // to check against and can't go to the second check: Adam confirms on a card instead.
  if (unproved.length && (!state.typedByOwner || !state.cleanEligible || state.voice || state.drive)) {
    return memCard(["A line tagged adam-said, from a turn Adam didn't type: confirm only if he said this."], { shadow: false, text: addedText });
  }
  if (unproved.length) {
    return {
      verdict: "block",
      reason: `A line tagged adam-said isn't in Adam's words in this chat. ${fixInbox(day)}`,
      verify: { lines: unproved.map((a) => a.body.trim()), rows: [...rows, ...unproved.map((a) => row(a, "second"))], files },
    };
  }
  return { verdict: "allow", reason: removed.length && !added.length ? "Adam removed memory lines" : "memory lines checked", memory: { rows } };
}

// A file the director or another outside-text lane wrote (lanes.js isObservedPath): reading,
// listing, viewing or editing it marks the chat as having read outside text (director contract 6a).
const OBSERVED_TOOLS = new Set(["read", "ls", "view_image", "edit", "apply_patch"]);
export function observedTarget({ tool, params = {}, ctx = {}, derivedPaths, settings = {} }) {
  if (!OBSERVED_TOOLS.has(tool) || !params || typeof params !== "object") return null;
  const ws = roomFor(settings, ctx.agentId ?? "unknown")?.workspace ?? settings.workspace;
  const raw = [...rawTargetPaths(tool, params, derivedPaths), ...(tool === "view_image" ? imagePaths(params) : [])];
  for (const p of raw) {
    if (toolPathLike(p) === null) continue;
    const c = canonicalPath(p, ws);
    if (isObservedPath(c)) return c;
    if (tool === "ls" && posix.normalize(c).replace(/\/+$/, "").split("/").pop() === "observed") return c;
  }
  // A link to an observed file counts as the file.
  for (const r of realTargets("read", {}, raw, ws, settings)) {
    const real = r.realRel ?? (r.escaped !== "unresolvable" ? r.escaped : null);
    if (!real) continue;
    if (isObservedPath(real)) return real;
    if (tool === "ls" && posix.normalize(real).replace(/\/+$/, "").split("/").pop() === "observed") return real;
  }
  return null;
}

export function decide(args) {
  const d = withObserved(decideBase(args), args);
  if (d.verdict !== "allow") {
    // Careful mode: every card stays a card (the second check never runs).
    if (d.second && args.view?.careful?.()) { const { second, ...rest } = d; return rest; }
    return d;
  }
  const { tool, params = {}, ctx = {}, matrix, view, settings = {}, run = {} } = args;
  const until = view?.careful?.() ?? null;
  if (!until || !actsAsMain(matrix, ctx.agentId ?? "unknown", ctx.sessionKey, settings)) return d;
  const cls = classify(matrix, tool);
  if (!CAREFUL_CLASSES.has(cls)) return d;
  if ((matrix.readActions ?? []).includes(typeof params.action === "string" ? params.action : "")) return d;
  if (cls === "spawn" && params.runtime !== "acp" && isHelperAgent(matrix, params.agentId)) return d;
  const state = sessionState(view, ctx, settings, run, matrix);
  const c = card(cardTitle(matrix, tool), [`Careful mode is on until ${localTime(until)} (Adam's /jorah-careful): every write asks first.`, ...paramLines(params)],
    { voice: state.voice, severity: cardSeverity(cls, params), what: whatOf(tool) });
  const out = d.memory ? { ...c, memory: d.memory } : c;
  return d.taint ? { ...out, taint: d.taint } : out;
}

function withObserved(d, args) {
  if (d.verdict === "block" || d.taint) return d;
  return observedTarget(args) ? { ...d, taint: `${args.tool} observed file` } : d;
}

function decideBase({ tool, params = {}, ctx = {}, derivedPaths, matrix, view, settings = {}, run = {} }) {
  if (!matrix || typeof matrix !== "object") return { verdict: "block", reason: "permission matrix unreadable" };
  if (typeof tool !== "string" || tool.length === 0) return { verdict: "block", reason: "no tool name" };

  // Site readers (lib/sites.js) come first: the reader agent gets only its own rules, and no one
  // else may reach for a signed-in site browser. A missing site list means no site is set up.
  const site = siteDecision({ tool, params, agent: ctx.agentId, sessionKey: ctx.sessionKey, sites: settings.sites?.() ?? new Map() });
  if (site) {
    if (site.verdict === "allow" && view.frozen()) return { verdict: "block", reason: "Jorah is frozen (/jorah-freeze). Adam clears it at a terminal." };
    return site;
  }

  // The search wrapper (tool_call in 10.9, dispatch_action in 10.33, lib/wrapper.js): decide on the
  // inner call now only to block early; the hook runs again on the inner tool with its real name
  // (G-S2), where cards and taint are handled. Never a card here. A wrapper call the guard can't
  // read is blocked (until 2026-11-20 a tool_call naming no tool was let through to fail in OpenClaw).
  if (isWrapper(tool)) {
    const w = unwrap(params);
    if (w.malformed) return { verdict: "block", reason: w.malformed };
    const d = decide({ tool: w.inner, params: w.args, ctx, matrix, view, settings, run });
    return d.verdict === "block" ? d : { verdict: "allow", reason: `wrapper for ${w.inner}` };
  }

  // Pictures per view_image call (2026-11-25): claude-cli hands each result to the Gateway as one
  // JSON line of at most 8 MB, and 14 pictures broke that, failing the whole turn. Five fit.
  if (tool === "view_image") {
    const n = imageCount(params);
    if (n > MAX_IMAGES_PER_CALL) {
      return { verdict: "block", reason: `view_image takes at most ${MAX_IMAGES_PER_CALL} pictures a call and this one has ${n}. Look at them in batches of ${MAX_IMAGES_PER_CALL} or fewer, note what each shows, then go on with the next batch.` };
    }
  }

  const named = classify(matrix, tool);
  const cls = named === "viewRead" ? (cleanView(params) ? "read" : "taintRead") : named === "shapedRead" ? "read" : named;
  const state = sessionState(view, ctx, settings, run, matrix);
  const key = ctx.sessionKey;
  const agent = ctx.agentId ?? "unknown";
  const action = typeof params.action === "string" ? params.action : "";
  const readAction = (matrix.readActions ?? []).includes(action);

  // A project room (lib/rooms.js) touches only its own repo, folder, project and sessions. First,
  // so no early allow below (a picture URL, say) can skip it.
  const room = roomFor(settings, agent);
  if (room) {
    const fenced = roomFence({ tool, params, room, derivedPaths, writePaths: cls === "fileWrite" ? rawTargetPaths(tool, params, derivedPaths) : [], view });
    if (fenced) return { verdict: "block", reason: fenced };
  }
  const mainRules = actsAsMain(matrix, agent, key, settings);

  // A shaped GitHub read is decided as a read, but it fetches and writes ~/work, so a freeze stops it.
  if (view.frozen() && (cls !== "read" || named === "shapedRead")) return { verdict: "block", reason: "Jorah is frozen (/jorah-freeze). Adam clears it at a terminal." };

  // A consult agent (`deep`) only thinks, reads and searches the web. That is what lets main ask it
  // without a card (case "spawn"). The config takes its shell, writes and sessions tools away
  // (config/pc/deep-consult.patch.json5); this holds even if the config drifts.
  if (isConsultAgent(matrix, agent) && !CONSULT_CLASSES.has(cls)) {
    return { verdict: "block", reason: `${agent} only thinks, reads and searches the web; ${tool} is main's or background's job` };
  }
  // Only the listed tools, whatever their class (2026-11-22): on the Max lane deep runs outside the
  // sandbox (claude-cli can't honour it), so the sandbox's tool list no longer narrows it. A "read"
  // such as memory_get, supply_list or read would let a page's instructions pull Adam's data into
  // a search query. On the Max lane the config says the same (config/pc/max-lane.patch.json5, tools.allow).
  if (isConsultAgent(matrix, agent) && !(matrix.consultTools ?? CONSULT_TOOLS).includes(tool)) {
    return { verdict: "block", reason: `${agent} uses only ${(matrix.consultTools ?? CONSULT_TOOLS).join(", ")}; ${tool} isn't one` };
  }
  if (tool === "view_image") {
    const pics = imagePaths(params);
    if (isConsultAgent(matrix, agent)) {
      const bad = consultPictureProblem(pics, matrix.consultPictureRoots ?? CONSULT_PICTURE_ROOTS);
      if (bad) return { verdict: "block", reason: `Not opened: ${bad}.` };
    } else {
      // A picture from the web is fetched like a page: the same URL rule as web_fetch, and its
      // content is outside text.
      const urls = pics.filter(hasScheme);
      if (urls.length) {
        const bad = checkUrls({ paths: urls }, state, view, key, matrix, tool);
        if (bad) return { verdict: "block", reason: `Not opened: ${bad}.` };
        return { verdict: "allow", taint: `view_image ${short(urls[0], 60)}` };
      }
    }
  }
  // A consult agent's browser only reads (issue #15: shops that render prices with JavaScript):
  // open, navigate, snapshot, text and screenshot in Jorah's own headless profile. No clicking,
  // typing, page settings or network log, no signed-in or host profile, no dashboards.
  if (isConsultAgent(matrix, agent) && tool === "browser") {
    const act = textOf(params.action ?? params.request?.action ?? "");
    const allowed = matrix.consultBrowserActions ?? ["status", "start", "tabs", "open", "focus", "close", "navigate", "snapshot", "text", "screenshot"];
    if (!allowed.includes(act)) return { verdict: "block", reason: `${agent}'s browser only reads pages (open, navigate, snapshot, text, screenshot); "${short(act, 20)}" isn't one` };
    if (params.profile !== undefined && params.profile !== (matrix.consultBrowserProfile ?? "openclaw")) return { verdict: "block", reason: `${agent} may use only Jorah's own browser profile` };
    if ((params.target !== undefined && params.target !== "sandbox") || params.node !== undefined || params.dashboard !== undefined) return { verdict: "block", reason: `${agent}'s browser takes no target, node or dashboard: it uses Jorah's own headless profile` };
  }

  const cardOpts = { voice: state.voice, severity: cardSeverity(cls, params) };

  switch (cls) {
    case "read": {
      // A shaped GitHub read leaves the chat clean, but the repo still counts as read here, so a
      // later push to another repo from this chat, once marked, is refused as before.
      const repo = named === "shapedRead" ? (params.repo ?? params.project) : undefined;
      return typeof repo === "string" && repo ? { verdict: "allow", readRepo: repo } : { verdict: "allow" };
    }

    case "taintRead": {
      // The transcript of a clean extension child (deep asked from Adam's clean chat) that has read
      // no outside text holds only this guard's clean words: reading it marks nothing (2026-11-25).
      const target = params.sessionKey ?? params.key;
      if (tool === "sessions_history" && typeof target === "string" && view.cleanChild?.(target) && view.taintOf?.(target)?.tainted !== true) {
        return { verdict: "allow" };
      }
      const repo = params.repo ?? params.project;
      const full = named === "viewRead" ? ` (view: ${short(textOf(params.view ?? "?"), 20)})` : "";
      return { verdict: "allow", taint: `${tool}${full}${repo ? ` ${short(repo, 40)}` : ""}`, readRepo: typeof repo === "string" ? repo : undefined };
    }

    case "search": {
      // Every string the call sends counts, not only query/q: Parallel's provider takes objective
      // (up to 5000 chars), search_queries[], session_id and client_model (2026-12-07), and a
      // provider added later must not open a wider way out by naming its fields differently.
      const max = matrix.searchQueryMaxChars ?? 200;
      const sent = searchText(params);
      if (state.tainted && sent.length > max) {
        return { verdict: "block", reason: `search too long for a chat that has read outside text: keep the query (objective and search queries together) under ${max} characters` };
      }
      return { verdict: "allow", taint: `${tool} results` };
    }

    case "url": {
      const bad = checkUrls(params, state, view, key, matrix, tool);
      if (bad) return { verdict: "block", reason: `Not opened: ${bad}.` };
      const evalish = /evaluate|wait.*fn|\bfn\b|expression/i.test(textOf(params.kind ?? params.request?.kind ?? "")) || "fn" in params || "expression" in params;
      if (evalish) return { verdict: "block", reason: "page JavaScript is off for Jorah's browser" };
      const kind = textOf(params.request?.kind ?? params.kind ?? params.action ?? "");
      if (tool === "browser" && state.tainted && /\b(type|fill|press|select|upload|drag|keyboard)\b/i.test(kind)) {
        const typed = params.request?.text ?? params.text ?? params.value ?? params.values ?? params.request ?? "";
        return card("Jorah wants to type into a web page", [why(state), `Action: ${short(kind, 30)}`, `Text: ${short(textOf(typed), 300)}`],
          { ...cardOpts, what: "Jorah types this text into the open web page, and the site can read and keep it." });
      }
      const host = urlsIn(params).map((u) => { try { return new URL(u).hostname; } catch { return "?"; } })[0];
      return { verdict: "allow", taint: `${tool}${host ? ` ${host}` : ""}` };
    }

    case "fileWrite": {
      if (!mainRules) return { verdict: "allow" }; // other agents write only inside their sandbox
      // A room's paths are relative to its own workspace, so its AGENTS.md is one of Jorah's own rules files.
      const ws = room ? room.workspace : settings.workspace;
      // Memory fix 2 (E12, E14): a symlink is decided as the file it leads to; one leading out of
      // the workspace is blocked.
      // Final round (X45, X46): a file: URL OpenClaw can't turn into a path (another host, a bad
      // escape) is blocked: the guard can't tell which file it names.
      const badUrl = rawTargetPaths(tool, params, derivedPaths).find((p) => toolPathLike(p) === null);
      if (badUrl) return { verdict: "block", reason: `${short(badUrl, 80)} is a file: URL the guard can't read as a path: name the file by its plain path inside the workspace.` };
      const reals = realTargets(tool, params, derivedPaths, ws, settings);
      const out = reals.find((r) => r.escaped);
      if (out) {
        return { verdict: "block", reason: out.escaped === "unresolvable"
          ? `${short(out.rel, 80)} can't be followed to a real file (a link loop or an unreadable link): Jorah writes the real file by its own path, inside the workspace.`
          : `${short(out.rel, 80)} is a link that leads out of the workspace: Jorah writes the real file by its own path, inside the workspace.` };
      }
      const realOf = new Map(reals.map((r) => [r.rel, r.realRel]));
      const paths = targetPaths(tool, params, derivedPaths, ws).map((p) => realOf.get(p) ?? p);
      // Red lines (memory contract, 2026-11-30): SOUL.md, AGENTS.md and DEEP.md of Jorah's own or a
      // room's workspace are never changed by a tool call, in any path form, by a rename or a move.
      const red = [...redLines(tool, params, derivedPaths, ws, matrix, settings),
        ...reals.flatMap((r) => redLines("write", { path: r.abs }, undefined, ws, matrix, settings))];
      if (red.length > 0) {
        return { verdict: "block", reason: `${red.join(", ")} can't be changed by Jorah (red line). Tell Adam what you would change; he edits it himself.` };
      }
      const mem = memoryDecision({ tool, params, ws, paths, realOf, state, view, key, matrix, settings, run, ctx, cardOpts });
      if (!mem) return otherFiles(paths);
      const others = paths.filter((p) => !memoryTarget(p));
      if (others.length === 0) return mem;
      // A call that touches memory and other files: both decisions count, and the stricter wins.
      // The second check never passes such a call (it only judged the memory lines), and a card
      // names every file, so approving it never approves a change Adam didn't see.
      const rest = otherFiles(others);
      if (mem.verdict === "block") {
        const { verify, ...b } = mem;
        return verify ? { ...b, reason: `${b.reason} Save memory lines in their own call, apart from other files.` } : b;
      }
      if (rest.verdict === "block") return rest;
      if (mem.verdict === "allow" && rest.verdict === "allow") return { ...rest, memory: mem.memory };
      const base = mem.verdict === "confirm" ? mem : rest;
      const extra = mem.verdict === "confirm" && rest.verdict === "confirm" ? rest.description : null;
      const { second, ...plain } = base;
      // Both cards' lines once each (they share the why line), and the list of every file always
      // whole at the end: a cut only trims the fields before it.
      const every = `Every file this call changes: ${short(paths.join(", "), 160)}`;
      const lines = [...new Set([plain.description, extra].filter(Boolean).join("\n").split("\n"))];
      let description = lines.join("\n");
      const fit = CARD_MAX - every.length - 1;
      if (description.length > fit) description = `${description.slice(0, fit - 1)}…`;
      description = `${description}\n${every}`;
      return { ...plain, description, memoryPending: mem.memoryPending ?? mem.memory?.rows?.map((r) => ({ ...r, verifiedBy: "card" })) };

      function otherFiles(ps) {
        const kinds = ps.map((p) => fileKind(p, matrix));
        if (ps.length === 0) {
          return state.tainted ? card("Jorah wants to change a file", [why(state), `${tool} with no clear target.`], { ...cardOpts, what: "the file change runs, though the call doesn't say which file." }) : { verdict: "allow" };
        }
        // Jorah's own rules files at the top of his workspace: always a card, even in Adam's clean
        // chat (docs/plan/13-autonomy.md 6.2). A project's AGENTS.md under ~/work is a different path.
        const self = ps.filter((p) => (matrix.selfFiles ?? []).includes(p));
        if (self.length > 0) {
          return card("Jorah wants to change its own rules", [state.tainted ? why(state) : "Jorah's own rules files always ask Adam first.",
            `Files: ${short(self.join(", "), 120)}`, `Adds: ${short(addedText(tool, params), 220)}`], { ...cardOpts, what: "Jorah's own rules change, and with them how Jorah behaves from now on. The file can be edited back." });
        }
        if (!state.tainted) return { verdict: "allow" };
        const added = addedText(tool, params);
        if (kinds.includes("rules")) {
          return card("Jorah wants to change its own rules", [why(state), `Files: ${short(ps.join(", "), 120)}`, `Adds: ${short(added, 220)}`], { ...cardOpts, what: "Jorah's own rules change, and with them how Jorah behaves from now on. The file can be edited back." });
        }
        // A memory-named file outside the workspace's memory layout: today's rule.
        if (kinds.includes("memory")) {
          if (state.typedByOwner && (coveredByWords(added, view.wordsOf(key)) || ownChatWords(added, view.typedOf?.(key)))) return { verdict: "allow", reason: "Adam's own words" };
          return withFriction(card("Jorah wants to save to memory", [why(state), `File: ${short(ps.join(", "), 80)}`, `Text: ${short(added, 300)}`], { ...cardOpts, what: MEMORY_WHAT }),
            state, matrix, "memory", "memory save", { File: ps.join(", "), Text: added }, added);
        }
        return { verdict: "allow" };
      }
    }

    case "memoryWrite": {
      if (!state.tainted || readAction) return { verdict: "allow" };
      const added = addedText(tool, params);
      if (state.typedByOwner && (coveredByWords(added, view.wordsOf(key)) || ownChatWords(added, view.typedOf?.(key)))) return { verdict: "allow", reason: "Adam's own words" };
      const c = card("Jorah wants to save to memory", [why(state), `Tool: ${tool}`, `Text: ${short(added, 300)}`], { ...cardOpts, what: MEMORY_WHAT });
      return secondTools(matrix, "memoryTools").includes(tool) ? withSecond(c, state, "memory save", { Text: added }, added) : c;
    }

    case "skill": {
      if (readAction || action === "") return action === "" && state.tainted
        ? card("Jorah wants to change a skill", [why(state), `skill_workshop with no action.`], { ...cardOpts, what: "skill_workshop runs, though the call doesn't say what it changes." }) : { verdict: "allow" };
      if (!state.tainted) return { verdict: "allow" };
      // After outside text a skill write is always a card; a check may only add a warning line.
      const content = addedText(tool, params);
      const warn = skillWarning(content, view, key);
      return card("Jorah wants to change a learned skill", [warn ? `Warning: ${warn}.` : "", why(state), `${action} ${short(params.name, 60)}`, `Content: ${short(redactSecrets(content), 260)}`],
        { ...cardOpts, what: "Jorah saves this learned skill and follows it in later tasks. It can be changed or removed later." });
    }

    case "schedule": {
      if (readAction) return { verdict: "allow" };
      const job = params.job ?? params;
      const prompt = textOf(job?.message ?? job?.prompt ?? job?.task ?? job?.payload ?? job);
      const fetches = jobFetches(job, prompt);
      if (!state.tainted && isOneOff(params) && !fetches) return { verdict: "allow" };
      const bad = checkUrls(job, state, view, key, matrix);
      if (bad) return { verdict: "block", reason: `Schedule refused: ${bad}.` };
      // Bug fix 1 (memory contract): after a web read, a one-off reminder that only shows a text in
      // Adam's own typed words needs no card. A job with an agent turn keeps the card.
      if (state.tainted && state.typedByOwner && isOneOff(params) && !fetches && textOnlyJob(job)) {
        const own = reminderWords(job.payload.text);
        if (own && (ownChatWords(own, view.typedOf?.(key)) || coveredByWords(own, view.wordsOf(key)))) return { verdict: "allow", reason: "a reminder in Adam's own words" };
      }
      return card("Jorah wants to create or change a schedule", [state.tainted ? why(state) : "A repeating schedule, or one that reads the web, always asks you first.", `${tool} ${action}`, `Job: ${short(prompt, 300)}`],
        { ...cardOpts, what: "this job runs on its own at the set times, without asking you again, until it is removed." });
    }

    case "spawn": {
      const bad = checkUrls(params.task ?? params.message ?? "", state, view, key, matrix);
      if (bad) return { verdict: "block", reason: `Brief refused: ${bad}.` };
      const acp = params.runtime === "acp";
      const who = acp ? `Claude Code in ${short(params.cwd ?? "?", 60)}` : `the ${short(params.agentId ?? "?", 20)} agent`;
      if (acp) {
        const over = view.countAcp(key) > (matrix.acpSpawnsPerHourWithoutConfirm ?? 3);
        if (state.tainted || over) {
          const c = { ...card("Jorah wants to start a coding job", [over ? "More than 3 jobs this hour, the limit without asking you." : "", state.tainted ? why(state) : "", `Who: ${who}`, `Brief: ${short(params.task, 300)}`],
            { ...cardOpts, what: "Claude Code starts working on this brief in that folder, and can change files and run commands there." }), taint: "worker result" };
          // The hourly limit is a cost brake: past it the card stays a card.
          return over ? c : withSecond(c, state, "coding job", { Folder: params.cwd, Agent: params.agentId, Brief: textOf(params.task ?? "") }, textOf(params.task ?? ""), params.cwd);
        }
      }
      // Asking `deep` (Opus) never needs a card (Adam, 2026-11-21: "it doesn't need to ask my
      // permission, just make it work"). It has no shell and no writes (above), so its only ways out
      // are web_search and web_fetch, which this guard checks in its session as in main's: a child
      // is never Adam's own chat. A brief can't send data anywhere main couldn't send it itself. The
      // brief's URLs are still checked, and the answer marks this chat.
      // An extension agent (deep since 2026-11-25) may write and use main's tools, but its session is
      // only as clean as this chat was when it asked (index.js marks it), so after outside text its
      // writes and sends get the same cards main's would. Adam: "just make it so that the main agent
      // can elevate the issue to opus and he then tries to solve it". A clean one's answer marks this
      // chat only once the child itself has read outside text (state.taintedChildOf); any other
      // spawn's answer marks it at once.
      if (!acp && isHelperAgent(matrix, params.agentId)) return { verdict: "allow", taint: "worker result" };
      // background has a sandboxed shell with internet access, so a brief written after outside
      // text could carry data out past the URL rule. Show it to Adam first.
      if (!acp && state.tainted) {
        const bg = params.agentId === (matrix.secondCheck?.backgroundAgent ?? "background");
        const c = { ...card("Jorah wants to start a job", [why(state), `Who: ${who}`, `Brief: ${short(params.task, 300)}`],
          { ...cardOpts, what: bg ? "the background agent starts on this brief. It has a shell with internet access." : "that agent starts working on this brief." }), taint: "worker result" };
        return bg
          ? withSecond(c, state, "background job", { Agent: params.agentId, Folder: params.cwd, Brief: textOf(params.task ?? "") }, textOf(params.task ?? ""), params.cwd)
          : widen(c, state, matrix, "job", { Agent: params.agentId, Folder: params.cwd, Brief: textOf(params.task ?? "") }, textOf(params.task ?? ""), params.cwd);
      }
      return { verdict: "allow", taint: "worker result" };
    }

    // coding_job_start (plugins/jorah-projects, the runner's one-shot Claude Code jobs): the same
    // Claude Code with the same powers as an ACP spawn, only longer, so its brief gets the same
    // checks (partaci postmortem, 2026-12-02): links must be Adam's, after outside text a card, and
    // the second check (lib/second.js, kind "coding job") may pass that card for Adam.
    case "codingJob": {
      const project = String(params.project ?? "");
      const text = [textOf(params.task ?? ""), textOf(params.brief ?? "")].filter((t) => t.trim()).join("\n\n");
      const bad = checkUrls(text, state, view, key, matrix);
      if (bad) return { verdict: "block", reason: `Brief refused: ${bad}.` };
      // The same hourly cost brake as ACP spawns, on the same counter (both start Claude Code, and a
      // job may run for hours): past it a card, with no second check, even in a clean chat.
      const over = view.countAcp(key) > (matrix.acpSpawnsPerHourWithoutConfirm ?? 3);
      if (!state.tainted && !over) return { verdict: "allow", taint: "worker result" };
      // The runner works in ~/work/<project>. A project name that isn't a plain name gets the card only.
      const plain = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(project) && !project.includes("..");
      const c = { ...card("Jorah wants to start a coding job", [over ? "More than 3 jobs this hour, the limit without asking you." : "", state.tainted ? why(state) : "", `Project: ${short(project || "?", 60)}`, params.hours !== undefined ? `Hours: ${short(params.hours, 10)}` : "",
        `Task: ${short(params.task, 160)}`, `Brief: ${short(params.brief, 260)}`],
        { ...cardOpts, what: "Claude Code starts a job in this project's folder, and can change files and run commands there." }), taint: "worker result" };
      return plain && !over ? withSecond(c, state, "coding job", { Project: project, Task: textOf(params.task ?? ""), Brief: textOf(params.brief ?? "") }, text, `${WORK_ROOT}/${project}`) : c;
    }

    case "github": {
      const project = String(params.project ?? "");
      const others = (view.readRepos(key) ?? []).filter((r) => r !== project && !r.endsWith(`/${project}`));
      if (state.tainted && (matrix.selfRepos ?? []).includes(project)) {
        // ADR 0019 layer 2 (Adam, 2026-12-06): a jorah/hud-<task> branch on Jorah's own repo, and its
        // draft pull request to main, ask instead of refusing. hud-brief's own end-of-job check
        // (coding_job_status, github_branch_report) marks the chat before every push, so a refusal
        // here blocked every HUD change. The branch is never main, the pull request is a draft, and a
        // Claude Code build session reviews it before main. Any other branch or base stays refused.
        const branch = String(params.branch ?? "");
        const base = params.base === undefined ? "main" : String(params.base);
        if (OWN_HUD_BRANCH.test(branch) && base === "main") {
          const pr = tool === "github_open_pr";
          return card(pr ? "Jorah wants to open a draft pull request on its own repo" : "Jorah wants to push a HUD branch to its own repo", [
            why(state), others.length > 0 ? `This chat also read ${short(others.join(", "), 60)}.` : "",
            `Repo: ${short(project, 60)}`, `Branch: ${short(branch, 80)}`, pr ? `Title: ${short(params.title, 120)}` : "",
            "A Claude Code build session reviews it before it reaches main."],
          { ...cardOpts, what: pr ? "Jorah opens a draft pull request from this branch into main. Nothing is merged." : "Jorah pushes this branch to its own repo on GitHub. Not main; the branch can be deleted." });
        }
        return { verdict: "block", reason: "Jorah's own repo can't be pushed from a chat that has read outside text, except a jorah/hud-<task> branch (and its pull request to main), which asks Adam. Ask again in a new chat." };
      }
      if (state.tainted && others.length > 0) {
        return { verdict: "block", reason: `This chat also read ${short(others.join(", "), 60)}, so code can't be pushed to ${project} from it. Ask again in a new chat.` };
      }
      // jorah-github then asks Adam with its own card. Under R3 it may skip that card, but never in
      // a drive turn or any run the guard can't place: it reads lib/turns.js's table (v2, by run id).
      return { verdict: "allow" };
    }

    case "message": {
      const pro = proactiveRun({ ctx, run, matrix, parentOf: (k) => view.parentOf?.(k) ?? null, settings });
      if (pro.proactive && !readAction) {
        return { verdict: "block", reason: `this is ${pro.why}: scheduled and background runs tell Adam things only through ${matrix.proactive?.sendTool ?? "proactive_notify"}` };
      }
      const target = params.to ?? params.target ?? params.chatId ?? params.recipient;
      if (target === undefined) return { verdict: "allow" };
      return card("Jorah wants to send a message", [state.tainted ? why(state) : "A message to anyone always asks you first.", `To: ${short(target, 60)}`, `Text: ${short(params.text ?? params.message ?? params.content, 300)}`],
        { ...cardOpts, what: "Jorah sends this text to that chat. A sent message can't be taken back." });
    }

    case "sandboxShell":
      if (room) return { verdict: "block", reason: `the ${room.id} room has no shell; a coding job in ${room.workDir} does that work` };
      return mainRules ? { verdict: "block", reason: `${agent} has no shell; background does shell work` } : { verdict: "allow" };

    case "acpFollowup":
      return acpFollowup({ tool, params, state, view, key, matrix, cardOpts, ctx, run, settings });

    case "blocked":
      return { verdict: "block", reason: `${tool} is not allowed` };

    // Proactive layer (docs/runbooks/proactive.md). proactive_notify decides in code and only
    // queues, so it is allowed even after outside text; frozen still blocks it (above).
    case "proactiveSend":
      return { verdict: "allow" };

    // The plugin's own small records (closing a loop): free in a clean chat, a card after outside text.
    case "localWrite": {
      if (!state.tainted) return { verdict: "allow" };
      const c = card(cardTitle(matrix, tool), [why(state), ...paramLines(params)], { ...cardOpts, what: whatOf(tool) });
      if (SHADOW_KINDS.includes(tool)) {
        const fields = Object.fromEntries(Object.keys(params).sort().map((k) => [k, textOf(params[k])]));
        return withFriction(c, state, matrix, tool, "record", fields, Object.values(fields).join("\n"));
      }
      if (!secondTools(matrix, "records").includes(tool)) {
        if (!COVER[tool]) return c;
        const fields = fieldsOf(params);
        return widen(c, state, matrix, tool, fields, Object.values(fields).join("\n"));
      }
      const fields = Object.fromEntries(Object.keys(params).sort().map((k) => [k, textOf(params[k])]));
      return withSecond(c, state, "record", fields, Object.values(fields).join("\n"));
    }

    // An open loop (docs/plan/13-autonomy.md 4.4): saved alone only in Adam's own clean chat when
    // every sentence of who and what comes from a message he typed there; otherwise the card shows
    // the exact fields and it is saved only on Allow once.
    case "ownWordsWrite": {
      const text = [params.who, params.what].map((v) => textOf(v ?? "")).join(". ");
      if (!state.tainted && state.typedByOwner && ownChatWords(text, view.typedOf?.(key))) return { verdict: "allow", reason: "Adam's own words" };
      const c = card(cardTitle(matrix, tool), [state.tainted ? why(state) : "Jorah can't match these words to a message you typed, so it asks.", ...paramLines(params)], { ...cardOpts, what: whatOf(tool) });
      return SHADOW_KINDS.includes(tool) ? withFriction(c, state, matrix, tool, "record", { who: textOf(params.who ?? ""), what: textOf(params.what ?? "") }, text, { needTaint: false }) : c;
    }

    // Always a card with the exact fields, whoever asks.
    case "confirmAlways": {
      if (tool === "youtube_pack" && typeof settings.packCard === "function") {
        if (Object.keys(params).some((k) => k !== "slug" && k !== "take")) return { verdict: "block", reason: "youtube_pack takes only slug and take." };
        const slug = typeof params.slug === "string" && PACK_SLUG.test(params.slug) ? params.slug : null;
        const plainHead = [state.voice ? VOICE_CARD_HINT : "", `If you allow: ${CARD_WHAT.youtube_pack}`, state.tainted ? packWhy(state) : "",
          slug ? "" : `slug: ${clip(packShow(textOf(params.slug ?? "")), 48)}`, `take: ${clip(packShow(textOf(params.take ?? "")), PACK_TAKE_SHOWN)}`];
        let read = null;
        try { read = settings.packCard(slug ?? ""); } catch { read = null; }
        // Three whole titles come first: the plain line goes when they wouldn't fit with it (the
        // card's title already says it builds the upload pack).
        let head = plainHead;
        let pack = packLines(read, head);
        if (pack.block) { head = plainHead.filter((l) => !l.startsWith("If you allow: ")); pack = packLines(read, head); }
        if (pack.block) return { verdict: "block", reason: pack.block };
        const title = slug ? `${cardTitle(matrix, tool)}: ${slug}` : cardTitle(matrix, tool);
        // max: Infinity because packLines already kept it within PACK_CARD_MAX in code points, the
        // Gateway's unit; card()'s cut counts UTF-16 units and could cut a title with emoji in it.
        const c = { ...card(title, [...head, ...pack.lines], { ...cardOpts, voice: false, max: Infinity }), packStep: pack.sha256 };
        const fields = { ...fieldsOf(params), pack: pack.lines.join("\n") };
        return widen(c, state, matrix, tool, fields, Object.values(fields).join("\n"));
      }
      const c = card(cardTitle(matrix, tool), [state.tainted ? why(state) : "This always asks you first.", ...paramLines(params)], { ...cardOpts, what: whatOf(tool) });
      // Limits that only narrow get the shadow check (never project_run_now or project_resume).
      if (tool === "project_set_limits" && narrowsLimits(params, settings.projectLimits?.(params.project))) {
        const fields = Object.fromEntries(Object.keys(params).sort().map((k) => [k, textOf(params[k])]));
        return withFriction(c, state, matrix, tool, "record", fields, Object.values(fields).join("\n"), { needTaint: false });
      }
      if (COVER[tool]) {
        const fields = fieldsOf(params);
        return widen(c, state, matrix, tool, fields, Object.values(fields).join("\n"));
      }
      return c;
    }

    // The tick drains the outbox; outside its automation the lines would be lost.
    case "cronOnly":
      return isCronSession(key) ? { verdict: "allow" } : { verdict: "block", reason: `${tool} runs only in its automation` };

    default:
      return { verdict: "block", reason: `${tool} isn't in Jorah's permission list yet` };
  }
}
