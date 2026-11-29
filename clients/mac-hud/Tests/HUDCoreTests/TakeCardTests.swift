import XCTest
@testable import HUDCore

final class TakeCardTests: XCTestCase {
    private var root: URL!
    private var card: URL!

    override func setUpWithError() throws {
        let base = FileManager.default.temporaryDirectory.appendingPathComponent("jorah-card-\(UUID().uuidString)")
        root = base.appendingPathComponent("Jorah Takes")
        card = base.appendingPathComponent("JORAH STORAGE")
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: card, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: root.deletingLastPathComponent())
    }

    @discardableResult
    private func makeTake(_ name: String, wav: [UInt8] = [1, 2, 3, 4]) throws -> URL {
        let folder = root.appendingPathComponent(name)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try Data(wav).write(to: folder.appendingPathComponent("\(name).wav"))
        let sidecar = TakeSidecar(audioFile: "\(name).wav", start: Date(timeIntervalSince1970: 0), device: "mic",
                                  sampleRate: 48_000, take: name, lines: [.init(line: 1, t: 0)])
        try sidecar.encoded().write(to: folder.appendingPathComponent("\(name).json"))
        return folder
    }

    func testFindsTheCardByNameInAnyCase() {
        let volumes = ["/", "/Volumes/Untitled", "/Volumes/Jorah Storage"].map { URL(fileURLWithPath: $0) }
        XCTAssertEqual(TakeCard.find(mounted: volumes)?.path, "/Volumes/Jorah Storage")
        XCTAssertNil(TakeCard.find(mounted: [URL(fileURLWithPath: "/Volumes/JORAH STORAGE 1")]))
        XCTAssertNil(TakeCard.find(mounted: []))
    }

    func testCopiesTheFolderAndChecksSizeAndHash() throws {
        let take = try makeTake("ep-1")
        let copied = try TakeCard.copy(take: take, toCard: card)
        let target = card.appendingPathComponent("Jorah Takes/ep-1")
        XCTAssertEqual(copied.map(\.name), ["ep-1.json", "ep-1.wav"])
        for file in copied {
            let there = target.appendingPathComponent(file.name)
            XCTAssertEqual(try TakeCard.sha256(of: there), file.sha256)
            XCTAssertEqual(try Data(contentsOf: there), try Data(contentsOf: take.appendingPathComponent(file.name)))
        }
        // No partial files are left, and the Mac copy is still there.
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: target.path).sorted(), ["ep-1.json", "ep-1.wav"])
        XCTAssertTrue(FileManager.default.fileExists(atPath: take.appendingPathComponent("ep-1.wav").path))
        // The sidecar on the card is byte for byte the Mac's: the schema is unchanged.
        XCTAssertTrue(TakeCard.isFinishedTake(target))
        // A second copy of the same take is harmless.
        XCTAssertEqual(try TakeCard.copy(take: take, toCard: card), copied)
    }

    func testSHA256IsTheStandardOne() throws {
        let file = root.appendingPathComponent("abc.txt")
        try Data("abc".utf8).write(to: file)
        XCTAssertEqual(try TakeCard.sha256(of: file),
                       "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
    }

    func testADifferentFileOnTheCardIsNeverOverwritten() throws {
        let take = try makeTake("ep-1")
        let target = card.appendingPathComponent("Jorah Takes/ep-1")
        try FileManager.default.createDirectory(at: target, withIntermediateDirectories: true)
        try Data([9, 9]).write(to: target.appendingPathComponent("ep-1.wav"))
        XCTAssertThrowsError(try TakeCard.copy(take: take, toCard: card)) { error in
            XCTAssertEqual(error as? TakeCard.CopyError, .conflict(take: "ep-1", file: "ep-1.wav"))
        }
        XCTAssertEqual(try Data(contentsOf: target.appendingPathComponent("ep-1.wav")), Data([9, 9]))
    }

    func testAFolderWithoutASidecarIsNotATake() throws {
        let folder = root.appendingPathComponent("loose")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try Data([1]).write(to: folder.appendingPathComponent("loose.wav"))
        XCTAssertFalse(TakeCard.isFinishedTake(folder))
        XCTAssertThrowsError(try TakeCard.copy(take: folder, toCard: card))
        // A sidecar that names a WAV that isn't there is not finished either.
        try FileManager.default.removeItem(at: folder.appendingPathComponent("loose.wav"))
        let sidecar = TakeSidecar(audioFile: "loose.wav", start: Date(), device: "mic", sampleRate: 48_000,
                                  take: "loose", lines: [])
        try sidecar.encoded().write(to: folder.appendingPathComponent("loose.json"))
        XCTAssertFalse(TakeCard.isFinishedTake(folder))
    }

    func testTheRecordListsTakesNotYetOnTheCard() throws {
        let one = try makeTake("ep-1")
        try makeTake("ep-2")
        try makeTake("ep-10")
        var record = CardCopyRecord()
        XCTAssertEqual(record.pending(in: root, recording: "ep-10").map(\.lastPathComponent), ["ep-1", "ep-2"])

        record.note(take: "ep-1", files: try TakeCard.copy(take: one, toCard: card))
        try record.save(to: root)
        let reloaded = CardCopyRecord.load(from: root)
        XCTAssertEqual(reloaded, record)
        XCTAssertEqual(reloaded.pending(in: root, recording: nil).map(\.lastPathComponent), ["ep-2", "ep-10"])

        // A take whose WAV changed after its copy is pending again.
        try Data([1, 2, 3, 4, 5]).write(to: one.appendingPathComponent("ep-1.wav"))
        XCTAssertEqual(reloaded.pending(in: root, recording: nil).map(\.lastPathComponent), ["ep-1", "ep-2", "ep-10"])
    }
}
