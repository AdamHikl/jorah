import Foundation

/// Rules for the HUD's hidden home session (`jorah-hud-home`).
///
/// Until 2026-12-06 the HUD's "+" created conversations as children of this unused session, so
/// they would not wake Main. Those `agent:main:dashboard:*` chats were sandboxed and less capable,
/// so "+" now resets Main instead (`NewMainConversationRules`), and nothing creates home or
/// dashboard sessions any more. The home session itself may still exist on the Gateway; these
/// rules keep it out of the conversation picker, while the old chats under it stay openable.
public enum HomeSessionRules {
    public static let label = "jorah-hud-home"
    public static let defaultsKey = "hud.homeSessionKey"

    /// Trims whitespace from a session key and drops empty strings.
    public static func usableKey(_ key: String?) -> String? {
        guard let trimmed = key?.trimmingCharacters(in: .whitespacesAndNewlines), !trimmed.isEmpty else {
            return nil
        }
        return trimmed
    }

    /// True for the HUD home session (by key or label), so it stays hidden and unopened.
    public static func isHomeSession(key: String, label rowLabel: String?, homeSessionKey: String?) -> Bool {
        if let home = usableKey(homeSessionKey), usableKey(key) == home {
            return true
        }
        if let rowLabel, rowLabel.trimmingCharacters(in: .whitespacesAndNewlines) == label {
            return true
        }
        return false
    }
}
