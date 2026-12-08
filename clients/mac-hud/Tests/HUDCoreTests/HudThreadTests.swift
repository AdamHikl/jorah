import XCTest
@testable import HUDCore

final class HudThreadTests: XCTestCase {
    private let uuid = UUID(uuidString: "3F2504E0-4F89-41D3-9A0C-0305E82C3301")!
    private let good = "agent:main:hud:3f2504e0-4f89-41d3-9a0c-0305e82c3301"

    // MARK: Keys

    func testMakeKeyIsLowercaseUUIDUnderMain() {
        XCTAssertEqual(HudThreadRules.makeKey(uuid), good)
        XCTAssertTrue(HudThreadRules.isThreadKey(good))
        let fresh = HudThreadRules.makeKey()
        XCTAssertTrue(HudThreadRules.isThreadKey(fresh))
        XCTAssertEqual(fresh, fresh.lowercased())
        XCTAssertNotEqual(fresh, HudThreadRules.makeKey())
    }

    func testRejectsEverythingElse() {
        let bad: [String?] = [
            nil, "", "agent:main:main",
            "agent:main:hud:3F2504E0-4F89-41D3-9A0C-0305E82C3301",          // upper case
            good + ":subagent:abc",                                          // child of a thread
            good + "x", " " + good, good + "\n",                             // suffix, padding
            "agent:main:dashboard:3f2504e0-4f89-41d3-9a0c-0305e82c3301",     // dashboard chat
            "agent:other:hud:3f2504e0-4f89-41d3-9a0c-0305e82c3301",          // other agent
            "agent:main:hud:3f2504e04f8941d39a0c0305e82c3301",               // no dashes
            "agent:main:hud:", "agent:main:hud:main",
            "x" + good,
        ]
        for key in bad {
            XCTAssertFalse(HudThreadRules.isThreadKey(key), "\(String(describing: key)) must not be a thread")
        }
    }

    func testParams() {
        let create = HudThreadRules.createParams(key: good)
        XCTAssertEqual(create["key"] as? String, good)
        XCTAssertEqual(create["agentId"] as? String, "main")
        XCTAssertEqual(create["label"] as? String, "HUD thread 3f2504e0")
        let patch = HudThreadRules.sandboxOffParams(key: good)
        XCTAssertEqual(patch["key"] as? String, good)
        XCTAssertEqual(patch["sandboxMode"] as? String, "off")
        XCTAssertTrue(patch["expectedSandboxMode"] is NSNull)
        XCTAssertEqual(patch.count, 3)
    }

    func testSandboxOffConfirmation() {
        XCTAssertTrue(HudThreadRules.sandboxOffConfirmed(["ok": true]))
        XCTAssertTrue(HudThreadRules.sandboxOffConfirmed(["ok": true, "entry": ["sandboxMode": "off"]]))
        XCTAssertFalse(HudThreadRules.sandboxOffConfirmed(["ok": true, "entry": ["sandboxMode": "non-main"]]))
        XCTAssertFalse(HudThreadRules.sandboxOffConfirmed(["ok": false]))
        XCTAssertFalse(HudThreadRules.sandboxOffConfirmed([:] as [String: Any]))
        XCTAssertFalse(HudThreadRules.sandboxOffConfirmed(nil))
    }

    func testTitles() {
        XCTAssertEqual(HudThreadRules.title(firstLine: "  plan the trip\nmore", gatewayTitle: "x", key: good), "plan the trip")
        XCTAssertEqual(HudThreadRules.title(firstLine: nil, gatewayTitle: "Trip ideas", key: good), "Trip ideas")
        XCTAssertEqual(HudThreadRules.title(firstLine: nil, gatewayTitle: "HUD thread 3f2504e0", key: good), "New conversation")
        XCTAssertEqual(HudThreadRules.title(firstLine: " ", gatewayTitle: good, key: good), "New conversation")
        XCTAssertEqual(HudThreadRules.title(firstLine: nil, gatewayTitle: nil, key: good), "New conversation")
    }

    // MARK: The "+" flow

    private struct Boom: LocalizedError { var errorDescription: String? { "boom" } }

    @MainActor
    private func run(_ replies: [String: Result<Any?, Error>], key: String? = nil)
        async -> (Result<String, HudThreadRules.Failure>, [String]) {
        var calls: [String] = []
        let expected = key ?? good
        let outcome = await HudThreadRules.create(key: expected) { method, params in
            calls.append(method)
            XCTAssertEqual(params["key"] as? String, expected)
            return try (replies[method] ?? .success(["ok": true])).get()
        }
        return (outcome, calls)
    }

    @MainActor
    func testPlusCreatesThenTurnsSandboxOffAndNeverResets() async {
        let (outcome, calls) = await run([:])
        XCTAssertEqual(outcome, .success(good))
        XCTAssertEqual(calls, ["sessions.create", "sessions.patch"])
        XCTAssertFalse(calls.contains("sessions.reset"))
    }

    @MainActor
    func testCreateFailureStopsBeforePatch() async {
        let (outcome, calls) = await run(["sessions.create": .failure(Boom())])
        XCTAssertEqual(calls, ["sessions.create"])
        guard case .failure(let failure) = outcome else { return XCTFail("must fail") }
        XCTAssertEqual(failure.step, .create)
        XCTAssertTrue(failure.message.contains("boom"))
    }

    @MainActor
    func testSandboxFailureDeletesTheEmptyThreadAndFails() async {
        let (outcome, calls) = await run(["sessions.patch": .failure(Boom())])
        XCTAssertEqual(calls, ["sessions.create", "sessions.patch", "sessions.delete"])
        guard case .failure(let failure) = outcome else { return XCTFail("must fail") }
        XCTAssertEqual(failure.step, .sandboxOff)
        XCTAssertTrue(failure.message.contains("sandbox"))
        XCTAssertFalse(failure.message.contains("may still be listed"))
    }

    @MainActor
    func testUnconfirmedPatchIsAFailureAndAFailedDeleteIsSaid() async {
        let (outcome, calls) = await run([
            "sessions.patch": .success(["ok": true, "entry": ["sandboxMode": "all"]]),
            "sessions.delete": .failure(Boom()),
        ])
        XCTAssertEqual(calls, ["sessions.create", "sessions.patch", "sessions.delete"])
        guard case .failure(let failure) = outcome else { return XCTFail("must fail") }
        XCTAssertTrue(failure.message.contains("did not confirm"))
        XCTAssertTrue(failure.message.contains("may still be listed"))
    }

    @MainActor
    func testBadKeySendsNothing() async {
        let (outcome, calls) = await run([:], key: "agent:main:main")
        XCTAssertTrue(calls.isEmpty)
        guard case .failure = outcome else { return XCTFail("must fail") }
    }

    // MARK: Sidebar order and classification

    func testOrderedKeepsOnlyThreadsNewestFirst() {
        let t1 = HudThreadRules.makeKey(UUID(uuidString: "00000000-0000-4000-8000-000000000001")!)
        let t2 = HudThreadRules.makeKey(UUID(uuidString: "00000000-0000-4000-8000-000000000002")!)
        let t3 = HudThreadRules.makeKey(UUID(uuidString: "00000000-0000-4000-8000-000000000003")!)
        let now = Date()
        let rows: [HudThreadRules.Row] = [
            .init(key: "agent:main:main", updatedAt: now),
            .init(key: "agent:main:dashboard:abc", updatedAt: now),
            .init(key: t1 + ":subagent:x", updatedAt: now),
            .init(key: "agent:main:room:wiki", updatedAt: now),
            .init(key: t1, updatedAt: now.addingTimeInterval(-300)),
            .init(key: t2, updatedAt: now.addingTimeInterval(-60)),
            .init(key: t1, updatedAt: now.addingTimeInterval(-30)),  // same thread from the roster, newer
        ]
        XCTAssertEqual(HudThreadRules.ordered(rows), [t1, t2])
        // A thread just made, not listed yet, comes first.
        XCTAssertEqual(HudThreadRules.ordered(rows, createdAt: [t3: now, "agent:main:main": now]), [t3, t1, t2])
        XCTAssertEqual(HudThreadRules.ordered([]), [])
    }
}
