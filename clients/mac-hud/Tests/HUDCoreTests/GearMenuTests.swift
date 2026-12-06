import XCTest
@testable import HUDCore

final class GearMenuTests: XCTestCase {
    private func settingsItems(_ items: [GearMenuItem]) throws -> [GearMenuItem] {
        guard case .submenu(let title, let children)? = items.last else { XCTFail("no HUD settings submenu"); return [] }
        XCTAssertEqual(title, GearMenu.settingsTitle)
        return children
    }

    private func action(_ title: String, in items: [GearMenuItem]) -> (GearMenuAction, Bool, Bool)? {
        for item in items {
            if case .action(let t, let a, let enabled, let checked) = item, t == title { return (a, enabled, checked) }
        }
        return nil
    }

    func testTopLevelOrderKeepsForgetAwayFromTheSettingsSubmenu() {
        let items = GearMenu.items(settings: .defaults, local: [:], status: "s", isDemo: false)
        XCTAssertEqual(items.count, 5)
        XCTAssertEqual(action(GearMenu.pairTitle, in: items)?.0, .pair)
        XCTAssertEqual(action(GearMenu.forgetTitle, in: items)?.0, .forgetPairing)
        XCTAssertEqual(items[3], .separator, "a separator stands between Forget and HUD settings")
        guard case .submenu = items[4] else { return XCTFail("HUD settings is last") }
    }

    func testPhraseIsDisabledInDemo() {
        XCTAssertEqual(action(GearMenu.phraseTitle, in: GearMenu.items(settings: .defaults, local: [:], status: "", isDemo: true))?.1, false)
        XCTAssertEqual(action(GearMenu.phraseTitle, in: GearMenu.items(settings: .defaults, local: [:], status: "", isDemo: false))?.1, true)
    }

    func testClearIsEnabledOnlyWithALocalChoice() throws {
        let none = try settingsItems(GearMenu.items(settings: .defaults, local: [:], status: "", isDemo: false))
        XCTAssertEqual(action(GearMenu.clearTitle, in: none)?.1, false)
        let one = try settingsItems(GearMenu.items(settings: .defaults, local: ["pc_poll_seconds": .int(30)], status: "", isDemo: false))
        let clear = try XCTUnwrap(action(GearMenu.clearTitle, in: one))
        XCTAssertEqual(clear.0, .clearLocal)
        XCTAssertTrue(clear.1)
        XCTAssertEqual(one.last.map { if case .action(let t, _, _, _) = $0 { return t } else { return "" } }, GearMenu.clearTitle)
    }

    func testStatusLineComesFirst() throws {
        let items = try settingsItems(GearMenu.items(settings: .defaults, local: [:], status: "settings: defaults (PC unreadable)", isDemo: false))
        XCTAssertEqual(items.first, .label("settings: defaults (PC unreadable)"))
    }

    func testTogglesShowStateMineAndFlip() throws {
        var s = ResolvedHUDSettings.defaults
        s.panelStudio = false
        let items = try settingsItems(GearMenu.items(settings: s, local: ["panel_studio": .bool(false)], status: "", isDemo: false))
        let studio = try XCTUnwrap(action("Studio button (mine)", in: items))
        XCTAssertEqual(studio.0, .setLocal(key: "panel_studio", value: .bool(true)))
        XCTAssertFalse(studio.2)
        let pc = try XCTUnwrap(action("PC panel", in: items))
        XCTAssertEqual(pc.0, .setLocal(key: "panel_pc", value: .bool(false)))
        XCTAssertTrue(pc.2)
        let bools = HUDSettings.all.filter { $0.type == .bool }.count
        XCTAssertEqual(items.filter { if case .action(_, .setLocal(_, .bool), _, _) = $0 { return true } else { return false } }.count, bools)
    }

    func testPollChoicesIncludeAnOddCurrentValueAndCheckIt() throws {
        var s = ResolvedHUDSettings.defaults
        s.pcPollSeconds = 7
        let items = try settingsItems(GearMenu.items(settings: s, local: ["pc_poll_seconds": .int(7)], status: "", isDemo: false))
        let poll = items.compactMap { item -> (String, [GearMenuItem])? in
            if case .submenu(let t, let c) = item { return (t, c) } else { return nil }
        }.first
        XCTAssertEqual(poll?.0, GearMenu.pollTitle + " (mine)")
        let titles = poll?.1.compactMap { if case .action(let t, _, _, _) = $0 { return t } else { return nil } }
        XCTAssertEqual(titles, ["1 s", "2 s", "5 s", "7 s", "10 s", "30 s", "60 s"])
        XCTAssertEqual(action("7 s", in: poll?.1 ?? [])?.2, true)
        XCTAssertEqual(action("30 s", in: poll?.1 ?? [])?.0, .setLocal(key: "pc_poll_seconds", value: .int(30)))
    }

    func testSameStateGivesTheSameMenu() {
        let a = GearMenu.items(settings: .defaults, local: ["panel_pc": .bool(true)], status: "x", isDemo: false)
        let b = GearMenu.items(settings: .defaults, local: ["panel_pc": .bool(true)], status: "x", isDemo: false)
        XCTAssertEqual(a, b)
    }
}
