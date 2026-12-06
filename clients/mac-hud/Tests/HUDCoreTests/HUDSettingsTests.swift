import Foundation
import XCTest
@testable import HUDCore

final class HUDSettingsTests: XCTestCase {
    /// The shared key list, config/hud-settings.json, at the repo root five levels up from this file.
    private var repoList: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("config/hud-settings.json")
    }

    private func doc(_ json: String) throws -> HUDSettingsDocument {
        try HUDSettingsParsing.parse(Data(json.utf8))
    }

    func testCompiledListMatchesTheRepoFile() throws {
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: repoList)) as? [String: Any])
        XCTAssertEqual(object["schema"] as? Int, HUDSettings.schema)
        let settings = try XCTUnwrap(object["settings"] as? [[String: Any]])
        XCTAssertEqual(settings.map { $0["key"] as? String }, HUDSettings.all.map(\.key), "same keys, same order")
        for (item, spec) in zip(settings, HUDSettings.all) {
            switch spec.type {
            case .bool:
                XCTAssertEqual(item["type"] as? String, "bool", spec.key)
            case .int(let lo, let hi):
                XCTAssertEqual(item["type"] as? String, "int", spec.key)
                XCTAssertEqual(item["min"] as? Int, lo, spec.key)
                XCTAssertEqual(item["max"] as? Int, hi, spec.key)
                guard case .int(let d) = spec.defaultValue else { return XCTFail("\(spec.key) default isn't an int") }
                XCTAssertTrue((lo...hi).contains(d), spec.key)
            case .enumeration(let values):
                XCTAssertEqual(item["type"] as? String, "enum", spec.key)
                XCTAssertEqual(item["values"] as? [String], values, spec.key)
            }
            XCTAssertEqual(spec.fit(spec.defaultValue), spec.defaultValue, spec.key)
        }
    }

    func testNeverLiveThingsAreNotInTheList() {
        let never = ["approv", "kill", "brain", "owner", "drive", "command", "url", "scope", "pair", "alert", "unknown", "voice", "gateway"]
        for spec in HUDSettings.all {
            for word in never { XCTAssertFalse(spec.key.contains(word), "\(spec.key) names \(word)") }
        }
    }

    func testDefaultsAreTodaysValues() {
        let d = ResolvedHUDSettings.resolve(remote: nil, local: [:])
        XCTAssertEqual(d, .defaults)
        XCTAssertEqual([d.cpuWarmC, d.cpuHotC, d.gpuWarmC, d.gpuHotC, d.diskWarmC, d.diskHotC, d.fillWarnPercent, d.pcPollSeconds],
                       [75, 85, 75, 83, 60, 70, 90, 2])
        XCTAssertTrue(d.panelPC && d.panelUsage && d.panelStudio && d.panelRooms)
    }

    func testParseIgnoresUnknownClampsAndDropsWrongTypes() throws {
        let d = try doc("""
        {"schema":1,"updatedAt":"2026-12-06T10:00:00.000Z","updatedBy":"jorah",
         "values":{"panel_pc":false,"pc_poll_seconds":600,"cpu_hot_c":10,"gpu_hot_c":"90","panel_rooms":1,
                   "approvals_visible":false,"hud.commandMode":false,"fill_warn_percent":80.4}}
        """)
        XCTAssertEqual(d.values, ["panel_pc": .bool(false), "pc_poll_seconds": .int(60), "cpu_hot_c": .int(40), "fill_warn_percent": .int(80)])
        XCTAssertEqual(d.updatedBy, "jorah")
        XCTAssertEqual(d.updatedAt, Date(timeIntervalSince1970: 1_796_551_200))
        let r = ResolvedHUDSettings.resolve(remote: d, local: [:])
        XCTAssertFalse(r.panelPC)
        XCTAssertTrue(r.panelRooms, "1 is not true")
        XCTAssertEqual(r.pcPollSeconds, 60)
        XCTAssertEqual(r.cpuHotC, 40)
        XCTAssertEqual(r.cpuWarmC, 40, "warm never above hot")
        XCTAssertEqual(r.fillWarnPercent, 80)
    }

    func testBadDocumentsThrow() {
        XCTAssertThrowsError(try doc("not json"))
        XCTAssertThrowsError(try doc(#"{"schema":2,"values":{}}"#))
        XCTAssertThrowsError(try doc(#"{"schema":1}"#))
        XCTAssertThrowsError(try doc(#"[1,2]"#))
    }

    func testAdamsLocalChoiceWins() throws {
        let suite = "hud-settings-test-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(true, forKey: HUDSettings.localPrefix + "panel_pc")
        defaults.set(0, forKey: HUDSettings.localPrefix + "pc_poll_seconds")
        defaults.set("x", forKey: HUDSettings.localPrefix + "panel_rooms")
        defaults.set(false, forKey: HUDSettings.localPrefix + "approvals_visible")
        let local = HUDSettings.localOverrides(from: defaults)
        XCTAssertEqual(local, ["panel_pc": .bool(true), "pc_poll_seconds": .int(1)])
        let remote = HUDSettingsDocument(values: ["panel_pc": .bool(false), "panel_rooms": .bool(false), "pc_poll_seconds": .int(30)])
        let r = ResolvedHUDSettings.resolve(remote: remote, local: local)
        XCTAssertTrue(r.panelPC)
        XCTAssertFalse(r.panelRooms)
        XCTAssertEqual(r.pcPollSeconds, 1)
    }

    func testStatus() {
        let time: (Date) -> String = { _ in "10:00" }
        XCTAssertEqual(HUDSettingsStatus.text(remote: nil, time: time), "settings: defaults (PC unreadable)")
        XCTAssertEqual(HUDSettingsStatus.text(remote: HUDSettingsDocument(), time: time), "settings: defaults (none set on the PC)")
        XCTAssertEqual(HUDSettingsStatus.text(remote: HUDSettingsDocument(updatedAt: Date(), updatedBy: "jorah"), time: time),
                       "settings: last change 10:00 by jorah")
        XCTAssertEqual(HUDSettingsStatus.text(remote: nil, local: ["panel_pc": .bool(true)], time: time),
                       "settings: defaults (PC unreadable) · 1 set by you")
    }
}
