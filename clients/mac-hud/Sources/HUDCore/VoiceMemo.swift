import Foundation
import UniformTypeIdentifiers

/// The audio files the composer takes as a voice memo. The PC decodes them with ffmpeg and
/// transcribes them (`tools.media.audio`); the HUD only attaches the bytes as they are.
public enum VoiceMemoKind: String, CaseIterable, Sendable {
    case m4a, caf, wav, mp3, opus

    /// By file extension, ignoring case. Nil for anything else.
    public init?(fileName: String?) {
        guard let fileName else { return nil }
        switch (fileName as NSString).pathExtension.lowercased() {
        case "m4a": self = .m4a
        case "caf": self = .caf
        case "wav", "wave": self = .wav
        case "mp3": self = .mp3
        case "opus": self = .opus
        default: return nil
        }
    }

    /// By uniform type, for dragged audio that arrives without a file name that says what it is.
    public init?(type: UTType) {
        if type.conforms(to: .mpeg4Audio) {
            self = .m4a
        } else if type.conforms(to: .wav) {
            self = .wav
        } else if type.conforms(to: .mp3) {
            self = .mp3
        } else if let caf = UTType("com.apple.coreaudio-format"), type.conforms(to: caf) {
            self = .caf
        } else if let opus = UTType(filenameExtension: "opus"), type.conforms(to: opus) {
            self = .opus
        } else {
            return nil
        }
    }

    /// The MIME type the attachment declares. An `audio/*` type is what makes the Gateway treat it
    /// as audio (OpenClaw docs, web/webchat.md).
    public var mimeType: String {
        switch self {
        case .m4a: return "audio/mp4"
        case .caf: return "audio/x-caf"
        case .wav: return "audio/wav"
        case .mp3: return "audio/mpeg"
        case .opus: return "audio/ogg"
        }
    }
}

/// A voice memo waiting in the composer: its bytes as they were when attached, so a file that
/// moves or a drag's temporary copy that goes away doesn't change what is sent.
public struct VoiceMemo: Identifiable, Equatable, Sendable {
    public let id: String
    public let fileName: String
    public let kind: VoiceMemoKind
    public let data: Data
    /// Nil when this Mac can't read the length (an Opus file, say): the chip then shows only the size.
    public let durationSeconds: Double?
    public var sizeBytes: Int { data.count }
    public var mimeType: String { kind.mimeType }

    public init(id: String = UUID().uuidString, fileName: String?, kind: VoiceMemoKind, data: Data, durationSeconds: Double?) {
        self.id = id
        self.fileName = VoiceMemoRules.safeFileName(fileName, kind: kind)
        self.kind = kind
        self.data = data
        self.durationSeconds = durationSeconds
    }
}

public enum VoiceMemoRefusal: Error, Equatable, LocalizedError {
    case unsupported(String)
    case empty(String)
    case tooLarge(String, Int)
    case unreadable(String)

    public var errorDescription: String? {
        switch self {
        case .unsupported(let name):
            return "\(name) isn't a voice memo the HUD takes (\(VoiceMemoKind.allCases.map(\.rawValue).joined(separator: ", ")))"
        case .empty(let name): return "\(name) is empty"
        case .tooLarge(let name, let bytes):
            return "\(name) is \(VoiceMemoRules.sizeText(bytes)), over the \(VoiceMemoRules.maxBytes / 1_048_576) MB one message holds"
        case .unreadable(let name): return "\(name) couldn't be read"
        }
    }
}

/// Limits and wording for voice memos in the composer.
///
/// Limits (OpenClaw docs on the PC, 2026-12-06):
/// - one `chat.send` frame is at most 25 MiB and attachments travel as base64, so one message holds
///   about 19.4 MB of decoded bytes (gateway/protocol/handshake.md, "Validating before send"); the
///   HUD keeps a memo to the same 18 MB budget its pictures share (`ImagePrep.messageBudgetBytes`);
/// - audio transcription skips files over 20 MB (nodes/audio.md, "Notes and limits");
/// - by default only the first audio attachment of a message is transcribed
///   (nodes/media-understanding.md, `attachments: { mode: "first", maxAttachments: 1 }`), so the
///   HUD takes one memo per message rather than send a second one nobody hears;
/// - the PC's transcriber stops at 15 minutes, so a longer memo gets a note, not a refusal.
public enum VoiceMemoRules {
    public static let maxPerMessage = 1
    public static let maxBytes = ImagePrep.messageBudgetBytes
    public static let transcribedSeconds: Double = 15 * 60

    /// Whether a file goes to the voice-memo tray rather than the pictures: one of the memo kinds,
    /// or any other audio, which the tray then refuses with a reason instead of "isn't a picture".
    public static func isAudioFile(_ fileName: String) -> Bool {
        if VoiceMemoKind(fileName: fileName) != nil { return true }
        let ext = (fileName as NSString).pathExtension
        guard !ext.isEmpty, let type = UTType(filenameExtension: ext) else { return false }
        return type.conforms(to: .audio)
    }

    /// Files from one drop, pick or paste: the audio for the tray, the rest for the pictures.
    public static func split(_ urls: [URL]) -> (audio: [URL], others: [URL]) {
        var audio: [URL] = []
        var others: [URL] = []
        for url in urls {
            if isAudioFile(url.lastPathComponent) { audio.append(url) } else { others.append(url) }
        }
        return (audio, others)
    }

    /// What can be refused before reading the bytes. `sizeBytes` nil means not known yet.
    public static func check(name: String, kind: VoiceMemoKind?, sizeBytes: Int?) -> VoiceMemoRefusal? {
        guard kind != nil else { return .unsupported(name) }
        guard let sizeBytes else { return nil }
        if sizeBytes == 0 { return .empty(name) }
        if sizeBytes > maxBytes { return .tooLarge(name, sizeBytes) }
        return nil
    }

    /// A safe file name: `ImagePrep.baseName`'s cleaning, "voice-memo" when nothing is left, and the
    /// kind's extension.
    public static func safeFileName(_ fileName: String?, kind: VoiceMemoKind) -> String {
        let base = ImagePrep.baseName(fileName)
        return "\(base == "pasted-image" ? "voice-memo" : base).\(kind.rawValue)"
    }

    /// "0:07", "3:12", "1:02:03". Nil when the length isn't known.
    public static func durationText(_ seconds: Double?) -> String? {
        guard let seconds, seconds.isFinite, seconds >= 0 else { return nil }
        let total = Int(seconds.rounded())
        let (h, m, s) = (total / 3600, total / 60 % 60, total % 60)
        func two(_ n: Int) -> String { n < 10 ? "0\(n)" : "\(n)" }
        return h > 0 ? "\(h):\(two(m)):\(two(s))" : "\(m):\(two(s))"
    }

    public static func sizeText(_ bytes: Int) -> String {
        bytes >= 1_048_576 ? String(format: "%.1f MB", Double(bytes) / 1_048_576) : "\(max(1, bytes / 1024)) KB"
    }

    /// The chip's second line: "3:12 · 1.4 MB", or just the size.
    public static func detail(_ memo: VoiceMemo) -> String {
        [durationText(memo.durationSeconds), sizeText(memo.sizeBytes)].compactMap { $0 }.joined(separator: " · ")
    }

    /// A note for a memo longer than the PC transcribes, else nil.
    public static func lengthNote(_ memo: VoiceMemo) -> String? {
        guard let seconds = memo.durationSeconds, seconds > transcribedSeconds,
              let length = durationText(seconds) else { return nil }
        return "\(memo.fileName) is \(length) long: the PC transcribes the first \(Int(transcribedSeconds / 60)) minutes"
    }

    static func noteText(_ notes: [String]) -> String? {
        guard !notes.isEmpty else { return nil }
        let text = notes.joined(separator: "; ")
        return text.prefix(1).uppercased() + text.dropFirst() + "."
    }
}

/// A file offered to the tray, before its bytes are read. `Source` is where they come from: a URL,
/// or a drag's item provider.
public struct VoiceMemoCandidate<Source> {
    public let name: String
    public let kind: VoiceMemoKind?
    public let sizeBytes: Int?
    public let source: Source

    public init(name: String, kind: VoiceMemoKind?, sizeBytes: Int?, source: Source) {
        self.name = name
        self.kind = kind
        self.sizeBytes = sizeBytes
        self.source = source
    }
}

extension VoiceMemoCandidate: Sendable where Source: Sendable {}

/// The composer's voice memos: what is attached, how many are still being read, and the note on
/// what was refused. Each batch (a drop, a pick, a paste) replaces the note, like the pictures'.
public struct VoiceMemoTray: Equatable, Sendable {
    public private(set) var memos: [VoiceMemo] = []
    public private(set) var reading = 0
    private var notes: [String] = []

    public init() {}

    public var note: String? { VoiceMemoRules.noteText(notes) }
    /// Whether the composer shows the row at all.
    public var isShown: Bool { !memos.isEmpty || reading > 0 || !notes.isEmpty }
    public var totalBytes: Int { memos.reduce(0) { $0 + $1.sizeBytes } }

    /// Starts a batch: refuses what isn't a memo kind or is too large, and what doesn't fit in
    /// `VoiceMemoRules.maxPerMessage`. Returns the rest, now counted as being read; each one must
    /// come back through `finish`.
    public mutating func begin<Source>(_ candidates: [VoiceMemoCandidate<Source>]) -> [VoiceMemoCandidate<Source>] {
        notes = []
        var fit: [VoiceMemoCandidate<Source>] = []
        for candidate in candidates {
            if let refusal = VoiceMemoRules.check(name: candidate.name, kind: candidate.kind, sizeBytes: candidate.sizeBytes) {
                notes.append(refusal.localizedDescription)
            } else {
                fit.append(candidate)
            }
        }
        let free = max(0, VoiceMemoRules.maxPerMessage - memos.count - reading)
        let taken = Array(fit.prefix(free))
        if fit.count > taken.count {
            let rule = VoiceMemoRules.maxPerMessage == 1 ? "one voice memo per message" : "at most \(VoiceMemoRules.maxPerMessage) voice memos per message"
            notes.insert(taken.isEmpty
                         ? "\(rule): send or remove the one attached first"
                         : "attached \(taken.count) of \(fit.count): \(rule)", at: 0)
        }
        reading += taken.count
        return taken
    }

    /// One candidate from `begin` has been read (or failed).
    public mutating func finish(_ result: Result<VoiceMemo, VoiceMemoRefusal>) {
        reading = max(0, reading - 1)
        switch result {
        case .success(let memo):
            if let refusal = VoiceMemoRules.check(name: memo.fileName, kind: memo.kind, sizeBytes: memo.sizeBytes) {
                notes.append(refusal.localizedDescription)
            } else {
                memos.append(memo)
                if let note = VoiceMemoRules.lengthNote(memo) { notes.append(note) }
            }
        case .failure(let refusal):
            notes.append(refusal.localizedDescription)
        }
    }

    public mutating func remove(id: String) {
        memos.removeAll { $0.id == id }
        if memos.isEmpty && reading == 0 { notes = [] }
    }

    /// Empties the tray for a send and returns what was in it.
    public mutating func take() -> [VoiceMemo] {
        let taken = memos
        memos = []
        notes = []
        return taken
    }

    /// Puts memos back after a failed send, so a retry doesn't need attaching them again: only into
    /// an empty tray, as `HUDModel.send` does with pictures, so a memo attached meanwhile stays.
    public mutating func giveBack(_ returned: [VoiceMemo]) {
        guard memos.isEmpty, reading == 0 else { return }
        memos = Array(returned.prefix(VoiceMemoRules.maxPerMessage))
    }
}
