import AppKit
import AVKit
import HUDCore
import SwiftUI

/// Studio mode (issue #30). Reads what the PC's video tools wrote and edits only the cut and the
/// proxy notes. Nothing here approves, renders or uploads: those stay ordinary cards (ADR 0007).
struct StudioView: View {
    @Bindable var model: StudioModel
    let teleprompter: TeleprompterModel

    var body: some View {
        HSplitView {
            sidebar.frame(minWidth: 240, idealWidth: 270, maxWidth: 340)
            transcript.frame(minWidth: 380)
            detail.frame(minWidth: 380, idealWidth: 460)
        }
        .background(Theme.background)
        .foregroundStyle(Theme.text)
        .task { await model.refresh() }
    }

    // MARK: Left: settings and projects

    @State private var tokenText = ""
    @State private var tokenProblem: String?

    private var sidebar: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text("STUDIO").font(Theme.label(11)).foregroundStyle(Theme.accent)
                    if model.isDemo { Text("DEMO DATA").font(Theme.label(9)).foregroundStyle(Theme.amber) }
                    Spacer()
                    Button { Task { await model.refresh() } } label: { Image(systemName: "arrow.clockwise") }
                        .buttonStyle(.borderless).disabled(model.loading).help("Reload from the PC")
                }
                if !model.isDemo { connection }
                if let e = model.projectsError { problem(e) }
                projectList
                OpenTeleprompterButton().buttonStyle(.bordered)
                Text("Approvals (render, upload, publish) stay cards in the HUD. Studio mode can't approve anything.")
                    .font(.caption).foregroundStyle(Theme.dim)
            }
            .padding(12)
        }
    }

    private var connection: some View {
        VStack(alignment: .leading, spacing: 6) {
            TextField("https address from the runbook", text: $model.baseText)
                .textFieldStyle(.roundedBorder).font(Theme.mono(11))
            if model.hasToken {
                HStack {
                    Text("Token in the Keychain").font(.caption).foregroundStyle(Theme.green)
                    Spacer()
                    Button("Forget") { model.forgetToken() }.buttonStyle(.borderless).font(.caption)
                }
            } else {
                SecureField("Paste the studio token", text: $tokenText)
                    .textFieldStyle(.roundedBorder)
                    .onSubmit {
                        tokenProblem = model.saveToken(tokenText)
                        tokenText = ""
                        if tokenProblem == nil { Task { await model.refresh() } }
                    }
                if let tokenProblem { problem(tokenProblem) }
            }
        }
    }

    private var projectList: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let p = model.projects {
                if case .unknown(let r) = p.freeBytes { Text("Free space: unknown (\(r))").font(.caption).foregroundStyle(Theme.amber) }
                if let f = p.freeBytes.value {
                    Text("Free on the PC: \(ByteCountFormatter.string(fromByteCount: Int64(f), countStyle: .file))")
                        .font(.caption).foregroundStyle(Theme.dim)
                }
                if let i = p.intakeProblem { problem("Intake status unknown: \(i)") }
                if let w = p.workerProblem { problem("Media worker: \(w)") }
                if p.projects.isEmpty { Text("No projects on the PC yet.").font(.caption).foregroundStyle(Theme.dim) }
                ForEach(groups(p.projects), id: \.0) { video, takes in
                    Text(video).font(Theme.label(10)).foregroundStyle(Theme.dim).padding(.top, 6)
                    ForEach(takes) { projectRow($0) }
                }
            } else if model.projectsError == nil {
                Text(model.loading ? "Loading…" : "Projects: unknown until the PC answers.").font(.caption).foregroundStyle(Theme.dim)
            }
        }
    }

    private func groups(_ ps: [StudioProject]) -> [(String, [StudioProject])] {
        Dictionary(grouping: ps, by: \.video).sorted { $0.key < $1.key }.map { ($0.key, $0.value) }
    }

    private func projectRow(_ p: StudioProject) -> some View {
        Button { model.selected = p.slug } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack {
                    Text(p.slug).font(Theme.mono(12))
                    Spacer()
                    Text(p.intake.label).font(Theme.label(9)).foregroundStyle(color(p.intake))
                }
                Text("cut: " + (p.cut.value ?? "unknown (\(p.cut.reason ?? "?"))")).font(.caption2).foregroundStyle(Theme.dim)
                workerLine(p.worker)
                ForEach(p.questions, id: \.self) { q in Text("? " + q).font(.caption2).foregroundStyle(Theme.amber) }
            }
            .padding(6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(model.selected == p.slug ? Theme.accent.opacity(0.12) : Theme.surface, in: RoundedRectangle(cornerRadius: 6))
        }
        .buttonStyle(.plain)
    }

    /// The media worker's stage, and its reason when it stopped or failed. Only a render that is
    /// ready for review is green.
    @ViewBuilder private func workerLine(_ w: Known<WorkerStatus>) -> some View {
        switch w {
        case .unknown(let r):
            Text("render: unknown (\(r))").font(.caption2).foregroundStyle(Theme.amber)
        case .known(let s):
            Text("render: " + s.label).font(.caption2).foregroundStyle(workerColor(s))
            if s.state != .ready || !s.reviewReady, !s.message.isEmpty {
                Text(s.message).font(.caption2).foregroundStyle(workerColor(s)).lineLimit(3)
            }
            if s.reviewReady, s.thumbnails != "present" {
                Text("thumbnails: \(s.thumbnails ?? "unknown")").font(.caption2).foregroundStyle(Theme.amber)
            }
        }
    }

    private func workerColor(_ s: WorkerStatus) -> Color {
        switch s.state {
        case .ready: s.reviewReady ? Theme.green : Theme.amber
        case .failed: Theme.red
        case .stopped, .unknown: Theme.amber
        default: Theme.dim
        }
    }

    private func color(_ s: IntakeStatus) -> Color {
        switch s {
        case .ready: Theme.green
        case .failed: Theme.red
        case .ask, .unknown: Theme.amber
        default: Theme.dim
        }
    }

    // MARK: Middle: script and transcript cut

    private var transcript: some View {
        VStack(alignment: .leading, spacing: 0) {
            if model.selected == nil {
                placeholder("Pick a project on the left.")
            } else if let e = model.bundleError, model.bundle == nil {
                placeholder(e)
            } else if let b = model.bundle {
                header(b)
                switch b.cut {
                case .unknown(let r): placeholder("Transcript: unknown (\(r))")
                case .known:
                    if let plan = model.plan { phraseList(plan) }
                }
            } else {
                placeholder("Loading…")
            }
        }
    }

    private func header(_ b: StudioBundle) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(b.slug).font(Theme.mono(14))
                Spacer()
                if let s = model.plan?.keptSeconds { Text("kept " + timecode(s)).font(Theme.mono(11)).foregroundStyle(Theme.dim) }
                else { Text("kept: unknown").font(Theme.mono(11)).foregroundStyle(Theme.amber) }
            }
            if let e = model.bundleError { problem("Not current: \(e)") }
            if let s = model.saveState {
                Text(s).font(.caption).foregroundStyle(s.hasPrefix("NOT") ? Theme.red : Theme.dim)
            }
            Text("Untick a phrase to cut it, tick to keep it. Your ticks go to overrides.json; the next rough cut follows them.")
                .font(.caption).foregroundStyle(Theme.dim)
            script(b)
        }
        .padding(12)
    }

    @State private var showScript = false

    private func script(_ b: StudioBundle) -> some View {
        DisclosureGroup("Script", isExpanded: $showScript) {
            if let p = teleprompter.project, StudioSlug.video(of: p) == StudioSlug.video(of: b.slug), !teleprompter.script.lines.isEmpty {
                ScrollView {
                    VStack(alignment: .leading, spacing: 2) {
                        ForEach(Array(teleprompter.script.lines.enumerated()), id: \.offset) { i, line in
                            Text("\(i + 1)  \(line)").font(.callout).frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                }
                .frame(maxHeight: 160)
            } else {
                Text("Script: unknown here (open it in the teleprompter for this video).").font(.caption).foregroundStyle(Theme.amber)
            }
        }
        .font(.caption)
    }

    private func phraseList(_ plan: CutPlan) -> some View {
        List(plan.phrases) { ph in
            HStack(alignment: .top, spacing: 8) {
                Button { model.toggle(ph.id) } label: { Image(systemName: icon(plan.mark(ph.id))) }
                    .buttonStyle(.borderless)
                    .foregroundStyle(tint(plan.mark(ph.id)))
                    .help(helpText(plan.mark(ph.id)))
                Button { model.seek(ph) } label: {
                    Text(ph.clip + " " + timecode(ph.start)).font(Theme.mono(10)).foregroundStyle(Theme.accent)
                }
                .buttonStyle(.borderless)
                VStack(alignment: .leading, spacing: 1) {
                    Text(ph.text)
                        .strikethrough(plan.isKept(ph.id) == false)
                        .foregroundStyle(plan.isKept(ph.id) == false ? Theme.dim : Theme.text)
                    HStack(spacing: 6) {
                        if let l = ph.scriptLine { Text("line \(l)") }
                        if let c = ph.cluster { Text(ph.lastInCluster ? "\(c) last take" : "\(c) retake") }
                    }
                    .font(.caption2).foregroundStyle(Theme.dim)
                }
            }
        }
        .scrollContentBackground(.hidden)
    }

    private func icon(_ m: CutPlan.Mark) -> String {
        switch m {
        case .kept: "checkmark.square"
        case .keptByAdam: "checkmark.square.fill"
        case .cut: "square"
        case .cutByAdam: "xmark.square.fill"
        case .unknown: "questionmark.square.dashed"
        }
    }

    private func tint(_ m: CutPlan.Mark) -> Color {
        switch m {
        case .kept: Theme.green
        case .keptByAdam, .cutByAdam: Theme.accent
        case .cut: Theme.dim
        case .unknown: Theme.amber
        }
    }

    private func helpText(_ m: CutPlan.Mark) -> String {
        switch m {
        case .kept: "Jorah keeps this"
        case .cut: "Jorah cuts this"
        case .keptByAdam: "You keep this"
        case .cutByAdam: "You cut this"
        case .unknown: "Not known: Jorah hasn't picked the cut yet"
        }
    }

    // MARK: Right: proxy, notes, gates, pack

    @State private var noteText = ""

    private var detail: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                if let b = model.bundle {
                    player(b)
                    notes(b)
                    gates(b.gates)
                    pack(b.pack)
                }
            }
            .padding(12)
        }
    }

    private func player(_ b: StudioBundle) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            section("PROXY")
            switch b.clips {
            case .unknown(let r): Text("Clips: unknown (\(r))").font(.caption).foregroundStyle(Theme.amber)
            case .known(let clips):
                Picker("Clip", selection: Binding(get: { model.clip ?? "" }, set: { model.pick(clip: $0) })) {
                    ForEach(clips.keys.sorted(), id: \.self) { c in Text(c + " · colour " + (b.colors[c] ?? "unknown") + (clips[c] == true ? "" : " (no proxy yet)")).tag(c) }
                }
                .labelsHidden()
                if let p = model.player {
                    VideoPlayer(player: p).frame(height: 240)
                } else {
                    Text(model.isDemo ? "No video in demo mode." : "No proxy for this clip yet.")
                        .font(.caption).foregroundStyle(Theme.dim).frame(height: 60)
                }
            }
        }
    }

    private func notes(_ b: StudioBundle) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            section("NOTES")
            if case .unknown(let r) = b.notes { Text("Notes: unknown (\(r)); new notes won't overwrite them.").font(.caption).foregroundStyle(Theme.amber) }
            ForEach(model.notes) { n in
                HStack {
                    Button { model.seek(n) } label: { Text(n.clip + " " + timecode(n.t)).font(Theme.mono(10)) }.buttonStyle(.borderless)
                    Text(n.text).font(.callout)
                    Spacer()
                    Button { model.deleteNote(n.id) } label: { Image(systemName: "trash") }.buttonStyle(.borderless)
                }
            }
            TextField("Note at the playhead", text: $noteText)
                .textFieldStyle(.roundedBorder)
                .onSubmit { model.addNote(noteText); noteText = "" }
                .disabled(model.clip == nil)
        }
    }

    private func gates(_ g: GateResults) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            section("GATES")
            switch g.quality {
            case .unknown(let r): Text("Quality gates: unknown (\(r))").font(.caption).foregroundStyle(Theme.amber)
            case .known(let lines): ForEach(Array(lines.enumerated()), id: \.offset) { _, l in gateRow(l) }
            }
            switch g.leak {
            case .unknown(let r): Text("Leak gate: unknown (\(r))").font(.caption).foregroundStyle(Theme.amber)
            case .known(let l):
                gateRow(l)
                ForEach(g.leakHits, id: \.self) { Text($0).font(Theme.mono(10)).foregroundStyle(Theme.red) }
            }
        }
    }

    private func gateRow(_ l: GateLine) -> some View {
        HStack(alignment: .top) {
            Text(l.name).font(Theme.mono(11))
            Spacer()
            switch l.status {
            case .pass: Text("pass").foregroundStyle(Theme.green)
            case .fail: Text("FAIL").foregroundStyle(Theme.red)
            case .unknown(let r): Text("unknown (\(r))").foregroundStyle(Theme.amber)
            }
        }
        .font(.caption)
        .help(l.detail)
    }

    private func pack(_ p: Known<UploadPack>) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            section("UPLOAD PACK")
            switch p {
            case .unknown(let r): Text("Upload pack: unknown (\(r))").font(.caption).foregroundStyle(Theme.amber)
            case .known(let pack):
                Text(pack.name).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                if let s = pack.videoSHA256 { Text("leak gate passed for " + s.prefix(12)).font(.caption2).foregroundStyle(Theme.dim) }
                ForEach(pack.titles, id: \.self) { t in copyRow(UploadPack.bareTitle(t)) }
                copyRow(pack.description, label: "Description")
                if !pack.tags.isEmpty { copyRow(pack.tags, label: "Tags") }
                HStack { ForEach(pack.thumbnails, id: \.self) { StudioThumbnail(model: model, name: $0) } }
                Text("Upload and publish only through the YouTube cards.").font(.caption2).foregroundStyle(Theme.dim)
            }
        }
    }

    private func copyRow(_ text: String, label: String? = nil) -> some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading) {
                if let label { Text(label).font(Theme.label(9)).foregroundStyle(Theme.dim) }
                Text(text).font(.callout).lineLimit(label == nil ? 2 : 6).textSelection(.enabled)
            }
            Spacer()
            Button {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(text, forType: .string)
            } label: { Image(systemName: "doc.on.doc") }
                .buttonStyle(.borderless).help("Copy")
        }
    }

    // MARK: Bits

    private func section(_ t: String) -> some View { Text(t).font(Theme.label(10)).foregroundStyle(Theme.accent) }

    private func problem(_ t: String) -> some View { Text(t).font(.caption).foregroundStyle(Theme.red).fixedSize(horizontal: false, vertical: true) }

    private func placeholder(_ t: String) -> some View {
        Text(t).foregroundStyle(Theme.dim).frame(maxWidth: .infinity, maxHeight: .infinity).padding()
    }
}

/// One thumbnail from the pack, fetched with the token like the proxy.
private struct StudioThumbnail: View {
    let model: StudioModel
    let name: String
    @State private var image: NSImage?
    @State private var failed = false

    var body: some View {
        Group {
            if let image { Image(nsImage: image).resizable().aspectRatio(16 / 9, contentMode: .fit) }
            else { Text(failed ? "\(name): unknown" : "…").font(.caption2).foregroundStyle(Theme.dim) }
        }
        .frame(width: 120, height: 68)
        .task(id: name) {
            if let d = await model.thumbnail(name), let i = NSImage(data: d) { image = i } else { failed = true }
        }
    }
}
