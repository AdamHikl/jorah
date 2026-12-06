import UniformTypeIdentifiers
import XCTest
@testable import HUDCore

final class VoiceMemoTests: XCTestCase {
    private func memo(_ name: String = "Garage shelf.m4a", bytes: Int = 2048, seconds: Double? = 192) -> VoiceMemo {
        VoiceMemo(fileName: name, kind: VoiceMemoKind(fileName: name) ?? .m4a, data: Data(count: bytes), durationSeconds: seconds)
    }

    private func candidate(_ name: String, size: Int? = 2048) -> VoiceMemoCandidate<String> {
        VoiceMemoCandidate(name: name, kind: VoiceMemoKind(fileName: name), sizeBytes: size, source: name)
    }

    func testTheFiveMemoKindsAreKnownByExtensionInAnyCase() {
        XCTAssertEqual(VoiceMemoKind(fileName: "New Recording 3.m4a"), .m4a)
        XCTAssertEqual(VoiceMemoKind(fileName: "memo.CAF"), .caf)
        XCTAssertEqual(VoiceMemoKind(fileName: "memo.wav"), .wav)
        XCTAssertEqual(VoiceMemoKind(fileName: "memo.wave"), .wav)
        XCTAssertEqual(VoiceMemoKind(fileName: "memo.Mp3"), .mp3)
        XCTAssertEqual(VoiceMemoKind(fileName: "memo.opus"), .opus)
        for other in ["photo.jpg", "notes.txt", "song.aiff", "memo", "", ".m4a.zip"] {
            XCTAssertNil(VoiceMemoKind(fileName: other), other)
        }
        XCTAssertNil(VoiceMemoKind(fileName: nil))
    }

    func testEachKindDeclaresAnAudioMimeType() {
        XCTAssertEqual(VoiceMemoKind.m4a.mimeType, "audio/mp4")
        XCTAssertEqual(VoiceMemoKind.caf.mimeType, "audio/x-caf")
        XCTAssertEqual(VoiceMemoKind.wav.mimeType, "audio/wav")
        XCTAssertEqual(VoiceMemoKind.mp3.mimeType, "audio/mpeg")
        XCTAssertEqual(VoiceMemoKind.opus.mimeType, "audio/ogg")
        for kind in VoiceMemoKind.allCases { XCTAssertTrue(kind.mimeType.hasPrefix("audio/"), kind.rawValue) }
    }

    func testKindsAreKnownByUniformType() {
        XCTAssertEqual(VoiceMemoKind(type: .mpeg4Audio), .m4a)
        XCTAssertEqual(VoiceMemoKind(type: UTType("com.apple.m4a-audio")!), .m4a)
        XCTAssertEqual(VoiceMemoKind(type: .wav), .wav)
        XCTAssertEqual(VoiceMemoKind(type: .mp3), .mp3)
        XCTAssertEqual(VoiceMemoKind(type: UTType("com.apple.coreaudio-format")!), .caf)
        XCTAssertNil(VoiceMemoKind(type: .png))
        XCTAssertNil(VoiceMemoKind(type: .plainText))
        XCTAssertNil(VoiceMemoKind(type: .mpeg4Movie))
    }

    func testAudioGoesToTheTrayAndEverythingElseToThePictures() {
        let urls = ["a.m4a", "b.png", "c.aiff", "d.txt", "e.OPUS"].map { URL(fileURLWithPath: "/tmp/\($0)") }
        let split = VoiceMemoRules.split(urls)
        XCTAssertEqual(split.audio.map(\.lastPathComponent), ["a.m4a", "c.aiff", "e.OPUS"])
        XCTAssertEqual(split.others.map(\.lastPathComponent), ["b.png", "d.txt"])
    }

    func testCheckRefusesOtherAudioEmptyAndOversizedFiles() {
        XCTAssertNil(VoiceMemoRules.check(name: "a.m4a", kind: .m4a, sizeBytes: 1))
        XCTAssertNil(VoiceMemoRules.check(name: "a.m4a", kind: .m4a, sizeBytes: nil))
        XCTAssertNil(VoiceMemoRules.check(name: "a.m4a", kind: .m4a, sizeBytes: VoiceMemoRules.maxBytes))
        XCTAssertEqual(VoiceMemoRules.check(name: "s.aiff", kind: nil, sizeBytes: 10), .unsupported("s.aiff"))
        XCTAssertEqual(VoiceMemoRules.check(name: "a.m4a", kind: .m4a, sizeBytes: 0), .empty("a.m4a"))
        XCTAssertEqual(VoiceMemoRules.check(name: "a.wav", kind: .wav, sizeBytes: VoiceMemoRules.maxBytes + 1),
                       .tooLarge("a.wav", VoiceMemoRules.maxBytes + 1))
        XCTAssertLessThanOrEqual(VoiceMemoRules.maxBytes, 19_464_192, "one 25 MiB frame's decoded budget")
    }

    func testRefusalsReadPlainly() {
        XCTAssertEqual(VoiceMemoRefusal.unsupported("s.aiff").localizedDescription,
                       "s.aiff isn't a voice memo the HUD takes (m4a, caf, wav, mp3, opus)")
        XCTAssertEqual(VoiceMemoRefusal.tooLarge("long.wav", 40 * 1_048_576).localizedDescription,
                       "long.wav is 40.0 MB, over the 18 MB one message holds")
    }

    func testFileNamesAreMadeSafeAndKeepTheKindsExtension() {
        XCTAssertEqual(memo("Garage shelf, idea #2.m4a").fileName, "Garage-shelf-idea-2.m4a")
        XCTAssertEqual(VoiceMemoRules.safeFileName("Café notes.WAV", kind: .wav), "Cafe-notes.wav")
        XCTAssertEqual(VoiceMemoRules.safeFileName(nil, kind: .caf), "voice-memo.caf")
        XCTAssertEqual(VoiceMemoRules.safeFileName("???.mp3", kind: .mp3), "voice-memo.mp3")
    }

    func testDurationAndSizeText() {
        XCTAssertEqual(VoiceMemoRules.durationText(7), "0:07")
        XCTAssertEqual(VoiceMemoRules.durationText(191.6), "3:12")
        XCTAssertEqual(VoiceMemoRules.durationText(3723), "1:02:03")
        XCTAssertNil(VoiceMemoRules.durationText(nil))
        XCTAssertNil(VoiceMemoRules.durationText(.nan))
        XCTAssertEqual(VoiceMemoRules.sizeText(1_468_006), "1.4 MB")
        XCTAssertEqual(VoiceMemoRules.sizeText(300_000), "292 KB")
        XCTAssertEqual(VoiceMemoRules.sizeText(10), "1 KB")
        XCTAssertEqual(VoiceMemoRules.detail(memo(bytes: 1_468_006, seconds: 192)), "3:12 · 1.4 MB")
        XCTAssertEqual(VoiceMemoRules.detail(memo(bytes: 300_000, seconds: nil)), "292 KB")
    }

    func testAMemoOverFifteenMinutesGetsANoteNotARefusal() {
        XCTAssertNil(VoiceMemoRules.lengthNote(memo(seconds: 15 * 60)))
        XCTAssertNil(VoiceMemoRules.lengthNote(memo(seconds: nil)))
        XCTAssertEqual(VoiceMemoRules.lengthNote(memo("Long.m4a", seconds: 17 * 60 + 2)),
                       "Long.m4a is 17:02 long: the PC transcribes the first 15 minutes")

        var tray = VoiceMemoTray()
        XCTAssertEqual(tray.begin([candidate("Long.m4a")]).count, 1)
        tray.finish(.success(memo("Long.m4a", seconds: 17 * 60 + 2)))
        XCTAssertEqual(tray.memos.count, 1)
        XCTAssertEqual(tray.note, "Long.m4a is 17:02 long: the PC transcribes the first 15 minutes.")
    }

    func testTheTrayTakesOneMemoPerMessage() {
        var tray = VoiceMemoTray()
        XCTAssertFalse(tray.isShown)
        let taken = tray.begin([candidate("a.m4a"), candidate("b.m4a")])
        XCTAssertEqual(taken.map(\.source), ["a.m4a"])
        XCTAssertEqual(tray.reading, 1)
        XCTAssertTrue(tray.isShown)
        XCTAssertEqual(tray.note, "Attached 1 of 2: one voice memo per message.")
        tray.finish(.success(memo("a.m4a")))
        XCTAssertEqual(tray.reading, 0)
        XCTAssertEqual(tray.memos.map(\.fileName), ["a.m4a"])

        XCTAssertTrue(tray.begin([candidate("c.wav")]).isEmpty)
        XCTAssertEqual(tray.note, "One voice memo per message: send or remove the one attached first.")
        XCTAssertEqual(tray.memos.count, 1)
    }

    func testAMemoBeingReadHoldsItsPlace() {
        var tray = VoiceMemoTray()
        XCTAssertEqual(tray.begin([candidate("a.m4a")]).count, 1)
        XCTAssertTrue(tray.begin([candidate("b.m4a")]).isEmpty)
        tray.finish(.failure(.unreadable("a.m4a")))
        XCTAssertEqual(tray.reading, 0)
        XCTAssertTrue(tray.memos.isEmpty)
        XCTAssertEqual(tray.note, "One voice memo per message: send or remove the one attached first; a.m4a couldn't be read.")
        XCTAssertEqual(tray.begin([candidate("b.m4a")]).count, 1)
    }

    func testRefusedFilesDontTakeTheSlot() {
        var tray = VoiceMemoTray()
        let taken = tray.begin([candidate("song.aiff"), candidate("big.wav", size: VoiceMemoRules.maxBytes + 1),
                                candidate("empty.m4a", size: 0), candidate("ok.mp3")])
        XCTAssertEqual(taken.map(\.source), ["ok.mp3"])
        XCTAssertEqual(tray.note, """
            Song.aiff isn't a voice memo the HUD takes (m4a, caf, wav, mp3, opus); \
            big.wav is 18.0 MB, over the 18 MB one message holds; empty.m4a is empty.
            """)
    }

    func testASizeLearnedOnlyAfterReadingIsStillChecked() {
        var tray = VoiceMemoTray()
        XCTAssertEqual(tray.begin([candidate("dragged.m4a", size: nil)]).count, 1)
        tray.finish(.success(memo("dragged.m4a", bytes: VoiceMemoRules.maxBytes + 1)))
        XCTAssertTrue(tray.memos.isEmpty)
        XCTAssertEqual(tray.reading, 0)
        XCTAssertEqual(tray.note, "Dragged.m4a is 18.0 MB, over the 18 MB one message holds.")
    }

    func testRemovingTheMemoClearsTheRowAndEachBatchReplacesTheNote() {
        var tray = VoiceMemoTray()
        _ = tray.begin([candidate("a.m4a"), candidate("b.m4a")])
        tray.finish(.success(memo("a.m4a", seconds: 20 * 60)))
        XCTAssertNotNil(tray.note)
        let id = tray.memos[0].id
        tray.remove(id: "not-there")
        XCTAssertEqual(tray.memos.count, 1)
        tray.remove(id: id)
        XCTAssertTrue(tray.memos.isEmpty)
        XCTAssertNil(tray.note)
        XCTAssertFalse(tray.isShown)

        _ = tray.begin([candidate("x.txt")])
        XCTAssertNotNil(tray.note)
        XCTAssertEqual(tray.begin([candidate("ok.m4a")]).count, 1)
        XCTAssertNil(tray.note)
    }

    func testTakeEmptiesTheTrayAndGiveBackRestoresIt() {
        var tray = VoiceMemoTray()
        XCTAssertTrue(tray.take().isEmpty)
        _ = tray.begin([candidate("a.m4a"), candidate("b.m4a")])
        tray.finish(.success(memo("a.m4a")))
        let sent = tray.take()
        XCTAssertEqual(sent.map(\.fileName), ["a.m4a"])
        XCTAssertTrue(tray.memos.isEmpty)
        XCTAssertNil(tray.note)
        XCTAssertFalse(tray.isShown)

        tray.giveBack(sent)
        XCTAssertEqual(tray.memos, sent)
        tray.giveBack(sent)
        XCTAssertEqual(tray.memos, sent, "giving back twice doesn't double it")

        var busy = VoiceMemoTray()
        _ = busy.begin([candidate("new.m4a")])
        busy.finish(.success(memo("new.m4a")))
        busy.giveBack(sent)
        XCTAssertEqual(busy.memos.map(\.fileName), ["new.m4a"], "a memo attached after the send stays, like pictures")

        var reading = VoiceMemoTray()
        _ = reading.begin([candidate("slow.m4a")])
        reading.giveBack(sent)
        XCTAssertTrue(reading.memos.isEmpty, "a memo still being read keeps its slot")
    }

    func testAMemoKeepsItsBytesAndDeclaresItsMimeType() {
        let data = Data([0x00, 0x00, 0x00, 0x20, 0x66, 0x74, 0x79, 0x70])
        let memo = VoiceMemo(id: "m1", fileName: "New Recording.m4a", kind: .m4a, data: data, durationSeconds: 3)
        XCTAssertEqual(memo.id, "m1")
        XCTAssertEqual(memo.data, data)
        XCTAssertEqual(memo.sizeBytes, 8)
        XCTAssertEqual(memo.mimeType, "audio/mp4")
        XCTAssertEqual(memo.fileName, "New-Recording.m4a")
    }
}
