import Foundation

/// Tokens and cost per agent from `scripts/pc/usage-ledger.py summary` (#39), read through
/// `jorah-brain.sh usage`. The PC computes every dollar figure from the dated price table in
/// `config/prices/anthropic.json`; the HUD only formats what it gets.
///
/// Rules: a missing or failed source is unknown, never $0. The Max plan is "on plan" with
/// tokens, never a dollar figure. A summary older than `staleAfter` shows as stale.
public struct UsageTokens: Codable, Equatable, Sendable {
    public var input: Int
    public var output: Int
    public var cacheRead: Int
    public var cacheWrite: Int

    public init(input: Int = 0, output: Int = 0, cacheRead: Int = 0, cacheWrite: Int = 0) {
        self.input = input; self.output = output; self.cacheRead = cacheRead; self.cacheWrite = cacheWrite
    }

    public var total: Int { input + output + cacheRead + cacheWrite }
}

public struct UsageAPI: Codable, Equatable, Sendable {
    public var tokens: UsageTokens
    /// nil means unknown: some call had no price.
    public var usdLow: Double?
    public var usdHigh: Double?
    public var calls: Int
}

public struct UsageMax: Codable, Equatable, Sendable {
    public var tokens: UsageTokens
    public var sessions: Int
}

public struct UsageUnknown: Codable, Equatable, Sendable {
    public var sessions: Int
}

public struct UsageRow: Codable, Equatable, Sendable, Identifiable {
    public var agent: String
    public var kind: String
    public var api: UsageAPI
    public var max: UsageMax
    public var unknown: UsageUnknown
    public var id: String { agent }
}

public struct UsageWindow: Codable, Equatable, Sendable {
    public var start: String
    public var end: String
    public var agents: [UsageRow]
}

public struct UsageTurn: Codable, Equatable, Sendable {
    public var ts: Double
    public var agent: String?
    public var lane: String
    public var model: String?
    public var tokens: UsageTokens?
    public var grouped: Bool
    public var usdLow: Double?
    public var usdHigh: Double?
}

public struct UsageSummary: Codable, Equatable, Sendable {
    public var readAt: String
    public var status: String
    public var reasons: [String]
    public var today: UsageWindow?
    public var week: UsageWindow?
    public var lastTurn: UsageTurn?
    public var priceAsOf: String?
}

/// What the BILLS sheet shows for one figure.
public enum UsageFigure: Equatable, Sendable {
    case unknown
    case onPlan(tokens: Int)
    case dollars(String)
    case none
}

public enum UsageParsing {
    /// A summary older than this shows as stale.
    public static let staleAfter: TimeInterval = 15 * 60

    /// The last `USAGE: {json}` line, or nil (unknown) when there is none or it does not parse.
    public static func summary(in lines: [String]) -> UsageSummary? {
        guard let line = lines.last(where: { $0.hasPrefix("USAGE: ") }) else { return nil }
        let data = Data(line.dropFirst("USAGE: ".count).utf8)
        return try? JSONDecoder().decode(UsageSummary.self, from: data)
    }

    public enum Freshness: Equatable, Sendable { case ok, stale(String), unknown(String) }

    /// Unknown when the PC could not read usage; stale when the Gateway said so or the read is old.
    public static func freshness(of summary: UsageSummary?, fetchedAt: Date?, now: Date = Date()) -> Freshness {
        guard let summary, let fetchedAt else { return .unknown("no usage read from the PC") }
        if summary.status == "unknown" || summary.today == nil || summary.week == nil {
            return .unknown(summary.reasons.first ?? "the Gateway's usage did not answer")
        }
        if now.timeIntervalSince(fetchedAt) > staleAfter {
            return .stale("read \(Int(now.timeIntervalSince(fetchedAt) / 60)) min ago")
        }
        if summary.status == "stale" {
            return .stale(summary.reasons.first ?? "the Gateway's usage cache is behind")
        }
        return .ok
    }

    /// Dollars billed on the API key, as text. Never "$0" for unknown.
    public static func dollars(low: Double?, high: Double?) -> String? {
        guard let low, let high else { return nil }
        let a = money(low), b = money(high)
        return a == b ? "≈ \(a)" : "\(a) – \(b)"
    }

    static func money(_ value: Double) -> String {
        if value > 0, value < 0.01 { return "< $0.01" }
        return String(format: "$%.2f", value)
    }

    /// The API figure for a row: unknown when unpriced, none when the row made no API calls.
    public static func apiFigure(_ row: UsageRow) -> UsageFigure {
        if row.api.calls == 0 { return .none }
        guard let text = dollars(low: row.api.usdLow, high: row.api.usdHigh) else { return .unknown }
        return .dollars(text)
    }

    public static func maxFigure(_ row: UsageRow) -> UsageFigure {
        row.max.sessions == 0 ? .none : .onPlan(tokens: row.max.tokens.total)
    }

    /// Sum of all rows; dollars unknown if any row's are.
    public static func total(_ window: UsageWindow) -> UsageRow {
        var api = UsageAPI(tokens: UsageTokens(), usdLow: 0, usdHigh: 0, calls: 0)
        var max = UsageMax(tokens: UsageTokens(), sessions: 0)
        var unknown = 0
        for row in window.agents {
            add(&api.tokens, row.api.tokens)
            add(&max.tokens, row.max.tokens)
            api.calls += row.api.calls
            max.sessions += row.max.sessions
            unknown += row.unknown.sessions
            if row.api.calls > 0 {
                if let l = row.api.usdLow, let h = row.api.usdHigh, let al = api.usdLow, let ah = api.usdHigh {
                    api.usdLow = al + l; api.usdHigh = ah + h
                } else {
                    api.usdLow = nil; api.usdHigh = nil
                }
            }
        }
        return UsageRow(agent: "all", kind: "total", api: api, max: max, unknown: UsageUnknown(sessions: unknown))
    }

    public static func turnFigure(_ turn: UsageTurn?) -> UsageFigure {
        guard let turn else { return .unknown }
        switch turn.lane {
        case "max": return .onPlan(tokens: turn.tokens?.total ?? 0)
        case "api":
            guard !turn.grouped, let text = dollars(low: turn.usdLow, high: turn.usdHigh) else { return .unknown }
            return .dollars(text)
        default: return .unknown
        }
    }

    /// 1234 → "1.2k", 2_500_000 → "2.5M".
    public static func tokens(_ n: Int) -> String {
        switch n {
        case ..<1000: return "\(n)"
        case ..<1_000_000: return String(format: "%.1fk", Double(n) / 1000)
        default: return String(format: "%.1fM", Double(n) / 1_000_000)
        }
    }

    public static func text(_ figure: UsageFigure) -> String {
        switch figure {
        case .unknown: return "unknown"
        case .onPlan(let n): return "on plan · \(tokens(n)) tok"
        case .dollars(let s): return s
        case .none: return "—"
        }
    }

    private static func add(_ into: inout UsageTokens, _ t: UsageTokens) {
        into.input += t.input; into.output += t.output
        into.cacheRead += t.cacheRead; into.cacheWrite += t.cacheWrite
    }
}
