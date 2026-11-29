import AVFoundation
import Foundation
import HUDCore
import Observation

/// Studio mode (issue #30, ADR 0013 point 4): reads the PC's studio endpoint
/// (`docs/contracts/jorah-studio-v1.md`) and writes only Adam's hand edits (`overrides.json`) and
/// proxy notes (`notes.json`). It approves nothing: approvals stay ordinary cards (ADR 0007).
@MainActor
@Observable
final class StudioModel {
    static let tokenAccount = "studio-token"

    var baseText: String = HUDProfile.defaults.string(forKey: "studio.base") ?? "" {
        didSet { HUDProfile.defaults.set(baseText, forKey: "studio.base") }
    }
    private(set) var hasToken = Keychain.read(StudioModel.tokenAccount) != nil

    private(set) var projects: StudioProjects?
    private(set) var projectsError: String?
    var selected: String? { didSet { if selected != oldValue { Task { await loadBundle() } } } }
    private(set) var bundle: StudioBundle?
    private(set) var bundleError: String?
    /// The cut as Adam is editing it; saved to the PC after each tick.
    private(set) var plan: CutPlan?
    private(set) var notes: [ProxyNote] = []
    private(set) var saveState: String?
    private(set) var loading = false

    private(set) var clip: String?
    private(set) var player: AVPlayer?

    @ObservationIgnored private weak var hud: HUDModel?
    @ObservationIgnored private lazy var session: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.timeoutIntervalForRequest = 15
        c.requestCachePolicy = .reloadIgnoringLocalCacheData
        c.urlCache = nil
        c.httpCookieStorage = nil
        return URLSession(configuration: c)
    }()

    init(hud: HUDModel) { self.hud = hud }

    var isDemo: Bool { (hud?.isDemo ?? false) || ProcessInfo.processInfo.environment["JORAH_HUD_DEMO"] == "1" }

    // MARK: Settings

    /// Stores the token in the Keychain only. It is never shown again or written anywhere else.
    func saveToken(_ text: String) -> String? {
        guard StudioPaths.authorization(token: text) != nil else { return "That isn't a studio token (32–128 letters, digits, - or _)." }
        guard Keychain.write(Self.tokenAccount, Data(text.trimmingCharacters(in: .whitespacesAndNewlines).utf8)) else {
            return "The Keychain refused the token."
        }
        hasToken = true
        return nil
    }

    func forgetToken() {
        Keychain.delete(Self.tokenAccount)
        hasToken = false
    }

    private func request(_ url: URL, method: String = "GET", body: Data? = nil) throws -> URLRequest {
        guard let token = Keychain.read(Self.tokenAccount).flatMap({ String(data: $0, encoding: .utf8) }),
              let auth = StudioPaths.authorization(token: token) else { throw Failure("no studio token on this Mac") }
        var r = URLRequest(url: url)
        r.httpMethod = method
        r.setValue(auth, forHTTPHeaderField: "Authorization")
        if let body {
            r.httpBody = body
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return r
    }

    struct Failure: Error { let text: String; init(_ t: String) { text = t } }

    private func fetch(_ r: URLRequest, limit: Int = 8_000_000) async throws -> Data {
        let (data, response) = try await session.data(for: r)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        switch status {
        case 200, 204: break
        case 401: throw Failure("the PC refused the studio token (401)")
        case 409: throw Failure("the PC refused the change: \(String(decoding: data.prefix(300), as: UTF8.self))")
        case 502: throw Failure("the studio endpoint on the PC is not answering (502)")
        default: throw Failure("the PC answered \(status)")
        }
        guard data.count <= limit else { throw Failure("the PC sent too much") }
        return data
    }

    private func describe(_ error: Error) -> String {
        if let f = error as? Failure { return f.text }
        if let p = error as? StudioParseError {
            if case .wrongSchema(let s) = p { return "the PC sent \(s ?? "no schema"), this HUD reads jorah-studio v1" }
            return "the PC sent something this HUD can't read"
        }
        return "can't reach the PC: \(error.localizedDescription)"
    }

    // MARK: Loading

    func refresh() async {
        if isDemo { loadDemo(); return }
        guard let base = StudioPaths.base(baseText) else {
            projectsError = "Set the studio address (https, from the runbook) first."
            return
        }
        loading = true
        defer { loading = false }
        do {
            projects = try StudioProjects.parse(try await fetch(try request(StudioPaths.projects(base: base))))
            projectsError = nil
        } catch {
            projectsError = describe(error)  // the old list stays visible, marked as not current
        }
        await loadBundle()
    }

    func loadBundle() async {
        guard let slug = selected else { bundle = nil; plan = nil; return }
        if isDemo { return }
        guard let base = StudioPaths.base(baseText), let url = StudioPaths.project(base: base, slug: slug) else { return }
        do {
            let b = try StudioBundle.parse(try await fetch(try request(url)))
            bundle = b
            plan = b.cut.value
            notes = b.notes.value ?? []
            bundleError = nil
            if clip == nil || b.clips.value?[clip!] == nil { clip = b.clips.value?.keys.sorted().first }
            openPlayer()
        } catch {
            bundleError = describe(error)
        }
    }

    // MARK: The cut

    func toggle(_ phrase: String) {
        guard var p = plan, bundle?.slug == selected else { return }
        p.toggle(phrase)
        plan = p
        Task { await saveOverrides() }
    }

    private func saveOverrides() async {
        guard let plan, let slug = selected else { return }
        if isDemo { saveState = "demo: not saved"; return }
        guard let base = StudioPaths.base(baseText), let url = StudioPaths.overrides(base: base, slug: slug) else { return }
        saveState = "saving…"
        do {
            _ = try await fetch(try request(url, method: "PUT", body: try plan.overridesBody()))
            saveState = "saved to overrides.json; the next rough cut keeps it"
        } catch {
            saveState = "NOT saved: \(describe(error))"
            await loadBundle()  // show what the PC really has
        }
    }

    // MARK: The proxy and its notes

    func pick(clip c: String) {
        clip = c
        openPlayer()
    }

    private func openPlayer() {
        player?.pause()
        player = nil
        guard !isDemo, let slug = selected, let c = clip, bundle?.clips.value?[c] == true,
              let base = StudioPaths.base(baseText), let url = StudioPaths.proxy(base: base, slug: slug, clip: c),
              let r = try? request(url), let auth = r.value(forHTTPHeaderField: "Authorization") else { return }
        // The token goes as a header on every range request AVFoundation makes, never in the URL.
        let asset = AVURLAsset(url: url, options: ["AVURLAssetHTTPHeaderFieldsKey": ["Authorization": auth]])
        player = AVPlayer(playerItem: AVPlayerItem(asset: asset))
    }

    func seek(_ phrase: Phrase) {
        if clip != phrase.clip { pick(clip: phrase.clip) }
        player?.seek(to: CMTime(seconds: phrase.start, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
    }

    func seek(_ note: ProxyNote) {
        if clip != note.clip { pick(clip: note.clip) }
        player?.seek(to: CMTime(seconds: note.t, preferredTimescale: 600))
    }

    var playhead: Double? {
        guard let t = player?.currentTime().seconds, t.isFinite else { return nil }
        return t
    }

    func addNote(_ text: String) {
        guard let clean = ProxyNotes.clean(text), let c = clip else { return }
        notes.append(ProxyNote(id: "n" + UUID().uuidString.prefix(8).lowercased(), clip: c, t: playhead ?? 0, text: clean))
        Task { await saveNotes() }
    }

    func deleteNote(_ id: String) {
        notes.removeAll { $0.id == id }
        Task { await saveNotes() }
    }

    private func saveNotes() async {
        guard let slug = selected, bundle?.notes.value != nil else {
            saveState = "NOT saved: the PC's notes file is unreadable, so it isn't overwritten"
            return
        }
        if isDemo { saveState = "demo: not saved"; return }
        guard let base = StudioPaths.base(baseText), let url = StudioPaths.notes(base: base, slug: slug) else { return }
        do {
            _ = try await fetch(try request(url, method: "PUT", body: try ProxyNotes.encoded(notes)))
            saveState = "notes saved"
        } catch {
            saveState = "NOT saved: \(describe(error))"
        }
    }

    func thumbnail(_ name: String) async -> Data? {
        guard !isDemo, let slug = selected, let base = StudioPaths.base(baseText),
              let url = StudioPaths.thumbnail(base: base, slug: slug, name: name), let r = try? request(url) else { return nil }
        return try? await fetch(r, limit: 2_200_000)
    }

    // MARK: Demo (JORAH_HUD_DEMO=1): made-up data to look at the layout

    private func loadDemo() {
        projects = try? StudioProjects.parse(Data(#"""
        {"schema":"jorah-studio/projects@1","free_bytes":812000000000,"projects":[
         {"slug":"what-jorah-does-1","intake":"ready","cut":"needs_selection"},
         {"slug":"what-jorah-does-2","intake":"ask","questions":["c01.mov: sync peak too weak, which WAV?"]},
         {"slug":"leak-gate-explained-1","intake":"working"}]}
        """#.utf8))
        if selected == nil { selected = "what-jorah-does-1" }
        bundle = try? StudioBundle.parse(Data(#"""
        {"schema":"jorah-studio/project@1","slug":"what-jorah-does-1","clips":{"c01":"done"},"colors":{"c01":"hlg"},
         "phrases":{"schema":"jorah-video/phrases@1","phrases":[
          {"id":"p0001","clip":"c01","start":0.4,"end":3.1,"text":"This is Jorah, my assistant.","script_line":1},
          {"id":"p0002","clip":"c01","start":3.8,"end":5.0,"text":"um, so","cluster":"r01"},
          {"id":"p0003","clip":"c01","start":5.6,"end":9.2,"text":"It runs on my PC and asks before it acts.","script_line":2,"cluster":"r01","last_in_cluster":true}]},
         "selection":{"schema":"jorah-video/selection@1","target_seconds":480,"segments":[{"phrase_ids":["p0001"]},{"phrase_ids":["p0003"]}]},
         "overrides":null,"notes":{"schema":"jorah-video/notes@1","notes":[{"id":"n1","clip":"c01","t":4.2,"text":"cough here"}]},
         "gates":{"schema":"jorah-video/gates@1","ok":false,"gates":[{"name":"duration","status":"pass","detail":"8:02"},{"name":"loudness","status":"unknown","detail":"not rendered yet"}]},
         "leak_gate":null,"pack":null}
        """#.utf8))
        plan = bundle?.cut.value
        notes = bundle?.notes.value ?? []
        clip = "c01"
        projectsError = nil
    }
}
