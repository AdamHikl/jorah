import XCTest
@testable import HUDCore

final class UsageTests: XCTestCase {
    private func row(_ agent: String, calls: Int = 0, low: Double? = 0, high: Double? = 0,
                     maxSessions: Int = 0, maxTokens: Int = 0, unknown: Int = 0) -> String {
        let lowText = low.map { "\($0)" } ?? "null"
        let highText = high.map { "\($0)" } ?? "null"
        return """
        {"agent":"\(agent)","kind":"main","api":{"tokens":{"input":100,"output":10,"cacheRead":0,"cacheWrite":0},\
        "usdLow":\(lowText),"usdHigh":\(highText),"priced":true,"calls":\(calls)},\
        "max":{"tokens":{"input":\(maxTokens),"output":0,"cacheRead":0,"cacheWrite":0},"sessions":\(maxSessions)},\
        "unknown":{"sessions":\(unknown)}}
        """
    }

    private func line(status: String = "ok", rows: [String], lastTurn: String = "null") -> String {
        let window = #"{"start":"2026-12-05","end":"2026-12-05","cache":"fresh","truncated":false,"agents":[\#(rows.joined(separator: ","))]}"#
        return #"USAGE: {"readAt":"2026-12-05T12:00:00+01:00","timeZone":"Europe/Prague","status":"\#(status)","reasons":["r1"],"today":\#(window),"week":\#(window),"lastTurn":\#(lastTurn),"priceAsOf":"2026-11-03","priceSource":"https://x"}"#
    }

    func testNoUsageLineIsUnknown() {
        let lines = ["FAILED: can't reach the PC over SSH", "LANE: unknown"]
        XCTAssertNil(UsageParsing.summary(in: lines))
        XCTAssertEqual(UsageParsing.freshness(of: nil, fetchedAt: Date()), .unknown("no usage read from the PC"))
    }

    func testBrokenJSONIsUnknown() {
        XCTAssertNil(UsageParsing.summary(in: ["USAGE: {not json"]))
    }

    func testPCUnknownStatusIsUnknown() {
        let s = UsageParsing.summary(in: [#"USAGE: {"readAt":"x","status":"unknown","reasons":["sessions.usage: exit 1"],"today":null,"week":null,"lastTurn":null,"priceAsOf":null}"#])
        XCTAssertNotNil(s)
        XCTAssertEqual(UsageParsing.freshness(of: s, fetchedAt: Date()), .unknown("sessions.usage: exit 1"))
    }

    func testGatewayStaleAndOldReadAreStale() {
        let s = UsageParsing.summary(in: [line(status: "stale", rows: [row("main")])])
        XCTAssertEqual(UsageParsing.freshness(of: s, fetchedAt: Date()), .stale("r1"))
        let fresh = UsageParsing.summary(in: [line(rows: [row("main")])])
        XCTAssertEqual(UsageParsing.freshness(of: fresh, fetchedAt: Date()), .ok)
        let old = Date().addingTimeInterval(-(UsageParsing.staleAfter + 60))
        guard case .stale = UsageParsing.freshness(of: fresh, fetchedAt: old) else {
            return XCTFail("an old read must be stale")
        }
    }

    func testMaxLaneIsOnPlanNeverDollars() {
        let s = UsageParsing.summary(in: [line(rows: [row("main", maxSessions: 2, maxTokens: 12_345)],
                                               lastTurn: #"{"ts":1,"agent":"main","lane":"max","model":"claude-opus-5-5","tokens":{"input":500,"output":0,"cacheRead":0,"cacheWrite":0},"grouped":false,"usdLow":null,"usdHigh":null}"#)])!
        let r = s.today!.agents[0]
        XCTAssertEqual(UsageParsing.maxFigure(r), .onPlan(tokens: 12_345))
        XCTAssertEqual(UsageParsing.apiFigure(r), .none)
        XCTAssertEqual(UsageParsing.text(UsageParsing.maxFigure(r)), "on plan · 12.3k tok")
        XCTAssertEqual(UsageParsing.turnFigure(s.lastTurn), .onPlan(tokens: 500))
        XCTAssertFalse(UsageParsing.text(UsageParsing.turnFigure(s.lastTurn)).contains("$"))
    }

    func testUnpricedRowIsUnknownNotZero() {
        let s = UsageParsing.summary(in: [line(rows: [row("deep", calls: 3, low: nil, high: nil), row("main", calls: 1, low: 1.5, high: 1.5)])])!
        let deep = s.today!.agents[0]
        XCTAssertEqual(UsageParsing.apiFigure(deep), .unknown)
        XCTAssertEqual(UsageParsing.text(.unknown), "unknown")
        XCTAssertEqual(UsageParsing.apiFigure(UsageParsing.total(s.today!)), .unknown)
    }

    func testPricedRowsAndRange() {
        let s = UsageParsing.summary(in: [line(rows: [row("main", calls: 1, low: 1.5, high: 1.5), row("background", calls: 2, low: 0.2, high: 0.9)])])!
        XCTAssertEqual(UsageParsing.apiFigure(s.today!.agents[0]), .dollars("≈ $1.50"))
        XCTAssertEqual(UsageParsing.apiFigure(s.today!.agents[1]), .dollars("$0.20 – $0.90"))
        XCTAssertEqual(UsageParsing.apiFigure(UsageParsing.total(s.today!)), .dollars("$1.70 – $2.40"))
        XCTAssertEqual(UsageParsing.dollars(low: 0.001, high: 0.001), "≈ < $0.01")
    }

    func testLastTurn() {
        XCTAssertEqual(UsageParsing.turnFigure(nil), .unknown)
        let api = #"{"ts":1,"agent":"main","lane":"api","model":"m","tokens":null,"grouped":false,"usdLow":0.0123,"usdHigh":0.0123}"#
        let s = UsageParsing.summary(in: [line(rows: [], lastTurn: api)])!
        XCTAssertEqual(UsageParsing.turnFigure(s.lastTurn), .dollars("≈ $0.01"))
        let grouped = api.replacingOccurrences(of: #""grouped":false"#, with: #""grouped":true"#)
        let g = UsageParsing.summary(in: [line(rows: [], lastTurn: grouped)])!
        XCTAssertEqual(UsageParsing.turnFigure(g.lastTurn), .unknown)
    }

    func testTokenFormatting() {
        XCTAssertEqual(UsageParsing.tokens(999), "999")
        XCTAssertEqual(UsageParsing.tokens(1234), "1.2k")
        XCTAssertEqual(UsageParsing.tokens(2_500_000), "2.5M")
    }
}
