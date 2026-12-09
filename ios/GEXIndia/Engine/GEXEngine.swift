import Foundation
import Observation

/// The on-device board engine: polls Dhan, computes GEX, stores snapshots, enriches the board for the UI.
@Observable
final class GEXEngine {
    // MARK: settings (UserDefaults; token in Keychain)
    var pollSymbols: [String] { didSet { defaults.set(pollSymbols, forKey: "pollSymbols") } }
    var lotSizes: [String: Int] { didSet { defaults.set(lotSizes, forKey: "lotSizes") } }
    var oiInContracts: Bool { didSet { defaults.set(oiInContracts, forKey: "oiInContracts") } }
    var riskFree: Double { didSet { defaults.set(riskFree, forKey: "riskFree") } }
    private(set) var demo: Bool
    private(set) var tokenHint: String = ""
    private(set) var tokenExpiry: Date?

    // MARK: board state
    private(set) var symbol: String
    private(set) var expiries: [String] = []
    private(set) var expiry: String?
    private(set) var board: Board?
    private(set) var errorMessage: String?
    private(set) var isRefreshing = false

    let store = SnapshotStore()
    private var source: any MarketDataSource
    private var raw: [String: Board] = [:]
    private var expiryCache: [String: (day: String, list: [String])] = [:]
    private var candleCache: [String: (at: Date, data: [Candle])] = [:]
    private var loop: Task<Void, Never>?
    private let defaults = UserDefaults.standard

    var isLive: Bool { source.isLive }
    var hasToken: Bool { !tokenHint.isEmpty }

    init() {
        let d = UserDefaults.standard
        symbol = d.string(forKey: "symbol") ?? "NIFTY"
        pollSymbols = d.stringArray(forKey: "pollSymbols") ?? ["NIFTY", "BANKNIFTY", "SENSEX"]
        var lots = Dictionary(uniqueKeysWithValues: IndexInfo.all.map { ($0.symbol, $0.defaultLot) })
        if let saved = d.dictionary(forKey: "lotSizes") as? [String: Int] { lots.merge(saved) { _, new in new } }
        lotSizes = lots
        oiInContracts = d.bool(forKey: "oiInContracts")
        riskFree = d.object(forKey: "riskFree") as? Double ?? 0.065
        demo = d.bool(forKey: "demo")
        source = DemoSource()
        source = makeSource()
    }

    private func makeSource() -> any MarketDataSource {
        let token = Keychain.get("dhanToken") ?? ""
        tokenHint = token.isEmpty ? "" : "\(token.prefix(6))••••\(token.suffix(4))"
        tokenExpiry = token.isEmpty ? nil : JWT.expiry(token)
        if !demo, !token.isEmpty {
            return DhanClient(token: token, clientID: JWT.clientID(token))
        }
        return DemoSource()
    }

    private func key(_ s: String, _ e: String) -> String { "\(s)|\(e)" }
    private func message(_ error: Error) -> String { (error as? LocalizedError)?.errorDescription ?? error.localizedDescription }

    // MARK: lifecycle

    func start() {
        guard loop == nil else { return }
        loop = Task { await run() }
    }

    func stop() {
        loop?.cancel()
        loop = nil
    }

    private func restart() {
        stop()
        raw.removeAll()
        expiryCache.removeAll()
        candleCache.removeAll()
        board = nil
        expiry = nil
        expiries = []
        errorMessage = nil
        start()
    }

    private func run() async {
        await loadExpiries()
        await refreshCurrent(maxAge: 0)
        while !Task.isCancelled {
            if !isLive || Fmt.isMarketOpen() {
                // Current symbol first, then the other polled indices (Dhan spaces calls 3 s apart).
                let order = [symbol] + pollSymbols.filter { $0 != symbol }
                for s in order {
                    if Task.isCancelled { return }
                    do {
                        let exp: String
                        if s == symbol, let current = expiry { exp = current } else { exp = try await nearestExpiry(s) }
                        try await refresh(s, exp)
                        if s == symbol { errorMessage = nil; await publish() }
                    } catch {
                        if s == symbol, !Task.isCancelled { errorMessage = message(error); await publish() }
                    }
                }
                try? await Task.sleep(for: isLive ? .milliseconds(500) : .seconds(5))
            } else {
                await refreshCurrent(maxAge: 300)
                try? await Task.sleep(for: .seconds(20))
            }
        }
    }

    // MARK: user actions

    func select(symbol s: String) {
        guard s != symbol else { return }
        symbol = s
        defaults.set(s, forKey: "symbol")
        expiry = nil
        expiries = []
        board = nil
        errorMessage = nil
        Task {
            await loadExpiries()
            await refreshCurrent(maxAge: 20)
        }
    }

    func select(expiry e: String) {
        guard e != expiry else { return }
        expiry = e
        board = nil
        Task { await refreshCurrent(maxAge: 20) }
    }

    func reload() async {
        await refreshCurrent(maxAge: 0)
    }

    // MARK: data

    private func expiriesFor(_ s: String) async throws -> [String] {
        if let c = expiryCache[s], c.day == Fmt.today { return c.list }
        let list = try await source.expiries(IndexInfo.named(s))
        expiryCache[s] = (Fmt.today, list)
        return list
    }

    private func nearestExpiry(_ s: String) async throws -> String {
        let list = try await expiriesFor(s)
        guard let e = list.first(where: { $0 >= Fmt.today }) ?? list.last else {
            throw DhanError(message: "No upcoming expiry for \(s)")
        }
        return e
    }

    private func loadExpiries() async {
        let s = symbol
        do {
            let list = try await expiriesFor(s)
            guard s == symbol else { return }
            let upcoming = list.filter { $0 >= Fmt.today }
            expiries = upcoming.isEmpty ? list : upcoming
            if let e = expiry, expiries.contains(e) { return }
            expiry = expiries.first
        } catch {
            errorMessage = message(error)
        }
    }

    @discardableResult
    private func refresh(_ s: String, _ exp: String) async throws -> Board {
        let idx = IndexInfo.named(s)
        let chain = try await source.optionChain(idx, expiry: exp)
        guard chain.spot > 0, !chain.rows.isEmpty else { throw DhanError(message: "Empty option chain for \(s) \(exp)") }
        let b = GEXMath.computeBoard(symbol: s, expiry: exp, chain: chain, lot: lotSizes[s] ?? idx.defaultLot,
                                     oiInContracts: oiInContracts, r: riskFree, step: idx.step, live: isLive)
        raw[key(s, exp)] = b
        if !isLive || Fmt.isMarketOpen() {
            await store.ensureLoaded(s, exp, Fmt.dayString(b.date))
            store.append(b)
        }
        return b
    }

    private func refreshCurrent(maxAge: Double) async {
        if expiry == nil { await loadExpiries() }
        guard let exp = expiry else { return }
        let s = symbol
        if let r = raw[key(s, exp)], Date.now.timeIntervalSince1970 - r.ts < maxAge {
            await publish()
            return
        }
        isRefreshing = true
        defer { isRefreshing = false }
        do {
            try await refresh(s, exp)
            errorMessage = nil
        } catch {
            errorMessage = message(error)
        }
        await publish()
    }

    /// Enrich the raw board for the current symbol/expiry with on-device history and publish it.
    private func publish() async {
        guard let exp = expiry, let r = raw[key(symbol, exp)] else { return }
        let day = store.sessionDay(r.symbol, r.expiry, ts: r.ts)
        await store.ensureLoaded(r.symbol, r.expiry, day)
        guard r.symbol == symbol, r.expiry == expiry else { return }
        board = enrich(r, day: day)
    }

    private func enrich(_ r: Board, day: String) -> Board {
        var b = r
        let snaps = store.snapshots(r.symbol, r.expiry, day)

        func baseline(_ ago: Double) -> [Double: (Double, Double)]? {
            if let s = snaps.last(where: { $0.ts <= r.ts - ago }) { return s.map }
            if let f = snaps.first, r.ts - f.ts >= 60 { return f.map }
            return nil
        }
        let b15 = baseline(900), b1h = baseline(3600)
        b.strikes = r.strikes.map { s in
            var s = s
            if let p = b15?[s.strike] { s.d15Call = s.callGex - p.0; s.d15Put = s.putGex - p.1 }
            if let p = b1h?[s.strike] { s.d1hCall = s.callGex - p.0; s.d1hPut = s.putGex - p.1 }
            return s
        }
        b.hasHistory15 = b15 != nil
        b.top15 = b.strikes.compactMap { s -> BuilderPick? in
            guard let c = s.d15Call, let p = s.d15Put, c + p > 0 else { return nil }
            return BuilderPick(strike: s.strike, call: c, put: p)
        }.max { $0.total < $1.total }

        if let first = snaps.first {
            if let cr = b.callResistance { b.callResistance?.open = first.value(at: cr.strike)?.0 }
            if let ps = b.putSupport { b.putSupport?.open = first.value(at: ps.strike)?.1 }
        }

        let stepN = max(1, snaps.count / 400)
        var session = stride(from: 0, to: snaps.count, by: stepN).map { i -> SessionPoint in
            let s = snaps[i]
            return SessionPoint(ts: s.ts, spot: s.spot, callGex: s.c, putGex: s.p, hvl: s.hvl, cr: s.cr, ps: s.ps)
        }
        if let last = snaps.last, session.last?.ts != last.ts {
            session.append(SessionPoint(ts: last.ts, spot: last.spot, callGex: last.c, putGex: last.p, hvl: last.hvl, cr: last.cr, ps: last.ps))
        }
        b.session = session
        b.sessionDay = day

        let spots = snaps.map(\.spot) + [r.spot]
        let lo = spots.min() ?? r.spot, hi = spots.max() ?? r.spot
        var named: [(String, String, Double)] = []
        if let cr = b.callResistance { named.append(("Call Resistance", "CR", cr.strike)) }
        if let ps = b.putSupport { named.append(("Put Support", "PS", ps.strike)) }
        if let h = b.hvl { named.append(("HVL", "HVL", h)) }
        b.ladder = named
            .map { LadderLevel(name: $0.0, short: $0.1, level: $0.2, distance: $0.2 - r.spot, touched: lo <= $0.2 && $0.2 <= hi) }
            .sorted { $0.level > $1.level }
        return b
    }

    func storedDays() -> [String] {
        guard let exp = expiry else { return [] }
        return store.days(symbol, exp)
    }

    func history(strike: Double, day: String) async -> [HistoryPoint] {
        guard let exp = expiry else { return [] }
        await store.ensureLoaded(symbol, exp, day)
        return store.history(symbol, exp, day, strike: strike)
    }

    func candles(interval: Int) async throws -> [Candle] {
        let k = "\(symbol)|\(interval)"
        let ttl: Double = (!isLive || Fmt.isMarketOpen()) ? 20 : 600
        if let c = candleCache[k], Date.now.timeIntervalSince(c.at) < ttl { return c.data }
        do {
            let data = try await source.intraday(IndexInfo.named(symbol), interval: interval)
            candleCache[k] = (.now, data)
            return data
        } catch {
            if let c = candleCache[k] { return c.data }   // stale beats an error on the chart
            throw error
        }
    }

    // MARK: settings actions

    /// Saves the token to the Keychain, switches to live data and verifies it with Dhan.
    func saveToken(_ token: String) async -> (ok: Bool, message: String) {
        let t = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return (false, "Paste a token first.") }
        Keychain.set(t, for: "dhanToken")
        demo = false
        defaults.set(false, forKey: "demo")
        source = makeSource()
        restart()
        do {
            let list = try await expiriesFor("NIFTY")
            return (true, "Connected to Dhan. NIFTY expiries: \(list.prefix(3).joined(separator: ", "))")
        } catch {
            return (false, message(error))
        }
    }

    func removeToken() {
        Keychain.set(nil, for: "dhanToken")
        source = makeSource()
        restart()
    }

    func setDemo(_ on: Bool) {
        demo = on
        defaults.set(on, forKey: "demo")
        source = makeSource()
        restart()
    }

    /// Re-run with new lot sizes / OI unit / rate.
    func applyEngineSettings() {
        restart()
    }
}
