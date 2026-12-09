import Foundation

/// Index metadata. Dhan underlying security ids live in segment IDX_I.
nonisolated struct IndexInfo: Sendable, Hashable, Identifiable {
    let symbol: String
    let securityID: Int
    let segment: String
    let defaultLot: Int
    let step: Double
    let demoSpot: Double
    var id: String { symbol }

    static let all: [IndexInfo] = [
        .init(symbol: "NIFTY", securityID: 13, segment: "IDX_I", defaultLot: 65, step: 50, demoSpot: 25850),
        .init(symbol: "BANKNIFTY", securityID: 25, segment: "IDX_I", defaultLot: 30, step: 100, demoSpot: 58600),
        .init(symbol: "FINNIFTY", securityID: 27, segment: "IDX_I", defaultLot: 60, step: 50, demoSpot: 27400),
        .init(symbol: "MIDCPNIFTY", securityID: 442, segment: "IDX_I", defaultLot: 120, step: 25, demoSpot: 13600),
        .init(symbol: "SENSEX", securityID: 51, segment: "IDX_I", defaultLot: 20, step: 100, demoSpot: 84500),
    ]

    static func named(_ symbol: String) -> IndexInfo {
        all.first { $0.symbol == symbol } ?? all[0]
    }
}

// MARK: - Raw option chain

nonisolated struct OptionSide: Sendable {
    var oi: Double = 0
    var prevOI: Double = 0
    var iv: Double = 0        // percent, e.g. 12.5
    var gamma: Double = 0
    var ltp: Double = 0
}

nonisolated struct ChainRow: Sendable {
    let strike: Double
    var ce: OptionSide
    var pe: OptionSide
}

nonisolated struct OptionChain: Sendable {
    let spot: Double
    let rows: [ChainRow]
}

// MARK: - Computed board

nonisolated struct Strike: Sendable, Identifiable, Equatable {
    let strike: Double
    let callGex: Double
    let putGex: Double
    /// Underlying quantity dealers trade per 1-point move (call − put).
    let shareNet: Double
    let callOI: Double
    let putOI: Double
    var d15Call: Double? = nil
    var d15Put: Double? = nil
    var d1hCall: Double? = nil
    var d1hPut: Double? = nil

    var id: Double { strike }
    var net: Double { callGex - putGex }
    var d15Total: Double? {
        guard let c = d15Call, let p = d15Put else { return nil }
        return c + p
    }
}

nonisolated struct Level: Sendable, Equatable {
    let strike: Double
    let gex: Double
    var open: Double? = nil
}

nonisolated struct Totals: Sendable, Equatable {
    let callGex: Double
    let putGex: Double
    let otmCallGex: Double
    let otmPutGex: Double
    let positiveRegime: Bool
    var netGex: Double { callGex - putGex }
    var callShare: Double {
        let t = callGex + putGex
        return t > 0 ? callGex / t : 0.5
    }
}

nonisolated struct LadderLevel: Sendable, Equatable, Identifiable {
    let name: String
    let short: String
    let level: Double
    let distance: Double
    let touched: Bool
    var id: String { name }
}

nonisolated struct BuilderPick: Sendable, Equatable {
    let strike: Double
    let call: Double
    let put: Double
    var total: Double { call + put }
}

nonisolated struct SessionPoint: Sendable, Equatable, Identifiable {
    let ts: Double
    let spot: Double
    let callGex: Double
    let putGex: Double
    let hvl: Double?
    let cr: Double?
    let ps: Double?
    var id: Double { ts }
    var netGex: Double { callGex - putGex }
    var date: Date { Date(timeIntervalSince1970: ts) }
}

nonisolated struct HistoryPoint: Sendable, Identifiable, Equatable {
    let ts: Double
    let callGex: Double
    let putGex: Double
    var id: Double { ts }
    var date: Date { Date(timeIntervalSince1970: ts) }
}

nonisolated struct Candle: Sendable, Identifiable, Equatable {
    let time: Double
    let open: Double
    let high: Double
    let low: Double
    let close: Double
    var id: Double { time }
    var date: Date { Date(timeIntervalSince1970: time) }
    var up: Bool { close >= open }
}

nonisolated struct Board: Sendable, Equatable {
    let symbol: String
    let expiry: String
    let spot: Double
    let ts: Double
    var strikes: [Strike]
    var callResistance: Level?
    var putSupport: Level?
    let hvl: Double?
    let totals: Totals
    let lot: Int
    let step: Double
    let isLive: Bool

    // enrichment (filled from on-device history)
    var ladder: [LadderLevel] = []
    var session: [SessionPoint] = []
    var sessionDay: String = ""
    var top15: BuilderPick? = nil
    var hasHistory15 = false

    var date: Date { Date(timeIntervalSince1970: ts) }

    /// Strikes around spot, high → low.
    func visibleStrikes(each: Int) -> [Strike] {
        let sorted = strikes.sorted { $0.strike < $1.strike }
        let i = sorted.firstIndex { $0.strike >= spot } ?? sorted.count
        let lo = max(0, i - each), hi = min(sorted.count, i + each)
        return Array(sorted[lo..<hi].reversed())
    }

    var levelsText: String {
        var lines = ["\(symbol) \(expiry) · spot \(Fmt.num(spot, 2))"]
        if let cr = callResistance { lines.append("Call Resistance \(Fmt.num(cr.strike)) (\(Fmt.inr(cr.gex)))") }
        if let ps = putSupport { lines.append("Put Support \(Fmt.num(ps.strike)) (\(Fmt.inr(ps.gex)))") }
        if let hvl { lines.append("HVL \(Fmt.num(hvl, 2))") }
        lines.append("Net GEX \(Fmt.inr(totals.netGex)) · \(totals.positiveRegime ? "positive" : "negative") gamma")
        return lines.joined(separator: "\n")
    }
}
