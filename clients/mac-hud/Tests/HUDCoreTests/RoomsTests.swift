import Foundation
import XCTest
@testable import HUDCore

final class RoomsTests: XCTestCase {
    /// The repo's registry, config/rooms.json, at the repo root five levels up from this file.
    private var repoRegistry: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("config/rooms.json")
    }

    private func rooms(_ json: String) -> (rooms: [Room], errors: [String]) {
        let value = try! JSONSerialization.jsonObject(with: Data(json.utf8))
        return RoomRules.parse(registry: value)
    }

    private func routed(_ draft: String) -> String? {
        guard let route = RoomRules.typed(draft) else { return nil }
        return "\(route.room.id)|\(route.text)"
    }

    // MARK: - The registry

    func testTheBuiltInListMatchesTheReposRegistry() throws {
        let data = try Data(contentsOf: repoRegistry)
        let parsed = RoomRules.parse(registry: try JSONSerialization.jsonObject(with: data))
        XCTAssertEqual(parsed.errors, [])
        XCTAssertEqual(RoomRules.builtIn, parsed.rooms,
                       "config/rooms.json changed: update RoomRules.builtInJSON to the same ids and aliases")
        XCTAssertEqual(RoomRules.builtIn.map(\.id), ["arm"])
        XCTAssertEqual(RoomRules.builtIn.first?.names, ["arm", "arm room"])
    }

    func testTheRoomKeyIsItsOwnMainSession() {
        let arm = RoomRules.builtIn[0]
        XCTAssertEqual(arm.key, "agent:arm:main")
        XCTAssertEqual(RoomRules.room(forKey: "agent:arm:main"), arm)
        XCTAssertNil(RoomRules.room(forKey: "agent:main:main"))
        XCTAssertNil(RoomRules.room(forKey: "agent:arm:other"))
        XCTAssertNil(RoomRules.room(forKey: nil))
    }

    func testABadRoomIsLeftOutAndTheRestKept() {
        let parsed = rooms(#"""
        {"version":1,"rooms":{
          "arm":{"aliases":["arm room"]},
          "main":{"aliases":["boss"]},
          "Deep":{},
          "web":{"aliases":["Web Site!"]},
          "notes":"not an object"
        }}
        """#)
        XCTAssertEqual(parsed.rooms.map(\.id), ["arm"])
        XCTAssertEqual(parsed.errors.count, 4)
        XCTAssertNil(RoomRules.typed("boss: status", in: parsed.rooms))
    }

    func testAWrongVersionOrShapeMeansNoRooms() {
        XCTAssertEqual(rooms(#"{"version":2,"rooms":{"arm":{}}}"#).rooms, [])
        XCTAssertEqual(rooms(#"{"version":1}"#).rooms, [])
        XCTAssertEqual(RoomRules.parse(registry: "not json").rooms, [])
    }

    func testANameTwoRoomsShareRoutesToNeither() {
        let parsed = rooms(#"{"version":1,"rooms":{"arm":{"aliases":["robot"]},"leg":{"aliases":["robot"]}}}"#)
        XCTAssertEqual(parsed.rooms.map(\.id), ["arm", "leg"])
        XCTAssertEqual(parsed.errors.count, 1)
        XCTAssertNil(RoomRules.typed("robot: status", in: parsed.rooms))
        XCTAssertEqual(RoomRules.typed("leg: status", in: parsed.rooms)?.room.id, "leg")
    }

    // MARK: - Typed lines

    func testTheNameAndAColonGoToTheRoomWithoutThem() {
        for (draft, expected) in [
            ("arm: status", "arm|status"),
            ("Arm: what's the build doing?", "arm|what's the build doing?"),
            ("ARM:status", "arm|status"),
            ("  arm :  status  ", "arm|status"),
            ("arm room: status", "arm|status"),
            ("Arm-room: status", "arm|status"),
            ("arm: see https://example.com/a:b", "arm|see https://example.com/a:b"),
            ("arm: first line\nsecond line", "arm|first line\nsecond line"),
        ] {
            XCTAssertEqual(routed(draft), expected, draft)
        }
    }

    func testOtherLinesStayWithTheConversationOnScreen() {
        for draft in [
            "status", "Arm, status", "arm status", "arm the alarm: now", "armchair: comfy",
            "arm's: build", "the arm: status", "hello arm: status", "https://arm.example: x",
            "10:30 arm: status", "", "   ", ":arm status", "arm room status",
        ] {
            XCTAssertNil(routed(draft), draft)
        }
    }

    func testTheChipShowsAsSoonAsTheColonIsTyped() {
        XCTAssertNil(RoomRules.typed("arm"))
        XCTAssertEqual(RoomRules.typed("arm:")?.room.id, "arm")
        XCTAssertEqual(RoomRules.typed("arm:")?.text, "")
    }

    func testANameWithNothingAfterItIsNotSent() {
        let arm = RoomRules.builtIn[0]
        XCTAssertEqual(RoomRules.target(forDraft: "arm:", hasPictures: false), .empty(arm))
        XCTAssertEqual(RoomRules.target(forDraft: "arm:   ", hasPictures: false), .empty(arm))
        XCTAssertEqual(RoomRules.target(forDraft: "arm:", hasPictures: true), .room(arm, text: ""))
        XCTAssertEqual(RoomRules.target(forDraft: "arm: status", hasPictures: false), .room(arm, text: "status"))
        XCTAssertNil(RoomRules.target(forDraft: "status", hasPictures: false))
    }

    func testNoRoomsRoutesNothing() {
        XCTAssertNil(RoomRules.typed("arm: status", in: []))
        XCTAssertNil(RoomRules.target(forDraft: "arm: status", hasPictures: false, in: []))
    }
}
