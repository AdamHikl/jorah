import SwiftUI

/// One accent on a dark canvas. Colour is for state and attention only, and every state is
/// also written in words. Hierarchy comes from size, weight and space rather than boxes:
/// panels are quiet surfaces one step lighter than the canvas, with a hairline edge.
/// Body text and labels use the system face; mono is for code, paths, ids and the log.
enum Theme {
    static let background = Color(red: 0.039, green: 0.051, blue: 0.067)
    /// A panel: one elevation step above the canvas (lighter is closer in dark mode).
    static let surface = Color.white.opacity(0.04)
    /// Controls and cards inside a panel: one step above the panel.
    static let raised = Color.white.opacity(0.07)
    /// Hairline edges. Neutral, so colour is left for state.
    static let stroke = Color.white.opacity(0.085)
    static let accent = Color(red: 0.38, green: 0.84, blue: 0.98)
    static let amber = Color(red: 1.0, green: 0.74, blue: 0.30)
    static let red = Color(red: 1.0, green: 0.45, blue: 0.45)
    static let green = Color(red: 0.47, green: 0.92, blue: 0.66)
    /// Drive mode only (ADR 0012): a colour nothing else uses.
    static let orange = Color(red: 1.0, green: 0.55, blue: 0.18)
    /// Text tiers: primary, secondary, tertiary. Tertiary still clears 4.5:1 on a panel.
    static let text = Color(white: 0.94)
    static let dim = Color(white: 0.64)
    static let faint = Color(white: 0.52)

    /// Spacing scale (4-point grid).
    static let s1: CGFloat = 4, s2: CGFloat = 8, s3: CGFloat = 12, s4: CGFloat = 16, s5: CGFloat = 24
    static let panelRadius: CGFloat = 12
    static let controlRadius: CGFloat = 7

    /// Small uppercase labels and status words. System face, never below 10 pt, figures aligned.
    static func label(_ size: CGFloat = 10) -> Font {
        .system(size: max(size + 1, 10), weight: .semibold).monospacedDigit()
    }

    /// Code, paths, ids, commands and the event log.
    static func mono(_ size: CGFloat = 12) -> Font {
        .system(size: size, weight: .regular, design: .monospaced)
    }

    /// Values in rows (times, sizes, counts): system face with aligned figures.
    static func value(_ size: CGFloat = 12) -> Font {
        .system(size: size).monospacedDigit()
    }
}

/// A panel with a title and its own "as of" time.
struct HUDPanel<Content: View>: View {
    let title: String
    var asOf: Date?
    var showsAsOf = true
    var isDemo = false
    @ViewBuilder var content: Content
    /// Set by the right column: the title row folds and unfolds the panel.
    @Environment(\.hudFold) private var fold

    var body: some View {
        let open = fold?.isOpen ?? true
        VStack(alignment: .leading, spacing: Theme.s2 + 2) {
            HStack(alignment: .firstTextBaseline, spacing: Theme.s2) {
                if let fold {
                    Image(systemName: fold.isOpen ? "chevron.down" : "chevron.right")
                        .font(.system(size: 9, weight: .semibold))
                        .foregroundStyle(Theme.faint)
                        .frame(width: 10)
                }
                Text(title.uppercased())
                    .font(.system(size: 11, weight: .semibold))
                    .tracking(0.9)
                    .foregroundStyle(Theme.dim)
                Spacer(minLength: Theme.s2)
                if showsAsOf {
                    Text(asOfText)
                        .font(.system(size: 10, weight: .medium).monospacedDigit())
                        .foregroundStyle(isDemo ? Theme.amber.opacity(0.85) : Theme.faint)
                }
            }
            .contentShape(Rectangle())
            .onTapGesture { fold?.toggle() }
            .accessibilityAddTraits(fold == nil ? [] : .isButton)
            .accessibilityHint(fold == nil ? "" : (open ? "Folds this panel" : "Unfolds this panel"))
            if open { content }
        }
        .padding(open ? Theme.s4 - 2 : Theme.s3 - 2)
        .frame(maxWidth: .infinity, maxHeight: open ? .infinity : nil, alignment: .topLeading)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous).stroke(Theme.stroke, lineWidth: 1))
    }

    private var asOfText: String {
        if isDemo { return "Demo data" }
        guard let asOf else { return "As of unknown" }
        return "As of " + asOf.formatted(date: .omitted, time: .standard)
    }
}

/// The one button look in the HUD. Neutral by default; colour only where the action has a meaning
/// (prominent: the main action; positive: allow; destructive: deny, stop, kill switch).
struct HUDButtonStyle: ButtonStyle {
    enum Kind { case neutral, prominent, positive, destructive, caution }
    var kind: Kind = .neutral
    var compact = false

    func makeBody(configuration: Configuration) -> some View {
        HUDButtonBody(configuration: configuration,
                      kind: configuration.role == .destructive && kind == .neutral ? .destructive : kind,
                      compact: compact)
    }
}

private struct HUDButtonBody: View {
    let configuration: ButtonStyle.Configuration
    let kind: HUDButtonStyle.Kind
    let compact: Bool
    @Environment(\.isEnabled) private var isEnabled
    @State private var hovering = false

    var body: some View {
        configuration.label
            .font(.system(size: compact ? 11 : 12, weight: .medium))
            .lineLimit(1)
            .foregroundStyle(foreground)
            .padding(.horizontal, compact ? 8 : 11)
            .padding(.vertical, compact ? 3 : 5)
            .background(fill, in: RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous).stroke(edge, lineWidth: 1))
            .contentShape(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))
            .opacity(isEnabled ? 1 : 0.4)
            .onHover { hovering = $0 }
            .animation(.easeOut(duration: 0.12), value: hovering)
    }

    private var tint: Color? {
        switch kind {
        case .neutral, .prominent: return nil
        case .positive: return Theme.green
        case .destructive: return Theme.red
        case .caution: return Theme.amber
        }
    }

    private var lift: Double { (configuration.isPressed ? -0.03 : 0) + (hovering && isEnabled ? 0.04 : 0) }

    private var fill: Color {
        if kind == .prominent { return Theme.accent.opacity(configuration.isPressed ? 0.75 : (hovering && isEnabled ? 0.92 : 1)) }
        if let tint { return tint.opacity(0.14 + lift * 1.5) }
        return Color.white.opacity(0.07 + lift)
    }

    private var edge: Color {
        if kind == .prominent { return .clear }
        if let tint { return tint.opacity(0.35) }
        return Color.white.opacity(0.09)
    }

    private var foreground: Color {
        if kind == .prominent { return Theme.background }
        return tint ?? Theme.text
    }
}

/// On/off buttons in the top bar (Studio, Command, drive mode): neutral when off, tinted when on.
struct HUDToggleStyle: ToggleStyle {
    var tint: Color = Theme.accent

    func makeBody(configuration: Configuration) -> some View {
        Button { configuration.isOn.toggle() } label: { configuration.label }
            .buttonStyle(HUDToggleButton(isOn: configuration.isOn, tint: tint))
            .accessibilityAddTraits(configuration.isOn ? .isSelected : [])
    }
}

private struct HUDToggleButton: ButtonStyle {
    let isOn: Bool
    let tint: Color

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: .medium))
            .lineLimit(1)
            .foregroundStyle(isOn ? tint : Theme.text)
            .padding(.horizontal, 11)
            .padding(.vertical, 5)
            .background((isOn ? tint.opacity(0.16) : Color.white.opacity(0.07))
                .opacity(configuration.isPressed ? 0.7 : 1),
                in: RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous)
                .stroke(isOn ? tint.opacity(0.45) : Color.white.opacity(0.09), lineWidth: 1))
            .contentShape(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))
    }
}

/// A small status capsule: a dot and a word, tinted by state.
struct StatusCapsule: View {
    let text: String
    let color: Color
    var dot = true

    var body: some View {
        HStack(spacing: 6) {
            if dot { Circle().fill(color).frame(width: 6, height: 6) }
            Text(text).font(.system(size: 11, weight: .semibold)).foregroundStyle(color)
        }
        .padding(.horizontal, 9).padding(.vertical, 4)
        .background(color.opacity(0.12), in: Capsule())
        .overlay(Capsule().stroke(color.opacity(0.3), lineWidth: 1))
    }
}

/// Shown wherever a value has not arrived. Never a zero.
struct UnknownText: View {
    var text = "unknown"
    var body: some View {
        Text(text).font(.system(size: 12)).foregroundStyle(Theme.faint)
    }
}

extension Date {
    var hudTime: String { formatted(date: .omitted, time: .shortened) }

    var hudRelative: String {
        if abs(timeIntervalSinceNow) < 5 { return "just now" }
        let formatter = RelativeDateTimeFormatter()
        formatter.unitsStyle = .abbreviated
        return formatter.localizedString(for: self, relativeTo: Date())
    }
}

/// A panel the right column can fold: its title row opens and closes it.
struct HUDFold {
    var isOpen: Bool
    var toggle: () -> Void
}

private struct HUDFoldKey: EnvironmentKey {
    static let defaultValue: HUDFold? = nil
}

extension EnvironmentValues {
    var hudFold: HUDFold? {
        get { self[HUDFoldKey.self] }
        set { self[HUDFoldKey.self] = newValue }
    }
}

extension View {
    /// The panel look without a panel title, for the conversation columns.
    func hudSurface() -> some View {
        self
            .padding(Theme.s3)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .background(Theme.surface, in: RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous).stroke(Theme.stroke, lineWidth: 1))
    }
}
