import HUDCore
import SwiftUI
import UniformTypeIdentifiers

struct HUDView: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        @Bindable var model = model
        VStack(spacing: Theme.s3) {
            // The top row shares the title bar's height, clear of the window buttons.
            Group {
                if model.driveSince != nil { DriveBanner() }
                TopBar()
            }
            .padding(.leading, 70)
            if model.studioMode {
                // Studio mode (#30) takes the window below the top bar; STUDIO there switches back.
                // The teleprompter stays its own window, next to the lens. Approvals stay cards.
                StudioView(model: AppState.studio, teleprompter: AppState.teleprompter)
            } else {
            HStack(spacing: 12) {
                ConversationView()
                    .frame(minWidth: 300, idealWidth: 380, maxWidth: 440)
                if let room = model.roomPane {
                    RoomPaneView(room: room)
                        .frame(minWidth: 260, idealWidth: 330, maxWidth: 420)
                }
                CoreView()
                    .frame(minWidth: 320, maxWidth: .infinity)
                if model.commandMode {
                    VStack(spacing: 12) {
                        WorkStreamView()
                        SubagentsPanel().frame(height: 210)
                    }
                    .frame(minWidth: 280, idealWidth: 360, maxWidth: 420)
                }
            }
            if model.commandMode {
                HStack(spacing: 12) {
                    SessionsPanel()
                    SchedulePanel()
                    DevicesPanel()
                    HealthPanel()
                    if model.hudSettings.panelPC { PCPanel() }
                }
                .frame(height: 190)
            }
            }
        }
        .buttonStyle(HUDButtonStyle())
        .padding(.horizontal, Theme.s4)
        .padding(.top, 9)
        .padding(.bottom, Theme.s4)
        .frame(minWidth: 980, minHeight: 640)
        .background(Theme.background)
        .ignoresSafeArea(.container, edges: .top)
        .preferredColorScheme(.dark)
        .tint(Theme.accent)
        .sheet(isPresented: $model.showPairing) {
            PairingView().environment(model)
        }
        .sheet(isPresented: $model.showPower) {
            PowerView().environment(model)
        }
        .sheet(isPresented: $model.showBrain) {
            BrainView().environment(model)
        }
        .sheet(isPresented: $model.showPhraseSheet) {
            PhraseView().environment(model)
        }
    }
}

// MARK: - Top bar

struct TopBar: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        @Bindable var model = model
        HStack(spacing: Theme.s2 + 2) {
            Text("JORAH")
                .font(.system(size: 15, weight: .bold, design: .rounded))
                .tracking(3.5)
                .foregroundStyle(Theme.accent)
                .padding(.trailing, Theme.s1)
            LinkPill()
            if model.isDemo {
                StatusCapsule(text: "Demo data · not connected", color: Theme.amber, dot: false)
            }
            Spacer()
            TimelineView(.periodic(from: .now, by: 1)) { timeline in
                HStack(spacing: Theme.s4) {
                    stat("GATEWAY", model.serverVersion ?? "unknown")
                    stat("UP", uptime(at: timeline.date))
                    stat("LOCAL", timeline.date.formatted(date: .omitted, time: .standard))
                }
            }
            .padding(.trailing, Theme.s2)
            Button {
                model.showBrain = true
            } label: {
                HStack(spacing: 5) {
                    Text("Bills").foregroundStyle(Theme.dim)
                    Text(brainLabel)
                }
            }
            .disabled(model.isDemo)
            .help("Switch Jorah between your Max plan and the API key")
            .accessibilityLabel("Jorah bills: \(brainLabel)")
            Button {
                model.showPower = true
            } label: {
                Text(model.pausedAt == nil ? "Kill switch" : "Resume")
            }
            .buttonStyle(HUDButtonStyle(kind: model.pausedAt == nil ? .destructive : .caution))
            .disabled(model.isDemo)
            .help("Pause Jorah on the PC to free its GPU, memory and CPU, or bring it back")
            if !model.isDemo {
                // Drive mode (ADR 0012): grey when off, orange when on, like COMMAND beside it.
                Toggle(isOn: Binding(get: { model.driveSince != nil }, set: { _ in model.toggleDrive() })) {
                    Label(model.driveSince == nil ? "Claude Code" : "Claude driving", systemImage: "keyboard")
                }
                .toggleStyle(HUDToggleStyle(tint: Theme.orange))
                .help(model.driveSince == nil
                      ? "Let Claude Code type here as you, read this chat and deny cards (never allow) until you switch it off"
                      : "Claude Code is driving. Click to switch it off.")
                .accessibilityLabel(model.driveSince == nil ? "Let Claude Code drive" : "Stop Claude Code driving")
            }
            // Live setting panel_studio (ADR 0019 L1) hides the button, never while Studio mode is on.
            if model.hudSettings.panelStudio || model.studioMode {
                Toggle(isOn: $model.studioMode) {
                    Label("Studio", systemImage: "film")
                }
                .toggleStyle(HUDToggleStyle())
                .help(model.studioMode ? "Back to the HUD" : "Studio mode: video projects, the cut, proxies, gates and the upload pack")
                .accessibilityLabel(model.studioMode ? "Leave Studio mode" : "Studio mode")
            }
            Toggle(isOn: $model.commandMode) {
                Label(model.commandMode ? "Command" : "Calm",
                      systemImage: model.commandMode ? "square.grid.2x2" : "circle")
            }
            .toggleStyle(HUDToggleStyle())
            .help("Switch between the calm view and the full command view")
            // An AppKit menu built at the click, so nothing resets it while open (HUDCore/GearMenu.swift).
            GearMenuButton()
        }
    }

    private var brainLabel: String {
        if model.brainBusy { return "…" }
        switch model.brainLane {
        case .api: return "API key"
        case .max: return "Max plan"
        case .mixed: return "Mixed"
        case .unknown: return "unknown"
        }
    }

    private func stat(_ name: String, _ value: String) -> some View {
        HStack(spacing: 5) {
            Text(name).font(.system(size: 11)).foregroundStyle(Theme.faint)
            Text(value).font(Theme.value(12)).foregroundStyle(Theme.text)
        }
    }

    private func uptime(at now: Date) -> String {
        guard let base = model.gatewayUptimeAtHello, model.phase == .connected || model.isDemo else { return "unknown" }
        let seconds = Int(base.ms / 1000 + now.timeIntervalSince(base.at))
        let days = seconds / 86400, hours = (seconds % 86400) / 3600, minutes = (seconds % 3600) / 60
        if days > 0 { return "\(days)d \(hours)h" }
        return "\(hours)h \(minutes)m"
    }
}

struct LinkPill: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        let (text, color) = description
        StatusCapsule(text: text, color: color)
        .accessibilityLabel("Link: \(text)")
    }

    private var description: (String, Color) {
        if model.isDemo { return ("No link", Theme.amber) }
        if model.pausedAt != nil { return ("Paused on the PC", Theme.amber) }
        switch model.phase {
        case .connected:
            return (model.canWrite ? "Linked · read + type" : "Linked · read only", Theme.green)
        case .connecting: return ("Connecting", Theme.amber)
        case .pairingRequired: return ("Waiting for approval", Theme.amber)
        case .idle: return ("Not connected", Theme.dim)
        case .failed: return ("Link failed", Theme.red)
        }
    }
}

// MARK: - Centre

struct CoreView: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        VStack(spacing: Theme.s3) {
            // A staged HUD build this HUD checked itself (ADR 0019 layer 3), above the approval cards.
            UpdateCardView()
            ApprovalsPanel()
            // The animated orb that stood here was removed: it redrew 60 times a second and cost
            // the Mac 34–57% CPU. The state is written instead; "Cut off" is in the voice bar.
            Spacer(minLength: 0)
            // Every input of the state is observed, so a change redraws this at once. The one change
            // that comes with time alone, "REPLYING" ending 1.5 s after the last reply text, gets one
            // redraw of its own instead of a timer every half second.
            let replyEnds = model.lastDeltaAt.map { [$0.addingTimeInterval(1.6)] } ?? []
            let _ = model.orbState
            TimelineView(.explicit(replyEnds)) { _ in
                let state = model.orbState
                VStack(spacing: Theme.s1 + 2) {
                    Text(state.rawValue)
                        .font(.system(size: 22, weight: .semibold, design: .rounded))
                        .tracking(4)
                        .foregroundStyle(state == .offline ? Theme.dim : Theme.text)
                    Text(subtitle(for: state))
                        .font(.system(size: 13))
                        .foregroundStyle(Theme.dim)
                        .lineLimit(1)
                }
            }
            if case .failed(let reason) = model.phase {
                Text(reason).font(.system(size: 12)).foregroundStyle(Theme.red).multilineTextAlignment(.center)
            }
            Spacer(minLength: 0)
            VoiceBar()
            if let full = model.fullReply {
                FullReplyCard(text: full) { model.fullReply = nil }
            }
            EventTicker().frame(height: 86)
        }
        .frame(maxWidth: 640)
        .frame(maxWidth: .infinity)
        .padding(.vertical, Theme.s1)
    }

    private func subtitle(for state: OrbState) -> String {
        if model.voiceState.isSessionOpen {
            switch model.voiceState {
            case .connecting: return "opening the voice link"
            case .listening: return model.lastHeard.map { heardText($0) } ?? "go ahead"
            case .thinking: return model.lastHeard.map { heardText($0) } ?? "thinking"
            case .speaking: return model.lastSpoken.map { HUDModel.clip($0, 70) } ?? "speaking"
            default: break
            }
        }
        switch state {
        case .listening: return "go ahead"
        case .offline: return model.pausedAt == nil ? "no link to the Gateway" : "paused on the PC from this Mac"
        case .acting:
            let running = model.activity.filter { $0.state == .running }
            if let latest = running.last {
                return running.count > 1 ? "\(latest.name) + \(running.count - 1) more" : latest.name
            }
            return ""
        case .thinking: return "\(model.activeRuns.count) run\(model.activeRuns.count == 1 ? "" : "s") in progress"
        case .speaking: return "writing a reply"
        case .idle:
            if model.voiceState == .waitingForWake {
                return model.wakeHeard.map { "say \"Jorah\" · heard: \(HUDModel.clip($0, 50))" } ?? "say \"Jorah\""
            }
            return model.currentSessionKey ?? "session unknown"
        }
    }

    /// What the PC heard; a turn it sent to a project room ("Arm, …") says which room.
    private func heardText(_ text: String) -> String {
        guard let room = model.lastHeardRoom else { return "heard: \(HUDModel.clip(text, 60))" }
        return "heard → \(HUDModel.clip(room, 20)): \(HUDModel.clip(text, 50))"
    }
}

/// The whole of a long voice reply. Jorah speaks only an overview; "read the whole message" reads this.
struct FullReplyCard: View {
    let text: String
    let onClose: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.s2) {
            HStack {
                Text("FULL MESSAGE").font(.system(size: 11, weight: .semibold)).tracking(0.9).foregroundStyle(Theme.dim)
                Spacer()
                Text("say \"read the whole message\"").font(.system(size: 11)).foregroundStyle(Theme.faint)
                Button(action: onClose) { Image(systemName: "xmark") }
                    .buttonStyle(.plain).foregroundStyle(Theme.dim)
                    .help("Close the full message")
                    .accessibilityLabel("Close the full message")
            }
            ScrollView {
                Text(Self.rendered(text))
                    .font(.system(size: 13))
                    .lineSpacing(3)
                    .foregroundStyle(Theme.text)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 160)
        }
        .padding(Theme.s4 - 2)
        .frame(maxWidth: .infinity)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous).stroke(Theme.stroke, lineWidth: 1))
    }

    /// Bold, code and links from Markdown; bullets and line breaks kept as written.
    static func rendered(_ text: String) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        return (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
    }
}

/// Voice controls, and a plain statement of where the microphone's audio is going.
struct VoiceBar: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        VStack(spacing: Theme.s2) {
            HStack(spacing: Theme.s3) {
                Button { model.toggleTalk() } label: {
                    Label(model.voiceState.isSessionOpen ? "End" : "Talk",
                          systemImage: model.voiceState.isSessionOpen ? "stop.fill" : "mic.fill")
                        .frame(minWidth: 64)
                }
                    .buttonStyle(HUDButtonStyle(kind: model.voiceState.isSessionOpen ? .destructive : .prominent))
                    .keyboardShortcut("t", modifiers: [.command])
                    .help("Open or close a voice session with Jorah (Command-T)")
                if model.voiceState == .speaking {
                    Button("Cut off") { model.voice.interrupt() }
                }
                Toggle(isOn: Binding(get: { model.wakeEnabled }, set: { model.setWake($0) })) {
                    Text("Wake word").font(.system(size: 12)).foregroundStyle(Theme.dim)
                }
                .toggleStyle(.switch)
                .controlSize(.mini)
                .help("Listen on this Mac for \"Jorah\" or \"hey Jorah\"")
            }
            .disabled(model.isDemo)
            HStack(spacing: 6) {
                Circle().fill(micColor).frame(width: 7, height: 7)
                Text(micText).font(Theme.label(9)).foregroundStyle(micColor)
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Microphone: \(micText)")
            HStack(spacing: 8) {
                Text(verbatim: "Voice confirmation phrase").font(.system(size: 11)).foregroundStyle(Theme.faint)
                Circle().fill(phraseColor).frame(width: 6, height: 6)
                Text(verbatim: phraseText).font(Theme.label(9)).foregroundStyle(phraseColor)
                Button(model.phraseState.isSet == true ? "Change…" : "Set…") {
                    model.showPhraseSheet = true
                }
                .buttonStyle(HUDButtonStyle(compact: true))
                .disabled(model.isDemo)
                .help("Set, change, or remove your voice confirmation phrase")
            }
            if let error = model.voiceError {
                Text(error).font(.system(size: 12)).foregroundStyle(Theme.red)
                    .multilineTextAlignment(.center).frame(maxWidth: 420)
            }
        }
    }

    private var micText: String {
        if model.isDemo { return "Mic off · demo" }
        switch model.voiceState {
        case .off: return "Mic off"
        case .waitingForWake: return "Mic on · wake word only · audio stays on this Mac"
        case .connecting: return "Opening voice link to the PC"
        case .listening, .thinking, .speaking: return "Mic live · audio goes to jorah-voice on the PC"
        }
    }

    private var micColor: Color {
        switch model.voiceState {
        case .off: return Theme.dim
        case .waitingForWake: return Theme.accent
        default: return Theme.amber
        }
    }

    private var phraseText: String {
        if model.isDemo { return "unknown" }
        if model.phraseBusy { return "checking…" }
        return model.phraseState.summaryText
    }

    private var phraseColor: Color {
        if model.isDemo || model.phraseBusy { return Theme.dim }
        if model.phraseState.isLocked { return Theme.red }
        switch model.phraseState {
        case .set: return Theme.green
        case .notSet, .unknown: return Theme.dim
        }
    }
}

/// The raw event names as they arrive: proof of life for the link.
struct EventTicker: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("EVENTS").font(.system(size: 10, weight: .semibold)).tracking(0.9).foregroundStyle(Theme.faint)
                .padding(.bottom, 2)
            ForEach(model.ticker.suffix(4)) { tick in
                HStack(spacing: Theme.s3) {
                    Text(tick.at.formatted(date: .omitted, time: .standard))
                        .foregroundStyle(Theme.faint)
                    Text(tick.name).foregroundStyle(Theme.dim)
                    Spacer()
                }
                .font(Theme.mono(10))
            }
            if model.ticker.isEmpty {
                Text("no events yet").font(Theme.mono(10)).foregroundStyle(Theme.faint)
            }
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, Theme.s4 - 2)
    }
}

// MARK: - Conversation

struct ConversationView: View {
    @Environment(HUDModel.self) private var model
    @FocusState private var focused: Bool

    var body: some View {
        @Bindable var model = model
        HUDPanel(title: "Conversation", asOf: model.historyAsOf, isDemo: model.isDemo) {
            SessionBar()
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        if model.lines.isEmpty {
                            UnknownText(text: model.phase == .connected ? "No messages in this session." : "Transcript unknown until linked.")
                        }
                        ForEach(model.lines) { line in
                            ChatLineView(line: line).id(line.id)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .onChange(of: model.lines.last) {
                    if let last = model.lines.last { proxy.scrollTo(last.id, anchor: .bottom) }
                }
            }
            if let error = model.sendError {
                Text(error).font(.system(size: 12)).foregroundStyle(Theme.red)
            }
            if let route = RoomRules.typed(model.draft) {
                RoomRouteChip(room: route.room)
            }
            if memos.tray.isShown {
                PendingVoiceMemosRow(composer: memos)
            }
            if !model.pendingImages.isEmpty || model.preparingImages > 0 || model.attachNote != nil {
                PendingImagesRow()
            }
            HStack(spacing: 8) {
                Button {
                    pickImages()
                } label: {
                    Image(systemName: "paperclip").font(.system(size: 13))
                }
                .buttonStyle(.plain)
                .foregroundStyle(canSend ? Theme.text : Theme.dim)
                .disabled(!canSend)
                .help("Attach pictures or a voice memo (or paste with ⌘V, or drop them here)")
                .accessibilityLabel("Attach pictures or a voice memo")
                TextField(placeholder, text: $model.draft, axis: .vertical)
                    .textFieldStyle(.plain)
                    .lineLimit(1...6)
                    .help("Return sends. Shift-Return starts a new line.")
                    .font(.system(size: 13))
                    .focused($focused)
                    .disabled(!canSend)
                    .onSubmit { model.send() }
                    .padding(.horizontal, 10).padding(.vertical, 8)
                    .background(Theme.raised, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous)
                        .stroke(dropTargeted || focused ? Theme.accent.opacity(0.7) : Theme.stroke, lineWidth: 1))
                if !model.activeRuns.isEmpty, model.canWrite {
                    Button("Stop") { model.stopRun() }
                        .buttonStyle(HUDButtonStyle(kind: .destructive))
                        .help("Stop the run in this session")
                }
                Button("Send") { model.send() }
                    .buttonStyle(HUDButtonStyle(kind: .prominent))
                    .keyboardShortcut(.return, modifiers: .command)
                    .disabled(!canSend || model.preparingImages > 0 || VoiceMemoComposer.shared.tray.reading > 0
                              || (model.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && model.pendingImages.isEmpty
                                  && VoiceMemoComposer.shared.tray.memos.isEmpty))
            }
            .onDrop(of: [.fileURL, .image, .audio], isTargeted: $dropTargeted) { providers in
                guard canSend else { return false }
                return dropImages(providers)
            }
        }
        .onChange(of: focused) { model.composerFocused = focused }
        .onAppear { PasteMonitor.install(model) }
    }

    @State private var dropTargeted = false
    private var memos: VoiceMemoComposer { .shared }

    private func pickImages() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.image] + VoiceMemoComposer.pickerTypes
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = false
        panel.message = "Pictures (up to \(ImagePrep.maxImagesPerMessage) per message) or a voice memo for Jorah"
        guard panel.runModal() == .OK else { return }
        let files = VoiceMemoRules.split(panel.urls)
        memos.attach(urls: files.audio)
        if !files.others.isEmpty { model.attach(urls: files.others, origin: "file") }
        focused = true
    }

    private func dropImages(_ providers: [NSItemProvider]) -> Bool {
        let files = providers.filter { $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) }
        let images = providers.filter { provider in
            !files.contains(provider) && provider.hasItemConformingToTypeIdentifier(UTType.image.identifier)
        }
        // Audio dragged as data, not as a file (a recording dragged out of an app).
        let audio = providers.filter { provider in
            !files.contains(provider) && !images.contains(provider) && provider.hasItemConformingToTypeIdentifier(UTType.audio.identifier)
        }
        guard !files.isEmpty || !images.isEmpty || !audio.isEmpty else { return false }
        memos.attach(providers: audio)
        // Gather the whole drop first, so all its pictures share the budget as one batch.
        Task { @MainActor in
            var urls: [URL] = []
            for provider in files {
                let url: URL? = await withCheckedContinuation { done in
                    _ = provider.loadObject(ofClass: URL.self) { url, _ in done.resume(returning: url) }
                }
                if let url { urls.append(url) }
            }
            var data: [(Data, String?)] = []
            for provider in images {
                let bytes: Data? = await withCheckedContinuation { done in
                    provider.loadDataRepresentation(forTypeIdentifier: UTType.image.identifier) { bytes, _ in done.resume(returning: bytes) }
                }
                if let bytes { data.append((bytes, provider.suggestedName)) }
            }
            // Voice memos go to their own row; everything else to the pictures, which refuse what isn't one.
            let split = VoiceMemoRules.split(urls)
            memos.attach(urls: split.audio)
            if !split.others.isEmpty || !data.isEmpty { model.attach(urls: split.others, data: data, origin: "file") }
        }
        return true
    }

    private var canSend: Bool { model.phase == .connected && model.canWrite && model.currentSessionKey != nil }

    private var placeholder: String {
        if model.isDemo { return "Demo: typing is off" }
        if model.phase != .connected { return "Not linked" }
        if !model.canWrite { return "Read only. Pair again with typing to send." }
        return "Message Jorah"
    }
}

/// Pictures waiting to be sent, each with its size and a remove button.
struct PendingImagesRow: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(model.pendingImages) { item in
                        HStack(spacing: 6) {
                            Image(nsImage: item.thumbnail)
                                .resizable()
                                .aspectRatio(contentMode: .fill)
                                .frame(width: 36, height: 36)
                                .clipShape(RoundedRectangle(cornerRadius: 5, style: .continuous))
                            VStack(alignment: .leading, spacing: 1) {
                                Text(item.prepared.fileName).font(Theme.mono(9)).lineLimit(1).frame(maxWidth: 120, alignment: .leading)
                                Text("\(item.prepared.width)×\(item.prepared.height) · \(Self.size(item.prepared.sizeBytes))")
                                    .font(Theme.mono(9)).foregroundStyle(Theme.dim)
                            }
                            Button {
                                model.removePending(id: item.id)
                            } label: {
                                Image(systemName: "xmark").font(.system(size: 9, weight: .bold))
                            }
                            .buttonStyle(.plain)
                            .foregroundStyle(Theme.dim)
                            .help("Remove this picture")
                            .accessibilityLabel("Remove \(item.prepared.fileName)")
                        }
                        .padding(4)
                        .background(Theme.raised, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                    }
                    if model.preparingImages > 0 {
                        ProgressView().controlSize(.small)
                        Text("Preparing…").font(Theme.mono(9)).foregroundStyle(Theme.dim)
                    }
                }
            }
            if !model.pendingImages.isEmpty {
                let total = model.pendingImages.reduce(0) { $0 + $1.prepared.sizeBytes }
                Text("\(model.pendingImages.count) of \(ImagePrep.maxImagesPerMessage) pictures · \(Self.size(total)) of \(ImagePrep.messageBudgetBytes / 1_048_576) MB")
                    .font(Theme.mono(9)).foregroundStyle(Theme.dim)
            }
            if let note = model.attachNote {
                Text(note).font(Theme.mono(10)).foregroundStyle(Theme.amber)
            }
        }
    }

    static func size(_ bytes: Int) -> String {
        bytes >= 1_048_576 ? String(format: "%.1f MB", Double(bytes) / 1_048_576) : "\(max(1, bytes / 1024)) KB"
    }
}

/// Keys in the composer that the text field doesn't handle the HUD's way, through a local key monitor:
/// - ⌘V with a picture on the clipboard attaches it (the field's own paste ignores images), and audio
///   files copied in Finder attach as voice memos; anything else pastes as usual.
/// - Shift-Return (or Shift-Enter on a keypad) starts a new line. Return and ⌘Return still send.
@MainActor
enum PasteMonitor {
    private static var monitor: Any?

    static func install(_ model: HUDModel) {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
            if flags == .shift, event.keyCode == 36 || event.keyCode == 76, model.composerFocused,
               let editor = event.window?.firstResponder as? NSTextView, !editor.hasMarkedText() {
                editor.insertNewlineIgnoringFieldEditor(nil)
                return nil
            }
            guard flags == .command, event.charactersIgnoringModifiers?.lowercased() == "v",
                  model.composerFocused else { return event }
            let memo = model.canAttach && VoiceMemoComposer.shared.attachFromPasteboard()
            let picture = model.attachFromPasteboard()
            return memo || picture ? nil : event
        }
    }
}

/// Which conversation is on screen, a picker to change it, and a button for a new one.
struct SessionBar: View {
    @Environment(HUDModel.self) private var model
    @State private var copied = false

    /// Puts every line of the shown conversation on the clipboard, oldest first, as plain text.
    private func copyConversation() {
        let text = ChatLineView.transcript(model.lines, title: model.currentSessionTitle)
        let board = NSPasteboard.general
        board.clearContents()
        board.setString(text, forType: .string)
        copied = true
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(1.5))
            copied = false
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Menu {
                    if let main = model.mainSessionKey {
                        Button("Main") { model.switchSession(to: main) }
                        Divider()
                    }
                    ForEach(model.sessions.filter { $0.key != model.mainSessionKey && !model.isHomeSession($0) }.prefix(25)) { row in
                        Button(row.active ? "\(row.title)  (running)" : row.title) {
                            model.switchSession(to: row.key)
                        }
                    }
                    if model.sessionsAsOf == nil {
                        Text("Session list unknown")
                    }
                } label: {
                    Text(model.currentSessionTitle).font(.system(size: 12, weight: .medium)).lineLimit(1)
                        .foregroundStyle(Theme.text)
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .disabled(model.phase != .connected)
                .help("Choose which conversation to show")
                .accessibilityLabel("Conversation: \(model.currentSessionTitle)")
                // Live setting panel_rooms (ADR 0019 L1); the chips stay while a room pane is open.
                if model.hudSettings.panelRooms || model.roomPane != nil {
                    ForEach(RoomRules.builtIn, id: \.id) { room in
                        RoomChip(room: room)
                    }
                }
                Spacer()
                Button {
                    copyConversation()
                } label: {
                    Label(copied ? "Copied" : "Copy", systemImage: copied ? "checkmark" : "doc.on.doc")
                }
                .buttonStyle(HUDButtonStyle(compact: true))
                .keyboardShortcut("c", modifiers: [.command, .shift])
                .disabled(model.lines.isEmpty)
                .help("Copy the whole conversation as text (Command-Shift-C)")
                .accessibilityLabel("Copy the whole conversation")
                Button {
                    model.newConversation()
                } label: {
                    Label("New", systemImage: "plus")
                }
                .buttonStyle(HUDButtonStyle(compact: true))
                .keyboardShortcut("n", modifiers: [.command])
                .disabled(model.phase != .connected || !model.canWrite || model.newConversationBusy)
                .help(model.canWrite ? NewMainConversationRules.buttonHelp : NewMainConversationRules.needsTypingHelp)
                .accessibilityLabel("New Main conversation")
                .confirmationDialog(
                    "Start a new Main conversation?",
                    isPresented: Binding(
                        get: { model.newConversationConfirm != nil },
                        set: { if !$0 { model.cancelNewConversation() } }
                    ),
                    titleVisibility: .visible,
                    presenting: model.newConversationConfirm
                ) { pending in
                    // `pending` is captured when the dialog opens, so dismissal order can't lose it.
                    Button("Start new conversation", role: .destructive) { model.confirmNewConversation(pending) }
                    Button("Keep working", role: .cancel) { model.cancelNewConversation() }
                } message: { pending in
                    Text(pending.message)
                }
            }
            HStack(spacing: 8) {
                Text("Model").font(.system(size: 11)).foregroundStyle(Theme.faint)
                Menu {
                    Button(model.defaultModel.map { "Default (\($0))" } ?? "Default") { model.setModel(nil) }
                    Divider()
                    ForEach(model.models) { choice in
                        Button {
                            model.setModel(choice.ref)
                        } label: {
                            if choice.ref == model.currentModel {
                                Label(title(choice), systemImage: "checkmark")
                            } else {
                                Text(title(choice))
                            }
                        }
                        .disabled(choice.available == false)
                    }
                    if model.modelsAsOf == nil {
                        Text("Model list unknown")
                    }
                } label: {
                    Text(model.currentModel ?? "unknown")
                        .font(.system(size: 12)).lineLimit(1)
                        .foregroundStyle(model.currentModel == nil ? Theme.dim : Theme.text)
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .disabled(model.phase != .connected || !model.canWrite || model.modelBusy)
                .help(model.canWrite ? "Switch the model for this conversation" : "Needs typing access. Pair again with typing on.")
                .accessibilityLabel("Model: \(model.currentModel ?? "unknown")")
                if model.currentModelSource == "user" {
                    Text("CHOSEN").font(Theme.label(8)).foregroundStyle(Theme.accent)
                } else if model.currentModelSource == "auto" {
                    Text("AUTO").font(Theme.label(8)).foregroundStyle(Theme.dim)
                }
                Spacer()
            }
            if let error = model.modelError {
                Text(error).font(Theme.mono(10)).foregroundStyle(Theme.red)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !model.isViewingMain {
                Text("Voice talks to this conversation. Telegram talks to Main.")
                    .font(Theme.label(9)).foregroundStyle(Theme.dim)
            }
            if let error = model.sessionError {
                Text(error).font(Theme.mono(10)).foregroundStyle(Theme.red)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

extension SessionBar {
    fileprivate func title(_ choice: ModelChoice) -> String {
        var text = choice.name == choice.id ? choice.ref : "\(choice.name)  (\(choice.ref))"
        if choice.available == false {
            text += "  · unavailable" + (choice.unavailableReason.map { ": \($0)" } ?? "")
        }
        return text
    }
}

struct ChatLineView: View {
    let line: ChatLine

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.s1) {
            HStack(spacing: 6) {
                Text(who).font(.system(size: 11, weight: .semibold)).tracking(0.8).foregroundStyle(color)
                if let at = line.at {
                    Text(at.hudTime).font(Theme.value(11)).foregroundStyle(Theme.faint)
                }
                if line.streaming {
                    Text("LIVE").font(Theme.label(8)).foregroundStyle(Theme.amber)
                }
                if line.viaDrive {
                    Text("⌨ CLAUDE CODE").font(Theme.label(8)).tracking(1.0).foregroundStyle(Theme.orange)
                        .help("Claude Code typed this through drive mode, not Adam")
                        .accessibilityLabel("Typed by Claude Code")
                }
            }
            if !line.images.isEmpty {
                HStack(spacing: 6) {
                    ForEach(line.images) { picture in
                        Image(nsImage: picture.image)
                            .resizable()
                            .aspectRatio(contentMode: .fit)
                            .frame(maxWidth: 160, maxHeight: 110, alignment: .leading)
                            .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                            .accessibilityLabel("Picture you sent")
                    }
                }
            }
            if !line.text.isEmpty || (line.images.isEmpty && line.files.isEmpty) {
                Text(line.text.isEmpty ? "…" : line.text)
                    .font(.system(size: 13))
                    .lineSpacing(2)
                    .foregroundStyle(line.role == .notice ? Theme.dim : Theme.text)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            if !line.files.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(line.files) { SentFileCard(file: $0) }
                }
                .padding(.top, 2)
            }
        }
        .padding(.leading, 10)
        .overlay(alignment: .leading) { Capsule().fill(color.opacity(0.55)).frame(width: 2) }
    }

    /// The conversation as plain text: a header per message ("ADAM · 14:02"), then its text.
    /// A message that is only pictures says how many; a live reply is copied as far as it has come.
    static func transcript(_ lines: [ChatLine], title: String) -> String {
        let blocks = lines.map { line -> String in
            var header = ChatLineView(line: line).who
            if let at = line.at { header += " · " + at.hudTime }
            if line.streaming { header += " (still writing)" }
            if line.viaDrive { header += " (typed by Claude Code)" }
            var body = line.text
            if !line.images.isEmpty {
                let pictures = line.images.count == 1 ? "[1 picture]" : "[\(line.images.count) pictures]"
                body = body.isEmpty ? pictures : pictures + "\n" + body
            }
            for file in line.files {
                body += (body.isEmpty ? "" : "\n") + "[file: \(file.name)]"
            }
            return header + "\n" + body
        }
        return (["Conversation: \(title)"] + blocks).joined(separator: "\n\n") + "\n"
    }

    private var who: String {
        switch line.role {
        case .user: return "ADAM"
        case .assistant: return "JORAH"
        case .notice: return "NOTE"
        }
    }

    private var color: Color {
        switch line.role {
        case .user: return Theme.dim
        case .assistant: return Theme.accent
        case .notice: return Theme.amber
        }
    }
}

// MARK: - Drive mode

/// Shown whenever drive mode is on (ADR 0012), above everything else, with its own Stop.
struct DriveBanner: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "keyboard").font(.system(size: 15)).foregroundStyle(Theme.orange)
            VStack(alignment: .leading, spacing: 2) {
                Text("CLAUDE CODE IS DRIVING").font(.system(size: 11, weight: .bold)).tracking(0.9).foregroundStyle(Theme.orange)
                Text("On since \(model.driveSince?.hudTime ?? "now"). It can type here as you, read this chat and deny cards until you switch it off. It can't allow cards, pair, pause or resume the PC, or change the model.")
                    .font(.system(size: 11))
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 8)
            Button("Switch off") { model.stopDrive(reason: "you switched it off") }
                .buttonStyle(HUDButtonStyle(kind: .destructive))
                .help("Switch drive mode off now. The command line is refused from then on.")
        }
        .foregroundStyle(Theme.text)
        .padding(.horizontal, Theme.s3)
        .padding(.vertical, Theme.s2)
        .background(Theme.orange.opacity(0.16), in: RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous).stroke(Theme.orange.opacity(0.6), lineWidth: 1))
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Claude Code is driving the HUD")
    }
}

// MARK: - Work stream

struct WorkStreamView: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        HUDPanel(title: "Work stream", asOf: model.activity.last?.startedAt ?? model.connectedAt, isDemo: model.isDemo) {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Theme.s3) {
                    if model.activity.isEmpty {
                        UnknownText(text: model.phase == .connected
                            ? "No tool calls seen since linking."
                            : "Unknown until linked.")
                    }
                    ForEach(model.activity.reversed()) { item in
                        ActivityRow(item: item)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

/// The sub-agents the conversation on screen has spawned. Each is a session of its own.
struct SubagentsPanel: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        HUDPanel(title: "Sub-agents", asOf: model.subagentsAsOf, isDemo: model.isDemo) {
            if let error = model.subagentsError {
                Text(model.subagentsAsOf == nil ? "unknown: \(error)" : error)
                    .font(.system(size: 12)).foregroundStyle(Theme.red)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if model.subagentsAsOf == nil {
                if model.subagentsError == nil { UnknownText() }
            } else if model.subagents.isEmpty {
                UnknownText(text: "none spawned by this conversation")
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: Theme.s3) {
                        ForEach(model.subagents) { row in
                            HStack(alignment: .center, spacing: Theme.s2) {
                                Circle().fill(color(row)).frame(width: 7, height: 7)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(row.title).font(.system(size: 12, weight: .medium)).foregroundStyle(Theme.text).lineLimit(2)
                                    Text(detail(row)).font(Theme.value(11)).foregroundStyle(color(row).opacity(0.9)).lineLimit(1)
                                }
                                Spacer(minLength: 4)
                                if row.isRunning, model.canWrite {
                                    Button("Stop") { model.stopSubagent(row.key) }
                                        .buttonStyle(HUDButtonStyle(kind: .destructive, compact: true))
                                        .help("Stop this sub-agent and anything it spawned")
                                }
                                Button("Open") { model.switchSession(to: row.key) }
                                    .buttonStyle(HUDButtonStyle(compact: true))
                                    .help("Show this sub-agent's conversation")
                            }
                        }
                    }
                }
            }
        }
    }

    private func detail(_ row: SessionRow) -> String {
        var parts = [row.status ?? (row.active ? "running" : "state unknown")]
        if let model = row.displayModel { parts.append(model) }
        if let started = row.startedAt {
            let end = row.endedAt ?? Date()
            parts.append(row.endedAt == nil ? "since " + started.hudTime : String(format: "%.0fs", end.timeIntervalSince(started)))
        }
        return parts.joined(separator: " · ")
    }

    private func color(_ row: SessionRow) -> Color {
        if row.isRunning { return Theme.amber }
        switch row.status {
        case "done": return Theme.green
        case "failed", "killed", "timeout", "interrupted": return Theme.red
        default: return Theme.dim
        }
    }
}

struct ActivityRow: View {
    let item: ActivityItem

    var body: some View {
        HStack(alignment: .top, spacing: Theme.s2 + 2) {
            Group {
                switch item.state {
                case .running: ProgressView().controlSize(.mini).tint(Theme.amber)
                case .done: Image(systemName: "checkmark").foregroundStyle(Theme.green)
                case .failed: Image(systemName: "xmark").foregroundStyle(Theme.red)
                }
            }
            .font(.system(size: 10, weight: .bold))
            .frame(width: 14, height: 14)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(item.name).font(Theme.mono(12)).foregroundStyle(Theme.text)
                    if item.isSubagent {
                        Text("SUB-AGENT").font(Theme.label(8)).foregroundStyle(Theme.accent)
                    }
                    Spacer()
                    Text(timing).font(Theme.value(11)).foregroundStyle(Theme.faint)
                }
                if !item.detail.isEmpty {
                    Text(item.detail).font(Theme.mono(11)).foregroundStyle(Theme.dim).lineLimit(2)
                }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(item.name), \(stateWord), \(item.detail)")
    }

    private var stateWord: String {
        switch item.state {
        case .running: return "running"
        case .done: return "done"
        case .failed: return "failed"
        }
    }

    private var timing: String {
        guard let ended = item.endedAt else { return "since " + item.startedAt.hudTime }
        let seconds = ended.timeIntervalSince(item.startedAt)
        return seconds < 1 ? item.startedAt.hudTime : String(format: "%.1fs", seconds)
    }
}

// MARK: - Panels

struct SessionsPanel: View {
    @Environment(HUDModel.self) private var model

    private var visibleSessions: [SessionRow] {
        model.sessions.filter { !model.isHomeSession($0) }
    }

    var body: some View {
        HUDPanel(title: "Sessions", asOf: model.sessionsAsOf, isDemo: model.isDemo) {
            if model.sessionsAsOf == nil {
                UnknownText()
            } else if visibleSessions.isEmpty {
                UnknownText(text: "none")
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: Theme.s2) {
                        ForEach(visibleSessions.prefix(12)) { row in
                            Button {
                                model.switchSession(to: row.key)
                            } label: {
                            HStack(spacing: Theme.s2) {
                                Circle().fill(row.active ? Theme.amber : Theme.dim.opacity(0.4)).frame(width: 6, height: 6)
                                Text(row.title).font(.system(size: 12)).foregroundStyle(Theme.text).lineLimit(1)
                                Spacer()
                                Text(row.active ? "running" : (row.updatedAt?.hudRelative ?? "unknown"))
                                    .font(Theme.value(11))
                                    .foregroundStyle(row.active ? Theme.amber : Theme.faint)
                            }
                            .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .help("Show this conversation")
                        }
                    }
                }
            }
        }
    }
}

struct SchedulePanel: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        HUDPanel(title: "Schedule", asOf: model.cronAsOf, isDemo: model.isDemo) {
            if let error = model.cronError, model.cronAsOf == nil {
                UnknownText(text: "unknown: \(error)")
            } else if model.cronAsOf == nil {
                UnknownText()
            } else if model.cron.isEmpty {
                UnknownText(text: "no scheduled jobs")
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: Theme.s2) {
                        ForEach(model.cron) { job in
                            HStack(spacing: Theme.s2) {
                                Text(job.name).font(.system(size: 12))
                                    .foregroundStyle(job.enabled ? Theme.text : Theme.dim).lineLimit(1)
                                Spacer()
                                Text(status(job)).font(Theme.value(11)).foregroundStyle(color(job))
                            }
                        }
                    }
                }
            }
        }
    }

    private func status(_ job: CronRow) -> String {
        if job.running { return "running" }
        if !job.enabled { return "off" }
        if job.lastStatus == "error" { return "last run failed" }
        if let next = job.nextRun { return "next " + next.hudRelative }
        return "next unknown"
    }

    private func color(_ job: CronRow) -> Color {
        if job.running { return Theme.amber }
        if job.enabled, job.lastStatus == "error" { return Theme.red }
        return Theme.faint
    }
}

struct DevicesPanel: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        HUDPanel(title: "Connected", asOf: model.presenceAsOf, isDemo: model.isDemo) {
            if model.presenceAsOf == nil {
                UnknownText()
            } else if model.presence.isEmpty {
                UnknownText(text: "nothing reported")
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: Theme.s2) {
                        ForEach(model.presence) { row in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(row.label).font(.system(size: 12, weight: .medium)).foregroundStyle(Theme.text).lineLimit(1)
                                Text(row.detail.isEmpty ? "no details" : row.detail)
                                    .font(.system(size: 11)).foregroundStyle(Theme.faint).lineLimit(1)
                            }
                        }
                    }
                }
            }
        }
    }
}

struct HealthPanel: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        HUDPanel(title: "Health", asOf: model.healthAsOf, isDemo: model.isDemo) {
            VStack(alignment: .leading, spacing: Theme.s2 - 1) {
                row("Gateway", model.healthOK.map { $0 ? "ok" : "not ok" }, good: model.healthOK)
                row("Channels", model.healthAsOf == nil ? nil : (model.channels.isEmpty ? "none reported" : model.channels.joined(separator: ", ")), good: nil)
                row("Plugin errors", model.pluginErrors.map(String.init), good: model.pluginErrors.map { $0 == 0 })
                row("Heartbeat", model.heartbeatSeconds.map { "every \($0)s" }, good: nil)
                TimelineView(.periodic(from: .now, by: 5)) { _ in
                    row("Last tick", model.lastTickAt?.hudRelative, good: nil)
                }
                row("Access", model.grantedScopes.isEmpty ? nil : model.grantedScopes.map { $0.replacingOccurrences(of: "operator.", with: "") }.joined(separator: ", "), good: nil)
            }
        }
    }

    private func row(_ name: String, _ value: String?, good: Bool?) -> some View {
        HStack(spacing: 6) {
            Text(name).font(.system(size: 12)).foregroundStyle(Theme.dim)
            Spacer()
            Text(value ?? "unknown")
                .font(Theme.value(12))
                .foregroundStyle(value == nil ? Theme.dim : (good == false ? Theme.red : (good == true ? Theme.green : Theme.text)))
                .lineLimit(1)
        }
    }
}
