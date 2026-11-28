import Foundation
import HUDCore

// Teleprompter takes (issue #35): the HUD side of the mic hand-over. A take may start only while
// no voice session is open; the wake listener is paused for it and restored afterwards.
extension HUDModel {
    /// Nil when the take may start, else why not.
    func beginTake() -> String? {
        if voiceState.isSessionOpen { return "A voice session is open. End it, then start the take." }
        guard !takeRecording else { return nil }
        let wasOn = wakeEnabled
        let listen = takeWake.begin(wakeWasOn: wasOn)
        if !isDemo, wasOn != listen { voice.setWake(listen) }
        wakeEnabled = listen
        takeRecording = true
        return nil
    }

    func endTake() {
        guard takeRecording else { return }
        takeRecording = false
        if let restore = takeWake.end(), restore {
            wakeEnabled = true
            if !isDemo { voice.setWake(true) }
        }
    }
}
