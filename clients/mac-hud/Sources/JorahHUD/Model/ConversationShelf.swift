import Foundation
import HUDCore
import Observation

/// An earlier Main conversation shown read-only in the centre column.
struct PastConversation: Equatable {
    let entry: ConversationEntry
    var lines: [ChatLine] = []
    var loading = true
    var error: String?
    var asOf: Date?
}

/// One place the sidebar can take Adam. ⌘1…⌘9 and ⌘[ / ⌘] walk these in sidebar order.
enum ShelfTarget: Hashable {
    case main
    case room(String)
    case session(String)
    case past(String)
    case thread(String)
}

/// The sidebar's state (2026-12-07): the list of Main conversations, what is unread, Main's jobs,
/// and which columns are shown. It lives beside `HUDModel`, not in it, and only reads it, sends
/// read-only Gateway calls (`chat.history`, `sessions.list`) and uses the model's own actions
/// (`switchSession`, `openRoom`, `newConversation`). It never touches approvals or cards.
@MainActor
@Observable
final class ConversationShelf {
    static let shared = ConversationShelf()

    private(set) var index: ConversationIndex
    /// The entry for the conversation Main shows now, listed as "Main" rather than in history.
    private(set) var currentEntryId: String?
    var past: PastConversation?
    var search = ""
    /// Bumped by ⌘K so the sidebar's search field takes focus.
    var searchFocusToken = 0
    var renaming: ConversationEntry?

    var sidebarShown: Bool {
        didSet { defaults.set(sidebarShown, forKey: "hud.sidebarShown") }
    }
    var inspectorShown: Bool {
        didSet { defaults.set(inspectorShown, forKey: "hud.inspectorShown") }
    }
    /// Folded sections of the right column, by name.
    var openSections: Set<String> {
        didSet { defaults.set(Array(openSections), forKey: "hud.openSections") }
    }

    /// When each session was last on screen, for the unread dot.
    private(set) var lastSeen: [String: Date]
    /// Sessions Main spawned (sub-agents, coding jobs), kept even while another session is shown.
    private(set) var mainJobs: [SessionRow] = []
    private(set) var mainJobsAsOf: Date?
    private(set) var mainJobsError: String?

    /// HUD threads (ADR 0021) the Gateway listed, when, and why not.
    private(set) var threadRows: [SessionRow] = []
    private(set) var threadsAsOf: Date?
    private(set) var threadsError: String?
    /// Threads this HUD made, until the Gateway lists them.
    private(set) var threadCreated: [String: Date] = [:]
    /// The first line Adam typed in each thread, its title on this Mac.
    private(set) var threadFirstLines: [String: String]

    @ObservationIgnored private let defaults = HUDProfile.defaults
    @ObservationIgnored private var threadsTask: Task<Void, Never>?
    @ObservationIgnored private var saveTask: Task<Void, Never>?
    @ObservationIgnored private var jobsTask: Task<Void, Never>?
    @ObservationIgnored private var jobsPoll: Task<Void, Never>?

    init() {
        let defaults = HUDProfile.defaults
        if let data = defaults.data(forKey: ConversationIndex.defaultsKey),
           let saved = try? JSONDecoder().decode(ConversationIndex.self, from: data) {
            index = saved
        } else {
            index = ConversationIndex()
        }
        sidebarShown = defaults.object(forKey: "hud.sidebarShown") as? Bool ?? true
        inspectorShown = defaults.object(forKey: "hud.inspectorShown") as? Bool ?? true
        openSections = Set(defaults.stringArray(forKey: "hud.openSections") ?? [])
        let seen = defaults.dictionary(forKey: "hud.sessionLastSeen") as? [String: Double] ?? [:]
        lastSeen = seen.mapValues { Date(timeIntervalSince1970: $0) }
        threadFirstLines = defaults.dictionary(forKey: "hud.threadFirstLines") as? [String: String] ?? [:]
    }

    // MARK: - Watching the model

    private func isOnMain(_ model: HUDModel) -> Bool {
        guard let main = model.mainSessionKey else { return false }
        return model.currentSessionKey == main
    }

    /// Called when Main's lines change: notes the conversation in the list.
    func noteLines(_ model: HUDModel) {
        noteThreadTitle(model)
        guard !model.isDemo, isOnMain(model), let key = model.mainSessionKey else { return }
        guard let sessionId = model.mainSessionId else { return }
        let seen = model.lines.compactMap { line -> SeenLine? in
            guard line.role != .notice, let id = ConversationIndex.transcriptId(fromLineId: line.id) else { return nil }
            return SeenLine(transcriptId: id, isUser: line.role == .user, text: line.text, at: line.at)
        }
        if seen.isEmpty {
            // A fresh Main conversation: the one before it moves into the history list.
            if model.lines.isEmpty, model.historyAsOf != nil { currentEntryId = nil }
            return
        }
        currentEntryId = index.record(sessionKey: key, sessionId: sessionId, lines: seen)
        if let current = currentEntryId, let last = model.lines.last?.at {
            index.touch(current, at: last)
        }
        scheduleSave()
    }

    /// Called when the roster changes: starts unread tracking for new rows, marks the one on
    /// screen as seen, and refreshes Main's jobs.
    func noteRoster(_ model: HUDModel) {
        let now = Date()
        for row in model.sessions + mainJobs where lastSeen[row.key] == nil {
            lastSeen[row.key] = row.updatedAt ?? now
        }
        markOnScreenSeen(model)
        refreshMainJobs(model)
        refreshThreads(model)
    }

    func markOnScreenSeen(_ model: HUDModel) {
        guard past == nil, let key = model.currentSessionKey else { return }
        let updated = model.sessions.first(where: { $0.key == key })?.updatedAt ?? .distantPast
        lastSeen[key] = max(Date(), updated)
        scheduleSave()
    }

    func isUnread(_ key: String, updatedAt: Date?, model: HUDModel) -> Bool {
        if past == nil, key == model.currentSessionKey { return false }
        return UnreadRules.isUnread(updatedAt: updatedAt, lastSeen: lastSeen[key])
    }

    // MARK: - Rows

    /// Cards wait for Adam's tap. They carry no session, so the sidebar shows them on Main.
    func cardsWaiting(_ model: HUDModel) -> Int {
        model.approvals.count + model.voiceCards.count
    }

    func mainRow(_ model: HUDModel) -> SessionRow? {
        guard let main = model.mainSessionKey else { return nil }
        return model.sessions.first { $0.key == main }
    }

    func mainStatus(_ model: HUDModel) -> ConversationStatus {
        let row = mainRow(model)
        let running = (row?.isRunning ?? false) || (isOnMain(model) && !model.activeRuns.isEmpty)
        let unread = model.mainSessionKey.map { isUnread($0, updatedAt: row?.updatedAt, model: model) } ?? false
        return .resolve(running: running, cardsWaiting: cardsWaiting(model) > 0, unread: unread)
    }

    func status(of row: SessionRow, model: HUDModel) -> ConversationStatus {
        .resolve(running: row.isRunning, cardsWaiting: false,
                 unread: isUnread(row.key, updatedAt: row.updatedAt, model: model))
    }

    private func roomKeys() -> Set<String> { Set(RoomRules.builtIn.map(\.key)) }

    /// Jobs for the Now section: Main's spawned sessions that run or ended in the last 12 hours,
    /// then any other running session. Running ones first.
    func jobs(_ model: HUDModel, now: Date = Date()) -> [SessionRow] {
        let rooms = roomKeys()
        let recent = mainJobs.filter { row in
            row.isRunning || (row.endedAt ?? row.updatedAt ?? .distantPast) > now.addingTimeInterval(-12 * 3600)
        }
        let known = Set(recent.map(\.key))
        let others = model.sessions.filter { row in
            row.isRunning && row.key != model.mainSessionKey && !rooms.contains(row.key)
                && !known.contains(row.key) && !model.isHomeSession(row) && !HudThreadRules.isThreadKey(row.key)
        }
        return (recent.filter { !HudThreadRules.isThreadKey($0.key) } + others).sorted { a, b in
            if a.isRunning != b.isRunning { return a.isRunning }
            return (a.startedAt ?? a.updatedAt ?? .distantPast) > (b.startedAt ?? b.updatedAt ?? .distantPast)
        }
    }

    /// Older sessions that are not Main, a room or a job: the earlier "+" chats and the like.
    func otherSessions(_ model: HUDModel) -> [SessionRow] {
        let rooms = roomKeys()
        let jobKeys = Set(jobs(model).map(\.key))
        return model.sessions.filter { row in
            row.key != model.mainSessionKey && !rooms.contains(row.key) && !jobKeys.contains(row.key)
                && !model.isHomeSession(row) && !HudThreadRules.isThreadKey(row.key) && ConversationIndex.matches(
                    ConversationEntry(id: row.key, sessionKey: row.key, sessionId: "", title: row.title, messageIds: []),
                    search: search)
        }
    }

    func sections(now: Date = Date()) -> [ConversationSection] {
        index.sections(now: now, search: search, excluding: currentEntryId)
    }

    /// Sidebar order, for ⌘1…⌘9 and ⌘[ / ⌘].
    func targets(_ model: HUDModel) -> [ShelfTarget] {
        var list: [ShelfTarget] = [.main]
        list += RoomRules.builtIn.map { .room($0.id) }
        list += jobs(model).map { .session($0.key) }
        list += threads(model).map { .thread($0.key) }
        list += sections().flatMap { $0.entries.map { ShelfTarget.past($0.id) } }
        return list
    }

    func selection(_ model: HUDModel) -> ShelfTarget? {
        if let past { return .past(past.entry.id) }
        guard let key = model.currentSessionKey else { return nil }
        if HudThreadRules.isThreadKey(key) { return .thread(key) }
        return key == model.mainSessionKey ? .main : .session(key)
    }

    // MARK: - Going places

    func go(to target: ShelfTarget, model: HUDModel) {
        switch target {
        case .main: showMain(model)
        case .room(let id):
            if let room = RoomRules.builtIn.first(where: { $0.id == id }) { model.toggleRoom(room) }
        case .session(let key), .thread(let key): showSession(key, model: model)
        case .past(let id):
            if let entry = index.entry(id) { open(entry, model: model) }
        }
    }

    func jump(_ position: Int, model: HUDModel) {
        let list = targets(model)
        guard list.indices.contains(position) else { return }
        go(to: list[position], model: model)
    }

    /// ⌘[ and ⌘]: the previous or next place in sidebar order (rooms are skipped: they open beside).
    func step(_ offset: Int, model: HUDModel) {
        let list = targets(model).filter { if case .room = $0 { return false } else { return true } }
        guard !list.isEmpty else { return }
        let current = selection(model).flatMap { list.firstIndex(of: $0) } ?? 0
        let next = min(max(current + offset, 0), list.count - 1)
        if next != current { go(to: list[next], model: model) }
    }

    func showMain(_ model: HUDModel) {
        past = nil
        if let main = model.mainSessionKey, model.currentSessionKey != main {
            model.switchSession(to: main)
        }
        markOnScreenSeen(model)
    }

    func showSession(_ key: String, model: HUDModel) {
        past = nil
        model.switchSession(to: key)
        lastSeen[key] = Date()
        scheduleSave()
    }

    /// Reopens an earlier Main conversation, read-only, from Main's reset-archive history.
    func open(_ entry: ConversationEntry, model: HUDModel) {
        if entry.id == currentEntryId {
            showMain(model)
            return
        }
        past = PastConversation(entry: entry)
        guard !model.isDemo, model.phase == .connected else {
            past?.loading = false
            past?.error = "Not linked to the Gateway, so this conversation can't be read now."
            return
        }
        Task {
            do {
                let result = try await model.client.request("chat.history", .object([
                    "sessionKey": .string(entry.sessionKey),
                    "sessionId": .string(entry.sessionId),
                    "messageId": .string(entry.anchorId),
                    "limit": .number(100),
                ]))
                guard past?.entry.id == entry.id else { return }
                var loaded: [ChatLine] = []
                for (position, message) in (result["messages"].array ?? []).enumerated() {
                    if let line = HUDModel.line(from: message, fallbackId: "p\(position)") { loaded.append(line) }
                }
                past?.lines = loaded
                past?.loading = false
                past?.asOf = Date()
                past?.error = loaded.isEmpty
                    ? "The Gateway returned no messages for it. It may have been cleaned up on the PC."
                    : nil
            } catch {
                guard past?.entry.id == entry.id else { return }
                past?.loading = false
                past?.error = "Could not read it: \(error.localizedDescription)"
            }
        }
    }

    /// Back to Main with a line in the composer that points Jorah at the earlier conversation.
    /// Nothing is sent: Adam reads it, adds what he wants and sends it himself.
    func continueInMain(_ entry: ConversationEntry, model: HUDModel) {
        showMain(model)
        let draft = ConversationIndex.continueDraft(for: entry)
        if !model.draft.contains(draft) { model.draft = draft + model.draft }
    }

    // MARK: - HUD threads (ADR 0021)

    /// Threads for the sidebar, newest activity first: from the roster, from this shelf's own
    /// `sessions.list`, and any the HUD just made. Each opens live and can be continued.
    func threads(_ model: HUDModel) -> [SessionRow] {
        let known = model.sessions + threadRows
        let keys = HudThreadRules.ordered(known.map { .init(key: $0.key, updatedAt: $0.updatedAt) },
                                          createdAt: threadCreated)
        return keys.compactMap { key -> SessionRow? in
            var row = model.sessions.first { $0.key == key } ?? threadRows.first { $0.key == key }
                ?? SessionRow(key: key, title: "", updatedAt: threadCreated[key], active: false,
                              model: nil, totalTokens: nil)
            row.title = threadTitle(key, model: model)
            if row.updatedAt == nil { row.updatedAt = threadCreated[key] }
            let probe = ConversationEntry(id: key, sessionKey: key, sessionId: "", title: row.title, messageIds: [])
            return ConversationIndex.matches(probe, search: search) ? row : nil
        }
    }

    func threadTitle(_ key: String, model: HUDModel) -> String {
        let gateway = threadRows.first { $0.key == key }?.title ?? model.sessions.first { $0.key == key }?.title
        return HudThreadRules.title(firstLine: threadFirstLines[key], gatewayTitle: gateway, key: key)
    }

    /// After "+" made `key`: show it live and list it at once.
    func openNewThread(_ key: String, model: HUDModel) {
        threadCreated[key] = Date()
        showSession(key, model: model)
        threadsAsOf = nil
        refreshThreads(model)
    }

    /// Notes the first line Adam types in a thread as its title on this Mac.
    private func noteThreadTitle(_ model: HUDModel) {
        guard !model.isDemo, let key = model.currentSessionKey, HudThreadRules.isThreadKey(key),
              threadFirstLines[key] == nil else { return }
        let first = model.lines.first { line in
            let text = line.text.trimmingCharacters(in: .whitespacesAndNewlines)
            return line.role == .user && !text.isEmpty && !text.hasPrefix("/")
        }
        guard let first else { return }
        threadFirstLines[key] = ConversationIndex.title(from: first.text)
        scheduleSave()
    }

    /// Lists sessions and keeps the thread keys (sessions.list has no key filter). At most once a
    /// minute, unless "+" just made one.
    func refreshThreads(_ model: HUDModel) {
        guard !model.isDemo, model.phase == .connected, threadsTask == nil else { return }
        if let asOf = threadsAsOf, Date().timeIntervalSince(asOf) < 60 { return }
        threadsTask = Task { [weak self] in
            do {
                let result = try await model.client.request("sessions.list", .object([
                    "agentId": .string(HudThreadRules.agentId), "limit": .number(200),
                    "excludeSubagents": .bool(true), "includeDerivedTitles": .bool(true),
                ]))
                guard let self else { return }
                let rows = (result["sessions"].array ?? result.array ?? []).compactMap(HUDModel.sessionRow(from:))
                self.threadRows = rows.filter { HudThreadRules.isThreadKey($0.key) }
                let listed = Set(self.threadRows.map(\.key))
                self.threadCreated = self.threadCreated.filter { !listed.contains($0.key) }
                for row in self.threadRows where self.lastSeen[row.key] == nil {
                    self.lastSeen[row.key] = row.updatedAt ?? Date()
                }
                self.threadsAsOf = Date()
                self.threadsError = nil
            } catch {
                self?.threadsError = error.localizedDescription
                self?.threadsAsOf = Date()
            }
            self?.threadsTask = nil
        }
    }

    // MARK: - Editing the list

    func setPinned(_ id: String, _ pinned: Bool) {
        index.setPinned(id, pinned)
        scheduleSave()
    }

    func rename(_ id: String, to name: String?) {
        index.rename(id, to: name)
        if past?.entry.id == id, let entry = index.entry(id) { past = PastConversation(entry: entry, lines: past?.lines ?? [], loading: false, error: past?.error, asOf: past?.asOf) }
        scheduleSave()
    }

    func remove(_ id: String) {
        index.remove(id)
        if past?.entry.id == id { past = nil }
        scheduleSave()
    }

    // MARK: - Main's jobs

    func refreshMainJobs(_ model: HUDModel) {
        // A throttle, not a debounce: roster events can come faster than the wait during a run.
        guard !model.isDemo, model.phase == .connected, let main = model.mainSessionKey, jobsTask == nil else { return }
        jobsTask = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(800))
            guard let self else { return }
            do {
                let result = try await model.client.request("sessions.list", .object([
                    "spawnedBy": .string(main), "limit": .number(30),
                ]))
                let rows = (result["sessions"].array ?? result.array ?? []).compactMap(HUDModel.sessionRow(from:))
                self.mainJobs = rows
                self.mainJobsAsOf = Date()
                self.mainJobsError = nil
                for row in rows where self.lastSeen[row.key] == nil {
                    self.lastSeen[row.key] = row.updatedAt ?? Date()
                }
            } catch {
                self.mainJobsError = error.localizedDescription
            }
            self.jobsTask = nil
            self.pollWhileRunning(model)
        }
    }

    /// While a job runs, its row is refreshed every 15 s, so its state and time stay current.
    private func pollWhileRunning(_ model: HUDModel) {
        jobsPoll?.cancel()
        guard mainJobs.contains(where: \.isRunning) else { return }
        jobsPoll = Task { [weak self] in
            try? await Task.sleep(for: .seconds(15))
            guard !Task.isCancelled else { return }
            self?.refreshMainJobs(model)
        }
    }

    // MARK: - Saving

    private func scheduleSave() {
        saveTask?.cancel()
        saveTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(1))
            guard !Task.isCancelled else { return }
            self?.save()
        }
    }

    private func save() {
        if let data = try? JSONEncoder().encode(index) {
            defaults.set(data, forKey: ConversationIndex.defaultsKey)
        }
        // Only sessions still listed keep a time, so the map doesn't grow for ever.
        if lastSeen.count > 200 {
            let ordered = lastSeen.sorted { $0.value > $1.value }.prefix(200)
            lastSeen = Dictionary(uniqueKeysWithValues: ordered.map { ($0.key, $0.value) })
        }
        defaults.set(lastSeen.mapValues(\.timeIntervalSince1970), forKey: "hud.sessionLastSeen")
        defaults.set(threadFirstLines, forKey: "hud.threadFirstLines")
    }
}
