import AppKit
import Foundation
import HUDCore
import Observation
import UniformTypeIdentifiers

/// The teleprompter (issue #35): the script, its scroll, and one take at a time from the mic Adam
/// picked. Takes are written to ~/Movies/Jorah Takes/<project>-<n>/ and stay on this Mac; Adam
/// copies the folder to the PC's incoming folder. The sidecar holds line numbers, never script text.
@MainActor
@Observable
final class TeleprompterModel {
    /// Remembered per project, in UserDefaults.
    struct Settings: Codable, Equatable {
        var mic: MicChoice?
        var speed: Double = 40
        var fontSize: Double = 64
        var mirrored = false
        var screenName: String?
    }

    private(set) var script = TeleprompterScript(text: "")
    private(set) var project: String?
    var settings = Settings() { didSet { saveSettings() } }
    var scroll = ScrollPosition(lineHeights: [])
    private(set) var mics: [MicChoice] = []

    private(set) var recordingTake: String?
    private(set) var level = LevelMeter()
    private(set) var seconds = 0.0
    var message: String?
    private(set) var lastTakeFolder: URL?
    /// The mounted JORAH STORAGE card, takes not yet on it, and whether a copy is running.
    private(set) var card: URL?
    private(set) var pendingForCard = 0
    private(set) var copyingToCard = false

    @ObservationIgnored private weak var hud: HUDModel?
    @ObservationIgnored private var recorder: TakeRecorder?
    @ObservationIgnored private var lineLog = LineLog()
    @ObservationIgnored private var wavStartHost: Double?
    @ObservationIgnored private var wavStartWall: Date?
    @ObservationIgnored private var takeFolder: URL?
    @ObservationIgnored private var micAtStart: MicChoice?
    @ObservationIgnored private var ticker: Timer?
    @ObservationIgnored private var lastTick: Double?
    @ObservationIgnored private var volumeObservers: [NSObjectProtocol] = []

    static let takesRoot = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Movies/Jorah Takes", isDirectory: true)
    private static let lastScriptKey = "teleprompter.lastScript"

    init(hud: HUDModel) {
        self.hud = hud
        refreshMics()
        // Read from the environment: this may run before the app delegate marks the demo.
        if hud.isDemo || ProcessInfo.processInfo.environment["JORAH_HUD_DEMO"] == "1" {
            load(text: DemoScript.text, project: "demo")
        } else if let path = UserDefaults.standard.string(forKey: Self.lastScriptKey) {
            load(url: URL(fileURLWithPath: path), remember: false)
        }
        watchForCard()
    }

    var isRecording: Bool { recordingTake != nil }
    var isDemo: Bool { (hud?.isDemo ?? false) || ProcessInfo.processInfo.environment["JORAH_HUD_DEMO"] == "1" }

    // MARK: Script

    func chooseScript() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.plainText, UTType(filenameExtension: "md") ?? .plainText]
        panel.message = "Choose the video's script. It stays on this Mac."
        guard panel.runModal() == .OK, let url = panel.url else { return }
        load(url: url, remember: true)
    }

    private func load(url: URL, remember: Bool) {
        guard let text = try? String(contentsOf: url, encoding: .utf8) else {
            message = "The script \(url.lastPathComponent) could not be read."
            return
        }
        if remember { UserDefaults.standard.set(url.path, forKey: Self.lastScriptKey) }
        load(text: text, project: TeleprompterScript.projectName(fromFile: url.lastPathComponent))
    }

    private func load(text: String, project: String) {
        guard !isRecording else { return }
        script = TeleprompterScript(text: text)
        self.project = project
        let saved = UserDefaults.standard.data(forKey: Self.settingsKey(project))
            .flatMap { try? JSONDecoder().decode(Settings.self, from: $0) }
        settings = saved ?? Settings()
        scroll = ScrollPosition(lineHeights: [], speed: settings.speed)
        message = nil
    }

    private static func settingsKey(_ project: String) -> String { "teleprompter.project.\(project)" }

    private func saveSettings() {
        guard let project, let data = try? JSONEncoder().encode(settings) else { return }
        UserDefaults.standard.set(data, forKey: Self.settingsKey(project))
    }

    /// From the view, whenever the layout measures the lines.
    func setLineHeights(_ heights: [Double]) {
        guard heights != scroll.lineHeights else { return }
        scroll.lineHeights = heights
    }

    // MARK: Scroll

    func togglePlay() {
        if scroll.isPlaying { scroll.pause() } else { scroll.play() }
        updateTicker()
    }

    func stepBack() { scroll.stepBack(); noteLine() }
    func stepForward() { scroll.stepForward(); noteLine() }
    func restart() { scroll.restart(); noteLine(); updateTicker() }

    func setSpeed(_ value: Double) {
        scroll.setSpeed(value)
        settings.speed = scroll.speed
    }

    private func updateTicker() {
        if scroll.isPlaying, ticker == nil {
            lastTick = TakeRecorder.hostNow()
            let timer = Timer(timeInterval: 1.0 / 60, repeats: true) { [weak self] _ in
                MainActor.assumeIsolated { self?.tick() }
            }
            RunLoop.main.add(timer, forMode: .common)
            ticker = timer
        } else if !scroll.isPlaying {
            ticker?.invalidate()
            ticker = nil
            lastTick = nil
        }
    }

    private func tick() {
        let now = TakeRecorder.hostNow()
        scroll.advance(by: now - (lastTick ?? now))
        lastTick = now
        noteLine()
        if !scroll.isPlaying { updateTicker() }
    }

    /// Notes the line under the marker in the take's log, on the WAV's clock.
    private func noteLine() {
        guard isRecording, let start = wavStartHost else { return }
        let before = lineLog.entries.count
        lineLog.show(line: scroll.currentLine, at: TakeRecorder.hostNow() - start)
        if lineLog.entries.count != before { writeSidecar() }
    }

    // MARK: Mic and takes

    func refreshMics() { mics = TakeRecorder.availableMics() }

    func pickMic(_ mic: MicChoice) {
        guard !isRecording else { return }
        settings.mic = mic
        message = nil
    }

    func toggleTake() {
        if isRecording { stopTake() } else { Task { await startTake() } }
    }

    private func startTake() async {
        guard !isRecording, let project else {
            if project == nil { message = "Choose a script first." }
            return
        }
        if isDemo { message = "Demo mode: no recording."; return }
        guard await TakeRecorder.ensurePermission() else {
            message = TakeRecorder.StartError.denied.errorDescription
            return
        }
        refreshMics()
        if case .missing(let name) = MicChoice.resolve(saved: settings.mic, available: mics) {
            message = TakeRecorder.StartError.missing(name).errorDescription
            return
        }
        if let refusal = hud?.beginTake() {
            message = refusal
            return
        }
        do {
            try FileManager.default.createDirectory(at: Self.takesRoot, withIntermediateDirectories: true)
            let existing = (try? FileManager.default.contentsOfDirectory(atPath: Self.takesRoot.path)) ?? []
            let name = TakeNaming.takeName(project: project,
                                           number: TakeNaming.nextNumber(project: project, existing: existing))
            let folder = Self.takesRoot.appendingPathComponent(name, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)

            let recorder = TakeRecorder()
            recorder.onStarted = { [weak self] host, wall in
                MainActor.assumeIsolated { self?.wavStarted(host: host, wall: wall) }
            }
            recorder.onLevel = { [weak self] meter, seconds in
                MainActor.assumeIsolated {
                    self?.level = meter
                    self?.seconds = seconds
                }
            }
            recorder.onFailure = { [weak self] why in
                MainActor.assumeIsolated {
                    self?.message = why
                    self?.stopTake()
                }
            }
            lineLog = LineLog()
            wavStartHost = nil
            wavStartWall = nil
            takeFolder = folder
            micAtStart = settings.mic
            recordingTake = name
            level = LevelMeter()
            seconds = 0
            message = nil
            try recorder.start(choice: settings.mic, url: folder.appendingPathComponent("\(name).wav"))
            self.recorder = recorder
        } catch {
            // Nothing was recorded: leave no empty take folder behind.
            if let folder = takeFolder { try? FileManager.default.removeItem(at: folder) }
            recordingTake = nil
            takeFolder = nil
            hud?.endTake()
            message = error.localizedDescription
        }
    }

    private func wavStarted(host: Double, wall: Date) {
        guard isRecording else { return }
        wavStartHost = host
        wavStartWall = wall
        lineLog.show(line: scroll.currentLine, at: TakeRecorder.hostNow() - host)
        writeSidecar()
    }

    func stopTake() {
        guard isRecording else { return }
        let length = recorder?.stop() ?? 0
        recorder = nil
        noteLine()
        writeSidecar()
        let name = recordingTake ?? ""
        lastTakeFolder = takeFolder
        recordingTake = nil
        hud?.endTake()
        if message == nil {
            message = wavStartWall == nil
                ? "\(name): the mic sent no sound."
                : String(format: "%@ saved, %.0f s.", name, length)
        }
        if let folder = lastTakeFolder, card != nil { copyToCard([folder]) } else { refreshCard() }
    }

    func resetClip() {
        recorder?.resetClip()
        level.resetClip()
    }

    private func writeSidecar() {
        guard let folder = takeFolder, let take = recordingTake ?? lastTakeFolder?.lastPathComponent,
              let start = wavStartWall else { return }
        let sidecar = TakeSidecar(audioFile: "\(take).wav", start: start, device: micAtStart?.name ?? "unknown",
                                  sampleRate: TakeRecorder.sampleRate, take: take, lines: lineLog.entries)
        do {
            try sidecar.encoded().write(to: folder.appendingPathComponent("\(take).json"), options: .atomic)
        } catch {
            message = "The sidecar was not written: \(error.localizedDescription)"
        }
    }

    func revealLastTake() {
        guard let folder = lastTakeFolder else { return }
        NSWorkspace.shared.activateFileViewerSelecting([folder])
    }

    // MARK: The JORAH STORAGE card

    // After each take, the take folder is copied to `<card>/Jorah Takes/<take>/` when the card is in,
    // and each file's size and SHA-256 are checked there. Without the card nothing is said; the
    // take waits, and "Copy takes to card" sends every take not yet on it. The Mac copy stays.

    private func watchForCard() {
        let center = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.didMountNotification, NSWorkspace.didUnmountNotification] {
            volumeObservers.append(center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.refreshCard() }
            })
        }
        refreshCard()
    }

    func refreshCard() {
        let mounted = FileManager.default.mountedVolumeURLs(includingResourceValuesForKeys: nil,
                                                            options: [.skipHiddenVolumes]) ?? []
        card = TakeCard.find(mounted: mounted)
        pendingForCard = card == nil ? 0
            : CardCopyRecord.load(from: Self.takesRoot).pending(in: Self.takesRoot, recording: recordingTake).count
    }

    func copyPendingToCard() {
        refreshCard()
        let pending = CardCopyRecord.load(from: Self.takesRoot).pending(in: Self.takesRoot, recording: recordingTake)
        guard card != nil, !pending.isEmpty, !copyingToCard else { return }
        message = nil
        copyToCard(pending)
    }

    private func copyToCard(_ folders: [URL]) {
        guard let card, !copyingToCard, !isDemo else { return }
        copyingToCard = true
        let root = Self.takesRoot
        Task {
            let result = await Task.detached(priority: .utility) { () -> (copied: [String], failure: String?) in
                var record = CardCopyRecord.load(from: root)
                var copied: [String] = []
                for folder in folders {
                    do {
                        let files = try TakeCard.copy(take: folder, toCard: card)
                        record.note(take: folder.lastPathComponent, files: files)
                        try record.save(to: root)
                        copied.append(folder.lastPathComponent)
                    } catch {
                        return (copied, "\(folder.lastPathComponent) was not copied to the card: "
                                + error.localizedDescription)
                    }
                }
                return (copied, nil)
            }.value
            copyingToCard = false
            refreshCard()
            let done: String? = switch result.copied.count {
            case 0: nil
            case 1: "\(result.copied[0]) copied to the card."
            default: "\(result.copied.count) takes copied to the card."
            }
            let note = [done, result.failure].compactMap { $0 }.joined(separator: " ")
            guard !note.isEmpty, !isRecording else { return }
            message = [message, note].compactMap { $0 }.joined(separator: " ")
        }
    }

    // MARK: Screens

    var screenNames: [String] { NSScreen.screens.map(\.localizedName) }

    /// Fills the screen nearest the iPhone's lens with the teleprompter window.
    func moveWindow(toScreen name: String) {
        settings.screenName = name
        placeWindow()
    }

    func placeWindow() {
        guard let name = settings.screenName,
              let screen = NSScreen.screens.first(where: { $0.localizedName == name }),
              let window = NSApp.windows.first(where: { $0.identifier?.rawValue.contains("teleprompter") == true })
        else { return }
        window.setFrame(screen.visibleFrame, display: true)
    }
}

/// Made-up lines for the demo, so the layout can be seen with no script on disk.
enum DemoScript {
    static let text = """
    This is a demo script for the Jorah teleprompter.
    Each line here is one line in the sidecar.
    The sidecar keeps line numbers and times, never these words.
    Space plays and pauses. The up arrow steps back a line.
    The down arrow steps on. R goes back to the start.
    Plus and minus change the speed.
    """
}
