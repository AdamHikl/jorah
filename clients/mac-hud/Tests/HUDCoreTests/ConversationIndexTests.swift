import XCTest
@testable import HUDCore

final class ConversationIndexTests: XCTestCase {
    private let key = "agent:main:main"
    private let sid = "sess-1"

    private func line(_ id: String, user: Bool = true, _ text: String = "hello", at seconds: Double) -> SeenLine {
        SeenLine(transcriptId: id, isUser: user, text: text, at: Date(timeIntervalSince1970: seconds))
    }

    private var utc: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }

    func testTranscriptIdFromLineIds() {
        XCTAssertEqual(ConversationIndex.transcriptId(fromLineId: "a1b2-c3-h12"), "a1b2-c3")
        XCTAssertEqual(ConversationIndex.transcriptId(fromLineId: "msg-rh0"), "msg")
        XCTAssertNil(ConversationIndex.transcriptId(fromLineId: "h3"))
        XCTAssertNil(ConversationIndex.transcriptId(fromLineId: "run-42"))
        XCTAssertNil(ConversationIndex.transcriptId(fromLineId: "6F1C2E4A-0000-4000-8000-1234567890AB"))
    }

    func testTitleIsFirstLineShortened() {
        XCTAssertEqual(ConversationIndex.title(from: "\n  Plan   the video \nsecond line"), "Plan the video")
        let long = String(repeating: "word ", count: 30)
        let title = ConversationIndex.title(from: long)
        XCTAssertLessThanOrEqual(title.count, ConversationIndex.titleLength)
        XCTAssertTrue(title.hasSuffix("…"))
    }

    func testRecordCreatesEntryWithTitleAndTimes() {
        var index = ConversationIndex()
        let id = index.record(sessionKey: key, sessionId: sid, lines: [
            line("m1", "/new", at: 100),
            line("m2", "Book the dentist", at: 110),
            line("m3", user: false, "Done", at: 120),
        ])
        XCTAssertEqual(id, "m1")
        let entry = index.entry("m1")!
        XCTAssertEqual(entry.title, "Book the dentist")
        XCTAssertEqual(entry.startedAt, Date(timeIntervalSince1970: 100))
        XCTAssertEqual(entry.lastAt, Date(timeIntervalSince1970: 120))
        XCTAssertEqual(entry.anchorId, "m3")
    }

    func testLinesWithoutTranscriptIdsRecordNothing() {
        var index = ConversationIndex()
        XCTAssertNil(index.record(sessionKey: key, sessionId: sid, lines: []))
        XCTAssertTrue(index.entries.isEmpty)
    }

    func testOverlappingReloadMergesIntoSameEntry() {
        var index = ConversationIndex()
        index.record(sessionKey: key, sessionId: sid, lines: [line("m1", "First", at: 100), line("m2", user: false, at: 110)])
        // A later window of 40 that still shares m2.
        let id = index.record(sessionKey: key, sessionId: sid, lines: [line("m2", user: false, at: 110), line("m3", "More", at: 200)])
        XCTAssertEqual(id, "m1")
        XCTAssertEqual(index.entries.count, 1)
        XCTAssertEqual(index.entry("m1")?.title, "First")
        XCTAssertEqual(index.entry("m1")?.anchorId, "m3")
    }

    func testAfterResetANewEntryStarts() {
        var index = ConversationIndex()
        index.record(sessionKey: key, sessionId: sid, lines: [line("m1", "Old topic", at: 100)])
        let id = index.record(sessionKey: key, sessionId: sid, lines: [line("n1", "New topic", at: 500)])
        XCTAssertEqual(id, "n1")
        XCTAssertEqual(index.entries.count, 2)
    }

    func testEarlierUserLineReplacesTitle() {
        var index = ConversationIndex()
        index.record(sessionKey: key, sessionId: sid, lines: [line("m5", "Later question", at: 500)])
        index.record(sessionKey: key, sessionId: sid, lines: [line("m1", "Opening question", at: 100), line("m5", "Later question", at: 500)])
        XCTAssertEqual(index.entries.count, 1)
        XCTAssertEqual(index.entries[0].title, "Opening question")
        XCTAssertEqual(index.entries[0].startedAt, Date(timeIntervalSince1970: 100))
    }

    func testIdsAreCapped() {
        var index = ConversationIndex()
        let lines = (0..<200).map { line("m\($0)", at: Double($0)) }
        index.record(sessionKey: key, sessionId: sid, lines: lines)
        let ids = index.entries[0].messageIds
        XCTAssertEqual(ids.count, ConversationIndex.maxIds)
        XCTAssertEqual(ids.first, "m0")
        XCTAssertEqual(ids.last, "m199")
    }

    func testPruneKeepsPinnedAndNewest() {
        var index = ConversationIndex()
        index.record(sessionKey: key, sessionId: sid, lines: [line("old", "Oldest", at: 0)])
        index.setPinned("old", true)
        for i in 1...(ConversationIndex.maxEntries + 5) {
            index.record(sessionKey: key, sessionId: sid, lines: [line("c\(i)", at: Double(i * 10))])
        }
        XCTAssertEqual(index.entries.count, ConversationIndex.maxEntries)
        XCTAssertNotNil(index.entry("old"))
        XCTAssertNil(index.entry("c1"))
        XCTAssertNotNil(index.entry("c\(ConversationIndex.maxEntries + 5)"))
    }

    func testRenamePinRemove() {
        var index = ConversationIndex()
        index.record(sessionKey: key, sessionId: sid, lines: [line("m1", "Auto", at: 0)])
        index.rename("m1", to: "  Mine ")
        XCTAssertEqual(index.entry("m1")?.displayTitle, "Mine")
        index.rename("m1", to: "  ")
        XCTAssertEqual(index.entry("m1")?.displayTitle, "Auto")
        index.setPinned("m1", true)
        XCTAssertEqual(index.entry("m1")?.pinned, true)
        index.remove("m1")
        XCTAssertTrue(index.entries.isEmpty)
    }

    func testSectionsGroupAndExcludeCurrent() {
        let now = Date(timeIntervalSince1970: 10 * 86400 + 12 * 3600) // day 10, noon UTC
        var index = ConversationIndex()
        index.record(sessionKey: key, sessionId: sid, lines: [line("today", "Today one", at: 10 * 86400 + 3600)])
        index.record(sessionKey: key, sessionId: sid, lines: [line("yday", "Yesterday one", at: 9 * 86400 + 3600)])
        index.record(sessionKey: key, sessionId: sid, lines: [line("week", "Week one", at: 5 * 86400)])
        index.record(sessionKey: key, sessionId: sid, lines: [line("old", "Old one", at: 1 * 86400)])
        index.record(sessionKey: key, sessionId: sid, lines: [line("pin", "Pinned one", at: 0)])
        index.record(sessionKey: key, sessionId: sid, lines: [line("cur", "Current", at: 10 * 86400 + 7200)])
        index.setPinned("pin", true)
        let sections = index.sections(now: now, calendar: utc, excluding: "cur")
        XCTAssertEqual(sections.map(\.title), ["Pinned", "Today", "Yesterday", "Previous 7 days", "Older"])
        XCTAssertEqual(sections.flatMap { $0.entries.map(\.id) }, ["pin", "today", "yday", "week", "old"])
    }

    func testSearchMatchesEveryWordIgnoringCaseAndAccents() {
        var index = ConversationIndex()
        index.record(sessionKey: key, sessionId: sid, lines: [line("a", "Café menu for Friday", at: 0)])
        index.record(sessionKey: key, sessionId: sid, lines: [line("b", "Dentist", at: 10)])
        let now = Date(timeIntervalSince1970: 100)
        XCTAssertEqual(index.sections(now: now, calendar: utc, search: "cafe FRIDAY").flatMap { $0.entries.map(\.id) }, ["a"])
        XCTAssertTrue(index.sections(now: now, calendar: utc, search: "zzz").isEmpty)
    }

    func testContinueDraftNamesTheAnchor() {
        var index = ConversationIndex()
        index.record(sessionKey: key, sessionId: sid, lines: [line("m1", "Trip plan", at: 0), line("m2", user: false, at: 86400)])
        let draft = ConversationIndex.continueDraft(for: index.entries[0], calendar: utc)
        XCTAssertTrue(draft.contains("\"Trip plan\" from 1970-01-02"))
        XCTAssertTrue(draft.contains("sessionId sess-1, messageId m2"))
    }

    func testCodableRoundTrip() throws {
        var index = ConversationIndex()
        index.record(sessionKey: key, sessionId: sid, lines: [line("m1", "Saved", at: 0)])
        let data = try JSONEncoder().encode(index)
        XCTAssertEqual(try JSONDecoder().decode(ConversationIndex.self, from: data), index)
    }

    func testUnreadAndStatus() {
        let seen = Date(timeIntervalSince1970: 100)
        XCTAssertFalse(UnreadRules.isUnread(updatedAt: seen.addingTimeInterval(0.5), lastSeen: seen))
        XCTAssertTrue(UnreadRules.isUnread(updatedAt: seen.addingTimeInterval(5), lastSeen: seen))
        XCTAssertFalse(UnreadRules.isUnread(updatedAt: nil, lastSeen: seen))
        XCTAssertFalse(UnreadRules.isUnread(updatedAt: seen, lastSeen: nil))
        XCTAssertEqual(ConversationStatus.resolve(running: true, cardsWaiting: true, unread: true), .waitingForCard)
        XCTAssertEqual(ConversationStatus.resolve(running: true, cardsWaiting: false, unread: true), .running)
        XCTAssertEqual(ConversationStatus.resolve(running: false, cardsWaiting: false, unread: true), .unread)
        XCTAssertEqual(ConversationStatus.resolve(running: false, cardsWaiting: false, unread: false), .idle)
    }
}
