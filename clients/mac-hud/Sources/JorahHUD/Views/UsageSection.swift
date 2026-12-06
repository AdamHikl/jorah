import HUDCore
import SwiftUI

/// Tokens and cost per agent in the BILLS sheet (#39). The PC prices API calls from the dated
/// table in config/prices/anthropic.json; the Max plan shows "on plan" with tokens. A failed or
/// missing read shows "unknown", never $0.
struct UsageSection: View {
    @Environment(HUDModel.self) private var model

    /// Live setting panel_usage (ADR 0019 L1) hides this section; the brain switch above it stays.
    var body: some View {
        if model.hudSettings.panelUsage { section }
    }

    private var section: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Text("COST PER AGENT")
                    .font(Theme.label(11)).tracking(2).foregroundStyle(Theme.accent)
                Spacer()
                status
                Button(model.usageBusy ? "Reading…" : "Refresh") { model.runUsage() }
                    .disabled(model.usageBusy)
                    .help("Read tokens and cost from the PC. Changes nothing")
            }

            if let summary = model.usageSummary, !isUnknown {
                table(summary)
                lastTurn(summary)
                if let asOf = summary.priceAsOf {
                    Text("API dollars are estimates from list prices as of \(asOf) (config/prices/anthropic.json). Max-plan calls are on plan: no dollars.")
                        .font(.system(size: 11)).foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    Text("Price table unreadable on the PC: API dollars are unknown.")
                        .font(.system(size: 11)).foregroundStyle(Theme.amber)
                }
            } else {
                Text("Today, 7 days, last turn: unknown")
                    .font(Theme.mono(12)).foregroundStyle(Theme.amber)
            }
        }
        .padding(10)
        .overlay(Rectangle().stroke(Theme.stroke, lineWidth: 0.5))
    }

    private var freshness: UsageParsing.Freshness {
        UsageParsing.freshness(of: model.usageSummary, fetchedAt: model.usageFetchedAt)
    }

    private var isUnknown: Bool {
        if case .unknown = freshness { return true }
        return false
    }

    @ViewBuilder private var status: some View {
        switch freshness {
        case .ok:
            Text("read \(model.usageFetchedAt.map { $0.formatted(date: .omitted, time: .shortened) } ?? "")")
                .font(Theme.mono(11)).foregroundStyle(Theme.dim)
        case .stale(let why):
            Text("STALE · \(why)").font(Theme.mono(11)).foregroundStyle(Theme.amber).lineLimit(1)
        case .unknown(let why):
            Text("UNKNOWN · \(model.usageError ?? why)").font(Theme.mono(11)).foregroundStyle(Theme.amber).lineLimit(1)
        }
    }

    private func table(_ summary: UsageSummary) -> some View {
        Grid(alignment: .leading, horizontalSpacing: 14, verticalSpacing: 3) {
            GridRow {
                header("AGENT"); header("TODAY · API"); header("TODAY · MAX")
                header("7 DAYS · API"); header("7 DAYS · MAX")
            }
            ForEach(agents(summary), id: \.self) { agent in
                GridRow {
                    Text(agent).font(Theme.mono(12)).foregroundStyle(Theme.text)
                    cells(summary.today, agent)
                    cells(summary.week, agent)
                }
            }
            if let today = summary.today, let week = summary.week {
                GridRow {
                    Text("all").font(Theme.mono(12).bold()).foregroundStyle(Theme.text)
                    figurePair(UsageParsing.total(today))
                    figurePair(UsageParsing.total(week))
                }
            }
        }
    }

    /// Agents in the 7-day window, which holds today's too, in the PC's order.
    private func agents(_ summary: UsageSummary) -> [String] {
        var seen: [String] = []
        for row in (summary.week?.agents ?? []) + (summary.today?.agents ?? []) where !seen.contains(row.agent) {
            seen.append(row.agent)
        }
        return seen
    }

    @ViewBuilder private func cells(_ window: UsageWindow?, _ agent: String) -> some View {
        if let row = window?.agents.first(where: { $0.agent == agent }) {
            figurePair(row)
        } else if window == nil {
            figure(.unknown); figure(.unknown)
        } else {
            figure(.none); figure(.none)
        }
    }

    @ViewBuilder private func figurePair(_ row: UsageRow) -> some View {
        figure(UsageParsing.apiFigure(row), unknownSessions: row.unknown.sessions)
        figure(UsageParsing.maxFigure(row))
    }

    private func figure(_ f: UsageFigure, unknownSessions: Int = 0) -> some View {
        let suffix = unknownSessions > 0 ? " +\(unknownSessions)?" : ""
        return Text(UsageParsing.text(f) + suffix)
            .font(Theme.mono(12))
            .foregroundStyle(f == .unknown || unknownSessions > 0 ? Theme.amber : Theme.text)
            .help(unknownSessions > 0 ? "\(unknownSessions) session(s) with unknown usage or lane, not counted" : "")
    }

    private func header(_ text: String) -> some View {
        Text(text).font(Theme.label(9)).tracking(1).foregroundStyle(Theme.dim)
    }

    private func lastTurn(_ summary: UsageSummary) -> some View {
        let f = UsageParsing.turnFigure(summary.lastTurn)
        let who = summary.lastTurn?.agent.map { " (\($0))" } ?? ""
        return HStack(spacing: 6) {
            Text("LAST TURN\(who)").font(Theme.label(9)).tracking(1).foregroundStyle(Theme.dim)
            Text(UsageParsing.text(f)).font(Theme.mono(12))
                .foregroundStyle(f == .unknown ? Theme.amber : Theme.text)
        }
    }
}
