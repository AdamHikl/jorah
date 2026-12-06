import AppKit
import Foundation
import HUDCore

/// Kill switch (pause / resume / status), the Max plan / API key brain switch (ADR 0009) and the
/// usage read. Each runs a script on the PC through `PowerControl.swift`; only buttons in the HUD
/// call these. The stored state stays in HUDModel.swift; the logic is here.
extension HUDModel {
    // MARK: - Kill switch

    func runPower(_ action: PowerControl.Action, backup: Bool = true) {
        guard !isDemo, !powerBusy else { return }
        powerBusy = true
        powerLog = []
        if action == .pause {
            voice.setWake(false)
            voice.endSession()
            wakeEnabled = false
        }
        power.run(action, backup: backup, onLine: { [weak self] line in
            self?.powerLog.append(line)
        }, onFinish: { [weak self] ok in
            guard let self else { return }
            self.powerBusy = false
            switch action {
            case .pause:
                if ok {
                    self.pausedAt = Date()
                    self.client.stop()
                } else {
                    self.powerLog.append("Jorah may be partly stopped. Use \"Check what is running\".")
                }
            case .resume:
                if ok {
                    self.pausedAt = nil
                    self.startIfPaired()
                }
            case .status:
                break
            }
        })
    }

    // MARK: - Max plan / API key

    /// Reads the lane on the PC, or switches it. Switches come only from the buttons in BrainView.
    func runBrain(_ action: BrainControl.Action) {
        guard !isDemo, !brainBusy else { return }
        // A paused distro would be started by `wsl -d jorah`; the script refuses too, this saves the trip.
        guard pausedAt == nil else {
            brainLog = ["Jorah is paused from this Mac. Resume it first."]
            brainLane = .unknown
            brainCheckedAt = nil
            return
        }
        brainBusy = true
        brainLog = []
        brain.run(action, onLine: { [weak self] line in
            self?.brainLog.append(line)
        }, onFinish: { [weak self] ok in
            guard let self else { return }
            self.brainBusy = false
            self.brainLane = BrainLaneParsing.lane(in: self.brainLog)
            self.brainCheckedAt = self.brainLane == .unknown ? nil : Date()
            if let route = BrainLaneParsing.probe(in: self.brainLog) {
                self.brainProbe = (route, Date())
            }
            if let target = action.target {
                // A test turn from before the switch is not evidence of the new route.
                self.brainProbe = nil
                if !ok || self.brainLane != target {
                    self.brainLog.append("The switch did not finish. The lane above is what the PC has now.")
                }
            }
        })
    }

    /// Reads tokens and cost from the PC. A failed read clears the old figures: they show as unknown.
    func runUsage() {
        guard !isDemo, !usageBusy else { return }
        guard pausedAt == nil else {
            usageSummary = nil
            usageFetchedAt = nil
            usageError = "Jorah is paused from this Mac. Resume it first."
            return
        }
        usageBusy = true
        var lines: [String] = []
        usage.run(onLine: { line in
            lines.append(line)
        }, onFinish: { [weak self] _ in
            guard let self else { return }
            self.usageBusy = false
            self.usageSummary = UsageParsing.summary(in: lines)
            self.usageFetchedAt = self.usageSummary == nil ? nil : Date()
            self.usageError = self.usageSummary == nil
                ? (lines.last(where: { $0.hasPrefix("FAILED:") }) ?? "no usage read from the PC")
                : nil
        })
    }
}
