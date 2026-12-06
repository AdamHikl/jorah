import AppKit
import HUDCore
import SwiftUI

/// The gear at the top right: pairing, the voice phrase, and Adam's own choices for the live HUD
/// settings (ADR 0019 layer 1), which win over what Jorah set on the PC.
///
/// The menu is an AppKit menu built from `GearMenu.items` at the moment of the click, so it holds
/// still while open. A SwiftUI `Menu` here was reset by every update in the window (the clock,
/// Gateway events) and its "HUD settings" submenu closed under the pointer. See HUDCore/GearMenu.swift.
struct GearMenuButton: View {
    @Environment(HUDModel.self) private var model
    @State private var anchor = MenuAnchor()

    var body: some View {
        Button {
            showMenu()
        } label: {
            HStack(spacing: 3) {
                Image(systemName: "gearshape")
                Image(systemName: "chevron.down").font(.system(size: 7, weight: .semibold))
            }
            .foregroundStyle(Theme.dim)
            .contentShape(Rectangle())
        }
        .buttonStyle(.borderless)
        .background(MenuAnchorView(anchor: anchor))
        .fixedSize()
        .help("Pairing, voice phrase and HUD settings")
        .accessibilityLabel("Connection settings")
    }

    private func showMenu() {
        let items = GearMenu.items(settings: model.hudSettings, local: model.hudSettingsLocal,
                                   status: model.hudSettingsStatus, isDemo: model.isDemo)
        let menu = Self.menu(items) { action in
            // After the menu has closed, so a sheet opened from it is not tied to menu tracking.
            DispatchQueue.main.async { perform(action) }
        }
        if let view = anchor.view, view.window != nil {
            let below = view.isFlipped ? view.bounds.maxY + 4 : view.bounds.minY - 4
            menu.popUp(positioning: nil, at: NSPoint(x: view.bounds.minX, y: below), in: view)
        } else {
            menu.popUp(positioning: nil, at: NSEvent.mouseLocation, in: nil)
        }
    }

    private func perform(_ action: GearMenuAction) {
        switch action {
        case .pair: model.showPairing = true
        case .phrase: model.showPhraseSheet = true
        case .forgetPairing: model.forgetPairing()
        case .setLocal(let key, let value): model.setLocalSetting(key, value)
        case .clearLocal: model.clearLocalSettings()
        }
    }

    static func menu(_ items: [GearMenuItem], perform: @escaping (GearMenuAction) -> Void) -> NSMenu {
        let menu = NSMenu()
        menu.autoenablesItems = false
        for item in items {
            switch item {
            case .action(let title, let action, let enabled, let checked):
                let entry = ClosureMenuItem(title: title) { perform(action) }
                entry.isEnabled = enabled
                entry.state = checked ? .on : .off
                menu.addItem(entry)
            case .label(let text):
                let entry = NSMenuItem(title: text, action: nil, keyEquivalent: "")
                entry.isEnabled = false
                menu.addItem(entry)
            case .separator:
                menu.addItem(.separator())
            case .submenu(let title, let children):
                let entry = NSMenuItem(title: title, action: nil, keyEquivalent: "")
                entry.submenu = Self.menu(children, perform: perform)
                menu.addItem(entry)
            }
        }
        return menu
    }
}

/// An NSMenuItem that runs a closure. The menu keeps the item, and the item is its own target.
private final class ClosureMenuItem: NSMenuItem {
    private let handler: () -> Void

    init(title: String, handler: @escaping () -> Void) {
        self.handler = handler
        super.init(title: title, action: #selector(fire), keyEquivalent: "")
        target = self
    }

    @available(*, unavailable)
    required init(coder: NSCoder) { fatalError("not used") }

    @objc private func fire() { handler() }
}

/// Holds the gear's NSView so the menu opens right below it.
final class MenuAnchor {
    weak var view: NSView?
}

private struct MenuAnchorView: NSViewRepresentable {
    let anchor: MenuAnchor

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        anchor.view = view
        return view
    }

    func updateNSView(_ view: NSView, context: Context) { anchor.view = view }
}
