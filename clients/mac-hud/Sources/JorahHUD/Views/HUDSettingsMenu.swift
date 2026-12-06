import HUDCore
import SwiftUI

/// Adam's own choices for the live HUD settings (ADR 0019 layer 1), in the gear menu. What he picks
/// here wins over what Jorah set on the PC. The first line says where the settings came from.
/// Thresholds have no menu: Jorah sets them, or Adam with `defaults write` under
/// `hud.settings.local.<key>`.
struct HUDSettingsMenu: View {
    @Environment(HUDModel.self) private var model

    var body: some View {
        Menu("HUD settings") {
            Text(model.hudSettingsStatus)
            Divider()
            ForEach(HUDSettings.all.filter { $0.type == .bool }, id: \.key) { spec in
                Toggle(spec.title + (model.hudSettingsLocal[spec.key] == nil ? "" : " (mine)"), isOn: Binding(
                    get: { isOn(spec.key) },
                    set: { model.setLocalSetting(spec.key, .bool($0)) }
                ))
            }
            Picker("PC stats every" + (model.hudSettingsLocal["pc_poll_seconds"] == nil ? "" : " (mine)"), selection: Binding(
                get: { model.hudSettings.pcPollSeconds },
                set: { model.setLocalSetting("pc_poll_seconds", .int($0)) }
            )) {
                ForEach(Array(Set([1, 2, 5, 10, 30, 60, model.hudSettings.pcPollSeconds])).sorted(), id: \.self) { Text("\($0) s").tag($0) }
            }
            Divider()
            Button("Use Jorah's or the defaults again") { model.clearLocalSettings() }
                .disabled(model.hudSettingsLocal.isEmpty)
        }
    }

    private func isOn(_ key: String) -> Bool {
        let s = model.hudSettings
        switch key {
        case "panel_pc": return s.panelPC
        case "panel_usage": return s.panelUsage
        case "panel_studio": return s.panelStudio
        case "panel_rooms": return s.panelRooms
        default: return true
        }
    }
}
