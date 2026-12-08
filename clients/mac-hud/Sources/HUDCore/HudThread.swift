import Foundation

/// HUD threads (ADR 0021, 2026-12-08): "+" makes a new full-trust conversation
/// `agent:main:hud:<uuid>` beside Main instead of resetting Main. Main stays home for Telegram,
/// phone voice, heartbeat and reminders.
///
/// OpenClaw 2026.11.6: `sessions.create { key, agentId, label }` (the label must be unique), then
/// `sessions.patch { key, sandboxMode: "off", expectedSandboxMode: null }` (needs `operator.admin`)
/// opts the one session out of agent main's `non-main` sandbox. If that patch fails the HUD says
/// so, removes the empty thread and stays where it was: it never sends into a sandboxed thread.
public enum HudThreadRules {
    public static let prefix = "agent:main:hud:"
    public static let agentId = "main"
    public static let defaultTitle = "New conversation"
    /// Gateway labels the HUD gives its threads; never shown as a title.
    public static let labelPrefix = "HUD thread "

    public static let buttonHelp =
        "Start a new conversation beside Main (Command-N). Main and Telegram are left as they are; /new inside a conversation starts that one afresh."
    public static let needsAdminMessage =
        "Starting a new conversation needs admin access: the HUD turns the sandbox off for it. Ask for it in the cards panel, then approve it on the PC."

    /// The same anchored pattern the guard uses (ADR 0021, decision 3). A child of a thread
    /// (`…:subagent:…`), a suffix, upper case or a dashboard key doesn't match. `\z`, not `$`:
    /// ICU's `$` also matches before a trailing newline.
    static let pattern = try! NSRegularExpression(
        pattern: #"\Aagent:main:hud:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\z"#)

    public static func makeKey(_ uuid: UUID = UUID()) -> String {
        prefix + uuid.uuidString.lowercased()
    }

    public static func isThreadKey(_ key: String?) -> Bool {
        guard let key else { return false }
        let range = NSRange(key.startIndex..., in: key)
        return pattern.firstMatch(in: key, options: [], range: range) != nil
    }

    /// A unique Gateway label: "HUD thread " and the uuid's first 8 hex digits.
    public static func label(forKey key: String) -> String {
        labelPrefix + String(key.dropFirst(prefix.count).prefix(8))
    }

    public static func createParams(key: String) -> [String: Any] {
        ["key": key, "agentId": agentId, "label": label(forKey: key)]
    }

    /// `expectedSandboxMode: null` makes the Gateway refuse if the thread already has an override.
    public static func sandboxOffParams(key: String) -> [String: Any] {
        ["key": key, "sandboxMode": "off", "expectedSandboxMode": NSNull()]
    }

    /// True when a `sessions.patch` reply confirms the patch and, if it reports the session's
    /// sandbox mode, that mode is "off". No reply, or `ok` missing, is not a yes.
    public static func sandboxOffConfirmed(_ reply: Any?) -> Bool {
        guard let object = reply as? [String: Any], object["ok"] as? Bool == true else { return false }
        let entry = object["entry"] as? [String: Any]
        if let mode = entry?["sandboxMode"] as? String { return mode == "off" }
        return true
    }

    /// The title a thread row shows: the first line Adam typed in it, else the Gateway's title
    /// unless that is only the key or the HUD's own label, else "New conversation".
    public static func title(firstLine: String?, gatewayTitle: String?, key: String) -> String {
        if let line = firstLine?.trimmingCharacters(in: .whitespacesAndNewlines), !line.isEmpty {
            return ConversationIndex.title(from: line)
        }
        if let title = gatewayTitle?.trimmingCharacters(in: .whitespacesAndNewlines), !title.isEmpty,
           title != key, !title.hasPrefix(labelPrefix) {
            return ConversationIndex.title(from: title)
        }
        return defaultTitle
    }

    // MARK: - The "+" flow

    public enum Step: String, Equatable { case create, sandboxOff }

    public struct Failure: Error, Equatable {
        public var step: Step
        public var message: String
    }

    /// Runs "+": create the thread, then turn its sandbox off. `request` sends one Gateway call
    /// and returns its reply. On success the caller switches to `key`; on failure it shows the
    /// message and stays where it was. A thread whose sandbox stays on is deleted (it is empty),
    /// so it can't be opened from the sidebar later.
    @MainActor
    public static func create(
        key: String,
        request: (String, [String: Any]) async throws -> Any?
    ) async -> Result<String, Failure> {
        guard isThreadKey(key) else {
            return .failure(Failure(step: .create, message: "Not started: \(key) isn't a HUD thread key."))
        }
        do {
            _ = try await request("sessions.create", createParams(key: key))
        } catch {
            return .failure(Failure(step: .create,
                                    message: "Could not start a new conversation: \(error.localizedDescription)"))
        }
        var reason: String
        do {
            let reply = try await request("sessions.patch", sandboxOffParams(key: key))
            if sandboxOffConfirmed(reply) { return .success(key) }
            reason = "the Gateway did not confirm it"
        } catch {
            reason = error.localizedDescription
        }
        var message = "Not started: the new conversation's sandbox could not be turned off (\(reason)), so nothing was sent to it."
        do {
            _ = try await request("sessions.delete", ["key": key])
        } catch {
            message += " The empty thread \(label(forKey: key)) may still be listed; don't use it."
        }
        return .failure(Failure(step: .sandboxOff, message: message))
    }

    // MARK: - Sidebar

    /// A thread row for the sidebar, whatever the Gateway's row type is.
    public struct Row: Equatable {
        public var key: String
        public var updatedAt: Date?
        public init(key: String, updatedAt: Date?) {
            self.key = key
            self.updatedAt = updatedAt
        }
    }

    /// Thread keys from any mix of rows, each once, newest activity first. Rows that aren't
    /// threads (Main, rooms, dashboard chats, jobs, children of a thread) are dropped.
    /// `createdAt` covers a thread the HUD just made that the Gateway hasn't listed yet.
    public static func ordered(_ rows: [Row], createdAt: [String: Date] = [:]) -> [String] {
        var newest: [String: Date] = [:]
        for row in rows where isThreadKey(row.key) {
            let at = row.updatedAt ?? .distantPast
            newest[row.key] = max(newest[row.key] ?? .distantPast, at)
        }
        for (key, at) in createdAt where isThreadKey(key) {
            newest[key] = max(newest[key] ?? .distantPast, at)
        }
        return newest.sorted { a, b in
            a.value != b.value ? a.value > b.value : a.key < b.key
        }.map(\.key)
    }
}
