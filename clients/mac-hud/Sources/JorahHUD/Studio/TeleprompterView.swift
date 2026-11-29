import HUDCore
import SwiftUI

/// The teleprompter window (issue #35). #30 moves it into Studio mode. The script scrolls under a
/// reading marker a third of the way down; only the script is mirrored, never the controls.
struct TeleprompterView: View {
    @Bindable var model: TeleprompterModel
    @FocusState private var focused: Bool

    var body: some View {
        VStack(spacing: 0) {
            controls
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
                .background(Theme.background)
            if let message = model.message {
                Text(message)
                    .font(Theme.mono(13))
                    .foregroundStyle(model.isRecording ? Theme.amber : Theme.text)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 16)
                    .padding(.bottom, 8)
                    .background(Theme.background)
            }
            prompter
        }
        .background(Color.black)
        .focusable()
        .focused($focused)
        .focusEffectDisabled()
        .onAppear {
            focused = true
            model.refreshMics()
            model.refreshCard()
            DispatchQueue.main.async { model.placeWindow() }
        }
        .onKeyPress(.space) { model.togglePlay(); return .handled }
        .onKeyPress(.upArrow) { model.stepBack(); return .handled }
        .onKeyPress(.downArrow) { model.stepForward(); return .handled }
        .onKeyPress(characters: CharacterSet(charactersIn: "rR+=-_")) { press in
            switch press.characters {
            case "r", "R": model.restart()
            case "+", "=": model.setSpeed(model.scroll.speed + 5)
            default: model.setSpeed(model.scroll.speed - 5)
            }
            return .handled
        }
    }

    // MARK: Controls

    private var controls: some View {
        HStack(spacing: 14) {
            Button(model.project ?? "Choose script…") { model.chooseScript() }
                .disabled(model.isRecording)
                .help("The script stays on this Mac. Takes are named after its file.")

            Menu(micLabel) {
                ForEach(model.mics, id: \.id) { mic in
                    Button(mic.name) { model.pickMic(mic) }
                }
                Divider()
                Button("Look again") { model.refreshMics() }
            }
            .frame(maxWidth: 240)
            .disabled(model.isRecording)

            Button(action: model.toggleTake) {
                Label(model.isRecording ? "Stop take" : "Record take",
                      systemImage: model.isRecording ? "stop.circle.fill" : "record.circle")
            }
            .tint(model.isRecording ? Theme.red : nil)
            .disabled(model.isDemo || model.project == nil)

            if model.isRecording {
                meter
                Text(timeText).font(Theme.mono(13)).foregroundStyle(Theme.text)
            }
            if model.level.clipped {
                Button("CLIPPING: lower the gain") { model.resetClip() }
                    .foregroundStyle(Theme.red)
                    .help("A sample reached full scale. Click to clear the warning.")
            }

            Spacer()

            Group {
                Button(action: model.stepBack) { Image(systemName: "backward.end") }.help("Back a line (↑)")
                Button(action: model.togglePlay) {
                    Image(systemName: model.scroll.isPlaying ? "pause.fill" : "play.fill")
                }.help("Play or pause (space)")
                Button(action: model.restart) { Image(systemName: "arrow.counterclockwise") }.help("Restart (R)")
            }
            HStack(spacing: 4) {
                Text("SPEED").font(Theme.label(9)).foregroundStyle(Theme.dim)
                Slider(value: Binding(get: { model.scroll.speed }, set: { model.setSpeed($0) }),
                       in: ScrollPosition.speedRange)
                    .frame(width: 110)
            }
            HStack(spacing: 4) {
                Text("SIZE").font(Theme.label(9)).foregroundStyle(Theme.dim)
                Slider(value: $model.settings.fontSize, in: 32...140).frame(width: 90)
            }
            Toggle("Mirror", isOn: $model.settings.mirrored)
                .help("For a beam-splitter glass")
            Menu("Screen") {
                ForEach(model.screenNames, id: \.self) { name in
                    Button(name) { model.moveWindow(toScreen: name) }
                }
            }
            .frame(width: 90)
            .help("Fill the screen nearest the iPhone's lens")
            if model.lastTakeFolder != nil, !model.isRecording {
                Button("Show take") { model.revealLastTake() }
            }
            if model.copyingToCard {
                ProgressView().controlSize(.small).help("Copying to the JORAH STORAGE card")
            } else if model.card != nil, model.pendingForCard > 0, !model.isRecording {
                Button("Copy takes to card (\(model.pendingForCard))") { model.copyPendingToCard() }
                    .help("Copies takes not yet on the JORAH STORAGE card. The Mac copies stay.")
            }
        }
        .controlSize(.regular)
    }

    private var micLabel: String {
        switch MicChoice.resolve(saved: model.settings.mic, available: model.mics) {
        case .found(let mic): return mic.name
        case .missing(let name): return "\(name) (not connected)"
        case .notChosen: return "Pick mic…"
        }
    }

    private var timeText: String {
        let total = Int(model.seconds)
        return String(format: "%d:%02d", total / 60, total % 60)
    }

    private var meter: some View {
        let fraction = Double((model.level.peakDB - LevelMeter.floorDB) / -LevelMeter.floorDB)
        return ZStack(alignment: .leading) {
            Capsule().fill(Color.white.opacity(0.1))
            Capsule()
                .fill(model.level.peakDB > -6 ? Theme.amber : Theme.green)
                .frame(width: 120 * max(0, min(1, fraction)))
        }
        .frame(width: 120, height: 8)
        .accessibilityLabel(String(format: "Level %.0f dB", model.level.peakDB))
    }

    // MARK: Script

    private var prompter: some View {
        GeometryReader { geometry in
            let marker = geometry.size.height / 3
            ZStack(alignment: .topLeading) {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(model.script.lines.enumerated()), id: \.offset) { index, line in
                        Text(line)
                            .font(.system(size: model.settings.fontSize, weight: .semibold))
                            .foregroundStyle(index + 1 == model.scroll.currentLine ? Color.white : Color(white: 0.55))
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.bottom, model.settings.fontSize * 0.5)
                            .background(GeometryReader { line in
                                Color.clear.preference(key: LineHeights.self, value: [index: line.size.height])
                            })
                    }
                }
                .padding(.horizontal, 48)
                .offset(y: marker - model.scroll.offset)
                .scaleEffect(x: model.settings.mirrored ? -1 : 1, y: 1)

                Rectangle()
                    .fill(Theme.accent.opacity(0.5))
                    .frame(height: 2)
                    .offset(y: marker)
                if model.script.lines.isEmpty {
                    Text("Choose a script: a text or Markdown file, one line per screen line.")
                        .font(.title2)
                        .foregroundStyle(Theme.dim)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
            .clipped()
            .onPreferenceChange(LineHeights.self) { heights in
                let count = model.script.lines.count
                guard heights.count == count else { return }
                model.setLineHeights((0..<count).map { Double(heights[$0] ?? 0) })
            }
        }
    }
}

private struct LineHeights: PreferenceKey {
    static let defaultValue: [Int: CGFloat] = [:]
    static func reduce(value: inout [Int: CGFloat], nextValue: () -> [Int: CGFloat]) {
        value.merge(nextValue()) { $1 }
    }
}
