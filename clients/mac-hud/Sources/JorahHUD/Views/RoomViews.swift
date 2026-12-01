import HUDCore
import SwiftUI

// Project rooms (issue #37): a chip per room in the session bar opens the room pane; the composer
// shows "→ arm" while a line starts with "arm:". There is one input box: the pane has none.

/// Opens or closes a room's pane. Lit while the pane is open.
struct RoomChip: View {
    @Environment(HUDModel.self) private var model
    let room: Room

    private var isOpen: Bool { model.roomPane == room }

    var body: some View {
        Button {
            model.toggleRoom(room)
        } label: {
            Text(room.id.capitalized)
                .font(.system(size: 11, weight: .medium))
                .padding(.horizontal, 8).padding(.vertical, 3)
                .foregroundStyle(isOpen ? Theme.background : Theme.dim)
                .background(isOpen ? Theme.accent : Theme.raised, in: Capsule())
                .overlay(Capsule().stroke(isOpen ? Color.clear : Theme.stroke, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .disabled(model.phase != .connected || model.isDemo)
        .help(isOpen ? "Close the \(room.title)" : "Show the \(room.title). Type \"\(room.id): …\" to write to it.")
        .accessibilityLabel(isOpen ? "Close the \(room.title)" : "Show the \(room.title)")
    }
}

/// Shown above the composer while the line goes to a room instead of the conversation on screen.
struct RoomRouteChip: View {
    let room: Room

    var body: some View {
        HStack(spacing: 6) {
            Text("→ \(room.id)")
                .font(Theme.label(10)).tracking(1.0)
                .padding(.horizontal, 6).padding(.vertical, 2)
                .foregroundStyle(Theme.background)
                .background(Theme.accent)
            Text("goes to the \(room.title), not this conversation")
                .font(Theme.label(9)).foregroundStyle(Theme.dim)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("This line goes to the \(room.title)")
    }
}

/// The room's own main session, next to the conversation: its transcript and live replies.
struct RoomPaneView: View {
    @Environment(HUDModel.self) private var model
    let room: Room

    var body: some View {
        HUDPanel(title: room.title, asOf: model.roomHistoryAsOf, isDemo: model.isDemo) {
            HStack(spacing: 8) {
                Text("Type \"\(room.id): …\" below to write here.")
                    .font(Theme.label(9)).foregroundStyle(Theme.dim)
                Spacer()
                if !model.roomRuns.isEmpty, model.canWrite {
                    Button("Stop") { model.stopRoomRun() }
                        .font(Theme.label(10))
                        .help("Stop the run in the \(room.title)")
                }
                Button {
                    model.closeRoom()
                } label: {
                    Image(systemName: "xmark").font(.system(size: 10))
                }
                .buttonStyle(.plain)
                .foregroundStyle(Theme.dim)
                .help("Close the \(room.title)")
                .accessibilityLabel("Close the \(room.title)")
            }
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        if model.roomLines.isEmpty {
                            UnknownText(text: model.roomHistoryAsOf == nil ? "Transcript unknown until it loads." : "No messages in this room.")
                        }
                        ForEach(model.roomLines) { line in
                            ChatLineView(line: line).id(line.id)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .onChange(of: model.roomLines.last) {
                    if let last = model.roomLines.last { proxy.scrollTo(last.id, anchor: .bottom) }
                }
            }
            if let error = model.roomError {
                Text(error).font(Theme.mono(10)).foregroundStyle(Theme.red)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
