import Foundation

/// Project rooms (issue #37). A room is an OpenClaw agent whose own main session,
/// `agent:<id>:main`, is where Adam talks about one project. The registry is `config/rooms.json`;
/// jorah-guard reads it and decides what a room may do, and jorah-voice routes "Arm, …" with it.
///
/// The HUD only routes typed lines. A line that starts with a room's name and a colon, "arm: …",
/// goes to that room's session without the name; anything else goes to the conversation on screen,
/// as before. Typing is stricter than speech on purpose: "Arm, …" or "arm the alarm" typed stays
/// with that conversation. Routing never widens what a turn may do: the guard decides.
public struct Room: Equatable, Sendable {
    public let id: String
    /// The room's id and aliases, lower-case, words single-spaced.
    public let names: [String]

    public var key: String { "agent:\(id):main" }
    public var title: String { "\(id) room" }

    public init(id: String, names: [String]) {
        self.id = id
        self.names = names
    }
}

public struct RoomRoute: Equatable, Sendable {
    public let room: Room
    /// The line without the name and colon, trimmed. Empty when only "arm:" was typed.
    public let text: String
}

public enum RoomRules {
    /// The routing part of `config/rooms.json`, kept the same by a test that reads that file.
    /// Change both together.
    public static let builtInJSON = #"{"version":1,"rooms":{"arm":{"aliases":["arm","arm room"]}}}"#

    public static let builtIn: [Room] = {
        guard let data = builtInJSON.data(using: .utf8),
              let value = try? JSONSerialization.jsonObject(with: data) else { return [] }
        return parse(registry: value).rooms
    }()

    // Kept the same as plugins/jorah-guard/lib/rooms.js and services/jorah-voice/jorah_voice/rooms.py.
    static let reserved: Set<String> = ["main", "deep", "background", "reader", "claude", "codex", "gemini", "jorah"]

    static func isID(_ text: String) -> Bool {
        text.range(of: #"^[a-z][a-z0-9-]{0,39}$"#, options: .regularExpression) != nil
    }

    static func isAlias(_ text: String) -> Bool {
        text.range(of: #"^[a-z][a-z0-9 -]{0,39}$"#, options: .regularExpression) != nil
    }

    static func normalised(_ name: String) -> String {
        name.replacingOccurrences(of: "-", with: " ").split(separator: " ").joined(separator: " ")
    }

    /// The rooms in the registry's JSON value, sorted by id, and what was left out. A bad entry is
    /// left out; a name two rooms share goes to neither, so a line never reaches the wrong room.
    public static func parse(registry value: Any) -> (rooms: [Room], errors: [String]) {
        guard let object = value as? [String: Any], object["version"] as? Int == 1,
              let entries = object["rooms"] as? [String: Any] else {
            return ([], ["rooms file: needs version 1 and a rooms object"])
        }
        var errors: [String] = []
        var accepted: [(id: String, names: [String])] = []
        for id in entries.keys.sorted() {
            let label = String(id.prefix(40))
            guard isID(id), !reserved.contains(id) else {
                errors.append("room \(label): the id must be lower-case letters, digits and dashes, and not a reserved agent")
                continue
            }
            guard let entry = entries[id] as? [String: Any] else {
                errors.append("room \(label): not an object")
                continue
            }
            let raw = entry["aliases"] ?? [Any]()
            guard let list = raw as? [Any] else {
                errors.append("room \(label): aliases must be short lower-case words")
                continue
            }
            let aliases = list.map { "\($0)".trimmingCharacters(in: .whitespaces).lowercased() }
            guard aliases.allSatisfy(isAlias) else {
                errors.append("room \(label): aliases must be short lower-case words")
                continue
            }
            var names: [String] = []
            for name in [id] + aliases.map(normalised) where !names.contains(normalised(name)) {
                names.append(normalised(name))
            }
            accepted.append((id, names))
        }
        var owners: [String: Set<String>] = [:]
        for room in accepted {
            for name in room.names { owners[name, default: []].insert(room.id) }
        }
        let shared = Set(owners.filter { $0.value.count > 1 }.keys)
        for name in shared.sorted() {
            errors.append("name \(name.prefix(40)): more than one room has it, so it routes to none")
        }
        let rooms = accepted.map { Room(id: $0.id, names: $0.names.filter { !shared.contains($0) }) }
        return (rooms, errors)
    }

    /// The room whose main session `key` is, or nil.
    public static func room(forKey key: String?, in rooms: [Room] = builtIn) -> Room? {
        guard let key else { return nil }
        return rooms.first { $0.key == key }
    }

    /// The room a typed line names: its first words are a room's name, then a colon. "arm: status",
    /// "Arm room: status" and "arm:status" name the arm room; "armchair: …", "arm's: …",
    /// "arm, status" and "the arm: …" don't. The longest name wins. The text may be empty, so the
    /// composer can show the room while Adam types; `send` refuses an empty room line.
    public static func typed(_ draft: String, in rooms: [Room] = builtIn) -> RoomRoute? {
        let line = draft.drop(while: { $0.isWhitespace })
        guard let colon = line.firstIndex(of: ":") else { return nil }
        let head = line[..<colon].lowercased()
        // Only letters, digits, spaces and dashes before the colon: a name, not "https" or a time.
        guard !head.isEmpty, head.allSatisfy({ $0.isLetter || $0.isNumber || $0 == " " || $0 == "-" }) else { return nil }
        let name = normalised(head)
        let named = rooms.filter { $0.names.contains(name) }
        guard named.count == 1, let room = named.first else { return nil }
        let rest = line[line.index(after: colon)...].trimmingCharacters(in: .whitespacesAndNewlines)
        return RoomRoute(room: room, text: rest)
    }

    /// What a typed line should do: nil stays with the conversation on screen. `.empty` is a room
    /// line with nothing after the colon (and no pictures), which is not sent anywhere.
    public enum SendTarget: Equatable, Sendable {
        case room(Room, text: String)
        case empty(Room)
    }

    public static func target(forDraft draft: String, hasPictures: Bool, in rooms: [Room] = builtIn) -> SendTarget? {
        guard let route = typed(draft, in: rooms) else { return nil }
        if route.text.isEmpty && !hasPictures { return .empty(route.room) }
        return .room(route.room, text: route.text)
    }
}
