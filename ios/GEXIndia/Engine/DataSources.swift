import Foundation
import Security

/// Anything that can supply expiries, option chains and candles.
nonisolated protocol MarketDataSource: Sendable {
    var isLive: Bool { get }
    func expiries(_ idx: IndexInfo) async throws -> [String]
    func optionChain(_ idx: IndexInfo, expiry: String) async throws -> OptionChain
    func intraday(_ idx: IndexInfo, interval: Int) async throws -> [Candle]
}

nonisolated struct DhanError: LocalizedError, Sendable {
    let message: String
    var rateLimited = false
    var errorDescription: String? { message }
}

// MARK: - Dhan v2 (called directly from the phone)

/// Serialises requests so Dhan's limits are respected:
/// option-chain endpoints 1 call / 3 s, chart endpoints spaced 0.6 s. Retries 429 / DH-904 / 5xx.
actor DhanClient: MarketDataSource {
    nonisolated let isLive = true
    private let token: String
    private let clientID: String
    private var nextChainSlot = Date.distantPast
    private var nextDataSlot = Date.distantPast
    private static let retryDelays: [Double] = [1, 2.5, 5]

    init(token: String, clientID: String) {
        self.token = token.trimmingCharacters(in: .whitespacesAndNewlines)
        self.clientID = clientID
    }

    /// Reserve the next send slot synchronously (reentrancy-safe), return how long to wait.
    private func reserve(chain: Bool) -> TimeInterval {
        let now = Date()
        if chain {
            let slot = max(now, nextChainSlot)
            nextChainSlot = slot.addingTimeInterval(3.1)
            return slot.timeIntervalSince(now)
        }
        let slot = max(now, nextDataSlot)
        nextDataSlot = slot.addingTimeInterval(0.6)
        return slot.timeIntervalSince(now)
    }

    private func post(_ path: String, _ body: [String: Any], chain: Bool) async throws -> [String: Any] {
        let wait = reserve(chain: chain)
        if wait > 0 { try await Task.sleep(for: .seconds(wait)) }

        var req = URLRequest(url: URL(string: "https://api.dhan.co/v2\(path)")!)
        req.httpMethod = "POST"
        req.timeoutInterval = 20
        req.setValue(token, forHTTPHeaderField: "access-token")
        req.setValue(clientID, forHTTPHeaderField: "client-id")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        req.httpBody = try JSONSerialization.data(withJSONObject: body)

        for attempt in 0...Self.retryDelays.count {
            let data: Data, code: Int
            do {
                let (d, resp) = try await URLSession.shared.data(for: req)
                data = d
                code = (resp as? HTTPURLResponse)?.statusCode ?? 0
            } catch let e as URLError {
                if attempt < Self.retryDelays.count {
                    try await Task.sleep(for: .seconds(Self.retryDelays[attempt]))
                    continue
                }
                throw DhanError(message: "Network error: \(e.localizedDescription)")
            }
            let text = String(decoding: data.prefix(500), as: UTF8.self)
            let limited = code == 429 || text.contains("DH-904")
            if (limited || code >= 500) && attempt < Self.retryDelays.count {
                try await Task.sleep(for: .seconds(Self.retryDelays[attempt]))
                continue
            }
            guard code == 200 else { throw DhanError(message: Self.describe(code, text), rateLimited: limited) }
            guard let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                throw DhanError(message: "Unexpected response from Dhan")
            }
            if (obj["status"] as? String) == "failure" { throw DhanError(message: "Dhan: \(text)") }
            return obj
        }
        throw DhanError(message: "Dhan request failed")
    }

    private static func describe(_ code: Int, _ text: String) -> String {
        switch code {
        case 401, 403: "Dhan rejected the access token (\(code)). Generate a fresh token in Settings."
        case 429: "Dhan rate limit reached; data will refresh automatically."
        default: "Dhan HTTP \(code): \(text.prefix(160))"
        }
    }

    private static func dbl(_ x: Any?) -> Double {
        if let n = x as? NSNumber { return n.doubleValue }
        if let s = x as? String { return Double(s) ?? 0 }
        return 0
    }

    private static func side(_ x: Any?) -> OptionSide {
        guard let d = x as? [String: Any] else { return OptionSide() }
        let g = d["greeks"] as? [String: Any]
        return OptionSide(oi: dbl(d["oi"]), prevOI: dbl(d["previous_oi"]), iv: dbl(d["implied_volatility"]),
                          gamma: dbl(g?["gamma"]), ltp: dbl(d["last_price"]))
    }

    func expiries(_ idx: IndexInfo) async throws -> [String] {
        let o = try await post("/optionchain/expirylist",
                               ["UnderlyingScrip": idx.securityID, "UnderlyingSeg": idx.segment], chain: true)
        return ((o["data"] as? [String]) ?? []).sorted()
    }

    func optionChain(_ idx: IndexInfo, expiry: String) async throws -> OptionChain {
        let o = try await post("/optionchain",
                               ["UnderlyingScrip": idx.securityID, "UnderlyingSeg": idx.segment, "Expiry": expiry], chain: true)
        guard let d = o["data"] as? [String: Any] else { throw DhanError(message: "Empty option chain for \(idx.symbol)") }
        var rows: [ChainRow] = []
        for (k, v) in (d["oc"] as? [String: Any]) ?? [:] {
            guard let strike = Double(k), let v = v as? [String: Any] else { continue }
            rows.append(ChainRow(strike: strike, ce: Self.side(v["ce"]), pe: Self.side(v["pe"])))
        }
        rows.sort { $0.strike < $1.strike }
        return OptionChain(spot: Self.dbl(d["last_price"]), rows: rows)
    }

    func intraday(_ idx: IndexInfo, interval: Int) async throws -> [Candle] {
        let now = Date()
        let from = Fmt.istCalendar.date(byAdding: .day, value: -5, to: now) ?? now
        let body: [String: Any] = [
            "securityId": String(idx.securityID), "exchangeSegment": idx.segment, "instrument": "INDEX",
            "interval": String(interval), "oi": false,
            "fromDate": Fmt.dayString(from) + " 09:15:00", "toDate": Fmt.dateTimeString(now),
        ]
        let d = try await post("/charts/intraday", body, chain: false)
        let ts = (d["timestamp"] as? [Any]) ?? []
        let o = (d["open"] as? [Any]) ?? [], h = (d["high"] as? [Any]) ?? []
        let l = (d["low"] as? [Any]) ?? [], c = (d["close"] as? [Any]) ?? []
        let n = min(ts.count, o.count, h.count, l.count, c.count)
        return (0..<n).map { i in
            Candle(time: Self.dbl(ts[i]), open: Self.dbl(o[i]), high: Self.dbl(h[i]), low: Self.dbl(l[i]), close: Self.dbl(c[i]))
        }
    }
}

// MARK: - Demo data (no token needed)

nonisolated struct DemoSource: MarketDataSource {
    let isLive = false

    private static func spot(_ idx: IndexInfo, _ t: Double) -> Double {
        let seed = Double(idx.symbol.unicodeScalars.reduce(0) { $0 + Int($1.value) })
        let wave = 0.006 * sin(2 * .pi * t / 5400 + seed) + 0.0025 * sin(2 * .pi * t / 1300 + seed * 2)
        var rng = SplitMix(seed: UInt64(t / 60) &* 7919 &+ UInt64(seed))
        let noise = (rng.nextUnit() - 0.5) * 0.0008
        return ((idx.demoSpot * (1 + wave + noise)) * 100).rounded() / 100
    }

    private static func sessionFraction(_ now: Date) -> Double {
        guard let open = Fmt.istCalendar.date(bySettingHour: 9, minute: 15, second: 0, of: now) else { return 0.5 }
        return min(1, max(0, now.timeIntervalSince(open) / (375 * 60)))
    }

    func expiries(_ idx: IndexInfo) async throws -> [String] {
        let weekday = idx.symbol == "SENSEX" ? 5 : 3     // Calendar: 1 = Sunday → Thu / Tue
        var d = Fmt.istCalendar.startOfDay(for: .now)
        var out: [String] = []
        while out.count < 4 {
            if Fmt.istCalendar.component(.weekday, from: d) == weekday { out.append(Fmt.dayString(d)) }
            d = Fmt.istCalendar.date(byAdding: .day, value: 1, to: d)!
        }
        return out
    }

    func optionChain(_ idx: IndexInfo, expiry: String) async throws -> OptionChain {
        let now = Date()
        let s = Self.spot(idx, now.timeIntervalSince1970)
        let frac = Self.sessionFraction(now)
        let daysOut = Double(max(0, Fmt.dte(expiry)))
        let size = 4_000_000 * pow(Double(idx.defaultLot) / 65, 0.3) / (1 + daysOut * 0.15)
        let step = idx.step
        let center = (idx.demoSpot / step).rounded() * step
        var rows: [ChainRow] = []
        for i in -40...40 {
            let K = center + Double(i) * step
            let d = (K - idx.demoSpot) / step
            let bonus = K.truncatingRemainder(dividingBy: step * 4) == 0 ? 1.8 : 1.0
            let growth = 0.55 + 0.45 * frac
            var call = d > -8 ? size * (0.08 + exp(-pow(d - 4, 2) / 40)) * bonus * growth : size * 0.03
            var put = d < 8 ? size * (0.08 + exp(-pow(d + 5, 2) / 40)) * bonus * growth : size * 0.03
            if K == center + 3 * step { call *= 1 + 1.2 * frac }
            if K == center - 4 * step { put *= 1 + 0.9 * frac }
            let dist = abs(K - s) / s
            let ivC = 11.5 + 2200 * pow(dist, 1.3)
            let ivP = ivC + 1.5 + 60 * max(0, (s - K) / s)
            rows.append(ChainRow(strike: K,
                                 ce: OptionSide(oi: call.rounded(), prevOI: (call * 0.7).rounded(), iv: ivC),
                                 pe: OptionSide(oi: put.rounded(), prevOI: (put * 0.7).rounded(), iv: ivP)))
        }
        return OptionChain(spot: s, rows: rows)
    }

    func intraday(_ idx: IndexInfo, interval: Int) async throws -> [Candle] {
        let cal = Fmt.istCalendar
        let now = Date()
        var sessions: [Date] = []
        var day = cal.startOfDay(for: now)
        while sessions.count < 3 {
            let wd = cal.component(.weekday, from: day)
            if wd != 1 && wd != 7 { sessions.append(day) }
            day = cal.date(byAdding: .day, value: -1, to: day)!
        }
        var out: [Candle] = []
        for d in sessions.reversed() {
            var t = cal.date(bySettingHour: 9, minute: 15, second: 0, of: d)!
            let end = cal.date(bySettingHour: 15, minute: 30, second: 0, of: d)!
            while t < end && t <= now {
                let ts = t.timeIntervalSince1970
                let pts = (0..<interval).map { Self.spot(idx, ts + Double($0) * 60) }
                let prev = Self.spot(idx, ts - 60)
                out.append(Candle(time: ts, open: prev, high: max(prev, pts.max()!), low: min(prev, pts.min()!), close: pts.last!))
                t = t.addingTimeInterval(Double(interval) * 60)
            }
        }
        return out
    }
}

/// Small deterministic RNG so demo candles are stable between reloads.
nonisolated struct SplitMix {
    var state: UInt64
    init(seed: UInt64) { state = seed }
    mutating func nextUnit() -> Double {
        state &+= 0x9E3779B97F4A7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9
        z = (z ^ (z >> 27)) &* 0x94D049BB133111EB
        z ^= z >> 31
        return Double(z >> 11) / Double(1 << 53)
    }
}

// MARK: - Token helpers

nonisolated enum JWT {
    static func payload(_ token: String) -> [String: Any]? {
        let parts = token.split(separator: ".")
        guard parts.count >= 2 else { return nil }
        var b64 = String(parts[1]).replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        b64 += String(repeating: "=", count: (4 - b64.count % 4) % 4)
        guard let data = Data(base64Encoded: b64) else { return nil }
        return try? JSONSerialization.jsonObject(with: data) as? [String: Any]
    }
    static func clientID(_ token: String) -> String {
        guard let v = payload(token)?["dhanClientId"] else { return "" }
        return "\(v)"
    }
    static func expiry(_ token: String) -> Date? {
        guard let exp = (payload(token)?["exp"] as? NSNumber)?.doubleValue else { return nil }
        return Date(timeIntervalSince1970: exp)
    }
}

/// The access token lives in the iOS Keychain, never in UserDefaults.
nonisolated enum Keychain {
    private static let service = "GEXIndia"

    static func get(_ account: String) -> String? {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account, kSecReturnData as String: true,
                                kSecMatchLimit as String: kSecMatchLimitOne]
        var out: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func set(_ value: String?, for account: String) {
        let base: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                   kSecAttrAccount as String: account]
        SecItemDelete(base as CFDictionary)
        guard let value, !value.isEmpty else { return }
        var add = base
        add[kSecValueData as String] = Data(value.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(add as CFDictionary, nil)
    }
}
