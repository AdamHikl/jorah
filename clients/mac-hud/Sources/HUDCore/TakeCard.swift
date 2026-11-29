import CryptoKit
import Foundation

// Copying finished teleprompter takes onto the JORAH STORAGE SD card (ADR 0013, 2026-11-29,
// answer 5a). The Mac copy is the original and is never deleted. The PC intake finds a take on the
// card by its jorah-hud/take-audio@1 sidecar, so the folder is copied as it is.

public enum TakeCard {
    public static let volumeName = "JORAH STORAGE"
    public static let folderName = "Jorah Takes"

    /// The mounted JORAH STORAGE volume, matched case-insensitively by its name, or nil.
    public static func find(mounted: [URL]) -> URL? {
        mounted.first { $0.lastPathComponent.caseInsensitiveCompare(volumeName) == .orderedSame }
    }

    /// Where a take goes on the card: `<card>/Jorah Takes/<take>/`.
    public static func destination(card: URL, take: String) -> URL {
        card.appendingPathComponent(folderName, isDirectory: true).appendingPathComponent(take, isDirectory: true)
    }

    public static func sha256(of url: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hasher = SHA256()
        while let chunk = try handle.read(upToCount: 1 << 20), !chunk.isEmpty { hasher.update(data: chunk) }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    public struct CopiedFile: Codable, Equatable, Sendable {
        public let name: String
        public let size: Int
        public let sha256: String
    }

    public enum CopyError: LocalizedError, Equatable {
        case notATake(String)
        case conflict(take: String, file: String)
        case mismatch(take: String, file: String)

        public var errorDescription: String? {
            switch self {
            case .notATake(let take): return "\(take) has no WAV and sidecar to copy."
            case .conflict(let take, let file):
                return "The card already has a different \(file) in \(take). Nothing was overwritten."
            case .mismatch(let take, let file):
                return "\(take): the card's copy of \(file) did not match. Check the card, then copy again."
            }
        }
    }

    /// The files of a take folder that are copied: its regular, non-hidden files.
    public static func takeFiles(in folder: URL) throws -> [URL] {
        try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.isRegularFileKey],
                                                    options: [.skipsHiddenFiles])
            .filter { (try? $0.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    /// True when the folder holds a sidecar with the teleprompter's schema and the WAV it names.
    public static func isFinishedTake(_ folder: URL) -> Bool {
        let sidecar = folder.appendingPathComponent(folder.lastPathComponent + ".json")
        guard let data = try? Data(contentsOf: sidecar),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              object["schema"] as? String == TakeSidecar.schemaName,
              let audio = object["audio_file"] as? String
        else { return false }
        return FileManager.default.fileExists(atPath: folder.appendingPathComponent(audio).path)
    }

    /// Copies a take folder to the card and checks each file's size and SHA-256 there. A file
    /// already on the card with the same content is kept; one with other content stops the copy.
    /// Each file is written under a hidden partial name and renamed only once it matches.
    @discardableResult
    public static func copy(take folder: URL, toCard card: URL) throws -> [CopiedFile] {
        let take = folder.lastPathComponent
        guard isFinishedTake(folder) else { throw CopyError.notATake(take) }
        let fm = FileManager.default
        let target = destination(card: card, take: take)
        try fm.createDirectory(at: target, withIntermediateDirectories: true)
        var copied: [CopiedFile] = []
        for source in try takeFiles(in: folder) {
            let name = source.lastPathComponent
            let size = try source.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
            let hash = try sha256(of: source)
            let final = target.appendingPathComponent(name)
            if fm.fileExists(atPath: final.path) {
                let theirSize = try final.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? -1
                guard theirSize == size, try sha256(of: final) == hash else {
                    throw CopyError.conflict(take: take, file: name)
                }
            } else {
                let partial = target.appendingPathComponent(".\(name).partial")
                try? fm.removeItem(at: partial)
                try fm.copyItem(at: source, to: partial)
                let partialSize = try partial.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? -1
                guard partialSize == size, try sha256(of: partial) == hash else {
                    try? fm.removeItem(at: partial)
                    throw CopyError.mismatch(take: take, file: name)
                }
                try fm.moveItem(at: partial, to: final)
            }
            copied.append(CopiedFile(name: name, size: size, sha256: hash))
        }
        return copied
    }
}

/// Which takes are on the card already: `~/Movies/Jorah Takes/.copied-to-card.json`. A take whose
/// files change after its copy counts as not copied. The card itself is not the record, because
/// the PC intake moves what it imports.
public struct CardCopyRecord: Codable, Equatable, Sendable {
    public private(set) var takes: [String: [TakeCard.CopiedFile]] = [:]

    public static let fileName = ".copied-to-card.json"

    public init() {}

    public static func load(from root: URL) -> CardCopyRecord {
        guard let data = try? Data(contentsOf: root.appendingPathComponent(fileName)),
              let record = try? JSONDecoder().decode(CardCopyRecord.self, from: data)
        else { return CardCopyRecord() }
        return record
    }

    public func save(to root: URL) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        try encoder.encode(self).write(to: root.appendingPathComponent(Self.fileName), options: .atomic)
    }

    public mutating func note(take: String, files: [TakeCard.CopiedFile]) { takes[take] = files }

    /// True when the take was copied and its files' names and sizes are unchanged since.
    public func isCopied(_ folder: URL) -> Bool {
        guard let files = takes[folder.lastPathComponent],
              let now = try? TakeCard.takeFiles(in: folder) else { return false }
        let sizes = Dictionary(uniqueKeysWithValues: now.map {
            ($0.lastPathComponent, (try? $0.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? -1)
        })
        return sizes.count == files.count && files.allSatisfy { sizes[$0.name] == $0.size }
    }

    /// Finished takes in `root` not yet on the card, oldest name first, leaving out `recording`.
    public func pending(in root: URL, recording: String?) -> [URL] {
        let folders = (try? FileManager.default.contentsOfDirectory(
            at: root, includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles])) ?? []
        return folders
            .filter { $0.lastPathComponent != recording }
            .filter { (try? $0.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true }
            .filter { TakeCard.isFinishedTake($0) && !isCopied($0) }
            .sorted { $0.lastPathComponent.localizedStandardCompare($1.lastPathComponent) == .orderedAscending }
    }
}
