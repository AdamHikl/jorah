// jorah-guard v0 (docs/plan/p5-plan.md section 4). Runs before every tool call at a high priority,
// ahead of jorah-github's card. Fails closed: an error, an unreadable matrix or unreadable state
// blocks the call. It cannot see inside Claude Code jobs or Dreaming, and a compromised Gateway
// process beats it (4.7).

import { readFileSync } from "node:fs";
import { randomBytes } from "node:crypto";
import { dirname, join, posix } from "node:path";
import { homedir } from "node:os";
import { GuardState } from "./lib/state.js";
import { AuditLog, argsHash } from "./lib/audit.js";
import { dayEntries, doneLedger, summarizeDay, readTail } from "./lib/today.js";
import { agentRunRequester, checkSecondConfig, childSession, classify, decide, driveMarked, hudKind, localTime, isExtensionAgent, isHelperAgent, isHudThreadKey, ownMainChat, proactiveRun, resultSeeds, sessionState, speaker, typedByOwner, typedInOwnApp, shapedBackstop, viewBackstop, withNote } from "./lib/policy.js";
import { eligible, runSecondCheck, secondSettings, turnEligible } from "./lib/second.js";
import { appendMemoryLog, formatListing, memoryListing, readMemoryLog } from "./lib/memory.js";
import { findUrls, linkHygiene, normalise, onSiteAllowlist, ownTypedText, seenForms, strings, withoutTracking, writtenTokens } from "./lib/urls.js";
import { loadSites } from "./lib/sites.js";
import { CARD_TIMEOUT_MS, CardBook, EXPIRED_TEXT, callKey } from "./lib/cards.js";
import { isRoomChat, parseRooms, roomFor } from "./lib/rooms.js";
import { OwnerBook, checkOwnerRun, ownerLine, ownerSettings } from "./lib/owner-book.js";
import { laneAfter, laneBefore, laneLines, loadLanes } from "./lib/lane-shadow.js";
import { capPut, turnTable } from "./lib/turns.js";
import { packCard } from "./lib/pack-card.js";
import { ConvBook, SignalLog, anchorOf, classifyAdamText, hasLearnedLine, learnedText, learnModeText, learningDir, LEARN_ID, metricsFile, signalsFile, simhash } from "./lib/signals.js";

const PRIORITY = 1000;
// The hook's own budget (OpenClaw's default is 15 s, and a timeout blocks the call): the second
// check gives up after its own timeout (20 s by default) and shows the card, well inside this.
const HOOK_TIMEOUT_MS = 40000;

// onResolution (OpenClaw 2026.11.6, docs/plugins/hooks.md) gets the card's real outcome:
// "allow-once", "allow-always", "deny", "timeout" or "cancelled". An in-process card nobody answered
// comes back as "cancelled" with "no approval route" (lib/cards.js says how the guard tells them apart).
// timeoutReason is OpenClaw's text for a wait it does know timed out.
const toApproval = (d, onResolution) => ({
  requireApproval: {
    title: d.title,
    description: d.description,
    severity: d.severity ?? "critical",
    allowedDecisions: ["allow-once", "deny"],
    timeoutMs: CARD_TIMEOUT_MS,
    timeoutReason: EXPIRED_TEXT,
    pluginId: "jorah-guard",
    ...(typeof onResolution === "function" ? { onResolution } : {}),
  },
});

// A card's outcome as the log names it. Anything not known stays "unknown", with the raw value kept.
// "cancelled" (the run ended or the card was withdrawn) is kept apart from "expired" (memory fix 2).
// showCard uses CardBook.resolve, which also counts a "cancelled" after most of the wait as expired.
export const outcomeOf = (decision) =>
  decision === "allow-once" || decision === "allow-always" ? "approved" : decision === "deny" ? "denied"
    : decision === "timeout" ? "expired" : decision === "cancelled" ? "cancelled" : "unknown";

// A reminder's or loop's id from a tool result, for the "done without asking" ledger (memory fix 2).
// Only ids; nothing else of the result is kept. A cron job with no id in the result is logged as
// { noId: true }, never by its name: the name is Adam's own reminder wording, and the decision log
// keeps no argument values (final round, X51-X53).
// youtube_pack's v2 reply carries pack_step_sha256, in details or in its JSON text. null otherwise.
export function packStepOf(result) {
  const hex = (v) => (typeof v === "string" && /^[0-9a-f]{64}$/.test(v) ? v : null);
  const direct = hex(result?.details?.pack_step_sha256);
  if (direct) return direct;
  for (const c of Array.isArray(result?.content) ? result.content : []) {
    if (c?.type !== "text" || typeof c.text !== "string") continue;
    try { const v = hex(JSON.parse(c.text)?.pack_step_sha256); if (v) return v; } catch { /* not JSON */ }
  }
  return null;
}

export function refOf(tool, params, result) {
  const d = result?.details && typeof result.details === "object" ? result.details : result && typeof result === "object" ? result : {};
  const str = (v) => (typeof v === "string" && v.length > 0 ? v : null);
  if (tool === "cron") {
    if (params?.action !== "add") return null;
    const job = d.job && typeof d.job === "object" ? d.job : d;
    const jobId = str(job.jobId) ?? str(job.id) ?? str(d.jobId) ?? str(d.id);
    if (jobId) return { jobId: jobId.slice(0, 80) };
    return { noId: true };
  }
  if (tool === "loop_propose") { const id = str(d.id) ?? str(d.loop?.id); return id ? { loopId: id.slice(0, 20) } : null; }
  if (tool === "loop_done" || tool === "loop_drop") { const id = str(params?.id); return id ? { loopId: id.slice(0, 20) } : null; }
  return null;
}

// Adam's own chat for the memory listing's text (memory fix 2): main's own chats run by main (clean
// keys and HUD threads, ADR 0021), or a project room's own chat. Never a group, a channel or an
// unknown session: those get file:line only.
export function ownChatForText(settings, agentId, sessionKey) {
  if (typeof sessionKey !== "string" || /:(group|channel|thread|topic):/.test(sessionKey)) return false;
  return ownMainChat(settings, agentId, sessionKey) || isRoomChat(settings, agentId, sessionKey);
}

// Which lines jorah_recent may show as text (final round, review 1): its reply goes into a model's
// context, so even in an own chat only lines in the caller's own workspace: main sees main's files
// (logged by relative path), a room sees files under its own workspace. Every other line is
// file:line and the tag, and a caller that isn't an own chat sees no text at all. (/jorah-memory
// replies go to Adam, not a model, and show them all in his own chat.)
export function recentScope(settings, caller) {
  if (!caller || !ownChatForText(settings, caller.agentId ?? "main", caller.sessionKey)) return false;
  if (isRoomChat(settings, caller.agentId, caller.sessionKey)) {
    const ws = roomFor(settings, caller.agentId)?.workspace;
    if (typeof ws !== "string" || !ws) return false;
    const root = posix.normalize(ws).replace(/\/+$/, "");
    return (x) => String(x?.file ?? "").startsWith(`${root}/`);
  }
  return (caller.agentId ?? "main") === "main" ? (x) => !String(x?.file ?? "/").startsWith("/") : false;
}

// Where a memory file's text comes from: Jorah's own or a room's workspace only, so the guard never
// reads anything else. "" for a missing file, null for one that can't be read.
function fileReader(roots) {
  return (abs) => {
    const p = posix.normalize(String(abs ?? ""));
    if (!roots().some((r) => p.startsWith(`${r}/`))) return null;
    try { return readFileSync(p, "utf8"); } catch (e) { return e?.code === "ENOENT" ? "" : null; }
  };
}

// The project's current limits from the project registry (jorah-projects lib/registry.js), for
// "does project_set_limits only narrow". Unreadable or unknown: null, which never narrows.
const LIMIT_DEFAULTS = { runsPerDay: 3, minutesPerRun: 45, maxTurns: 200 };
function limitsReader(file) {
  return (name) => {
    try {
      const raw = JSON.parse(readFileSync(file, "utf8"));
      const e = raw?.[String(name ?? "").trim().toLowerCase()];
      if (!e || typeof e !== "object") return null;
      const out = { ...LIMIT_DEFAULTS };
      for (const k of Object.keys(LIMIT_DEFAULTS)) if (Number.isInteger(e.limits?.[k])) out[k] = e.limits[k];
      return out;
    } catch {
      return null;
    }
  };
}

// Hygiene for a link going up from a consult child: verified finds may be long (search-result shop
// links carry parameters), never carry a credential-like parameter or token.
const upHygienic = (u, matrix) => linkHygiene(u, { maxChars: matrix.urlSeenMaxChars ?? 1000, credentialParams: matrix.urlCredentialParams }) === null;
const REMOVED = "[link removed: not from a source you gave me]";

function promptText(prompt) {
  if (typeof prompt === "string") return prompt;
  if (Array.isArray(prompt)) return prompt.map((p) => (typeof p?.text === "string" ? p.text : strings(p).join("\n"))).join("\n");
  return strings(prompt).join("\n");
}

// Project rooms (lib/rooms.js, issue #37). No roomsFile: no rooms. A file that can't be read or
// parsed gives no rooms either, which is the safe side: a room's agent then gets main's rules for
// its own actions and its chat counts as not Adam's own (cards, no cross-repo push).
function loadRooms(file, mainWorkspace) {
  if (!file) return { rooms: new Map(), errors: [] };
  try {
    return parseRooms(JSON.parse(readFileSync(file, "utf8")), { mainWorkspace });
  } catch (e) {
    return { rooms: new Map(), errors: [`rooms file unreadable: ${e?.code ?? e?.name ?? "error"}`] };
  }
}

// A matrix that fails checkSecondConfig (an R8 kind set to enforced, say) is refused like an
// unreadable one, so every call blocks until it is fixed: the guard fails closed, never open.
export function loadMatrix(file, warn = () => {}) {
  try {
    const m = JSON.parse(readFileSync(file, "utf8"));
    if (!m || m.version !== 1) return null;
    const bad = checkSecondConfig(m);
    if (bad.length > 0) {
      warn(`jorah-guard: permission matrix refused, every call blocks until it is fixed: ${bad.join("; ")}`);
      return null;
    }
    return m;
  } catch {
    return null;
  }
}

export default {
  id: "jorah-guard",
  name: "Jorah guard",
  description: "Taint, write confirmations, a URL rule, voice rules and a freeze for Jorah's tools.",
  register(api) {
    const cfg = api.pluginConfig ?? {};
    const stateDir = cfg.stateDir ?? join(homedir(), ".jorah-guard");
    const settings = {
      workspace: cfg.workspace ?? join(homedir(), "workspace"),
      cleanSessionKeys: cfg.cleanSessionKeys ?? ["agent:main:main"],
      // ADR 0011 (Adam, 2026-11-26): typing in the Mac HUD counts as Adam's own chat. false = off.
      hudTypingIsAdam: cfg.hudTypingIsAdam !== false,
      // ADR 0021 (Adam, 2026-12-08): a HUD thread agent:main:hud:<uuid> is Adam's own chat like Main. false = off.
      hudThreads: cfg.hudThreads !== false,
    };
    // Read once: a new room needs a Gateway restart anyway (its agents.entries change).
    const loadedRooms = loadRooms(cfg.roomsFile, settings.workspace);
    settings.rooms = loadedRooms.rooms;
    if (loadedRooms.errors.length) api.logger.warn(`jorah-guard: rooms: ${loadedRooms.errors.join("; ")}`);
    const roots = () => [settings.workspace, ...[...settings.rooms.values()].map((r) => r?.workspace)]
      .filter((w) => typeof w === "string" && w.startsWith("/")).map((w) => posix.normalize(w).replace(/\/+$/, ""));
    settings.readFile = fileReader(roots);
    settings.packCard = (slug) => packCard(settings.workspace, slug);
    settings.projectLimits = limitsReader(cfg.projectsFile ?? "/home/jorah/.config/jorah-projects/projects.json");
    const matrixFile = cfg.matrixFile ?? "/opt/jorah/config/permission-matrix.json";
    // Site readers (lib/sites.js): the site files and the private file, re-read every 30 s so a new
    // site needs no restart. A broken file disables only that site; errors are logged once each.
    const sitesDir = cfg.sitesDir ?? "/opt/jorah/config/sites";
    const sitesPrivateFile = cfg.sitesPrivateFile ?? "/etc/jorah/sites.private.json";
    let sitesCache = { at: 0, value: new Map(), errors: "" };
    settings.sites = () => {
      if (Date.now() - sitesCache.at < 30000) return sitesCache.value;
      const { sites, errors } = loadSites({ dir: sitesDir, privateFile: sitesPrivateFile, allowTest: cfg.allowTestSites === true });
      const e = errors.join("; ");
      if (e && e !== sitesCache.errors) api.logger.warn(`jorah-guard: sites: ${e}`);
      sitesCache = { at: Date.now(), value: sites, errors: e };
      return sites;
    };
    const state = new GuardState(stateDir);
    const audit = new AuditLog(join(stateDir, "decisions.jsonl"));
    // Learning signals (lib/signals.js, docs/plan/15-self-learning.md L1): ids and enums only, never
    // text. A failed write is counted (signals.failed) and never reaches a hook.
    const signals = new SignalLog({ file: signalsFile(cfg) });
    const signal = (row) => { try { return signals.write(row); } catch { signals.failed++; return false; } };
    // Which conversation (the span between resets) each session key is in (amendments 2026-12-07).
    let convs;
    try { convs = new ConvBook({ file: join(dirname(signalsFile(cfg)), "conversations.json") }); } catch { convs = new ConvBook({}); }
    // Every approved, denied, expired or undone card becomes a "card" signal (13-autonomy §9.3).
    const cards = new CardBook({ onOutcome: (o) => signal({ kind: "card", source: "guard", agent: o.agent, ...ids(o.session), turn: o.run, card_class: o.cls, outcome: o.outcome, taint: taintOf(o.session, o.run, o.agent) }) });
    // The signed owner line (R1, ADR 0015). Off without ownerLineKey: no Gateway method, no check,
    // nothing logged, exactly as before. With a key the default is shadow: the result is logged and
    // counted in /jorah-today, and ADR 0011 keeps deciding. "enforce" is its own setting.
    const ownerCfg = ownerSettings(cfg);
    if (ownerCfg.keyRefused) api.logger.warn("jorah-guard: ownerLineKey doesn't parse as an Ed25519 public key, so the owner line is off");
    const ownerBook = new OwnerBook();
    if (ownerCfg.on && typeof api.registerGatewayMethod === "function") {
      // The handler's shape on OpenClaw 2026.11.6 is unproven (ADR 0015 point 2): it answers through
      // respond(ok, payload, error) when the Gateway passes one, and returns the answer as well.
      api.registerGatewayMethod("jorah-guard.owner.line", (opts) => {
        let answer;
        try {
          const params = opts && typeof opts === "object" && "params" in opts ? opts.params : opts;
          const r = ownerBook.add(params, Date.now());
          answer = r.ok ? { ok: true } : { ok: false, error: r.error };
        } catch {
          answer = { ok: false, error: "guard error" };
        }
        if (typeof opts?.respond === "function") {
          if (answer.ok) opts.respond(true, { ok: true });
          else opts.respond(false, undefined, { code: "INVALID_REQUEST", message: answer.error });
        }
        return answer;
      }, { scope: "operator.write" });
    }
    const ownerCounter = { get: () => state.ownerCounter(), set: (n) => state.setOwnerCounter(n) };
    let refusedWhy = null;
    const readMatrix = () => loadMatrix(matrixFile, (why) => { if (why !== refusedWhy) { refusedWhy = why; api.logger.warn(why); } });
    let matrix = readMatrix();
    // R5 lanes, shadow only (lib/lane-shadow.js): read once, like the rooms. Unset: nothing runs.
    const lanes = loadLanes(cfg.lanesFile, matrix);
    if (lanes.state === "refused") api.logger.warn(`jorah-guard: lanes file refused, lanes stay unknown (shadow, nothing blocked): ${lanes.errors.slice(0, 5).join("; ")}`);

    // The log never holds argument values: URLs in a reason (which may carry data) become <url>.
    const redact = (s) => (s == null ? null : String(s).replace(/\b(?:[a-z][a-z0-9+.-]*:\/\/|file:|data:|javascript:)[^\s,)]+/gi, "<url>").slice(0, 200));
    const log = (entry) => {
      try { audit.write({ ...entry, reason: redact(entry.reason) }); } catch (e) { api.logger.warn(`jorah-guard: audit write failed: ${e?.message}`); }
    };
    // Plan 15 §7 item 11: marks of clean children that finished before their parent's current
    // conversation started no longer count for it (they answered into an earlier one). Once per
    // load; a second load finds nothing. One log line, a count and no ids.
    try {
      const n = state.endStaleMarks((k) => convs.startOf(k));
      if (n > 0) log({ tool: "startup", verdict: "stale-marks", reason: `ended ${n} clean-child mark(s) from earlier conversations` });
    } catch (e) {
      api.logger.warn(`jorah-guard: stale marks: ${e?.message}`);
    }
    // memory-writes.jsonl (memory contract R9): one row per memory line written, never its text.
    const memoryLog = join(stateDir, "memory-writes.jsonl");
    const logMemory = (rows, entry, verifiedBy) => {
      if (!rows?.length) return;
      const ts = new Date().toISOString();
      try {
        appendMemoryLog(memoryLog, rows.map((r) => ({
          ts, file: r.file, lineSha256: r.lineSha256, tag: r.tag ?? null, ...(r.op ? { op: r.op } : {}),
          verifiedBy: verifiedBy ?? r.verifiedBy, sessionKey: entry.session ?? null, from: entry.from ?? null,
        })));
      } catch (e) {
        api.logger.warn(`jorah-guard: memory log write failed: ${e?.message}`);
      }
    };
    // A logged memory file: relative to Jorah's workspace, or absolute for a room's (policy.js).
    const memoryFileReader = (file) => settings.readFile(String(file).startsWith("/") ? file : posix.join(settings.workspace, file));
    // A card with its id in the log and its real outcome logged when Adam answers (or it expires).
    // An approved memory card logs its lines as verifiedBy "card".
    // Each card is also kept in `cards` (lib/cards.js): an expiry is logged as "expired" and told to
    // the agent, and an identical call while it waits raises no second card.
    const showCard = (d, entry, key = null, runId = null) => {
      const cardId = entry.cardId;
      const pending = d.memoryPending ?? d.memory?.rows ?? null;
      cards.raise({ cardId, key, run: runId, session: entry.session, call: entry.call, title: d.title, cls: matrix ? classify(matrix, entry.tool) : null, agent: entry.agent });
      return toApproval(d, (decision) => {
        const { outcome, waitedMs } = cards.resolve(cardId, decision);
        log({ kind: "outcome", verdict: "outcome", cardId, outcome, decision: typeof decision === "string" ? decision.slice(0, 20) : null, waitedS: waitedMs === null ? undefined : Math.round(waitedMs / 1000), tool: entry.tool, session: entry.session });
        if (outcome === "approved" && pending) logMemory(pending, entry, "card");
      });
    };
    const view = {
      taintOf: (k) => state.taintOf(k),
      hasSeen: (k, u) => state.hasSeen(k, u),
      typedSeen: (k, u) => state.typedSeen(k, u),
      wordsOf: (k) => state.wordsOf(k),
      typedOf: (k) => state.typedOf(k),
      readRepos: (k) => state.readRepos(k),
      countAcp: (k) => state.countAcp(k),
      countAcpFollowups: (k) => state.countAcpFollowups(k),
      ownAcpChild: (child, parent) => state.ownAcpChild(child, parent),
      frozen: () => state.frozen(),
      careful: () => state.careful(),
      parentOf: (k) => state.parentOf(k),
      cleanChild: (k) => state.cleanChild(k),
      // A spoken turn in this chat's current conversation: memory writes only (memoryDecision).
      spokeIn: (k) => state.spokeIn(k, convOf(k)),
      // Memory lines this chat added in the last 24 hours and hasn't removed since ("forget it", R8).
      ownAdds: (k) => {
        const own = new Set();
        if (typeof k !== "string" || !k) return own;
        const since = Date.now() - 86400000;
        for (const r of readMemoryLog(memoryLog).rows) {
          if (r?.sessionKey !== k || typeof r.lineSha256 !== "string" || typeof r.file !== "string") continue;
          const id = `${r.file}\n${r.lineSha256}`;
          if (r.op === "remove") own.delete(id);
          else if (Date.parse(r.ts) >= since) own.add(id);
        }
        return own;
      },
    };
    // Spawns of an extension agent waiting for their child's key: toolCallId -> how clean the
    // asking chat was at that moment (before this spawn marked it "worker result").
    const extensionSpawns = new Map();
    // youtube_pack call id -> the pack.json sha its card showed (null: unreadable).
    const packSteps = new Map();

    // MCP tools called through the search wrapper arrive without a requester (P5.4, agentmemory on
    // jorah-dev), though the same run's other calls carry one. The run id is set by the Gateway, not
    // the model, so a missing requester is taken from the same run; with no match it stays missing.
    // These run maps are the process's one shared table (lib/turns.js): every registration of the
    // guard writes the same maps, and jorah-github reads them for its push card.
    const turnMaps = turnTable().maps;
    const runs = turnMaps.runs; // runId -> requester
    const remember = (ctx) => {
      if (!ctx?.runId || !ctx?.requester) return;
      capPut(runs, ctx.runId, ctx.requester);
    };
    const withRequester = (ctx) =>
      ctx && !ctx.requester && ctx.runId && runs.has(ctx.runId) ? { ...ctx, requester: runs.get(ctx.runId) } : ctx;
    // OpenClaw 2026.11.6 (live 2026-11-22) puts a requester on tool_search calls but not on most
    // others (read, write, project tools; guard log 2026-11-22 to 11-26), so a run that never used
    // tool_search was sorted as "none". before_agent_run rebuilds the run's requester
    // (agentRunRequester) and its tool calls take it by run id. Each run start sets or clears the
    // entry, so a run id seen again never keeps an older run's requester.
    const rememberRun = (runId, requester) => {
      if (typeof runId !== "string" || !runId) return;
      runs.delete(runId);
      if (!requester) return;
      capPut(runs, runId, requester);
    };
    const isChild = (key) => childSession(key, (k) => state.parentOf(k));

    // The run's trigger ("user", "heartbeat", "cron", ...) reaches before_agent_run but not
    // before_tool_call (OpenClaw 2026.10.9), so it is kept per run id, which the Gateway sets.
    const triggers = turnMaps.triggers; // runId -> trigger
    const rememberTrigger = (ctx) => {
      if (!ctx?.runId || typeof ctx.trigger !== "string") return;
      capPut(triggers, ctx.runId, ctx.trigger.slice(0, 40));
    };

    // Spoken-turn marker for webchat turns (2026-11-22): OpenClaw 2026.10.9 refuses plugin approval
    // cards from "voice", so jorah-voice and jorah-phone send x-openclaw-message-channel: "webchat"
    // with a prompt starting with "[Spoken turn.". Remember it per runId (or sessionKey when runId
    // is absent) and clear it on the next before_agent_run for that session. Typing the marker by
    // hand only changes wording, because voice and webchat get the same checks.
    const spokenRuns = new Set(); // runIds for spoken webchat turns
    const spokenSessions = new Set(); // sessionKeys for spoken webchat turns without a runId
    const sessionSpokenRun = new Map(); // sessionKey -> last spoken runId
    const capSet = (set, value) => {
      set.add(value);
      if (set.size > 500) set.delete(set.values().next().value);
    };
    const clearSpoken = (key) => {
      if (!key) return;
      spokenSessions.delete(key);
      const prevRun = sessionSpokenRun.get(key);
      if (prevRun) {
        spokenRuns.delete(prevRun);
        sessionSpokenRun.delete(key);
      }
    };
    const rememberSpoken = (ctx, key, spoken) => {
      clearSpoken(key);
      if (!spoken) return;
      if (ctx?.runId) {
        capSet(spokenRuns, ctx.runId);
        if (key) {
          sessionSpokenRun.set(key, ctx.runId);
          if (sessionSpokenRun.size > 500) sessionSpokenRun.delete(sessionSpokenRun.keys().next().value);
        }
      } else if (key) {
        capSet(spokenSessions, key);
      }
    };
    // How each webchat run was sorted in before_agent_run (ADR 0011): "typed" (Adam in the HUD),
    // "spoken", "drive", "background", "http" or "unknown". Tool calls take it by run id; a run missing here
    // (never seen, or forgotten after 500 newer ones) is not Adam's typing.
    // Each run start sets or clears its entries, so a run id seen again keeps no older sort.
    const hudRuns = turnMaps.hud; // runId -> kind
    const rememberHud = (runId, kind) => {
      if (typeof runId !== "string" || !runId) return;
      hudRuns.delete(runId);
      if (kind) capPut(hudRuns, runId, kind);
    };
    // Webchat runs with HUD drive mode's marker near the start, even when hudKind said "spoken".
    // jorah-github reads all of these through the shared table (lib/turns.js, v2): only a run the
    // guard placed as one of R3's sources may push without a card; anything else keeps it.
    const driveRuns = turnMaps.drive;
    // The line as sent, by run id. OpenClaw 2026.11.6 gives before_agent_run the prompt with other
    // plugins' context around it (cli-runner promptForHooks: memory-core's standing intents and
    // active memory before the line, runtime context and part of the system prompt after), so a
    // drive or spoken marker could sit past where hudKind looks, and the text held more than Adam
    // typed (live drive test, 2026-11-26: a drive line was logged "hud-typed"). before_prompt_build
    // runs first with the line as sent. Each before_agent_run takes its run's line once; a webchat
    // run without one (a side question, a control operation, a path that skips the hook) is never
    // typing.
    const sentPrompts = new Map(); // runId -> prompt as sent
    const takeSent = (runId) => {
      if (typeof runId !== "string" || !sentPrompts.has(runId)) return undefined;
      const text = sentPrompts.get(runId);
      sentPrompts.delete(runId);
      return text;
    };

    const isSpokenRun = (ctx) =>
      Boolean((ctx?.runId && spokenRuns.has(ctx.runId)) || (ctx?.sessionKey && spokenSessions.has(ctx.sessionKey)));

    // ---- Learning signals: what the guard already knows about a session, as the contract's taint.
    // A signal names the transcript by OpenClaw's sessionId when the guard has seen it (a daily or
    // idle reset starts a new id under the same key; /new and /reset keep the id and record a reset
    // boundary), else by the session key.
    const sessionIds = new Map(); // sessionKey -> sessionId
    const noteSessionId = (key, id) => { if (typeof key === "string" && key && typeof id === "string" && id) capPut(sessionIds, key, id); };
    const sessionOf = (key) => (typeof key === "string" ? sessionIds.get(key) ?? key : null);
    // A signal's session ids: `session` is the sessionId when known (else the key), `session_key`
    // always the key, `session_id` the sessionId only when the guard saw it (L3 reads by it), `conv`
    // the conversation within it (null without a sessionId: L3 then never auto-applies from it).
    const convOf = (key) => {
      try { return typeof key === "string" ? convs.current(key, sessionIds.get(key)) : null; } catch { return null; }
    };
    const ids = (key) => ({
      session: sessionOf(key),
      session_key: typeof key === "string" && key ? key : null,
      session_id: typeof key === "string" ? sessionIds.get(key) ?? null : null,
      conv: convOf(key),
    });
    const taintOf = (key, runId, agent) => {
      const t = [];
      try {
        if (key && state.taintOf(key)?.tainted === true) t.push("outside_text");
        if ((runId && (spokenRuns.has(runId) || hudRuns.get(runId) === "spoken")) || (key && spokenSessions.has(key))) t.push("spoken");
        const trig = runId ? triggers.get(runId) : null;
        if (trig === "cron" || trig === "heartbeat" || (typeof key === "string" && /:cron:/.test(key))) t.push("cron");
        if (trig === "hook" || trig === "webhook" || (typeof key === "string" && /:hook:/.test(key))) t.push("hook");
        const child = typeof key === "string" && (isChild(key) || /:subagent:/.test(key));
        if (child) t.push("subagent");
        // Sandbox mode "non-main": every session but the agent's own :main one runs sandboxed (an old
        // dashboard chat), except a HUD thread, which the HUD opts out of the sandbox (ADR 0021).
        const hudThread = agent === "main" && settings.hudThreads !== false && isHudThreadKey(key);
        if (!child && !hudThread && typeof key === "string" && typeof agent === "string" && key.startsWith("agent:") && key !== `agent:${agent}:main`) t.push("sandboxed");
      } catch { /* an unknown taint stays out; the reflector also reads OpenClaw's own session store */ }
      return t;
    };
    // One session_taint row per session the first time each taint shows.
    const taintSeen = new Map(); // session -> Set of taints already written
    const noteTaint = (key, runId, agent) => {
      const session = sessionOf(key);
      if (!session) return;
      const t = taintOf(key, runId, agent);
      const seen = taintSeen.get(session) ?? new Set();
      if (t.every((x) => seen.has(x))) return;
      t.forEach((x) => seen.add(x));
      capPut(taintSeen, session, seen);
      signal({ kind: "session_taint", source: "guard", agent, ...ids(key), turn: runId, taint: t });
    };
    const correctedRuns = new Set(); // runIds that already wrote a correction (or undo/forget)
    const learnedAt = new Map(); // sessionKey -> when a "learned" signal was last written
    // A correction, undo or forget in Adam's own line. The words are read here and dropped: only the
    // kind and, for a correction, the simhash are written.
    const learnFromTurn = (ctx, key, text, source) => {
      if (!source || typeof text !== "string") return;
      const own = text.replace(/^\s*\[Spoken turn[^\]]*\]\s*/i, "");
      const kind = classifyAdamText(own);
      if (!kind) return;
      if (typeof ctx?.runId === "string" && ctx.runId) capSet(correctedRuns, ctx.runId);
      signal({ kind, source, agent: ctx?.agentId, ...ids(key), turn: ctx?.runId, simhash: kind === "correction" ? simhash(own) : null, taint: taintOf(key, ctx?.runId, ctx?.agentId) });
    };
    // One "turn" row per Adam turn to main (typed or spoken), at most once a run: the metrics'
    // denominator. No text; the same ids as every other row.
    const turnRuns = new Set();
    const noteTurn = (ctx, key, source) => {
      if (source !== "adam-typed" && source !== "adam-spoken") return;
      if (ctx?.agentId !== "main") return;
      if (typeof ctx?.runId === "string" && ctx.runId) {
        if (turnRuns.has(ctx.runId)) return;
        capSet(turnRuns, ctx.runId);
      }
      signal({ kind: "turn", source, agent: ctx.agentId, ...ids(key), turn: ctx?.runId, taint: taintOf(key, ctx?.runId, ctx?.agentId) });
    };
    const isSkillWrite = (tool, params) => tool === "skill_workshop" && typeof params?.action === "string" && params.action !== ""
      && !(matrix?.readActions ?? []).includes(params.action);

    // Calls the guard blocked: their result (if the Gateway reports one) holds the refusal, which
    // quotes the URL, so it never adds seen URLs.
    // jorah_recent's callers by tool call id (set in before_tool_call, taken once by the tool).
    const recentCallers = new Map();
    const noteRecentCaller = (id, ctx) => {
      if (typeof id !== "string") return;
      recentCallers.set(id, { sessionKey: ctx?.sessionKey ?? null, agentId: ctx?.agentId ?? null });
      if (recentCallers.size > 100) recentCallers.delete(recentCallers.keys().next().value);
    };
    const takeRecentCaller = (id) => {
      const c = typeof id === "string" ? recentCallers.get(id) : undefined;
      if (c) recentCallers.delete(id);
      return c ?? null;
    };
    const recentText = (caller) => {
      const withText = recentScope(settings, caller);
      const out = [];
      let memory;
      try {
        memory = readMemoryLog(memoryLog);
        const list = memoryListing({ rows: memory.rows, readFile: memoryFileReader });
        out.push(formatListing(list, { missing: memory.missing, withText }));
        if (memory.bad) out.push(`${memory.bad} memory log line${memory.bad === 1 ? "" : "s"} couldn't be read.`);
      } catch (e) {
        memory = { unreadable: true, rows: [] };
        out.push(`The memory log couldn't be read (${String(e?.code ?? e?.message ?? e).slice(0, 60)}), so recent memory lines are unknown.`);
      }
      try {
        const tail = readTail(join(stateDir, "decisions.jsonl"));
        if (tail.missing) out.push("No decision log yet, so what Jorah did alone today is unknown.");
        else if (!matrix) out.push("The permission list is unreadable, so today's actions can't be sorted.");
        else {
          const { today, entries, refs, unreadable } = dayEntries(tail);
          const ledger = doneLedger({ entries, matrix, memory, readFile: memoryFileReader, today, refs });
          out.push(...(ledger.length ? ledger : ["Done without asking today: nothing."]));
          if (tail.cut) out.push("Only the last 4 MB of the log were read, so earlier calls today may be missing.");
          if (unreadable) out.push(`${unreadable} log line${unreadable === 1 ? "" : "s"} couldn't be read.`);
        }
      } catch (e) {
        out.push(`The guard's log couldn't be read (${String(e?.message ?? e).slice(0, 80)}), so today's actions are unknown.`);
      }
      return out.join("\n");
    };
    const blockedCalls = new Set();
    const noteBlocked = (id) => {
      if (typeof id !== "string") return;
      blockedCalls.add(id);
      if (blockedCalls.size > 500) blockedCalls.delete(blockedCalls.values().next().value);
    };

    api.on("before_tool_call", (event, rawCtx) => {
      const tool = event?.toolName;
      remember(rawCtx);
      const ctx = withRequester(rawCtx);
      try {
        state.enter(ctx?.sessionKey, ctx?.sessionId);
        if (!matrix) matrix = readMatrix();
        const run = { trigger: (ctx?.runId && triggers.get(ctx.runId)) || null, voice: isSpokenRun(ctx), hud: (ctx?.runId && hudRuns.get(ctx.runId)) || null, child: isChild(ctx?.sessionKey) };
        const before = sessionState(view, ctx ?? {}, settings, run, matrix ?? {});
        const taintedBefore = before.tainted;
        const d = decide({ tool, params: event?.params ?? {}, ctx: ctx ?? {}, derivedPaths: event?.derivedPaths, matrix, view, settings, run });
        const spawnCall = event?.toolCallId ?? ctx?.toolCallId;
        let cleanSpawn = false;
        if (tool === "sessions_spawn" && matrix && isExtensionAgent(matrix, event?.params?.agentId) && d.verdict !== "block" && typeof spawnCall === "string") {
          const pro = proactiveRun({ ctx: ctx ?? {}, run, matrix, parentOf: (k) => state.parentOf(k), settings });
          cleanSpawn = !taintedBefore && !pro.proactive;
          extensionSpawns.set(spawnCall, { clean: cleanSpawn, why: taintedBefore ? before.source : pro.why });
          if (extensionSpawns.size > 200) extensionSpawns.delete(extensionSpawns.keys().next().value);
        }
        if (tool === "youtube_pack" && "packStep" in d && typeof spawnCall === "string") {
          packSteps.set(spawnCall, d.packStep);
          if (packSteps.size > 200) packSteps.delete(packSteps.keys().next().value);
        }
        // Record before the tool runs, so its output can never arrive in a session still marked clean.
        // A clean extension spawn is the exception: its answer marks this chat only once the child
        // reads outside text (State.taintedChildOf), or now in after_tool_call if it isn't marked clean.
        if (d.taint && d.verdict !== "block" && !cleanSpawn) state.markTainted(ctx?.sessionKey, d.taint);
        if (d.readRepo && d.verdict !== "block") state.markReadPrivateRepo(ctx?.sessionKey, d.readRepo);
        // What the model writes after outside text may come back in a later result (a page that
        // echoes a search, the shared browser): remember it so it is never taken as seen.
        // A brief to a consult agent is recorded whatever the taint: what the child finds may go up
        // to this chat (issue #13), so a URL main wrote in the brief must never come back as found.
        const brief = tool === "sessions_spawn" && !!matrix && isHelperAgent(matrix, event?.params?.agentId);
        if ((taintedBefore || brief) && d.verdict !== "block") state.addWritten(ctx?.sessionKey, writtenTokens(event?.params ?? {}));
        if (d.verdict === "block") noteBlocked(event?.toolCallId ?? ctx?.toolCallId);
        if (tool === "jorah_recent") noteRecentCaller(event?.toolCallId ?? ctx?.toolCallId, ctx);
        // For the review: how the sender was classed, and the channel's name only (never ids).
        const who = speaker(ctx ?? {}, settings, run);
        // A skill change that follows Adam's own typed turn counts as his correction (plan 15 L1),
        // once per run, unless the turn's words already gave one.
        if (d.verdict !== "block" && who.typedByOwner && isSkillWrite(tool, event?.params) && typeof ctx?.runId === "string" && !correctedRuns.has(ctx.runId)) {
          capSet(correctedRuns, ctx.runId);
          signal({ kind: "correction", source: "adam-typed", agent: ctx?.agentId, ...ids(ctx?.sessionKey), turn: ctx.runId, skill: event?.params?.name, simhash: simhash(state.wordsOf(ctx?.sessionKey) ?? ""), taint: taintOf(ctx?.sessionKey, ctx.runId, ctx?.agentId) });
        }
        noteTaint(ctx?.sessionKey, ctx?.runId, ctx?.agentId);
        // A call nobody can be named for says why (memory contract); it stays untrusted either way.
        const unknownWhy = () => (!ctx?.runId ? "no run id" : !triggers.has(ctx.runId) && !runs.has(ctx.runId) ? "unseen run id" : `no requester (${run.trigger ?? "unknown"} run)`);
        const from = who.voice ? "voice" : who.drive ? "drive"
          : who.webchat ? (who.typedByOwner ? "hud-typed" : run.hud === "unknown" ? "unknown:no before_prompt_build line" : "webchat")
          // A channel-less owner turn (the CLI) is "cli-owner": only a named channel is Adam's typing.
          : who.typedByOwner ? (ctx?.requester?.channel ? "adam-typed" : "cli-owner") : ctx?.requester ? "other" : `unknown:${unknownWhy()}`;
        const entry = { session: ctx?.sessionKey ?? null, agent: ctx?.agentId ?? null, call: ctx?.toolCallId ?? null, from, channel: ctx?.requester?.channel ?? null, trigger: run.trigger, tool, verdict: d.verdict, reason: d.reason ?? d.title ?? null, args: argsHash(event?.params), readAction: (matrix?.readActions ?? []).includes(event?.params?.action) || undefined };
        if (d.verdict === "confirm") entry.cardId = randomBytes(6).toString("hex");
        // R5 in shadow: a row beside the verdict saying what the lane rule would have refused.
        // It never changes the verdict.
        if (lanes.state === "on") {
          try {
            const l = laneBefore({ registry: lanes.registry, tool, params: event?.params ?? {}, derivedPaths: event?.derivedPaths, ctx: ctx ?? {}, run, settings, matrix: matrix ?? {} });
            if (l.would.length) log({ kind: "lane", verdict: "lane", session: entry.session, agent: entry.agent, call: entry.call, tool, job: l.job, lane: l.label, would: l.would.map((w) => w.rule), reason: l.would.map((w) => w.why).join("; "), guard: d.verdict });
          } catch (e) {
            api.logger.warn(`jorah-guard: lane check: ${e?.message}`);
          }
        }
        // A call that would card and is the same as one whose card waits, was just approved or just
        // expired raises no second card (lib/cards.js dupOf says why each is refused, not run).
        const dupKey = d.verdict === "confirm" ? callKey(ctx?.sessionKey, tool, event?.params) : null;
        const dup = cards.dupOf(dupKey, ctx?.runId);
        if (dup) {
          const { cardId, ...rest } = entry;
          log({ ...rest, verdict: "block", reason: `duplicate of card ${dup.cardId} (${dup.state})`, dupOf: dup.cardId });
          noteBlocked(event?.toolCallId ?? ctx?.toolCallId);
          return { block: true, blockReason: `jorah-guard: ${dup.reason}` };
        }
        // The second check (lib/second.js): a card that only outside text caused, in Adam's own
        // typed turn, goes to a separate model first. Pass: the call runs and the log says so.
        // Anything else: the same card, with the reason in front.
        const sc = secondSettings(matrix);
        const key = ctx?.sessionKey;
        const hasModel = typeof api.runtime?.llm?.complete === "function";
        const turnOk = () => turnEligible({
          before, typed: state.typedOf(key), careful: state.careful(), frozen: state.frozen(),
          proactive: proactiveRun({ ctx: ctx ?? {}, run, matrix: matrix ?? {}, parentOf: (k) => state.parentOf(k), settings }),
        });
        const check = (kind, fields, text, cwd) => runSecondCheck({
          complete: (req) => api.runtime.llm.complete(req), kind, tool, fields, text, cwd,
          typed: state.typedOf(key), typedSeen: (u) => state.typedSeen(key, u), settings: sc,
          selfRepos: matrix?.selfRepos ?? [], workspace: settings.workspace,
        });
        // Card friction in SHADOW mode: the card shows now; the check runs beside it and only logs
        // whether it would have passed. It never allows anything.
        if (d.verdict === "confirm" && d.second?.shadow) {
          const s2 = d.second;
          log({ ...entry, shadow: s2.shadow });
          const skipped = !sc.enabled ? "second check off" : !hasModel ? "no model" : !turnOk() ? "not Adam's own typed turn" : null;
          // The card's own row (above) and its outcome row share cardId with this one, so
          // /jorah-today can set the would-be verdict beside Adam's choice (R6).
          const shadowRow = { kind: "shadow", verdict: "shadow", tool, cardId: entry.cardId, session: entry.session, shadow: s2.shadow, ...(s2.cover ? { cover: s2.cover } : {}) };
          if (skipped) log({ ...shadowRow, wouldPass: null, skipped });
          else {
            Promise.resolve().then(() => check(s2.kind, s2.fields, s2.text, s2.cwd))
              .then((r) => log({ ...shadowRow, wouldPass: r.pass === true, stage: r.stage ?? "model" }))
              .catch(() => log({ ...shadowRow, wouldPass: null, skipped: "check error" }));
          }
          return showCard(d, entry, dupKey, ctx?.runId);
        }
        // R2b: an adam-said line that isn't in Adam's typed words, in his own clean typed turn, goes
        // to the second check as "a faithful statement of what Adam said?". Pass: the write runs.
        if (d.verdict === "block" && d.verify && sc.enabled && hasModel && (sc.kinds ?? []).includes("adam-said line") && turnOk()) {
          const v = d.verify;
          return (async () => {
            try {
              const r = await check("adam-said line", { File: v.files.join(", "), Line: v.lines.join("\n") }, v.lines.join("\n"));
              if (r.pass) {
                // Never r.reason here: the model's sentence often restates the memory line (R9).
                log({ ...entry, verdict: "allow", reason: "second check passed (adam-said line)", second: "pass", secondBy: r.owner ?? undefined, secondModel: r.model ?? undefined });
                logMemory(v.rows, entry);
                return undefined;
              }
              log({ ...entry, second: r.stage });
              noteBlocked(event?.toolCallId ?? ctx?.toolCallId);
              return { block: true, blockReason: `jorah-guard: ${d.reason}` };
            } catch {
              log({ ...entry, second: "error" });
              return { block: true, blockReason: `jorah-guard: ${d.reason}` };
            }
          })();
        }
        if (d.second && !d.second.shadow && eligible({
          d, before, settings: sc,
          proactive: proactiveRun({ ctx: ctx ?? {}, run, matrix: matrix ?? {}, parentOf: (k) => state.parentOf(k), settings }),
          careful: state.careful(), frozen: state.frozen(), typed: state.typedOf(key),
          hasModel: typeof api.runtime?.llm?.complete === "function",
        })) {
          const s2 = d.second;
          return (async () => {
            try {
              const r = await runSecondCheck({
                complete: (req) => api.runtime.llm.complete(req), kind: s2.kind, tool, fields: s2.fields, text: s2.text, cwd: s2.cwd,
                typed: state.typedOf(key), typedSeen: (u) => state.typedSeen(key, u), settings: sc,
                selfRepos: matrix?.selfRepos ?? [], workspace: settings.workspace,
              });
              // A memory check's reason often restates the line: it never goes in the log (R9).
              const why2 = s2.kind === "memory save" || d.memoryPending ? "" : `: ${r.reason}`;
              if (r.pass) {
                const { cardId, ...passed } = entry;
                log({ ...passed, verdict: "allow", reason: `second check passed (${s2.kind})${why2}`, second: "pass", secondBy: r.owner ?? undefined, secondModel: r.model ?? undefined, cover: s2.cover ?? undefined });
                if (d.memoryPending) logMemory(d.memoryPending, entry, "second");
                return undefined;
              }
              log({ ...entry, reason: `${d.title} (second check ${r.stage}${why2})`, second: r.stage });
              return showCard(withNote(d, `Second check didn't pass: ${r.reason}.`), entry, dupKey, ctx?.runId);
            } catch (e) {
              log({ ...entry, reason: `${d.title} (second check error: ${e?.message ?? e})`, second: "error" });
              return showCard(withNote(d, "Second check didn't run."), entry, dupKey, ctx?.runId);
            }
          })();
        }
        log(entry);
        if (d.verdict === "allow") {
          if (d.memory?.rows) logMemory(d.memory.rows, entry);
          return undefined;
        }
        if (d.verdict === "block") return { block: true, blockReason: `jorah-guard: ${d.reason}` };
        return showCard(d, entry, dupKey, ctx?.runId);
      } catch (error) {
        log({ session: ctx?.sessionKey ?? null, agent: ctx?.agentId ?? null, call: ctx?.toolCallId ?? null, tool, verdict: "block", reason: `guard error: ${error?.message ?? error}` });
        return { block: true, blockReason: "jorah-guard: the guard couldn't check this call, so it is blocked." };
      }
    }, { priority: PRIORITY, timeoutMs: cfg.hookTimeoutMs ?? HOOK_TIMEOUT_MS });

    // Collect URLs from outside readers' results (G-S2, policy.resultSeeds) and link spawned
    // children to their parent session.
    api.on("after_tool_call", (event, ctx) => {
      try {
        const key = ctx?.sessionKey;
        state.enter(key, ctx?.sessionId);
        const callId = event?.toolCallId ?? ctx?.toolCallId;
        const refused = event?.error != null || (typeof callId === "string" && blockedCalls.has(callId));
        // A card denied, expired or still waiting: the tool never ran, and its card row says so.
        const unapproved = event?.error != null && cards.unapproved(callId);
        if (event?.error != null) cards.failed(callId);
        // A tool that failed on its own (not a call the guard refused, nor one whose card wasn't
        // approved) is a tool_error signal: the tool's name only, never the error text.
        if (event?.error != null && !unapproved && !(typeof callId === "string" && blockedCalls.has(callId))) {
          signal({ kind: "tool_error", source: "tool", agent: ctx?.agentId, ...ids(key), turn: ctx?.runId, ref: event?.toolName, taint: taintOf(key, ctx?.runId, ctx?.agentId) });
        }
        // A skill change that went through is what Jorah's "💾 Learned:" line reports (workspace/AGENTS.md).
        if (!refused && isSkillWrite(event?.toolName, event?.params)) {
          if (typeof key === "string") capPut(learnedAt, key, Date.now());
          signal({ kind: "learned", source: "tool", agent: ctx?.agentId, ...ids(key), turn: ctx?.runId, skill: event?.params?.name, taint: taintOf(key, ctx?.runId, ctx?.agentId) });
        }
        if (!matrix) matrix = readMatrix();
        // Review fix 6: a clean-view toolbox_list was decided before it ran (policy.cleanView). If
        // its result isn't the clean view after all, mark the chat now. Only ever adds a mark.
        // The same for a shaped GitHub read (policy.shapedBackstop, 2026-11-27).
        const late = matrix && (viewBackstop({ tool: event?.toolName, params: event?.params ?? {}, result: event?.result, error: event?.error, matrix }) ??
          shapedBackstop({ tool: event?.toolName, result: event?.result, error: event?.error, matrix }));
        if (late) {
          state.markTainted(key, late);
          log({ session: key ?? null, agent: ctx?.agentId ?? null, call: callId ?? null, tool: event?.toolName, verdict: "late-mark", reason: late });
        }
        noteTaint(key, ctx?.runId, ctx?.agentId);
        if (!refused && lanes.state === "on") {
          try {
            const h = laneAfter({ registry: lanes.registry, tool: event?.toolName, result: event?.result });
            if (h && !h.ok) log({ kind: "lane", verdict: "lane", session: key ?? null, agent: ctx?.agentId ?? null, call: callId ?? null, tool: event?.toolName, would: ["handoff"], reason: h.why });
          } catch (e) {
            api.logger.warn(`jorah-guard: lane hand-off check: ${e?.message}`);
          }
        }
        // Director contract 6: the pack step the card showed against the one the plugin packed.
        // Detect and log only (a change between card and tool isn't prevented).
        if (event?.toolName === "youtube_pack" && typeof callId === "string" && packSteps.has(callId)) {
          const shown = packSteps.get(callId);
          packSteps.delete(callId);
          const built = refused ? null : packStepOf(event?.result);
          if (built && built !== shown) {
            log({ kind: "pack", session: key ?? null, agent: ctx?.agentId ?? null, call: callId, tool: "youtube_pack", verdict: "pack-mismatch",
              reason: `the card showed pack step ${shown ? shown.slice(0, 12) : "unreadable"}, the pack was built from ${built.slice(0, 12)}` });
          }
        }
        if (!refused) {
          const ref = refOf(event?.toolName, event?.params ?? {}, event?.result);
          if (ref && typeof callId === "string") log({ session: key ?? null, call: callId, tool: event?.toolName, verdict: "ref", ref });
        }
        if (!refused && matrix) {
          const urls = resultSeeds({ tool: event?.toolName, params: event?.params ?? {}, result: event?.result, matrix, wrote: (cores) => state.wrote(key, cores) });
          const forms = urls.flatMap(seenForms);
          state.addSeen(key, forms);
          // A consult child's (deep's) own finds count as seen in the chat that asked it, so the
          // shop and source links it reports survive the reply rule there (issue #13). Only links
          // that pass link hygiene go up; deep's own written words were already left out above.
          const parent = state.parentOf(key);
          if (parent && isHelperAgent(matrix, ctx?.agentId)) state.addSeen(parent, forms.filter((u) => upHygienic(u, matrix)));
        }
        const child = event?.result?.details?.childSessionKey;
        if (event?.toolName === "sessions_spawn" && typeof child === "string") {
          state.linkChild(child, key);
          if (event?.params?.runtime === "acp") state.linkAcpChild(child, key, event?.params?.cwd);
          const asked = typeof callId === "string" ? extensionSpawns.get(callId) : undefined;
          if (asked) {
            extensionSpawns.delete(callId);
            if (asked.clean && !refused) state.markCleanChild(child, key);
            else {
              state.markTainted(child, `asked from a chat that wasn't clean: ${asked.why}`);
              if (asked.clean) state.markTainted(key, "worker result");
            }
          } else if (matrix && isExtensionAgent(matrix, event?.params?.agentId)) {
            // No record of how clean the asking chat was: its answer marks this chat, as before.
            state.markTainted(key, "worker result");
          }
          if (matrix && isHelperAgent(matrix, event?.params?.agentId)) state.addSeen(key, state.ownOutsideSeen(child).filter((u) => upHygienic(u, matrix)));
        } else if (event?.toolName === "sessions_spawn" && typeof callId === "string" && extensionSpawns.get(callId)?.clean) {
          // A clean spawn whose result names no child: whatever it started can't be tracked.
          extensionSpawns.delete(callId);
          state.markTainted(key, "worker result");
        }
      } catch (e) {
        api.logger.warn(`jorah-guard: after_tool_call: ${e?.message}`);
      }
      return undefined;
    });

    // Records the line, and the only thing it adds to the prompt is the guard's own note about cards
    // of this chat that expired unanswered (lib/cards.js), told once.
    api.on("before_prompt_build", (event, ctx) => {
      let notes = [];
      try {
        notes = typeof ctx?.sessionKey === "string" ? cards.notices(ctx.sessionKey) : [];
      } catch (e) {
        api.logger.warn(`jorah-guard: before_prompt_build notes: ${e?.message}`);
      }
      try {
        const runId = ctx?.runId;
        if (typeof runId === "string" && runId) {
          sentPrompts.delete(runId);
          sentPrompts.set(runId, promptText(event?.prompt));
          if (sentPrompts.size > 100) sentPrompts.delete(sentPrompts.keys().next().value);
        }
      } catch (e) {
        api.logger.warn(`jorah-guard: before_prompt_build: ${e?.message}`);
      }
      return notes.length ? { prependContext: notes.join("\n") } : undefined;
    });

    // Adam's own words for this turn: URLs in them count as seen, and a memory line taken from them
    // saves without asking. Needs hooks.allowConversationAccess; without it every such save asks.
    api.on("before_agent_run", (event, ctx) => {
      try {
        const key = ctx?.sessionKey ?? event?.sessionKey;
        rememberTrigger(ctx);
        const r = agentRunRequester(event, ctx);
        rememberRun(ctx?.runId, r);
        state.enter(key, ctx?.sessionId ?? event?.sessionId);
        state.childRunning(key);
        noteSessionId(key, ctx?.sessionId ?? event?.sessionId);
        // The line as sent (before_prompt_build) when there is one, else the hook's prompt.
        const composed = promptText(event?.prompt);
        const sent = takeSent(ctx?.runId);
        const rawPrompt = sent ?? composed;
        // Only the text Adam typed: quoted messages and the chat window OpenClaw adds can hold
        // Jorah's own earlier words.
        const prompt = ownTypedText(rawPrompt);
        // Markers near the start, not only at it: OpenClaw may put an envelope such as a timestamp
        // or a metadata block first, so the typed text is checked too (ADR 0011). A marker near the
        // start of the composed prompt counts as well; it can only take trust away.
        const kind = r?.channel === "webchat"
          ? hudKind(ctx?.runId, [rawPrompt, prompt, composed, ownTypedText(composed)], ctx?.trigger) : null;
        let hud = kind === "typed" && sent === undefined ? "unknown" : kind;
        // R1: with a key, every webchat run's signature is checked and its reason code logged (never
        // the signature, the key or the text). Shadow: ADR 0011 still decides. Enforce: a typed line
        // that fails is "unsigned", which typedByOwner never counts as Adam's.
        if (ownerCfg.on && r?.channel === "webchat") {
          const o = checkOwnerRun({ book: ownerBook, runId: ctx?.runId, sent, key: ownerCfg.key, counter: ownerCounter, now: Date.now(), ownTyped: ownTypedText });
          log({ kind: "owner", verdict: "owner", session: key ?? null, agent: ctx?.agentId ?? null, mode: ownerCfg.mode, hud: hud ?? null, reason: o.reason, ...(o.retried ? { retried: true } : {}) });
          if (ownerCfg.mode === "enforce" && hud === "typed" && !o.owner) hud = "unsigned";
        }
        rememberHud(ctx?.runId, hud);
        if (typeof ctx?.runId === "string") driveRuns.delete(ctx.runId);
        if (r?.channel === "webchat" && typeof ctx?.runId === "string" && driveMarked([rawPrompt, prompt, composed, ownTypedText(composed)])) capSet(driveRuns, ctx.runId);
        rememberSpoken(ctx, key, hud === "spoken");
        // The per-run marker above ends with the run; the conversation keeps this one until a reset,
        // so a later memory flush still sees the spoken turn (memory writes only, not taint).
        // A failed save keeps the mark in memory (stricter) and the turn goes on.
        try {
          if (key && (hud === "spoken" || r?.channel === "voice")) state.markSpoken(key, convOf(key));
        } catch (e) { api.logger.warn(`jorah-guard: spoken mark: ${e?.message}`); }
        // Only Adam's own typed turns count (Telegram, the CLI, the HUD); voice, drive mode,
        // children and unknown senders don't.
        const ownTyped = typedByOwner(r, { hud, sessionKey: key, agentId: ctx?.agentId, child: isChild(key) }, settings);
        try {
          const adamSource = ownTyped ? "adam-typed" : hud === "spoken" && r?.channel === "webchat" ? "adam-spoken" : null;
          noteTurn(ctx, key, adamSource);
          learnFromTurn(ctx, key, prompt, adamSource);
          noteTaint(key, ctx?.runId, ctx?.agentId);
        } catch { signals.failed++; }
        if (!ownTyped) { state.setWords(key, ""); return undefined; }
        state.setWords(key, prompt);
        state.addTyped(key, prompt);
        state.addSeen(key, findUrls(prompt).flatMap(seenForms), "adam");
      } catch (e) {
        api.logger.warn(`jorah-guard: before_agent_run: ${e?.message}`);
      }
      return undefined;
    });

    // /new and /reset keep the sessionId but empty the context: start the chat's record again.
    // OpenClaw 2026.11.6 runs this hook for the /new and /reset commands and for the Gateway's
    // sessions.reset (the HUD's "+"), with the ending conversation's messages.
    api.on("before_reset", (event, ctx) => {
      try {
        const key = ctx?.sessionKey ?? event?.sessionKey;
        if (key) {
          // A "reset" signal names the conversation that ends and its last transcript entry id, so
          // L3 can open it from the reset archive (chat.history with sessionId + messageId). Then
          // the next conversation starts (amendments 2026-12-07).
          try {
            noteSessionId(key, ctx?.sessionId ?? event?.sessionId);
            const { ended } = convs.reset(key, sessionIds.get(key));
            signal({ kind: "reset", source: "guard", agent: ctx?.agentId, ...ids(key), conv: ended, anchor: anchorOf(event?.messages), taint: [] });
          } catch { signals.failed++; }
          clearSpoken(key); state.reset(key); taintSeen.delete(sessionOf(key)); log({ session: key, tool: "before_reset", verdict: "reset" });
        }
      } catch (e) {
        api.logger.warn(`jorah-guard: before_reset: ${e?.message}`);
      }
      return undefined;
    });

    // A child run ended (OpenClaw's subagent_ended: targetSessionKey is the child's key). A clean
    // child's mark then ends at its parent's next reset; until then it still counts (item 11).
    api.on("subagent_ended", (event) => {
      try {
        state.childEnded(event?.targetSessionKey);
      } catch (e) {
        api.logger.warn(`jorah-guard: subagent_ended: ${e?.message}`);
      }
      return undefined;
    });

    // Telegram replies only (G-S3): in a chat that has read outside text, strip links nobody gave.
    // A link that passes goes out without common tracking parameters (utm_*, gclid, fbclid, ...):
    // they are only cut out, nothing is added, and the link is checked as it was seen.
    api.on("message_sending", (event, ctx) => {
      try {
        const key = ctx?.sessionKey;
        // A "💾 Learned:" line in a reply whose skill change the guard didn't see go through (within
        // 10 minutes) is still a learned signal. Only the fact is kept, never the line.
        try {
          if (hasLearnedLine(event?.content) && !(typeof key === "string" && Date.now() - (learnedAt.get(key) ?? 0) < 600000)) {
            if (typeof key === "string") capPut(learnedAt, key, Date.now());
            signal({ kind: "learned", source: "guard", agent: ctx?.agentId, ...ids(key), taint: taintOf(key, null, ctx?.agentId) });
          }
        } catch { signals.failed++; }
        // Delivery hooks carry no requester, so use the recorded taint; an unknown chat counts as tainted.
        const tainted = !key || state.taintOf(key)?.tainted === true;
        if (!tainted || typeof event?.content !== "string") return undefined;
        let removed = false;
        let tidied = false;
        const content = event.content.replace(/\bhttps?:[^\s"'<>`\\]+/gi, (raw) => {
          const core = raw.replace(/[),.;:!?\]}>]+$/, "");
          const n = normalise(core, { keepHash: true });
          const ok = n && ((key ? state.hasSeen(key, n) : state.anySeen(n)) || onSiteAllowlist(n, matrix?.siteAllowlist ?? []));
          if (!ok) {
            removed = true;
            return REMOVED;
          }
          const clean = withoutTracking(core);
          if (clean === core) return raw;
          tidied = true;
          return `${clean}${raw.slice(core.length)}`;
        });
        if (removed) log({ session: key ?? null, tool: "message_sending", verdict: "rewrite", reason: "unseen link removed" });
        if (tidied) log({ session: key ?? null, tool: "message_sending", verdict: "tidy", reason: "tracking parameters removed" });
        return removed || tidied ? { content } : undefined;
      } catch (e) {
        api.logger.warn(`jorah-guard: message_sending: ${e?.message}`);
        return undefined;
      }
    });

    api.registerCommand({
      name: "jorah-freeze",
      description: "Freeze Jorah: every action beyond reading is blocked until Adam clears it at a terminal.",
      requireAuth: true,
      handler: async (ctx) => {
        if (ctx?.senderIsOwner !== true) {
          return { text: typedInOwnApp(ctx) ? "Freezing works only from Telegram." : "Only Adam can freeze Jorah." };
        }
        state.freeze(ctx?.channel ?? "command");
        log({ session: ctx?.sessionKey ?? null, tool: "/jorah-freeze", verdict: "freeze" });
        return { text: "Frozen. Jorah can still read and answer, nothing more. Clear it at a terminal with scripts/pc/guard-unfreeze.sh." };
      },
    });

    // Careful mode (docs/plan/13-autonomy.md 6.6): a soft pause Adam sets and lifts in chat.
    api.registerCommand({
      name: "jorah-careful",
      description: "Careful mode: every write Jorah would make alone asks first, for 24 hours. \"/jorah-careful off\" ends it.",
      acceptsArgs: true,
      requireAuth: true,
      handler: async (ctx) => {
        // Turning it on only tightens, so Adam's paired HUD may do it too; turning it off stays on
        // Telegram (2026-11-26), so a line typed in the HUD (or by drive mode) can't lift it.
        const owner = ctx?.senderIsOwner === true;
        const inApp = !owner && typedInOwnApp(ctx);
        if (!owner && !inApp) return { text: "Only Adam can change careful mode." };
        const arg = String(ctx?.args ?? "").trim().toLowerCase();
        if (arg === "off") {
          if (!owner) return { text: "Careful mode can be turned off only from Telegram: /jorah-careful off." };
          state.clearCareful();
          log({ session: ctx?.sessionKey ?? null, tool: "/jorah-careful", verdict: "careful-off" });
          return { text: "Careful mode off. Jorah's usual rules apply again." };
        }
        if (arg !== "" && arg !== "on") return { text: "Use /jorah-careful to turn it on for 24 hours, or /jorah-careful off." };
        const until = state.setCareful(ctx?.channel ?? "command");
        log({ session: ctx?.sessionKey ?? null, tool: "/jorah-careful", verdict: "careful", reason: inApp ? "typed in the HUD" : undefined });
        const off = inApp ? "/jorah-careful off on Telegram ends it." : "/jorah-careful off ends it.";
        return { text: `Careful mode on until ${localTime(until)}. Every write Jorah would make alone (files, memory, skills, schedules, records, coding and background jobs) asks you first. Reading, searching and asking deep stay free. ${off}` };
      },
    });

    api.registerCommand({
      name: "jorah-today",
      description: "What Jorah did alone today, cards shown and calls blocked, from the guard's log.",
      requireAuth: true,
      handler: async (ctx) => {
        // Read-only, so Adam's paired HUD may ask too (2026-11-26); voice can't (typedInOwnApp).
        if (ctx?.senderIsOwner !== true && !typedInOwnApp(ctx)) return { text: "Only Adam can see this." };
        try {
          let memory;
          try { memory = readMemoryLog(memoryLog); } catch { memory = { unreadable: true, rows: [] }; }
          // R3's cardless pushes (jorah-github), only when a log path is configured; a missing or
          // unreadable file shows as unknown.
          let pushes;
          if (typeof cfg.cardlessPushLog === "string" && cfg.cardlessPushLog) {
            try { pushes = readTail(cfg.cardlessPushLog); } catch { pushes = { missing: true }; }
          }
          return { text: summarizeDay(readTail(join(stateDir, "decisions.jsonl")), { matrix, memory, readFile: memoryFileReader, pushes, owner: ownerCfg, lanes }) };
        } catch (e) {
          return { text: `The guard's log couldn't be read (${String(e?.message ?? e).slice(0, 80)}), so today's activity is unknown.` };
        }
      },
    });

    // /jorah-memory (memory contract R10): read-only. The last 7 days' memory lines still in their
    // files, numbered, with tag and file:line. "forget N" and "fix N" go through the guarded tools.
    api.registerCommand({
      name: "jorah-memory",
      description: "List the memory lines Jorah wrote in the last 7 days, numbered, with tag and file:line.",
      requireAuth: true,
      handler: async (ctx) => {
        if (ctx?.senderIsOwner !== true && !typedInOwnApp(ctx)) return { text: "Only Adam can see this." };
        try {
          const { rows, missing, bad } = readMemoryLog(memoryLog);
          const list = memoryListing({ rows, readFile: memoryFileReader });
          // A group chat (or a chat that can't be named as Adam's own) gets file:line only.
          const withText = ownChatForText(settings, ctx?.agentId ?? "main", ctx?.sessionKey);
          const text = formatListing(list, { missing, withText });
          return { text: bad ? `${text}\n${bad} log line${bad === 1 ? "" : "s"} couldn't be read.` : text };
        } catch (e) {
          return { text: `The memory log couldn't be read (${String(e?.code ?? e?.message ?? e).slice(0, 60)}), so recent memory lines are unknown.` };
        }
      },
    });

    // jorah_recent (memory fix 2): read-only. The numbered memory list and the numbered "done
    // without asking" ledger, so Jorah can answer "what did you remember" and "undo 3". Line text
    // only in Adam's own chat (the caller's session is known from before_tool_call by call id);
    // anywhere else, or when the caller can't be named, file:line only.
    if (typeof api.registerTool === "function") {
      api.registerTool({
        name: "jorah_recent",
        label: "Recent memory and actions",
        catalogMode: "direct-only",
        description: "List the memory lines Jorah wrote in the last 7 days (numbered, tag, file:line, and the text in Adam's own chat) "
          + "and today's \"done without asking\" ledger (numbered, with what undoes each: cron job id or name, loop id, file:line). Read-only.",
        parameters: { type: "object", additionalProperties: false, properties: {} },
        async execute(id) {
          const caller = takeRecentCaller(id);
          const text = recentText(caller);
          return { content: [{ type: "text", text }], details: { withText: caller ? ownChatForText(settings, caller.agentId, caller.sessionKey) : false } };
        },
      });
    }

    api.registerCommand({
      name: "jorah-status",
      description: "Show the guard's state for this chat.",
      requireAuth: true,
      handler: async (ctx) => {
        const t = state.taintOf(ctx?.sessionKey);
        return {
          text: [
            state.frozen() ? "Frozen: yes (clear at a terminal)." : "Frozen: no.",
            state.careful() ? `Careful mode: on until ${localTime(state.careful())}.` : "Careful mode: off.",
            t?.tainted ? `This chat has read outside text: ${t.source}.` : "This chat hasn't read outside text.",
            matrix ? "Permission list: loaded." : "Permission list: UNREADABLE, so every tool is blocked.",
          ].join("\n"),
        };
      },
    });

    // Self-learning (docs/plan/15-self-learning.md, L1). Read-only views plus one request signal;
    // nothing here changes a lesson, a skill or a mode.
    const ownerOnly = (ctx) => ctx?.senderIsOwner !== true && !typedInOwnApp(ctx);
    api.registerCommand({
      name: "jorah-learned",
      description: "Show what Jorah learned: the latest weekly digest and the learning metrics.",
      requireAuth: true,
      handler: async (ctx) => {
        if (ownerOnly(ctx)) return { text: "Only Adam can see this." };
        try {
          return { text: learnedText({ digestDir: cfg.learningDigestDir ?? join(learningDir(cfg), "digest"), metrics: metricsFile(cfg) }) };
        } catch { return { text: "Learning: unknown (the digest or metrics couldn't be read)." }; }
      },
    });
    api.registerCommand({
      name: "jorah-unlearn",
      description: "Ask to undo a learned lesson or change by its id: /jorah-unlearn L-0012 or A-0031.",
      acceptsArgs: true,
      requireAuth: true,
      handler: async (ctx) => {
        if (ownerOnly(ctx)) return { text: "Only Adam can unlearn." };
        const id = String(ctx?.args ?? "").trim().toUpperCase();
        if (!LEARN_ID.test(id)) return { text: "Give one id from /jorah-learned, like L-0012 (a lesson) or A-0031 (an applied change)." };
        const ok = signal({ kind: "unlearn_request", source: "adam-typed", agent: ctx?.agentId, ...ids(ctx?.sessionKey), ref: id });
        log({ session: ctx?.sessionKey ?? null, tool: "/jorah-unlearn", verdict: ok ? "recorded" : "unrecorded" });
        return { text: ok
          ? `Recorded: undo ${id}. The next learning run rolls it back and the digest shows it.`
          : `Couldn't record the undo of ${id} (the signals file isn't writable). Nothing changed; try again or tell the build session.` };
      },
    });
    api.registerCommand({
      name: "jorah-learn-mode",
      description: "Show the learning modes (off, shadow, propose, auto) per layer. Read only.",
      requireAuth: true,
      handler: async (ctx) => {
        if (ownerOnly(ctx)) return { text: "Only Adam can see this." };
        try { return { text: learnModeText(cfg.learningConfigFile ?? "/opt/jorah/config/learning.json") }; }
        catch { return { text: "Learning modes: unknown (config/learning.json couldn't be read)." }; }
      },
    });

    api.logger.info(`jorah-guard: ${matrix ? "matrix loaded" : "MATRIX UNREADABLE, blocking everything"}; state ${state.broken ? `BROKEN (${state.broken})` : "ok"}`);
  },
};
