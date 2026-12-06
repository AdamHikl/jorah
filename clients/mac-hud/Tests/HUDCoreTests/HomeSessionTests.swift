import XCTest
@testable import HUDCore

final class HomeSessionTests: XCTestCase {
    func testUsableKeyTrimsAndDropsBlanks() {
        XCTAssertEqual(HomeSessionRules.usableKey("  agent:main:dashboard:home-1 \n"), "agent:main:dashboard:home-1")
        for blank in [nil, "", "   \n"] {
            XCTAssertNil(HomeSessionRules.usableKey(blank))
        }
    }

    func testHidingRuleByKeyOrLabel() {
        let homeKey = "agent:main:dashboard:home-1"
        XCTAssertTrue(HomeSessionRules.isHomeSession(key: homeKey, label: nil, homeSessionKey: homeKey))
        XCTAssertTrue(HomeSessionRules.isHomeSession(key: "agent:main:dashboard:other", label: "jorah-hud-home", homeSessionKey: homeKey))
        XCTAssertTrue(HomeSessionRules.isHomeSession(key: "agent:main:dashboard:other", label: " jorah-hud-home ", homeSessionKey: nil))

        XCTAssertFalse(HomeSessionRules.isHomeSession(key: "agent:main:main", label: nil, homeSessionKey: homeKey))
        XCTAssertFalse(HomeSessionRules.isHomeSession(key: "agent:main:dashboard:chat-1", label: "JORAH-HUD-HOME", homeSessionKey: nil))
        XCTAssertFalse(HomeSessionRules.isHomeSession(key: "", label: nil, homeSessionKey: "   "))
    }
}
