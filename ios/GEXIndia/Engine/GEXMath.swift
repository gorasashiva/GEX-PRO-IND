import Foundation

/// Gamma-exposure math, identical to the web engine.
///   call GEX = gamma × call OI(units) × S² × 1%   (₹ per 1% move)
///   put GEX  = gamma × put OI(units)  × S² × 1%
///   Call Resistance / Put Support = largest call / put GEX strike
///   HVL = spot level where the re-priced net-GEX profile flips sign
nonisolated enum GEXMath {
    private static let sqrt2pi = (2 * Double.pi).squareRoot()

    static func bsGamma(S: Double, K: Double, T: Double, sigma: Double, r: Double) -> Double {
        guard S > 0, K > 0, T > 0, sigma > 0 else { return 0 }
        let st = sigma * T.squareRoot()
        let d1 = (log(S / K) + (r + 0.5 * sigma * sigma) * T) / st
        return exp(-0.5 * d1 * d1) / (sqrt2pi * S * st)
    }

    /// Years until 15:30 IST on the expiry date (floored at 15 minutes).
    static func yearsToExpiry(_ expiry: String, now: Date) -> Double {
        guard let day = Fmt.parseDay(expiry),
              let close = Fmt.istCalendar.date(bySettingHour: 15, minute: 30, second: 0, of: day) else { return 1.0 / 365 }
        let secs = max(close.timeIntervalSince(now), 15 * 60)
        return secs / (365 * 24 * 3600)
    }

    private static func fillIVs(_ rows: inout [ChainRow]) {
        var known: [(Double, Double)] = []
        for r in rows {
            if r.ce.iv > 0 { known.append((r.strike, r.ce.iv)) }
            if r.pe.iv > 0 { known.append((r.strike, r.pe.iv)) }
        }
        guard !known.isEmpty else { return }
        func nearest(_ k: Double) -> Double { known.min { abs($0.0 - k) < abs($1.0 - k) }!.1 }
        for i in rows.indices {
            if rows[i].ce.iv <= 0 { rows[i].ce.iv = nearest(rows[i].strike) }
            if rows[i].pe.iv <= 0 { rows[i].pe.iv = nearest(rows[i].strike) }
        }
    }

    static func computeBoard(symbol: String, expiry: String, chain: OptionChain, lot: Int,
                             oiInContracts: Bool, r: Double, step: Double, live: Bool, now: Date = .now) -> Board {
        var rows = chain.rows
        fillIVs(&rows)
        let spot = chain.spot
        let T = yearsToExpiry(expiry, now: now)
        let mult = oiInContracts ? Double(lot) : 1
        let scale = spot * spot * 0.01

        var strikes: [Strike] = []
        strikes.reserveCapacity(rows.count)
        for row in rows {
            let cg = row.ce.iv > 0 ? bsGamma(S: spot, K: row.strike, T: T, sigma: row.ce.iv / 100, r: r) : row.ce.gamma
            let pg = row.pe.iv > 0 ? bsGamma(S: spot, K: row.strike, T: T, sigma: row.pe.iv / 100, r: r) : row.pe.gamma
            let cOI = row.ce.oi * mult, pOI = row.pe.oi * mult
            strikes.append(Strike(strike: row.strike, callGex: cg * cOI * scale, putGex: pg * pOI * scale,
                                  shareNet: cg * cOI - pg * pOI, callOI: cOI, putOI: pOI))
        }

        var call = 0.0, put = 0.0, otmCall = 0.0, otmPut = 0.0
        for s in strikes {
            call += s.callGex
            put += s.putGex
            if s.strike > spot { otmCall += s.callGex }
            if s.strike < spot { otmPut += s.putGex }
        }
        let cr = strikes.max { $0.callGex < $1.callGex }.flatMap { $0.callGex > 0 ? Level(strike: $0.strike, gex: $0.callGex) : nil }
        let ps = strikes.max { $0.putGex < $1.putGex }.flatMap { $0.putGex > 0 ? Level(strike: $0.strike, gex: $0.putGex) : nil }
        let hvl = zeroGamma(spot: spot, rows: rows, T: T, mult: mult, r: r)
        let positive = hvl.map { spot >= $0 } ?? (call >= put)

        return Board(symbol: symbol, expiry: expiry, spot: spot, ts: now.timeIntervalSince1970, strikes: strikes,
                     callResistance: cr, putSupport: ps, hvl: hvl.map { ($0 * 100).rounded() / 100 },
                     totals: Totals(callGex: call, putGex: put, otmCallGex: otmCall, otmPutGex: otmPut, positiveRegime: positive),
                     lot: lot, step: step, isLive: live)
    }

    /// Re-price every leg's gamma across hypothetical spots and return the sign flip nearest spot.
    static func zeroGamma(spot: Double, rows: [ChainRow], T: Double, mult: Double, r: Double, n: Int = 121) -> Double? {
        let atm = rows.filter { $0.ce.iv > 0 && abs($0.strike - spot) / spot < 0.01 }.map(\.ce.iv)
        let atmIV = atm.isEmpty ? 0.15 : atm.reduce(0, +) / Double(atm.count) / 100
        let width = min(0.10, max(0.02, 3 * atmIV * max(T, 1.0 / 365).squareRoot()))
        let lo = spot * (1 - width), hi = spot * (1 + width)

        var legs: [(K: Double, iv: Double, w: Double)] = []
        for x in rows {
            if x.ce.oi > 0, x.ce.iv > 0 { legs.append((x.strike, x.ce.iv / 100, x.ce.oi * mult)) }
            if x.pe.oi > 0, x.pe.iv > 0 { legs.append((x.strike, x.pe.iv / 100, -x.pe.oi * mult)) }
        }
        guard !legs.isEmpty else { return nil }

        var prev: (s: Double, v: Double)? = nil
        var best: Double? = nil
        for i in 0..<n {
            let S = lo + (hi - lo) * Double(i) / Double(n - 1)
            var v = 0.0
            for leg in legs { v += leg.w * bsGamma(S: S, K: leg.K, T: T, sigma: leg.iv, r: r) }
            v *= S * S * 0.01
            if let p = prev, (p.v < 0) != (v < 0) {
                let t = p.v / (p.v - v)
                let cross = p.s + t * (S - p.s)
                if best == nil || abs(cross - spot) < abs(best! - spot) { best = cross }
            }
            prev = (S, v)
        }
        return best
    }
}
