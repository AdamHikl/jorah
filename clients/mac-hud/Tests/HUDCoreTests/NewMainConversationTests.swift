import XCTest
@testable import HUDCore

final class NewMainConversationTests: XCTestCase {
    func testResetParamsAreSlashNewOnMain() {
        XCTAssertEqual(
            NewMainConversationRules.resetParams(mainSessionKey: "agent:main:main", expectedSessionId: " sess-1 "),
            ["key": "agent:main:main", "reason": "new", "expectedSessionId": "sess-1"]
        )
        for blank in [nil, "", "  "] {
            XCTAssertEqual(
                NewMainConversationRules.resetParams(mainSessionKey: "agent:main:main", expectedSessionId: blank),
                ["key": "agent:main:main", "reason": "new"]
            )
        }
    }

    func testIdleMainResetsWithoutAsking() {
        let activity = NewMainConversationRules.mainActivity(
            history: ["sessionId": "s1", "messages": [], "sessionInfo": ["hasActiveRun": false]],
            subagents: ["sessions": [
                ["key": "agent:main:subagent:a", "status": "done"],
                ["key": "agent:main:subagent:b", "hasActiveRun": false],
            ]]
        )
        XCTAssertEqual(activity, .init(hasActiveRun: false, runningSubagents: 0))
        XCTAssertFalse(activity.needsConfirmation)
        XCTAssertNil(activity.confirmationMessage)
    }

    func testActiveRunAsksFirst() {
        let bySessionInfo = NewMainConversationRules.mainActivity(
            history: ["sessionInfo": ["hasActiveRun": true]], subagents: ["sessions": []])
        XCTAssertTrue(bySessionInfo.hasActiveRun)
        XCTAssertEqual(
            bySessionInfo.confirmationMessage,
            "Jorah is still answering in Main. A new conversation stops that work and cancels unfinished sub-agents, as /new does."
        )

        let byInFlightRun = NewMainConversationRules.mainActivity(
            history: ["inFlightRun": ["runId": "run-1", "text": "…"]], subagents: [])
        XCTAssertTrue(byInFlightRun.needsConfirmation)
    }

    func testRunningSubagentsAskFirst() {
        let one = NewMainConversationRules.mainActivity(
            history: ["sessionInfo": ["hasActiveRun": false]],
            subagents: ["sessions": [
                ["key": "a", "status": "running"],
                ["key": "b", "status": "done", "hasActiveRun": true],
            ]]
        )
        XCTAssertEqual(one.runningSubagents, 1)
        XCTAssertEqual(
            one.confirmationMessage,
            "1 sub-agent is still running. A new conversation stops that work and cancels unfinished sub-agents, as /new does."
        )

        let both = NewMainConversationRules.mainActivity(
            history: ["sessionInfo": ["hasActiveRun": true]],
            subagents: [["key": "a", "status": "queued"], ["key": "b", "hasActiveRun": true]]
        )
        XCTAssertEqual(both.runningSubagents, 2)
        XCTAssertEqual(
            both.confirmationMessage,
            "Jorah is still answering in Main and 2 sub-agents are still running. A new conversation stops that work and cancels unfinished sub-agents, as /new does."
        )
    }

    func testUnknownStateAsksRatherThanGuessingIdle() {
        let noHistory = NewMainConversationRules.mainActivity(history: nil, subagents: ["sessions": []])
        XCTAssertTrue(noHistory.unknown)
        XCTAssertEqual(
            noHistory.confirmationMessage,
            "The HUD could not check whether Main is busy. A new conversation stops that work and cancels unfinished sub-agents, as /new does."
        )

        let noSubagents = NewMainConversationRules.mainActivity(
            history: ["sessionInfo": ["hasActiveRun": false]], subagents: nil)
        XCTAssertTrue(noSubagents.needsConfirmation)
    }

    func testSessionIdForTheGuard() {
        XCTAssertEqual(NewMainConversationRules.sessionId(fromHistory: ["sessionId": "s1"]), "s1")
        XCTAssertEqual(NewMainConversationRules.sessionId(fromHistory: ["sessionInfo": ["sessionId": "s2"]]), "s2")
        XCTAssertNil(NewMainConversationRules.sessionId(fromHistory: ["sessionId": "  "]))
        XCTAssertNil(NewMainConversationRules.sessionId(fromHistory: nil))
    }

    func testResetReplyAndSessionChangedError() {
        XCTAssertTrue(NewMainConversationRules.resetSucceeded(
            ["ok": true, "key": "agent:main:main", "entry": ["sessionId": "new"]]))
        XCTAssertFalse(NewMainConversationRules.resetSucceeded(["ok": false]))
        XCTAssertFalse(NewMainConversationRules.resetSucceeded(["key": "agent:main:main"]))
        XCTAssertFalse(NewMainConversationRules.resetSucceeded(nil))

        XCTAssertTrue(NewMainConversationRules.isSessionChanged(details: ["reason": "session-changed"]))
        XCTAssertFalse(NewMainConversationRules.isSessionChanged(details: ["reason": "other"]))
        XCTAssertFalse(NewMainConversationRules.isSessionChanged(details: nil))
    }

    func testButtonSaysItStartsANewMainConversation() {
        XCTAssertTrue(NewMainConversationRules.buttonHelp.contains("new Main conversation"))
        XCTAssertTrue(NewMainConversationRules.buttonHelp.contains("/new"))
        XCTAssertTrue(NewMainConversationRules.buttonHelp.contains("Telegram"))
    }
}
