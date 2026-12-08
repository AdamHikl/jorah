import Foundation

/// Rules for the HUD's "+" button and Command-N (2026-12-06): they start a fresh Main
/// conversation, exactly as /new does, with the Gateway RPC `sessions.reset`.
///
/// They used to create `agent:main:dashboard:<uuid>` sessions under a hidden home session. Those
/// are sandboxed (`sandbox.mode: "non-main"`), so they had no skills, host files, Max deep work
/// or coding jobs. Adam only uses Main and /new, so "+" now does the same.
///
/// OpenClaw 2026.11.6 (`docs/gateway/protocol/rpc-session-control.md` and the
/// `SessionsResetParamsSchema`): params `{ key, agentId?, reason?: "new" | "reset",
/// expectedSessionId? }`, scope `operator.admin`, reply `{ ok: true, key, entry, resolved }`.
/// A reset cancels Main's unfinished subagents (`docs/tools/subagents/nesting.md`), so the HUD
/// asks first when Main is busy.
///
/// Since ADR 0021 (2026-12-08) "+" makes a HUD thread instead (`HudThreadRules`); these rules
/// stay for the reset path and its messages.
public enum NewMainConversationRules {
    public static let buttonHelp =
        "Start a new Main conversation, like /new (Command-N). Telegram shares Main, so it starts fresh too."
    public static let needsTypingHelp = "Needs typing access. Pair again with typing on."
    public static let needsAdminMessage =
        "Starting a new Main conversation needs admin access, like /new. Ask for it in the cards panel, then approve it on the PC."
    public static let unknownMainMessage =
        "Could not start a new conversation: the Gateway has not said which session is Main yet."
    public static let sessionChangedMessage =
        "Main changed while you were deciding, so nothing was reset. Press + again to start a new conversation."

    /// `sessions.reset` params for `/new` on Main. `expectedSessionId` makes the Gateway refuse
    /// (reason `session-changed`) instead of resetting a conversation the HUD has not seen.
    public static func resetParams(mainSessionKey: String, expectedSessionId: String?) -> [String: String] {
        var params = ["key": mainSessionKey, "reason": "new"]
        if let id = HomeSessionRules.usableKey(expectedSessionId) {
            params["expectedSessionId"] = id
        }
        return params
    }

    /// What is still running in Main, read just before the reset.
    public struct MainActivity: Equatable {
        public var hasActiveRun: Bool
        public var runningSubagents: Int
        /// True when the HUD could not read Main's state; it then asks rather than guessing idle.
        public var unknown: Bool

        public init(hasActiveRun: Bool, runningSubagents: Int, unknown: Bool = false) {
            self.hasActiveRun = hasActiveRun
            self.runningSubagents = runningSubagents
            self.unknown = unknown
        }

        public var needsConfirmation: Bool { hasActiveRun || runningSubagents > 0 || unknown }

        /// The question for the confirmation dialog, or nil when Main is idle.
        public var confirmationMessage: String? {
            guard needsConfirmation else { return nil }
            var parts: [String] = []
            if hasActiveRun { parts.append("Jorah is still answering in Main") }
            if runningSubagents == 1 {
                parts.append("1 sub-agent is still running")
            } else if runningSubagents > 1 {
                parts.append("\(runningSubagents) sub-agents are still running")
            }
            if unknown && parts.isEmpty { parts.append("The HUD could not check whether Main is busy") }
            return parts.joined(separator: " and ")
                + ". A new conversation stops that work and cancels unfinished sub-agents, as /new does."
        }
    }

    /// Main's activity from a `chat.history` reply (`sessionInfo.hasActiveRun`, `inFlightRun`)
    /// and a `sessions.list { spawnedBy: main }` reply. A missing reply means unknown, never idle.
    public static func mainActivity(history: Any?, subagents: Any?) -> MainActivity {
        let historyObject = history as? [String: Any]
        let sessionInfo = historyObject?["sessionInfo"] as? [String: Any]
        let inFlight = historyObject?["inFlightRun"] as? [String: Any]
        let active = (sessionInfo?["hasActiveRun"] as? Bool ?? false) || inFlight?["runId"] is String

        var running = 0
        var subagentsKnown = false
        if let object = subagents as? [String: Any], let rows = object["sessions"] as? [Any] {
            subagentsKnown = true
            running = rows.filter(isRunning).count
        } else if let rows = subagents as? [Any] {
            subagentsKnown = true
            running = rows.filter(isRunning).count
        }
        return MainActivity(
            hasActiveRun: active,
            runningSubagents: running,
            unknown: historyObject == nil || !subagentsKnown
        )
    }

    /// The same rule as the sub-agents panel: `status` running or queued, else `hasActiveRun`.
    static func isRunning(_ row: Any) -> Bool {
        guard let row = row as? [String: Any] else { return false }
        if let status = row["status"] as? String { return status == "running" || status == "queued" }
        return row["hasActiveRun"] as? Bool ?? false
    }

    /// The session id to pass as `expectedSessionId`, from the same `chat.history` reply.
    public static func sessionId(fromHistory history: Any?) -> String? {
        guard let object = history as? [String: Any] else { return nil }
        if let id = HomeSessionRules.usableKey(object["sessionId"] as? String) { return id }
        let info = object["sessionInfo"] as? [String: Any]
        return HomeSessionRules.usableKey(info?["sessionId"] as? String)
    }

    /// True when a `sessions.reset` reply says the reset happened.
    public static func resetSucceeded(_ result: Any?) -> Bool {
        guard let object = result as? [String: Any] else { return false }
        return object["ok"] as? Bool == true
    }

    /// True when the Gateway refused because Main's session id changed since the HUD read it.
    public static func isSessionChanged(details: Any?) -> Bool {
        guard let object = details as? [String: Any] else { return false }
        return object["reason"] as? String == "session-changed"
    }
}
