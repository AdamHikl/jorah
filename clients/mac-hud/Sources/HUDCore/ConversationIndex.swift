import Foundation

/// The HUD's own list of Main conversations, for the sidebar (2026-12-07).
///
/// `/new` and `sessions.reset` keep Main's session id and write a reset boundary, so every earlier
/// Main conversation is still in the transcript, but the Gateway has no call that lists them.
/// `chat.history` with the session key, that session id and the id of a message inside an earlier
/// conversation reopens it, read-only. So the HUD notes, for each Main conversation it shows, a few
/// of its message ids, a title (Adam's first line) and its times. Nothing else is stored: no
/// transcript text beyond the title. Conversations the HUD never showed are not in the list.
public struct ConversationEntry: Codable, Equatable, Sendable, Identifiable {
    /// The first message id this HUD saw in it. Stable, so pins and renames stay attached.
    public var id: String
    public var sessionKey: String
    public var sessionId: String
    /// Adam's first line seen in it, shortened.
    public var title: String
    /// When the line the title came from was sent; an earlier user line replaces the title.
    public var titleAt: Date?
    /// Adam's own name for it, from the sidebar's Rename.
    public var customTitle: String?
    public var startedAt: Date?
    public var lastAt: Date?
    public var pinned: Bool
    /// Known transcript ids, oldest first: the first few and the latest ones.
    public var messageIds: [String]

    public var displayTitle: String {
        if let customTitle, !customTitle.isEmpty { return customTitle }
        return title.isEmpty ? "Untitled conversation" : title
    }

    /// The message `chat.history` is anchored on to reopen it: the latest one known.
    public var anchorId: String { messageIds.last ?? id }

    public init(id: String, sessionKey: String, sessionId: String, title: String, titleAt: Date? = nil,
                customTitle: String? = nil, startedAt: Date? = nil, lastAt: Date? = nil,
                pinned: Bool = false, messageIds: [String]) {
        self.id = id
        self.sessionKey = sessionKey
        self.sessionId = sessionId
        self.title = title
        self.titleAt = titleAt
        self.customTitle = customTitle
        self.startedAt = startedAt
        self.lastAt = lastAt
        self.pinned = pinned
        self.messageIds = messageIds
    }
}

/// One transcript line as the index needs it.
public struct SeenLine: Equatable, Sendable {
    public let transcriptId: String
    public let isUser: Bool
    public let text: String
    public let at: Date?

    public init(transcriptId: String, isUser: Bool, text: String, at: Date?) {
        self.transcriptId = transcriptId
        self.isUser = isUser
        self.text = text
        self.at = at
    }
}

public struct ConversationSection: Equatable, Sendable {
    public let title: String
    public let entries: [ConversationEntry]
}

public struct ConversationIndex: Codable, Equatable, Sendable {
    public static let defaultsKey = "hud.conversationIndex"
    public static let maxEntries = 300
    public static let maxIds = 80
    static let keptFirstIds = 5
    public static let titleLength = 60

    public private(set) var entries: [ConversationEntry]

    public init(entries: [ConversationEntry] = []) {
        self.entries = entries
    }

    // MARK: Reading what the HUD has

    /// The transcript id inside a HUD line id. History lines are "<transcript id>-h<n>" (Main) or
    /// "-rh<n>" (a room); live lines carry no transcript id and give nil.
    public static func transcriptId(fromLineId lineId: String) -> String? {
        guard let range = lineId.range(of: #"-r?h[0-9]+$"#, options: .regularExpression) else { return nil }
        let id = String(lineId[..<range.lowerBound])
        return id.isEmpty ? nil : id
    }

    /// A one-line title: the first non-empty line, spaces collapsed, at most `titleLength` long.
    public static func title(from text: String) -> String {
        let first = text.split(whereSeparator: \.isNewline)
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .first { !$0.isEmpty } ?? ""
        let collapsed = first.split(separator: " ", omittingEmptySubsequences: true).joined(separator: " ")
        guard collapsed.count > titleLength else { return collapsed }
        return String(collapsed.prefix(titleLength - 1)).trimmingCharacters(in: .whitespaces) + "…"
    }

    /// A user line that names the conversation. Slash commands ("/new") and picture-only lines don't.
    static func isTitleLine(_ line: SeenLine) -> Bool {
        let text = line.text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard line.isUser, !text.isEmpty, !text.hasPrefix("/") else { return false }
        return !title(from: text).isEmpty
    }

    // MARK: Recording

    /// Notes the conversation on screen and returns its entry's id, or nil when the lines carry no
    /// transcript ids yet. Lines that share an id with an entry of the same session belong to it.
    @discardableResult
    public mutating func record(sessionKey: String, sessionId: String, lines: [SeenLine]) -> String? {
        let known = lines.filter { !$0.transcriptId.isEmpty }
        guard let firstId = known.first?.transcriptId else { return nil }
        let ids = known.map(\.transcriptId)
        let idSet = Set(ids)
        let index = entries.firstIndex { entry in
            entry.sessionKey == sessionKey && entry.sessionId == sessionId
                && entry.messageIds.contains(where: idSet.contains)
        }
        var entry = index.map { entries[$0] }
            ?? ConversationEntry(id: firstId, sessionKey: sessionKey, sessionId: sessionId, title: "", messageIds: [])
        var merged = entry.messageIds
        let mergedSet = Set(merged)
        merged.append(contentsOf: ids.filter { !mergedSet.contains($0) })
        if merged.count > Self.maxIds {
            merged = Array(merged.prefix(Self.keptFirstIds)) + Array(merged.suffix(Self.maxIds - Self.keptFirstIds))
        }
        entry.messageIds = merged
        let times = known.compactMap(\.at)
        if let earliest = times.min() { entry.startedAt = min(entry.startedAt ?? earliest, earliest) }
        if let latest = times.max() { entry.lastAt = max(entry.lastAt ?? latest, latest) }
        if let line = known.first(where: Self.isTitleLine) {
            let earlier = entry.title.isEmpty
                || (line.at != nil && entry.titleAt != nil && line.at! < entry.titleAt!)
            if earlier {
                entry.title = Self.title(from: line.text)
                entry.titleAt = line.at
            }
        }
        if let index {
            entries[index] = entry
        } else {
            entries.append(entry)
        }
        prune()
        return entry.id
    }

    /// Keeps at most `maxEntries`: pinned ones always, then the most recent.
    mutating func prune() {
        guard entries.count > Self.maxEntries else { return }
        let ordered = entries.sorted { Self.recency($0) > Self.recency($1) }
        var kept: [ConversationEntry] = ordered.filter(\.pinned)
        for entry in ordered where !entry.pinned && kept.count < Self.maxEntries {
            kept.append(entry)
        }
        let keep = Set(kept.map(\.id))
        entries.removeAll { !keep.contains($0.id) }
    }

    static func recency(_ entry: ConversationEntry) -> Date {
        entry.lastAt ?? entry.startedAt ?? .distantPast
    }

    /// A live line arrived in it (live lines carry no transcript id yet): moves its time on.
    public mutating func touch(_ id: String, at: Date) {
        guard let index = entries.firstIndex(where: { $0.id == id }) else { return }
        if at > (entries[index].lastAt ?? .distantPast) { entries[index].lastAt = at }
    }

    // MARK: Sidebar actions

    public mutating func setPinned(_ id: String, _ pinned: Bool) {
        guard let index = entries.firstIndex(where: { $0.id == id }) else { return }
        entries[index].pinned = pinned
    }

    /// An empty or blank name goes back to the automatic title.
    public mutating func rename(_ id: String, to name: String?) {
        guard let index = entries.firstIndex(where: { $0.id == id }) else { return }
        let trimmed = name?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        entries[index].customTitle = trimmed.isEmpty ? nil : String(trimmed.prefix(80))
    }

    /// Takes it off the list only. The transcript on the PC is untouched.
    public mutating func remove(_ id: String) {
        entries.removeAll { $0.id == id }
    }

    public func entry(_ id: String) -> ConversationEntry? {
        entries.first { $0.id == id }
    }

    // MARK: Showing

    /// Every word of the search appears in the title, ignoring case and accents.
    public static func matches(_ entry: ConversationEntry, search: String) -> Bool {
        let words = search.split(whereSeparator: \.isWhitespace)
        guard !words.isEmpty else { return true }
        let title = entry.displayTitle
        return words.allSatisfy { title.range(of: $0, options: [.caseInsensitive, .diacriticInsensitive]) != nil }
    }

    /// The sidebar's groups, newest first: Pinned, Today, Yesterday, Previous 7 days, Older.
    /// `excluding` is the conversation Main shows now, listed as Main instead. Empty groups are left out.
    public func sections(now: Date, calendar: Calendar = .current, search: String = "",
                         excluding currentId: String? = nil) -> [ConversationSection] {
        let shown = entries
            .filter { $0.id != currentId && Self.matches($0, search: search) }
            .sorted { Self.recency($0) > Self.recency($1) }
        let today = calendar.startOfDay(for: now)
        let yesterday = calendar.date(byAdding: .day, value: -1, to: today) ?? today
        let week = calendar.date(byAdding: .day, value: -7, to: today) ?? today
        var groups: [(String, [ConversationEntry])] = [
            ("Pinned", []), ("Today", []), ("Yesterday", []), ("Previous 7 days", []), ("Older", []),
        ]
        for entry in shown {
            let at = Self.recency(entry)
            let slot: Int
            if entry.pinned { slot = 0 }
            else if at >= today { slot = 1 }
            else if at >= yesterday { slot = 2 }
            else if at >= week { slot = 3 }
            else { slot = 4 }
            groups[slot].1.append(entry)
        }
        return groups.filter { !$0.1.isEmpty }.map { ConversationSection(title: $0.0, entries: $0.1) }
    }

    /// What "Continue in Main" puts in the composer. Adam reads it and sends it himself. Jorah
    /// reopens the earlier conversation with `sessions_history` from these ids.
    public static func continueDraft(for entry: ConversationEntry, calendar: Calendar = .current) -> String {
        var when = ""
        if let at = entry.lastAt ?? entry.startedAt {
            let parts = calendar.dateComponents([.year, .month, .day], from: at)
            if let year = parts.year, let month = parts.month, let day = parts.day {
                when = String(format: " from %04d-%02d-%02d", year, month, day)
            }
        }
        return "Let's continue our earlier conversation \"\(entry.displayTitle)\"\(when) "
            + "(Main history: sessionId \(entry.sessionId), messageId \(entry.anchorId)). "
    }
}

/// Which conversations have something Adam hasn't seen, from the roster's update times.
public enum UnreadRules {
    /// More than a second newer than when Adam last had it on screen. Unknown times are not unread.
    public static func isUnread(updatedAt: Date?, lastSeen: Date?) -> Bool {
        guard let updatedAt, let lastSeen else { return false }
        return updatedAt.timeIntervalSince(lastSeen) > 1
    }
}

/// A sidebar row's state, most urgent first.
public enum ConversationStatus: String, Equatable, Sendable {
    case waitingForCard = "card waiting"
    case running = "running"
    case unread = "new reply"
    case idle = ""

    /// Cards carry no session, so `cardsWaiting` is only passed for Main, where they show.
    public static func resolve(running: Bool, cardsWaiting: Bool, unread: Bool) -> ConversationStatus {
        if cardsWaiting { return .waitingForCard }
        if running { return .running }
        if unread { return .unread }
        return .idle
    }
}
