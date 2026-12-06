import Foundation

/// Live HUD settings (docs/adr/0019-jorah-changes-the-hud.md, layer 1).
///
/// The HUD decides, not the PC: this closed list is compiled in, with a type, a range and a default
/// (today's hardcoded value) for each. The PC's document (`jorah-hud.settings.get`) can only pick
/// values inside it: unknown keys are ignored, wrong types dropped, numbers clamped. Adam's own
/// local choice (UserDefaults, `hud.settings.local.<key>`) wins over Jorah's. Nothing from the
/// ADR's "Never live" column (approvals, kill or brain switch, owner line, drive mode, command
/// mode, addresses, scopes, pairing, alerts or unknown markers) is in the list, so no document can
/// reach it. `config/hud-settings.json` holds the same keys, types and ranges; a test checks both.
public enum HUDSettingType: Equatable, Sendable {
    case bool
    case int(min: Int, max: Int)
    case enumeration([String])
}

public enum HUDSettingValue: Equatable, Sendable {
    case bool(Bool)
    case int(Int)
    case string(String)
}

public struct HUDSettingSpec: Equatable, Sendable {
    public let key: String
    public let title: String
    public let type: HUDSettingType
    public let defaultValue: HUDSettingValue

    /// The value made to fit this setting, or nil when it can't be (wrong type, unknown enum value).
    public func fit(_ value: HUDSettingValue) -> HUDSettingValue? {
        switch (type, value) {
        case (.bool, .bool): return value
        case (.int(let lo, let hi), .int(let n)): return .int(min(hi, max(lo, n)))
        case (.enumeration(let values), .string(let s)): return values.contains(s) ? value : nil
        default: return nil
        }
    }
}

public enum HUDSettings {
    public static let schema = 1
    public static let method = "jorah-hud.settings.get"
    public static let localPrefix = "hud.settings.local."
    public static let pollSeconds = 60

    public static let all: [HUDSettingSpec] = [
        .init(key: "panel_pc", title: "PC panel", type: .bool, defaultValue: .bool(true)),
        .init(key: "panel_usage", title: "Cost per agent (BILLS)", type: .bool, defaultValue: .bool(true)),
        .init(key: "panel_studio", title: "Studio button", type: .bool, defaultValue: .bool(true)),
        .init(key: "panel_rooms", title: "Room chips", type: .bool, defaultValue: .bool(true)),
        .init(key: "pc_poll_seconds", title: "PC stats interval (s)", type: .int(min: 1, max: 60), defaultValue: .int(2)),
        .init(key: "cpu_warm_c", title: "CPU warm (°C)", type: .int(min: 40, max: 105), defaultValue: .int(75)),
        .init(key: "cpu_hot_c", title: "CPU hot (°C)", type: .int(min: 40, max: 105), defaultValue: .int(85)),
        .init(key: "gpu_warm_c", title: "GPU warm (°C)", type: .int(min: 40, max: 105), defaultValue: .int(75)),
        .init(key: "gpu_hot_c", title: "GPU hot (°C)", type: .int(min: 40, max: 105), defaultValue: .int(83)),
        .init(key: "disk_warm_c", title: "Disk warm (°C)", type: .int(min: 30, max: 90), defaultValue: .int(60)),
        .init(key: "disk_hot_c", title: "Disk hot (°C)", type: .int(min: 30, max: 90), defaultValue: .int(70)),
        .init(key: "fill_warn_percent", title: "Bar turns amber at (%)", type: .int(min: 50, max: 100), defaultValue: .int(90)),
    ]

    public static func spec(_ key: String) -> HUDSettingSpec? { all.first { $0.key == key } }

    /// Adam's local overrides, read from UserDefaults. Wrong types are ignored, numbers clamped.
    public static func localOverrides(from defaults: UserDefaults) -> [String: HUDSettingValue] {
        var out: [String: HUDSettingValue] = [:]
        for spec in all {
            guard let raw = defaults.object(forKey: localPrefix + spec.key) else { continue }
            if let value = value(of: raw, for: spec).flatMap(spec.fit) { out[spec.key] = value }
        }
        return out
    }

    /// Converts a Foundation value (from JSON or UserDefaults) for one setting. A JSON true is not
    /// a number and 1 is not true.
    static func value(of raw: Any, for spec: HUDSettingSpec) -> HUDSettingValue? {
        switch spec.type {
        case .bool:
            guard let n = raw as? NSNumber, CFGetTypeID(n) == CFBooleanGetTypeID() else { return nil }
            return .bool(n.boolValue)
        case .int:
            guard let n = raw as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
            let d = n.doubleValue
            guard d.isFinite else { return nil }
            return .int(Int(max(-1_000_000, min(1_000_000, d.rounded()))))
        case .enumeration:
            return (raw as? String).map(HUDSettingValue.string)
        }
    }
}

/// The PC's settings document as the HUD keeps it: only known keys, each already fitted.
public struct HUDSettingsDocument: Equatable, Sendable {
    public var updatedAt: Date?
    public var updatedBy: String?
    public var values: [String: HUDSettingValue]

    public init(updatedAt: Date? = nil, updatedBy: String? = nil, values: [String: HUDSettingValue] = [:]) {
        self.updatedAt = updatedAt
        self.updatedBy = updatedBy
        self.values = values
    }
}

public enum HUDSettingsParsing {
    public enum Failure: Error, Equatable { case notADocument, schema(Int?) }

    /// Parses the method's answer `{"schema":1,"updatedAt","updatedBy","values":{...}}`.
    public static func parse(_ data: Data) throws -> HUDSettingsDocument {
        guard let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw Failure.notADocument }
        let schema = (object["schema"] as? NSNumber)?.intValue
        guard schema == HUDSettings.schema else { throw Failure.schema(schema) }
        guard let raw = object["values"] as? [String: Any] else { throw Failure.notADocument }
        var values: [String: HUDSettingValue] = [:]
        for spec in HUDSettings.all {
            guard let item = raw[spec.key] else { continue }
            if let value = HUDSettings.value(of: item, for: spec).flatMap(spec.fit) { values[spec.key] = value }
        }
        let by = (object["updatedBy"] as? String).map { String($0.prefix(40)) }
        let at = (object["updatedAt"] as? String).flatMap(parseDate)
        return HUDSettingsDocument(updatedAt: at, updatedBy: by, values: values)
    }

    static func parseDate(_ text: String) -> Date? {
        let withFraction = ISO8601DateFormatter()
        withFraction.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return withFraction.date(from: text) ?? ISO8601DateFormatter().date(from: text)
    }
}

/// What the HUD draws with: defaults, then the PC's values, then Adam's own.
public struct ResolvedHUDSettings: Equatable, Sendable {
    public var panelPC = true
    public var panelUsage = true
    public var panelStudio = true
    public var panelRooms = true
    public var pcPollSeconds = 2
    public var cpuWarmC = 75
    public var cpuHotC = 85
    public var gpuWarmC = 75
    public var gpuHotC = 83
    public var diskWarmC = 60
    public var diskHotC = 70
    public var fillWarnPercent = 90

    public init() {}

    public static let defaults = ResolvedHUDSettings()

    public static func resolve(remote: HUDSettingsDocument?, local: [String: HUDSettingValue]) -> ResolvedHUDSettings {
        func pick(_ key: String) -> HUDSettingValue? {
            guard let spec = HUDSettings.spec(key) else { return nil }
            let chosen = local[key] ?? remote?.values[key] ?? spec.defaultValue
            return spec.fit(chosen) ?? spec.defaultValue
        }
        func bool(_ key: String) -> Bool { if case .bool(let b)? = pick(key) { return b }; return true }
        func int(_ key: String, _ fallback: Int) -> Int { if case .int(let n)? = pick(key) { return n }; return fallback }
        var r = ResolvedHUDSettings()
        r.panelPC = bool("panel_pc")
        r.panelUsage = bool("panel_usage")
        r.panelStudio = bool("panel_studio")
        r.panelRooms = bool("panel_rooms")
        r.pcPollSeconds = int("pc_poll_seconds", 2)
        r.cpuHotC = int("cpu_hot_c", 85)
        r.cpuWarmC = min(int("cpu_warm_c", 75), r.cpuHotC)
        r.gpuHotC = int("gpu_hot_c", 83)
        r.gpuWarmC = min(int("gpu_warm_c", 75), r.gpuHotC)
        r.diskHotC = int("disk_hot_c", 70)
        r.diskWarmC = min(int("disk_warm_c", 60), r.diskHotC)
        r.fillWarnPercent = int("fill_warn_percent", 90)
        return r
    }
}

public enum HUDSettingsStatus {
    /// "settings: defaults (PC unreadable)" when the last read failed or none has worked yet;
    /// otherwise who changed them last and when.
    public static func text(remote: HUDSettingsDocument?, local: [String: HUDSettingValue] = [:],
                            time: (Date) -> String) -> String {
        let mine = local.isEmpty ? "" : " · \(local.count) set by you"
        guard let remote else { return "settings: defaults (PC unreadable)" + mine }
        guard let at = remote.updatedAt else { return "settings: defaults (none set on the PC)" + mine }
        return "settings: last change \(time(at)) by \(remote.updatedBy ?? "unknown")" + mine
    }
}
