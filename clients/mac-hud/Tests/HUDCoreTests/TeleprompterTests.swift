import XCTest
@testable import HUDCore

final class TeleprompterTests: XCTestCase {
    // MARK: Script

    func testScriptDropsBlankLinesAndNumbersFromOne() {
        let script = TeleprompterScript(text: "Hello.\r\n\n  Second line.  \n\n\nThird.")
        XCTAssertEqual(script.lines, ["Hello.", "Second line.", "Third."])
    }

    func testProjectNameFromTheFileName() {
        XCTAssertEqual(TeleprompterScript.projectName(fromFile: "OpenClaw Security.md"), "openclaw-security")
        XCTAssertEqual(TeleprompterScript.projectName(fromFile: "jorah_v2 (final).txt"), "jorah-v2-final")
        XCTAssertEqual(TeleprompterScript.projectName(fromFile: "čšř.txt"), "script")
    }

    // MARK: Scroll and line times

    /// The issue's first test: the sidecar's line times match a scripted scroll.
    func testLineTimesMatchAScriptedScroll() {
        var scroll = ScrollPosition(lineHeights: [100, 50, 200, 100], speed: 50)
        var log = LineLog()
        var t = 0.0
        log.show(line: scroll.currentLine, at: t)
        scroll.play()
        // 60 ticks a second for 10 s, as the view's timer does.
        for _ in 0..<600 {
            scroll.advance(by: 1.0 / 60)
            t += 1.0 / 60
            log.show(line: scroll.currentLine, at: t)
        }
        // Line 2 at 100 pt / 50 pt/s = 2 s, line 3 at 150/50 = 3 s, line 4 at 350/50 = 7 s.
        XCTAssertEqual(log.entries.map(\.line), [1, 2, 3, 4])
        let times = log.entries.map(\.t)
        XCTAssertEqual(times[0], 0)
        XCTAssertEqual(times[1], 2.0, accuracy: 1.0 / 60 + 0.001)
        XCTAssertEqual(times[2], 3.0, accuracy: 1.0 / 60 + 0.001)
        XCTAssertEqual(times[3], 7.0, accuracy: 1.0 / 60 + 0.001)
        // It stops at the last line.
        XCTAssertFalse(scroll.isPlaying)
        XCTAssertEqual(scroll.offset, 350)
    }

    func testPauseHoldsTheLineAndSteppingBackCountsItAgain() {
        var scroll = ScrollPosition(lineHeights: [100, 100, 100], speed: 100)
        var log = LineLog()
        log.show(line: scroll.currentLine, at: 0)
        scroll.play()
        scroll.advance(by: 1.5)              // line 2
        log.show(line: scroll.currentLine, at: 1.5)
        scroll.pause()
        scroll.advance(by: 5)                // paused: nothing moves
        XCTAssertEqual(scroll.currentLine, 2)
        scroll.stepBack()                    // to the top of line 1
        XCTAssertEqual(scroll.offset, 0)
        log.show(line: scroll.currentLine, at: 8)
        scroll.stepForward()
        log.show(line: scroll.currentLine, at: 9)
        XCTAssertEqual(log.entries, [.init(line: 1, t: 0), .init(line: 2, t: 1.5),
                                     .init(line: 1, t: 8), .init(line: 2, t: 9)])
        scroll.restart()
        XCTAssertEqual(scroll.currentLine, 1)
        XCTAssertFalse(scroll.isPlaying)
    }

    func testLineLogRoundsAndNeverGoesBackwards() {
        var log = LineLog()
        log.show(line: 1, at: -0.2)
        log.show(line: 1, at: 3)             // same line: not noted again
        log.show(line: 2, at: 1.23456)
        log.show(line: 3, at: 1.0)           // earlier than the last: held at the last time
        log.show(line: nil, at: 5)
        log.show(line: 0, at: 5)
        XCTAssertEqual(log.entries, [.init(line: 1, t: 0), .init(line: 2, t: 1.235), .init(line: 3, t: 1.235)])
    }

    func testSpeedIsClampedAndAnEmptyScriptNeverPlays() {
        var scroll = ScrollPosition(lineHeights: [], speed: 9999)
        XCTAssertEqual(scroll.speed, ScrollPosition.speedRange.upperBound)
        scroll.setSpeed(-3)
        XCTAssertEqual(scroll.speed, ScrollPosition.speedRange.lowerBound)
        scroll.play()
        XCTAssertFalse(scroll.isPlaying)
        XCTAssertNil(scroll.currentLine)
    }

    // MARK: Sidecar

    func testSidecarHasExactlyTheIntakeKeysAndAZonedStart() throws {
        let start = Date(timeIntervalSince1970: 1_795_860_000.25) // 2026-11-28T10:00:00.250Z
        let sidecar = TakeSidecar(audioFile: "openclaw-security-1.wav", start: start,
                                  timeZone: TimeZone(identifier: "Europe/Prague")!, device: "Shure MV7+",
                                  sampleRate: 48_000, take: "openclaw-security-1",
                                  lines: [.init(line: 1, t: 0), .init(line: 2, t: 4.8)])
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: sidecar.encoded()) as? [String: Any])
        XCTAssertEqual(Set(object.keys),
                       ["schema", "audio_file", "start_time", "device", "sample_rate", "take", "lines"])
        XCTAssertEqual(object["schema"] as? String, "jorah-hud/take-audio@1")
        XCTAssertEqual(object["audio_file"] as? String, "openclaw-security-1.wav")
        XCTAssertEqual(object["start_time"] as? String, "2026-11-28T11:00:00.250+01:00")
        XCTAssertEqual(object["sample_rate"] as? Int, 48_000)
        XCTAssertEqual(object["take"] as? String, "openclaw-security-1")
        let lines = try XCTUnwrap(object["lines"] as? [[String: Any]])
        XCTAssertEqual(lines.count, 2)
        XCTAssertEqual(lines[1]["line"] as? Int, 2)
        XCTAssertEqual(lines[1]["t"] as? Double, 4.8)
        XCTAssertEqual(Set(lines[0].keys), ["line", "t"])
    }

    func testSidecarInUTCEndsWithZ() {
        let s = TakeSidecar.timestamp(Date(timeIntervalSince1970: 0), timeZone: TimeZone(identifier: "UTC")!)
        XCTAssertEqual(s, "1970-01-01T00:00:00.000Z")
    }

    // MARK: Takes and mics

    func testTakeNumbersFollowTheFolder() {
        XCTAssertEqual(TakeNaming.nextNumber(project: "ep", existing: []), 1)
        XCTAssertEqual(TakeNaming.nextNumber(project: "ep", existing: ["ep-1", "ep-3", "ep-x", "epic-9", ".DS_Store"]), 4)
        XCTAssertEqual(TakeNaming.takeName(project: "ep", number: 4), "ep-4")
    }

    /// The issue's second test: a missing device stops the take, with no fallback to another mic.
    func testAMissingMicIsNeverSwappedForAnother() {
        let saved = MicChoice(id: "usb-1", name: "Shure MV7+")
        let builtIn = MicChoice(id: "builtin", name: "MacBook Pro Microphone")
        XCTAssertEqual(MicChoice.resolve(saved: saved, available: [builtIn]), .missing(name: "Shure MV7+"))
        XCTAssertEqual(MicChoice.resolve(saved: saved, available: []), .missing(name: "Shure MV7+"))
        XCTAssertEqual(MicChoice.resolve(saved: nil, available: [builtIn]), .notChosen)
        // Matched by ID: a renamed device is still the same one, a same-named other device is not.
        let renamed = MicChoice(id: "usb-1", name: "MV7+ (2)")
        XCTAssertEqual(MicChoice.resolve(saved: saved, available: [builtIn, renamed]), .found(renamed))
        let lookalike = MicChoice(id: "usb-2", name: "Shure MV7+")
        XCTAssertEqual(MicChoice.resolve(saved: saved, available: [lookalike]), .missing(name: "Shure MV7+"))
    }

    /// The issue's third test: the wake listener is off during a take and back on afterwards.
    func testWakeIsOffDuringATakeAndRestoredAfter() {
        var pause = WakePause()
        XCTAssertFalse(pause.begin(wakeWasOn: true))
        XCTAssertFalse(pause.begin(wakeWasOn: false))   // a second begin keeps the first state
        XCTAssertEqual(pause.end(), true)
        XCTAssertNil(pause.end())

        var off = WakePause()
        XCTAssertFalse(off.begin(wakeWasOn: false))
        XCTAssertEqual(off.end(), false)                 // it was off: it stays off
    }

    func testLevelMeterAndClipping() {
        var meter = LevelMeter()
        meter.measure([0, 0.5, -0.25])
        XCTAssertEqual(meter.peakDB, -6.02, accuracy: 0.01)
        XCTAssertFalse(meter.clipped)
        meter.measure([0.1, -1.0])
        XCTAssertTrue(meter.clipped)
        meter.measure([0])
        XCTAssertEqual(meter.peakDB, LevelMeter.floorDB)
        XCTAssertTrue(meter.clipped, "the warning stays until Adam clears it")
        meter.resetClip()
        XCTAssertFalse(meter.clipped)
    }

    // MARK: WAV

    private func tempURL() -> URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("jorah-take-\(UUID().uuidString).wav")
    }

    private func u32(_ data: Data, _ at: Int) -> Int {
        Int(data[at]) | Int(data[at + 1]) << 8 | Int(data[at + 2]) << 16 | Int(data[at + 3]) << 24
    }

    private func u16(_ data: Data, _ at: Int) -> Int { Int(data[at]) | Int(data[at + 1]) << 8 }

    func testWAVIs48kHz24BitWithSamplesInPlace() throws {
        let url = tempURL()
        defer { try? FileManager.default.removeItem(at: url) }
        let writer = try WAVWriter(url: url)
        try writer.append([0, 1, -1, 0.5, 2, .nan])
        try writer.close()
        let data = try Data(contentsOf: url)
        XCTAssertEqual(data.count, 44 + 6 * 3)
        XCTAssertEqual(String(decoding: data[0..<4], as: UTF8.self), "RIFF")
        XCTAssertEqual(u32(data, 4), 36 + 18)
        XCTAssertEqual(String(decoding: data[8..<16], as: UTF8.self), "WAVEfmt ")
        XCTAssertEqual(u16(data, 20), 1)          // PCM
        XCTAssertEqual(u16(data, 22), 1)          // mono
        XCTAssertEqual(u32(data, 24), 48_000)
        XCTAssertEqual(u32(data, 28), 48_000 * 3)
        XCTAssertEqual(u16(data, 32), 3)
        XCTAssertEqual(u16(data, 34), 24)
        XCTAssertEqual(String(decoding: data[36..<40], as: UTF8.self), "data")
        XCTAssertEqual(u32(data, 40), 18)
        XCTAssertEqual(Array(data[47..<50]), [0xFF, 0xFF, 0x7F])  // +1.0
        XCTAssertEqual(Array(data[50..<53]), [0x01, 0x00, 0x80])  // -1.0
        XCTAssertEqual(Array(data[56..<59]), [0xFF, 0xFF, 0x7F])  // 2.0 clamped
        XCTAssertEqual(Array(data[59..<62]), [0, 0, 0])           // NaN as silence
    }

    /// The issue's fourth test: a take stopped early (or a HUD that quits) still has a valid header.
    func testATakeStoppedEarlyStillHasAValidHeader() throws {
        let url = tempURL()
        defer { try? FileManager.default.removeItem(at: url) }
        let writer = try WAVWriter(url: url)
        try writer.append([Float](repeating: 0.1, count: 48_000 + 100))  // just over 1 s
        // Not closed yet: the header already counts the first full second and more.
        let midTake = try Data(contentsOf: url)
        XCTAssertEqual(u32(midTake, 40), (48_000 + 100) * 3)
        XCTAssertEqual(u32(midTake, 4), 36 + (48_000 + 100) * 3)
        try writer.append([Float](repeating: 0.1, count: 10))
        try writer.close()
        try writer.close()  // a second stop is harmless
        let done = try Data(contentsOf: url)
        XCTAssertEqual(u32(done, 40), (48_000 + 110) * 3)
        XCTAssertEqual(done.count, 44 + (48_000 + 110) * 3)
        XCTAssertEqual(writer.seconds, Double(48_110) / 48_000, accuracy: 1e-9)

        // Stopped before any sound arrived: an empty but valid WAV.
        let empty = tempURL()
        defer { try? FileManager.default.removeItem(at: empty) }
        try WAVWriter(url: empty).close()
        let header = try Data(contentsOf: empty)
        XCTAssertEqual(header.count, 44)
        XCTAssertEqual(u32(header, 40), 0)
    }
}
