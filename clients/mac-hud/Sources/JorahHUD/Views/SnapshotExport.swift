import AppKit
import HUDCore
import SwiftUI

/// The preview export for the runner's `hud-preview` route (ADR 0019, layer 3). With
/// `JORAH_HUD_DEMO=1 JORAH_HUD_SNAPSHOT=<dir>` the app renders each panel with SwiftUI's
/// `ImageRenderer` (no window capture, so no Screen Recording grant) to `<dir>/<panel>.png`,
/// writes `<dir>/snapshot.json` and exits 0. Demo data only: the demo feed has no connection.
/// `ImageRenderer` draws SwiftUI only; views that AppKit backs (scroll views, text fields, split
/// views) come out as empty space, so a panel built from them is a layout hint, not a screenshot.
@MainActor
enum SnapshotExport {
    static let panels = ["main", "approvals", "pc", "usage", "studio", "teleprompter", "rooms"]

    static func run(directory: String, panel requested: String?) {
        let choice = (requested?.isEmpty == false ? requested! : "all")
        guard choice == "all" || panels.contains(choice) else {
            FileHandle.standardError.write(Data("snapshot: unknown panel \(choice); use all or one of \(panels.joined(separator: ", "))\n".utf8))
            exit(2)
        }
        let dir = URL(fileURLWithPath: directory, isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        } catch {
            FileHandle.standardError.write(Data("snapshot: can't create \(directory): \(error)\n".utf8))
            exit(1)
        }
        let model = AppState.model
        model.update.showDemoCard()
        // The conversation's composer in "main" shows an attached voice memo's chip.
        VoiceMemoComposer.shared.showDemoMemo()

        var written: [[String: String]] = []
        var skipped: [[String: String]] = []
        for name in choice == "all" ? panels : [choice] {
            guard let (view, size) = content(for: name, model: model) else {
                skipped.append(["name": name, "reason": "no such view in this build"])
                continue
            }
            let file = "\(name).png"
            if let reason = render(view, size: size, to: dir.appendingPathComponent(file)) {
                skipped.append(["name": name, "reason": reason])
            } else {
                written.append(["name": name, "file": file])
            }
        }
        let report: [String: Any] = ["schema": 1, "panels": written, "skipped": skipped]
        do {
            let data = try JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
            try data.write(to: dir.appendingPathComponent("snapshot.json"), options: .atomic)
        } catch {
            FileHandle.standardError.write(Data("snapshot: can't write snapshot.json: \(error)\n".utf8))
            exit(1)
        }
        exit(0)
    }

    private static func content(for name: String, model: HUDModel) -> (AnyView, CGSize)? {
        switch name {
        case "main":
            return (AnyView(HUDView()), CGSize(width: 1440, height: 900))
        case "approvals":
            return (AnyView(VStack(spacing: Theme.s3) { UpdateCardView(); ApprovalsPanel() }.padding(Theme.s4)),
                    CGSize(width: 560, height: 520))
        case "pc":
            return (AnyView(PCPanel().padding(Theme.s3)), CGSize(width: 360, height: 230))
        case "usage":
            return (AnyView(UsageSection().padding(Theme.s4)), CGSize(width: 560, height: 420))
        case "studio":
            return (AnyView(StudioView(model: AppState.studio, teleprompter: AppState.teleprompter)),
                    CGSize(width: 1400, height: 820))
        case "teleprompter":
            return (AnyView(TeleprompterView(model: AppState.teleprompter)), CGSize(width: 1200, height: 800))
        case "rooms":
            return (AnyView(RoomPaneView(room: Room(id: "demo", names: ["demo"])).padding(Theme.s3)),
                    CGSize(width: 360, height: 600))
        default:
            return nil
        }
    }

    /// Renders one panel. Returns nil on success, or why it was skipped.
    private static func render(_ view: AnyView, size: CGSize, to url: URL) -> String? {
        let framed = view
            .environment(AppState.model)
            .buttonStyle(HUDButtonStyle())
            .tint(Theme.accent)
            .environment(\.colorScheme, .dark)
            .frame(width: size.width, height: size.height, alignment: .topLeading)
            .background(Theme.background)
        let renderer = ImageRenderer(content: framed)
        renderer.scale = 2
        renderer.proposedSize = ProposedViewSize(size)
        guard let image = renderer.cgImage else { return "ImageRenderer returned no image" }
        guard let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else {
            return "PNG encoding failed"
        }
        do {
            try png.write(to: url, options: .atomic)
            return nil
        } catch {
            return "write failed: \(error.localizedDescription)"
        }
    }
}
