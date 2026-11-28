import Foundation

// The HUD teleprompter (issue #35, ADR 0013 point 2a): the logic that has unit tests.
// The view and the mic recorder live in JorahHUD/Studio. The sidecar and WAV formats are fixed by
// the PC intake (#25): docs/runbooks/video-intake.md, "Sidecar".

/// A script split into the lines the teleprompter shows, numbered from 1. Blank lines are dropped.
public struct TeleprompterScript: Equatable, Sendable {
    public let lines: [String]

    public init(text: String) {
        lines = text.replacingOccurrences(of: "\r\n", with: "\n")
            .components(separatedBy: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
    }

    /// The project's name from the script's file name: lower case, letters, digits and dashes.
    public static func projectName(fromFile name: String) -> String {
        let stem = (name as NSString).deletingPathExtension.lowercased()
        var out = ""
        for scalar in stem.unicodeScalars {
            if CharacterSet.alphanumerics.contains(scalar), scalar.isASCII {
                out.unicodeScalars.append(scalar)
            } else if !out.hasSuffix("-") {
                out += "-"
            }
        }
        let trimmed = out.trimmingCharacters(in: CharacterSet(charactersIn: "-"))
        return trimmed.isEmpty ? "script" : trimmed
    }
}

/// Where the script is: an offset in points, moved by the speed while playing. The line on screen
/// is the one under the reading marker at the top of the view. Line heights come from the layout.
public struct ScrollPosition: Equatable, Sendable {
    public private(set) var offset: Double = 0
    public var speed: Double              // points per second
    public private(set) var isPlaying = false
    public var lineHeights: [Double]

    public static let speedRange: ClosedRange<Double> = 5...400

    public init(lineHeights: [Double], speed: Double = 40) {
        self.lineHeights = lineHeights
        self.speed = min(max(speed, Self.speedRange.lowerBound), Self.speedRange.upperBound)
    }

    public var totalHeight: Double { lineHeights.reduce(0, +) }

    /// The 1-based line under the marker, or nil for an empty script.
    public var currentLine: Int? {
        guard !lineHeights.isEmpty else { return nil }
        var top = 0.0
        for (index, height) in lineHeights.enumerated() {
            if offset < top + height { return index + 1 }
            top += height
        }
        return lineHeights.count
    }

    /// The offset at which a 1-based line reaches the marker.
    public func top(ofLine line: Int) -> Double {
        lineHeights.prefix(max(0, min(line - 1, lineHeights.count))).reduce(0, +)
    }

    public mutating func play() { isPlaying = !lineHeights.isEmpty }
    public mutating func pause() { isPlaying = false }

    public mutating func setSpeed(_ value: Double) {
        speed = min(max(value, Self.speedRange.lowerBound), Self.speedRange.upperBound)
    }

    /// Moves on by `seconds` of playing time. Stops at the last line.
    public mutating func advance(by seconds: Double) {
        guard isPlaying, seconds > 0 else { return }
        let end = top(ofLine: lineHeights.count)
        offset = min(offset + speed * seconds, end)
        if offset >= end { isPlaying = false }
    }

    /// Back to the start of the line before the current one (or of line 1).
    public mutating func stepBack() {
        guard let line = currentLine else { return }
        offset = top(ofLine: max(1, line - 1))
    }

    /// On to the start of the next line.
    public mutating func stepForward() {
        guard let line = currentLine else { return }
        offset = top(ofLine: min(lineHeights.count, line + 1))
    }

    public mutating func restart() {
        offset = 0
        isPlaying = false
    }
}

/// When each line came on screen, in seconds from the start of the WAV. A line counts again when
/// Adam steps back to it. Never holds any script text.
public struct LineLog: Equatable, Sendable {
    public struct Entry: Codable, Equatable, Sendable {
        public let line: Int
        public let t: Double
    }

    public private(set) var entries: [Entry] = []

    public init() {}

    /// Notes `line` at `t` seconds, if it differs from the line shown last. Times are rounded to
    /// milliseconds, and never go below 0 or backwards.
    public mutating func show(line: Int?, at t: Double) {
        guard let line, line >= 1, entries.last?.line != line else { return }
        let floor = entries.last?.t ?? 0
        let rounded = (max(t, floor) * 1000).rounded() / 1000
        entries.append(Entry(line: line, t: rounded))
    }
}

/// The sidecar the PC intake reads next to the WAV (`jorah-hud/take-audio@1`).
public struct TakeSidecar: Codable, Equatable, Sendable {
    public static let schemaName = "jorah-hud/take-audio@1"

    public let schema: String
    public let audioFile: String
    public let startTime: String
    public let device: String
    public let sampleRate: Int
    public let take: String
    public let lines: [LineLog.Entry]

    enum CodingKeys: String, CodingKey {
        case schema, device, take, lines
        case audioFile = "audio_file"
        case startTime = "start_time"
        case sampleRate = "sample_rate"
    }

    public init(audioFile: String, start: Date, timeZone: TimeZone = .current, device: String,
                sampleRate: Int, take: String, lines: [LineLog.Entry]) {
        schema = Self.schemaName
        self.audioFile = audioFile
        startTime = Self.timestamp(start, timeZone: timeZone)
        self.device = device
        self.sampleRate = sampleRate
        self.take = take
        self.lines = lines
    }

    /// ISO 8601 with milliseconds and the zone's offset, e.g. 2026-11-28T11:00:00.250+01:00.
    public static func timestamp(_ date: Date, timeZone: TimeZone) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        formatter.timeZone = timeZone
        return formatter.string(from: date)
    }

    public func encoded() throws -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        return try encoder.encode(self)
    }
}

/// Folder and file names for a take: `<project>-<n>/<project>-<n>.wav` and `.json`. One folder is
/// one take on the PC too.
public enum TakeNaming {
    public static func takeName(project: String, number: Int) -> String { "\(project)-\(number)" }

    /// The next free take number, given the names already in the takes folder.
    public static func nextNumber(project: String, existing: [String]) -> Int {
        let prefix = project + "-"
        let used = existing.compactMap { name -> Int? in
            guard name.hasPrefix(prefix) else { return nil }
            return Int(name.dropFirst(prefix.count))
        }
        return (used.max() ?? 0) + 1
    }
}

/// The input Adam picked for a project. A missing device stops the take with its name: never a
/// silent switch to another mic.
public struct MicChoice: Codable, Equatable, Sendable {
    public let id: String
    public let name: String

    public init(id: String, name: String) {
        self.id = id
        self.name = name
    }

    public enum Resolution: Equatable, Sendable {
        case found(MicChoice)
        case missing(name: String)
        case notChosen
    }

    /// Finds the saved device among those connected now, by its ID only.
    public static func resolve(saved: MicChoice?, available: [MicChoice]) -> Resolution {
        guard let saved else { return .notChosen }
        if let now = available.first(where: { $0.id == saved.id }) { return .found(now) }
        return .missing(name: saved.name)
    }
}

/// The level meter and clipping warning, from float samples in -1...1.
public struct LevelMeter: Equatable, Sendable {
    /// A sample at or above this is counted as clipping (-0.1 dBFS).
    public static let clipThreshold: Float = 0.9886
    public static let floorDB: Float = -60

    public private(set) var peakDB: Float = floorDB
    public private(set) var clipped = false

    public init() {}

    public mutating func measure(_ samples: UnsafeBufferPointer<Float>) {
        var peak: Float = 0
        for sample in samples { peak = max(peak, abs(sample)) }
        peakDB = peak > 0 ? max(Self.floorDB, 20 * log10(peak)) : Self.floorDB
        if peak >= Self.clipThreshold { clipped = true }
    }

    public mutating func measure(_ samples: [Float]) {
        samples.withUnsafeBufferPointer { measure($0) }
    }

    public mutating func resetClip() { clipped = false }
}

/// Turns the wake-word listener off for a take and back on afterwards, only if it was on.
public struct WakePause: Sendable {
    public private(set) var restoreWake: Bool?

    public init() {}

    /// Call when a take starts; returns false for the listener.
    public mutating func begin(wakeWasOn: Bool) -> Bool {
        if restoreWake == nil { restoreWake = wakeWasOn }
        return false
    }

    /// Call when the take ends; returns what the listener goes back to, or nil if nothing changes.
    public mutating func end() -> Bool? {
        defer { restoreWake = nil }
        return restoreWake
    }
}

/// A 24-bit PCM WAV writer. The header is rewritten every second of sound and on close, so a take
/// stopped early, or a HUD that quits mid-take, still leaves a valid file.
public final class WAVWriter {
    public let sampleRate: Int
    public let channels: Int
    public static let bitsPerSample = 24
    private let handle: FileHandle
    public private(set) var frames = 0
    private var framesAtLastHeader = 0
    private var isClosed = false

    public init(url: URL, sampleRate: Int = 48_000, channels: Int = 1) throws {
        self.sampleRate = sampleRate
        self.channels = channels
        guard FileManager.default.createFile(atPath: url.path, contents: nil) else {
            throw CocoaError(.fileWriteUnknown, userInfo: [NSFilePathErrorKey: url.path])
        }
        handle = try FileHandle(forWritingTo: url)
        try handle.write(contentsOf: Self.header(sampleRate: sampleRate, channels: channels, dataBytes: 0))
    }

    deinit { try? close() }

    public var seconds: Double { Double(frames) / Double(sampleRate) }

    /// Appends interleaved float samples in -1...1; values outside are clamped.
    public func append(_ samples: UnsafeBufferPointer<Float>) throws {
        guard !isClosed, !samples.isEmpty else { return }
        var bytes = [UInt8]()
        bytes.reserveCapacity(samples.count * 3)
        for sample in samples {
            let value = Self.int24(sample)
            bytes.append(UInt8(truncatingIfNeeded: value))
            bytes.append(UInt8(truncatingIfNeeded: value >> 8))
            bytes.append(UInt8(truncatingIfNeeded: value >> 16))
        }
        try handle.write(contentsOf: bytes)
        frames += samples.count / channels
        if frames - framesAtLastHeader >= sampleRate { try writeHeader() }
    }

    public func append(_ samples: [Float]) throws {
        try samples.withUnsafeBufferPointer { try append($0) }
    }

    public func close() throws {
        guard !isClosed else { return }
        try writeHeader()
        isClosed = true
        try handle.close()
    }

    private func writeHeader() throws {
        let dataBytes = frames * channels * 3
        try handle.seek(toOffset: 0)
        try handle.write(contentsOf: Self.header(sampleRate: sampleRate, channels: channels, dataBytes: dataBytes))
        try handle.seekToEnd()
        framesAtLastHeader = frames
    }

    public static func int24(_ sample: Float) -> Int32 {
        let clamped = min(max(sample.isNaN ? 0 : sample, -1), 1)
        return Int32((Double(clamped) * 8_388_607).rounded())
    }

    /// The 44-byte RIFF/WAVE header for 24-bit PCM.
    public static func header(sampleRate: Int, channels: Int, dataBytes: Int) -> Data {
        var data = Data()
        func u32(_ v: Int) { withUnsafeBytes(of: UInt32(truncatingIfNeeded: v).littleEndian) { data.append(contentsOf: $0) } }
        func u16(_ v: Int) { withUnsafeBytes(of: UInt16(truncatingIfNeeded: v).littleEndian) { data.append(contentsOf: $0) } }
        let blockAlign = channels * bitsPerSample / 8
        data.append(contentsOf: Array("RIFF".utf8)); u32(36 + dataBytes)
        data.append(contentsOf: Array("WAVE".utf8))
        data.append(contentsOf: Array("fmt ".utf8)); u32(16)
        u16(1); u16(channels); u32(sampleRate); u32(sampleRate * blockAlign); u16(blockAlign); u16(bitsPerSample)
        data.append(contentsOf: Array("data".utf8)); u32(dataBytes)
        return data
    }
}
