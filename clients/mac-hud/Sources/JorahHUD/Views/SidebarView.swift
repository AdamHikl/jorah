import HUDCore
import SwiftUI

// The Claude-style layout (2026-12-07): a sidebar of conversations and jobs on the left, the
// conversation in the middle, and approvals, state and the panels on the right.

// MARK: - Sidebar

struct SidebarView: View {
    @Environment(HUDModel.self) private var model
    @FocusState private var searchFocused: Bool
    @State private var renameText = ""
    @State private var showOthers = false
    private var shelf: ConversationShelf { .shared }

    var body: some View {
        @Bindable var shelf = shelf
        VStack(alignment: .leading, spacing: Theme.s2) {
            Button {
                shelf.past = nil
                model.newConversation()
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: "square.and.pencil")
                    Text("New conversation")
                    Spacer(minLength: 4)
                    Text("⌘N").font(Theme.value(10)).foregroundStyle(Theme.faint)
                }
                .frame(maxWidth: .infinity)
            }
            .disabled(model.phase != .connected || !model.canWrite || model.newConversationBusy)
            .help(model.canWrite ? HudThreadRules.buttonHelp : NewMainConversationRules.needsTypingHelp)
            .accessibilityLabel("New conversation")
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").font(.system(size: 11)).foregroundStyle(Theme.faint)
                TextField("Search titles  ⌘K", text: $shelf.search)
                    .textFieldStyle(.plain)
                    .font(.system(size: 12))
                    .focused($searchFocused)
                    .onSubmit { openFirstMatch() }
                if !shelf.search.isEmpty {
                    Button {
                        shelf.search = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill").font(.system(size: 11))
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(Theme.faint)
                    .accessibilityLabel("Clear the search")
                }
            }
            .padding(.horizontal, 8).padding(.vertical, 6)
            .background(Theme.raised, in: RoundedRectangle(cornerRadius: 7, style: .continuous))
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 1) {
                    nowSection
                    threadSection
                    historySections
                    otherSection
                }
            }
            if let error = shelf.mainJobsError {
                Text("Jobs unknown: \(error)").font(Theme.mono(9)).foregroundStyle(Theme.red).lineLimit(2)
            }
        }
        .padding(10)
        .frame(width: 248)
        .frame(maxHeight: .infinity, alignment: .top)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous).stroke(Theme.stroke, lineWidth: 1))
        .onChange(of: shelf.searchFocusToken) { searchFocused = true }
        .alert("Rename conversation", isPresented: Binding(
            get: { shelf.renaming != nil },
            set: { if !$0 { shelf.renaming = nil } }
        )) {
            TextField("Name", text: $renameText)
            Button("Save") {
                if let entry = shelf.renaming { shelf.rename(entry.id, to: renameText) }
                shelf.renaming = nil
            }
            Button("Cancel", role: .cancel) { shelf.renaming = nil }
        } message: {
            Text("Only this Mac's list changes. Leave it empty to use the first line again.")
        }
    }

    // MARK: Now: Main, rooms, jobs

    @ViewBuilder private var nowSection: some View {
        let selection = shelf.selection(model)
        let jobs = shelf.jobs(model)
        let cards = shelf.cardsWaiting(model)
        SectionHeader(title: "Now")
        ShelfRow(title: "Main", icon: "bubble.left.and.bubble.right",
                 detail: cards > 0 ? "\(cards) card\(cards == 1 ? "" : "s")" : mainDetail,
                 status: shelf.mainStatus(model), selected: selection == .main, shortcut: 1) {
            shelf.showMain(model)
        }
        .disabled(model.mainSessionKey == nil)
        ForEach(Array(RoomRules.builtIn.enumerated()), id: \.element.id) { position, room in
            let row = model.sessions.first { $0.key == room.key }
            ShelfRow(title: room.title.capitalized, icon: "door.left.hand.open",
                     detail: model.roomPane == room ? "open beside" : row?.updatedAt?.hudRelative,
                     status: row.map { shelf.status(of: $0, model: model) } ?? .idle,
                     selected: model.roomPane == room, shortcut: 2 + position) {
                shelf.go(to: .room(room.id), model: model)
            }
            .help("Open or close the \(room.id) room beside the conversation")
        }
        ForEach(Array(jobs.enumerated()), id: \.element.key) { position, job in
            ShelfRow(title: job.title, icon: job.isRunning ? "gearshape.2" : "checkmark.circle",
                     detail: jobDetail(job), status: shelf.status(of: job, model: model),
                     selected: selection == .session(job.key),
                     shortcut: 2 + RoomRules.builtIn.count + position) {
                shelf.showSession(job.key, model: model)
            }
            .contextMenu {
                if job.isRunning, model.canWrite {
                    Button("Stop this job") { model.stopSubagent(job.key) }
                }
            }
            .help(job.isRunning ? "A job Main started, still running. Click to watch it." : "A job Main started. Click to read it.")
        }
        if shelf.mainJobsAsOf == nil, model.phase == .connected {
            Text("Jobs: unknown until listed").font(.system(size: 10)).foregroundStyle(Theme.faint)
                .padding(.leading, 8).padding(.vertical, 2)
        }
    }

    private var mainDetail: String? {
        if model.mainSessionKey == nil { return "unknown" }
        return shelf.mainRow(model)?.updatedAt?.hudRelative
    }

    private func jobDetail(_ job: SessionRow) -> String {
        guard let started = job.startedAt else { return job.status ?? (job.isRunning ? "running" : "ended") }
        let end = job.endedAt ?? (job.isRunning ? Date() : nil)
        guard let end else { return started.hudRelative }
        let minutes = max(0, Int(end.timeIntervalSince(started) / 60))
        let length = minutes >= 60 ? "\(minutes / 60)h \(minutes % 60)m" : "\(minutes)m"
        return job.isRunning ? length : "took \(length)"
    }

    // MARK: Conversations: HUD threads (ADR 0021), live and continuable

    @ViewBuilder private var threadSection: some View {
        let threads = shelf.threads(model)
        if !threads.isEmpty {
            let firstShortcut = 2 + RoomRules.builtIn.count + shelf.jobs(model).count
            let selection = shelf.selection(model)
            SectionHeader(title: "Conversations")
            ForEach(Array(threads.enumerated()), id: \.element.key) { position, row in
                ShelfRow(title: row.title, icon: nil, detail: row.updatedAt?.hudRelative,
                         status: shelf.status(of: row, model: model),
                         selected: selection == .thread(row.key), shortcut: firstShortcut + position) {
                    shelf.go(to: .thread(row.key), model: model)
                }
                .help("A conversation of its own beside Main. Click to continue it.")
            }
        }
    }

    // MARK: Earlier Main conversations

    @ViewBuilder private var historySections: some View {
        let sections = shelf.sections()
        let firstShortcut = 2 + RoomRules.builtIn.count + shelf.jobs(model).count + shelf.threads(model).count
        let selection = shelf.selection(model)
        let flat = sections.flatMap(\.entries).map(\.id)
        ForEach(sections, id: \.title) { section in
            SectionHeader(title: section.title)
            ForEach(section.entries) { entry in
                let position = flat.firstIndex(of: entry.id) ?? 99
                ShelfRow(title: entry.displayTitle, icon: entry.pinned ? "pin.fill" : nil,
                         detail: (entry.lastAt ?? entry.startedAt)?.hudRelative,
                         status: .idle, selected: selection == .past(entry.id),
                         shortcut: firstShortcut + position) {
                    shelf.open(entry, model: model)
                }
                .contextMenu {
                    Button("Continue in Main") { shelf.continueInMain(entry, model: model) }
                    Button(entry.pinned ? "Unpin" : "Pin") { shelf.setPinned(entry.id, !entry.pinned) }
                    Button("Rename…") {
                        renameText = entry.customTitle ?? entry.title
                        shelf.renaming = entry
                    }
                    Divider()
                    Button("Remove from this list") { shelf.remove(entry.id) }
                }
                .help("An earlier Main conversation. Click to read it; right-click to continue, pin or rename.")
            }
        }
        if sections.isEmpty {
            SectionHeader(title: "Earlier")
            Text(shelf.search.isEmpty
                 ? "Main conversations appear here once this HUD has shown them. Ones from before this build aren't listed."
                 : "No title matches.")
                .font(.system(size: 11)).foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 8)
        }
    }

    // MARK: Other sessions (earlier "+" chats and the like)

    @ViewBuilder private var otherSection: some View {
        let others = shelf.otherSessions(model)
        if !others.isEmpty {
            Button {
                showOthers.toggle()
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: showOthers ? "chevron.down" : "chevron.right").font(.system(size: 8, weight: .semibold))
                    Text("OTHER SESSIONS (\(others.count))").font(.system(size: 10, weight: .semibold)).tracking(0.8)
                    Spacer()
                }
                .foregroundStyle(Theme.faint)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 8).padding(.top, 12).padding(.bottom, 3)
            .help("Sessions that aren't Main: earlier sandboxed \"+\" chats and finished jobs")
            if showOthers {
                let selection = shelf.selection(model)
                ForEach(others.prefix(20)) { row in
                    ShelfRow(title: row.title, icon: nil, detail: row.updatedAt?.hudRelative,
                             status: shelf.status(of: row, model: model),
                             selected: selection == .session(row.key), shortcut: nil) {
                        shelf.showSession(row.key, model: model)
                    }
                }
            }
        }
    }

    private func openFirstMatch() {
        if let entry = shelf.sections().first?.entries.first { shelf.open(entry, model: model) }
    }
}

private struct SectionHeader: View {
    let title: String

    var body: some View {
        Text(title.uppercased())
            .font(.system(size: 10, weight: .semibold))
            .tracking(0.8)
            .foregroundStyle(Theme.faint)
            .padding(.horizontal, 8)
            .padding(.top, 12)
            .padding(.bottom, 3)
    }
}

struct ShelfRow: View {
    let title: String
    let icon: String?
    let detail: String?
    let status: ConversationStatus
    let selected: Bool
    let shortcut: Int?
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 7) {
                statusMark.frame(width: 8)
                if let icon {
                    Image(systemName: icon).font(.system(size: 10)).foregroundStyle(Theme.dim).frame(width: 13)
                }
                Text(title)
                    .font(.system(size: 12, weight: selected || status == .unread ? .semibold : .regular))
                    .foregroundStyle(Theme.text)
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer(minLength: 4)
                Text(trailing)
                    .font(Theme.value(10))
                    .foregroundStyle(trailingColor)
                    .lineLimit(1)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 5)
            .background(selected ? Theme.raised : (hovering ? Color.white.opacity(0.035) : .clear),
                        in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .accessibilityLabel(accessibilityText)
    }

    private var trailing: String {
        if hovering, let shortcut, shortcut <= 9 { return "⌘\(shortcut)" }
        switch status {
        case .waitingForCard: return detail ?? status.rawValue
        case .running: return detail.map { "running · \($0)" } ?? "running"
        default: return detail ?? ""
        }
    }

    private var trailingColor: Color {
        switch status {
        case .waitingForCard: return Theme.red
        case .running: return Theme.amber
        case .unread: return Theme.accent
        case .idle: return Theme.faint
        }
    }

    @ViewBuilder private var statusMark: some View {
        switch status {
        case .waitingForCard: Circle().fill(Theme.red).frame(width: 7, height: 7)
        case .running: Circle().fill(Theme.amber).frame(width: 7, height: 7)
        case .unread: Circle().fill(Theme.accent).frame(width: 7, height: 7)
        case .idle: Color.clear.frame(width: 7, height: 7)
        }
    }

    private var accessibilityText: String {
        var text = title
        if status != .idle { text += ", \(status.rawValue)" }
        if let detail { text += ", \(detail)" }
        return text
    }
}

// MARK: - An earlier conversation, read-only

struct PastConversationView: View {
    @Environment(HUDModel.self) private var model
    let past: PastConversation
    private var shelf: ConversationShelf { .shared }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                if !shelf.sidebarShown { SidebarToggle() }
                Image(systemName: "clock.arrow.circlepath").font(.system(size: 12)).foregroundStyle(Theme.dim)
                Text(past.entry.displayTitle).font(.system(size: 13, weight: .semibold)).lineLimit(1)
                Text("Earlier Main conversation · read only")
                    .font(.system(size: 11)).foregroundStyle(Theme.faint).lineLimit(1)
                Spacer(minLength: 6)
                Button {
                    shelf.continueInMain(past.entry, model: model)
                } label: {
                    Label("Continue in Main", systemImage: "arrowshape.turn.up.left")
                }
                .buttonStyle(HUDButtonStyle(kind: .prominent, compact: true))
                .disabled(!model.canWrite)
                .help("Back to Main with a line in the message box that points Jorah at this conversation. Nothing is sent until you send it. Jorah reads the old conversation with sessions_history, which counts as reading outside text, so later actions in that turn may ask for a card.")
                Button("Back to Main") { shelf.showMain(model) }
                    .buttonStyle(HUDButtonStyle(compact: true))
                    .help("Back to the live Main conversation (Esc)")
                if !shelf.inspectorShown { InspectorToggle() }
            }
            Divider().overlay(Theme.stroke)
            if past.loading {
                UnknownText(text: "Reading it from Main's history…")
            }
            if let error = past.error {
                Text(error).font(.system(size: 12)).foregroundStyle(Theme.red)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 10) {
                    ForEach(past.lines) { line in
                        ChatLineView(line: line).id(line.id)
                    }
                }
                .frame(maxWidth: ReadingColumn.width, alignment: .leading)
                .frame(maxWidth: .infinity)
            }
            if let asOf = past.asOf {
                Text("Up to 100 messages around the latest one this Mac saw · read at \(asOf.hudTime)")
                    .font(.system(size: 10)).foregroundStyle(Theme.faint)
            }
        }
        .hudSurface()
    }
}

enum ReadingColumn {
    /// The transcript and composer stay this wide at most, centred in a wide window.
    static let width: CGFloat = 780
}

// MARK: - Column toggles

struct SidebarToggle: View {
    var body: some View {
        Button {
            withAnimation(.easeOut(duration: 0.15)) { ConversationShelf.shared.sidebarShown.toggle() }
        } label: {
            Image(systemName: "sidebar.left")
        }
        .buttonStyle(.plain)
        .foregroundStyle(Theme.dim)
        .help(ConversationShelf.shared.sidebarShown ? "Hide the sidebar (⌘\\)" : "Show the sidebar (⌘\\)")
        .accessibilityLabel(ConversationShelf.shared.sidebarShown ? "Hide the sidebar" : "Show the sidebar")
    }
}

struct InspectorToggle: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        let shelf = ConversationShelf.shared
        let pinnedOpen = shelf.cardsWaiting(model) > 0
        Button {
            withAnimation(.easeOut(duration: 0.15)) { shelf.inspectorShown.toggle() }
        } label: {
            Image(systemName: "sidebar.right")
        }
        .buttonStyle(.plain)
        .foregroundStyle(Theme.dim)
        .help(pinnedOpen
              ? "The right column stays open while a card is waiting (⌘⇧\\)"
              : (shelf.inspectorShown ? "Hide the right column (⌘⇧\\)" : "Show the right column (⌘⇧\\)"))
        .accessibilityLabel(shelf.inspectorShown ? "Hide the right column" : "Show the right column")
    }
}

// MARK: - Right column

struct InspectorView: View {
    @Environment(HUDModel.self) private var model
    private var shelf: ConversationShelf { .shared }

    /// The panels below the state, in chip order.
    private var panelNames: [String] {
        ["Sub-agents", "Schedule", "Devices", "Health"] + (model.hudSettings.panelPC ? ["PC"] : [])
    }

    var body: some View {
        // Cards come first: while a card or an update waits, the work stream and panels step aside
        // so the cards get the column's height.
        let cardsFirst = shelf.cardsWaiting(model) > 0 || model.update.card != nil
        VStack(spacing: 10) {
            CoreView().layoutPriority(1)
            if model.commandMode {
                if cardsFirst {
                    Text("Work stream and panels are folded away while a card waits.")
                        .font(.system(size: 10)).foregroundStyle(Theme.faint)
                        .frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    WorkStreamView().frame(minHeight: 90, maxHeight: .infinity)
                    chips
                    ForEach(panelNames.filter { shelf.openSections.contains($0) }, id: \.self) { name in
                        panel(name)
                            .environment(\.hudFold, HUDFold(isOpen: true) { toggle(name) })
                            .frame(height: 168)
                    }
                }
            }
        }
    }

    /// One row of toggles instead of a folded header per panel.
    private var chips: some View {
        HStack(spacing: 4) {
            ForEach(panelNames, id: \.self) { name in
                let open = shelf.openSections.contains(name)
                Button {
                    toggle(name)
                } label: {
                    Text(name)
                        .font(.system(size: 10, weight: .medium))
                        .padding(.horizontal, 7).padding(.vertical, 3)
                        .background(open ? Theme.raised : Color.clear, in: Capsule())
                        .overlay(Capsule().stroke(Theme.stroke, lineWidth: 1))
                        .foregroundStyle(open ? Theme.text : Theme.dim)
                }
                .buttonStyle(.plain)
                .help(open ? "Fold the \(name) panel" : "Show the \(name) panel")
                .accessibilityLabel(open ? "Hide \(name)" : "Show \(name)")
            }
            Spacer(minLength: 0)
        }
    }

    private func toggle(_ name: String) {
        withAnimation(.easeOut(duration: 0.15)) {
            if shelf.openSections.contains(name) { shelf.openSections.remove(name) } else { shelf.openSections.insert(name) }
        }
    }

    @ViewBuilder private func panel(_ name: String) -> some View {
        switch name {
        case "Sub-agents": SubagentsPanel()
        case "Schedule": SchedulePanel()
        case "Devices": DevicesPanel()
        case "Health": HealthPanel()
        default: PCPanel()
        }
    }
}

// MARK: - Keyboard

/// Shortcuts that work whatever is shown. Hidden buttons, so they need no menu in App.swift.
struct ShelfShortcuts: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        let shelf = ConversationShelf.shared
        ZStack {
            Button("Toggle sidebar") {
                withAnimation(.easeOut(duration: 0.15)) { shelf.sidebarShown.toggle() }
            }
            .keyboardShortcut("\\", modifiers: .command)
            Button("Toggle right column") {
                withAnimation(.easeOut(duration: 0.15)) { shelf.inspectorShown.toggle() }
            }
            .keyboardShortcut("\\", modifiers: [.command, .shift])
            Button("Search conversations") {
                shelf.sidebarShown = true
                shelf.searchFocusToken += 1
            }
            .keyboardShortcut("k", modifiers: .command)
            Button("New conversation") {
                shelf.past = nil
                model.newConversation()
            }
            .keyboardShortcut("n", modifiers: .command)
            .disabled(model.phase != .connected || !model.canWrite || model.newConversationBusy)
            Button("Previous conversation") { shelf.step(-1, model: model) }
                .keyboardShortcut("[", modifiers: .command)
            Button("Next conversation") { shelf.step(1, model: model) }
                .keyboardShortcut("]", modifiers: .command)
            Button("Back to Main") { shelf.showMain(model) }
                .keyboardShortcut(.escape, modifiers: [])
                .disabled(shelf.past == nil && model.isViewingMain)
            ForEach(1...9, id: \.self) { number in
                Button("Go to row \(number)") { shelf.jump(number - 1, model: model) }
                    .keyboardShortcut(KeyEquivalent(Character("\(number)")), modifiers: .command)
            }
        }
        .opacity(0)
        .frame(width: 0, height: 0)
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}
