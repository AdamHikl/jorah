import Foundation
import HUDCore

/// Live HUD settings (docs/adr/0019-jorah-changes-the-hud.md, layer 1). The HUD reads the PC's
/// document with `jorah-hud.settings.get` (operator.read) on connect and every 60 s over the
/// existing Gateway link. HUDCore/HUDSettings.swift decides what a value may be; Adam's own local
/// choice wins. A failed read means the compiled defaults, shown as "settings: defaults (PC
/// unreadable)". Nothing here reaches approvals, the kill or brain switch, drive or command mode.
extension HUDModel {
    func startSettingsPoll() {
        hudSettingsPoll?.cancel()
        guard !isDemo else { return }
        hudSettingsPoll = Task { [weak self] in
            while !Task.isCancelled {
                guard let self, self.phase == .connected else { return }
                await self.refreshSettings()
                try? await Task.sleep(for: .seconds(HUDSettings.pollSeconds))
            }
        }
    }

    func refreshSettings() async {
        do {
            let answer = try await client.request(HUDSettings.method, .object([:]), timeout: .seconds(10))
            guard let text = answer.serialized, let data = text.data(using: .utf8) else { throw HUDSettingsParsing.Failure.notADocument }
            hudSettingsDocument = try HUDSettingsParsing.parse(data)
        } catch {
            hudSettingsDocument = nil
        }
        applySettings()
    }

    func applySettings() {
        let resolved = ResolvedHUDSettings.resolve(remote: hudSettingsDocument, local: hudSettingsLocal)
        if resolved != hudSettings { hudSettings = resolved }
    }

    var hudSettingsStatus: String {
        HUDSettingsStatus.text(remote: hudSettingsDocument, local: hudSettingsLocal) {
            $0.formatted(date: .abbreviated, time: .shortened)
        }
    }

    /// A PC reading counts as current for one poll interval plus the fetch's slack, never less
    /// than the 10 s of ADR 0008. Otherwise a longer interval would show "unknown" between reads.
    var pcStatsMaxAge: TimeInterval { TimeInterval(max(10, hudSettings.pcPollSeconds + 5)) }

    /// Adam's own choice for one setting (it wins over Jorah's). Nil clears it.
    func setLocalSetting(_ key: String, _ value: HUDSettingValue?) {
        guard let spec = HUDSettings.spec(key) else { return }
        let name = HUDSettings.localPrefix + key
        switch value.flatMap(spec.fit) {
        case .bool(let b)?: HUDProfile.defaults.set(b, forKey: name)
        case .int(let n)?: HUDProfile.defaults.set(n, forKey: name)
        case .string(let s)?: HUDProfile.defaults.set(s, forKey: name)
        case nil: HUDProfile.defaults.removeObject(forKey: name)
        }
        hudSettingsLocal = HUDSettings.localOverrides(from: HUDProfile.defaults)
        applySettings()
    }

    func clearLocalSettings() {
        for spec in HUDSettings.all { HUDProfile.defaults.removeObject(forKey: HUDSettings.localPrefix + spec.key) }
        hudSettingsLocal = [:]
        applySettings()
    }
}
