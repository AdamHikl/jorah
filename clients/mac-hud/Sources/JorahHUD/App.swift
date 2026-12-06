import AppKit
import Carbon.HIToolbox
import SwiftUI

/// Jorah HUD. Environment variables, used for build checks only:
///   JORAH_HUD_DEMO=1            show made-up data, clearly labelled, with no connection
///   JORAH_HUD_SNAPSHOT=<dir>    with the demo: render each panel to <dir>/<panel>.png, then quit
///                               (a path ending in .png keeps the old whole-window capture)
///   JORAH_HUD_SNAPSHOT_PANEL    all (default), main, approvals, pc, usage, studio, teleprompter, rooms
/// The window does not open in a second copy of the app while one with the same
/// bundle identifier is running (seen on macOS 27.0.1), so quit the HUD before a demo run.
@main
struct JorahHUDApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @State private var model = AppState.model

    var body: some Scene {
        Window("Jorah", id: "hud") {
            HUDView()
                .environment(model)
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 1440, height: 900)
        .defaultLaunchBehavior(.presented)
        .restorationBehavior(.disabled)

        // A file Jorah sent, opened from its card in the conversation.
        WindowGroup("Jorah file", id: "file", for: FileRef.self) { $ref in
            if let ref {
                FileViewer(ref: ref)
                    .environment(model)
            }
        }
        .defaultSize(width: 900, height: 700)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)

        // The teleprompter (issue #35): records the mic Adam picked for each video take.
        Window("Jorah teleprompter", id: "teleprompter") {
            TeleprompterView(model: AppState.teleprompter)
                .preferredColorScheme(.dark)
        }
        .defaultSize(width: 1200, height: 800)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)
        .commands {
            CommandGroup(after: .windowArrangement) { OpenTeleprompterButton(); OpenStudioButton() }
        }

        MenuBarExtra {
            Text(menuStatus)
            Divider()
            Button("Show or hide the HUD  (⌃⌥J)") { HotKey.toggle() }
            OpenTeleprompterButton()
            OpenStudioButton()
            if model.takeRecording { Text("Recording a take") }
            if !model.isDemo {
                Divider()
                // Drive mode (ADR 0012): this and the top bar's ⌨ button are the only switches.
                Button(model.driveSince == nil ? "Let Claude Code drive" : "Stop Claude Code driving") {
                    model.toggleDrive()
                }
                if let error = model.driveError { Text(error) }
            }
            Divider()
            Button("Quit Jorah HUD") { NSApp.terminate(nil) }
        } label: {
            Image(systemName: model.phase == .connected ? "circle.hexagongrid.fill" : "circle.hexagongrid")
                .accessibilityLabel("Jorah HUD")
        }
    }

    private var menuStatus: String {
        if model.isDemo { return "Demo data, not connected" }
        switch model.phase {
        case .connected: return "Linked: \(model.orbState.rawValue.lowercased())"
        case .connecting: return "Connecting"
        case .pairingRequired: return "Waiting for your approval"
        case .idle: return "Not connected"
        case .failed: return "Link failed"
        }
    }
}

@MainActor
enum AppState {
    static let model = HUDModel()
    static let teleprompter = TeleprompterModel(hud: model)
    static let studio = StudioModel(hud: model)
}

/// Switches the main Jorah window to Studio mode (#30) and brings it to the front.
/// There is no second window: the top bar's STUDIO toggle switches back.
struct OpenStudioButton: View {
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Button("Studio…") {
            AppState.model.studioMode = true
            openWindow(id: "hud")
            HotKey.show()
        }
    }
}

/// Opens the teleprompter window from the menu bar or the Window menu.
struct OpenTeleprompterButton: View {
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Button("Teleprompter…") {
            openWindow(id: "teleprompter")
            NSApp.activate(ignoringOtherApps: true)
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
        HotKey.register()

        let environment = ProcessInfo.processInfo.environment
        let model = AppState.model
        if environment["JORAH_HUD_DEMO"] == "1" {
            model.isDemo = true
            DemoFeed.start(model)
            if let path = environment["JORAH_HUD_SNAPSHOT"], !path.isEmpty, !path.hasSuffix(".png") {
                // Each panel to <dir>/<panel>.png with ImageRenderer, then exit (ADR 0019 layer 3).
                DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
                    SnapshotExport.run(directory: path, panel: environment["JORAH_HUD_SNAPSHOT_PANEL"])
                }
            } else if let path = environment["JORAH_HUD_SNAPSHOT"], !path.isEmpty {
                DispatchQueue.main.asyncAfter(deadline: .now() + 4) {
                    Snapshot.save(to: path)
                    NSApp.terminate(nil)
                }
            }
        } else {
            model.startIfPaired()
            model.update.start()
            // Read-only: which lane the PC is on, for the ROUTE button. Skipped while paused.
            if model.pausedAt == nil { model.runBrain(.status) }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationWillTerminate(_ notification: Notification) {
        MainActor.assumeIsolated {
            AppState.model.stopDrive(reason: "the HUD quit")
            // Closes the WAV's header and writes the sidecar if a take is still recording.
            AppState.teleprompter.stopTake()
        }
    }
}

/// A system-wide shortcut, Control-Option-J, to show or hide the HUD. Carbon hot keys need no permission.
enum HotKey {
    private static var reference: EventHotKeyRef?

    static func register() {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, _, _ in
            DispatchQueue.main.async { HotKey.toggle() }
            return noErr
        }, 1, &spec, nil, nil)
        let id = EventHotKeyID(signature: OSType(0x4A_48_55_44), id: 1) // "JHUD"
        RegisterEventHotKey(UInt32(kVK_ANSI_J), UInt32(controlKey | optionKey), id,
                            GetApplicationEventTarget(), 0, &reference)
    }

    @MainActor
    static func toggle() {
        guard let window = NSApp.windows.first(where: { $0.identifier?.rawValue.contains("hud") == true })
            ?? NSApp.windows.first(where: { $0.canBecomeMain })
        else { return }
        if window.isVisible, NSApp.isActive {
            window.orderOut(nil)
        } else {
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    /// Brings the main window to the front without hiding it if it already is.
    @MainActor
    static func show() {
        if let window = NSApp.windows.first(where: { $0.identifier?.rawValue.contains("hud") == true }) {
            window.makeKeyAndOrderFront(nil)
        }
        NSApp.activate(ignoringOtherApps: true)
    }
}

@MainActor
enum Snapshot {
    static func save(to path: String) {
        let candidates = NSApp.windows.filter { $0.contentView != nil && $0.frame.width > 600 }
        guard let window = candidates.max(by: { $0.frame.width < $1.frame.width }),
              let view = window.contentView,
              let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds)
        else {
            let seen = NSApp.windows.map { "\($0.className) \($0.frame.size) visible=\($0.isVisible)" }
            FileHandle.standardError.write(Data("snapshot: no window. Windows: \(seen)\n".utf8))
            return
        }
        view.cacheDisplay(in: view.bounds, to: rep)
        guard let png = rep.representation(using: .png, properties: [:]) else { return }
        try? png.write(to: URL(fileURLWithPath: path))
    }
}
