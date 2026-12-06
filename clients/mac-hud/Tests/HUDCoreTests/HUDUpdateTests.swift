import XCTest
@testable import HUDCore

final class HUDUpdateTests: XCTestCase {
    private let commit = String(repeating: "a", count: 40)
    private let base = String(repeating: "b", count: 40)
    private let sha = String(repeating: "c", count: 64)
    private let team = "ABCDE12345"

    private func json(_ overrides: [String: Any] = [:], protected: [String: Any]? = nil) -> Data {
        var object: [String: Any] = [
            "schema": 1, "runId": "hud-20261206-1", "commit": commit, "subject": "HUD: tidy the top bar",
            "baseCommit": base, "onMain": true, "executableSha256": sha,
            "filesChanged": ["clients/mac-hud/Sources/JorahHUD/Views/HUDView.swift"],
            "protected": protected ?? ["touched": [], "flagged": [], "signedOff": false],
            "stagedAt": "2026-12-06T10:00:00Z",
        ]
        for (key, value) in overrides { object[key] = value }
        return try! JSONSerialization.data(withJSONObject: object)
    }

    private func goodChecks() -> UpdateChecks {
        UpdateChecks(bundleIdentifier: "dev.jorah.hud", signatureValid: true, signerTeamID: team,
                     trustedTeamID: team, executableSha256: sha, bundleCommit: commit, installedCommit: base)
    }

    func testParsesAGoodManifest() throws {
        let manifest = try HUDUpdate.parseManifest(json())
        XCTAssertEqual(manifest.commit, commit)
        XCTAssertEqual(manifest.filesChanged.count, 1)
        XCTAssertFalse(manifest.touchesProtected)
    }

    func testRejectsBadFields() {
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["schema": 2])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["schema": true])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["commit": "abc"])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["commit": commit.uppercased()])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["baseCommit": "x"])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["executableSha256": "00"])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["runId": "../etc"])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["runId": ".hidden"])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["onMain": 1])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["subject": "line\nbreak"])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["stagedAt": "yesterday"])))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(Data("[]".utf8)))
        XCTAssertThrowsError(try HUDUpdate.parseManifest(Data(repeating: 0x20, count: HUDUpdate.maxManifestBytes + 1)))
    }

    func testRequiresMain() {
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(["onMain": false]))) { error in
            XCTAssertEqual(error as? UpdateManifestError, .notOnMain)
        }
    }

    func testProtectedNeedsSignOff() throws {
        XCTAssertThrowsError(try HUDUpdate.parseManifest(
            json(protected: ["touched": ["clients/mac-hud/Info.plist"], "flagged": [], "signedOff": false]))) { error in
            XCTAssertEqual(error as? UpdateManifestError, .protectedNotSignedOff)
        }
        XCTAssertThrowsError(try HUDUpdate.parseManifest(
            json(protected: ["touched": [], "flagged": ["Process in X.swift"], "signedOff": false])))
        let signed = try HUDUpdate.parseManifest(
            json(protected: ["touched": ["clients/mac-hud/Info.plist"], "flagged": [], "signedOff": true]))
        XCTAssertEqual(HUDUpdate.protectedLine(signed), "Touches protected files: yes, signed off by Adam")
        XCTAssertThrowsError(try HUDUpdate.parseManifest(json(protected: ["touched": [], "flagged": []])))
    }

    func testCardIsInstallableOnlyWhenEveryCheckPasses() throws {
        let manifest = try HUDUpdate.parseManifest(json())
        let card = HUDUpdate.card(manifest: manifest, checks: goodChecks())
        XCTAssertTrue(card.installable, "\(card.blockers)")
        XCTAssertEqual(card.shortCommit, "aaaaaaaa")
        XCTAssertEqual(card.filesChangedCount, 1)
        XCTAssertEqual(card.protectedLine, "Touches protected files: no")

        var checks = goodChecks()
        checks.trustedTeamID = nil
        let untrusted = HUDUpdate.card(manifest: manifest, checks: checks)
        XCTAssertFalse(untrusted.installable)
        XCTAssertTrue(untrusted.blockers[0].hasPrefix("Stager not trusted yet"))

        let breakers: [(inout UpdateChecks) -> Void] = [
            { $0.bundleIdentifier = "dev.jorah.other" },
            { $0.signatureValid = false },
            { $0.signerTeamID = "ZZZZZ99999" },
            { $0.signerTeamID = nil },
            { $0.executableSha256 = String(repeating: "d", count: 64) },
            { $0.bundleCommit = String(repeating: "e", count: 40) },
            { $0.installedCommit = String(repeating: "f", count: 40) },
            { $0.hasOddFiles = true },
            { $0.trustedTeamID = "not a team\" or 1" },
        ]
        for breaker in breakers {
            var broken = goodChecks()
            breaker(&broken)
            XCTAssertFalse(HUDUpdate.card(manifest: manifest, checks: broken).installable, "\(broken)")
        }
    }

    func testSelectsNewestOtherCommit() throws {
        let older = try HUDUpdate.parseManifest(json(["runId": "r1", "stagedAt": "2026-12-06T09:00:00Z"]))
        let newer = try HUDUpdate.parseManifest(json(["runId": "r2", "commit": String(repeating: "1", count: 40),
                                                      "stagedAt": "2026-12-06T11:00:00.500Z"]))
        let installed = try HUDUpdate.parseManifest(json(["runId": "r3", "commit": base, "stagedAt": "2026-12-06T12:00:00Z"]))
        XCTAssertEqual(HUDUpdate.selectCandidate([older, newer, installed], installedCommit: base, declined: [])?.runId, "r2")
        XCTAssertEqual(HUDUpdate.selectCandidate([older, newer], installedCommit: base, declined: [newer.commit])?.runId, "r1")
        XCTAssertNil(HUDUpdate.selectCandidate([installed], installedCommit: base, declined: []))
    }

    func testClickHold() {
        let shown = Date(timeIntervalSince1970: 1000)
        XCTAssertFalse(HUDUpdate.mayClick(installable: true, firstShownAt: shown, now: shown.addingTimeInterval(1.4)))
        XCTAssertTrue(HUDUpdate.mayClick(installable: true, firstShownAt: shown, now: shown.addingTimeInterval(1.5)))
        XCTAssertFalse(HUDUpdate.mayClick(installable: false, firstShownAt: shown, now: shown.addingTimeInterval(10)))
        XCTAssertFalse(HUDUpdate.mayClick(installable: true, firstShownAt: nil, now: shown))
    }

    func testRollbackOffer() {
        XCTAssertEqual(HUDUpdate.rollbackOffer(previousExists: true, runningFromInstallPath: true, runningCommit: commit,
                                               lastUpdateCommit: commit, previousCommit: base),
                       RollbackOffer(previousShortCommit: "bbbbbbbb"))
        XCTAssertEqual(HUDUpdate.rollbackOffer(previousExists: true, runningFromInstallPath: true, runningCommit: commit,
                                               lastUpdateCommit: commit, previousCommit: "\(base)-dirty"),
                       RollbackOffer(previousShortCommit: nil))
        XCTAssertNil(HUDUpdate.rollbackOffer(previousExists: false, runningFromInstallPath: true, runningCommit: commit,
                                             lastUpdateCommit: commit, previousCommit: base))
        XCTAssertNil(HUDUpdate.rollbackOffer(previousExists: true, runningFromInstallPath: false, runningCommit: commit,
                                             lastUpdateCommit: commit, previousCommit: base))
        // Adam's own `just mac-hud-install` after an update: not the commit the update installed.
        XCTAssertNil(HUDUpdate.rollbackOffer(previousExists: true, runningFromInstallPath: true, runningCommit: base,
                                             lastUpdateCommit: commit, previousCommit: base))
    }

    func testInstalledMarker() throws {
        let data = try XCTUnwrap(HUDUpdate.installedMarker(bundleCommit: commit))
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(object["schema"] as? Int, 1)
        XCTAssertEqual(object["commit"] as? String, commit)
        XCTAssertNil(HUDUpdate.installedMarker(bundleCommit: "\(commit)-dirty"))
        XCTAssertNil(HUDUpdate.installedMarker(bundleCommit: nil))
    }

    func testTeamAndRunIdChecks() {
        XCTAssertTrue(HUDUpdate.isTeamID(team))
        XCTAssertFalse(HUDUpdate.isTeamID("abcde12345"))
        XCTAssertFalse(HUDUpdate.isTeamID("ABCDE1234"))
        XCTAssertTrue(HUDUpdate.isRunId("hud_2026-12-06.1"))
        XCTAssertFalse(HUDUpdate.isRunId("a/b"))
        XCTAssertFalse(HUDUpdate.isRunId(""))
    }

    func testDeclinedList() {
        var list: [String] = []
        for index in 0..<25 { list = HUDUpdate.addDeclined(String(format: "%040d", index), to: list) }
        XCTAssertEqual(list.count, 20)
        list = HUDUpdate.addDeclined(String(format: "%040d", 10), to: list)
        XCTAssertEqual(list.last, String(format: "%040d", 10))
        XCTAssertEqual(list.count, 20)
    }
}
