import Foundation

// Studio mode (issue #30, ADR 0013 point 4): the logic behind the HUD's video studio. It reads what
// the PC's studio endpoint (`docs/contracts/jorah-studio-v1.md`) serves from #25's intake, #27's
// rough cut, #29's leak gate and #31's upload pack. Every value the PC didn't send, or sent in a
// shape this HUD doesn't know, is `.unknown(reason)`, never an empty list or a 0.

/// A value the PC sent, or why it is unknown.
public enum Known<T: Equatable & Sendable>: Equatable, Sendable {
    case known(T)
    case unknown(String)

    public var value: T? { if case .known(let v) = self { return v } else { return nil } }
    public var reason: String? { if case .unknown(let r) = self { return r } else { return nil } }
}

public enum StudioParseError: Error, Equatable {
    case notJSON
    case wrongSchema(String?)
}

private func object(_ data: Data) throws -> [String: Any] {
    guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw StudioParseError.notJSON }
    return obj
}

private func number(_ v: Any?) -> Double? {
    guard let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
    return n.doubleValue
}

/// A project slug as the rough cut names its folder: `<project>-<n>`, lowercase letters, digits
/// and dashes. Anything else is never put in a URL.
public enum StudioSlug {
    public static func isValid(_ s: String) -> Bool {
        guard (1...64).contains(s.count), let first = s.first, first.isLetter || first.isNumber else { return false }
        return s.allSatisfy { $0.isASCII && ($0.isLowercase || $0.isNumber || $0 == "-") }
    }

    public static func isValidClip(_ s: String) -> Bool {
        s.count == 3 && s.hasPrefix("c") && s.dropFirst().allSatisfy(\.isNumber)
    }

    /// The video a take belongs to: `intro-video-3` → `intro-video` (the teleprompter's naming).
    public static func video(of slug: String) -> String {
        guard let dash = slug.lastIndex(of: "-"), slug[slug.index(after: dash)...].allSatisfy(\.isNumber),
              slug.index(after: dash) != slug.endIndex else { return slug }
        return String(slug[..<dash])
    }
}

// MARK: - Projects (`GET /v1/projects`)

/// A take's intake state from `state/status.json` (`jorah-media/status@1`).
public enum IntakeStatus: Equatable, Sendable {
    case ready, working, waiting, ask, failed, settling
    case unknown(String)

    public init(raw: Any?) {
        switch raw as? String {
        case "ready": self = .ready
        case "working", "ingesting": self = .working
        case "waiting": self = .waiting
        case "ask": self = .ask
        case "failed": self = .failed
        case "settling": self = .settling
        case let s?: self = .unknown("intake says \(s)")
        case nil: self = .unknown("no intake status")
        }
    }

    public var label: String {
        switch self {
        case .ready: "ready"
        case .working: "working"
        case .waiting: "waiting on the LUT"
        case .ask: "has questions"
        case .failed: "failed"
        case .settling: "copying in"
        case .unknown(let r): "unknown (\(r))"
        }
    }
}

/// What the PC's media worker (#26) says about one take: the stage it is at and how that went.
/// Only `ready` with `review_ready` is a render to review; a stage or state this HUD doesn't know
/// is unknown, never ready.
public struct WorkerStatus: Equatable, Sendable {
    public enum State: Equatable, Sendable {
        case waiting, working, ready, stopped, failed
        case unknown(String)
    }
    public static let stages = ["intake", "transcribe", "cut", "render", "leak_gate", "publish", "review"]
    public let stage: String
    public let state: State
    public let message: String
    public let reviewReady: Bool
    /// "present", "missing", "blocked" (the leak gate stopped them) or "unknown" once a render is ready; nil before.
    public let thumbnails: String?

    static func parse(_ o: Any?) -> WorkerStatus? {
        guard let o = o as? [String: Any] else { return nil }
        let rawStage = o["stage"] as? String
        let stage = rawStage.flatMap { stages.contains($0) ? $0 : nil } ?? "unknown"
        let state: State
        switch o["state"] as? String {
        case "waiting": state = .waiting
        case "working": state = .working
        case "ready": state = .ready
        case "stopped": state = .stopped
        case "failed": state = .failed
        case let s?: state = .unknown("worker says \(s.prefix(20))")
        case nil: state = .unknown("no worker state")
        }
        let ready = state == .ready && stage == "review" && (o["review_ready"] as? Bool) == true
        let render = o["render"] as? [String: Any]
        return WorkerStatus(stage: stage, state: state, message: String(((o["message"] as? String) ?? "").prefix(300)),
                            reviewReady: ready, thumbnails: ready ? ((render?["thumbnails"] as? String) ?? "unknown") : nil)
    }

    public var label: String {
        let where_ = stage.replacingOccurrences(of: "_", with: " ")
        switch state {
        case .ready: return reviewReady ? "ready for review" : "\(where_): unknown"
        case .working: return "\(where_)…"
        case .waiting: return "\(where_): waiting"
        case .stopped: return "stopped at \(where_)"
        case .failed: return "failed at \(where_)"
        case .unknown(let r): return "unknown (\(r))"
        }
    }
}

public struct StudioProject: Equatable, Sendable, Identifiable {
    public var id: String { slug }
    public let slug: String
    public let intake: IntakeStatus
    public let questions: [String]
    public let notes: [String]
    /// The rough cut's `state.json` status (`running`, `needs_selection`, `done`, …), or unknown.
    public let cut: Known<String>
    public let updatedAt: String?
    /// The media worker's view of this take (#26), or why it's unknown.
    public var worker: Known<WorkerStatus> = .unknown("the media worker hasn't seen this take")

    public var video: String { StudioSlug.video(of: slug) }
}

public struct StudioProjects: Equatable, Sendable {
    public static let schema = "jorah-studio/projects@1"
    public let projects: [StudioProject]
    /// Free space on the PC's media disk, or unknown.
    public let freeBytes: Known<Double>
    /// Why the intake list is unknown (status.json missing or unreadable), when it is.
    public let intakeProblem: String?
    /// Why the media worker's state is unknown or stale (not running, worker.json unreadable).
    public var workerProblem: String? = nil

    public static func parse(_ data: Data) throws -> StudioProjects {
        let o = try object(data)
        guard o["schema"] as? String == schema else { throw StudioParseError.wrongSchema(o["schema"] as? String) }
        var out: [StudioProject] = []
        for case let p as [String: Any] in (o["projects"] as? [Any]) ?? [] {
            guard let slug = p["slug"] as? String, StudioSlug.isValid(slug) else { continue }
            let cut: Known<String> = (p["cut"] as? String).map { .known($0) }
                ?? .unknown((p["cut_unknown"] as? String) ?? "no rough cut yet")
            let workerProblem = o["worker_unknown"] as? String
            let worker: Known<WorkerStatus> = WorkerStatus.parse(p["worker"]).map { .known($0) }
                ?? .unknown(workerProblem ?? "the media worker hasn't seen this take")
            out.append(StudioProject(slug: slug, intake: IntakeStatus(raw: p["intake"]),
                                     questions: (p["questions"] as? [String]) ?? [],
                                     notes: (p["notes"] as? [String]) ?? [], cut: cut,
                                     updatedAt: p["updated_at"] as? String, worker: worker))
        }
        let free: Known<Double> = number(o["free_bytes"]).map { .known($0) } ?? .unknown("free space unreadable")
        return StudioProjects(projects: out.sorted { $0.slug < $1.slug }, freeBytes: free,
                              intakeProblem: o["intake_unknown"] as? String,
                              workerProblem: o["worker_unknown"] as? String)
    }
}

// MARK: - The transcript and the cut

/// One phrase from `edit/phrases.json` (`jorah-video/phrases@1`). Times are in the clip's own time,
/// which is also the proxy's time.
public struct Phrase: Equatable, Sendable, Identifiable {
    public let id: String
    public let clip: String
    public let start: Double
    public let end: Double
    public let text: String
    public let cluster: String?
    public let lastInCluster: Bool
    public let scriptLine: Int?

    public init(id: String, clip: String, start: Double, end: Double, text: String,
                cluster: String? = nil, lastInCluster: Bool = false, scriptLine: Int? = nil) {
        self.id = id; self.clip = clip; self.start = start; self.end = end; self.text = text
        self.cluster = cluster; self.lastInCluster = lastInCluster; self.scriptLine = scriptLine
    }

    static func parse(_ o: Any?) -> [Phrase]? {
        guard let o = o as? [String: Any], o["schema"] as? String == "jorah-video/phrases@1",
              let list = o["phrases"] as? [Any] else { return nil }
        var out: [Phrase] = []
        for case let p as [String: Any] in list {
            guard let id = p["id"] as? String, let clip = p["clip"] as? String,
                  let s = number(p["start"]), let e = number(p["end"]), let text = p["text"] as? String else { return nil }
            out.append(Phrase(id: id, clip: clip, start: s, end: e, text: text, cluster: p["cluster"] as? String,
                              lastInCluster: (p["last_in_cluster"] as? Bool) ?? false,
                              scriptLine: number(p["script_line"]).map { Int($0) }))
        }
        return out
    }
}

/// Adam's hand edits, kept apart from Jorah's selection (`edit/overrides.json`,
/// `jorah-video/overrides@1`). The rough cut applies `cut_phrases` and `keep_phrases` on top of
/// `selection.json`, so Jorah's next pass keeps them. A phrase is never in both lists.
public struct CutOverrides: Equatable, Sendable {
    public static let schema = "jorah-video/overrides@1"
    public private(set) var cut: [String]
    public private(set) var keep: [String]
    /// `pad_ms` exactly as the PC sent it (JSON text), kept unchanged on every write.
    public let padJSON: String?

    public init(cut: [String] = [], keep: [String] = [], padJSON: String? = nil) {
        self.cut = cut; self.keep = keep; self.padJSON = padJSON
    }

    static func parse(_ o: Any?) -> CutOverrides? {
        if o is NSNull || o == nil { return CutOverrides() }  // no file yet: no hand edits
        guard let o = o as? [String: Any] else { return nil }
        if let s = o["schema"], s as? String != schema { return nil }
        let cut = (o["cut_phrases"] as? [String]) ?? [], keep = (o["keep_phrases"] as? [String]) ?? []
        guard Set(cut).isDisjoint(with: keep) else { return nil }
        var pad: String?
        if let p = o["pad_ms"], !(p is NSNull),
           let d = try? JSONSerialization.data(withJSONObject: p, options: [.sortedKeys]) {
            pad = String(data: d, encoding: .utf8)
        }
        return CutOverrides(cut: cut, keep: keep, padJSON: pad)
    }

    /// The file body the HUD sends with `PUT …/overrides`, lists in phrase order.
    public func encoded(order: [String]) throws -> Data {
        let rank = Dictionary(uniqueKeysWithValues: order.enumerated().map { ($1, $0) })
        let sort: ([String]) -> [String] = { $0.sorted { (rank[$0] ?? .max, $0) < (rank[$1] ?? .max, $1) } }
        var o: [String: Any] = ["schema": Self.schema, "cut_phrases": sort(cut), "keep_phrases": sort(keep)]
        if let padJSON, let d = padJSON.data(using: .utf8), let p = try? JSONSerialization.jsonObject(with: d) {
            o["pad_ms"] = p
        }
        return try JSONSerialization.data(withJSONObject: o, options: [.sortedKeys, .prettyPrinted])
    }

    /// Records Adam's choice; one that matches Jorah's leaves no hand edit. With no selection
    /// (`jorahKeeps` nil) the choice is always recorded.
    mutating func set(_ id: String, kept: Bool, jorahKeeps: Bool?) {
        cut.removeAll { $0 == id }
        keep.removeAll { $0 == id }
        guard kept != jorahKeeps else { return }
        if kept { keep.append(id) } else { cut.append(id) }
    }
}

/// Where each phrase stands: what Jorah picked (`selection.json`) and what Adam changed.
public struct CutPlan: Equatable, Sendable {
    public let phrases: [Phrase]
    /// The phrase ids Jorah's selection keeps, or unknown (no selection yet).
    public let jorah: Known<Set<String>>
    public private(set) var overrides: CutOverrides

    public init(phrases: [Phrase], jorah: Known<Set<String>>, overrides: CutOverrides) {
        self.phrases = phrases; self.jorah = jorah; self.overrides = overrides
    }

    public enum Mark: Equatable, Sendable {
        case kept, cut
        /// Adam's tick overrides Jorah's choice.
        case keptByAdam, cutByAdam
        /// No selection yet and no hand edit: not known whether it is in the cut.
        case unknown
    }

    public func mark(_ id: String) -> Mark {
        if overrides.keep.contains(id) { return .keptByAdam }
        if overrides.cut.contains(id) { return .cutByAdam }
        guard let picked = jorah.value else { return .unknown }
        return picked.contains(id) ? .kept : .cut
    }

    public func isKept(_ id: String) -> Bool? {
        switch mark(id) {
        case .kept, .keptByAdam: true
        case .cut, .cutByAdam: false
        case .unknown: nil
        }
    }

    /// Ticks or unticks a phrase. Setting it back to Jorah's choice removes the hand edit. Without a
    /// selection, a tick is a keep and an untick a cut.
    public mutating func toggle(_ id: String) {
        guard phrases.contains(where: { $0.id == id }) else { return }
        let keepIt = !(isKept(id) ?? false)
        overrides.set(id, kept: keepIt, jorahKeeps: jorah.value?.contains(id))
    }

    public func overridesBody() throws -> Data { try overrides.encoded(order: phrases.map(\.id)) }

    /// Seconds kept, when every phrase's mark is known.
    public var keptSeconds: Double? {
        var total = 0.0
        for p in phrases {
            guard let k = isKept(p.id) else { return nil }
            if k { total += max(0, p.end - p.start) }
        }
        return total
    }
}

// MARK: - Notes on the proxy

public struct ProxyNote: Equatable, Sendable, Identifiable {
    public let id: String
    public let clip: String
    public let t: Double
    public let text: String

    public init(id: String, clip: String, t: Double, text: String) {
        self.id = id; self.clip = clip; self.t = t; self.text = text
    }
}

public enum ProxyNotes {
    public static let schema = "jorah-video/notes@1"
    public static let maxText = 500

    static func parse(_ o: Any?) -> [ProxyNote]? {
        if o is NSNull || o == nil { return [] }
        guard let o = o as? [String: Any], o["schema"] as? String == schema, let list = o["notes"] as? [Any] else { return nil }
        var out: [ProxyNote] = []
        for case let n as [String: Any] in list {
            guard let id = n["id"] as? String, let clip = n["clip"] as? String, let t = number(n["t"]),
                  let text = n["text"] as? String else { return nil }
            out.append(ProxyNote(id: id, clip: clip, t: t, text: text))
        }
        return out.sorted { ($0.clip, $0.t) < ($1.clip, $1.t) }
    }

    public static func encoded(_ notes: [ProxyNote]) throws -> Data {
        let list = notes.sorted { ($0.clip, $0.t) < ($1.clip, $1.t) }.map {
            ["id": $0.id, "clip": $0.clip, "t": ($0.t * 10).rounded() / 10, "text": $0.text] as [String: Any]
        }
        return try JSONSerialization.data(withJSONObject: ["schema": schema, "notes": list], options: [.sortedKeys, .prettyPrinted])
    }

    /// A note's text: one line, trimmed, at most `maxText` characters, or nil when empty.
    public static func clean(_ text: String) -> String? {
        let one = text.replacingOccurrences(of: "\n", with: " ").trimmingCharacters(in: .whitespacesAndNewlines)
        return one.isEmpty ? nil : String(one.prefix(maxText))
    }
}

/// `83.4` → `1:23.4`.
public func timecode(_ seconds: Double) -> String {
    guard seconds.isFinite, seconds >= 0 else { return "?:??" }
    let tenths = Int((seconds * 10).rounded())
    return String(format: "%d:%02d.%d", tenths / 600, (tenths / 10) % 60, tenths % 10)
}

// MARK: - Gates

public enum GateStatus: Equatable, Sendable {
    case pass, fail
    case unknown(String)

    init(raw: Any?) {
        switch raw as? String {
        case "pass": self = .pass
        case "fail": self = .fail
        case let s?: self = .unknown("status \(s)")
        case nil: self = .unknown("no status")
        }
    }
}

public struct GateLine: Equatable, Sendable {
    public let name: String
    public let status: GateStatus
    public let detail: String
}

public struct GateResults: Equatable, Sendable {
    /// #27's quality gates (`evidence/gates.json`, `jorah-video/gates@1`).
    public let quality: Known<[GateLine]>
    /// #29's leak gate: its status, and each hit as rule, time code and redacted hint.
    public let leak: Known<GateLine>
    public let leakHits: [String]

    static func parse(quality q: Any?, leak l: Any?) -> GateResults {
        var quality: Known<[GateLine]> = .unknown("the rough cut's gates haven't run")
        if let q = q as? [String: Any] {
            if q["schema"] as? String == "jorah-video/gates@1", let list = q["gates"] as? [Any] {
                var lines: [GateLine] = []
                for case let g as [String: Any] in list {
                    lines.append(GateLine(name: (g["name"] as? String) ?? "?", status: GateStatus(raw: g["status"]),
                                          detail: (g["detail"] as? String) ?? ""))
                }
                quality = lines.isEmpty ? .unknown("gates.json lists no gates") : .known(lines)
            } else {
                quality = .unknown("gates.json in a shape this HUD doesn't read")
            }
        }
        var leak: Known<GateLine> = .unknown("the leak gate hasn't run on a render")
        var hits: [String] = []
        if let l = l as? [String: Any] {
            // #29 writes the record flat, and the pack reads it flat since #26. The old "leak" wrapper is still read.
            let rec = (l["leak"] as? [String: Any]) ?? l
            let schemaOK = rec["schema"] == nil || rec["schema"] as? String == "jorah-media/leak-gate@1"
            if schemaOK, rec["status"] != nil {
                let problems = (rec["problems"] as? [String]) ?? []
                leak = .known(GateLine(name: "leak", status: GateStatus(raw: rec["status"]),
                                       detail: problems.joined(separator: "; ")))
                for case let h as [String: Any] in (rec["hits"] as? [Any]) ?? [] {
                    let at = number(h["at"]).map(timecode) ?? "?"
                    hits.append("\(at) \((h["source"] as? String) ?? "?") \((h["rule"] as? String) ?? "?"): \((h["hint"] as? String) ?? "")")
                }
            } else {
                leak = .unknown("the leak gate's file is in a shape this HUD doesn't read")
            }
        }
        return GateResults(quality: quality, leak: leak, leakHits: hits)
    }
}

// MARK: - The upload pack

public struct UploadPack: Equatable, Sendable {
    public let name: String
    public let titles: [String]
    public let description: String
    public let tags: String
    public let thumbnails: [String]
    /// The leak gate's SHA-256 the pack was built against (first 12 hex digits shown).
    public let videoSHA256: String?

    static func parse(_ o: Any?) -> Known<UploadPack> {
        if o == nil || o is NSNull { return .unknown("no upload pack in the outbox yet") }
        guard let o = o as? [String: Any], let name = o["name"] as? String, let titles = o["titles"] as? [String],
              let desc = o["description"] as? String else { return .unknown("the pack is in a shape this HUD doesn't read") }
        return .known(UploadPack(name: name, titles: titles, description: desc, tags: (o["tags"] as? String) ?? "",
                                 thumbnails: ((o["thumbnails"] as? [String]) ?? []).filter { StudioPaths.isThumbnailName($0) },
                                 videoSHA256: o["video_sha256"] as? String))
    }

    /// `1. A title` (pack's titles.txt line) → `A title`.
    public static func bareTitle(_ line: String) -> String {
        guard let dot = line.firstIndex(of: "."), line[..<dot].allSatisfy(\.isNumber), !line[..<dot].isEmpty else { return line }
        return line[line.index(after: dot)...].trimmingCharacters(in: .whitespaces)
    }
}

// MARK: - One project (`GET /v1/projects/<slug>`)

public struct StudioBundle: Equatable, Sendable {
    public static let schema = "jorah-studio/project@1"
    public let slug: String
    /// Clip id (`c01`) → whether its proxy is ready to stream.
    public let clips: Known<[String: Bool]>
    /// Clip id → the intake's colour reading from take.json (rec709, hlg, pq, …), or "unknown".
    /// Studio assumes no colour space: Adam's camera files are HDR or SDR, proxies are Rec.709.
    public let colors: [String: String]
    public let cut: Known<CutPlan>
    public let notes: Known<[ProxyNote]>
    public let gates: GateResults
    public let pack: Known<UploadPack>

    public static func parse(_ data: Data) throws -> StudioBundle {
        let o = try object(data)
        guard o["schema"] as? String == schema else { throw StudioParseError.wrongSchema(o["schema"] as? String) }
        guard let slug = o["slug"] as? String, StudioSlug.isValid(slug) else { throw StudioParseError.notJSON }
        let unknown = (o["unknown"] as? [String: String]) ?? [:]

        var clips: Known<[String: Bool]> = .unknown(unknown["clips"] ?? "the take's clips are unknown")
        if let c = o["clips"] as? [String: Any] {
            var m: [String: Bool] = [:]
            for (k, v) in c where StudioSlug.isValidClip(k) { m[k] = (v as? String) == "done" }
            clips = .known(m)
        }
        var colors: [String: String] = [:]
        let rawColors = o["colors"] as? [String: Any] ?? [:]
        for k in clips.value?.keys ?? [String: Bool]().keys {
            let v = (rawColors[k] as? String).map { $0.trimmingCharacters(in: .whitespaces) } ?? ""
            colors[k] = (v.isEmpty || v.count > 32) ? "unknown" : v
        }

        var cut: Known<CutPlan> = .unknown(unknown["phrases"] ?? "no transcript yet")
        if let phrases = Phrase.parse(o["phrases"]) {
            if let ov = CutOverrides.parse(o["overrides"]) {
                var jorah: Known<Set<String>> = .unknown(unknown["selection"] ?? "Jorah hasn't picked the cut yet")
                if let sel = o["selection"] as? [String: Any], sel["schema"] as? String == "jorah-video/selection@1",
                   let segs = sel["segments"] as? [Any] {
                    var ids = Set<String>()
                    for case let s as [String: Any] in segs { for case let id as String in (s["phrase_ids"] as? [Any]) ?? [] { ids.insert(id) } }
                    jorah = .known(ids)
                } else if o["selection"] != nil, !(o["selection"] is NSNull) {
                    jorah = .unknown("selection.json in a shape this HUD doesn't read")
                }
                cut = .known(CutPlan(phrases: phrases, jorah: jorah, overrides: ov))
            } else {
                cut = .unknown("overrides.json in a shape this HUD doesn't read; not editing it")
            }
        } else if o["phrases"] != nil, !(o["phrases"] is NSNull) {
            cut = .unknown("phrases.json in a shape this HUD doesn't read")
        }

        let notes: Known<[ProxyNote]> = ProxyNotes.parse(o["notes"]).map { .known($0) }
            ?? .unknown("notes.json in a shape this HUD doesn't read")
        return StudioBundle(slug: slug, clips: clips, colors: colors, cut: cut, notes: notes,
                            gates: GateResults.parse(quality: o["gates"], leak: o["leak_gate"]),
                            pack: UploadPack.parse(o["pack"]))
    }
}

// MARK: - Requests

/// The endpoint's paths. Only checked slugs, clip ids and thumbnail names go in a URL.
public enum StudioPaths {
    public static func projects(base: URL) -> URL { base.appending(path: "v1/projects") }

    public static func project(base: URL, slug: String) -> URL? {
        StudioSlug.isValid(slug) ? base.appending(path: "v1/projects/\(slug)") : nil
    }

    public static func proxy(base: URL, slug: String, clip: String) -> URL? {
        guard StudioSlug.isValidClip(clip) else { return nil }
        return project(base: base, slug: slug)?.appending(path: "proxy/\(clip)")
    }

    public static func overrides(base: URL, slug: String) -> URL? { project(base: base, slug: slug)?.appending(path: "overrides") }
    public static func notes(base: URL, slug: String) -> URL? { project(base: base, slug: slug)?.appending(path: "notes") }

    public static func thumbnail(base: URL, slug: String, name: String) -> URL? {
        guard isThumbnailName(name) else { return nil }
        return project(base: base, slug: slug)?.appending(path: "pack/\(name)")
    }

    public static func isThumbnailName(_ n: String) -> Bool {
        ["jpg", "jpeg", "png"].contains { n == "thumbnail-1.\($0)" || n == "thumbnail-2.\($0)" || n == "thumbnail-3.\($0)" }
    }

    /// The base address: https only (Serve), or http to this Mac for a local test, with no path,
    /// query or credentials in it.
    public static func base(_ text: String) -> URL? {
        guard let u = URL(string: text.trimmingCharacters(in: .whitespaces)), let host = u.host, !host.isEmpty,
              u.user == nil, u.password == nil, u.query == nil, u.path.isEmpty || u.path == "/" else { return nil }
        if u.scheme == "https" { return u }
        if u.scheme == "http", host == "127.0.0.1" || host == "localhost" { return u }
        return nil
    }

    /// The `Authorization` header value. The token is 32–128 URL-safe characters.
    public static func authorization(token: String) -> String? {
        let t = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard (32...128).contains(t.count), t.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }) else { return nil }
        return "Bearer \(t)"
    }
}
