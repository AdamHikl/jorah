import Foundation

/// The gear menu at the top right of the HUD, as plain values. The app turns this into an AppKit
/// menu each time Adam opens it, and nothing updates that menu while it is open.
///
/// Why not a SwiftUI `Menu`: on macOS, every SwiftUI update anywhere in the window (the top bar's
/// clock ticks once a second, Gateway events arrive all the time) makes SwiftUI set the submenu of
/// each submenu item in an open menu again. Seen live on 2026-12-06: the "HUD settings" submenu
/// closed under the pointer, so "Use Jorah's or the defaults again" could not be clicked.
public enum GearMenuAction: Equatable, Sendable {
    case pair
    case phrase
    case forgetPairing
    /// Adam's own choice for one live setting (ADR 0019 layer 1); it wins over Jorah's.
    case setLocal(key: String, value: HUDSettingValue)
    case clearLocal
}

public indirect enum GearMenuItem: Equatable, Sendable {
    case action(title: String, action: GearMenuAction, enabled: Bool, checked: Bool)
    /// A line that only says something, such as where the settings came from.
    case label(String)
    case separator
    case submenu(title: String, items: [GearMenuItem])
}

public enum GearMenu {
    public static let pairTitle = "Pair or change access…"
    public static let phraseTitle = "Voice confirmation phrase…"
    public static let forgetTitle = "Forget this pairing"
    public static let settingsTitle = "HUD settings"
    public static let clearTitle = "Use Jorah's or the defaults again"
    public static let pollTitle = "PC stats every"
    public static let pollChoices = [1, 2, 5, 10, 30, 60]
    static let mine = " (mine)"

    /// The whole menu as it stands now. `status` is the first line of "HUD settings"
    /// (`HUDSettingsStatus.text`). Thresholds have no items: Jorah sets them, or Adam with
    /// `defaults write` under `hud.settings.local.<key>`.
    public static func items(settings: ResolvedHUDSettings, local: [String: HUDSettingValue],
                             status: String, isDemo: Bool) -> [GearMenuItem] {
        [
            .action(title: pairTitle, action: .pair, enabled: true, checked: false),
            .action(title: phraseTitle, action: .phrase, enabled: !isDemo, checked: false),
            .action(title: forgetTitle, action: .forgetPairing, enabled: true, checked: false),
            .separator,
            .submenu(title: settingsTitle, items: settingsItems(settings: settings, local: local, status: status)),
        ]
    }

    static func settingsItems(settings: ResolvedHUDSettings, local: [String: HUDSettingValue],
                              status: String) -> [GearMenuItem] {
        var out: [GearMenuItem] = [.label(status), .separator]
        for spec in HUDSettings.all where spec.type == .bool {
            let on = isOn(spec.key, in: settings)
            out.append(.action(title: spec.title + (local[spec.key] == nil ? "" : mine),
                               action: .setLocal(key: spec.key, value: .bool(!on)), enabled: true, checked: on))
        }
        let poll = "pc_poll_seconds"
        let current = settings.pcPollSeconds
        let choices = Set(pollChoices + [current]).sorted()
        out.append(.submenu(title: pollTitle + (local[poll] == nil ? "" : mine), items: choices.map {
            .action(title: "\($0) s", action: .setLocal(key: poll, value: .int($0)), enabled: true, checked: $0 == current)
        }))
        out.append(.separator)
        out.append(.action(title: clearTitle, action: .clearLocal, enabled: !local.isEmpty, checked: false))
        return out
    }

    /// The resolved value of one of the on/off settings. An unknown key counts as on.
    public static func isOn(_ key: String, in s: ResolvedHUDSettings) -> Bool {
        switch key {
        case "panel_pc": return s.panelPC
        case "panel_usage": return s.panelUsage
        case "panel_studio": return s.panelStudio
        case "panel_rooms": return s.panelRooms
        default: return true
        }
    }
}
