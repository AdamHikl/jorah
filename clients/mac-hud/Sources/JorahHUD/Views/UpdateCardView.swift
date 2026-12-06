import HUDCore
import SwiftUI

/// "Update ready" (ADR 0019, layer 3). The installed HUD builds this card from its own checks of
/// its private copy of a staged build, never from text the PC words; the commit subject and file
/// names are drawn literally with `Text(verbatim:)`. ADR 0007's click rules: no keyboard
/// shortcut, not the default button, not focusable, off for 1.5 s after the card appears. There
/// is no voice path to it. It sits above the approval cards.
struct UpdateCardView: View {
    @Environment(HUDModel.self) private var model
    @State private var showFiles = false

    var body: some View {
        let update = model.update
        VStack(alignment: .leading, spacing: 8) {
            if let card = update.card { cardView(card, update: update) }
            if let offer = update.rollback { rollbackRow(offer, update: update) }
            if let note = update.note {
                Text(verbatim: note).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: 520)
    }

    private func cardView(_ card: UpdateCard, update: HUDUpdater) -> some View {
        let holdEnds = update.cardShownAt.map { [$0.addingTimeInterval(HUDUpdate.holdSeconds)] } ?? []
        let color = card.installable ? Theme.accent : Theme.amber
        return TimelineView(.explicit(holdEnds)) { timeline in
            VStack(alignment: .leading, spacing: 7) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(verbatim: update.isDemoCard ? "UPDATE READY · DEMO DATA" : "UPDATE READY")
                        .font(Theme.label(9)).foregroundStyle(color)
                    Spacer()
                    Text(verbatim: card.shortCommit).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                        .textSelection(.enabled)
                        .help(card.commit)
                }
                Text(verbatim: card.subject)
                    .font(.system(size: 14, weight: .semibold)).foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                Button {
                    showFiles.toggle()
                } label: {
                    Text(verbatim: "\(card.filesChangedCount) file\(card.filesChangedCount == 1 ? "" : "s") changed \(showFiles ? "▾" : "▸")")
                        .font(Theme.mono(10))
                }
                .buttonStyle(.plain).foregroundStyle(Theme.dim)
                .focusable(false)
                if showFiles {
                    VStack(alignment: .leading, spacing: 2) {
                        ForEach(card.filesChanged, id: \.self) { file in
                            Text(verbatim: file).font(Theme.mono(10)).foregroundStyle(Theme.faint)
                                .lineLimit(1).truncationMode(.middle)
                        }
                        if card.filesChangedCount > card.filesChanged.count {
                            Text(verbatim: "and \(card.filesChangedCount - card.filesChanged.count) more")
                                .font(Theme.mono(10)).foregroundStyle(Theme.faint)
                        }
                    }
                    .textSelection(.enabled)
                }
                Text(verbatim: card.protectedLine).font(Theme.mono(10))
                    .foregroundStyle(card.protectedLine.hasSuffix(": no") ? Theme.dim : Theme.amber)
                ForEach(card.blockers, id: \.self) { blocker in
                    Text(verbatim: blocker).font(Theme.mono(10)).foregroundStyle(Theme.red)
                        .fixedSize(horizontal: false, vertical: true)
                }
                HStack(spacing: 10) {
                    Button {
                        update.install()
                    } label: {
                        Text(verbatim: "Install update").frame(minWidth: 96)
                    }
                    .buttonStyle(HUDButtonStyle(kind: .positive))
                    .focusable(false)
                    .disabled(update.busy || update.isDemoCard
                              || !HUDUpdate.mayClick(installable: card.installable, firstShownAt: update.cardShownAt,
                                                     now: timeline.date))
                    .help("Re-signs this checked build as you, quits the HUD, keeps the current one as \"Jorah HUD (previous)\" and opens the new one.")
                    .accessibilityLabel("Install update \(card.shortCommit)")
                    Button("Later") { update.later() }
                        .focusable(false)
                        .disabled(update.busy)
                    if update.busy { ProgressView().controlSize(.mini) }
                    Spacer()
                    Text(verbatim: "checked on this Mac").font(.system(size: 11)).foregroundStyle(Theme.faint)
                }
            }
            .padding(Theme.s4 - 2)
            .background(color.opacity(0.06), in: RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous))
            .background(Theme.background, in: RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: Theme.panelRadius, style: .continuous).stroke(color.opacity(0.45), lineWidth: 1))
        }
    }

    private func rollbackRow(_ offer: RollbackOffer, update: HUDUpdater) -> some View {
        let holdEnds = update.rollbackShownAt.map { [$0.addingTimeInterval(HUDUpdate.holdSeconds)] } ?? []
        return TimelineView(.explicit(holdEnds)) { timeline in
            HStack(spacing: 8) {
                Text(verbatim: "UPDATED · previous build \(offer.previousShortCommit ?? "commit unknown") kept")
                    .font(Theme.label(9)).foregroundStyle(Theme.dim)
                Spacer()
                Button {
                    update.rollBack()
                } label: {
                    Text(verbatim: "Roll back")
                }
                .buttonStyle(HUDButtonStyle(kind: .caution, compact: true))
                .focusable(false)
                .disabled(update.busy
                          || !HUDUpdate.mayClick(installable: true, firstShownAt: update.rollbackShownAt, now: timeline.date))
                .help("Quits the HUD, swaps \"Jorah HUD (previous)\" back in and opens it. This build is not offered again.")
            }
        }
    }
}
